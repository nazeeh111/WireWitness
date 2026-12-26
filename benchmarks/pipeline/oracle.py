"""Compare the erasure planner with enumerated purchases, lost lanes and cut cliques.

The reference independently simulates five registers, all short pending inputs
and the induced conflict graph. It never asks the pricing DP for a bound.
Run with --native to submit every matrix and unit-inflated claim separately.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter
from functools import cache
from itertools import combinations, product
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness import proof
from wirewitness.allocation_cuts import Clock
from wirewitness.common import Budget, Error, ProcessFailure, canonical
from wirewitness.coverage_matrix import verify
from wirewitness.engine import Project
from wirewitness.erasures import Market
from wirewitness.pipeline_graph import Line
from wirewitness.spec import load_project, require


def subsets(x):
    for n in range(len(x) + 1):
        yield from combinations(x, n)


def root(frame):
    # Bit-parallel evaluation of the concrete NAND graph on all stated rows.
    allrows = (1 << len(frame.rows)) - 1
    word = [sum(b << i for i, b in enumerate(col)) for col in zip(*frame.rows)]
    for a, b in frame.gates:
        word.append(allrows ^ (word[a] & word[b]))
    return word[frame.root]


def evolve(data, ages):
    # Simulate a five-stage physical shift, reset to all zeros. No solver.
    q = 0
    records = []
    for b in data:
        access = (q << 1) | b
        records.append(tuple((access >> a) & 1 for a in ages))
        q = access & 31
    return records


@cache
def lower(d, ages):
    sent = (0, 0)
    before = sent + (0,) * d
    alt = sent + (1,) + (0,) * d
    if evolve(before + (0,), ages) == evolve(alt, ages):
        return None
    # Conflict graph over live cut with identical future arrivals until first different answer.
    pending = list(product((0, 1), repeat=d))
    N = len(pending)
    clocks = [evolve(sent + s + (0,) * d, ages)[2 + d :] for s in pending]
    conflicts = [0] * N
    for i, j in combinations(range(N), 2):
        for a, b, x, y in zip(pending[i], pending[j], clocks[i], clocks[j]):
            if x != y:
                break
            if a != b:
                conflicts[i] |= 1 << j
                conflicts[j] |= 1 << i
                break

    @cache
    def clique(group):
        if not group:
            return 0
        b = group.bit_length() - 1
        sub = group ^ (1 << b)
        return max(clique(sub), 1 + clique(sub & conflicts[b]))

    return clique((1 << N) - 1)


@cache
def adversary(d, e, ages):
    worst = 1
    for dead in subsets(ages):
        if len(dead) > e:
            continue
        c = lower(d, tuple(x for x in ages if x not in dead))
        if c is None:
            return None
        worst = max(c, worst)
    # For this width simulate a candidate on both possible first bits
    # under every legal pattern of erased copies of that particular event.
    # The chosen bit reaches each unmasked physical lane via actual shifts.
    width = (worst - 1).bit_length()
    require(1 << width == worst, "The lower bound has no matching binary implementation")
    for event in (0, 1):
        words = evolve((event,) + (1 - event,) * d, ages)
        for gone in subsets(ages):
            if len(gone) > e:
                continue
            saved = [0] * width
            for outputs in words:
                slots = [0, *saved]
                for a, reading in zip(ages, outputs, strict=True):
                    stage = a - (d - width)
                    if a not in gone and 0 <= stage <= width:
                        slots[stage] = reading
                saved = slots[:-1]
            require(slots[-1] == event, "No matching shift-and-replace witness")
    return worst


def expected(d, e, free, groups, fees):
    out = {}
    for b in subsets(tuple(range(len(groups)))):
        a = tuple(sorted(set(free).union(*(groups[i] for i in b))))
        c = adversary(d, e, a)
        if c is not None:
            cost = sum(fees[i] for i in b)
            out[c] = min(out.get(c, cost), cost)
    val = []
    for n in sorted(out):
        if not val or out[n] < val[-1][1]:
            val.append((n, out[n]))
    return val


def reject(bad):
    try:
        proof.check(bad, timeout=120)
    except Error as exc:
        refusal = exc.__cause__
        require(
            isinstance(refusal, ProcessFailure) and refusal.code == 1 and not refusal.final,
            "Checker error unrelated to the expected refusal",
        )
        return
    raise Error("Rattle accepted a unit-inflated price")


def compare(native):
    budget = Budget(900)
    hashes = hashlib.sha256()
    rng = random.Random(5349)
    cfg, _ = load_project(ROOT / "src/wirewitness/examples/denied.json")
    sv = """module denied(input wire clk,reset,request,accept, output wire lost, output reg [4:0] stages,output wire extra);
 assign lost=request && !accept;
 always @(posedge clk) if(reset) stages<=0; else stages<={stages[3:0],lost};
 assign extra=stages[1];
 endmodule
 """
    rtl = {"denied.sv": sv}
    p = Project(
        {
            **cfg,
            "observed": ["lost", "stages"],
            "candidates": [{"name": "alias", "signals": ["extra"], "cost": 2}],
        },
        rtl,
    )
    template = Line(p, budget)
    # Yosys may intern aliases. Verify the inferred age of each actual
    # tap against its RTL label, independently of how the menu is ordered.
    physical = {"lost": 0, "extra": 2, **{f"stages[{i}]": i + 1 for i in range(5)}}
    ages = tuple(physical[t.label] for t in template.w.all_taps)
    require(template.ages == ages and set(ages) == set(range(6)), "Incorrect physical tap ages")
    print(
        "Tap order", [(t.label, v) for t, v in zip(template.w.all_taps, ages, strict=True)], flush=True
    )
    counters = Counter()

    def dedup(a):
        return list({template.ages[j]: j for j in a}.values())

    def choose(index):
        return rng.randrange(index) if index else 0

    for trial in range(900):
        d = trial % 5
        e = (trial // 5) % 3 + 1
        wireage = template.ages
        free = rng.sample(range(len(wireage)), choose(4))
        groups = [
            rng.sample(range(len(wireage)), choose(len(wireage)) + 1) for _ in range(1 + choose(6))
        ]
        fees = [rng.choice((1, 2, 7, 9, 31, 10**9)) for _ in groups]
        # Aliases across independent groups are valid. Avoid physically duplicate wires in the same option.

        free = dedup(free)
        groups = list(map(dedup, groups))
        w = SimpleNamespace(
            origin=template.w.origin,
            all_taps=template.w.all_taps,
            actions=[SimpleNamespace(cost=c) for c in fees],
            spec=template.w.spec,
        )
        market = Market(SimpleNamespace(ages=wireage, w=w), Clock(d, 2), e, free, groups)
        ref = expected(
            d, e, {wireage[i] for i in free}, [{wireage[i] for i in g} for g in groups], fees
        )
        pts, rules, _, queries = market.reconstruct(None, budget)
        require([(p.states, p.cost) for p in pts] == ref, f"Price curve mismatch in trial {trial}")
        hashes.update(canonical([trial, d, e, free, groups, fees, ref]))
        counters["cases"] += 1
        counters["impossible"] += int(not pts)
        counters["offers"] += len(pts)
        for q in queries:
            require(not root(q), f"Matrix rejected in trial {trial}")
            if native:
                proof.check([q], timeout=120)
            counters["matrix"] += 1
            counters["rows"] += len(q.rows)
        # Check fabricated lower bound by a unit higher.
        for _, detail in rules:
            if not detail["cost"]:
                continue
            claim = detail["cost"]
            win = market.window(detail["from_age"])
            labels = win.minimum(budget, table=True)[2]
            bad = verify(win, labels, claim + 1, budget)
            require(any(root(f) for f in bad), f"Inflated price validated in trial {trial}")
            if native:
                reject(bad)
            counters["rejections"] += 1

    return {**counters, "seed": 5349, "trial_sha256": hashes.hexdigest()}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--native", action="store_true", help="also check the native matrix responses")
    p.add_argument("--out", type=Path, help="save the summary to a fresh file")
    p.add_argument(
        "--compare", action="store_true", help="check every summary and the ordered trial digest"
    )
    args = p.parse_args()
    result = compare(args.native)
    if args.compare:
        expected = json.loads(Path(__file__).with_suffix(".json").read_bytes())
        require(result == expected, "Changed price or instance in the independent trials")
    if args.out:
        with args.out.open("x") as f:
            f.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(result)
