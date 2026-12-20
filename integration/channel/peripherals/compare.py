#!/usr/bin/env python3
"""Compare two implementations of each frozen stateless channel on pinned RTL."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "benchmarks"))
from run import obtain

from wirewitness.common import Error, canonical, digest
from wirewitness.spec import require

PROTOCOL = "0644d3c0c3e6f796ca2fef9e9c0cb83df7f00d32578fc2c8c8119b305249aa7c"


def run(wd, *cmd):
    proc = subprocess.run(cmd, cwd=wd, text=True, capture_output=True, timeout=1200, check=False)
    require(proc.returncode == 0, (proc.stdout + proc.stderr)[-800:].strip())
    return proc.stdout


def prepare(folder, cache, name, cut, direct):
    source = obtain(cut, cache)
    (folder / "upstream.v").write_text(source)
    if name == "i2c_slave":
        nets = "scl_posedge, scl_negedge, sda_posedge, sda_negedge, start_bit, stop_bit"
        source = source.replace("assign scl_posedge =", f"wire {nets};\nassign scl_posedge =")
    if name != "uart_tx" and not direct:
        # Ordered equality tests implement these ordinary binary case labels.
        # Avoid Yosys pmux arms containing X without ever assigning a value to X.
        head, middle = source.split("case (state_reg)")
        body, tail = middle.split("endcase", 1)
        labels = re.findall(r"STATE_\w+: begin", body)
        require(
            len(labels) == {"i2c_master": 12, "i2c_slave": 8, "axis_tap": 4}[name],
            "Unexpected state dispatch",
        )
        for i, label in enumerate(labels):
            prefix = "else " if i else ""
            body = body.replace(label, f"{prefix}if (state_reg == {label.split(':')[0]}) begin")
        source = head + "begin" + body + "end" + tail
    (folder / "import.v").write_text(source)
    cfg = {
        "top": name,
        "clock": "clk",
        "reset": {"active": 1, "signal": "rst"},
        "start": "any",
        "sources": ["import.v"],
        "assume": cut["assume"],
        "observed": cut["observed"],
        "event": cut["events"][0],
    }
    (folder / "project.json").write_bytes(canonical(cfg))
    record = {"import_sha256": digest(source.encode())}
    if record["import_sha256"] != cut["sha256"]:
        script = (
            f"read_verilog -sv upstream.v; rename {name} gold; "
            f"read_verilog -sv import.v; rename {name} gate; proc; opt -keepdc -noff; "
            "equiv_make gold gate equiv; hierarchy -top equiv; equiv_simple -seq 1; "
            "equiv_status -assert"
        )
        log = run(folder, "yosys", "-Q", "-p", script)
        (folder / "equiv.log").write_text(log)
        count = re.search(r"Of those cells (\d+) are proven and 0 are unproven", log)
        require(count and int(count[1]), "Missing import equivalence checks")
        record["equiv_cells"] = int(count[1])
    return record


def generate(folder, cut, mode):
    cmd = [sys.executable, "-B", ROOT / "ww", "encode", "project.json", "--send", *cut["send"]]
    for expression in cut["events"][1:]:
        cmd += ["--also", expression]
    if mode == "lut4":
        cmd.append("--lut4")
    report = json.loads(run(folder, *cmd, "--out", mode, "--timeout", "540", "--synth", "--json"))
    replay = json.loads(run(folder, *cmd, "--replay", mode, "--timeout", "540", "--json"))
    require({**report, "mapping": None} == replay, "Freshly replayed report differs")
    return measurements(folder, cut, mode, report)


def measurements(folder, cut, mode, report):
    require(report["status"] == "exact" and report["proof"] == "rattle", "Uncertified channel")
    wd = folder / mode
    model = json.loads((wd / "channel.json").read_bytes())
    require(
        report["eda"]["simulated_rows"] == cut["rows"]
        and report["eda"]["yosys_sat_checks"] == 4
        and report["eda"]["raw_checked"],
        "Incomplete external checks",
    )
    require(
        model["events"] == cut["events"] and len(model["rows"]) == cut["rows"],
        "Different event contract or row count",
    )
    receipt = json.loads((wd / "proof.json").read_bytes())
    result = {k: report[k] for k in ("questions", "proof", "eda", "mapping")}
    result.update(
        kernel=receipt["kernel_sha256"],
        x_independent=report.get("x_independent", []),
        replayed=True,
        proof_bytes=(wd / "closed.ww").stat().st_size,
        proof_sha256=receipt["transcript_sha256"],
        channel_sv=digest((wd / "channel.sv").read_bytes()),
        raw_sv=digest((wd / "raw.sv").read_bytes()),
    )
    require(
        len(result["x_independent"])
        == sum(q["label"].startswith("No X can affect") for q in receipt["questions"]),
        "Unexpected X proof count",
    )
    if mode == "lut4":
        result["proposal"] = report["lut4"]
        model.pop("lut4")
    result["pair_lut4"] = sum(report["mapping"][k]["lut4"] for k in ("sender", "receiver"))
    return model, result


def mapped(bundle, result):
    wd = bundle.with_name(bundle.name + "-mapped")
    wd.mkdir()
    for f in ("channel.sv", "raw.sv", "channel_tb.sv"):
        (wd / f).write_bytes((bundle / f).read_bytes())
    # Recount primitives after flattening only the already mapped hierarchy.
    sources = []
    require(set(result["mapping"]) == {"raw", "sender", "receiver"}, "Missing block")
    for block, mapping in result["mapping"].items():
        rtl = "raw.sv" if block == "raw" else "channel.sv"
        script = (
            f"read_verilog -sv {rtl}; synth_ice40 -top ww_{block}; "
            "setattr -mod -unset keep_hierarchy; flatten; check -assert; "
            f"tee -o {block}.json stat -json; write_verilog -noattr {block}.v"
        )
        run(wd, "yosys", "-Q", "-p", script)
        cells = json.loads((wd / f"{block}.json").read_bytes())["design"]["num_cells_by_type"]
        primitives = {k: n for k, n in cells.items() if k != "$scopeinfo"}
        require(primitives == {"SB_LUT4": mapping["lut4"]}, f"{block} mapped cell count disagrees")
        sources.append(f"{block}.v")
    # Retain only the original interconnect between the two standalone blocks.
    wrapper = (wd / "channel.sv").read_text().split("module ww_channel(")
    require(len(wrapper) == 2, "Unexpected channel wrapper")
    (wd / "connect.sv").write_text("module ww_channel(" + wrapper[1])
    cells = Path(run(wd, "yosys-config", "--datdir").strip()) / "ice40/cells_sim.v"
    run(
        wd,
        "iverilog",
        "-g2012",
        "-DNO_ICE40_DEFAULT_ASSIGNMENTS",
        "-s",
        "ww_channel_tb",
        "-o",
        "mapped",
        cells,
        *sources,
        "connect.sv",
        "channel_tb.sv",
    )
    require("WIREWITNESS CHANNEL PASS" in run(wd, "vvp", "mapped").splitlines(), "Mapped simulation")
    result["mapped_simulated"] = True


def verify(folder, name, model, case):
    run(
        folder,
        "iverilog",
        "-g2012",
        "-s",
        "cut_tb",
        "-D" + name.upper(),
        "-o",
        "oracle",
        "upstream.v",
        HERE / "cut_tb.sv",
    )
    log = run(folder, "vvp", "oracle").splitlines()
    rows = [list(map(int, line.split()[1:])) for line in log if line.startswith("ROW ")]
    (folder / "upstream_rows.json").write_bytes(canonical(rows))
    require("CUT PASS" in log and len(rows) == len(model["rows"]), "Incomplete upstream rows")
    mismatches = sum(a != b for a, b in zip(rows, model["rows"], strict=True))
    require(mismatches == 0, f"Upstream differs on {mismatches}/{len(rows)} rows")
    # The full rectangle makes width independent of the search algorithm.
    nx, ny = 1 << len(model["sender"]), 1 << len(model["side"])
    require([(x, y) for x, y, _ in rows] == [divmod(i, ny) for i in range(nx * ny)], "Missing pair")
    signatures = [tuple(r[2] for r in rows[i : i + ny]) for i in range(0, len(rows), ny)]
    classes = len(set(signatures))
    necessary = [
        j
        for j in range(len(model["sender"]))
        if any(signatures[x] != signatures[x ^ (nx >> (j + 1))] for x in range(nx))
    ]
    require(
        model["raw"] == necessary and model["width"] == (classes - 1).bit_length(),
        "Independent width check failed",
    )
    codes = dict(model["encoder"])
    answers = {(c, y): e for c, y, e in model["decoder"]}
    require(all(answers.get((codes[x], y)) == e for x, y, e in rows), "Decoder failed")
    case["response_classes"] = classes
    case["upstream_rows_sha256"] = digest(canonical(rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=ROOT / "build/upstream")
    parser.add_argument(
        "--ordered",
        action="store_true",
        help="also rewrite state dispatch into checked ordered equality tests",
    )
    parser.add_argument("--original-uart", action="store_true", help="replay the failed prediction")
    parser.add_argument("--only", choices=("i2c_master", "i2c_slave", "axis_tap", "uart_tx"))
    args = parser.parse_args()
    frozen = (HERE / "cuts.json").read_bytes()
    require(digest(frozen) == PROTOCOL, "Input protocol changed")
    amended = (HERE / "amendment.json").read_bytes()
    require(
        digest(amended) == "5f7d444ac8d2f44fc8999de15688fb5d71579a7d70b075ad9742267e5608005a",
        "Amendment changed",
    )
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    cases = {}
    summary = {
        "cuts_sha256": PROTOCOL,
        "direct": not args.ordered,
        "original_uart": args.original_uart,
        "amendment_sha256": digest(amended),
        "yosys": run(out, "yosys", "-V").strip(),
        "iverilog": run(out, "iverilog", "-V").splitlines()[0],
        "cuts": cases,
    }
    for name, cut in json.loads(frozen)["cuts"].items():
        if args.only and args.only != name:
            continue
        if name == "uart_tx" and not args.original_uart:
            cut["events"][1] = json.loads(amended)["uart_tx_event_2"]
        print(f"Preparing {name}", flush=True)
        folder = out / name
        folder.mkdir()
        cases[name] = case = {"status": "inconclusive"}
        try:
            case.update(prepare(folder, args.cache, name, cut, not args.ordered))
            models = []
            for mode in ("mux", "lut4"):
                print(name, mode, flush=True)
                try:
                    model, case[mode] = generate(folder, cut, mode)
                    models.append(model)
                except (Error, OSError, ValueError, subprocess.TimeoutExpired) as exc:
                    case[mode] = {"error": str(exc)}
                    print(str(exc), flush=True)
            require(len(models) == 2 and models[0] == models[1], "Incomplete pair or changed labels")
            model = models[0]
            case.update(
                table_sha256=digest(canonical(model)),
                raw_bits=len(model["raw"]),
                encoded_bits=model["width"],
                rows=len(model["rows"]),
            )
            verify(folder, name, model, case)
            for mode in ("mux", "lut4"):
                mapped(folder / mode, case[mode])
            case["status"] = "checked"
        except (Error, OSError, ValueError, subprocess.TimeoutExpired) as exc:
            case["error"] = str(exc)
            print(str(exc), flush=True)
        (out / "results.json").write_text(json.dumps(summary, indent=2) + "\n")
    if any(c["status"] != "checked" for c in cases.values()):
        raise SystemExit(f"Incomplete comparison. See {out / 'results.json'}")


if __name__ == "__main__":
    main()
