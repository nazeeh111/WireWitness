#!/usr/bin/env python3
"""Run the registered SERV builds and replay each native export."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PROJECTS = ("advance", "complete", "stray")
MODES = {
    "plan": (None, ()),
    "legal": (4, ("--legal-data",)),
    "ram": (64, ("--delay-ram",)),
    "block3": (64, ("--pulse-block", "3")),
    "block4": (64, ("--pulse-block", "4")),
}


def trials():
    for kind, (delay, flags) in MODES.items():
        names = {"block3": ("advance", "complete"), "block4": ("complete",)}.get(kind, PROJECTS)
        for name in names:
            yield name + "-" + kind, name, delay, flags


def hash_file(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def save(p, result):
    p.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")


def invoke(command):
    start = time.monotonic_ns()
    job = subprocess.run(command, capture_output=True, text=True, timeout=1800, check=False)
    return job, time.monotonic_ns() - start


def compile_one(ww, folder, name, delay, flags):
    args = [sys.executable, "-B", ww, "horizon", HERE / (name + ".json"), "--json", "--timeout", "480"]
    build = ["--lookback", "finite"]
    if delay:
        build.extend(["--implement", str(delay), *flags, "--synth"])
    job, elapsed = invoke([*args, *build, "-o", folder])
    record = {"compile_ns": elapsed, "exit": job.returncode}
    if job.returncode:
        record["status"] = (
            "limit" if job.returncode == 3 and job.stderr.startswith("Limit reached") else "error"
        )
        record["reason"] = job.stderr.strip()[-1500:]
        return record
    report = json.loads(job.stdout)
    require(report == json.loads((folder / "report.json").read_bytes()), "Different report on disk")
    require(report["proof"] == "rattle", "Unverified export")
    replay, elapsed = invoke([*args, "--replay", folder])
    require(replay.returncode == 0, replay.stderr[-1200:])
    require(json.loads(replay.stdout) == {**report, "mapping": None}, "Different report after replay")
    proof = json.loads((folder / "proof.json").read_bytes())
    names = ["horizon.json", "closed.ww"]
    if delay:
        names.extend(["monitor.sv", "attached.sv", "instrumented.sv"])
    record.update(
        status="replayed",
        replay_ns=elapsed,
        questions=report["questions"],
        checker=proof["kernel_sha256"],
        binding=report["binding"],
        states=report["control"]["states"],
        moves=report["control"]["moves"],
        bands=[
            {k: b[k] for k in ("start", "end", "cost", "minimum_history", "pins")}
            for b in report["bands"]
        ],
        monitor=report["monitor"],
        mapping=report["mapping"],
        eda=report["eda"],
        sha256={k: hash_file(folder / k) for k in names},
    )
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ww", type=Path, default=ROOT / "ww")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--stray-only", action="store_true", help="Revisit just the original RAM limit"
    )
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    result = {
        "inputs": {
            p.name: hash_file(p)
            for p in sorted(HERE.iterdir())
            if p.name in ("serv_aligner.v", "LICENSE", "README.md", *(n + ".json" for n in PROJECTS))
        },
        "trials": {},
    }
    for key, name, delay, flags in trials():
        if args.stray_only and key != "stray-ram":
            continue
        print("Start", key, flush=True)
        record = compile_one(args.ww.resolve(), args.out / key, name, delay, flags)
        result["trials"][key] = record
        save(args.out / "results.json", result)
        print(key, record["status"], record.get("reason") or record.get("questions"), flush=True)
    require(
        all(q["status"] != "error" for q in result["trials"].values()), "Unexpected command failure"
    )


if __name__ == "__main__":
    main()
