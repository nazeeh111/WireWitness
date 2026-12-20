"""Standalone all-delay regression test. No compiler search in the oracle."""

import unittest
from collections import defaultdict
from functools import cache, reduce
from itertools import combinations
from operator import or_
from random import Random
from types import SimpleNamespace

from wirewitness.common import Budget
from wirewitness.horizon_graph import discover


def least_delay(plant, mask):
    """Propagate all observation histories as subsets, then tag one event."""
    edges = defaultdict(list)
    for s, word, bit, dst, _ in plant.moves:
        edges[s].append((word & mask, bit, dst))

    def step(states, colour=None):
        image = defaultdict(set)
        for s in states:
            for w, b, t in edges[s]:
                if colour is None or colour == b:
                    image[w].add(t)
        return {w: frozenset(t) for w, t in image.items()}

    pending = [frozenset(plant.initial)]
    seen = set(pending)
    tagged = set()
    while pending:
        here = pending.pop()
        a, b = step(here, 0), step(here, 1)
        tagged.update((a[w], b[w]) for w in a.keys() & b.keys())
        for nxt in step(here).values():
            if nxt not in seen:
                seen.add(nxt)
                pending.append(nxt)
    # A longer common suffix repeats a concrete ordered state pair, so it
    # can be pumped and truncated to give a conflict at every delay.
    for d in range(len(plant.states) ** 2 + 1):
        if not tagged:
            return d
        next_tagged = set()
        for clear, bad in tagged:
            a, b = step(clear), step(bad)
            next_tagged.update((a[w], b[w]) for w in a.keys() & b.keys())
        tagged = next_tagged
    return None


def check(n, rows, groups, prices):
    # Bit 3 is free. Groups may overlap anywhere in the three lower bits.
    def mask(js):
        return reduce(or_, (groups[j] for j in js), 8)

    p = SimpleNamespace(
        states=range(n),
        initial=(0,),
        moves=[(*r, j) for j, r in enumerate(rows)],
        groups=groups,
        free=8,
        costs=prices,
        mask=mask,
    )

    def price(js):
        return None if js is None else sum(prices[j] for j in js)

    @cache
    def bound(pins):
        return least_delay(p, pins)

    scores = [
        (bound(mask(js)), price(js))
        for k in range(len(groups) + 1)
        for js in combinations(range(len(groups)), k)
    ]
    expected = []
    for d in sorted({0} | {d for d, _ in scores if d is not None}):
        best = min((c for wait, c in scores if wait is not None and wait <= d), default=None)
        if not expected or best != expected[-1][1]:
            expected.append((d, best))
    record = discover(p, Budget())
    got = [(band["start"], price(band["selected"])) for band in record["bands"]]
    if got != expected:
        raise AssertionError((rows, prices, expected, got))
    for band in record["bands"]:
        if band["selected"] is not None:
            wait = bound(mask(band["selected"]))
            if wait is None or wait > band["start"]:
                raise AssertionError((rows, prices, wait, band))
    return record


class DelayOracle(unittest.TestCase):
    def test_gap(self):
        rows = [(0, w, int(w != 0), 0) for w in (0, 3, 5, 6)]
        rec = check(1, rows, [1, 2, 4], [3, 4, 4])
        # The minimum price is 7. Integral capacity gives at most 5.
        self.assertIsNone(rec["bands"][0]["charges"])

    def test_distinct_reports_and_terminal(self):
        # Two lanes have single-edge reports at delays one and two.
        rows = [
            (0, 1, 1, 1),
            (0, 0, 0, 2),
            (0, 9, 1, 3),
            (0, 8, 0, 4),
            (1, 2, 0, 5),
            (2, 0, 0, 5),
            (5, 0, 0, 5),
            (3, 0, 0, 6),
            (4, 0, 0, 7),
            (6, 4, 0, 5),
            (7, 0, 0, 5),
        ]
        for model, expected in ((rows, [1, 2]), (rows[:-1], [1])):
            bands = check(8, model, [1, 2, 4], [6, 1, 2])["bands"]
            self.assertEqual([(b["start"], b["selected"]) for b in bands], [(0, [0]), (2, expected)])

    def test_prices(self):
        rng = Random(849)
        for i in range(1024):
            with self.subTest(case=i):
                n = rng.randint(2, 4)
                rows = [(0, 0, 0, rng.randrange(n)), (0, 1, 1, rng.randrange(n))]
                for s in range(n):
                    for _ in range(rng.randrange(4)):
                        rows.append((s, rng.randrange(16), rng.randrange(2), rng.randrange(n)))
                rng.shuffle(rows)
                check(n, rows, [1, 2, 4, rng.randint(1, 7)], [1, 3, 5, 1 + i % 7])


if __name__ == "__main__":
    unittest.main()
