"""Generate a controller, capture its actual tap bus, and replay a missing bit."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WW = [sys.executable, str(ROOT / "ww")]
TIME = 420


def cli(*args):
    return subprocess.check_output([*WW, *args], text=True, timeout=TIME)


def check(out):
    project = out / "project.json"
    monitor = out / "monitor"
    cli("init", out, "--example", "dispatch")
    args = ["horizon", project, "--timeout", "240", "--json"]
    built = json.loads(cli(*args, "--implement", "1", "--compact", "-o", monitor))
    assert built["monitor"]["pins"] == [
        {"index": 0, "net": "offer", "oldest": 1},
        {"index": 1, "net": "sent", "oldest": 0},
    ]
    assert built["compact"]["joint_certificate"] and built["proof"] == "rattle"
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-s",
            "tb",
            "-o",
            "run",
            "dispatch.sv",
            "monitor/monitor.sv",
            "monitor/instrumented.sv",
            HERE / "capture_tb.sv",
        ],
        cwd=out,
        timeout=60,
        check=True,
    )
    sim = subprocess.check_output(["vvp", "run"], cwd=out, text=True, timeout=60)
    assert "PASS dispatch" in sim.splitlines()
    signals = [
        list(map(int, row.split()[1:])) for row in sim.splitlines() if row.startswith("SAMPLE ")
    ]
    assert [r[0] for r in signals] == list(range(8))
    args = [
        "scan",
        project,
        out / "dispatch.vcd",
        "--from-horizon",
        monitor,
        "--reset-net",
        "tb.rst",
        "--scope",
        "tb",
        "--anchor",
        "reset",
        "--skip",
        "1",
        "--at",
        "0",
        "--timeout",
        "240",
        "--json",
    ]
    reference = None
    summary = {}
    for name in ("dut.ww_taps", "ascending", "shifted", "obscured"):
        tag = out / name
        command = [*args, "--tap-bus", "tb." + name]
        verdict = json.loads(cli(*command, "-o", tag))
        assert verdict["proof"] == "rattle"
        rows = (tag / "timeline.csv").read_text()
        if name == "dut.ww_taps":
            reference = rows
        if name == "obscured":
            f = verdict["focus"]
            assert f["verdict"] == "ambiguous" and f["single_reads"] == 12
            assert {"signal": "sent", "sample": 1, "failure_if": 0} in f["nearest"]
        else:
            assert rows == reference
        if name in ("dut.ww_taps", "obscured"):
            assert json.loads(cli(*command, "--replay", tag)) == verdict
        timeline = list(csv.DictReader(rows.splitlines()))
        assert len(timeline) == len(signals)
        for row, (t, hit, valid, alarm, sticky) in zip(timeline, signals, strict=True):
            if t == 0 and name == "obscured":
                continue
            assert row["verdict"] == ("failure" if hit else "clear")
            assert int(row["decided_at"]) <= t + 1
            if t + 1 < len(signals):
                assert signals[t + 1][2:4] == [1, hit]
        summary[name] = {
            "verdict": verdict["focus"]["verdict"],
            "decision": verdict["focus"]["decided_at"],
            "questions": verdict["questions"],
            "mapping": verdict["settings"]["map"],
        }
    print(json.dumps(summary, sort_keys=True, indent=2))
    (out / "summary.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists() or not __debug__:
        parser.error("Use a fresh directory and Python without -O")
    check(args.out.resolve())
