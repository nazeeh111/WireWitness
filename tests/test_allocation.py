"""Prove each price step, including unused wires and incomplete searches."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from wirewitness import allocation_search, proof
from wirewitness.allocation import Allocation
from wirewitness.allocation_cli import decision
from wirewitness.allocation_cuts import Cut, price_problem
from wirewitness.common import Error, canonical
from wirewitness.engine import Project, manifest
from wirewitness.packing import Payment
from wirewitness.spec import load_project

ROOT = Path(__file__).resolve().parents[1]
SERV = ROOT / "integration/serv"
TIME = 420
RTL = shutil.which("yosys") and shutil.which("z3")
NATIVE = bool(proof.executable())


def stage(n):
    rtl = f"""module stages(input clk, rst, x, output reg [{n}:1] y);
        always @(posedge clk)
           if(rst) y<=0; else y<={{y[{n - 1}:1],x}};
        endmodule"""
    config = {
        "top": "stages",
        "sources": ["stages.sv"],
        "clock": "clk",
        "reset": {"signal": "rst", "active": 1},
        "start": "reachable",
        "event": "x",
        "observed": ["x"],
        "candidates": [
            {"name": f"age{i}", "signals": [f"y[{i}]"], "cost": i} for i in range(1, n + 1)
        ],
    }
    return Project(config, {"stages.sv": rtl}, seconds=TIME)


def price_list(a):
    return [(q["states"], q["cost"]) for q in a.report()["points"]]


class Threshold(unittest.TestCase):
    def test_active_just_below(self):
        self.assertTrue(Cut((), None).active(None))
        c = Cut((0, 3), 3)
        self.assertTrue(c.active(2))
        self.assertFalse(c.active(3))
        self.assertFalse(c.active(None))


@unittest.skipUnless(RTL, "needs Yosys and Z3")
class Frontier(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = stage(3)
        cls.curve = Allocation(cls.project, delay=3, timeout=TIME)

    @unittest.skipUnless(NATIVE, "requires Rattle")
    def test_irrelevant_pins_would_exceed_direct_window(self):
        # The explicit table fits (256 moves) but 65 × 8 > 512 pin samples.
        source = """module stream(input clk, rst, valid, input [6:0] payload, output hit);
            assign hit = valid;
            endmodule"""
        cfg = {
            "top": "stream",
            "sources": ["stream.sv"],
            "clock": "clk",
            "reset": {"signal": "rst", "active": 1},
            "start": "reachable",
            "event": "valid",
            "observed": ["valid", "payload"],
            "candidates": [],
        }
        project = Project(cfg, {"stream.sv": source}, seconds=TIME)
        a = Allocation(project, delay=0, history=64, timeout=TIME)
        a.certify(timeout=TIME)
        self.assertEqual(price_list(a), [(1, 0)])
        r = a.report()
        self.assertEqual(r["control"]["moves"], 2)
        self.assertEqual(r["control"]["concrete_moves"], "256")
        self.assertEqual([p["net"] for p in r["points"][0]["pins"]], ["valid"])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "plan"
            a.save(path)
            self.assertEqual(Allocation.replay(project, path, eda=False).report(), r)
        changed = deepcopy(a.record)
        changed["plant"]["independent"] ^= 1
        with self.assertRaises(Error):
            Allocation(project, changed)

    def test_four_price_steps(self):
        # A last paid tap of age i delivers the answer after 3-i more
        # samples. The intervening input string is completely free.
        a = self.curve
        self.assertTrue(a.complete)
        self.assertEqual(price_list(a), [(1, 3), (2, 2), (4, 1), (8, 0)])
        r = a.report()
        self.assertEqual([q["price_through"] for q in r["points"]], [1, 3, 7, None])
        for bits in range(5):
            self.assertEqual(decision(r, bits)["required_price"], max(3 - bits, 0))
        self.assertEqual(decision(r, 0, budget=2)["status"], "over_budget")
        self.assertEqual(decision(r, rate=1)["name"], "s8")
        self.assertEqual(decision(r, rate=2)["name"], "s1")
        self.assertEqual(decision(r, rate=2, budget=2)["name"], "s2")
        with self.assertRaises(Error):
            decision(r, False)
        with self.assertRaises(Error):
            decision(r, 1, states=3)
        self.assertEqual(decision(r, states=3)["name"], "s2")
        self.assertEqual(decision(r, budget=10**15)["name"], "s8")
        with self.assertRaises(Error):
            decision(r, budget=10**15 + 1)

    def test_menu_binding(self):
        a = Allocation(self.project, self.curve.record, timeout=TIME)
        a.plant.w.actions[0].cost += 1
        with self.assertRaisesRegex(Error, "proof subject"):
            a.report()

    def test_early_stop_is_not_an_impossibility(self):
        a = Allocation(self.project, delay=3, limit=1, timeout=TIME)
        r = a.report()
        self.assertFalse(a.complete)
        self.assertEqual(price_list(a), [(8, 0)])
        self.assertEqual(decision(r, 1)["status"], "unknown")
        self.assertEqual(decision(r, 3)["status"], "optimal")
        self.assertEqual(decision(r, 3, rate=10)["status"], "feasible")
        self.assertFalse(r["points"][0]["minimal_at_price"])
        if NATIVE:
            a.certify(timeout=TIME)

    def test_excluding_equal_capacity_or_too_cheap_is_rejected(self):
        w = self.curve.plant.w
        cuts = [Cut((0,), 2), Cut((1,), 2)]
        with self.assertRaisesRegex(Error, "Missing lower"):
            price_problem(w, cuts, [0, 1], 3, 2, None)
        with self.assertRaisesRegex(Error, "misses an active"):
            price_problem(w, cuts, [0], 1, 1, None)
        good = price_problem(w, cuts, [0, 1], 3, 1, None)
        if NATIVE:
            proof.check(good, timeout=TIME)
            # The same cover evidence cannot justify a price of four.
            inflated = price_problem(w, cuts, [0, 1], 4, 1, None)
            with self.assertRaises(Error):
                proof.check(inflated, timeout=TIME)
            funded = price_problem(w, cuts, [0, 1], 3, 1, [[0, 2], [1, 1]])
            self.assertIsInstance(funded[0], Payment)
            with self.assertRaisesRegex(Error, "did not close"):
                proof.check(funded, [[0]], timeout=TIME)

    def test_invalid_evidence_does_not_invoke_search(self):
        def reject(change):
            copy = deepcopy(self.curve.record)
            change(copy)
            with (
                patch.object(allocation_search, "discover", side_effect=AssertionError),
                self.assertRaises(Error),
            ):
                Allocation(self.project, copy, timeout=TIME)

        reject(lambda r: r.update(history=False))
        reject(lambda r: r["plans"][0].update(selected=[True]))
        reject(lambda r: r["plans"][0].update(memory=None))
        reject(lambda r: r["plans"][0].update(window=None))
        reject(lambda r: r["plans"].reverse())
        reject(lambda r: r["plans"].clear())
        reject(lambda r: r["cuts"].append(r["cuts"][0]))
        reject(lambda r: r["cuts"][0]["packing"]["pairs"].clear())
        h = Allocation(self.project, self.curve.record, timeout=TIME)
        h.report()["points"][0]["selected"].clear()
        self.assertTrue(h.report()["points"][0]["selected"])
        h.record["plans"][0]["selected"].clear()
        with self.assertRaisesRegex(Error, "proof subject"):
            h.hardware()

    def test_hidden_requires_a_real_collision(self):
        cfg, src = load_project(SERV / "stray.json")
        p = Project({**cfg, "candidates": []}, src, seconds=TIME)
        a = Allocation(p, delay=4, history=3, timeout=TIME)
        self.assertEqual(a.report()["status"], "hidden")
        self.assertTrue(a.complete and not a.points and not a.hardware())
        self.assertEqual(decision(a.report(), 512)["status"], "hidden")
        if NATIVE:
            a.certify(timeout=TIME)
        broken = deepcopy(a.record)
        broken["cuts"][0]["collision"]["bad"] = broken["cuts"][0]["collision"]["clear"]
        with self.assertRaises(Error):
            Allocation(p, broken, timeout=TIME)

    @unittest.skipUnless(NATIVE, "requires Rattle")
    def test_serv_all_purchases_replay_and_hardware(self):
        p = Project(*load_project(SERV / "stray.json"), seconds=TIME)
        a = Allocation(p, delay=4, timeout=TIME)
        self.assertEqual(price_list(a), [(16, 3), (24, 1)])
        self.assertTrue(a.complete)
        r = a.report()
        self.assertEqual(r["minimum_states_lower"], 16)
        self.assertEqual(decision(r, 3)["status"], "infeasible")
        self.assertEqual(decision(r, 4)["status"], "over_budget")
        self.assertEqual(decision(r, 4, budget=3)["name"], "s16")
        self.assertEqual(decision(r, 5)["name"], "s24")
        original = json.loads((SERV / "menu.json").read_bytes())["rows"]
        for n in range(1, 34):
            options = [
                v["price"]
                for v in original.values()
                if "legal" in v and v["legal"]["data_states_upper"] <= n
            ]
            actual = [q.cost for q in a.points if q.states <= n]
            self.assertEqual(min(options, default=None), min(actual, default=None))
        a.certify(timeout=TIME)
        eda = bool(shutil.which("vvp") and shutil.which("iverilog"))
        if eda:
            a.validate(TIME)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "curve"
            a.save(path)
            with (
                patch.object(allocation_search, "discover", side_effect=AssertionError),
                patch.object(Project, "search", side_effect=AssertionError),
            ):
                b = Allocation.replay(p, path, eda=eda, timeout=TIME)
            self.assertEqual(a.report(), b.report())
            self.assertEqual(a.hardware(), b.hardware())
            data = {k.name: k.read_bytes() for k in path.iterdir() if k.name != "manifest.json"}
            data["s16-monitor.sv"] = data["s24-monitor.sv"]
            (path / "s16-monitor.sv").write_bytes(data["s16-monitor.sv"])
            (path / "manifest.json").write_bytes(canonical(manifest(p.binding, data)))
            with self.assertRaisesRegex(Error, "s16-monitor.sv"):
                Allocation.replay(p, path, eda=False, timeout=TIME)
