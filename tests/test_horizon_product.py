"""Regressions for ordered product paths and deferred move lookup."""

import unittest
from types import SimpleNamespace

from wirewitness import horizon_graph as graph
from wirewitness.common import Budget, Error
from wirewitness.horizon_witness import validate


def plant(rows, n):
    return SimpleNamespace(
        moves=[(*r, i) for i, r in enumerate(rows)], states=range(n), initial=[0], free=0, groups=[]
    )


class ProductTests(unittest.TestCase):
    def test_ordered_pair_changes_sides(self):
        # Every clock swaps the two states. Only the second clock returns
        # the ordered pair. The absolute phase is available only from reset.
        p = plant([(0, 0, 0, 1), (1, 0, 1, 0)], 2)
        self.assertEqual(graph.analyze(p, 0, Budget())[0], 0)
        delay, _, row = graph.analyze(p, 0, Budget(), lookback="finite")
        self.assertIsNone(delay)
        validate(p, row, lookback="finite")
        self.assertEqual(row["past_loop_end"], 2)
        self.assertEqual(len(row["bad"]) - row["loop"], 2)
        for change in ({"past_loop_end": 1}, {"loop": row["loop"] + 1}):
            with self.assertRaises(Error):
                validate(p, {**row, **change}, lookback="finite")

    def test_mark_can_share_endpoints_with_unmarked_step(self):
        p = plant([(0, 0, 0, 0), (0, 2, 0, 0), (0, 2, 1, 0)], 1)
        delay, _, row = graph.analyze(p, 1, Budget(), lookback="finite")
        self.assertIsNone(delay)
        validate(p, row, lookback="finite")
        self.assertEqual(row["bad"][row["mark"]], 2)
        self.assertEqual(row["clear"][row["mark"]], 0)
