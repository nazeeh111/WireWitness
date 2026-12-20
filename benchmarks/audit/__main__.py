"""Check recorded evidence without EDA tools, or compare a fresh measurement.

Reads only trusted checkout files and data supplied on the command line.
This checks consistency. It cannot authenticate a run or establish a proof.
"""

import argparse
import hashlib
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
RAW = HERE / "results"
sys.path.insert(0, str(HERE))

import queue_reference
from reject import claims

RESOURCES = ("lut4", "ff", "carry", "ram")


def require(ok, what):
    if not ok:
        raise ValueError(what)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(data):
    return json.dumps(data, separators=(",", ":"), sort_keys=True, allow_nan=False).encode() + b"\n"


def read(path):
    return json.loads(path.read_bytes())


def modules(directory):
    return {
        p.name: sha(p.read_bytes())
        for p in directory.glob("*.py")
        if not p.name.startswith(".") and not p.is_symlink()
    }


def inputs(record, checkout, kernel):
    require(record["format"] == "wirewitness.measurements/1", "Inventory format")
    for root, group in ((HERE, "inputs"), (RAW, "records")):
        for name, digest in record[group].items():
            require(sha((root / name).read_bytes()) == digest, f"Changed {group} file {name}")
    if checkout:
        for name, digest in record["compiler_inputs"].items():
            require(sha((checkout / name).read_bytes()) == digest, f"Different source file {name}")
        host = modules(checkout / "src" / "wirewitness")
        require(sha(canonical(host)) == record["host_modules_sha256"], "Host modules differ")
    if kernel:
        require(sha(kernel.read_bytes()) == record["kernel_sha256"], "Checker binary differs")

    # Historical snapshots retain their own directory digests even when the
    # change affected an unrelated driver or just the CLI and tool inventory.
    suites = {}
    for snapshot in record["drivers"]:
        files = modules(HERE)
        for name, original in snapshot["original_files"].items():
            if original is None:
                files.pop(name)
            else:
                files[name] = original
        directory = sha(canonical(files))
        for name in snapshot["suites"]:
            require(name not in suites, f"Duplicate measurement {name}")
            data = read(RAW / f"{name}.json")
            require(data["experiment_format"] == "wirewitness.experiment/2", name)
            require(data["host_modules_sha256"] == record["host_modules_sha256"], name)
            require(data["benchmark_modules_sha256"] == directory, f"Driver mismatch in {name}")
            require(data["kernel"] == record["kernel_sha256"], f"Wrong checker in {name}")
            suites[name] = data
    expected = {
        "direct",
        "holdout",
        "integrated",
        "pico",
        "placement",
        "reachable",
        "reads",
        "scaling",
        "ties",
        "wbscope",
        "cycles",
        "uart",
    }
    require(set(suites) == expected, "The inventory must cover all benchmark suites")
    return suites


def mapped(data):
    for field in RESOURCES:
        require(data["instrumented"][field] - data["baseline"][field] == data["delta"][field], field)


def placement(suites):
    sources = read(HERE / "sources.json")
    table = suites["placement"]
    trials = {r["name"]: r for r in table["rows"]}
    require(len(table["rows"]) == len(sources) and set(trials) == set(sources), "Placement rows")
    for name, row in trials.items():
        config = read(HERE / "cases" / f"{name}.json")
        require(sha(canonical(config)) == row["binding"]["project"], f"Contract mismatch in {name}")
        rtl = sources[name]
        require(row["binding"]["sources"] == {Path(rtl["file"]).name: rtl["sha256"]}, name)
        require(row["replayed"] and row["eda"]["monitor_replay"], f"Missing replay in {name}")
        for method, sample in row["methods"].items():
            require(len(sample["runs"]) == table["repeat"], f"Short run in {name} {method}")
            for metric, median in (("cpu_ms", "median_cpu_ms"), ("wall_ms", "median_ms")):
                value = statistics.median(r[metric] for r in sample["runs"])
                require(round(value, 3) == sample[median], f"Median mismatch in {name} {method}")
            exact = method not in ("price_first", "source_order")
            for r in sample["runs"]:
                ok = r["cost"] == row["cost"] if exact else r["cost"] >= row["cost"]
                require(ok, f"Price disagreement in {name} {method}")
    for mode in ("direct", "integrated"):
        rows = suites[mode]["rows"]
        require(len(rows) == len(trials) and {r["name"] for r in rows} == set(trials), mode)
        for row in rows:
            name = row["name"]
            original = trials[name]
            files = original["artifacts_sha256"]
            require(original["binding"] == row["binding"], name)
            require(files["closed.ww"] == row["transcript_sha256"], name)
            require(files["monitor.sv"] == row["monitor_sha256"], name)
            if row["instrumented"] is None:
                require(
                    mode == "direct" and row["unavailable_pins"] and "attached.sv" not in files, name
                )
                continue
            if mode == "direct":
                require(files["attached.sv"] == row["attachment_sha256"], name)
            else:
                require(files["instrumented.sv"] == row["instrumented_sha256"], name)
            mapped(row)
    cpu = suites["pico"]
    require(sha((RAW / "pico.vcd").read_bytes()) == cpu["capture_sha256"], "CPU waveform")
    for file, field in (
        ("attached.sv", "attachment"),
        ("monitor.sv", "monitor"),
        ("closed.ww", "transcript"),
    ):
        require(trials["picorv32"]["artifacts_sha256"][file] == cpu[field + "_sha256"], file)
    mapped(cpu)


