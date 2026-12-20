"""Compare equally priced two-lane probe groups on the same OR detector."""

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from run import ROOT, environment, save_project, usage

from wirewitness.common import Budget, digest
from wirewitness.engine import Project, verify_bundle, write_bundle
from wirewitness.spec import require


def instance(n, length):
    # Keep the RTL, action count, action width, price and each lane's
    # multiplicity fixed. Only the group memberships change.
    rtl = f"module lanes(input clk, input [{n - 1}:0] lost, output alarm); assign alarm = |lost; endmodule\n"
    edges = [(i, i + 1 if (i + 1) % length else i + 1 - length) for i in range(n)]
    cfg = {
        "top": "lanes",
        "sources": ["lanes.sv"],
        "clock": "clk",
        "event": "alarm",
        "candidates": [
            {"name": f"Pair {i}", "signals": [f"lost[{a}]", f"lost[{b}]"], "cost": 1}
            for i, (a, b) in enumerate(edges)
        ],
    }
    return cfg, {"lanes.sv": rtl}, edges


def reference(edges):
    """Exhaust subsets of actions for the price and lanes for integer charges."""
    n = len(edges)
    # Zero versus a singleton is an actual event-changing pair. Any larger
    # nonzero word differs on a superset of one such pair's actions.
    differences = [sum(1 << i for i, edge in enumerate(edges) if j in edge) for j in range(n)]
    require(all(mask.bit_count() == 2 for mask in differences), "Lane incidence changed")
    covers = [p for p in range(1 << n) if all(p & d for d in differences)]
    cost = min(p.bit_count() for p in covers)
    minima = [p for p in covers if p.bit_count() == cost]
    # A lane can be charged one unit at most, and the chosen lanes must
    # share no action. Exhaustion here is independent of the host packer.
    packing = max(
        p.bit_count() for p in range(1 << n) if all(not (p >> a & p >> b & 1) for a, b in edges)
    )
    return cost, minima, packing


def experiment(n, length, args):
    cfg, sources, edges = instance(n, length)
    name = f"lanes-{n}-cycle-{length}"
    project = Project(cfg, sources, seconds=args.timeout)
    save_project(args.out / f"{name}.wwproj", project)
    cost, minima, packing = reference(edges)
    result = project.search(Budget(args.timeout))
    require(result.cost == cost, "Disagreement with exhaustive price")
    selected = result.record["selected"]
    require(sum(1 << i for i in selected) in minima, "Selection fails exhaustive reference")
    result.certify(timeout=args.timeout)
    result.validate(args.timeout)
    out = args.out / name
    write_bundle(out, result)
    fresh = Project(cfg, sources, seconds=args.timeout)
    checked = verify_bundle(fresh, out, eda=False, timeout=args.timeout)
    require(checked.cost == cost, "Unexpected replay price")

    proof = json.loads((out / "proof.json").read_bytes())
    index = len(checked.record["pairs"]) + len(checked.record["samples"])
    question = proof["questions"][index]
    numeric = question.get("kind") == "bound"
    if numeric:
        require(question["claim"] == cost == packing, "Impossible numeric bound")
    else:
        require(question["label"] == f"No cover below {cost}", "Missing Boolean price check")
    print(name, "minimum", cost, "integer charges", packing, question["label"], flush=True)
    return {
        "name": name,
        "lanes": n,
        "cycle_length": length,
        "groups": edges,
        "binding": project.binding,
        "minimum": cost,
        "minimum_masks": minima,
        "max_integer_charge": packing,
        "selected": selected,
        "pairs": [p["different"] for p in checked.record["pairs"]],
        "price_check": {
            "index": index,
            "kind": "bound" if numeric else "boolean",
            "leaves": None if numeric else (len(proof["trees"][index]) + 2) // 3,
            "gates": question["gates"],
            "sha256": question["sha256"],
        },
        "transcript_sha256": proof["transcript_sha256"],
        "monitor_sha256": digest((out / "monitor.sv").read_bytes()),
        "replayed": True,
        "eda": result.eda,
    }


def main():
    started = time.monotonic()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=ROOT / "build" / "cycles")
    p.add_argument("--timeout", type=int, default=600)
    args = p.parse_args()
    args.out.mkdir(parents=True)
    data = {
        "format": "wirewitness.cycles/1",
        **environment(args.out),
        "driver_sha256": digest(Path(__file__).read_bytes()),
        "timeout_s": args.timeout,
        "rows": [],
    }
    for n in (6, 12):
        cycle = experiment(n, n, args)
        triangles = experiment(n, 3, args)
        for key in ("sources", "netlist"):
            require(cycle["binding"][key] == triangles["binding"][key], "Changed RTL")
        data["rows"].extend([cycle, triangles])
    data.update(usage(started))
    (args.out / "results.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
