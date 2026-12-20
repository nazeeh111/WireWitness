#!/usr/bin/env python3
"""Fixed synthetic stress families and a real UART proof ablation.

The duplicate-price fan-in family has 2*n positive actions, n independent
conflicts and 2**n optima. An algebraic cost certificate should be easy
even when listing cheap subsets or all optimal covers is not.
"""

import argparse
import json
import math
import time
from pathlib import Path

from run import HERE, ROOT, cpu_time, environment, obtain, sample, usage

from wirewitness import proof
from wirewitness.common import Budget, Error, Limit, digest
from wirewitness.engine import Project, Result
from wirewitness.obligations import equivalence, lower_bound, prepare
from wirewitness.synthesis import synthesize

SECONDS = 600


def family(n):
    rtl = (
        f"module lanes(input clk,input [{n - 1}:0] lost, output fault);assign fault=|lost;endmodule\n"
    )
    actions = [
        {"name": f"{port} {i}", "signals": [f"lost[{i}]"], "cost": 1}
        for i in range(n)
        for port in "AB"
    ]
    cfg = {
        "top": "lanes",
        "sources": ["lanes.v"],
        "clock": "clk",
        "event": "fault",
        "candidates": actions,
    }
    return Project(cfg, {"lanes.v": rtl}, seconds=SECONDS)


def measured(cases, fuel=100000):
    start = time.monotonic()
    cpu = cpu_time()
    log = {
        "questions": len(cases),
        "max_free": max((p.seeds.count(2) for p in cases if hasattr(p, "seeds")), default=0),
        "fuel": fuel,
        "request_sha256": digest(proof.frame(cases, limit=fuel)),
    }
    try:
        trees = proof.check(cases, timeout=SECONDS, limit=fuel)
        log.update(
            {
                "status": "closed",
                "leaves": sum((len(t) + 2) // 3 for t, p in zip(trees, cases) if hasattr(p, "seeds")),
                "bytes": len(proof.frame(cases, trees)),
                "transcript_sha256": trees.transcript_hash,
            }
        )
    except Limit as exc:
        log.update({"status": "limit", "reason": str(exc)})
    except Error as exc:
        if "exited 1." not in str(exc):
            raise
        log.update({"status": "not_closed", "exit": 1})
    log.update(
        {
            "cpu_ms": round((cpu_time() - cpu) * 1000, 2),
            "wall_ms": round((time.monotonic() - start) * 1000, 2),
        }
    )
    return log


def stress(n, maxsmt):
    project = family(n)
    ww, plan = sample(project, "wirewitness", SECONDS)
    if ww["cost"] != n:
        raise Error("Wrong independent-lanes optimum")
    w = project.window
    budget = Budget(SECONDS)
    candidate = synthesize(w, plan, budget)
    record, d, cost, cases = prepare(w, plan, candidate, budget)
    if len(record.get("charges", ())) != n:
        raise Error("Incorrect payment count")
    result = Result(project, record, d, cost, cases)
    result.validate(SECONDS)
    checked = measured(cases)
    if checked["status"] != "closed":
        raise Error(f"Could not certify {n} lanes")
    row = {
        "lanes": n,
        "actions": 2 * n,
        "cost": n,
        "optima": 2**n,
        "cheaper_subsets": sum(math.comb(2 * n, k) for k in range(n)),
        "conflicts": len(plan["pairs"]),
        "placement": ww,
        "native": checked,
        "eda": result.eda,
        "price_question": measured([p for p in cases if not hasattr(p, "seeds")], 4096),
    }
    if n <= 32:
        plain, _ = sample(project, "no_seeding", SECONDS)
        if plain["cost"] != n:
            raise Error("Unseeded search disagrees")
        row["no_seeding"] = plain
    if maxsmt:
        opt, _ = sample(project, "maxsmt", SECONDS)
        if opt["cost"] != n:
            raise Error("Optimize disagrees")
        row["maxsmt"] = opt
    if n <= 12:
        row["boolean_price_question"] = measured([lower_bound(w, plan["pairs"], cost)], 4096)
    if n <= 5:
        search, _ = sample(project, "exhaustive", SECONDS)
        if search["cost"] != n:
            raise Error("Subset enumeration disagrees")
        row["enumeration"] = search
    return row


def uart(cache):
    name = "uart_rx"
    meta = json.loads((HERE / "sources.json").read_text())[name]
    cfg = json.loads((HERE / "cases/uart_rx.json").read_text())
    project = Project(cfg, {cfg["sources"][0]: obtain(meta, cache)}, seconds=SECONDS)
    result = project.search(Budget(SECONDS))
    uncut = equivalence(project.window, result.detector, result.record["cut"])
    plain = measured([uncut])
    reduced = measured(result.problems[len(result.record["samples"]) :])
    if result.cost != 0 or reduced["status"] != "closed":
        raise Error("UART ablation needs a checked zero-cost detector")
    return {
        "source": meta["sha256"],
        "original_gates": len(uncut.gates),
        "substitutions": len(result.record["rewrites"]),
        "uncut": plain,
        "local_equalities_and_residual": reduced,
    }


def main():
    started = time.monotonic()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "build" / "upstream")
    p.add_argument("--out", type=Path, default=ROOT / "build" / "scaling")
    p.add_argument("--sizes", type=int, nargs="+", default=[4, 8, 12, 16, 32, 64, 128])
    p.add_argument("--no-maxsmt", action="store_true")
    p.add_argument("--no-uart", action="store_true")
    args = p.parse_args()
    if not all(1 <= n <= 128 for n in args.sizes) or not proof.executable():
        p.error("Use sizes 1–128 and a native checker")
    if len(set(args.sizes)) != len(args.sizes):
        p.error("Choose distinct sizes")
    args.out.mkdir(parents=True, exist_ok=False)
    machine = environment(args.out)
    rows = []
    for n in args.sizes:
        print(n, "lanes", flush=True)
        row = stress(n, not args.no_maxsmt)
        rows.append(row)
        (args.out / f"lanes{n}.json").write_text(json.dumps(row, indent=2) + "\n")
        print("  closed", row["native"]["leaves"], "Boolean leaves", flush=True)
    data = {"format": "wirewitness.scaling/1", **machine, "timeout_s": SECONDS, "lanes": rows}
    if not args.no_uart:
        print("UART ablation", flush=True)
        data["uart"] = uart(args.cache)
        print(data["uart"], flush=True)
    data.update(usage(started))
    (args.out / "results.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
