"""Keep synthesized constants from carrying into the next priced column."""

import shutil
import unittest

from wirewitness import proof
from wirewitness.common import Budget, Error
from wirewitness.engine import Project
from wirewitness.horizon import Horizon
from wirewitness.plant import Plant
from wirewitness.tracking import Tracker

SOURCES = {
    "status.sv": """module status(input wire clk, rst, write, output wire [1:0] flags,
                       output wire [4:5] lamps, output wire [1:0] mixed);
      assign flags = 2'b00;
      assign lamps = 2'b11;
      assign mixed = {1'b0, write};
    endmodule"""
}
ACTUAL = {"name": "actual", "signals": ["write"], "cost": 7}


@unittest.skipUnless(shutil.which("yosys"), "requires Yosys")
class MenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = {
            "top": "status",
            "clock": "clk",
            "reset": {"signal": "rst", "active": 1},
            "sources": list(SOURCES),
            "start": "reachable",
            "event": "write",
            "observed": ["flags"],
            "candidates": [ACTUAL],
        }
        cls.design = Project(cls.cfg, SOURCES, seconds=300).design

    def project(self, **overrides):
        return Project({**self.cfg, **overrides}, SOURCES, design=self.design)

    def test_vector_plus_bit_rejected_in_either_order_after_constant_folding(self):
        for bus, lane in (("flags", "flags[1]"), ("lamps", "lamps[4]"), ("mixed", "mixed[1]")):
            for names in ([bus, lane], [lane, bus]):
                with self.subTest(names=names):
                    with self.assertRaisesRegex(Error, "duplicates a probe bit"):
                        self.project(observed=names)
                    cheap = {"name": "dummy", "signals": names, "cost": 1}
                    with self.assertRaisesRegex(Error, "duplicates a probe bit"):
                        self.project(observed=[], candidates=[cheap, ACTUAL])
        with self.assertRaisesRegex(Error, "duplicates a probe bit"):
            self.project(observed=["mixed[0]", "write"])

    @unittest.skipUnless(shutil.which("z3"), "requires Z3")
    def test_equal_constant_bits_and_cross_group_overlap_remain_legal(self):
        cheap = {"name": "dummy", "signals": ["flags[1]", "lamps"], "cost": 1}
        p = self.project(candidates=[cheap, ACTUAL])
        tracker = Tracker(p, timeout=300)
        self.assertEqual(tracker.plant.free, 3)
        self.assertEqual(tracker.plant.groups, [14, 16])
        self.assertEqual(tracker.cost, 7)
        self.assertEqual(tracker.plan["selected"], [1])
        horizon = Horizon(p, lookback="finite", implement=0, timeout=300)
        self.assertEqual(horizon.costs, [7])
        self.assertEqual([t["net"] for t in horizon.monitor.pins], ["write"])
        if proof.executable():
            tracker.certify(timeout=300)
            horizon.certify(timeout=300)

    @unittest.skipUnless(shutil.which("z3"), "requires Z3")
    def test_mask_construction_and_installed_bus_have_separate_guards(self):
        cheap = {"name": "dummy", "signals": ["flags"], "cost": 1}
        p = self.project(candidates=[cheap, ACTUAL])
        # Even if upstream duplicate checking is bypassed, OR is idempotent.
        w = p.window
        w.observed.append(w.observed[1])
        w.actions[0].taps.append(w.actions[0].taps[1])
        plant = Plant(p, budget=Budget(300))
        self.assertEqual((plant.free, plant.groups), (3, [3, 4]))
        with self.assertRaisesRegex(Error, "outside the purchased menu"):
            plant.check_pins([0], [{"net": "write"}])
        w.observed.append(w.actions[1].taps[0])
        with self.assertRaisesRegex(Error, "differs from the named signals"):
            Plant(p, budget=Budget(300))
