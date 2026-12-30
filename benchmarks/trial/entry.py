"""Compare compressed predecessor ranks with the physical pair search and branching examples.

No captured outcomes are inferred here. The small graphs use fully
enumerated survivors; the large families stipulate a prior calibration bit.
"""

import argparse
import json
from collections import Counter

from clocks import Experiment, distances, estimates, plants, require
from frontier import family, split
from recovery import Receipts, observations, responses

from wirewitness import trial_cutoff as cutoff
from wirewitness import trial_entry as entry
from wirewitness import trial_inference as infer
from wirewitness import trial_inference_claims as claims
from wirewitness.trial_model import Campaign


def graph(arcs):
    bits = max(w for _, w, _ in arcs).bit_length()
    return Campaign(bits, [0], [(s, w, 0, t, j) for j, (s, w, t) in enumerate(arcs)], "boolean")


def separate_distances(n, arcs, f, cap):
    """Reference with a separate multi-source search per word and no surcharge."""
    all_words = (1 << n) - 1
    reset = distances(arcs, [0], all_words)
    support = set(f.free)
    zero = sum(1 << w for w in f.zero)
    quiet = distances(arcs, [0], zero)
    base = 0
    gaps = []
    for x in support:
        origins = [t for _, y, t in arcs if y != x and y in support]
        reached = distances(arcs, origins, all_words)
        starts = {s for s, w, _ in arcs if w == x}
        raw = min(min(reached.get(s, 1 + reset[s]), 1 + reset[s]) for s in starts) + 1
        base += raw
        options = [2 + quiet[s] for s in starts if s in quiet]
        if options:
            gaps.append(min(options) - raw)
    require(len(gaps) + cap >= len(support), "Infeasible allowance")
    return base + sum(sorted(gaps)[: len(support) - cap])


def row_observation(row, setup, priced, optimum):
    row["tested"] += 1
    row["setup_tight"] += int(setup == optimum)
    row["entry_tight"] += int(priced == optimum)
    row["combined_tight"] += int(max(setup, priced) == optimum)
    row["stronger"] += int(priced > setup)
    row["weaker"] += int(priced < setup)


def small(receipts):
    rows = {"all": Counter(), "minimum_access": Counter()}
    for states, n, arcs in plants():
        c = graph(arcs)
        e = Experiment(states, n, arcs)
        for belief in e.evidence():
            tables, f, low = observations(n, belief)
            if not f.free:
                continue
            direct, base, prior, _ = estimates(
                n, arcs, sum(1 << w for w in f.free), sum(1 << w for w in f.zero)
            )
            _, minimum = infer.recovery(c, f, low, separate=True)
            for cap in range(direct, len(f.free) + 1):
                prices = entry.propose(c, f, cap)
                require(prices.lower == separate_distances(n, arcs, f, cap), "Two-origin error")
                setup = infer.clock_bound(c, f, minimum, cap).lower
                optimum = e.optimum(e.unresolved(belief), cap, len(f.free))
                adaptive = e.optimum(e.unresolved(belief, max(tables)), cap)
                path = entry.chain(c, f, low, cap)
                steps = infer.commands(c, path)
                responses(arcs, steps, tables)
                require(sum(q.raw for q in path) <= cap, "Chain overspent")
                require(
                    max(prices.lower, setup) <= adaptive == optimum <= len(steps),
                    (arcs, belief, cap, optimum, prices.lower),
                )
                row_observation(rows["all"], setup, prices.lower, optimum)
                rows["all"]["chain_shortest"] += int(len(steps) == optimum)
                if cap == direct:
                    require((base, prior) == (setup, max(setup, prices.lower)), "Changed gap price")
                    row_observation(rows["minimum_access"], setup, prices.lower, optimum)
                if prices.lower > setup:
                    receipts.add(entry.question(c, f, cap, prices))
        e.close()
    return rows


def repeated(receipts):
    """Controllers with many revisits. Minimum direct access can be insufficiently informative about time."""
    row = Counter()
    for options in range(16):
        arcs = [(0, 0, 1), (0, 1, 2), (1, 2, 1), (1, 3, 2), (2, 4, 0)]
        extra = [(1, 1, 0), (0, 3, 1), (2, 3, 2), (2, 0, 2)]
        arcs.extend(e for j, e in enumerate(extra) if options >> j & 1)
        c = graph(arcs)
        for zeros, ones in [(set(), set()), ({0}, set()), (set(), {0}), ({1}, {3})]:
            f = infer.Findings(
                dict.fromkeys(zeros, 0),
                dict.fromkeys(ones, 0),
                frozenset(set(range(5)) - zeros - ones),
            )
            _, minimum = infer.recovery(c, f, None, separate=True)
            blocked = sum(q.raw for q in minimum)
            for cap in range(len(f.free) + 1):
                optimum = split(arcs, f.free, zeros, cap, physical=True)
                if cap < blocked:
                    require(optimum is None, "Direct access claimed impossible")
                    row["insufficient"] += 1
                    continue
                prices = entry.propose(c, f, cap)
                setup = infer.clock_bound(c, f, minimum, cap).lower
                require(max(prices.lower, setup) <= optimum, "Overclaim on cyclic search")
                row_observation(row, setup, prices.lower, optimum)
                no_tax = entry.propose(c, f, len(f.free))
                require(no_tax.lower <= prices.lower, "Invalid direct credit price")
                row["without_surcharge_tight"] += int(no_tax.lower == optimum)
                if prices.lower > setup:
                    receipts.add(entry.question(c, f, cap, prices))
    return row


def scaling(receipts):
    rows = []
    for n in (5, 6, 7, 12, 24, 48, 63):
        c = graph(family(n))
        f = infer.Findings({}, {2 * n: 0}, frozenset(range(2 * n)))
        reach, original = infer.recovery(c, f, None)
        setup = infer.clock_bound(c, f, original, n).lower
        old = len(infer.commands(c, original))
        new, cert = entry.refine(c, f, None, original, n, setup)
        cost = len(infer.commands(c, new))
        require(cost == 4 * n and sum(q.raw for q in new) == n, "Wrong branch schedule")
        # Check pairwise response isolation directly at the credited sites.
        for i in range(n):
            a, b = new[2 * i : 2 * i + 2]
            require(
                (a.reset, b.reset) == (True, False)
                and (a.raw, b.raw) == (False, True)
                and b.word == a.word + n
                and 0 <= a.word < n,
                "Branch not recovered",
            )
        require(len({q.word for q in new}) == 2 * n, "Repeated test")
        question, record = cert
        require(record["lower"] == cost, "Loose price on branch family")
        receipts.add(question)
        receipts.add(claims.isolates(c, f, reach, new))
        rows.append(
            {
                "branches": n,
                "free": 2 * n,
                "states": 2 * n + 1,
                "moves": len(c.moves),
                "direct": n,
                "original": old,
                "setup": setup,
                "clocks": cost,
                "entry": record["lower"],
                "price_gates": len(question.gates),
                "rank_rows": len(record["ranks"]),
                "explicit_levels": (2 * n) * (2 * n + 1),
                "sparse_cut": bool(cutoff.propose(c, f, n, cost)),
            }
        )
    return rows


def study(native):
    receipts = Receipts(native)
    return {
        "comparison": small(receipts),
        "cycles": repeated(receipts),
        "branches": scaling(receipts),
        "transcripts": receipts.report(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--native", action="store_true", help="check every reported frame using both programs"
    )
    print(json.dumps(study(parser.parse_args().native), sort_keys=True, indent=2))
