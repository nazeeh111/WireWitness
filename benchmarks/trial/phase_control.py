"""Independent controls for packed routes and two-phase lower bounds.

The physical suite uses every ambiguous belief from clocks.py. The
synthetic suite adds repeated labels and correlated, stipulated priors
which need not be captures on the graph. Compare structural bounds in
isolation, before any sparse distance certificate. Use --native to replay
the synthetic routing and price questions through both native programs.
"""

import argparse
import json
import random
from collections import Counter

from adaptive import campaign, closed, policy
from clocks import Experiment, estimates, plants
from recovery import Receipts, observations, responses

from wirewitness import trial_anchor, trial_entry, trial_packed
from wirewitness import trial_inference as infer
from wirewitness import trial_inference_claims as checks
from wirewitness.spec import require

SEED = 73129


def route(c, f, arcs, tables, cap, ceiling):
    plan = trial_packed.solve(c, f, cap, ceiling)
    require(plan and len(plan) == len(f.free), "Missing packed solution")
    require(sum(q.raw for q in plan) <= cap, "Exceeded direct budget")
    steps = infer.commands(c, plan)
    responses(arcs, steps, tables)
    require(not trial_packed.solve(c, f, cap, len(steps) - 1), "Shorter packed solution")
    return plan, len(steps)


def physical(graphs):
    counts = Counter()
    for states, n, arcs in graphs:
        e = Experiment(states, n, arcs)
        c = campaign(n, arcs)
        counts["graphs"] += 1
        for belief in e.evidence():
            tables, f, _ = observations(n, belief)
            if not f.free:
                continue
            pairs = e.unresolved(belief)
            zeros = sum(1 << w for w in f.zero)
            free = sum(1 << w for w in f.free)
            floor, *_ = estimates(n, arcs, free, zeros)
            for cap in range(floor, len(f.free) + 1):
                optimum = e.optimum(pairs, cap, len(f.free))
                _, clocks = route(c, f, arcs, tables, cap, optimum)
                require(clocks == optimum, "Different physical optimum")
                counts["budgets"] += 1
                counts["interior"] += int(floor < cap < len(f.free))
        e.close()
    return counts


def synthetic():
    """Augment each three-state base graph by two new, repeated-label moves."""
    rng = random.Random(SEED)
    for states, n, arcs in plants():
        if states != 3:
            continue
        labels = rng.sample(range(n), 2)
        extra = [
            rng.choice(
                [(s, w, t) for s in range(states) for t in range(states) if (s, w, t) not in arcs]
            )
            for w in labels
        ]
        x, y, z = rng.sample(range(n), 3)
        # At least one of x and y must fire. Optionally force z low.
        yield [*arcs, *extra], (1 << x) | (1 << y), rng.randrange(2) << z


def prices(arcs, high, zero, receipt, *, last_only=False):
    n = max(w for _, w, _ in arcs) + 1
    belief = sum(1 << t for t in range(1 << n) if t & high and not t & zero)
    tables, f, _ = observations(n, belief)
    require(1 < len(tables) < 1 << len(f.free), "Expected correlated surviving tables")
    feasible, _ = policy(arcs, tables)
    c = campaign(n, arcs)
    reach, simple = infer.recovery(c, f, None, separate=True)
    floor = sum(q.raw for q in simple)
    ceiling = len(infer.commands(c, simple))
    for cap in range(len(f.free) if last_only else floor, len(f.free) + 1):
        plan, clocks = route(c, f, arcs, tables, cap, ceiling)
        require(feasible(cap, clocks) and not feasible(cap, clocks - 1), "Different adaptive optimum")
        setup = infer.clock_bound(c, f, simple, cap)
        entry = trial_entry.propose(c, f, cap, strengthen=True)
        phase = trial_anchor.propose(c, f, cap, 120)
        require(max(setup.lower, entry.lower, phase["lower"]) <= clocks, "Overpriced task")
        claim = trial_anchor.question(c, f, cap, phase)
        require(closed(claim), "Rejected phase price")
        receipt.add(claim)
        receipt.add(trial_entry.question(c, f, cap, entry))
        receipt.add(checks.isolates(c, f, reach, simple))
        for task in checks.tradeoff(c, f, reach, simple, plan, cap):
            receipt.add(task)
        yield {
            "cap": cap,
            "setup": setup.lower,
            "entry": entry.lower,
            "phase": phase["lower"],
            "optimum": clocks,
        }


def compare(cases, receipt):
    counts = Counter()
    for args in cases:
        counts["graphs"] += 1
        for row in prices(*args, receipt):
            counts["budgets"] += 1
            before = max(row["setup"], row["entry"])
            phase, optimum = row["phase"], row["optimum"]
            counts["prior_tight"] += int(before == optimum)
            counts["phase_tight"] += int(phase == optimum)
            counts["joint_tight"] += int(max(before, phase) == optimum)
            counts["stronger"] += int(phase > before)
            counts["weaker"] += int(phase < before)
    return counts


def counterexample(receipt):
    # Each reset chooses one of two absorbing states via known-zero word 0.
    # Testing both loops at both states costs 2 resets + 2 entries + 4 words.
    # An ordinary self-loop earns <= 1 + surcharge. Only the distinguished
    # loop can add an extra two, so every one-anchor bound is at most six.
    arcs = [(0, 0, 1), (0, 0, 2), (1, 1, 1), (1, 2, 1), (2, 3, 2), (2, 4, 2)]
    high, zero = 10, 1
    (row,) = prices(arcs, high, zero, receipt, last_only=True)
    require(row["optimum"] == 8 and row["phase"] == 6, "Changed two-branch control")
    return {**row, "arcs": arcs, "positive_mask": high, "zero_mask": zero}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--native", action="store_true", help="run both checkers on structural questions"
    )
    receipt = Receipts(parser.parse_args().native)
    controls = physical(plants())
    require(controls == {"graphs": 328, "budgets": 35519, "interior": 5280}, "Changed physical cases")
    out = {
        "physical": controls,
        "seed": SEED,
        "synthetic": compare(synthetic(), receipt),
        "counterexample": counterexample(receipt),
        "transcripts": receipt.report(),
    }
    print(json.dumps(out, sort_keys=True, indent=2))