def uart(suites):
    data = suites["uart"]
    config = read(HERE / "cases/uart_now.json")
    trials = {r["name"]: r for r in suites["placement"]["rows"]}
    for name in ("uart_now", "uart_rx"):
        row, plan = trials[name], data["plans"][name]
        require(row["binding"] == plan["binding"] and row["cost"] == plan["cost"], name)
        require(row["artifacts_sha256"]["monitor.sv"] == plan["monitor_sha256"], name)
        require(row["artifacts_sha256"]["closed.ww"] == plan["transcript_sha256"], name)

    # At arbitrary entry, changing any single field can change the event.
    fields = {"m_axis_tvalid", "rxd_reg", "bit_cnt", "prescale_reg"}
    require(len(data["tests"]) == 32, "Incomplete UART masks")
    best = []
    for i, test in enumerate(data["tests"]):
        selection = [a for j, a in enumerate(config["candidates"]) if i >> j & 1]
        taps = {net for a in selection for net in a["signals"]}
        require(test["mask"] == i and test["price"] == sum(a["cost"] for a in selection), "UART price")
        require(test["sufficient"] == (fields <= taps), "UART subset verdict")
        if test["sufficient"]:
            best.append((test["price"], i))
            continue
        observations = []
        for key in ("hit", "clear"):
            state = dict(zip(data["witness_fields"], test[key], strict=True))
            hit = (
                state["m_axis_tvalid"] == state["rxd_reg"] == 1
                and state["bit_cnt"] == 1
                and state["prescale_reg"] == 0
            )
            require(hit == (key == "hit"), "UART event mismatch")
            observations.append({net: state[net] for net in [*taps, *config["observed"]]})
        require(observations[0] == observations[1], "Different observations in UART collision")
    require(min(best)[0] == data["minimum"] == trials["uart_now"]["cost"], "UART minimum")
    require(sha((RAW / "uart.vcd").read_bytes()) == data["serial"]["capture_sha256"], "UART waveform")


def fifo(suites, kernel):
    oracle = {r["name"]: r for r in suites["holdout"]["rows"]}
    require(len(suites["holdout"]["rows"]) == len(oracle) == 5, "Incomplete FIFO table")
    for row in oracle.values():
        queue_reference.compare(row)
    for row in suites["ties"]["rows"]:
        key = "write_on_full_now" if row["write_on_full"] else "normal_now"
        plans = [v["selected"] for v in row["variants"]]
        require(sorted(plans) == sorted(oracle[key]["oracle"]["minima"]), "Incomplete comparison")
        for variant in row["variants"]:
            mapped({"baseline": row["baseline"], "instrumented": variant["integrated"], **variant})

    tests = read(RAW / "refusals.json")
    require(tests["kernel"] == kernel, "Refusal checker")
    expected = []
    for folder, key, kind in (
        ("fifo", "write_on_full_late", "bound"),
        ("hidden", "missing_read", "hidden"),
    ):
        base = RAW / folder
        proof = read(base / "proof.json")
        receipt = read(base / "antt.json")
        digest = sha((base / "closed.ww").read_bytes())
        require(proof["kernel_sha256"] == kernel and proof["transcript_sha256"] == digest, folder)
        require(oracle[key]["exact"]["transcript_sha256"] == receipt["transcript"] == digest, folder)
        for change, words in claims(folder, kind):
            frame = ("771 1\n" + " ".join(map(str, words)) + "\n").encode()
            expected.append((folder, change, sha(frame), int(change != "original")))
    actual = [(r["source"], r["change"], r["request_sha256"], r["exit"]) for r in tests["rows"]]
    require(actual == expected, "Native refusal records")

    reads = suites["reads"]["rows"][1]
    model = RAW / "reads/adversary.json"
    receipt = read(RAW / "reads/antt.json")
    require(
        sha(model.read_bytes())
        == receipt["adversary_sha256"]
        == reads["projection"]["adversary_sha256"],
        "Readback model",
    )
    require(receipt["cost"] == read(model)["claim"] == reads["report"]["worst_cost"], "Readback price")
    require(read(model)["tree"] == reads["report"]["tree"], "Readback policy")


