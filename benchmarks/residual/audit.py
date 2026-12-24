#!/usr/bin/env python3
"""Recompute the eight reference results and compare exact subjects of fresh checks."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
from pathlib import Path

from oracle import build, require
from workloads import cases

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PAIRS = {"axil": "axil_d1", "filter": "filter_rise"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def proof(record, profile):
    require(
        record["kernels"] == ["new", "proved"] and not record["axioms"] and not record["extensions"],
        "Incomplete proof receipt",
    )
    require(len(record["statements"]) == 33, "Unexpected claim list")
    for key in ("width", "optimum", "unchanged", "wired"):
        require(key in record["statements"], f"Missing {key}")
    for path, digest in record["imports"].items():
        require(sha((ROOT / path).read_bytes()) == digest, f"Changed {path}")
    for key in ("monitor.sv", "reference.sv"):
        require(record["inputs"]["residual"][key] == profile["sha256"][key], f"Unbound {key}")


def stable_proof(r):
    # A bundle manifest also binds the report, which includes EDA diagnostics,
    # as well as the checker build, and the interactive viewer. Only compare
    # the exact quoted subjects and the resulting proof content here.
    r = json.loads(json.dumps(r))
    r.pop("antt")
    r.pop("antt-core")
    for key in ("report.json", "manifest"):
        r["inputs"]["residual"].pop(key)
    return r


def verify(folder=None):
    raw = read(HERE / "results.json")
    study = raw["study"]
    require(study["checker"] == raw["tools"]["checker_sha256"], "Different historical checker")
    require(len(study["results"]) == len(cases()), "Lost measured workload")
    profiles = raw["profiles"]
    compare = None
    if folder is not None:
        compare = read(folder / "comparison/results.json")["results"]
        require(len(compare) == len(study["results"]), "Different workload count")
        fresh = read(folder / "profiles.json")
        for name, given in profiles.items():
            for key in ("states", "data_bits", "questions", "sha256", "eda"):
                require(given[key] == fresh[name][key], f"Changed CLI evidence {name} {key}")
    for label, name in PAIRS.items():
        receipt = raw[label]
        proof(receipt, profiles[name])
        if folder is not None:
            actual = read(folder / (label + "-proof.json"))
            proof(actual, fresh[name])
            require(stable_proof(actual) == stable_proof(receipt), f"Changed {name} proof")
    for i, c in enumerate(cases()):
        ref = build(c)
        row = study["results"][i]
        name = row["name"]
        for key in (
            "name",
            "raw_states",
            "raw_bits",
            "current_classes",
            "states",
            "data_bits",
            "pairs",
            "fill_bits",
            "saved_bits",
        ):
            require(row[key] == ref[key], f"Disagreement with oracle {name} {key}")
        expected = ref["states"] * len(ref["table"][0]) * (ref["fill"] + 4)
        require(
            row["tests"] + 1 == ref["states"] and row["simulated_edges"] == expected,
            f"Counts changed {name}",
        )
        if name in profiles:
            require(ref["states"] == profiles[name]["states"], f"State count {name}")
            for f in ("reference.sv", "monitor.sv"):
                require(
                    profiles[name]["sha256"][f] == row["sha256"][f],
                    f"CLI and benchmark RTL differ {name}",
                )
        if compare is not None:
            for key in (
                "name",
                "sha256",
                "states",
                "gates",
                "leaves",
                "proof_bytes",
                "simulated_edges",
                "yosys_step_checks",
            ):
                require(compare[i][key] == row[key], f"Changed {name} {key}")
        print(
            f"{name:16} {ref['states']:3} states, {ref['raw_bits']:3} → {ref['data_bits']} data bits",
            end="",
        )
        for method in ("shift", "encoded"):
            data = row["maps"][method]
            require([j["route"]["seed"] for j in data] == [1, 7, 29], "Wrong seeds")
            for sample in data:
                route = sample["route"]
                require(
                    route["part"] == "iCE40-HX8K-CT256"
                    and not route["pin_constraints"]
                    and route["target_mhz"] == 48
                    and len(route["clock_mhz"]) == 1,
                    "Different timing scope",
                )
                require(sample["cells"] == data[0]["cells"], "Different map")
            cells = statistics.median(x["route"]["logic_cells"] for x in data)
            rate = statistics.median(next(iter(x["route"]["clock_mhz"].values())) for x in data)
            print(f" · {method} {cells} cells {rate:.1f} MHz", end="")
        print()
    print("Independent reference counts and recorded subjects match.")
    if compare is not None:
        print("Fresh native transcripts, paired hardware and both AnTT receipts match.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", type=Path, help="fresh memory-study and memory-proof directory")
    verify(parser.parse_args().compare)
