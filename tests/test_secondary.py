"""Focused discovery regressions on explicit reachable transition tables."""

import unittest
from collections import defaultdict
from itertools import product
from types import SimpleNamespace

from wirewitness.common import Budget
from wirewitness.horizon_graph import discover
from wirewitness.horizon_witness import history_depth, truncate
from wirewitness.plant import Plant


def find(rows, initial, free, costs):
    p = SimpleNamespace(
        moves=[(*r, i) for i, r in enumerate(rows)],
        free=free,
        independent=0,
        costs=costs,
        initial=initial,
        states=range(1 + max(max(src, dst) for src, _, _, dst in rows)),
        groups=[1 << j for j in range(len(costs))],
        out=defaultdict(list),
    )
    for i, row in enumerate(rows):
        p.out[row[0]].append(i)
    p.mask = Plant.mask.__get__(p)
    rec = discover(p, Budget(), lookback="finite")
    return p, rec["bands"], rec["witnesses"]


def nonmonotone():
    # x1, x2, y1, mismatch1, mismatch2. Compare x2 with today's y.
    rows = []
    for q, x, y in product(range(32), range(2), range(2)):
        event = (q >> 1 & 1) ^ y
        word = x | ((q & 4) >> 1) | (event << 2) | ((q & 16) >> 1)
        nxt = x | ((q & 1) << 1) | (y << 2) | (event << 3) | ((q & 8) << 1)
        rows.append((q, word, event, nxt))
    return rows


class Secondary(unittest.TestCase):
    def test_lower_price_can_need_more_past(self):
        # Direct event, then request with delayed response, then delayed event.
        _, bands, _ = find(nonmonotone(), [0], 0, [1, 1, 5, 1])
        self.assertEqual(
            [(b["start"], b["selected"], history_depth(b["ranks"])) for b in bands],
            [(0, [2], 0), (1, [0, 1], 2), (2, [3], 0)],
        )

    def test_tied_plan_must_attain_shortest_history(self):
        rows = [(q, x | q << 1, q, x) for q, x in product(range(2), repeat=2)]
        _, bands, _ = find(rows, [0], 0, [1, 1])
        self.assertEqual([(b["selected"], history_depth(b["ranks"])) for b in bands], [([1], 0)])

    def test_switch_at_equal_price_clips_both_arms(self):
        # A public phase letter synchronizes paired three-step prefix and
        # five-step suffix cycles. The two cheaper pins first differ at
        # offsets -2 and +3. The third pin differs only at the target.
        rows = []
        for lane in (0, 1):
            start, later = 3 * lane, 6 + 5 * lane
            for i in range(3):
                rows.append((start + i, 8 * (i + 1) + lane * (i == 1), 0, start + (i + 1) % 3))
            rows.append((start, 4 * lane, lane, later))
            for i in range(5):
                rows.append((later + i, 8 * (i + 4) + 2 * lane * (i == 2), 0, later + (i + 1) % 5))
        p, bands, rows = find(rows, [0, 3], 15 << 3, [2, 2, 6])
        self.assertEqual(
            [(b["start"], b["selected"], history_depth(b["ranks"])) for b in bands],
            [(0, [0], 2), (3, [1], 0)],
        )
        first = bands[0]
        self.assertEqual(first["shorter"]["charges"], [[0, 3]])
        before = rows[first["pairs"][0]]
        shorter = rows[first["shorter"]["pairs"][0]]
        after = rows[bands[1]["pairs"][0]]
        self.assertEqual(truncate(p, before, 2, history="finite")["different"], [0, 2])
        self.assertEqual(truncate(p, shorter, 2, history=1)["different"], [2])
        self.assertEqual(truncate(p, after, None, history="finite")["different"], [0, 1, 2])

    def test_clipped_secondary_packing_gap(self):
        # Buy the previous nonzero bit for 6. Without that prior sample a
        # triangle with costs 3,4,4 must be hit at price >=7.
        code = (0, 3, 5, 6)
        rows = [(s, code[s] | 8 * int(t != 0), int(s != 0), t) for s, t in product(range(4), repeat=2)]
        p, (b,), witnesses = find(rows, [0], 0, [3, 4, 4, 6])
        self.assertEqual((b["selected"], history_depth(b["ranks"])), ([3], 1))
        short = b["shorter"]
        self.assertFalse(short["hidden"])
        self.assertIsNone(short["charges"])
        cuts = sorted(truncate(p, witnesses[j], None, history=0)["different"] for j in short["pairs"])
        self.assertEqual(cuts, [[0, 1], [0, 2], [1, 2]])

    def test_last_step_moves_target(self):
        # At D0 history can remove the first edge. At D1 the target
        # must be that first edge, which needs the paid low pin.
        rows = [(0, 0, 0, 1), (0, 1, 1, 1), (1, 0, 0, 2), (1, 3, 1, 2)]
        _, bands, _ = find(rows, [0], 2, [2])
        self.assertEqual(
            [(b["start"], b["selected"], history_depth(b["ranks"])) for b in bands],
            [(0, [], 1), (1, [0], 0)],
        )


if __name__ == "__main__":
    unittest.main()
