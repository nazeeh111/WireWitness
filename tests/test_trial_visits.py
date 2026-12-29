"""Ordinary and cyclic segments, including clocks after an alarm."""

import subprocess
import tempfile
import unittest
from copy import deepcopy
from dataclasses import replace
from itertools import product
from pathlib import Path
from unittest.mock import patch

from test_trial import EDA, PAIR, ROOT, binary_rival, closes

from wirewitness import proof, replay, trial, trial_separation, trial_viewer
from wirewitness import trial_visits as visits
from wirewitness.common import Budget, Error, Limit
from wirewitness.engine import Project
from wirewitness.spec import load_project
from wirewitness.trial import Trial
from wirewitness.trial_claims import QuestionLimit, visits_bound
from wirewitness.trial_model import Campaign
from wirewitness.trial_readings import selected


def pairs(n):
    # One arbitrary bank. The next chooses a region that can repeat forever.
    halt = n // 2 + 2
    moves = []
    for w in range(n):
        region = 2 + w // 2
        moves.extend([(0, w, 0, 1, w), (1, w, 0, region, w), (region, w, 0, region, w % 2)])
    moves.extend((s, n, 1, halt, n) for s in range(halt + 1))
    return Campaign(n.bit_length(), [0], sorted(moves), "boolean")


def claims(n):
    c = pairs(n)
    data = visits.propose(c, 2, Budget())
    checked = visits.check(c, data)
    yield "valid", visits_bound(c, checked)
    for field, i, value in (("level", 2, 2), ("reserve", 2, 1), ("reserve", 0, 1)):
        bad = deepcopy(data)
        bad[field][i] = value
        yield (field, i), visits_bound(c, visits.decode(c, bad))
    # Bypass the host shape check to exercise the same cap in the native circuit.
    yield "cap", visits_bound(c, replace(checked, cap=2))
    yield "reads", visits_bound(c, checked, reads=checked.lower + 1)
    yield "clocks", visits_bound(c, checked, clocks=checked.clocks + 1)


