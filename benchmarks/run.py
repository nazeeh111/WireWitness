#!/usr/bin/env python3
"""On real RTL, compare the placement engines under exactly the same contract.

Time includes subprocess startup and SMT encoding, but excludes Yosys import,
monitor synthesis and native replay. Save these separately. No solver timeout
is counted as a win.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import os
import platform
import resource
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))

from alternatives import MaxSMT

from wirewitness.common import Budget, Error, canonical, tool
from wirewitness.engine import Project, Result, verify_bundle, write_bundle
from wirewitness.obligations import prepare
from wirewitness.proof import executable, frame
from wirewitness.search import Twin, find_plan
from wirewitness.solver import Oracle
from wirewitness.synthesis import synthesize


def obtain(meta, cache):
    url = f"https://raw.githubusercontent.com/{meta['repo']}/{meta['rev']}/{meta['file']}"
    file = cache / Path(meta["file"]).name
    if file.is_file():
        data = file.read_bytes()
    else:
        data = subprocess.check_output(
            [
                "curl",
                "-fLsS",
                "--proto",
                "=https",
                "--proto-redir",
                "=https",
                "--retry",
                "2",
                "--max-time",
                "60",
                url,
            ]
        )
    if hashlib.sha256(data).hexdigest() != meta["sha256"]:
        raise Error(f"Source hash mismatch for {file.name}")
    if not file.is_file():
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("xb") as stream:
            stream.write(data)
    return data.decode()


def alternative(window, kind, budget):
    """Exact cost-ordered subset enumeration and two standard deletion heuristics."""
    twin = Twin(window, budget)
    prices = [a.cost for a in window.actions]
    n = len(prices)

    def weight(choice):
        return sum(prices[i] for i in choice)

    with Oracle(twin.graph, budget) as sat:

        def works(choice):
            return not sat.sat(twin.base + [twin.same[i] for i in choice])

        if kind == "exhaustive":
            if n > 16:
                raise Error("Enumeration baseline capped at 16 actions")
            all_sets = itertools.chain.from_iterable(
                itertools.combinations(range(n), k) for k in range(n + 1)
            )
            for choice in sorted(all_sets, key=lambda p: (weight(p), len(p), p)):
                if works(choice):
                    return weight(choice)
            return None
        if works([]):
            return 0
        selected = list(range(n))
        if not works(selected):
            return None
        for i in sorted(range(n), key=lambda i: -prices[i]) if kind == "price_first" else range(n):
            trial = [x for x in selected if x != i]
            if works(trial):
                selected = trial
        return weight(selected)


def cpu_time():
    all_usage = (resource.getrusage(x) for x in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN))
    return sum(r.ru_utime + r.ru_stime for r in all_usage)


def sample(project, kind, timeout):
    cpu = cpu_time()
    start = time.monotonic()
    budget = Budget(seconds=timeout)
    window = project.window
    plan = None
    if kind == "maxsmt":
        with MaxSMT() as optimize:
            plan = find_plan(window, budget, cover=optimize)
            price = plan["cost"]
    elif kind in ("wirewitness", "no_shrink", "no_seeding"):
        plan = find_plan(
            window, budget, shrink=(kind != "no_shrink"), seed_conflicts=(kind != "no_seeding")
        )
        price = plan["cost"]
    else:
        price = alternative(window, kind, budget)
    return {
        "cost": price,
        "sat_calls": budget.calls,
        "maxsmt_calls": optimize.rounds if kind == "maxsmt" else 0,
        "cpu_ms": round(1000 * (cpu_time() - cpu), 3),
        "wall_ms": round(1000 * (time.monotonic() - start), 3),
    }, plan


def once(name, meta, args):
    cfg = json.loads((HERE / "cases" / (name + ".json")).read_text())
    source = obtain(meta, args.cache)
    inputs = {cfg["sources"][0]: source}
    start = time.monotonic()
    project = Project(cfg, inputs, seconds=args.timeout)
    wall = round(1000 * (time.monotonic() - start), 3)
    w = project.window
    methods = ("wirewitness", "maxsmt", "exhaustive", "price_first", "source_order", "no_shrink")
    compared = {k: [] for k in methods}
    for rep in range(args.repeat):
        for kind in methods[rep % len(methods) :] + methods[: rep % len(methods)]:
            metric, trial = sample(project, kind, args.timeout)
            compared[kind].append(metric)
            if kind == "wirewitness":
                plan = trial
    for method, measurements in compared.items():
        for m in measurements:
            if (
                method in ("wirewitness", "maxsmt", "exhaustive", "no_shrink")
                and m["cost"] != plan["cost"]
            ):
                raise Error(f"{name}: exact solvers disagree")
            if plan["cost"] is not None and (m["cost"] is None or m["cost"] < plan["cost"]):
                raise Error(f"{name}: baseline undercuts the claimed optimum")
    budget = Budget(seconds=args.timeout)
    planning = time.monotonic()
    d = synthesize(w, plan, budget)
    record, d, cost, problems = prepare(w, plan, d, budget)
    result = Result(project, record, d, cost, problems)
    prepare_ms = round(1000 * (time.monotonic() - planning), 3)
    start = time.monotonic()
    result.certify(timeout=args.timeout)
    native_ms = round(1000 * (time.monotonic() - start), 3)
    start = time.monotonic()
    result.validate(args.timeout)
    eda_ms = round(1000 * (time.monotonic() - start), 3)
    start = time.monotonic()
    result.synth(args.route, args.timeout)
    map_ms = round(1000 * (time.monotonic() - start), 3)
    out = args.out / name
    write_bundle(out, result)
    # Reimport from source to detect unstable wire IDs. Reconstruct proof
    # queries without ever invoking the search or its answers.
    start = time.monotonic()
    checked = verify_bundle(
        Project(cfg, inputs, seconds=args.timeout), out, eda=False, timeout=args.timeout
    )
    if checked.cost != cost:
        raise Error(f"{name}: replay differs")
    replay_ms = round(1000 * (time.monotonic() - start), 3)
    r = result.report()
    return {
        "name": name,
        "binding": project.binding,
        "import_ms": wall,
        "state_bits": len(project.circuit.ff),
        "gates": len(project.circuit.gates),
        "cone_nodes": r["rtl"]["cone_nodes"],
        "production_options": len(w.actions),
        "status": result.status,
        "cost": cost,
        "selected": [w.actions[i].name for i in record["selected"] or []],
        "pairs": len(record["pairs"]),
        "numeric_payments": len(record.get("charges", [])),
        "prepare_ms": prepare_ms,
        "eda_ms": eda_ms,
        "standalone_mapping_ms": map_ms,
        "replay_ms": replay_ms,
        "rewrites": len(record["rewrites"]),
        "obligations": len(problems),
        "leaves": sum(
            (len(t) + 2) // 3 for t, p in zip(result.proofs, problems) if hasattr(p, "seeds")
        ),
        "proof_bytes": len(frame(problems, result.proofs)),
        "kernel_ms": native_ms,
        "eda": result.eda,
        "replayed": True,
        "detector": r["metrics"],
        "ice40": result.mapping,
        "methods": {
            k: {
                "median_cpu_ms": round(statistics.median(y["cpu_ms"] for y in ms), 3),
                "median_ms": round(statistics.median(y["wall_ms"] for y in ms), 3),
                "runs": ms,
            }
            for k, ms in compared.items()
        },
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "build" / "upstream")
    p.add_argument("--out", type=Path, default=ROOT / "build" / "bench")
    p.add_argument("--repeat", type=int, default=3)
    p.add_argument("--timeout", type=int, default=300)
    p.add_argument("--route", action="store_true")
    p.add_argument("designs", nargs="*")
    args = p.parse_args()
    if args.repeat < 1 or not executable():
        p.error("positive repeat count and built Rattle checker required")
    index = json.loads((HERE / "sources.json").read_text())
    args.out.mkdir(parents=True, exist_ok=False)
    rows = []
    failure = False
    for name in args.designs or index:
        if name not in index:
            p.error(f"unknown design {name}")
        print(name, flush=True)
        try:
            row = once(name, index[name], args)
            print(
                "  cost",
                row["cost"],
                "pairs",
                row["pairs"],
                "leaves",
                row["leaves"],
                "FF",
                row["ice40"]["ff"],
                "LUT4",
                row["ice40"]["lut4"],
                flush=True,
            )
        except (Error, ValueError, OSError, subprocess.SubprocessError, RecursionError) as exc:
            row = {"name": name, "error": str(exc)[:700]}
            failure = True
            print("  failed", row["error"], flush=True)
        rows.append(row)
        (args.out / (name + ".json")).write_bytes(canonical(row))

    def version(name, flag):
        v = subprocess.run(
            check=False,
            args=[tool(name), flag],
            capture_output=True,
            text=True,
            cwd=args.out,
            env={**os.environ, "HOME": "."},
        )
        return (v.stdout or v.stderr).strip().splitlines()[0]

    summary = {
        "format": "wirewitness.benchmark/1",
        "platform": [platform.system(), platform.release(), platform.machine()],
        "python": platform.python_version(),
        "yosys": version("yosys", "-V"),
        "z3": version("z3", "-version"),
        "iverilog": version("iverilog", "-V"),
        "nextpnr": version("nextpnr-ice40", "--version") if args.route else None,
        "kernel": hashlib.sha256(executable().read_bytes()).hexdigest(),
        "runner": bool(os.environ.get("WIREWITNESS_RUNNER")),
        "repeat": args.repeat,
        "rows": rows,
    }
    (args.out / "results.json").write_text(json.dumps(summary, indent=2) + "\n")
    return int(failure)


if __name__ == "__main__":
    sys.exit(main())
