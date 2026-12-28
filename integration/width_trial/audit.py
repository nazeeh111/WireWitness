"""Check that every advertised adapter case has a reproducible counterpart."""

import argparse
import sys
from collections import Counter
from copy import deepcopy
from pathlib import Path
from statistics import median

from measure import FROZEN, HERE, VENDOR, WIDTHS, sha
from route import PROBE, SEEDS, check, lut_cones, report_name, structure, summarize

sys.path.insert(0, str(HERE.parents[1] / "tools"))
from trial_receipts import compare_cases, producers
from trial_receipts import read_receipts as read


def times_removed(data):
    d = deepcopy(data)
    for result in d["cases"].values():
        wall = result.pop("compile_ns")
        check(type(wall) is int and wall > 0, "No wall time")
    return d


def check_study(previous, current):
    expected = {f"{a}x{b}/{f}" for a, b in WIDTHS for f in ("cube", "boolean")}
    check(previous["compiler"] == FROZEN, "Different baseline")
    check(expected == set(previous["cases"]) == set(current["cases"]), "Missing width trial")
    check(previous["inputs"] == current["inputs"], "Changed holdout inputs")
    check(current["inputs"]["axis_adapter.v"] == VENDOR, "Unpinned adapter")
    for filename in ["PROTOCOL.md", "axis_adapter.v", "adapter.sv", "project.json"]:
        check(
            current["inputs"][filename] == sha((HERE / filename).read_bytes()), f"Changed {filename}"
        )
    for filename in ["sim.sv", "verify.py", "measure.py"]:
        check(
            current["harness"][filename] == sha((HERE / filename).read_bytes()), f"Changed {filename}"
        )
    for name in sorted(expected):
        old = previous["cases"][name]
        case = current["cases"][name]
        check(
            old["exit"] == 2 and old["outcome"] == "rejected" and "$error" in old["diagnostic"], name
        )
        check(case["exit"] == 0 and case["outcome"] == "checked", name)
        dims, family = name.split("/")
        r = case["report"]
        s = case["simulation"]
        direct, sticky = r["raw_edges"], r["sticky_edges"]
        chosen = {f"alarm/{i}" for i in direct} | {f"sticky/{i}" for i in sticky}
        check(set(s["wrong_if_omitted"]) == chosen and min(s["wrong_if_omitted"].values()) > 0, name)
        check(s[family + "_pass"] == 1 and s["legal_words"] == r["legal_words"], name)
        check(s["random"]["cycles"] == 8192 and s["random"]["seed"] == "c95ed218", name)
        check(s["inversion_rejected"] and s["drive_edges"] == r["clocks"], name)
        check(r["clock_optimal"] and r["clocks"] == r["clock_lower"], name)
        check(r["read_optimal"] and len(chosen) == r["read_lower"] == len(r["separated_flips"]), name)
        check(len(direct) == r["minimum_raw"] == r["clock_bound_at_raw"], name)
        check(r["pins_lsb"] == ["m_ready", "m_valid", "s_ready", "s_valid"], name)
        check(
            r["eda"]["observer_equivalence"]["pin_bits"] == 4
            and r["eda"]["dut_preservation"]["tap_bus_bits"] == 4,
            name,
        )
        check(case["transcript_bytes"] > 0 and case["questions"] > 0, name)
        check((case["normalization"] is None) == (dims == "8x8"), name)
        check(r["alarm_words"] == ([] if dims == "8x8" else [14]), name)
        print(
            name,
            f"{r['states']} states, {len(direct)} raw, {len(chosen)} readings, {r['clocks']} clocks",
        )


def check_routes(routes, current):
    check(routes["driver"] == sha((HERE / "route.py").read_bytes()), "Changed mapping script")
    check(routes["part"] == "hx8k-ct256" and routes["target_mhz"] == 48, "Unexpected device")
    check(set(routes["designs"]) == {"8x64", "64x8"}, "Missing mapped converter")
    for name, row in routes["designs"].items():
        for f in ["axis_adapter.v", "adapter.sv"]:
            check(row["hashes"][f] == current["inputs"][f], f"Wrong mapped {f}")
        for family in ["cube", "boolean"]:
            check(
                row["hashes"]["monitor.sv"] == current["cases"][name + "/" + family]["monitor_sha256"],
                name,
            )
        check(row["installed"]["pins"] == row["baseline"]["pins"] + 3, name)
        check(row["fixed"]["pins"] == row["installed"]["pins"], name)
        monitor = row["fixed"]["observer"]
        check(row["fixed"]["lut4"] == row["baseline"]["lut4"] + monitor["SB_LUT4"], name)
        check(row["fixed"]["flops"] == row["baseline"]["flops"] + monitor["SB_DFFESR"], name)
        check(
            row["lut_cones"]["baseline"]["data_only"] == row["lut_cones"]["fixed"]["data_only"], name
        )
        for kind in ["baseline", "fixed", "installed"]:
            seeds = row[kind]["routes"]
            check(tuple(s["seed"] for s in seeds) == SEEDS, name)
            check(all(s["logic_cells"] > 0 and s["mhz"] > 0 for s in seeds), name)
            print(name, kind, "median MHz", median(s["mhz"] for s in seeds))


