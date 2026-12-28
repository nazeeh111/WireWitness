"""Reading prices, scaled clocks and replay without discovery."""

import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from test_trial import EDA, PAIR, ROOT, closes
from test_trial_cover import boot, branches

from wirewitness import proof, trial, trial_separation
from wirewitness import trial_capacity as prices
from wirewitness.common import Budget, Error, Limit
from wirewitness.engine import Project
from wirewitness.spec import load_project
from wirewitness.trial import Trial, _read_plan
from wirewitness.trial_claims import QuestionLimit, capacity_bound, clock_bound
from wirewitness.trial_model import Campaign


def forged():
    yield "reset allowance", {"cap": 2, "prices": [1, 1, 1, 2], "allowance": [None, 1, 2]}
    yield "quiet transition", {"cap": 2, "prices": [1, 1, 1, 2], "allowance": [0, 1, None]}
    yield "raw read", {"cap": 2, "prices": [1, 1, 1, 3], "allowance": [0, 1, 2]}
    yield "quiet transition", {"cap": 2, "prices": [2, 1, 1, 2], "allowance": [0, 1, 2]}
    yield "Oversized", {"cap": 2, "prices": [1, 1, 1, 2], "allowance": [0, 1, 3]}
    # A wrapped 8-bit addition would turn the second 128+128 into zero.
    yield "quiet transition", {"cap": 128, "prices": [128, 128, 128, 128], "allowance": [0, 128, 128]}


def scaled(c, cap=0):
    rec = prices.propose(c, 0, Budget())
    plan = {"allowance": cap, "raw_cover": [], "corrections": []}
    return prices.scale_clock(c, plan, 1, rec)


def question(c, plan, bound):
    return clock_bound(
        c,
        plan["prices"],
        plan["credit"],
        plan["weight"],
        plan["allowance"],
        bound,
        plan["corrections"],
        scale=plan["scale"],
    )


