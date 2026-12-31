"""Check the two-phase price, packed predecessor search and replay boundary."""

import subprocess
import unittest
from copy import deepcopy
from unittest.mock import patch

from test_trial import PAIR, Z3, closes
from test_trial_entry import plant

from wirewitness import proof, replay, trial_anchor, trial_packed
from wirewitness import trial_inference as infer
from wirewitness import trial_inference_claims as checks
from wirewitness.common import Error, Limit


def fork():
    # One gate, two exits. Both exits are due. A gate visit is repeated.
    c = plant([(0, 0, 1), (1, 1, 0), (1, 2, 0)])
    f = infer.Findings({}, {}, frozenset(range(3)))
    price = {
        "format": "wirewitness.anchor/1",
        "anchor": 1,
        "direct_limit": 3,
        "direct_surcharge": 0,
        "lower": 5,
        "prices": [[0, 0], [1, 3], [2, 2]],
        "levels": [[0, 1, 0, 1, 1], [1, 2, 1, 2, 2]],
    }
    return c, f, price


def controls():
    c, f, price = fork()
    for key, value in (("anchor", 2), ("lower", 6), ("direct_surcharge", 1)):
        yield key, trial_anchor.question(c, f, 3, price | {key: value})
    for i, name in enumerate(("pre-credit", "post-credit")):
        bad = deepcopy(price)
        bad["levels"][0][i + 3] = 2
        yield name + " reset", trial_anchor.question(c, f, 3, bad)
    bad = deepcopy(price)
    bad["prices"][0][1] = 1
    bad["lower"] = 6
    yield "charge the repeated gate", trial_anchor.question(c, f, 3, bad)
    # This move must obey quiet growth, even though it collects no fee.
    c = plant([(0, 0, 1), (1, 1, 1)])
    f = infer.Findings({0: 0}, {}, frozenset({1}))
    bad = price | {
        "direct_limit": 0,
        "direct_surcharge": 4,
        "prices": [[1, 4]],
        "lower": 4,
        "levels": [[0, 0, 0, 1, 0], [1, 0, 0, 3, 0]],
    }
    yield "free quiet prefix", trial_anchor.question(c, f, 0, bad)


class PhaseTests(unittest.TestCase):
    def test_direct_budget_and_repeat(self):
        c, f, p = fork()
        self.assertTrue(closes(trial_anchor.question(c, f, 3, p)))
        for limit in range(4):
            with self.subTest(limit=limit):
                self.assertIsNone(trial_packed.solve(c, f, limit, 4))
                plan = trial_packed.solve(c, f, limit, 5)
                if limit < 2:
                    self.assertIsNone(plan)
                    continue
                self.assertEqual(len(infer.commands(c, plan)), 5)
                self.assertEqual(sum(q.raw for q in plan), 2)
                reached, _ = infer.recovery(c, f, None)
                self.assertTrue(closes(checks.isolates(c, f, reached, plan)))

    def test_repeated_word_can_wait_for_a_sticky_test(self):
        c = plant([(0, 0, 1), (1, 1, 1), (0, 1, 2), (2, 2, 0)])
        f = infer.Findings({}, {}, frozenset(range(3)))
        reach, minimum = infer.recovery(c, f, None)
        for cap, optimum in [(1, 5), (2, 4), (3, 4)]:
            plan = trial_packed.solve(c, f, cap, optimum)
            self.assertTrue(plan)
            self.assertEqual(len(infer.commands(c, plan)), optimum)
            self.assertFalse(trial_packed.solve(c, f, cap, optimum - 1))
            self.assertTrue(all(closes(q) for q in checks.tradeoff(c, f, reach, minimum, plan, cap)))

    @unittest.skipUnless(Z3, "discovery uses Z3")
    def test_discovery(self):
        c, f, _ = fork()
        p = trial_anchor.propose(c, f, 3, 120)
        self.assertEqual(p["lower"], 5)
        self.assertTrue(closes(trial_anchor.question(c, f, 3, p)))

    def test_limits_leave_a_gap(self):
        c, f, _ = fork()
        with patch("shutil.which", return_value=None), patch.object(trial_anchor, "propose") as ask:
            self.assertIsNone(trial_anchor.improve(c, f, 3, 4, 1))
            ask.assert_not_called()
        with patch.object(trial_anchor, "propose", side_effect=Limit("timeout")):
            self.assertIsNone(trial_anchor.improve(c, f, 3, 4, 1))
        with patch.object(trial_packed, "MAX_ARCS", 1):
            self.assertIsNone(trial_packed.solve(c, f, 3, 5))
        for size in (16, 17):
            c = plant([(i, i, (i + 1) % size) for i in range(size)])
            f = infer.Findings({}, {}, frozenset(range(size)))
            self.assertIsNone(trial_packed.solve(c, f, size, 256))

    def test_full_byte_fee_and_wide_total(self):
        # A known high on entry forces all 255 optional alarms to be read directly.
        c = plant([(0, 255, 1), *((1, w, 1) for w in range(255))])
        f = infer.Findings({}, {255: 0}, frozenset(range(255)))
        p = {
            "format": trial_anchor.FORMAT,
            "anchor": 254,
            "direct_limit": 255,
            "direct_surcharge": 254,
            "lower": 255,
            "prices": [[w, 255] for w in sorted(f.free)],
            "levels": [[0, 0, 0, 1, 0], [1, 1, 1, 255, 255]],
        }
        self.assertTrue(closes(trial_anchor.question(c, f, 255, p)))
        # The right side now exceeds 16 bits. Dropping that bit would
        # hide an overclaim when the tax is raised to the full price.
        bad = p | {"direct_surcharge": 255, "lower": 65536}
        self.assertFalse(closes(trial_anchor.question(c, f, 255, bad)))

    def test_record_shape_and_types(self):
        c, f, p = fork()
        for name, value in [
            ("format", "other"),
            ("anchor", True),
            ("anchor", 7),
            ("direct_limit", 2),
            ("levels", p["levels"][::-1]),
            ("levels", [[0, 1, 0, 1, 1]] * 2),
            ("prices", p["prices"][:-1]),
            ("prices", [[False, 0], *p["prices"][1:]]),
            ("direct_surcharge", 256),
            ("lower", 0),
            ("extra", 4),
        ]:
            with self.subTest(field=name, value=value), self.assertRaises(Error):
                trial_anchor.question(c, f, 3, p | {name: value})

    def test_mutations(self):
        for name, q in controls():
            with self.subTest(name=name):
                self.assertFalse(closes(q))

    @unittest.skipUnless(PAIR, "requires both native Rattle programs")
    def test_native(self):
        c, f, p = fork()
        proof.check([trial_anchor.question(c, f, 3, p)], [[0]])
        binary = replay.executable(proof.executable())
        for name, q in controls():
            with self.subTest(name=name):
                with self.assertRaisesRegex(Error, "did not close"):
                    proof.check([q], [[0]])
                r = subprocess.run(
                    [binary],
                    input=proof.frame([q], [[0]]),
                    timeout=90,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual((r.returncode, r.stdout, r.stderr), (1, b"", b""))