class SegmentTests(unittest.TestCase):
    def test_schedules_and_inequalities(self):
        for n in (4, 6, 8, 12, 32, 64, 126):
            c = pairs(n)
            packing = trial_separation.choose(c)
            self.assertEqual(trial_separation.check(c, packing), 2)
            budget = Budget(max_calls=0)
            route, data = visits.attain(c, 2, budget, 0)
            steps, old = trial._read_plan(c, route)
            doc = visits.check(c, data)
            groups = (n + 2) // 3
            self.assertEqual((doc.cap, doc.groups, old), (3, groups, n + 2))
            self.assertEqual(len(steps), doc.clocks)
            self.assertEqual(len(selected(steps)), doc.lower)
            self.assertEqual((doc.lower, doc.clocks), (1 + groups, n + 1 + groups))
            self.assertTrue(closes(visits_bound(c, doc)))
            self.assertIsNone(visits.propose(c, doc.lower, budget))
            if n <= 8:
                survivors = [t for t in range(2 ** (n + 1)) if not binary_rival(c, steps, t)]
                self.assertEqual(survivors, [1 << n])
        for name, question in claims(8):
            self.assertEqual(closes(question), name == "valid", name)

    def test_post_rise_transition_must_pay(self):
        # Omitting the positive edge would prove six clocks. Five suffice
        # by reading word 2 directly, even though it follows a sticky hit.
        c = Campaign(
            2, [7], [(7, 0, 0, 2, 0), (2, 1, 0, 2, 1), (2, 3, 1, 9, 3), (9, 2, 0, 9, 2)], "boolean"
        )
        steps = c.play([[-1, 0], [0, 0], [1, 0], [2, 0], [3, 1]])
        self.assertEqual([t for t in range(16) if not binary_rival(c, steps, t)], [8])
        self.assertIsNone(visits.attain(c, 1, Budget(), 1))
        bad = {"cap": 2, "reserve": [2, 0, 4], "level": [2, 0, 2]}
        with self.assertRaisesRegex(Error, "transition"):
            visits.check(c, bad)
        self.assertFalse(closes(visits_bound(c, visits.decode(c, bad))))
        good = dict(bad, cap=3, level=[2, 0, 3])
        self.assertTrue(closes(visits_bound(c, visits.check(c, good))))
        with self.assertRaisesRegex(Error, "initial"):
            visits.check(c, dict(good, reserve=[2, 1, 4]))

    def test_two_positive_words_and_independent_thresholds(self):
        moves = [
            (0, 0, 0, 1, 0),
            (0, 1, 0, 2, 1),
            (1, 2, 0, 1, 2),
            (2, 3, 0, 2, 3),
            (1, 4, 1, 3, 4),
            (2, 5, 1, 3, 5),
        ]
        c = Campaign(3, [0], moves, "boolean")
        doc = visits.check(c, {"level": [0, 2, 2, 2], "reserve": [0, 4, 8, 0], "cap": 2})
        for r, k in product(range(3, 7), range(7, 11)):
            self.assertEqual(closes(visits_bound(c, doc, reads=r, clocks=k)), r <= 4 and k <= 8)

    def test_8_bit_overflow_cannot_shrink_a_full_reserve(self):
        c = Campaign(7, [0], [(0, 127, 0, 1, 127)] + [(1, w, 0, 1, w) for w in range(127)], "boolean")
        for size in (127, 128):
            data = {"cap": 128, "reserve": [0, (1 << size) - 1], "level": [0, 128]}
            doc = visits.check(c, data)
            self.assertTrue(closes(visits_bound(c, doc)))
            self.assertFalse(closes(visits_bound(c, doc, reads=128, clocks=256)))
            bad = dict(data, level=[128, 128])
            with self.assertRaisesRegex(Error, "transition"):
                visits.check(c, bad)
            self.assertFalse(closes(visits_bound(c, visits.decode(c, bad))))

    def test_record_shape_and_fallback_only_on_discovery(self):
        c = pairs(8)
        packing = trial_separation.choose(c)
        with patch.object(trial, "plan", side_effect=AssertionError("unexpected subset search")):
            _, _, proposed = trial._discover(c, packing, Budget(), 0, None)
        data = proposed["distinct_words"]
        for bad in (
            None,
            {},
            dict(data, unexpected=0),
            dict(data, cap=True),
            dict(data, cap=9),
            dict(data, reserve=[]),
            dict(data, level=data["level"] + [0]),
            dict(data, reserve=[256, *data["reserve"][1:]]),
            dict(data, level=[0.5, *data["level"][1:]]),
        ):
            with self.subTest(bad=bad), self.assertRaises(Error):
                visits.decode(c, bad)
        with self.assertRaises(Limit):
            visits.propose(c, 2, Budget(-1))
        with self.assertRaisesRegex(Error, "Conflicting"):
            trial._read_bound(c, packing, 4, dict(proposed, prefix_cover={}), Budget())
        with patch.object(trial, "visits_bound", side_effect=QuestionLimit("size")) as make:
            value, fallback, question = trial._read_bound(c, packing, 4, None, Budget(), proposed)
            self.assertEqual(make.call_count, 1)
            self.assertEqual(value, 4)
            self.assertIn("prefix_cover", fallback)
            self.assertTrue(closes(question))
            with self.assertRaises(QuestionLimit):
                trial._read_bound(c, packing, 4, proposed, Budget())
        self.assertFalse(trial_viewer.earlier_view(b"", b"", proposed))

    @unittest.skipUnless(PAIR, "requires both native programs")
    def test_both_programs_reject_wrong_levels_prices_and_bounds(self):
        binary = replay.executable(proof.executable())
        for name, q in claims(8):
            with self.subTest(name=name):
                if name == "valid":
                    self.assertTrue(proof.check([q]).replay_hash)
                else:
                    with self.assertRaisesRegex(Error, "did not close"):
                        proof.check([q])
                run = subprocess.run(
                    [binary],
                    input=proof.frame([q], [[0]]),
                    capture_output=True,
                    timeout=90,
                    check=False,
                )
                self.assertEqual(
                    (run.returncode, run.stdout, run.stderr), (int(name != "valid"), b"", b"")
                )

    @unittest.skipUnless(EDA and PAIR, "requires EDA and both native programs")
    def test_burst_window_and_replay_without_discovery(self):
        project = Project(*load_project(ROOT / "examples/trial/burst_window/project.json"))
        x = Trial(project, keep_pins=True, limit=0)
        x.certify()
        x.validate(120)
        r = x.report()
        self.assertEqual((r["clocks"], r["read_lower"], r["raw_edges"]), (44, 12, []))
        self.assertEqual(
            (r["segment_capacity"], r["reset_lower"], r["unrestricted_clock_lower"]), (3, 11, 44)
        )
        self.assertTrue(r["clock_optimal"] and r["read_optimal"])
        self.assertEqual(r["read_bound_method"], "distinct_words")
        with tempfile.TemporaryDirectory() as name:
            out = Path(name) / "burst"
            x.save(out)
            with patch.object(visits, "propose", side_effect=AssertionError("discovery on replay")):
                self.assertEqual(Trial.replay(project, out, 120).files(), x.files())
        bad = deepcopy(x.record)
        bad["distinct_words"]["level"][0] = 3
        with self.assertRaisesRegex(Error, "transition"):
            Trial(project, record=bad)
