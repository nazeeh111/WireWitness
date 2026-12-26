"""Cross-check factored covers against literal subsets and corrupt their price proof."""

import random
import unittest
from copy import deepcopy
from dataclasses import replace
from itertools import product

from wirewitness import proof
from wirewitness.common import Budget, Error
from wirewitness.coverage import Window
from wirewitness.coverage_matrix import verify


def brute(lo, hi, free, groups, costs, count):
    prices = []
    for flags in product(range(2), repeat=len(groups)):
        pay = 0
        used = free
        for i, buy in enumerate(flags):
            if buy:
                pay += costs[i]
                used |= groups[i]
        if sum(used >> i & 1 for i in range(lo, hi + 1)) >= count:
            prices.append(pay)
    return min(prices, default=None)


def discharged(queries):
    for frame in queries:
        for row in frame.rows:
            bits = list(row)
            for a, b in frame.gates:
                bits.append(1 - (bits[a] & bits[b]))
            if bits[frame.root]:
                return False
    return True


class Coverage(unittest.TestCase):
    def test_selection_and_the_two_moves_of_every_layer(self):
        rng = random.Random(71023)
        budget = Budget(240)
        for n in range(1, 9):
            for _ in range(21):
                d = rng.randrange(10)
                lo = rng.randrange(d + 1)
                need = rng.randrange(2, 6)
                free = rng.randrange(1 << 11) & rng.randrange(1 << 11)
                groups = [rng.randrange(1 << 11) for _ in range(n)]
                costs = [rng.choice((1, 2, 5, 36, 10**9)) for _ in groups]
                w = Window(lo, d, need, free, groups, costs)
                expected = brute(lo, d, free, groups, costs, need)
                answer = w.minimum(budget, table=True)
                self.assertEqual(None if answer is None else answer[0], expected)
                if not answer:
                    continue
                cost, pick, book = answer
                self.assertEqual(sum(costs[i] for i in pick), cost)
                self.assertEqual(
                    brute(lo, d, free, [groups[i] for i in pick], [0] * len(pick), need), 0
                )
                if cost:
                    self.assertTrue(discharged(verify(w, book, cost, budget)))
                    self.assertFalse(discharged(verify(w, book, cost + 1, budget)))

    def test_only_repeated_ages_need_live_columns(self):
        # 2^96 unconstrained purchases. Identical widths regardless of
        # whether the bits are adjacent or hundreds of samples apart.
        for step in (1, 5):
            win = Window(0, 511, 3, 0, [1 << (i * step) for i in range(96)], list(range(96, 0, -1)))
            budget = Budget(90)
            self.assertEqual(max(g.before | g.after for g in win.stages), 0)
            cost, buy, book = win.minimum(budget, table=True)
            self.assertEqual((cost, buy), (6, (93, 94, 95)))
            self.assertLess(sum(map(len, book)), 112)
            self.assertTrue(discharged(verify(win, book, cost, budget)))

    def test_a_cheap_merged_path_cannot_be_omitted(self):
        # The late pin is expensive. A shared pin in both early groups
        # counts only once. A single cheap row can have many predecessors.
        w = Window(0, 4, 3, 0, [3, 6, 6, 16], [3, 4, 4, 11])
        budget = Budget(90)
        price, _, book = w.minimum(budget, table=True)
        self.assertEqual(price, 7)
        self.assertTrue(discharged(verify(w, book, price, budget)))
        for i, layer in enumerate(book):
            for j in range(len(layer)):
                missing = deepcopy(book)
                del missing[i][j]
                if i == 0:
                    with self.assertRaises(Error):
                        verify(w, missing, price, budget)
                else:
                    self.assertFalse(discharged(verify(w, missing, price, budget)))
        book[0][0][0] = True
        with self.assertRaises(Error):
            verify(w, book, price, budget)

    @unittest.skipUnless(proof.executable(), "requires Rattle")
    def test_native_price_and_transition_corruption(self):
        w = Window(1, 6, 3, 1, [0b110, 0b1100, 0b101000, 0b1000000], [3, 3, 5, 5])
        b = Budget(300)
        price, _, labels = w.minimum(b, table=True)
        frames = verify(w, labels, price, b)
        self.assertEqual(price, 6)
        self.assertEqual(len(proof.check(frames, timeout=420)), 1)
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check(verify(w, labels, price + 1, b), timeout=420)
        frame = frames[0]
        row = bytearray(frame.rows[0])
        row[frame.inputs.index("total.0")] ^= 1
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check([replace(frame, rows=(bytes(row), *frame.rows[1:]))], timeout=420)
