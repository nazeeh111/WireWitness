#!/usr/bin/env python3
"""Check the counter study against its inputs and optionally compare a fresh Linux run."""

import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RECORDED = "7ad36b34f14db43041d4ed5369da88535cfdc50153517da9c6f0cf294d66cb0b"


def need(ok, why):
    if not ok:
        raise SystemExit(why)


def normalized(raw):
    """Ignore host and timing variation but retain all logic and proof comparisons."""
    study = json.loads(raw)
    need(study["format"] == "wirewitness.recurrence/1", "Wrong report format")
    tools = study.pop("tools")
    for key in ("abc", "yosys", "z3", "kernel", "nextpnr", "iverilog", "vvp"):
        need(tools[key], f"No version information for {key}")
    cases = study["cases"]
    need(set(cases) == {"fifo4", "fifo8", "fifo16", "phase", "ibex"}, "Incomplete comparison")
    for name, pair in cases.items():
        for label in ("table", "recurrence"):
            row = pair[label]
            durations = row.pop("wall_ms")
            need(
                row["native_replayed"]
                and row["source_step_checks"] == 2
                and row["mapped_simulation"]
                and row["mapped_step_checks"] == 2
                and len(row["closed_sha256"]) == 64
                and set(durations) == {"compile", "native", "replay", "source_eda", "save"}
                and min(durations.values()) >= 0,
                f"Missing verification on {name} {label}",
            )
        bits = len(pair["pins"]) + (pair["states"] - 1).bit_length() + 2
        need(
            pair["table"]["native_questions"] + 1 == pair["recurrence"]["native_questions"]
            and pair["miter"]["free"] == bits
            and pair["miter"]["leaves"] > 1,
            f"Missing all-code proof on {name}",
        )
    integrated = cases["fifo8"]["fifo"]
    need(
        integrated["simulation"]["cycles"] == 286547
        and integrated["hold_on_both"]["mapped_counterexample_frame"] == 10
        and integrated["hold_on_both"]["cycle"] == 9,
        "Missing queue test or fault",
    )
    variants = integrated["designs"]
    need(set(variants) == {"bare", "hand", "table", "recurrence"}, "Missing FIFO variant")
    for key, design in variants.items():
        need(key == "bare" or design["mapped_pdr"] == "proved", f"Missing PDR result on {key}")
        need([r["seed"] for r in design["routes"]] == [1, 2, 3], "Incomplete layouts")
        for route in design["routes"]:
            need(route.pop("mhz") > 0, f"Missing timing estimate on {key}")
    return study


def audit(compare=None):
    data = (HERE / "results.json").read_bytes()
    need(hashlib.sha256(data).hexdigest() == RECORDED, "Changed Linux measurement")
    published = normalized(data)
    for path, want in published["inputs"].items():
        need(hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == want, f"Changed {path}")
    if compare:
        fresh = normalized(compare.read_bytes())
        need(fresh == published, "Different proof, logic, simulation or integration result")
    print("Records agree for five observer pairs, twenty mapped SAT checks and twelve FIFO layouts.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", type=Path)
    audit(parser.parse_args().compare)
