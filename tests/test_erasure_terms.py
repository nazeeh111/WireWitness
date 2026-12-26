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
import masked_terms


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

    def test_decode_each_mux_gap_and_alarm_from_the_export(self):
        files = {p.name + "-monitor.sv": p.tail.rtl().encode() for p in self.one.points}
        b3 = files["b3-monitor.sv"]
        self.assertEqual(masked_terms.decode(b3), (3, 7, [0, 1, None, None]))
        offer = terms.emit(self.one)
        text, names = masked_terms.hardware(self.one, files, *offer)
        self.assertIn("sampled-b3", names)
        self.assertIn("pub step-b4 : K.Matches 3 1 4 (d + h)", text)
        self.assertIn("let bit-3 = q.1.1.1.0", text)
        self.assertIn("read-b3 w (suc (suc zero)) = w 0", text)
        self.assertEqual(len(set(names)), len(names))
        for before, after in (
            (b"posedge clk", b"negedge clk"),
            (b"phase == LAST", b"phase != LAST"),
            (b"phase <= 0", b"phase <= 1"),
            (b"3'd7", b"3'd6"),
            (b"slots[3:2] = carried[3:2]", b"slots[3:2] = carried[2:1]"),
            (b"slots[3:2] = carried[3:2]", b"slots[2:2] = carried[2:2]"),
            (b"valid && slots[3]", b"valid && slots[1]"),
            (b"(alarm) sticky <= 1", b"(alarm) sticky <= 0"),
            (b"present[0] ? probe[0]", b"present[0] ? probe[1]"),
            (b"[0] ? probe[0]", b"[1] ? probe[1]"),
            (b"{history, 1'b0}", b"{history, 1'b1}"),
            (b"endmodule", b"endmodule\nmodule extra; endmodule"),
        ):
            self.assertIn(before, b3)
            with self.subTest(before=before), self.assertRaises(ValueError):
                masked_terms.hardware(
                    self.one, {**files, "b3-monitor.sv": b3.replace(before, after)}, *offer
                )
        # A permutation is syntactically legal but changes the purchased bus.
        wrong = (
            b3.replace(b"[1] ? probe[1]", b"[2] ? probe[2]")
            .replace(b"[0] ? probe[0]", b"[1] ? probe[1]")
            .replace(b"[2] ? probe[2]", b"[0] ? probe[0]")
        )
        self.assertEqual(masked_terms.decode(wrong), (3, 7, [1, 0, None, None]))
        with self.assertRaisesRegex(ValueError, "physical lane"):
            masked_terms.hardware(self.one, {**files, "b3-monitor.sv": wrong}, *offer)

    def test_physical_bus_order_can_reverse_the_age_order(self):
        cfg = {**self.cfg, "event": "request", "observed": ["request", "a"], "candidates": []}
        src = """module denied(input wire clk,reset,request,accept,output reg a);
            always @(posedge clk) if(reset) a <= 0; else a <= request;
        endmodule"""
        p = Project(cfg, {"denied.sv": src})
        q = Pipeline(p, delay=1, erasures=1)
        files = {"b1-monitor.sv": q.points[0].tail.rtl().encode()}
        self.assertEqual(masked_terms.decode(files["b1-monitor.sv"]), (1, 1, [1, 0]))
        text, names = masked_terms.hardware(q, files, *terms.emit(q))
        self.assertIn("read-b1 w zero = w 1", text)
        self.assertIn("let bit-1 = cond (w 0).0 (w 0).1 q.1.0", text)
        self.assertIn("sampled-b1", names)

    def test_out_of_range_or_non_numeric_label(self):
        for row in ([True, 0, 0], [2, 0, 0], [0, 64, 0], [0, 0, 18], [0, 0, "0"]):
            with self.subTest(row=row), self.assertRaises(ValueError):
                terms._table([[row]], 5, 1, 18)
