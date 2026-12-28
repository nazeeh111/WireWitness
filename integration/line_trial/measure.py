"""Acquire all four Project F cases in registered order. Preserve failed attempts."""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import time
from pathlib import Path

import induction
import model
import simulate

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def save(path, record):
    with path.open("x") as f:
        f.write(json.dumps(record, sort_keys=True, indent=2) + "\n")


def source_checks(work):
    traces = model.representatives()
    outputs = {}
    for key in ("source", "inverted"):
        (work / key).mkdir()
        outputs[key] = simulate.check(work / key, traces, invert=key == "inverted")
    outputs["induction"] = induction.check(work)
    return outputs


def invoke(command, env, logs):
    start = time.perf_counter_ns()
    try:
        completed = subprocess.run(command, capture_output=True, timeout=600, env=env, check=False)
        code, stdout, stderr = completed.returncode, completed.stdout, completed.stderr
    except subprocess.TimeoutExpired as e:
        code, stdout, stderr = "timeout", e.stdout or b"", e.stderr or b""
    elapsed = time.perf_counter_ns() - start
    row = {"outcome": code, "elapsed_ns": elapsed}
    for k, data in (("stdout", stdout), ("stderr", stderr)):
        row[k] = model.sha(data)
        logs[row[k]] = data.decode()
    return row


def version(tool):
    command = [tool, "--version" if tool == "z3" else "-V"]
    result = subprocess.run(command, capture_output=True, timeout=30, check=True)
    return (result.stdout or result.stderr).decode().splitlines()[0]


def measure(work, compiler, checkers):
    """The compiler, both binaries and RTL have separate identities."""
    spec = model.inputs()
    checkers = {name: checkers / ("wirewitness-" + name) for name in ("kernel", "replay")}
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env.pop("WIREWITNESS_RUNNER", None)
    for name, path in checkers.items():
        env["WIREWITNESS_" + name.upper()] = str(path)
    ww = compiler / "ww"
    results = {
        "protocol": spec["registration"]["sha256"],
        "inputs": spec["sha256"],
        "checkers": {k: model.sha(p.read_bytes()) for k, p in checkers.items()},
        "tools": {k: version(k) for k in ("yosys", "z3", "iverilog", "vvp")},
        "logs": {},
        "cases": {},
    }
    for event, family in model.CASES:
        key = f"{event}-{family}"
        folder = work / key
        cfg = HERE / (event + ".json")
        commands = {
            "trial": [
                ww,
                "trial",
                cfg,
                "--family",
                family,
                "--keep-pins",
                "--drive-limit",
                "100000",
                "--timeout",
                "300",
                "--json",
                "-o",
                folder,
            ],
            "project": [ww, "trial", cfg, "--replay", folder, "--timeout", "300", "--json"],
            "bytes": [ww, "replay", folder / "closed.ww", "--json"],
        }
        item = results["cases"][key] = {}
        for stage, args in commands.items():
            if stage != "trial" and item["trial"]["outcome"] != 0:
                item[stage] = {"outcome": "no bundle"}
                continue
            receipt = invoke(args, env, results["logs"])
            item[stage] = receipt
            print(key, stage, receipt["outcome"], flush=True)
        if folder.is_dir():
            item["artifacts"] = {
                p.name: model.sha(p.read_bytes()) for p in sorted(folder.iterdir()) if p.is_file()
            }
    for k, path in checkers.items():
        model.check(results["checkers"][k] == model.sha(path.read_bytes()), "Checker changed")
    model.inputs()
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--compiler", type=Path, default=ROOT, help="trusted source tree containing ww")
    p.add_argument("--checkers", type=Path, default=ROOT / "build")
    args = p.parse_args()
    work = args.out.resolve()
    work.mkdir(parents=True)
    # The independent predictions are fixed before consulting compiler results.
    signal.alarm(600)
    try:
        oracle = model.compute()
    finally:
        signal.alarm(0)
    model.check(oracle == json.loads((HERE / "oracle.json").read_bytes()), "Changed oracle")
    controls = source_checks(work)
    model.check(controls == json.loads((HERE / "source.json").read_bytes()), "Changed projection")
    save(work / "source.json", controls)
    record = measure(work, args.compiler.resolve(), args.checkers.resolve())
    save(work / "contact.json", record)


if __name__ == "__main__":
    main()
