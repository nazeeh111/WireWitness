"""Oppose a fixed observation, then erase one cell, one edge or one pin."""

import json
import shutil
import tempfile
import unittest
from copy import deepcopy
from itertools import combinations, product
from pathlib import Path
from unittest.mock import patch

from wirewitness import proof, replay
from wirewitness.capture import Fact, options
from wirewitness.common import Error, canonical
from wirewitness.engine import Project, write_files
from wirewitness.explanation import Explanation, contrast, loss_groups
from wirewitness.logic import Graph, bit
from wirewitness.spec import load_project

HERE = Path(__file__).resolve().parents[1] / "integration/axis_scan"
MODES = ("none", "bit", "edge", "wire")
TOOLS = shutil.which("yosys") and shutil.which("z3")
PAIR = proof.executable() and replay.executable(proof.executable())


def groups(facts, loss):
    # No auxiliary selector bits. Delete an actual row, column or cell.
    cuts = [set()]
    for i, f in enumerate(facts):
        if loss == "bit":
            cuts.append({i})
        if loss == "edge":
            cuts.append({j for j, x in enumerate(facts) if x.cycle == f.cycle})
        if loss == "wire":
            cuts.append({j for j, x in enumerate(facts) if x.signal == f.signal})
    return cuts


class EncodingTests(unittest.TestCase):
    def test_every_projection_and_loss_in_a_small_graph(self):
        # Four known cells at three clocks, including a repeated signed wire.
        from wirewitness.spec import Spec
        from wirewitness.window import Window

        w = object.__new__(Window)
        w.graph = g = Graph()
        w.spec = Spec.parse({"top": "t", "clock": "clk", "event": "a", "sources": ["t.v"]})
        a, b, c = [g.var("in:0:" + x) for x in "abc"]
        w.legal = g.lor(a, b)
        w.event = g.xor(a, c)
        facts = [
            Fact("A", 0, True, a),
            Fact("B", 0, False, b),
            Fact("A", 1, False, -a),
            Fact("B", 2, True, g.land(b, c)),
        ]
        for mode, loss in product(("bad", "clear", "none"), MODES):
            model = contrast(w, mode, facts, loss_groups(facts, loss))
            positive, negative = set(), set()
            for row in product((False, True), repeat=len(model.graph.names)):
                values = model.graph.evaluate(dict(zip(model.graph.names.values(), row, strict=True)))
                if bit(values, model.legal):
                    differences = tuple(
                        i for i, x in enumerate(model.actions) if bit(values, x.taps[0].ref)
                    )
                    (positive if bit(values, model.event) else negative).add(differences)
            rivals = []
            for x, y, z in product((False, True), repeat=3):
                if not (x or y) or (mode != "none" and (x != z) == (mode == "bad")):
                    continue
                mismatch = {i for i, failed in enumerate((not x, y, not x, not (y and z))) if failed}
                rivals.extend(mismatch - cut for cut in groups(facts, loss))
            self.assertEqual(positive, {()})
            self.assertEqual(negative, {tuple(sorted(row)) for row in rivals})
            for n in range(5):
                for selected in combinations(range(4), n):
                    self.assertEqual(
                        all(set(selected) & d for d in rivals),
                        all(set(selected).intersection(d) for d in negative),
                    )


def fixture(project, case):
    settings = options(project.spec, "axis_bench.probe", skip=1, reset="axis_bench.probe.rst")
    return project, (HERE / (case + ".vcd")).read_bytes(), settings


