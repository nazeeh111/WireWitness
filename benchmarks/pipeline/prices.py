"""Replay the same coverage problems in two orders, as MaxSAT and by greedy buying.

Each row describes one eligible interval. Structural RTL extraction and the
other intervals on a full price curve are deliberately outside this study.
"""

from __future__ import annotations

import argparse
import json
import re
import resource
import subprocess
import sys
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from wirewitness import proof
from wirewitness.common import Budget, Limit, canonical, digest
from wirewitness.coverage import Window, arrange
from wirewitness.coverage_matrix import verify
from wirewitness.spec import require


@dataclass(frozen=True)
class Menu:
    need: int
    groups: list[int]
    prices: list[int]
    optimum: int

    @property
    def ages(self):
        return max(self.groups).bit_length()

    def charge(self, chosen):
        mask = 0
        for i in chosen:
            mask |= self.groups[i]
        require(len(set(chosen)) == len(chosen) and mask.bit_count() >= self.need, "Bad purchase")
        return sum(self.prices[i] for i in chosen)


def cases():
    # The large group leaves two different singleton holes.
    yield "holes", Menu(6, [15, 19, 44], [1, 1, 1], 2)
    yield "single", Menu(3, [1 << i for i in range(96)], list(range(96, 0, -1)), 6)
    for n in (8, 12, 16, 24):
        # Take n/2 disjoint pairs. No group contributes more than two.
        groups = [1 << (i % n) | 1 << (i + n) for i in range(2 * n)]
        yield f"pairs-{n}", Menu(n, groups, [1] * (2 * n), n // 2)
    # Each vertex buys its incident edges. k vertices leave C(24-k, 2)
    # uncovered. 11 cover 198 edges, 12 cover 210.
    groups = [0] * 24
    for j, (x, y) in enumerate(combinations(range(24), 2)):
        groups[x] |= 1 << j
        groups[y] |= 1 << j
    yield "dense", Menu(200, groups, [1] * 24, 12)


def greedy(m):
    seen, chosen = 0, []
    while seen.bit_count() < m.need:
        _, i = max(
            (Fraction((mask & ~seen).bit_count(), price), -i)
            for i, (mask, price) in enumerate(zip(m.groups, m.prices, strict=True))
        )
        chosen.append(-i)
        seen |= m.groups[-i]
    return chosen


def maxsat(m):
    # No shared frontiers, counters or circuit encoding with WireWitness.
    values = [f"b{i}" for i in range(len(m.groups))]
    clauses = [f"(declare-const {v} Bool)" for v in values]
    cols = []
    for j in range(m.ages):
        names = [v for v, g in zip(values, m.groups, strict=True) if g >> j & 1]
        cols.append("(or " + " ".join(names) + ")")
    clauses.append(f"(assert ((_ at-least {m.need}) {' '.join(cols)}))")
    for v, price in zip(values, m.prices, strict=True):
        clauses.append(f"(assert-soft (not {v}) :weight {price})")
    clauses += ["(check-sat)", f"(get-value ({' '.join(values)}))"]
    try:
        answer = subprocess.run(
            ["z3", "-in", "-smt2"],
            input="\n".join(clauses) + "\n",
            capture_output=True,
            timeout=5,
            check=True,
            text=True,
        ).stdout
    except subprocess.TimeoutExpired:
        return {"status": "timeout"}
    bits = re.findall(r"\((b\d+) (true|false)\)", answer)
    require(answer.startswith("sat\n") and [v for v, x in bits] == values, "Missing MaxSAT model")
    return {"buy": [i for i, (_, x) in enumerate(bits) if x == "true"]}


def method(m, kind, native):
    if kind == "greedy":
        return {"buy": greedy(m)}
    if kind == "maxsat":
        return maxsat(m)
    budget = Budget(90)
    d = m.ages - 1
    order = arrange(d, 0, m.groups) if kind == "ordered" else None
    w = Window(0, d, m.need, 0, m.groups, m.prices, order=order)
    row = {"width": max((s.before | s.after).bit_count() for s in w.stages)}
    if order:
        row["order"] = order
    start = perf_counter_ns()
    try:
        cost, buy, layers = w.minimum(budget, table=True)
    except Limit as e:
        return {**row, "status": "search limit", "reason": str(e)}
    require(m.charge(buy) == cost, "Changed purchase indices")
    row.update(buy=list(buy), labels=sum(map(len, layers)), search_ns=perf_counter_ns() - start)
    try:
        matrices = verify(w, layers, cost, budget)
    except Limit as e:
        return {**row, "status": "proof limit", "reason": str(e)}
    encoded = [q.encode() for q in matrices]
    row["matrix_bytes"] = sum(map(len, encoded))
    row["matrix_sha256"] = list(map(digest, encoded))
    del encoded
    if native:
        t0 = perf_counter_ns()
        proof.check(matrices, timeout=180)
        row["native_ns"] = perf_counter_ns() - t0
    return row


def measure(name, kind, native):
    m = dict(cases())[name]
    start = perf_counter_ns()
    row = method(m, kind, native)
    row.update(elapsed_ns=perf_counter_ns() - start)
    scale = 1 if sys.platform == "darwin" else 1024
    row["python_rss"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * scale
    row["child_rss"] = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * scale
    if "buy" in row:
        row["price"] = m.charge(row["buy"])
        require(row["price"] == m.optimum or kind == "greedy", f"Wrong price in {name}")
        row.setdefault("status", "feasible" if kind == "greedy" else "matched")
    return row


def study(native):
    results = {}
    for name, m in cases():
        case = {
            "need": m.need,
            "groups": len(m.groups),
            "ages": m.ages,
            "optimum": m.optimum,
            "menu_sha256": digest(canonical([m.need, m.groups, m.prices])),
        }
        for kind in ("greedy", "maxsat", "input", "ordered"):
            cmd = [sys.executable, "-B", __file__, "--worker", name, kind]
            if native:
                cmd.append("--native")
            row = json.loads(subprocess.check_output(cmd, timeout=300))
            case[kind] = row
            print(name, kind, row["status"], row.get("price"), row.get("labels"), flush=True)
        results[name] = case
    return {"native": native, "cases": results}


def signature(result):
    # A different Z3 version or machine can time out or choose another optimum.
    # Check all solutions against the analytic results in each fresh process.
    return {
        name: {
            k: {key: value for key, value in row.items() if not key.endswith(("_rss", "_ns"))}
            if isinstance(row, dict)
            else row
            for k, row in case.items()
            if k != "maxsat"
        }
        for name, case in result["cases"].items()
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", action="store_true", help="replay each matrix in Rattle")
    parser.add_argument("--compare", action="store_true", help="compare deterministic results")
    parser.add_argument("--out", type=Path, help="new file for raw measurements")
    parser.add_argument("--worker", nargs=2, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(measure(*args.worker, args.native)))
        sys.exit(0)
    result = study(args.native)
    if args.compare:
        recorded = json.loads(Path(__file__).with_suffix(".json").read_bytes())
        require(signature(recorded["data"]) == signature(result), "Changed coverage result")
    if args.out:
        with args.out.open("x") as f:
            f.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