def check_placement(folder, row):
    """Recompute every published metric from the files produced for this run."""
    for name, expected in row["hashes"].items():
        check(sha((folder / name).read_bytes()) == expected, f"Different mapped {name}")
    monitor = read(folder / "monitor.json")["modules"]["ww_monitor"]
    for arm, graph, script in (
        ("baseline", "baseline.json", "baseline-map.ys"),
        ("fixed", "fixed-net.json", "link.ys"),
        ("installed", "net.json", "map.ys"),
    ):
        recorded = row[arm]
        top = recorded["top"]
        module = read(folder / graph)["modules"][top]
        reports = [read(folder / report_name(arm, seed)) for seed in SEEDS]
        actual = summarize(module, top, (folder / script).read_text(), reports, recorded["pins"])
        if arm == "fixed":
            actual["observer"] = dict(Counter(c["type"] for c in monitor["cells"].values()))
        check(actual == recorded, f"Mapped graph or routing results changed for {arm}")
        check(lut_cones(folder / graph, top) == row["lut_cones"][arm], f"Different {arm} LUT cones")
    mutations(folder)


def check_table(routes):
    """Check each number in the reader-facing routing table."""
    text = (HERE / "README.md").read_text()
    labels = {"baseline": "Baseline", "installed": "Joint", "fixed": "Fixed graph"}
    for name, row in routes["designs"].items():
        for kind, heading in labels.items():
            data = row[kind]
            seeds = data["routes"]
            rates = [r["mhz"] for r in seeds]
            (cells,) = {r["logic_cells"] for r in seeds}
            columns = [
                name.replace("x", "→"),
                heading,
                data["lut4"],
                data["flops"],
                data["pins"],
                cells,
                " / ".join(f"{r:.3f}" for r in rates),
                f"{median(rates):.3f}",
            ]
            check(
                text.count("| " + " | ".join(map(str, columns)) + " |") == 1,
                f"Route table mismatch for {name}/{kind}",
            )
            check(
                data["ram"] == 0 and all(r["global_buffers"] == 2 for r in seeds),
                "Mapped hardware summary changed",
            )
    wider = routes["designs"]["8x64"]["lut_cones"]
    check([wider[k]["data_only"] for k in labels] == [80, 72, 80], "Data-only LUT comparison")


def mutations(folder):
    """Perturb each component and the connection, including a cross-component short."""
    dut = read(folder / "baseline.json")["modules"]["adapter"]
    monitor = read(folder / "monitor.json")["modules"]["ww_monitor"]
    good = read(folder / "fixed-net.json")["modules"]["ww_attached"]
    structure(dut, monitor, good)

    def wires(cells, prefix):
        return {
            i
            for n, c in cells.items()
            if n.startswith(prefix)
            for pins in c["connections"].values()
            for i in pins
            if type(i) is int
        }

    for tag in ("lut", "tie", "reset", "probe", "output", "extra", "init", "short", "offset", "upto"):
        changed = deepcopy(good)
        cells, ports = changed["cells"], changed["ports"]
        lut = next(
            c for n, c in cells.items() if n.startswith("ww_subject.") and c["type"] == "SB_LUT4"
        )
        if tag == "lut":
            v = lut["parameters"]["LUT_INIT"]
            lut["parameters"]["LUT_INIT"] = str(int(v[0]) ^ 1) + v[1:]
        elif tag == "tie":
            lut["connections"]["I1"] = ports["clk"]["bits"]
        elif tag == "reset":
            cell = next(
                c
                for n, c in cells.items()
                if n.startswith("ww_observer.") and c["type"] == "SB_DFFESR"
            )
            cell["connections"]["R"] = ports["clk"]["bits"]
        elif tag == "output":
            a, b = ports["ww_sticky"], ports["ww_valid"]
            a["bits"], b["bits"] = b["bits"], a["bits"]
        elif tag in ("offset", "upto"):
            data = ports["m_data"]
            data[tag] = 1 - data.get(tag, 0)
        elif tag == "extra":
            cells["extra"] = lut
        elif tag == "init":
            changed["netnames"]["m_ready"]["attributes"]["init"] = "0"
        else:
            if tag == "short":
                top = {i for p in ports.values() for i in p["bits"]}
                old = min(wires(cells, "ww_observer.") - top)
                new = min(wires(cells, "ww_subject.") - top)
                remap = {old: new}
            else:
                u, v = (ports[n]["bits"][0] for n in PROBE[:2])
                remap = {u: v, v: u}
            for n, c in cells.items():
                if n.startswith("ww_observer."):
                    for pin, bits in c["connections"].items():
                        c["connections"][pin] = [remap.get(i, i) for i in bits]
        try:
            structure(dut, monitor, changed)
        except ValueError:
            continue
        raise ValueError(f"Accepted broken mapping {tag}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--study", type=Path, help="directory with regenerated trials")
    p.add_argument("--placement", type=Path, help="directory with regenerated routes")
    args = p.parse_args()
    current = read(HERE / "measured.json")
    routes = read(HERE / "routes.json")
    check_study(read(HERE / "frozen.json"), current)
    check_routes(routes, current)
    check_table(routes)
    if args.study:
        compare_cases(
            times_removed(current), times_removed(read(args.study / "results.json")), producers()
        )
    if args.placement:
        check(routes == read(args.placement / "routes.json"), "Different mapping or timing")
        for name in routes["designs"]:
            check_placement(args.placement / name, routes["designs"][name])


if __name__ == "__main__":
    main()
