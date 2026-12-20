#!/usr/bin/env python3
"""Run the actual scan and native replay against every simulated AXI capture."""

import argparse
import json
from pathlib import Path

from axis_scan import HERE, check, compare, sha, stimuli

from wirewitness.capture import options
from wirewitness.engine import Project, write_files
from wirewitness.scan import Scan
from wirewitness.spec import load_project

TIME = 600


def score_reads(report, truth, names):
    """Compare both the count and the orientation of every guaranteed reading."""
    focus = report["focus"]
    observed = {
        (names[row["signal"]] + str(row["sample"]), row["failure_if"]) for row in focus["nearest"]
    }
    expected = {(bit, 1) for bit in truth["event_equals_bit"]}
    expected |= {(bit, 0) for bit in truth["event_equals_complement"]}
    check(
        focus["opposed_through"] == truth["prefix_length"] - 1
        and observed == expected
        and focus["single_reads"] == len(observed) == len(focus["nearest"]),
        f"Different usable readings for target {truth['target']}",
    )
    return bool(expected)


def assess(oracle, track, out):
    project = Project(*load_project(oracle / "project.json"), seconds=TIME)
    settings = options(project.spec, "axis_bench.probe", skip=1, reset="axis_bench.probe.rst")
    config = json.loads((HERE / "protocol.json").read_bytes())
    names = {v: k for k, v in config["pins"].items()}
    extra = json.loads((HERE / "single_reads.json").read_bytes())
    out.mkdir(parents=True, exist_ok=False)
    reports = {}
    read_targets = solved = 0
    check(
        (oracle / "expected.csv").read_bytes() == (HERE / "expected.csv").read_bytes(),
        "Different oracle rows",
    )
    for name, *_ in stimuli(config, True):
        data = (oracle / (name + ".vcd")).read_bytes()
        if (HERE / (name + ".vcd")).exists():
            check((HERE / (name + ".vcd")).read_bytes() == data, f"Changed reference capture {name}")
        tests = extra["cases"].get(name, [])
        primary = (
            2
            if name in ("refill", "empty", "unresolved", "bad_refill")
            else (tests[0]["target"] if tests else None)
        )
        reference = {case["target"]: case for case in tests}
        row = {}
        for target in dict.fromkeys([primary, *reference]):
            args = {"anchor": "reset", "target": target, "timeout": TIME}
            result = Scan(project, data, settings, track=track, **args)
            result.certify(timeout=TIME)
            report = result.report()
            check(report["proof"] == "rattle", f"Missing checks at {name}")
            if target in reference:
                solved += score_reads(report, reference[target], names)
                read_targets += 1
            if target != primary:
                continue
            # Keep the compact bundle without a duplicate HTML rendering.
            write_files(out / name, result.binding, result.files())
            replay = Scan.replay(project, data, settings, out / name, **args)
            check(report == replay.report(), f"Replay changed {name}")
            row = {
                "timeline": sha((out / name / "timeline.csv").read_bytes()),
                "capture": sha(data),
                "native_questions": report["questions"],
                "transfers": report["transfers"],
                "transcript_bytes": (out / name / "closed.ww").stat().st_size,
                "transcript": result.trees.transcript_hash,
            }
        reports[name] = row
        print(
            f"{name}: {row['native_questions']} native questions, {len(tests)} reading checks",
            flush=True,
        )
    compare(argparse.Namespace(oracle=oracle, scans=out, only=None))
    check(
        read_targets == extra["targets"] and solved == extra["resolvable_by_one"],
        "Single reading coverage",
    )
    summary = {
        "protocol": sha((HERE / "protocol.json").read_bytes()),
        "timeline_samples": sum(1 for _ in (oracle / "expected.csv").read_text().splitlines()) - 1,
        "reading_targets": read_targets,
        "determined_by_one": solved,
        "checked_and_replayed": len(reports),
        "runs": reports,
    }
    (out / "measured.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n")
    print(f"All {read_targets} single-reading checks agree. {solved} admit a decisive reading.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--oracle", type=Path, required=True)
    p.add_argument("--track", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    assess(a.oracle, a.track, a.out)
