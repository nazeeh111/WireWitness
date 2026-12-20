"""Test positive closure, exclusion of unreachable states and genuine prefixes."""

import copy
import itertools
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wirewitness import proof
from wirewitness.capture import options
from wirewitness.cli import EXAMPLES
from wirewitness.common import Budget, Error, Limit
from wirewitness.diagnosis import Diagnosis
from wirewitness.engine import Project, verify_bundle, write_bundle
from wirewitness.guard import Guard
from wirewitness.logic import Graph, bit
from wirewitness.reach import Domain, contains
from wirewitness.resolution import Resolution
from wirewitness.spec import Spec, load_project

TIME = 360
EDA = shutil.which("yosys") and shutil.which("z3")
NATIVE = proof.executable()


class MembershipTests(unittest.TestCase):
    def test_every_subset_for_three_registers(self):
        for mask in range(256):
            g = Graph()
            qs = [g.var(name) for name in ("a", "b", "c")]
            states = [s for s in range(8) if mask & (1 << s)]
            predicate = contains(g, qs, states)
            for n in range(8):
                values = {name: bool(n & (1 << i)) for i, name in enumerate("abc")}
                self.assertEqual(bit(g.evaluate(values), predicate), n in states)

    def test_requires_a_reset(self):
        with self.assertRaisesRegex(Error, "reset input"):
            Spec.parse(
                {
                    "top": "dut",
                    "clock": "clk",
                    "start": "reachable",
                    "sources": ["dut.sv"],
                    "event": "1",
                }
            )


