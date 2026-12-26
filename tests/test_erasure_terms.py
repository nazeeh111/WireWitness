"""Check small erasure quotations against the compiler's real overlapping pipeline."""

import shutil
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from wirewitness.allocation_cuts import Clock
from wirewitness.common import Error
from wirewitness.engine import Project
from wirewitness.pipeline import Pipeline
from wirewitness.spec import load_project

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import erasure_terms as terms


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "requires Yosys and Z3")
class ErasureTermTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg, cls.sources = load_project(ROOT / "src/wirewitness/examples/denied.json")
        cls.base = Project(cls.cfg, cls.sources)
        cls.one = Pipeline(cls.base, delay=5, history=2, erasures=1)

    def test_sparse_interval_prices_and_ordered_lanes(self):
        text, names = terms.emit(self.one)
        self.assertEqual(terms.emit(Pipeline(self.base, self.one.record)), (text, names))
        self.assertEqual(len(set(names)), len(names))
        for name in names:
            self.assertEqual(text.count(f"pub {name} :"), 1)
        self.assertNotIn("@", text)
        self.assertIn("roots = (9, (2, (3, tt)))", text)
        self.assertIn("groups = tariff a fee zero", text)
        self.assertIn("p = 5\n", text)
        self.assertIn("charge", names)
        self.assertIn("complete", names)
        self.assertIn("minimum", names)
        self.assertIn("can buy u → capacity 3 ≤ u", text)
        self.assertIn("accept-b3", names)
        self.assertIn("u < capacity 4 → 18 ≤ F.quote groups zero other", text)
        self.assertIn("accept-b4", names)
        self.assertIn("can other u →\n    7 ≤ F.quote groups zero other", text)
        self.assertIn("optimal-b4", names)
        self.assertIn("selected buy-b4 1 ≡ true", text)
        self.assertIn("selected buy-b4 2 ≡ true", text)

    def test_overlap_keeps_an_age_in_the_live_mask(self):
        result = Pipeline(self.base, delay=5, history=2, erasures=2)
        self.assertIn([2, 2, 7], result.record["plans"][0]["labels"][1])
        text, names = terms.emit(result)
        self.assertIn("((2, (false, (true, (false,", text)
        self.assertIn("lane-b4-2", names)
        self.assertIn("u < capacity 5 → 18 ≤ F.quote groups zero other", text)

    def test_gap_uses_the_last_width_before_a_free_plan(self):
        cfg = {
            **self.cfg,
            "observed": ["lost", "stages[0]"],
            "candidates": [{"name": "older", "signals": ["stages[1]", "stages[2]"], "cost": 7}],
        }
        base = Project(cfg, self.sources, design=self.base.design)
        result = Pipeline(base, delay=5, erasures=1)
        self.assertEqual([(p.bits, p.cost) for p in result.points], [(3, 7), (5, 0)])
        text, names = terms.emit(result)
        self.assertIn("B.accept d 4 (suc loss)", text)
        self.assertIn("u < capacity 5 → 7 ≤ F.quote groups zero other", text)
        self.assertIn("optimal-b5", names)

    def test_no_price_and_no_solution(self):
        cfg = {**self.cfg, "observed": ["lost", "stages[0]"], "candidates": []}
        base = Project(cfg, self.sources, design=self.base.design)
        text, names = terms.emit(Pipeline(base, delay=2, erasures=1))
        self.assertIn("fee p = absurd p", text)
        self.assertIn("table-b2 = []", text)
        self.assertIn("can other u →\n    0 ≤ F.quote groups zero other", text)
        self.assertIn("optimal-b2", names)
        text, names = terms.emit(Pipeline(self.base, delay=0, erasures=1))
        self.assertIn("impossible", names)
        self.assertIn("can buy u → ⊥", text)
        self.assertNotIn("minimum", names)

    def test_reject_unsupported_subjects_and_evidence_drift(self):
        q = self.one
        with self.assertRaisesRegex(ValueError, "erasure pipeline"):
            terms.emit(Pipeline(self.base, delay=5))
        with patch.object(terms, "menu", side_effect=AssertionError("expanded before bounds")):
            with patch.object(q, "time", Clock(9, 0)), self.assertRaisesRegex(ValueError, "delay"):
                terms.emit(q)
            with (
                patch.object(q.plant.w.actions[0], "cost", 64),
                self.assertRaisesRegex(ValueError, "price"),
            ):
                terms.emit(q)
            with (
                patch.dict(q.record["plans"][0], labels=[[[0, 0, 0]] * 9, []]),
                self.assertRaisesRegex(ValueError, "sparse layer"),
            ):
                terms.emit(q)
        with patch.dict(q.plant.model, {"target": 0}), self.assertRaisesRegex(Error, "Changed"):
            terms.emit(q)
        with (
            patch.dict(q.record["plans"][0], labels=[[[0, 0, 0]], [[0, 0, 0]]]),
            self.assertRaisesRegex(Error, "Changed"),
        ):
            terms.emit(q)

    def test_out_of_range_or_non_numeric_label(self):
        for row in ([True, 0, 0], [2, 0, 0], [0, 64, 0], [0, 0, 18], [0, 0, "0"]):
            with self.subTest(row=row), self.assertRaises(ValueError):
                terms._table([[row]], 5, 1, 18)
