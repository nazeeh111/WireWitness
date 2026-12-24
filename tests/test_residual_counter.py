"""Check both saturation directions and ensure that words ending a run may pulse."""

import unittest
from unittest.mock import patch

from wirewitness import proof, residual_counter
from wirewitness.common import Budget, Error
from wirewitness.logic import Graph
from wirewitness.residual import Memory
from wirewitness.residual_rtl import logic
from wirewitness.synthesis import Detector


def qualification(down, n=5, *, counter=False, record=None):
    g = Graph()
    active = g.all((-1 if down else 1) * g.var(f"line@{j}") for j in range(1, n + 1))
    alarm = g.land(g.var("strobe@0"), active)
    pins = [{"index": 0, "net": "line", "oldest": n}, {"index": 1, "net": "strobe", "oldest": 0}]
    return Memory(Detector(g, alarm, "structural"), pins, n, Budget(), record, counter=counter)


class Counter(unittest.TestCase):
    def test_predicates_are_inferred_from_transitions(self):
        for down in (False, True):
            for n in (2, 3, 5, 7):
                m = qualification(down, n)
                self.assertEqual((m.k, m.bits), (n + 1, n.bit_length()))
                desc = residual_counter.discover(m)
                self.assertEqual(desc, {"down": down, "count": 5 if down else 10, "pulse": 12})
                goal = residual_counter.problem(m, desc)
                self.assertEqual(goal.seeds.count(2), m.bits + m.width)
        g = Graph()
        d = Detector(g, g.var("line@5"), "structural")
        shifted = Memory(d, [{"index": 0, "net": "line", "oldest": 5}], 5, Budget(), counter=True)
        self.assertEqual(shifted.k, 32)
        self.assertIsNone(residual_counter.discover(shifted))
        self.assertNotIn("counter", shifted.record)
        self.assertIn("case (code)", "\n".join(logic(shifted)))

    def test_optional_lowering_replays_without_inference(self):
        original = qualification(False)
        m = qualification(False, counter=True)
        self.assertNotIn("counter", original.record)
        self.assertEqual(m.record, {**original.record, "counter": m.stats()["counter"]})
        self.assertEqual(m.problems[:-1], original.problems)
        self.assertIn("PULSE[probe]", "\n".join(logic(m)))
        for down in (False, True):
            full = qualification(down, 7, counter=True)
            self.assertNotIn("spare", "\n".join(logic(full)))
        with patch.object(residual_counter, "discover", side_effect=AssertionError):
            replay = qualification(False, record=m.record)
            self.assertEqual(replay.problems, m.problems)
            self.assertEqual(logic(replay), logic(m))
        with self.assertRaises(Error):
            qualification(False, record={**m.record, "counter": None})
        with self.assertRaises(Error):
            qualification(False, counter=True, record=m.record)

    def test_malformed_counter(self):
        m = qualification(False)
        desc = residual_counter.discover(m)
        for change in ({"down": 0}, {"pulse": -1}, {"count": 16}, {"count": True}, {"other": 1}):
            with self.subTest(change=change), self.assertRaises(Error):
                residual_counter.problem(m, {**desc, **change})

    @unittest.skipUnless(proof.executable(), "requires Rattle")
    def test_arithmetic_replay_rejects_wrong_direction_or_word_set(self):
        machines = [qualification(False), qualification(True)]
        claims = [residual_counter.problem(m, residual_counter.discover(m)) for m in machines]
        saved = proof.check(claims, timeout=420)
        for i, change in enumerate(({"down": True}, {"count": 1}, {"pulse": 8})):
            m = machines[i % 2]
            changed = {**residual_counter.discover(m), **change}
            bad = residual_counter.problem(m, changed)
            with self.subTest(change=change), self.assertRaisesRegex(Error, "did not close"):
                proof.check([bad], [saved[i % 2]], timeout=420)

        # Keep all reachable transitions intact, corrupt only spare codes.
        select = residual_counter._select

        def wrong_default(net, code, rows):
            n = (1 << len(code)) - len(rows)
            return select(net, code, rows + [rows[1]] * n)

        m = machines[0]
        with patch.object(residual_counter, "_select", wrong_default):
            bad = residual_counter.problem(m, residual_counter.discover(m))
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check([bad], [saved[0]], timeout=420)