@unittest.skipUnless(TOOLS, "requires Yosys and Z3")
class ExplanationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg, cls.sources = load_project(HERE / "project.json")
        cls.design = Project(cls.cfg, cls.sources, seconds=300).design

    def project(self, target=7, start="reset"):
        return Project(
            dict(self.cfg, start=start, history=target, delay=7 - target),
            self.sources,
            design=self.design,
        )

    def test_losses_price_distinct_groups(self):
        inputs = fixture(self.project(), "refill")
        for mode, cost in zip(MODES, [1, 2, 4, 2], strict=True):
            with self.subTest(mode=mode):
                e = Explanation(*inputs, loss=mode)
                r = e.report()
                self.assertEqual((e.status, len(r["deletion"]), e.cost), ("clear", 3, cost))
                self.assertEqual(len(r["witnesses"]), cost)
                self.assertEqual((r["known_bits"], r["unknown_bits"]), (28, 4))
                self.assertEqual(r["proof"], "unchecked")
                for i, row in zip(r["selected"], r["witnesses"], strict=True):
                    self.assertEqual(row["event"], 1)
                    self.assertEqual(row["omit"], i)
                    self.assertEqual(
                        set(r["selected"]) & set(row["different"]) - set(row["lost"]), {i}
                    )
                    self.assertIn(set(row["lost"]), groups(e.capture.facts, mode))
                    self.assertIn(row["scope"].encode(), e.files()["opponents.vcd"])

    def test_ambiguous_inconsistent_blocked_and_model_only_are_distinct(self):
        for case, t, mode, status, size in [
            ("unresolved", 2, "edge", "ambiguous", None),
            ("bad_refill", 7, "none", "inconsistent", 2),
            ("bad_refill", 7, "bit", "inconsistent", None),
            ("refill", 2, "none", "failure", 5),
            ("refill", 2, "edge", "failure", None),
            ("refill", 0, "edge", "clear", 0),
        ]:
            with self.subTest(case=case, target=t, mode=mode):
                e = Explanation(*fixture(self.project(t), case), loss=mode)
                self.assertEqual((e.status, e.cost), (status, size))
                self.assertEqual(e.report()["reason"] is None, size is None)
                if status == "ambiguous":
                    self.assertIsNone(e.plan)
                    self.assertEqual(set(e.record["samples"]), {"bad", "clear"})
                elif size is None:
                    self.assertEqual(e.path, "hidden")
                    (row,) = e.witnesses
                    self.assertTrue(row["different"] and set(row["different"]) <= set(row["lost"]))
                    self.assertIsNone(row["omit"])
                elif not size:
                    self.assertEqual(e.report()["reason"], [])
                    self.assertFalse(e.witnesses)

    def test_channel_identity_and_replay_order(self):
        # A one-bit RTL port and its explicit index refer to one pin, even
        # if two VCD identifiers happen to carry the same value.
        from test_capture import CFG, RTL, dump

        p = Project(CFG, {"c.sv": RTL})
        s = options(
            p.spec,
            clock="sim.clk",
            skip=1,
            reset="sim.reset",
            mapping={"bad": "sim.fail", "bad[0]": "sim.data[2]"},
        )
        with self.assertRaisesRegex(Error, "Duplicate mapped"):
            Explanation(p, dump(), s, loss="wire")
        s["map"] = {"bad": "sim.fail", "d[2]": "sim.fail"}
        with self.assertRaisesRegex(Error, "separate VCD"):
            Explanation(p, dump(), s, loss="bit")
        args = fixture(self.project(), "refill")
        e = Explanation(*args, loss="edge")
        recorded = e.files()
        report = e.report()
        report["witnesses"][0]["lost"].clear()
        report["selected"].clear()
        report["settings"]["map"].clear()
        self.assertEqual(recorded, e.files())
        cfg = deepcopy(args[2])
        cfg["map"] = dict(reversed(list(cfg["map"].items())))
        r = Explanation(
            args[0],
            args[1],
            cfg,
            loss="edge",
            evidence=(e.record, json.loads(recorded["explanation.json"])),
        )
        for name in ("compatible.vcd", "opponents.vcd", "report.json"):
            self.assertEqual(recorded[name], r.files()[name])

    def test_joint_optimum_and_model_obstruction(self):
        small = Explanation(*fixture(self.project(), "refill"), loss="edge", full_model=True)
        self.assertEqual(small.path, "optimum")
        blocked = Explanation(*fixture(self.project(2), "refill"), loss="edge", full_model=True)
        self.assertEqual(blocked.path, "hidden")
        if PAIR:
            small.certify(300)
            blocked.certify(300)

    def test_reachability_binds_both_models(self):
        from test_capture import CFG, RTL, dump

        project = Project(dict(CFG, start="reachable"), {"c.sv": RTL})
        settings = options(
            project.spec, clock="sim.clk", skip=1, mapping={"d": "sim.data"}, reset="sim.reset"
        )
        args = project, dump(), settings
        e = Explanation(*args)
        self.assertIn("reachability", e.record)
        self.assertEqual((e.status, e.cost), ("failure", 2))
        record = deepcopy(e.record)
        record.pop("reachability")
        with self.assertRaisesRegex(Error, "closure"):
            Explanation(*args, evidence=(record, json.loads(e.files()["explanation.json"])))

    def test_no_search_on_reconstruction_or_malformed_evidence(self):
        args = fixture(self.project(), "refill")
        e = Explanation(*args, loss="edge")
        obj = json.loads(e.files()["explanation.json"])
        with patch("wirewitness.solver.Oracle.__init__", side_effect=AssertionError("search")):
            rebuilt = Explanation(*args, loss="edge", evidence=(e.record, obj))
            self.assertEqual(e.report(), rebuilt.report())
            self.assertEqual(
                [p.summary() for p in e.problems], [p.summary() for p in rebuilt.problems]
            )
            for bad in ({}, dict(obj, plan=None), dict(obj, loss="wire"), dict(obj, extra=0)):
                with self.assertRaises(Error):
                    Explanation(*args, loss="edge", evidence=(e.record, bad))
            for change in ({"selected": [True]}, {"pairs": []}, {"selected": None}):
                broken = deepcopy(obj)
                broken["plan"].update(change)
                with self.assertRaises(Error):
                    Explanation(*args, loss="edge", evidence=(e.record, broken))

    @unittest.skipUnless(PAIR, "requires both Rattle programs")
    def test_native_replay_and_rehashed_forgery(self):
        args = fixture(self.project(), "refill")
        e = Explanation(*args, loss="edge")
        e.certify(300)
        self.assertTrue(e.trees.replay_hash)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "record"
            e.save(out)
            with patch("wirewitness.solver.Oracle.__init__", side_effect=AssertionError("search")):
                replayed = Explanation.replay(*args, out, 300, loss="edge")
                self.assertEqual(e.report(), replayed.report())
                with self.assertRaises(Error):
                    Explanation.replay(*args, out, 300, loss="bit")
                with self.assertRaises(Error):
                    Explanation.replay(args[0], args[1] + b"\n", args[2], out, 300, loss="edge")
                for filename in ("explanation.json", "report.json", "opponents.vcd"):
                    data = e.files()
                    if filename == "opponents.vcd":
                        data[filename] += b"\n"
                    else:
                        row = json.loads(data[filename])
                        if filename == "explanation.json":
                            row["plan"]["pairs"][-1]["clear"]["reason:0:reference"] = True
                        else:
                            row["size"] -= 1
                        data[filename] = canonical(row)
                    corrupt = Path(tmp) / filename
                    write_files(corrupt, e.binding, data)
                    with self.assertRaises(Error):
                        Explanation.replay(*args, corrupt, 300, loss="edge")
