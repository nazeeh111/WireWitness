#!/usr/bin/env python3
"""Bind three window benchmarks to real exports from the public CLI."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from time import monotonic_ns

from oracle import require
from workloads import cases

ROOT = Path(__file__).resolve().parents[2]


def read(f):
    return json.loads(f.read_bytes())


def artifacts(path, info):
    model = read(path / ("horizon.json" if (path / "horizon.json").exists() else "experiment.json"))
    d = model.get("compact", model)["detector"]
    pins = info["monitor"]["pins"] if "monitor" in info else info["pins"]
    return d, pins


def run_case(name, command, project, flags, out):
    tag = out / name
    print(name, flush=True)
    entry = {}
    args = [
        sys.executable,
        "-B",
        str(ROOT / "ww"),
        command,
        str(project),
        "--timeout",
        "600",
        "--json",
    ]

    def execute(what, cmd):
        start = monotonic_ns()
        answer = subprocess.run(
            cmd, cwd=ROOT, check=True, capture_output=True, text=True, timeout=1500
        )
        entry[what + "_ns"] = monotonic_ns() - start
        return json.loads(answer.stdout)

    info = execute("build", [*args, *flags, "--min-data", "--synth", "-o", str(tag)])
    if command == "horizon":
        replay = [*args, "--replay", str(tag)]
    else:
        replay = [
            sys.executable,
            "-B",
            str(ROOT / "ww"),
            "verify",
            str(project),
            str(tag),
            "--full-model",
            "--json",
            "--timeout",
            "600",
        ]
    checked = execute("replay", replay)
    require(info == read(tag / "report.json"), "CLI and file reports differ")
    require(
        info["proof"] == "rattle" and info["eda"]["state_relation"] == "all_binary_transitions",
        "Missing checks",
    )
    entry["mapping"] = info.pop("mapping")
    require(checked.pop("mapping") is None and checked == info, "Different replay")
    entry.update(
        questions=info["questions"] if command == "horizon" else len(info["proof_questions"]),
        eda=info["eda"],
    )
    d, pins = artifacts(tag, info)
    example = next(c for c in cases() if c["name"] == name)
    require(pins == example["pins"] and d == example["detector"], "Different detector or input order")
    m = info["monitor"] if "monitor" in info else info["memory"]
    require(m["data_states"] == example["expected"], "Unexpected data-state count")
    entry["states"] = m["data_states"]
    entry["data_bits"] = m["data_bits"]
    entry["sha256"] = {
        k: hashlib.sha256((tag / k).read_bytes()).hexdigest()
        for k in ("closed.ww", "monitor.sv", "reference.sv", "relation.sv")
    }
    return entry


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    case = read(ROOT / "benchmarks/horizon/protocol.json")["cases"]["bypass"]
    rtl = ROOT / case["file"]
    project = out / "filter.wwproj"
    project.write_text(
        json.dumps(
            {
                "format": "wirewitness.project/1",
                "config": case["project"],
                "sources": {rtl.name: rtl.read_text()},
            }
        )
    )
    fixed = ["--lookback", "finite", "--implement"]
    records = [
        ("filter_rise", "horizon", project, [*fixed, "0"]),
        ("axil_d1", "horizon", ROOT / "integration/axil_write/payload.json", [*fixed, "1"]),
        ("qualify64", "build", ROOT / "src/wirewitness/examples/qualifier.json", ["--full-model"]),
    ]
    result = {
        name: run_case(name, command, source, flags, out) for name, command, source, flags in records
    }
    (out / "profiles.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
