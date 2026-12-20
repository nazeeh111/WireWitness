#!/usr/bin/env python3
"""Synthesize every minimum-price plan of the two zero-delay FIFO experiments.

The production comparison must certify coverage of the original menu.
An independent simulation checks that the returned list is complete.
"""

import argparse
import json
import time
from pathlib import Path

from holdout import HERE, SOURCE, enumerate_runs, exhaustive
from integrated import reference
from run import ROOT, environment, obtain, save_project, usage

from wirewitness import variants
from wirewitness.common import digest
from wirewitness.engine import Project, verify_bundle
from wirewitness.spec import require
from wirewitness.validation import ice40


def implementation(text, top, args):
    """Repeat the integrated flow under fixed placement seeds."""
    mapped = None
    routes = []
    for seed in args.seeds:
        run = ice40(text, top=top, route=True, seed=seed, timeout=args.timeout)
        routes.append(run.pop("route"))
        require(mapped is None or run == mapped, "Synthesis changed between routing trials")
        mapped = run
    return {**mapped, "routes": routes}


RESOURCES = ("lut4", "ff", "carry", "ram")


def area_frontier(variants):
    """Use only mapped primitive counts. No weighting or timing objective."""

    def dominates(a, b):
        x, y = a["integrated"], b["integrated"]
        return all(x[k] <= y[k] for k in RESOURCES) and any(x[k] < y[k] for k in RESOURCES)

    return [v["selected"] for v in variants if not any(dominates(w, v) for w in variants)]


def comparison(source, write, args):
    cfg = json.loads((HERE / "cases/sfifo.json").read_bytes())
    cfg["parameters"]["OPT_WRITE_ON_FULL"] = write
    project = Project(cfg, {"sfifo.v": source}, seconds=args.timeout)
    save_project(args.out / f"write-{write}.wwproj", project)
    directory = args.out / f"write-{write}"
    variants.build(project, directory, timeout=args.timeout)
    fresh = Project(cfg, project.sources, seconds=args.timeout)
    comparison = variants.replay(fresh, directory, timeout=args.timeout)
    require(comparison["coverage"] == "complete", "Only part of the menu was covered")
    proposed = [p["selected"] for p in comparison["plans"]]
    row = {
        "write_on_full": write,
        "binding": project.binding,
        "default": proposed[0],
        "actions": comparison["actions"],
        "coverage": comparison["coverage"],
        "coverage_transcript_sha256": digest((directory / "index/closed.ww").read_bytes()),
        "standalone_frontier": [
            p["selected"] for p in comparison["plans"] if p["bundle"] in comparison["area_frontier"]
        ],
        "variants": [],
    }
    for plan in comparison["plans"]:
        where = directory / plan["bundle"]
        choice = plan["selected"]
        result = verify_bundle(fresh.fresh(), where, eda=False, timeout=args.timeout)
        records, simulation = enumerate_runs(source, result, write, 0, args.timeout)
        report = result.report()
        oracle = exhaustive(records, 3, False, report)
        files = result.hardware()
        text = files["monitor.sv"] + files["instrumented.sv"] + reference(project.circuit)
        if not row["variants"]:
            require(len(oracle["minima"]) > 1, "Expected multiple minimum-price plans")
            row["minimum"] = oracle["minimum"]
            row["minima"] = oracle["minima"]
            require(sorted(proposed) == sorted(oracle["minima"]), "Incomplete minimum-price set")
            row["simulation"] = simulation
            row["baseline"] = implementation(text, "ww_reference", args)
        else:
            require(simulation == row["simulation"], "Original data changed")
            require(oracle["minima"] == row["minima"], "Set of optima changed")
            # Although taps are left unconnected in the reference wrapper, a
            # changed port list could perturb synthesis. Check the actual counts.
            bare = ice40(text, top="ww_reference", timeout=args.timeout)
            require(all(bare[k] == row["baseline"][k] for k in RESOURCES), "Baseline area changed")
        placed = implementation(text, "ww_instrumented", args)
        row["variants"].append(
            {
                "selected": choice,
                "pins": report["pins"],
                "detector": report["metrics"],
                "standalone": plan["mapping"],
                "integrated": placed,
                "delta": {k: placed[k] - row["baseline"][k] for k in RESOURCES},
                "eda": json.loads((where / "report.json").read_bytes())["eda"],
                "transcript_sha256": digest((where / "closed.ww").read_bytes()),
                "replayed": True,
            }
        )
        print("  ", choice, row["variants"][-1]["delta"], flush=True)
    row["area_frontier"] = area_frontier(row["variants"])
    return row


def main():
    started = time.monotonic()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "build" / "upstream")
    p.add_argument("--out", type=Path, default=ROOT / "build" / "ties")
    p.add_argument("--timeout", type=int, default=600)
    p.add_argument("--seeds", nargs="+", type=int, default=[1, 2, 3])
    args = p.parse_args()
    if len(set(args.seeds)) != len(args.seeds):
        p.error("Choose distinct placement seeds")
    args.out.mkdir(parents=True, exist_ok=False)
    source = obtain(SOURCE, args.cache)
    summary = {
        "format": "wirewitness.ties/1",
        **environment(args.out, True),
        "source": SOURCE,
        "timeout_s": args.timeout,
        "rows": [],
    }
    for write in (0, 1):
        print("OPT_WRITE_ON_FULL", write, flush=True)
        row = comparison(source, write, args)
        summary["rows"].append(row)
        (args.out / f"write-{write}.json").write_text(json.dumps(row, indent=2) + "\n")
    summary.update(usage(started))
    (args.out / "results.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
