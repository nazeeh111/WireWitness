"""Opposing rows and minimum fixed history, including the nonempty deadline boundary."""

import shutil
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from wirewitness import horizon_claims as claims
from wirewitness import horizon_witness as witness
from wirewitness import proof
from wirewitness.cli import EXAMPLES
from wirewitness.common import Budget, Error, Limit
from wirewitness.engine import Project
from wirewitness.horizon import Horizon, parse_history
from wirewitness.spec import load_project

TIME = 420
NATIVE = bool(proof.executable())
EDA = all(shutil.which(k) for k in ("iverilog", "vvp", "yosys"))


def signature(out):
    return [(r["start"], r["end"], r["cost"], r.get("minimum_history")) for r in out.intervals()]


def terminal(paid):
    cfg = {
        "top": "ender",
        "clock": "clk",
        "reset": {"signal": "rst", "active": 1},
        "start": "reachable",
        "sources": ["ender.sv"],
        "event": "a",
        "observed": ["offer"],
        "assume": ["!age[1]"],
        "candidates": [{"name": "pin", "signals": ["a"], "cost": 2}] if paid else [],
    }
    rtl = """module ender(input clk,rst,a,output reg [1:0] age,output wire offer);
        always @(posedge clk) if (rst) age <= 0; else age <= age + 1'b1;
        assign offer = age == 1 && a;
    endmodule"""
    return Project(cfg, {"ender.sv": rtl}, seconds=TIME)


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "needs Yosys and Z3")
class SlidingHistory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cfg, src = load_project(EXAMPLES / "pipeline.json")
        cfg.update(candidates=[], observed=["pending"], event="response != request")
        cls.project = Project(cfg, src, seconds=TIME)
        cls.h = Horizon(cls.project, implement=1, lookback="finite", timeout=TIME)
        if NATIVE:
            cls.h.certify(timeout=TIME)

    def test_pipeline_needs_both_sides(self):
        h = self.h
        self.assertEqual(signature(h), [(0, 0, None, None), (1, None, 0, 1)])
        band = h.report()["bands"][1]
        self.assertTrue(band["shorter"]["hidden"])
        self.assertEqual(band["shorter"]["history"], 0)
        self.assertEqual((band["past_rank_rows"], band["rank_rows"]), (8, 8))
        info = h.report()["monitor"]
        self.assertEqual((info["delay"], info["previous_samples"], info["history_bits"]), (1, 1, 2))
        self.assertEqual(h.tail.fill, 2)
        self.assertEqual(h.monitor.pins, [{"net": "pending", "oldest": 2, "index": 0}])
        zero = Horizon(self.project, lookback=0, implement=6, timeout=TIME)
        self.assertEqual(signature(zero), [(0, None, None, None)])
        self.assertFalse(zero.hardware())
        longer = Horizon(self.project, lookback=3, implement=1, timeout=TIME)
        self.assertEqual(longer.report()["bands"][1]["sufficient_history"], 1)
        self.assertEqual(longer.tail.fill, 4)
        if EDA:
            h.monitor.validate(self.project, h.hardware(), TIME)
            longer.monitor.validate(self.project, longer.hardware(), TIME)

    def test_boundaries_and_missing_claims(self):
        self.assertEqual(parse_history("finite"), "finite")
        self.assertEqual(parse_history("13"), 13)
        for v in ("", "1.0", "-1", "+4", "one", "١"):
            with self.assertRaises(ValueError):
                parse_history(v)
        for v in (-1, True, False, "2", "any", 1.0):
            with self.assertRaises(Error):
                Horizon(self.project, {**self.h.record, "lookback": v})
        for key in ("shorter", "ranks"):
            wrong = deepcopy(self.h.record)
            del wrong["frontier"]["bands"][1][key]
            with self.assertRaises(Error):
                Horizon(self.project, wrong)
        wrong = deepcopy(self.h.record)
        wrong["frontier"]["bands"][1]["ranks"]["past"].pop()
        with self.assertRaisesRegex(Error, "partition"):
            Horizon(self.project, wrong)
        with self.assertRaises(Limit):
            Horizon(self.project, lookback=65, implement=1, timeout=TIME)

    @unittest.skipUnless(NATIVE, "requires Rattle")
    def test_replay_and_changing_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "history"
            self.h.save(out)
            with patch("wirewitness.solver.Oracle.sat", side_effect=AssertionError):
                reset = Horizon(self.project, source=out, lookback="reset")
                reset.certify(timeout=TIME)
                self.assertEqual(reset.prefix, self.h.trees[: len(self.h.plant.problems)])
                other = Path(tmp) / "reset"
                reset.save(other)
                with patch("wirewitness.horizon_graph.discover", side_effect=AssertionError):
                    replay = Horizon.replay(self.project, out, eda=False, timeout=TIME)
                    self.assertEqual(replay.report(), self.h.report())
                    again = Horizon(self.project, source=other, lookback="reset")
                    self.assertEqual(again.prefix, reset.trees)
                    inherited = Horizon(self.project, source=out)
                    self.assertEqual(inherited.lookback, "finite")
                    self.assertEqual(signature(inherited), signature(self.h))

    def test_finite_histories_miss_prefix_information(self):
        cfg, src = load_project(EXAMPLES / "pulse.json")
        p = Project({**cfg, "candidates": []}, src, seconds=TIME)
        self.assertEqual(Horizon(p, timeout=TIME).costs, [0])
        h = Horizon(p, lookback="finite", timeout=TIME)
        self.assertEqual(h.costs, [None])
        (row,) = h.frontier["witnesses"]
        self.assertEqual((row["past_loop_end"], row["mark"], row["loop"]), (1, 1, 2))
        paths = h.traces[0]["paths"]
        self.assertEqual(sorted(len(p["entry_path"]) for p in paths), [1, 2])
        self.assertEqual(h.waves["pair-1.vcd"].count(b"1xb"), 1)
        long = Horizon(p, lookback=10**9, timeout=TIME)
        self.assertEqual(long.frontier["witnesses"], [row])
        clipped = witness.truncate(h.plant, row, None, history=0)
        self.assertEqual((clipped["mark"], clipped["loop"], clipped["past_loop_end"]), (0, 1, None))
        if NATIVE:
            h.certify(timeout=TIME)
            long.certify(timeout=TIME)
        for field in ("loop", "past_loop_end"):
            bad = {**row, field: None}
            with self.assertRaises(Error):
                claims.verify(
                    h.plant, {**h.frontier, "witnesses": [bad]}, Budget(TIME), lookback="finite"
                )
            if NATIVE:
                # Skip host-side structural validation to test the native tags separately.
                goal = witness.marked_model(h.plant, [bad], None, lookback="finite")
                self.reject(goal)

    def reject(self, goal):
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check([goal], [[0]], timeout=TIME)

    @unittest.skipUnless(NATIVE, "requires Rattle")
    def test_rattle_checks_both_rank_directions_and_extent(self):
        h = self.h
        for side in ("past", "future"):
            rows = deepcopy(h.frontier["bands"][1]["ranks"])
            if side == "past":
                rows["future"].extend([a, b, 0] for a, b, _ in rows["past"])
                rows["past"] = []
                rows["future"].sort()
            else:
                for row in rows["future"]:
                    row[2] = 0
            self.reject(claims.rank_claim(h.plant, [], 1, rows, Budget(TIME), lookback="finite"))
        self.reject(claims.extent_claim(h.plant, 0))
        altered = claims.extent_claim(h.plant, None)
        altered.seeds[altered.inputs.index("length:0:2")] = 0
        self.reject(altered)

    def test_same_price_switches_probe_for_a_shorter_window(self):
        # Same table, cuts and prices as theory/interval. One witness
        # supplies all three lower bounds by clipping the two arms.
        cfg, src = load_project(EXAMPLES / "pipeline.json")
        cfg.update(
            event="pending",
            observed=[],
            candidates=[{"name": k, "signals": [k], "cost": 1} for k in ("request", "response")],
            budget=1,
        )
        p = Project(cfg, src, seconds=TIME)
        for delay, net, age in ((0, "request", 1), (1, "response", 0), (3, "response", 2)):
            h = Horizon(p, lookback="finite", implement=delay, timeout=TIME)
            self.assertEqual(signature(h), [(0, 0, 1, 1), (1, None, 1, 0)])
            self.assertEqual(h.monitor.pins, [{"net": net, "oldest": age, "index": 0}])
            if NATIVE:
                h.certify(timeout=TIME)
            if EDA:
                h.validate(TIME)
        now, later = h.intervals()
        short = now["shorter"]
        self.assertTrue(short["hidden"])
        for bound, diff in ((now, [0]), (short, []), (later, [0, 1])):
            self.assertEqual(bound["proof_pairs"], [0])
            self.assertEqual(bound["separators"], [diff])
        # Request remains cheapest forever. Its proof that history zero
        # is impossible expires immediately when response can be used.
        stale = deepcopy(h.record)
        stale["frontier"]["bands"].pop()
        with self.assertRaisesRegex(Error, "Hidden interval"):
            Horizon(p, stale)

    def test_finite_duration_changes_the_eligible_targets(self):
        for paid in (False, True):
            p = terminal(paid)
            h = Horizon(p, lookback="finite", implement=1, timeout=TIME)
            self.assertEqual(
                signature(h), [(0, 0, 0, 1), (1, 1, 2 if paid else None, 0 if paid else None)]
            )
            self.assertEqual(h.last, 1)
            self.assertEqual(bool(h.monitor), paid)
            self.assertEqual(h.report()["bands"][0]["shorter"]["hidden"], not paid)
            if NATIVE:
                h.certify(timeout=TIME)
                self.reject(claims.extent_claim(h.plant, 0))
                self.reject(claims.extent_claim(h.plant, None))
            one = Horizon(p, lookback=1, implement=1, timeout=TIME)
            self.assertEqual(signature(one), [(0, 0, 0, None)])
            self.assertEqual(one.report()["last_possible_sample"], 1)
            self.assertEqual(one.report()["last_eligible_delay"], 0)
            self.assertIsNone(one.monitor)
            with self.assertRaisesRegex(Error, "No legal run"):
                Horizon(p, lookback=2, timeout=TIME)
            wrong = deepcopy(h.record)
            wrong["frontier"]["bands"].pop()
            with self.assertRaisesRegex(Error, "terminal proof"):
                Horizon(p, wrong)


if __name__ == "__main__":
    unittest.main()