@unittest.skipUnless(EDA, "requires Yosys and Z3")
class ReachabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg, cls.src = load_project(EXAMPLES / "phase.json")
        p = Project(cls.cfg, cls.src, seconds=TIME)
        cls.design = p.design
        cls.result = p.search(Budget(TIME))
        if NATIVE:
            cls.result.certify(timeout=TIME)

    def project(self, **overrides):
        return Project({**self.cfg, **overrides}, self.src, design=self.design)

    def test_start_modes_and_realizable_prefixes(self):
        disabled = self.project(start="any").search(Budget(TIME))
        first = self.project(start="reset").search(Budget(TIME))
        live = self.result
        self.assertEqual((disabled.status, disabled.cost), ("over_budget", 1))
        self.assertEqual((first.status, first.cost), ("constant", 0))
        self.assertEqual((live.status, live.cost), ("observable", 0))
        self.assertEqual(set(live.w.domain.states), {1, 2, 4, 8})
        self.assertEqual(live.report()["reachability"]["max_witness_steps"], 3)
        self.assertEqual(len(live.traces["samples"]["bad"]["prefix"]), 3)
        self.assertEqual(
            {pin["net"] for pin in live.report()["pins"]},
            {"request", "early[0]", "early[1]", "early[2]"},
        )
        # All legal input words for eight successive edges, including a wrap.
        for controls in itertools.product((0, 1), repeat=8):
            slot = 1
            for advance in controls:
                for request in (0, 1):
                    samples = {f"early[{i}]@0": bool(slot & (1 << i)) for i in range(3)}
                    samples["request@0"] = bool(request)
                    vals = live.detector.graph.evaluate(samples)
                    self.assertEqual(bit(vals, live.detector.root), bool(request and slot == 8))
                if advance:
                    slot = ((slot << 1) & 15) | (slot >> 3)

    @unittest.skipUnless(NATIVE and shutil.which("iverilog"), "requires native checker and Icarus")
    def test_replay_without_sat_search_on_exported_hardware(self):
        with tempfile.TemporaryDirectory() as wd:
            out = Path(wd) / "evidence"
            write_bundle(out, self.result)
            with patch("wirewitness.solver.Oracle.__init__", side_effect=AssertionError("search")):
                r = verify_bundle(self.project(), out, timeout=TIME)
            self.assertTrue(r.eda["source_replay"])
            self.assertTrue(r.eda["integration_replay"])
            self.assertEqual(r.eda["dut_preservation"]["state_bits"], 4)
            self.assertIn("attached.sv", r.hardware())

    @unittest.skipUnless(NATIVE, "requires native checker")
    def test_cannot_omit_a_successor_or_invent_a_predecessor(self):
        record = self.result.record["reachability"]
        w = self.project().window
        for mutation in ("short", "spurious", "wrong-parent"):
            doc = copy.deepcopy(record)
            if mutation == "short":
                doc["rows"].pop()
            elif mutation == "spurious":
                doc["rows"][-1]["state"] = 0
            else:
                doc["rows"][-1]["parent"] = 0
            d = Domain(w, doc, None)
            with self.subTest(mutation=mutation), self.assertRaisesRegex(Error, "did not close"):
                proof.check(d.problems, timeout=TIME)
        doc = copy.deepcopy(record)
        doc["rows"][1]["parent"] = 1
        with self.assertRaisesRegex(Error, "predecessor"):
            Domain(w, doc, None)
        record = dict(self.result.record)
        record.pop("reachability")
        with self.assertRaisesRegex(Error, "certificate"):
            self.project().reconstruct(record)
        with self.assertRaisesRegex(Error, "Unexpected state"):
            self.project(start="any").reconstruct(self.result.record)

    def test_assumptions_constrain_the_whole_prefix(self):
        stalled = self.project(assume=["!advance"]).search(Budget(TIME))
        self.assertEqual(stalled.status, "constant")
        self.assertEqual(len(stalled.w.domain.states), 1)
        with patch("wirewitness.reach.MAX_STATES", 3), self.assertRaises(Limit):
            self.project().search(Budget(TIME))
        with patch("wirewitness.reach.MAX_BITS", 3), self.assertRaises(Limit):
            self.project().search(Budget(TIME))
        if NATIVE:
            stalled.certify(timeout=TIME)

    def test_partial_reset_and_no_state(self):
        src = {
            "dut.sv": """module dut(input clk,rst,tick, output reg a,b);
            always @(posedge clk) begin
                if (rst) a <= 0; else a <= b;
                if (tick) b <= !b;
            end
        endmodule"""
        }
        cfg = {
            "top": "dut",
            "clock": "clk",
            "reset": {"signal": "rst", "active": 1},
            "sources": ["dut.sv"],
            "start": "reachable",
            "event": "a",
            "observed": ["a"],
        }
        result = Project(cfg, src, seconds=TIME).search(Budget(TIME))
        self.assertFalse(result.w.domain.reset_independent)
        self.assertEqual(sum(row["parent"] is None for row in result.w.domain.rows), 2)
        self.assertEqual(len(result.w.domain.states), 4)
        self.assertNotIn("source_tb.sv", result.hardware())
        empty = Project(cfg, {"dut.sv": "module dut(input clk,rst,a);endmodule"}, seconds=TIME).search(
            Budget(TIME)
        )
        self.assertEqual(empty.w.domain.states, [0])
        if NATIVE:
            proof.check([*result.problems, *empty.problems], timeout=TIME)

    def test_other_analyses_use_the_same_domain(self):
        data = b"""$scope module log $end
$var wire 1 c clk $end
$var wire 1 r request $end
$var wire 3 b early [2:0] $end
$upscope $end
$enddefinitions $end
#0
0c
1r
b000 b
#5
1c
"""
        p = self.project()
        settings = options(p.spec, "log")
        later = Diagnosis(p, data, settings, timeout=TIME)
        raw = Diagnosis(self.project(start="any"), data, settings, timeout=TIME)
        self.assertEqual(later.status, "failure")
        self.assertEqual(raw.status, "ambiguous")
        clocked = Resolution(p, data, settings, ["slot[3]@0=1"], timeout=TIME)
        self.assertEqual(clocked.worst, 0)
        guard = Guard(self.project(), timeout=TIME)
        if NATIVE:
            proof.check(
                [*later.problems, *raw.problems, *clocked.problems, *guard.problems], timeout=TIME
            )
