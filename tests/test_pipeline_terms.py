"""Pipeline quotation tests on a freshly lowered, overlapping two-action menu."""

import shutil
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from wirewitness.allocation_cuts import Clock
from wirewitness.common import Error
from wirewitness.engine import Project
from wirewitness.pipeline import Pipeline
from wirewitness.spec import load_project

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import pipeline_terms as terms
from stepped_terms import hardware


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "requires Yosys and Z3")
class PipelineTermTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg, cls.sources = load_project(ROOT / "src/wirewitness/examples/denied.json")
        cls.base = Project(cls.cfg, cls.sources)
        cls.run5 = Pipeline(cls.base, delay=5, history=2)

    def project(self, observed, candidates):
        cfg = {**self.cfg, "observed": observed, "candidates": candidates}
        return Project(cfg, self.sources, design=self.base.design)

    def test_actual_drive_order_overlap_and_capacity_gaps(self):
        q = self.run5
        source, names = terms.emit(q)
        self.assertEqual(terms.emit(Pipeline(self.base, q.record)), (source, names))
        self.assertEqual(len(set(names)), len(names))
        for name in names:
            self.assertEqual(source.count(f"pub {name} :"), 1)
        self.assertNotIn("@", source)
        self.assertEqual(q.plant.model["inputs"], ["in:0:accept", "in:0:request"])
        self.assertIn("steer true = (false, (true, tt))", source)
        self.assertIn("reset = (true, (false, (true, tt)))", source)
        self.assertIn("gates = [(5, 5), (6, 7), (8, 8)]", source)
        self.assertIn("roots = (9, (2, (3, tt)))", source)
        # Five pin occurrences describe four wires. The first register
        # belongs to both groups with independent prices.
        self.assertIn("p = 5\n", source)
        self.assertIn("pin (inr (inl p)) = 2", source)
        self.assertIn("pin (inr (inr (inr (inl p)))) = 2", source)
        self.assertIn("owner (inr (inl p)) = (some (inl tt))", source)
        self.assertIn("owner (inr (inr (inr (inl p)))) = (some (inr (inl tt)))", source)
        self.assertIn("row-b2 : G.Row n m p a circuit menu d h 2 2 11 18", source)
        self.assertIn("row-b3 : G.Row n m p a circuit menu d h 3 4 7 10", source)
        self.assertIn("u < capacity 5 → 7 ≤ price a fee buy", source)
        self.assertIn("row-b5 : G.Row n m p a circuit menu d h 5 5 0 6", source)
        self.assertIn("chosen-b3", names)
        self.assertIn("no-tap", names)
        self.assertIn("minimum", names)

    def test_free_too_late_even_with_unbounded_capacity(self):
        q = Pipeline(self.project(["stages[2]"], []), delay=2, history=4)
        source, names = terms.emit(q)
        self.assertEqual(q.points, [])
        self.assertIn("all-too-late", names)
        self.assertIn("works buy u → ⊥", source)
        self.assertIn("fee p = absurd p", source)
        self.assertNotIn("minimum", names)

    def test_paid_last_row_and_untimely_cheaper_pin(self):
        candidates = [
            {"name": "age one", "signals": ["stages[0]"], "cost": 5},
            {"name": "late", "signals": ["stages[2]"], "cost": 1},
        ]
        q = Pipeline(self.project([], candidates), delay=1)
        source, names = terms.emit(q)
        self.assertIn("stale", names)
        self.assertIn("price-b0", names)
        self.assertIn("works buy u → 5 ≤ price a fee buy", source)
        self.assertIn("stale buy cheap u ok", source)
        self.assertNotIn("no-tap", names)

    def test_before_expansion_and_reject_drift(self):
        q = self.run5
        with patch.object(terms, "menu", side_effect=AssertionError("expanded before bounds")):
            for k, count, message in [
                ("registers", 25, "stages"),
                ("inputs", 17, "inputs"),
                ("gates", 49, "NAND"),
            ]:
                with (
                    self.subTest(k=k),
                    patch.dict(q.plant.model, {k: [0] * count}),
                    self.assertRaisesRegex(ValueError, message),
                ):
                    terms.emit(q)
            with patch.object(q, "time", Clock(25, 0)), self.assertRaisesRegex(ValueError, "delay"):
                terms.emit(q)
            with (
                patch.object(q.plant.w.actions[0], "cost", 128),
                self.assertRaisesRegex(ValueError, "price"),
            ):
                terms.emit(q)
            with (
                patch.object(q.plant.w.actions[0], "taps", [None] * 33),
                self.assertRaisesRegex(ValueError, "occurrences"),
            ):
                terms.emit(q)
        with patch.dict(q.plant.model, {"target": 0}), self.assertRaisesRegex(Error, "Changed"):
            terms.emit(q)

    def test_equal_tariffs_keep_the_earliest_eligible_winner(self):
        candidates = deepcopy(self.cfg["candidates"])
        candidates[1].update(cost=7, name="not-a-proof-name")
        q = Pipeline(self.project([], candidates), delay=3)
        source, names = terms.emit(q)
        self.assertIn("buy-b0 = G.just a (some (inr (inl tt)))", source)
        self.assertIn("chosen-b0", names)
        self.assertNotIn("not-a-proof-name", source)
        self.assertIn("stale", names)
        self.assertNotIn("row-b1", names)

    def test_zero_stage_graph_does_not_invent_a_register(self):
        q = Pipeline(self.project(["lost"], []), delay=1)
        self.assertEqual(q.plant.depth, 0)
        with self.assertRaisesRegex(ValueError, "actual stages"):
            terms.emit(q)

    def test_empty_gate_list_and_one_register_at_zero_delay(self):
        cfg, sources = load_project(ROOT / "src/wirewitness/examples/pipeline.json")
        cfg.update(
            event="request",
            observed=["request"],
            candidates=[{"name": "age one", "signals": ["pending"], "cost": 1}],
        )
        q = Pipeline(Project(cfg, sources), delay=0)
        source, names = terms.emit(q)
        self.assertIn("gates = []", source)
        self.assertIn("stage j = (inl tt)", source)
        self.assertIn("row-b0 : G.Row n m p a circuit menu d h 0 0 0 1", source)
        self.assertNotIn("no-tap", names)

    def test_decoded_monitor_widths_and_ownership(self):
        for result in (self.run5, Pipeline(self.base, delay=0), Pipeline(self.base, delay=4)):
            files = {p.name + "-monitor.sv": p.tail.rtl().encode() for p in result.points}
            text, names = hardware(result, files, *terms.emit(result))
            for point in result.points:
                with self.subTest(delay=result.time.delay, bits=point.bits):
                    self.assertIn(f"step-{point.name}", names)
                    self.assertIn(f"sampled-{point.name}", names)
                    self.assertIn(f"G.mask n m p a circuit menu buy-{point.name}", text)
                    self.assertIn(
                        f"R.Correct {result.time.fill.bit_length()} {point.bits} d (d + h)", text
                    )

    def test_monitor_reader_rejects_wrong_physical_step(self):
        q = self.run5
        base = terms.emit(q)
        files = {p.name + "-monitor.sv": p.tail.rtl().encode() for p in q.points}
        key = "b2-monitor.sv"
        for before, after in (
            (b"posedge clk", b"negedge clk"),
            (b"3'd7", b"3'd6"),
            (b"phase != LAST", b"phase < LAST"),
            (b"history[0:0]", b"history[1:0]"),
            (b"valid && history[1]", b"valid && history[0]"),
            (b"!clear && ", b""),
            (b"sticky <= 1", b"sticky <= 0"),
            (b"endmodule", b"assign valid = 1;\nendmodule"),
        ):
            with self.subTest(mutation=before):
                self.assertIn(before, files[key])
                changed = {**files, key: files[key].replace(before, after, 1)}
                with self.assertRaises(ValueError):
                    hardware(q, changed, *base)
