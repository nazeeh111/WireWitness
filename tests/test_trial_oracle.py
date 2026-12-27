"""Independent width oracle against small examples with known optima."""

import itertools
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from integration.width_trial import oracle


class PrefixTests(unittest.TestCase):
    def test_pairwise_overlaps_do_not_settle_the_total(self):
        # Every prefix contains at most two distinct words after reset.
        # Each pair can share a sticky reading, but no triple can.
        arcs = {0: {(w, w + 1) for w in range(3)}}
        for w in range(3):
            arcs[w + 1] = {(v, v + 4) for v in range(3) if v != w}
            arcs[w + 4] = {(w, w + 4)}
        masks = oracle.masks(0, arcs)
        self.assertEqual(masks, {1, 2, 4, 3, 5, 6})
        singles, record = oracle.readings({0, 1, 2}, "boolean", masks)
        self.assertEqual(record["minimum_direct"], [])
        self.assertEqual(len(record["minimum_total"]), 2)
        self.assertEqual(oracle.earliest(0, arcs, singles)[:2], (0, 5))

    def test_the_same_words_in_opposite_orders(self):
        # Once the target fires at 14, sticky can never expose an extra
        # positive on 10. Start with 10 instead and no raw read is needed.
        for first, second, minimum in ((10, 14, 0), (14, 10, 1)):
            arcs = {0: {(first, 1)}, 1: {(second, 1)}}
            masks = oracle.masks(0, arcs)
            _, record = oracle.readings({10, 14}, "boolean", masks)
            self.assertEqual(len(masks), 2)
            self.assertEqual(len(record["minimum_direct"]), minimum)
            self.assertEqual(len(record["minimum_total"]), 2)

    def test_covers_against_direct_enumeration(self):
        # All incidence matrices with four sites and three wrong functions.
        for rows in itertools.product(range(8), repeat=4):
            if rows[0] | rows[1] | rows[2] | rows[3] != 7:
                continue
            smallest = min(
                len(selected)
                for k in range(1, 4)
                for selected in itertools.combinations(rows, k)
                if all(any(row & bit for row in selected) for bit in (1, 2, 4))
            )
            self.assertEqual(len(oracle.cover(dict(enumerate(rows)), 7)), smallest)


if __name__ == "__main__":
    unittest.main()
