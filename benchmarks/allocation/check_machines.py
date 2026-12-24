"""Submit the external MeMin upper bounds to WireWitness as untrusted rule tables.

Use actual RTL-derived moves. Every group includes the complete transition
questions once. No MeMin SAT/UNSAT answer is accepted as a lower bound.
"""

from __future__ import annotations

import argparse
import json
import sys
from itertools import groupby
from pathlib import Path

from memin import ROOT, fixtures, replay, sha, specification, trials

sys.path.insert(0, str(ROOT / "src"))
from wirewitness import proof
from wirewitness.allocation_cuts import Clock
from wirewitness.common import Budget
from wirewitness.engine import Project
from wirewitness.plant import Plant
from wirewitness.scheduled import Scheduled
from wirewitness.spec import load_project, require


def project(name):
    if name in ("stray", "marginal"):
        folder = "serv" if name == "stray" else "filters"
        return Project(*load_project(ROOT / "integration" / folder / (name + ".json")))
    for key, _, _, cfg, rtl, _, _ in fixtures():
        if name == key:
            return Project(cfg, {"sample.sv": rtl})
    raise ValueError(name)


def bind(out):
    data = json.loads((out / "results.json").read_bytes())
    require(proof.executable(), "Build the native checker first")
    receipt = {"kernel": sha(proof.executable().read_bytes()), "checks": {}}
    work = enumerate(zip(trials(), data["trials"], strict=True))
    for name, group in groupby(work, lambda row: row[1][0][0]):
        budget = Budget(420)
        p = Plant(project(name), budget=budget)
        batch = list(p.problems)
        included = []
        for i, ((_, buy, cost, timing, edges, _), trial) in group:
            require(
                trial["design"] == name
                and trial["purchase"] == list(buy)
                and trial["price"] == cost == sum(p.costs[x] for x in buy)
                and all(trial[k] == x for k, x in vars(timing).items()),
                "Comparison binding changed",
            )
            if trial["status"] != "checked":
                continue
            root = out / f"{i:03}-{name}"
            binary = (root / "result.kiss").read_bytes()
            spec = specification(edges, timing)
            require(
                sha(binary) == trial["output_sha256"]
                and spec is not None
                and sha(spec[0]) == trial["input_sha256"]
                and (root / "context.kiss").read_bytes() == spec[0],
                "Different KISS model or output",
            )
            table = {}
            check = replay(edges, timing, binary, table=table)
            require(all(trial[k] == v for k, v in check.items()), "Different replay")
            clock = Clock(timing.delay, timing.history)
            pins, _ = p.project(p.mask(buy))
            q = Scheduled(p, clock, pins, table, budget)
            p.check_pins(buy, q.pins)
            batch.extend(q.problems)
            included.append(i)
        if included:
            trees = proof.check(batch, timeout=420)
            size = len(proof.frame(batch, trees))
            receipt["checks"][name] = {
                "trials": included,
                "questions": len(trees),
                "plant_questions": len(p.problems),
                "closed_bytes": size,
                "transcript": sha(proof.frame(batch, trees)),
            }
            print(
                name,
                len(included),
                "machines,",
                len(trees),
                "native obligations,",
                size,
                "bytes",
                flush=True,
            )
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="results from memin.py")
    args = parser.parse_args()
    dest = args.folder / "bindings.json"
    if dest.exists():
        parser.error("Choose a new output folder for the comparison")
    result = bind(args.folder)
    dest.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
