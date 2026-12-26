"""Compile the full priced menus and audit the held-out RTL at a 127-clock deadline.

Usage from the repository root:
  python3 integration/transport/study.py --fetch --out build/transport
Choose --source-dir instead for a local tree containing src_v/jpeg_idct_x.v
and rtl/cordic.v or cordic.v. Do not distribute the generated input trees
or bundles without reviewing the upstream licenses.
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import resource
import subprocess
import sys
import time
from pathlib import Path

from holdout import UPSTREAM, materialize, sha, simulate, summarize

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness import proof
from wirewitness.allocation_cli import decision
from wirewitness.engine import Project
from wirewitness.pipeline import Pipeline, frontier, menu
from wirewitness.spec import load_project, require
from wirewitness.validation import ice40

DELAY = 127
TIME = 600
HERE = Path(__file__).resolve().parent


def write(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")


def invoke(wd, *args):
    start = time.monotonic()
    job = subprocess.run(
        [sys.executable, "-B", ROOT / "ww", *args, "--timeout", str(TIME), "--json"],
        capture_output=True,
        cwd=wd,
        timeout=2400,
        check=False,
    )
    elapsed = round(time.monotonic() - start, 4)
    require(not job.returncode, job.stderr.decode(errors="replace")[-1600:])
    return json.loads(job.stdout), elapsed


def crosscheck(project, reference):
    """Costs from all 16 pin subsets, checked against the separate simulation oracle."""
    p = Project(*load_project(project), seconds=TIME)
    result = {}
    for deadline, ref in reference.items():
        trial = Pipeline(p, delay=int(deadline), history=0, timeout=TIME)
        trial.certify(timeout=TIME)
        points = [[q.states, q.cost] for q in trial.points]
        require(points == ref["curve"], f"Wrong JPEG purchase curve at D={deadline}")
        free, groups = menu(trial.plant.w)
        require(not free and len(groups) == 4, "JPEG menu changed")
        hidden = 0
        for row in ref["rows"]:
            pins = [i for k, group in enumerate(groups) if row["mask"] >> k & 1 for i in group]
            possible = frontier(int(deadline), trial.plant.ages, pins, [], [])
            if "collision" in row:
                require(not possible, "A claimed collision has a working implementation")
                hidden += 1
            else:
                require(
                    len(possible) == 1 and (1 << possible[0][0]) == row["states"],
                    "Proposed memory disagrees with explicit compatible histories",
                )
        result[deadline] = {
            "points": points,
            "hidden": hidden,
            "cases": len(ref["rows"]),
            "questions": len(trial.problems),
            "transcript": sha(proof.frame(trial.problems, trial.trees)),
        }
    return result


def recover(wd, project, age, plan):
    args = (
        "scan",
        project,
        "episode.vcd",
        "--from-allocation",
        "curve",
        "--plan",
        plan,
        "--tap-bus",
        "top.tap",
        "--clock",
        "top.clk",
        "--reset-net",
        "top.reset",
        "--skip",
        "1",
        "--anchor",
        "reset",
        "--at",
        "0",
    )
    result, elapsed = invoke(wd, *args, "-o", "scan")
    again, replay = invoke(wd, *args, "--replay", "scan")
    require(result == again and result["proof"] == "rattle", "Changed recording on replay")
    # Ground truth is in the original Icarus episode. Scan gets only the one tap.
    rows = list(csv.DictReader((wd / "scan/timeline.csv").read_text().splitlines()))
    truth = "10101101" + "0" * (len(rows) - 8)
    require(len(rows) == age + 12 and result["unknown"] == 2, "Changed episode length or masks")
    for t, row in enumerate(rows):
        unknown = t in (0, 3) or t + age >= len(rows)
        verdict = "ambiguous" if unknown else ("failure" if truth[t] == "1" else "clear")
        require(
            row["verdict"] == verdict
            and row["online"] == "ambiguous"
            and row["decided_at"] == ("" if unknown else str(t + age)),
            f"Wrong decision at sample {t}",
        )
    return {
        "questions": result["questions"],
        "focus": result["focus"],
        "counts": result["counts"],
        "pipeline": result["pipeline"],
        "delayed": result["delayed"],
        "seconds": elapsed,
        "replay_seconds": replay,
        "timeline": sha((wd / "scan/timeline.csv").read_bytes()),
    }


def run(which, wd, sources):
    wd.mkdir()
    stage = wd / "input"
    material = materialize(which, sources, stage)
    project = stage / f"{which}.json"
    age = material["age"]
    bits = DELAY - age
    plan = f"b{bits}"
    args = ("allocate", project)
    print(which, "compile, validate and route", flush=True)
    built, elapsed = invoke(
        wd,
        *args,
        "--delay",
        str(DELAY),
        "--pipeline",
        "--data-bits",
        str(bits),
        "--route",
        "-o",
        "curve",
    )
    again, replay = invoke(wd, *args, "--replay", "curve", "--no-eda")
    require(again == {**built, "mapping": None, "eda": {}}, "Unexpected allocation replay")
    require(
        built["status"] == "exact" and built["complete"] and built["decision"]["name"] == plan,
        f"Unexpected plan for {which}",
    )
    require(
        sorted(built["control"]["ages"].values()) == list(UPSTREAM[which].ages),
        "Incorrect inferred tap ages",
    )
    for point in built["points"]:
        k = point["bits"]
        require(point["monitor"]["age"] + k == DELAY, "Wrong deadline")
        require(
            decision(built, states=1 << k)["name"] == point["name"]
            and decision(built, states=(1 << k) - 1)["name"] != point["name"],
            "Rounded a capacity",
        )
    mon = wd / "curve" / f"{plan}-monitor.sv"
    print(which, "compare generated and handwritten monitors on original RTL", flush=True)
    simulation = summarize(which, simulate(which, stage, age, DELAY, mon), wd / "episode.vcd")
    hand = summarize(which, simulate(which, stage, age, DELAY))
    for field in (
        "samples",
        "controls",
        "pulse",
        "source",
        "age",
        "delay",
        "revision",
        "transition",
        "reference",
    ):
        require(hand.get(field) == simulation.get(field), f"Handwritten {field} disagrees")
    require(simulation["monitor"] == sha(mon.read_bytes()), "Unexpected monitor bytes")
    print(which, "resolve the masked recording and replay", flush=True)
    scan = recover(wd, project, age, plan)
    reference = simulation.pop("reference", None)
    finite = {}
    if reference:
        write(wd / "reference.json", reference)
        finite = crosscheck(project, reference)
    # Direct launch capture vs a hand delay line at the chosen observation.
    # Both use the same saturating counter width. Standalone models only.
    baseline = (HERE / "baseline.sv").read_text()
    mapped = {
        str(a): ice40(
            f"`define TAP_AGE {a}\n`define DEADLINE {DELAY}\n" + baseline, route=True, timeout=TIME
        )
        for a in (0, age)
    }
    report = {
        "materials": material,
        "binding": built["binding"],
        "control": built["control"],
        "seconds": elapsed,
        "replay_seconds": replay,
        "questions": built["questions"],
        "monitor": plan,
        "curve": [[p["name"], p["bits"], p["cost"]] for p in built["points"]],
        "native_bytes": (wd / "curve/closed.ww").stat().st_size,
        "native_sha256": sha((wd / "curve/closed.ww").read_bytes()),
        "eda": built["eda"],
        "mapping": built["mapping"],
        "hand_mapping": mapped,
        "simulation": simulation,
        "hand": {k: hand[k] for k in ("monitor", "compile_s", "vvp_s", "samples")},
        "recording": scan,
        "finite": finite,
    }
    write(wd / "measurements.json", report)
    print(which, report["curve"], scan["counts"], flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--source-dir", type=Path)
    src.add_argument("--fetch", action="store_true")
    parser.add_argument("--out", type=Path, required=True, help="fresh work directory")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    start = time.monotonic()
    results = {name: run(name, out / name, args.source_dir) for name in UPSTREAM}
    rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    write(
        out / "results.json",
        {
            "runs": results,
            "seconds": round(time.monotonic() - start, 3),
            "platform": platform.system(),
            "architecture": platform.machine(),
            "child_max_rss_bytes": rss if platform.system() == "Darwin" else rss * 1024,
        },
    )


if __name__ == "__main__":
    main()
