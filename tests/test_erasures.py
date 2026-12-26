"""Data loss is bounded along an event's copies, even across different clocks."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from wirewitness import proof
from wirewitness.allocation_cli import decision
from wirewitness.capture import tap_bus
from wirewitness.common import Error, canonical
from wirewitness.engine import Project, manifest
from wirewitness.pipeline import Pipeline
from wirewitness.scan import Scan
from wirewitness.spec import load_project

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pipeline_terms import emit

PROJECT = ROOT / "src/wirewitness/examples/denied.json"
LAB = ROOT / "integration/erasures"


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "needs Yosys and Z3")
class Erasures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = Project(*load_project(PROJECT), seconds=420)
        cls.curve = Pipeline(cls.p, delay=5, history=2, erasures=1, timeout=420)
        cls.pins = cls.curve.points[-1].tail.pins

    def test_robust_capacities_and_infeasibility(self):
        for e, expected in enumerate(
            ([(2, 11), (3, 7), (5, 0)], [(3, 18), (4, 7)], [(4, 18), (5, 7)], [(5, 18)], [], [])
        ):
            a = Pipeline(self.p, delay=5, history=2, erasures=e, timeout=420)
            self.assertEqual([(x.bits, x.cost) for x in a.points], expected)
            report = a.report()
            self.assertEqual(report["status"], "exact" if expected else "hidden")
            for cap in (1, 3, 4, 7, 8, 9, 15, 16, 17, 31, 32, 10000):
                self.assertEqual(
                    decision(report, states=cap).get("required_price"),
                    min((c for b, c in expected if 1 << b <= cap), default=None),
                )
            if not e:
                continue
            with self.assertRaisesRegex(ValueError, "intact"):
                emit(a)
            for row in report["cuts"]:
                self.assertLessEqual(len(row["erased"]), e)
                self.assertTrue(all(row["from_age"] <= age <= 5 for age in row["erased"]))
            for pt in a.points:
                selected = pt.tail.stats()["ages"]
                self.assertEqual(len(set(selected)), e + 1)
                self.assertEqual(min(selected) + pt.bits, 5)

    def test_overlap_cannot_be_counted_twice(self):
        p = Project({**self.p.cfg, "observed": []}, self.p.sources, design=self.p.design)
        a = Pipeline(p, delay=1, erasures=1)
        self.assertFalse(a.points)
        self.assertEqual(a.report()["cuts"][0]["erased"], [1])
        self.assertEqual(Pipeline(p, delay=2, erasures=1).points[0].cost, 7)
        for invalid in (-1, True, 1.0, 513):
            with self.assertRaises(Error):
                Pipeline(p, delay=2, erasures=invalid)

    def test_reconstruction_never_calls_the_optimizer(self):
        with patch("wirewitness.coverage.Window.minimum", side_effect=AssertionError):
            replay = Pipeline(self.p, deepcopy(self.curve.record), timeout=420)
        self.assertEqual(replay.report(), self.curve.report())
        for change in ("losses", "mask", "budget", "offer", "coverage", "rows", "pins"):
            bad = deepcopy(self.curve.record)
            if change == "losses":
                bad["erasures"] = 2
            if change == "mask":
                bad["cuts"][-1]["erased"] = []
            if change == "budget":
                bad["plans"][0]["bits"] -= 1
            if change == "offer":
                bad["plans"][0]["selected"] = [0]
            if change == "coverage":
                bad["plans"][0]["labels"][0][0][2] = 2
            if change == "rows":
                bad["plans"] = []
            if change == "pins":
                bad["plans"][0]["pins"].reverse()
            with self.assertRaises(Error, msg=change):
                Pipeline(self.p, bad, timeout=420)

    def test_reordered_evidence_uses_original_groups_without_a_new_search(self):
        n = 5
        src = """module demo(input clk,rst,x,output reg [14:0] q);
            always @(posedge clk) if(rst) q <= 0; else q <= {q[13:0],x};
        endmodule"""
        cfg = {
            "top": "demo",
            "clock": "clk",
            "reset": {"signal": "rst", "active": 1},
            "start": "reachable",
            "event": "x",
            "sources": ["demo.sv"],
            "observed": [],
            "candidates": [
                {"name": f"buy {i}", "cost": 1 + i % 3, "signals": [f"q[{i % n}]", f"q[{i + n}]"]}
                for i in range(2 * n)
            ],
        }
        project = Project(cfg, {"demo.sv": src})
        result = Pipeline(project, delay=15, erasures=2, timeout=420)
        order = result.record["order"]
        self.assertEqual(sorted(order), list(range(2 * n)))
        self.assertNotEqual(order, sorted(order))
        with (
            patch("wirewitness.erasures.arrange", side_effect=AssertionError),
            patch("wirewitness.coverage.Window.minimum", side_effect=AssertionError),
        ):
            replay = Pipeline(project, deepcopy(result.record), timeout=420)
        self.assertEqual(replay.report(), result.report())
        for point in replay.points:
            bought = set().union(*(set(cfg["candidates"][i]["signals"]) for i in point.offers))
            self.assertTrue(all(p["net"] in bought for p in point.tail.pins))
        bad = deepcopy(result.record)
        bad["order"][0] = bad["order"][1]
        with self.assertRaisesRegex(Error, "exactly once"):
            Pipeline(project, bad)
        if proof.executable():
            replay.certify(timeout=420)

    def settings(self, raw):
        return {
            "clock": "top.clk",
            "reset": "top.reset",
            "skip": 1,
            "map": tap_bus(raw, "top.tap", self.pins),
            "present": tap_bus(raw, "top.present", self.pins),
        }

    def diagnose(self, raw, settings=None):
        return Scan(
            self.p,
            raw,
            settings or self.settings(raw),
            target=4,
            anchor="reset",
            pipeline=True,
            timeout=420,
        )

    def test_one_good_lane_each_clock_does_not_guarantee_delivery(self):
        for name in ("fixed", "switched"):
            raw = (LAB / (name + ".vcd")).read_bytes()
            s = self.diagnose(raw)
            switched = name == "switched"
            r = s.report()
            self.assertEqual((r["known"], r["unknown"]), (16, 16))
            self.assertEqual(r["delivery"]["first_lost"], 4 if switched else None)
            self.assertEqual(r["focus"]["decided_at"], None if switched else 6)
            self.assertEqual(r["focus"]["verdict"], "ambiguous" if switched else "failure")
            self.assertEqual(s.delivery.status(15), "pending")
            self.assertTrue(all(known.bit_count() == 1 for known, _ in s.sweep.patterns))
            self.assertEqual(r["focus"]["single_reads"], 4 if switched else 2)
            plain = self.settings(raw)
            del plain["present"]
            self.assertEqual(self.diagnose(raw, plain).sweep.conflict, 0)

    def test_unknown_presence_flags_and_aliases(self):
        raw = (LAB / "switched.vcd").read_bytes()
        # The only switch becomes uncertain. The recorded flags alone
        # cannot establish whether this event violated the contract.
        self.assertEqual(raw.count(b"b1 (\n"), 1)
        for x in (b"x", b"z"):
            s = self.diagnose(raw.replace(b"b1 (\n", b"b" + x + b"1 (\n"))
            self.assertEqual(s.delivery.status(4), "uncertain")
            self.assertIsNone(s.delivery.summary()["first_lost"])
            self.assertEqual(s.report()["focus"]["verdict"], "ambiguous")
        for key in ("top.tap[0]", "top.reset", "top.clk", "top.present[1]"):
            cfg = self.settings(raw)
            cfg["present"]["stages[0]"] = key
            with self.assertRaises(Error, msg=key):
                self.diagnose(raw, cfg)

    @unittest.skipUnless(proof.executable(), "requires native checker")
    def test_rehashed_delivery_is_rejected(self):
        raw = (LAB / "switched.vcd").read_bytes()
        s = self.diagnose(raw)
        s.certify(timeout=420)
        with tempfile.TemporaryDirectory() as wd:
            out = Path(wd) / "scan"
            s.save(out)

            def replay():
                return Scan.replay(
                    self.p, raw, self.settings(raw), out, target=4, anchor="reset", timeout=420
                )

            self.assertEqual(replay().report(), s.report())
            files = {p.name: p.read_bytes() for p in out.iterdir() if p.name != "manifest.json"}
            changed = s.report()
            changed["delivery"]["lost"] = 0
            files["report.json"] = canonical(changed)
            (out / "report.json").write_bytes(files["report.json"])
            (out / "manifest.json").write_bytes(canonical(manifest(s.binding, files)))
            with self.assertRaises(Error):
                replay()