def ablations(suites, kernel):
    controls = read(RAW / "limits.json")
    require(controls["kernel"] == kernel, "Mismatched discovery checker")
    rows = controls["rows"]
    scaling = suites["scaling"]
    result = next(r for r in scaling["lanes"] if r["lanes"] == 12)
    cases = [
        scaling["uart"]["uncut"],
        scaling["uart"]["local_equalities_and_residual"],
        result["price_question"],
        result["boolean_price_question"],
    ]
    for r, case in zip(rows[:4], cases, strict=True):
        request = RAW / "queries" / (r["name"] + ".ww")
        require(sha(request.read_bytes()) == r["request_sha256"] == case["request_sha256"], r["name"])
        require(r["exit"] == int(case["status"] == "not_closed"), r["name"])
    high, short, exact, replay = rows[4:]
    require([r["exit"] for r in rows[4:]] == [0, 1, 0, 0], "Discovery boundary verdicts")
    require(
        high["nodes"] == 2 * high["leaves"] - 1 == short["fuel"] + 1 == exact["fuel"],
        "Discovery boundary size",
    )
    require(
        high["stdout_sha256"] == exact["stdout_sha256"] == replay["stdout_sha256"], "Replay changed"
    )

    # Independent closed forms for the cycle and disjoint triangle families.
    cycles = suites["cycles"]["rows"]
    require(len(cycles) == 4, "Missing pair-group run")
    for n in (6, 12):
        cycle, triangles = sorted(
            (r for r in cycles if r["lanes"] == n), key=lambda r: -r["cycle_length"]
        )
        require(
            cycle["binding"]["netlist"] == triangles["binding"]["netlist"], "Different imported RTL"
        )
        require(cycle["monitor_sha256"] == triangles["monitor_sha256"], "Different monitor")
        if n == 6:
            folder = RAW / "triangles"
            proof = read(folder / "proof.json")
            receipt = read(folder / "antt.json")
            digest = sha((folder / "closed.ww").read_bytes())
            require(
                proof["kernel_sha256"] == kernel and proof["transcript_sha256"] == digest,
                "Triangle proof",
            )
            require(
                triangles["transcript_sha256"] == receipt["transcript"] == digest, "Triangle receipt"
            )
            require(len(proof["questions"]) == len(receipt["statements"]) == 10, "Triangle coverage")
        for row, size, price, count, bound in (
            (cycle, n, n // 2, 2, n // 2),
            (triangles, 3, 2 * n // 3, 3 ** (n // 3), n // 3),
        ):
            require(row["cycle_length"] == size and row["minimum"] == price, row["name"])
            require(len(set(row["minimum_masks"])) == count, row["name"])
            require(row["max_integer_charge"] == bound, row["name"])
            if price > bound:
                require(row["price_check"]["kind"] == "boolean", "Unattainable charge claim")


def stable(obj):
    """Preserve solver calls, answers, area, routes and every evidence digest."""
    if isinstance(obj, list):
        return [stable(v) for v in obj]
    if isinstance(obj, dict):
        timing = {"process_usage", "wall_s", "elapsed_s"}
        return {k: stable(v) for k, v in obj.items() if k not in timing and not k.endswith("_ms")}
    return obj


def compare(name, recorded, location):
    if location.is_dir():
        location = location / "results.json"
    new = read(location)
    changes = []
    metadata = {
        "benchmark_modules_sha256",
        "host_modules_sha256",
        "wirewitness",
        "kernel",
        "runner",
        "platform",
        "python",
        "yosys",
        "z3",
        "iverilog",
        "vvp",
        "nextpnr",
        "timeout_s",
    }
    before, after = stable(recorded), stable(new)
    for key in sorted(metadata):
        if before.pop(key, None) != after.pop(key, None):
            changes.append(key)
    if changes:
        print(name, "has different run metadata for", ", ".join(changes))
    for data in (before, after):
        rows = data.get("rows", [])
        if rows and all("name" in r for r in rows):
            rows.sort(key=lambda r: r["name"])
        if "lanes" in data:
            data["lanes"].sort(key=lambda r: r["lanes"])
    changed = [
        key
        for key in before.keys() | after.keys()
        if canonical(before.get(key)) != canonical(after.get(key))
    ]
    require(canonical(before) == canonical(after), f"{name} differs in {', '.join(sorted(changed))}")
    print(name, "matches after excluding resource measurements and run metadata")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--checkout", type=Path, help="also compare the compiler modules in this checkout")
    p.add_argument("--kernel", type=Path, help="also compare the native executable digest")
    p.add_argument("--compare", action="append", nargs=2, metavar=("SUITE", "PATH"), default=[])
    args = p.parse_args()
    try:
        record = read(RAW / "provenance.json")
        suites = inputs(record, args.checkout, args.kernel)
        placement(suites)
        uart(suites)
        fifo(suites, record["kernel_sha256"])
        ablations(suites, record["kernel_sha256"])
        print(len(suites), "recorded suites agree with the inventory and cross-checks")
        for name, location in args.compare:
            require(name in suites, f"Choose one of {', '.join(suites)}")
            compare(name, suites[name], Path(location))
    except (KeyError, IndexError, OSError, StopIteration, TypeError, ValueError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
