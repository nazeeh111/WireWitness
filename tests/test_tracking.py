"""Closed-loop observation from reset. Replay must not try to rediscover a plan."""

import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wirewitness import causal, proof
from wirewitness.cli import EXAMPLES
from wirewitness.common import Budget, Error, Limit
from wirewitness.engine import Project
from wirewitness.plant import Plant
from wirewitness.spec import load_project
from wirewitness.tracking import Tracker

TIME = 420
NATIVE = proof.executable()


def project(body, **changes):
    cfg = {
        "top": "subject",
        "sources": ["subject.sv"],
        "clock": "clk",
        "reset": {"signal": "rst", "active": 1},
        "start": "reachable",
        "event": "q",
        "observed": ["a"],
        **changes,
    }
    code = f"module subject(input clk,rst,a,b,output reg q); {body} endmodule"
    return Project(cfg, {"subject.sv": code}, seconds=TIME)


def shift(**changes):
    return project("always @(posedge clk) if (rst) q <= 0; else q <= a;", **changes)


def offer(bit, price):
    return {"name": bit, "signals": [bit], "cost": price}


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "requires Yosys and Z3")
class TrackingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = Project(*load_project(EXAMPLES / "pulse.json"), seconds=TIME)
        cls.result = Tracker(cls.p, timeout=TIME)
        if NATIVE:
            cls.result.certify(timeout=TIME)

    def certify(self, t):
        if NATIVE:
            t.certify(timeout=TIME)

    def test_same_pipeline_as_a_stream_and_as_a_warmed_up_capture(self):
        cfg, inputs = load_project(EXAMPLES / "pipeline.json")
        p = Project(cfg, inputs, seconds=TIME)
        observer = Tracker(p, timeout=TIME)
        self.assertEqual(observer.lookback["history"], 2)
        self.assertEqual(len(observer.lookback["clique"]), 4)
        windows = [
            Project({**cfg, "history": h}, inputs, design=p.design).search(Budget(TIME))
            for h in range(3)
        ]
        self.assertEqual([r.cost for r in windows], [3, 3, 0])
        if NATIVE:
            proof.check([q for r in windows for q in r.problems], timeout=TIME)

    def test_toggle_pumping_and_minimal_memory(self):
        t = self.result
        rpt = t.report()
        self.assertEqual(rpt["cost"], 0)
        self.assertEqual(
            rpt["memory"],
            {"states": 2, "rules": 4, "lower_bound": 2, "state_bits": 1, "minimal_for_pins": True},
        )
        self.assertFalse(rpt["lookback"]["finite"])
        self.assertEqual(rpt["lookback"]["cycle_length"], 1)
        self.assertEqual(rpt["lookback"]["exit_length"], 1)
        self.assertIn("lookback.vcd", t.waves)
        p = t.plant
        run = rpt["traces"]["lookback"]
        x, y = [r["moves"] for r in run["paths"]]
        size = run["matched_samples"]
        self.assertEqual(size, 3)
        self.assertEqual(p.moves[x[-1]][2], 1)
        self.assertEqual(p.moves[y[-1]][2], 0)
        self.assertTrue(all(p.moves[i][0] in p.initial for i in (x[0], y[0])))
        for i, j in zip(x[-size:], y[-size:], strict=True):
            self.assertEqual((p.moves[i][1] ^ p.moves[j][1]) & p.free, 0)
        self.assertTrue(all(p.moves[i][0] == p.moves[i][3] for i in t.lookback["repeat"][0]))

    def test_shortest_fixed_history_and_constant(self):
        t = Tracker(shift(), timeout=TIME)
        self.assertEqual(t.lookback["history"], 1)
        self.assertEqual(t.report()["memory"]["states"], 2)
        self.certify(t)
        for wrong in (0, 2):
            bad = copy.deepcopy(t.record)
            bad["lookback"]["history"] = wrong
            bad["lookback"]["exit"] *= wrong
            with self.assertRaises(Error):
                Tracker(t.project, bad)
        weak = copy.deepcopy(t.record)
        weak["lookback"].update(history=0, exit=[], distinguishable=[], clique=[0])
        with self.assertRaisesRegex(Error, "Ranks fail"):
            Tracker(t.project, weak)
        clear = Tracker(shift(assume=["!a"], observed=[]), timeout=TIME)
        self.assertEqual(clear.report()["status"], "constant")
        self.assertFalse(clear.report()["constant"])
        self.assertEqual(clear.report()["memory"]["state_bits"], 0)
        self.assertEqual(clear.lookback["history"], 0)
        self.certify(clear)
        if NATIVE and shutil.which("iverilog"):
            clear.validate(TIME)

    def test_hidden_with_free_prior_state_and_zero_ports(self):
        p = project("always @(posedge clk) if (!rst && a) q <= !q;", observed=[])
        t = Tracker(p, timeout=TIME)
        self.assertEqual(t.report()["status"], "hidden")
        self.assertEqual(len(t.plant.initial), 2)
        self.assertEqual(len(t.plan["pairs"][0]["bad"]), 1)
        self.assertFalse(t.hardware())
        self.assertIn("collision.vcd", t.waves)
        self.certify(t)
        # A reset outcome is also a legal successor. Changing its parent can
        # preserve ordinary reachability while breaking the exact reset image.
        record = copy.deepcopy(t.plant.record)
        rows = record["domain"]["rows"]
        rows[1].update(
            parent=0, model={"q:" + str(t.plant.registers[0]): bool(rows[0]["state"]), "in:0:a": True}
        )
        broken = Plant(p.fresh(), record=record)
        if NATIVE:
            with self.assertRaisesRegex(Error, "did not close"):
                proof.check(broken.problems, timeout=TIME)

    def test_weighted_pairs_of_different_lengths_share_a_network(self):
        p = shift(
            observed=[],
            event="q ^ b",
            candidates=[offer("a", 2), offer("b", 3), offer("q", 7)],
            budget=4,
        )
        t = Tracker(p, timeout=TIME)
        self.assertEqual(t.cost, 5)
        self.assertEqual(t.report()["status"], "over_budget")
        self.assertEqual({len(r["bad"]) for r in t.plan["pairs"]}, {1, 2})
        self.assertEqual(t.plan["selected"], [0, 1])
        self.assertTrue(t.plan["charges"])
        self.certify(t)
        fallback = copy.deepcopy(t.record)
        fallback["plan"]["charges"] = None
        self.certify(Tracker(p, fallback, timeout=TIME))
        for field in ("bad", "different"):
            bad = copy.deepcopy(t.record)
            bad["plan"]["pairs"][0][field] = []
            with self.assertRaises(Error):
                Tracker(p, bad)

    def test_control_slice_is_closed_under_next_state(self):
        p = project("""reg [79:0] unused; reg middle;
            always @(posedge clk) begin
                unused <= {unused[78:0],b};
                middle <= !rst && a;
                q <= !rst && middle;
            end""")
        t = Tracker(p, timeout=TIME)
        self.assertGreaterEqual(len(p.circuit.ff), 82)
        self.assertEqual(len(t.plant.registers), 2)
        self.assertEqual(t.lookback["history"], 2)
        self.assertEqual(t.report()["memory"]["states"], 4)
        self.certify(t)
        with patch("wirewitness.plant.MAX_MOVES", 2), self.assertRaises(Limit):
            Tracker(p, timeout=TIME)

    def test_unsupported_contracts(self):
        for extra in (
            {"history": 1},
            {"delay": 1},
            {"start": "any"},
            {"candidates": [{**offer("b", 1), "storage": 1}]},
        ):
            with self.assertRaisesRegex(Error, "Tracking"):
                Tracker(shift(**extra))

    def test_cycle_and_memory_mutations(self):
        for field in ("repeat", "exit", "distinguishable", "clique"):
            doc = copy.deepcopy(self.result.record)
            doc["lookback"][field] = []
            with self.assertRaises(Error):
                Tracker(self.p, doc)
        for change in ("cycle", "reading", "menu", "state", "answer", "memory", "rank"):
            doc = copy.deepcopy(self.result.record)
            if change == "cycle":
                doc["lookback"]["repeat"] = [[1, 3]]
            if change == "reading":
                doc["lookback"]["exit"] = [[1, 2]]
            if change == "menu":
                doc["menu"]["free"] = 0
            if change == "state":
                doc["machine"]["table"][0][1][2] = 0
            if change == "answer":
                doc["machine"]["table"][0][0][1] = 1
            if change == "memory":
                doc["lookback"]["clique"] = [0, 0]
            if change == "rank":
                doc["lookback"]["distinguishable"][0][-1] = False
            with self.subTest(change=change), self.assertRaises(Error):
                Tracker(self.p, doc)

    @unittest.skipUnless(NATIVE, "native checker")
    def test_transition_realizability_and_totality(self):
        for omit in (False, True):
            data = copy.deepcopy(self.result.plant.record)
            if omit:
                data["moves"].pop()
            else:
                data["moves"][0][-1] ^= 1
            altered = Plant(self.p.fresh(), record=data)
            with self.assertRaisesRegex(Error, "did not close"):
                proof.check(altered.problems, timeout=TIME)

    @unittest.skipUnless(NATIVE and shutil.which("iverilog"), "requires native checker and simulation")
    def test_no_search_in_replay_and_physical_monitor_checks(self):
        t = self.result
        t.validate(TIME)
        self.assertEqual(t.eda["yosys_step_checks"], 2)
        self.assertIn("attached.sv", t.hardware())
        with tempfile.TemporaryDirectory() as wd:
            out = Path(wd) / "result"
            t.save(out)
            with (
                patch("wirewitness.solver.Oracle.__init__", side_effect=AssertionError("search")),
                patch.object(causal, "discover", side_effect=AssertionError("placement")),
                patch.object(causal, "suffix", side_effect=AssertionError("suffix search")),
                patch.object(causal, "synthesize", side_effect=AssertionError("synthesis")),
            ):
                fresh = Tracker.replay(self.p, out, timeout=TIME)
            self.assertEqual(t.report(), fresh.report())
            self.assertEqual(json.loads((out / "track.json").read_bytes()), t.record)
            broken = dict(t.hardware())
            broken["monitor.sv"] = broken["monitor.sv"].replace(
                "ww_memory <= next_state;", "ww_memory <= 0;"
            )
            self.assertNotEqual(broken["monitor.sv"], t.hardware()["monitor.sv"])
            with self.assertRaises(Error):
                t.monitor.validate(t.project, broken, TIME)
