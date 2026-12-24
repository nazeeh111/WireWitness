"""Projection must eliminate only bits read by the two encoder copies."""

from __future__ import annotations

import copy
import itertools
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wirewitness import access, proof
from wirewitness.common import Budget, Error
from wirewitness.logic import Graph
from wirewitness.residual import Memory
from wirewitness.synthesis import Detector


def table(mask):
    g = Graph()
    a, b = g.var("x@3"), g.var("y@0")
    root = g.any(
        g.land(a if u else -a, b if v else -b)
        for u, v in itertools.product((0, 1), repeat=2)
        if mask >> (2 * u + v) & 1
    )
    return (
        Detector(g, root, "structural"),
        [
            {"index": 0, "net": "x", "oldest": 3},
            {"index": 1, "net": "y", "oldest": 0},
        ],
        3,
    )


def late():
    # A delayed observation on three pins. One answer reads only the
    # oldest two words, but computing the next code uses all six ages.
    g = Graph()
    event = g.all((g.var("a@6"), g.var("b@6"), -g.var("e@5"), -g.var("a@5"), -g.var("b@5")))
    pins = [
        {"index": i, "net": n, "oldest": h} for i, (n, h) in enumerate((("e", 5), ("a", 6), ("b", 6)))
    ]
    return Detector(g, event, "structural"), pins, 6


def answer(problem, assignment):
    values = [0, 1, *(assignment[k] for k in problem.inputs[2:])]
    for a, b in problem.gates:
        values.append(1 - values[a] * values[b])
    return values[problem.root]


class ProjectedIdentity(unittest.TestCase):
    def test_exact_cofactor_including_false_equations(self):
        positive = negative = 0
        for mask in range(16):
            args = table(mask)
            r = Memory(*args, Budget()).record
            wrong = copy.deepcopy(r)
            # Flip each terminal's output, keeping the same next code and
            # graph structure. Also flip just one terminal when possible.
            variants = [r, wrong]
            for i, z in enumerate(wrong["roots"]):
                if z < 0:
                    wrong["roots"][i] ^= 1
            for row in wrong["step"]:
                for i in (1, 2):
                    if row[i] < 0:
                        row[i] ^= 1
            if r["encoder"]:
                moved = copy.deepcopy(r)
                moved["encoder"][0][1] = moved["encoder"][0][2]
                variants.append(moved)
            for record in variants:
                direct = Memory(*args, Budget(), record).problems[0]
                projected = Memory(*args, Budget(), {**record, "identity": "paired"}).problems[0]
                left = projected.inputs[2:]
                self.assertLess(len(left), len(direct.inputs) - 2)
                expected = {}
                for bits in itertools.product((0, 1), repeat=len(direct.inputs) - 2):
                    env = dict(zip(direct.inputs[2:], bits, strict=True))
                    kept = tuple(env[k] for k in left)
                    expected[kept] = expected.get(kept, 0) | answer(direct, env)
                actual = {k: answer(projected, dict(zip(left, k, strict=True))) for k in expected}
                self.assertEqual(actual, expected)
                if any(actual.values()):
                    negative += 1
                else:
                    positive += 1
        self.assertEqual(positive, 16)
        self.assertGreater(negative, 16)

    def test_replay_does_not_depend_on_split_advice_or_search(self):
        args = late()
        fresh = Memory(*args, Budget())
        r = fresh.record
        self.assertEqual((fresh.k, fresh.bits), (21, 5))
        q = fresh.problems[0]
        self.assertEqual(r["identity"], "paired")
        self.assertEqual(q.seeds.count(2), 8)
        with patch("wirewitness.residual.discover", side_effect=AssertionError):
            replay = Memory(*args, Budget(), r)
            prior = Memory(*args, Budget(), {k: v for k, v in r.items() if k != "identity"})
        self.assertEqual(replay.problems, fresh.problems)
        self.assertEqual(prior.problems[0].seeds.count(2), 21)
        self.assertEqual(prior.problems[1], fresh.problems[1])
        for marker in (None, True, "unknown", 0, []):
            with self.assertRaisesRegex(Error, "projection"):
                Memory(*args, Budget(), {**r, "identity": marker})
        if not proof.executable():
            return
        trees = proof.check(fresh.problems, timeout=240)
        self.assertLessEqual((len(trees[0]) + 2) // 3, 256)
        proof.check(replay.problems, trees, timeout=240)
        for field in ("hit", "update", "encoder"):
            bad = copy.deepcopy(r)
            if field == "encoder":
                bad["encoder"][0][1] = bad["encoder"][0][2]
            else:
                bad["step"][0][1] ^= 1 if field == "hit" else 2
            changed = Memory(*args, Budget(), bad)
            with self.subTest(field=field), self.assertRaisesRegex(Error, "did not close"):
                proof.check([changed.problems[0]], [trees[0]], timeout=240)

    def test_shared_pin_words_are_rechecked(self):
        m = Memory(*late(), Budget())
        # These two legal moves differ on an unmonitored signal. All codes
        # are permitted. Without the explicit alias check, changing the
        # second word would have no effect on this universal relation.
        plant = SimpleNamespace(states=[0], moves=[[0, 0, 0, 0, 0], [0, 8, 0, 0, 1]])
        codes = list(range(m.k))
        q = access._invariant(plant, [0, 1, 2], m, [(1 << m.k) - 1], codes, codes, m.bits, Budget())
        changed = copy.deepcopy(q)
        changed.seeds[q.inputs.index("port:1:0")] = 1

        def evaluate(item):
            values = item.seeds[:]
            for i, j in item.gates:
                values.append(1 - values[i] * values[j])
            return values[item.root]

        self.assertEqual((evaluate(q), evaluate(changed)), (0, 1))
        if proof.executable():
            saved = proof.check([q], timeout=240)
            with self.assertRaisesRegex(Error, "did not close"):
                proof.check([changed], saved, timeout=240)
