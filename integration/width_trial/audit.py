"""Check that every advertised adapter case has a reproducible counterpart."""

import argparse
import json
from copy import deepcopy
from pathlib import Path
from statistics import median

from measure import FROZEN, HERE, VENDOR, WIDTHS, sha
from route import SEEDS, check


def read(path):
    return json.loads(path.read_bytes())


def times_removed(data):
    d = deepcopy(data)
    for result in d["cases"].values():
        check(result.pop("compile_ns") > 0, "No wall time")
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
        for kind in ["baseline", "installed"]:
            seeds = row[kind]["routes"]
            check(tuple(s["seed"] for s in seeds) == SEEDS, name)
            check(all(s["logic_cells"] > 0 and s["mhz"] > 0 for s in seeds), name)
            print(name, kind, "median MHz", median(s["mhz"] for s in seeds))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--study", type=Path, help="directory with regenerated trials")
    p.add_argument("--placement", type=Path, help="directory with regenerated routes")
    args = p.parse_args()
    current = read(HERE / "measured.json")
    routes = read(HERE / "routes.json")
    check_study(read(HERE / "frozen.json"), current)
    check_routes(routes, current)
    if args.study:
        check(
            times_removed(current) == times_removed(read(args.study / "results.json")),
            "Reports, simulations or transcript hashes changed",
        )
    if args.placement:
        check(routes == read(args.placement / "routes.json"), "Different mapping or timing")


if __name__ == "__main__":
    main()
