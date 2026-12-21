"""Independent direct-word checks, arbitrary-state labels and negative controls."""

import unittest
from copy import deepcopy
from itertools import pairwise, product

from oracle import audit, build, compare, evaluator, exhaustive, qualified, run
from workloads import axil, cases, fixed, qualify


def hand(name, xs):
    """Predicates written on chronological symbol sequences, outside the AIG reader."""
    if name.startswith("axil_d"):
        return xs[0] in (6, 7) and xs[1] == 0
    if name == "filter_rise":
        return all(x & 1 for x in xs) and not xs[-1] & 2
    if name == "dispatch_toggle":
        return xs[-1] != xs[-2]
    if name == "bank_hazard":
        return xs[0] == xs[1] and xs[0] >= 2
    if name == "sync10101":
        return xs == (1, 0, 1, 0, 1)
    if name == "parity5":
        return sum(xs) % 2
    raise ValueError(name)


class ReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = {c["name"]: c for c in cases()}
        cls.machines = {name: build(c) for name, c in cls.cases.items()}

    def test_full_words(self):
        count = 0
        for name, c in self.cases.items():
            if name == "qualify64":
                continue
            machine = self.machines[name]
            output, _ = evaluator(c)
            # Include every redundant tap, not just packed raw histories.
            for seq in product(range(1 << len(c["pins"])), repeat=machine["depth"] + 1):
                bit = hand(name, seq)
                self.assertEqual(output(seq), bit)
                self.assertEqual(run(machine, 0, seq)[0][-1], bit)
                count += 1
        self.assertEqual(count, 33172)

    def test_no_two_consecutive_pending_writes(self):
        for d in range(1, 5):
            m = build(axil(d))
            codes = {
                tuple(int(x) for x in word)
                for word in product((0, 1), repeat=d)
                if not any(a and b for a, b in pairwise(word))
            }
            self.assertEqual(len(codes), m["states"])
            reached = set()
            for code in codes:
                history = [6 if b else 0 for b in code]
                _, state = run(m, 0, history)
                reached.add(state)
                self.assertEqual(run(m, state, [0] * d)[0], code)
            self.assertEqual(len(reached), m["states"])

    def test_qualification(self):
        for length in range(1, 6):
            case = qualify(length)
            compare(exhaustive(case), qualified(case))
        m = self.machines["qualify64"]
        self.assertEqual(sum(map(int, m["class_sizes"])), 1 << 126)
        for gap in range(64):
            stream = [2] * gap + [3] + [2] * 64
            self.assertEqual(run(m, 0, stream)[0], (0,) * (gap + 64) + (1,))
        # An altered literal invalidates the inductive shortcut.
        broken = qualify()
        broken["detector"]["nodes"][128][0] *= -1
        with self.assertRaisesRegex(ValueError, "terms changed"):
            qualified(broken)

    def test_only_current_truth_is_unsound(self):
        m = self.machines["parity5"]
        self.assertEqual((m["current_classes"], m["states"]), (2, 16))
        # Histories ending 00 and 11 have the same immediate parity,
        # yet differ four outputs into the common zero continuation.
        z = run(m, 0, [0, 0, 0, 0])[1]
        o = run(m, 0, [0, 0, 1, 1])[1]
        self.assertEqual(run(m, z, [0] * 4)[0], (0, 0, 0, 0))
        self.assertEqual(run(m, o, [0] * 4)[0], (0, 0, 0, 1))

    def test_comparison_ignores_numbering_but_detects_redundancy(self):
        m = self.machines["dispatch_toggle"]
        reverse = {
            "initial": 1,
            "table": [[[y, 1 - s] for y, s in row] for row in reversed(m["table"])],
        }
        self.assertEqual(compare(m, reverse), 2)
        # Retain two status bits even though only the freshest matters.
        extra = {
            "initial": 0,
            "table": [[[x ^ (s & 1), 2 * (s & 1) + x] for x in range(2)] for s in range(4)],
        }
        self.assertEqual(compare(m, extra, minimal=False), 4)
        with self.assertRaisesRegex(ValueError, "nonminimal"):
            compare(m, extra)
        wrong = deepcopy(m)
        wrong["table"][1][1][0] ^= 1
        with self.assertRaisesRegex(ValueError, "different output"):
            compare(m, wrong)

    def test_fill_is_independent_of_history(self):
        m = self.machines["dispatch_toggle"]
        self.assertEqual((m["fill"], m["depth"]), (4, 1))
        # Force the first three outputs high before tracking status normally.
        start = deepcopy(m)
        start["initial"] = 2
        start["table"] += [[[1, 3], [1, 3]], [[1, 4], [1, 4]], [[1, 0], [1, 1]]]
        self.assertEqual(compare(m, start), 2)
        with self.assertRaisesRegex(ValueError, "different output"):
            compare({**m, "fill": 1}, start)

    def test_overlap_and_boundary(self):
        m = self.machines["sync10101"]
        self.assertEqual(run(m, 0, [1, 0, 1, 0, 1, 0, 1])[0], (0, 0, 0, 0, 1, 0, 1))
        for case in [fixed("constant", 0, 0, 1, [], 1), fixed("now", 0, 0, 1, ["pin@0"], 2)]:
            m = build(case)
            self.assertEqual((m["states"], m["data_bits"]), (1, 0))
        damaged = deepcopy(self.machines["filter_rise"])
        damaged["separators"] = []
        with self.assertRaisesRegex(ValueError, "no exhibited"):
            audit(self.cases["filter_rise"], damaged)


if __name__ == "__main__":
    unittest.main()
