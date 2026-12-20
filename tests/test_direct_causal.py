"""Regression cases for a current sample that completely fixes the event."""

from types import SimpleNamespace
from unittest import TestCase

from wirewitness import causal
from wirewitness.common import Budget, Error, Limit


def source(extra=0):
    # A counter that reports the first enabled step at zero. The active counter may stall.
    moves = []
    out = {q: [] for q in range(128)}
    for q, row in out.items():
        for pin in range(2 << extra):
            enable = pin & 1
            tick = int(enable and q == 0)
            word = tick + 2 * (pin >> 1)
            row.append(len(moves))
            moves.append([q, word, tick, (q + enable) % 128, pin])
    return SimpleNamespace(states=list(out), initial=[0], moves=moves, out=out)


class DirectTests(TestCase):
    def test_powerset_and_arc_caps(self):
        for extra in (0, 2):
            p = source(extra)
            symbols = [r[1] & 1 for r in p.moves]
            budget = Budget()
            if extra == 0:
                with self.assertRaises(Limit):
                    causal.beliefs(p, symbols, budget)
            else:
                self.assertGreater(symbols.count(0) ** 2, causal.MAX_ARCS)
            self.assertIsNone(causal.conflict(p, 1, budget))
            record = causal.suffix(p, symbols, budget)
            causal.check_suffix(p, symbols, record)
            self.assertEqual(record["history"], 0)
            machine = causal.synthesize(p, symbols, 1, budget)
            self.assertEqual(machine, {"support": [p.states], "table": [[[0, 0, 0], [1, 1, 0]]]})
            p.moves[-1][2] = 1
            with self.assertRaises(Error):
                causal.check_suffix(p, symbols, record)
