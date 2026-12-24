#!/usr/bin/env python3
"""Check the SPI map subjects and report median standalone placement estimates."""

import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SPI = ROOT / "integration/spi"
MAPPED = ROOT / "benchmarks/residual"


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def check(report):
    record = read(SPI / "results.json")["results"]
    cases = read(SPI / "protocol.json")["cases"]
    require(
        report["part"] == "iCE40-HX8K-CT256"
        and report["target_mhz"] == 48
        and report["pin_constraints"] is False
        and report["protocol_sha256"] == sha(SPI / "protocol.json") == record["protocol_sha256"]
        and report["hand_sha256"] == sha(SPI / "hand.sv") == record["inputs"]["hand.sv"]
        and report["driver_sha256"] == sha(HERE / "route.py")
        and report["checker_sha256"] == sha(MAPPED / "mapped.py"),
        "Different protocol, driver, hand control or mapping checker",
    )
    require(
        set(report["cases"]) == set(cases) and report["fallback"] == {"last_pair": {"counter": "min"}},
        "Different cases or fallback",
    )
    library = read(MAPPED / "mapped-results.json")["cases"]["axil_d1"]["monitor"]["cells_sim_sha256"]
    for name, spec in cases.items():
        subjects = record["cases"][name]
        variants = ["shift", "min"] + ([] if name == "last_pair" else ["counter"]) + ["hand"]
        require(set(report["cases"][name]) == set(variants), "Missing or extra placement")
        for kind in variants:
            key = f"{name} {kind}"
            row = report["cases"][name][kind]
            high = None
            if kind == "hand":
                cells = subjects["hand"]["cells"]
                if name != "last_pair":
                    high = (1 << spec["expected"]["hand_bits"]) - 1
            else:
                cells = subjects[kind]["mapping"]["cells"]
                require(row["source_sha256"] == subjects[kind]["sha256"]["monitor.sv"], f"RTL {key}")
                if kind != "shift":
                    high = (1 << spec["expected"]["data_bits"]) - 1
            require(
                row["cells"] == cells
                and row["cells_sim_sha256"] == library
                and row["after_sampled_clear"] == "inductive"
                and row["highest_linked_code"] == high
                and row["detected_faults"] == ["frozen_sticky", "valid_1", "alarm_0", "alarm_x"],
                f"Changed check results for {key}",
            )
            runs = row["routes"]
            require([r["seed"] for r in runs] == [1, 7, 29], f"Seeds {key}")
            for r in runs:
                require(
                    r["io"] == (6 if name == "overdue" else 7)
                    and 0 < r["logic_cells"] <= 7680
                    and 0 <= r["global_buffers"] <= 8
                    and math.isfinite(r["clock_mhz"])
                    and r["clock_mhz"] > 0,
                    f"Placement {key}",
                )
            print(
                f"{key:18} {median(r['logic_cells'] for r in runs):3} cells {median(r['clock_mhz'] for r in runs):6.1f} MHz"
            )


def stable(report):
    result = json.loads(json.dumps(report))
    result.pop("yosys")
    result.pop("nextpnr")
    for case in result["cases"].values():
        for row in case.values():
            for route in row["routes"]:
                route.pop("clock_mhz")
    return json.dumps(result, sort_keys=True, allow_nan=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", type=Path, help="fresh route.py JSON")
    args = parser.parse_args()
    baseline = read(HERE / "routes.json")
    check(baseline)
    if args.compare:
        fresh = read(args.compare)
        check(fresh)
        require(stable(baseline) == stable(fresh), "Different mapped subjects, proofs or cell counts")