class PriceTests(unittest.TestCase):
    def test_closed_bills_and_strict_rounding(self):
        for n, k in [(3, 2), (6, 3), (11, 2), (13, 6), (32, 2)]:
            c = boot(n, k)
            rec = prices.propose(c, 2, Budget())
            checked = prices.check(c, rec)
            self.assertEqual(rec, {"cap": k, "prices": [1] * n + [k], "allowance": list(range(k + 1))})
            self.assertEqual(checked.lower, 1 + (n + k - 1) // k)
            self.assertTrue(closes(capacity_bound(c, checked)))
            self.assertIsNone(prices.propose(c, checked.lower, Budget()))
            plan, lower = scaled(c)
            self.assertEqual(lower, n + checked.lower)
            self.assertEqual(plan["weight"], 0)
            unlimited, bound = scaled(c, 256)
            self.assertEqual(bound, lower)
            self.assertTrue(closes(question(c, unlimited, bound)))
            self.assertTrue(closes(question(c, plan, lower)))
            self.assertFalse(closes(question(c, plan, lower + 1)))
            self.assertFalse(closes(question(c, dict(plan, credit=[0] * len(c.nodes)), lower)))

    def test_after_first_rise_and_quiet_cycles(self):
        c = Campaign(
            2, [0], [(0, 0, 0, 1, 0), (1, 1, 0, 2, 0), (2, 2, 1, 3, 0), (3, 3, 0, 3, 0)], "boolean"
        )
        rec = prices.propose(c, 1, Budget())
        self.assertEqual(rec, {"cap": 2, "prices": [1, 1, 2, 2], "allowance": [0, 1, 2, None]})
        self.assertTrue(closes(capacity_bound(c, prices.check(c, rec))))
        plan, lower = scaled(c, 1)
        self.assertTrue(closes(question(c, plan, lower)))
        c = branches([(0, 1), (1, 2), (2, 0)])
        self.assertIsNone(prices.propose(c, 1, Budget()))
        charged = {"cap": 2, "prices": [1, 1, 1], "allowance": [0, 1, 2, 1, 2, 1, 2]}
        with self.assertRaisesRegex(Error, "quiet transition"):
            prices.check(c, charged)
        self.assertFalse(closes(capacity_bound(c, prices.decode(c, charged))))

    def test_constructive_drive_and_size_fallback(self):
        c = boot(11)
        packed = trial_separation.choose(c)
        with patch.object(trial, "plan", side_effect=AssertionError("product search")):
            route, clock, rec = trial._discover(c, packed, Budget(max_calls=0), 0, 0)
        self.assertTrue(closes(clock))
        self.assertEqual(_read_plan(c, route)[1], 18)
        small = dict(route, prices=[1] * 12 + [0], credit=[0] * len(c.nodes), weight=0)
        del small["scale"]
        self.assertEqual(_read_plan(c, small)[1], 13)
        # A failed optional improvement keeps the existing feasible path.
        with (
            patch.object(trial, "clock_question", side_effect=QuestionLimit("size")),
            patch.object(trial, "plan", return_value=(small, 0)),
        ):
            self.assertEqual(trial._discover(c, packed, Budget(), 0, 0), (small, None, None))
            with self.assertRaises(QuestionLimit):
                trial._clock(c, route, 18, 18, None)
        with patch.object(trial, "clock_question", side_effect=[QuestionLimit("size"), clock]):
            self.assertEqual(trial._clock(c, small, 13, 18, rec), (small, 13, clock))
        with patch.object(trial, "capacity_bound", side_effect=QuestionLimit("size")):
            self.assertEqual(trial._read_bound(c, packed, 7, None, Budget(), rec), (2, {}, None))
            with self.assertRaises(QuestionLimit):
                trial._read_bound(c, packed, 7, {"read_capacity": rec}, Budget())

    def test_semantic_and_shape_controls(self):
        c = boot()
        for why, bad in forged():
            with self.subTest(why=why):
                with self.assertRaisesRegex(Error, why):
                    prices.check(c, bad)
                self.assertFalse(closes(capacity_bound(c, prices.decode(c, bad))))
        rec = prices.propose(c, 1, Budget())
        for bad in [
            None,
            {},
            dict(rec, missing=True),
            dict(rec, cap=True),
            dict(rec, cap=129),
            dict(rec, prices=[0] * 4),
            dict(rec, prices=[1, 1, 1, False]),
            dict(rec, prices=[1, 2]),
            dict(rec, allowance=[0, True, 2]),
            dict(rec, allowance=[0, 1]),
        ]:
            with self.subTest(bad=bad), self.assertRaises(Error):
                prices.check(c, bad)
        with self.assertRaises(Limit):
            prices.propose(c, 1, Budget(-1))
        self.assertIsNone(prices.propose(boot(128), 2, Budget()))
        self.assertIsNone(prices.propose(boot(3, 129), 0, Budget()))
        self.assertIsNone(prices.propose(Campaign(2, [0], c.moves, "cube"), 0, Budget()))

    @unittest.skipUnless(PAIR, "requires both Rattle programs")
    def test_native_rejects_changed_induction_and_overclaim(self):
        c = boot()
        plan, lower = scaled(c)
        correct = prices.check(c, prices.propose(c, 2, Budget()))
        self.assertTrue(
            proof.check([capacity_bound(c, correct), question(c, plan, lower)]).replay_hash
        )
        for why, bad in forged():
            with self.subTest(why=why), self.assertRaisesRegex(Error, "did not close"):
                proof.check([capacity_bound(c, prices.decode(c, bad))])
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check([question(c, plan, lower + 1)])

    @unittest.skipUnless(EDA and PAIR, "requires EDA and both native checkers")
    def test_11_bank_design_and_replay(self):
        project = Project(*load_project(ROOT / "examples/trial/boot_window/wide.json"))
        x = Trial(project, keep_pins=True)
        x.certify()
        x.validate(120)
        r = x.report()
        self.assertEqual(
            (r["clock_scale"], r["clocks"], r["minimum_raw"], r["read_lower"]), (2, 18, 0, 7)
        )
        self.assertEqual(r["sticky_edges"], [3, 4, 7, 10, 13, 16, 18])
        self.assertTrue(r["read_optimal"] and r["clock_optimal"])
        self.assertEqual(r["read_bound_method"], "read_capacity")
        with tempfile.TemporaryDirectory() as name:
            out = Path(name) / "wide"
            x.save(out)
            with (
                patch.object(prices, "propose", side_effect=AssertionError("search")),
                patch.object(prices, "scale_clock", side_effect=AssertionError("new price")),
            ):
                self.assertEqual(Trial.replay(project, out, 120).files(), x.files())
        plan = x.record["plan"]
        for patch_data in (
            {"scale": True},
            {"scale": 1},
            {"scale": 129},
            {"weight": 2},
            {"corrections": [[0, 1, 0, 1]]},
            {"credit": [0] * len(x.c.nodes)},
        ):
            with self.subTest(patch_data=patch_data), self.assertRaises(Error):
                _read_plan(x.c, dict(plan, **patch_data))
        fake = deepcopy(x.record)
        fake["read_capacity"]["allowance"][1] = 0
        with self.assertRaisesRegex(Error, "quiet transition"):
            Trial(project, record=fake)


if __name__ == "__main__":
    unittest.main()
