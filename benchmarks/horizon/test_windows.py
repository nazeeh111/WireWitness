"""Run with python3 test_windows.py. No compiler, SAT library or RTL tools needed."""

import unittest
from functools import reduce
from itertools import combinations, pairwise, product
from operator import or_

if __package__:
    from .windows import Windows
else:
    from windows import Windows


class WindowTests(unittest.TestCase):
    def test_staircase(self):
        # Distinct states share only their pair's public letter. It maps
        # both endpoints to the corresponding endpoints of the next pair.
        changed = [0, 33, 8, 16, 34, 8, 16, 4, 0]
        targets = [1, 4, 7]
        costs = [3, 4, 5, 2, 2, 5]
        rows = []
        for j, (src, dst) in enumerate(pairwise(combinations(range(5), 2))):
            for role, (s, t) in enumerate(zip(src, dst, strict=True)):
                word = ((j + 1) << 6) | (role * changed[j])
                rows.append((s, word, int(role and j in targets), t))
        # Private letters allow indefinite runs without shared stalling.
        rows.extend((s, (s + 10) << 6, 0, s) for s in range(5))
        w = Windows(rows, [0], 15 << 6, [1 << k for k in range(6)], costs)
        for h, d in product(range(11), repeat=2):
            # A conflict at j survives only if its entire interval fits
            # and the purchase misses every differing pin on that interval.
            cuts = [reduce(or_, changed[j - h : j + d + 1]) for j in targets if h <= j <= 8 - d]
            ok = [m for m in range(64) if all(m & cut for cut in cuts)]
            self.assertEqual([m for m in w.masks if w.status(m, h, d) != "ambiguous"], ok)
            prices = {m: sum(c for k, c in enumerate(costs) if m >> k & 1) for m in ok}
            best = min(prices.values())
            self.assertEqual(w.plans(h, d), (best, [m for m in ok if prices[m] == best]))
        self.assertEqual([w.best(d)[1] for d in range(9)], [8, 8, 5, 5, 5, 2, 2, 2, 0])

    def test_terminal_price_can_rise(self):
        # Only the second edge reports its event for free. At H1 D0 the
        # second edge is the target. At D1 the target must be the first.
        rows = [(0, 0, 0, 1), (0, 2, 1, 1), (1, 0, 0, 2), (1, 3, 1, 2)]
        for paid in (True, False):
            w = Windows(rows, [0], 1, [2] if paid else [], [2] if paid else [])
            self.assertEqual(w.status(0, 1, 0), "exact")
            self.assertEqual(w.best(0), (0, 1, [0]))
            self.assertEqual(w.best(1), (2, 0, [1]) if paid else ("hidden", None, []))
            self.assertEqual(w.plans(1, 1), ("empty", []))
            self.assertEqual(w.best(2), ("empty", None, []))

    def test_phase_and_unreachable_state(self):
        # Two independently reachable phases despite a unique initial state.
        w = Windows([(0, 0, 0, 1), (1, 0, 1, 0)], [0], 0, [], [])
        self.assertEqual(w.plans(10**20, 10**20), ("hidden", []))
        self.assertEqual(w.cuts(None, 0), [0])
        w = Windows([(0, 0, 0, 0), (1, 0, 1, 1)], [0], 0, [], [])
        self.assertEqual(w.status(0, 71, 53), "clear")
        self.assertEqual(w.plans(71, 53), (0, [0]))

    def test_history_adds_an_optimum_without_lowering_price(self):
        # Target is the previous input. A package overlaps both single pins.
        rows = [(q, q | x << 1, q, x, x) for q, x in product(range(2), repeat=2)]
        w = Windows(moves=rows, initial=[0], free=0, groups=[1, 2, 3], costs=[1, 1, 1])
        self.assertEqual(w.projections, 4)
        self.assertEqual(w.plans(None, 0), (1, [1, 2, 4]))
        self.assertEqual(w.best(0), (1, 0, [1, 4]))
        self.assertEqual(w.least(2, 0), 1)

    def test_four_sample_filter(self):
        # The state is the stored bit and the three most recent samples.
        # A bypass exposes raw data while storage continues updating.
        for enabled in (True, False):
            rows = []
            for q, data, active in product(range(16), range(2), range(2)):
                if enabled and not active:
                    continue
                old = q >> 3
                window = ((q & 7) << 1) | data
                new = data if window in (0, 15) else old
                visible = old if active else data
                word = visible | (active << 1) | (old << 2) | (data << 3)
                rows.append((q, word, int(new > old), (new << 3) | (window & 7)))
            w = Windows(rows, [0], 3, [4, 8], [2, 4])
            for h in range(3):
                self.assertEqual(w.plans(h, 0), ("hidden", []))
            self.assertEqual(w.best(0), (4, 3, [2]) if enabled else (6, 3, [3]))
            self.assertEqual(w.best(1), (0, 0, [0]) if enabled else (2, 0, [1]))

    def test_exponential_antichain(self):
        # One hidden position on a ring, carrying a bit. A wrap stores x.
        # After n clocks each position has a forced bit, independently
        # chosen by one of the last n letters. All 2**n images are maximal.
        for n in (1, 3, 6):
            rows = [
                (2 * i + b, x, b, 2 * (i + 1) + b if i + 1 < n else x)
                for i, b, x in product(range(n), range(2), range(2))
            ]
            w = Windows(rows, [0], 1, [], [])
            self.assertEqual((w.hcap, w.dcap, w.max_width), (n, 0, 2**n))

    def test_packing_gap(self):
        rows = [(0, v, int(v != 0), 0) for v in [0, 3, 5, 6]]
        w = Windows(rows, [0], 0, [1, 2, 4], [3, 4, 4])
        self.assertEqual(w.cuts(0, 0), [3, 5, 6])
        self.assertEqual(w.plans(0, 0), (7, [3, 5]))
        # Every charged pair consumes capacity on two pins. Total is 11.
        self.assertEqual(w.best(10**12), (7, 0, [3, 5]))


if __name__ == "__main__":
    unittest.main()
