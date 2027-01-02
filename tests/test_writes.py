"""A disabled write may have an undefined address and payload, never a live X."""

import json
import shutil
import tempfile
import unittest
from itertools import product
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from wirewitness import proof, replay
from wirewitness.capture import options
from wirewitness.common import Budget, Error
from wirewitness.diagnosis import Diagnosis
from wirewitness.engine import Project
from wirewitness.logic import bit
from wirewitness.recorded import RecordedResolution
from wirewitness.rtl import Circuit

ROOT = Path(__file__).resolve().parents[1]
DRAIN = ROOT / "benchmarks/explanations/drain"
PAIR = proof.executable() and replay.executable(proof.executable())


def cell(*, index=1, mask=True, payload=3, unknown="x"):
    ports = {
        n: {"direction": "input", "bits": [j]}
        for j, n in enumerate(("clk", "enable", "address", "data", "extra"), 2)
    }

    def mux(a, b, s, y):
        return {"type": "$_MUX_", "connections": {"A": [a], "B": [b], "S": [s], "Y": [y]}}

    cells = {
        "address": mux(unknown, 4, 3, 7),
        "payload": mux(unknown, 5, payload, 8),
        "compare": {"type": "$_BUF_" if index else "$_NOT_", "connections": {"A": [7], "Y": [9]}},
        "write": {"type": "$_AND_", "connections": {"A": [9], "B": [3 if mask else "1"], "Y": [10]}},
        "update": mux(12, 8, 10, 11),
        "q": {"type": "$_DFF_P_", "connections": {"C": [2], "D": [11], "Q": [12]}},
    }
    top = {"ports": ports, "netnames": ports, "cells": cells}
    spec = SimpleNamespace(clock="clk", top="store", reset=None, start="any")
    return Circuit({"modules": {"store": top}}, spec, masked_writes=True)


class CellTest(unittest.TestCase):
    def test_masks_are_local_and_next_state_is_exact(self):
        for index in (0, 1):
            c = cell(index=index)
            roots = [c.read(12, j) for j in range(4)]
            self.assertEqual(list(c.writes), [12])
            model = c.writes[12]
            self.assertEqual(model.xs, 2)
            query = model.problem()
            self.assertIn("undefined:1", query.inputs)
            self.assertIn("undefined:2", query.inputs)
            self.assertGreater(len(query.gates), 0)
            for bits in product((False, True), repeat=len(c.graph.names)):
                names = dict(zip(c.graph.names.values(), bits, strict=True))
                v = c.graph.evaluate(names)
                q = names["q:12"]
                self.assertEqual(bit(v, roots[0]), q)
                for t in range(3):
                    if names[f"in:{t}:enable"] and names[f"in:{t}:address"] == index:
                        q = names[f"in:{t}:data"]
                    self.assertEqual(bit(v, roots[t + 1]), q)
            # Internal values are still genuinely X-valued at some inputs.
            for wire in (7, 8, 11):
                with self.assertRaisesRegex(Error, "Unknown"):
                    c.read(wire, 0)

    def test_write_models_cannot_move_between_designs(self):
        from wirewitness.writes import attach, bind

        c = cell()
        c.read(12, 1)
        bad = cell(mask=False)
        with self.assertRaisesRegex(Error, "Different write models"):
            bind(bad, c)
        bad.writes.update(c.writes)
        with self.assertRaisesRegex(Error, "Unknown|changed"):
            attach(bad, [])

    def test_active_address_or_data_and_z_remain_unsupported(self):
        for variant in ({"mask": False}, {"payload": 6}, {"unknown": "z"}):
            c = cell(**variant)
            with self.subTest(variant=variant), self.assertRaisesRegex(Error, "Unknown"):
                c.read(12, 1)
            self.assertFalse(c.writes)

    @unittest.skipUnless(PAIR, "requires native Rattle checks")
    def test_corrupt_representative_and_flag_fail_native_comparison(self):
        c = cell()
        c.read(12, 1)
        m = c.writes[12]
        ok = proof.check([m.problem()], timeout=120)
        self.assertTrue(ok.replay_hash)
        for field, bad in (("result", -m.result), ("flag", 1), ("actual", -m.actual)):
            with (
                self.subTest(field=field),
                patch.object(m, field, bad),
                self.assertRaisesRegex(Error, "did not close"),
            ):
                proof.check([m.problem()], timeout=120)


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "requires Yosys and Z3")
class FifoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cfg = json.loads((DRAIN / "project.json").read_bytes())
        src = {
            "sfifo.v": (ROOT / "integration/stream_fifo/sfifo.v").read_text(),
            "drain.sv": (DRAIN / "drain.sv").read_text(),
        }
        cls.cfg, cls.src = cfg, src
        cls.project = Project(cfg, src, seconds=300, masked_writes=True)
        cls.opts = options(cls.project.spec, "bench.scope", skip=1, reset="bench.scope.rst")
        cls.data = (DRAIN / "drain.vcd").read_bytes()

    def test_import_matches_checked_cell_equations(self):
        # Structural binding to the concrete two-slot expressions in theory/writes.
        c = self.project.circuit
        enable = c.wires("queue.w_wr")[0]
        ptr = c.wires("queue.wr_addr")[0]
        data = c.wires("mark")[0]
        for b in range(2):
            q = c.wires(f"queue.mem[{b}]")[0]
            hold, datum, select = c.gates[c.ff[q]][1]
            self.assertEqual((c.gates[c.ff[q]][0], hold), ("$_MUX_", q))
            self.assertEqual(c.gates[datum], ("$_MUX_", ("x", data, enable)))
            op, (line, guard) = c.gates[select]
            self.assertEqual((op, guard), ("$_AND_", enable))
            if b == 0:
                op, (line,) = c.gates[line]
                self.assertEqual(op, "$_NOT_")
            self.assertEqual(c.gates[line], ("$_MUX_", ("x", ptr, enable)))

    def test_changed_design_cannot_reuse_earlier_projection(self):
        from copy import deepcopy

        p = Project(self.cfg, self.src, design=deepcopy(self.project.design), masked_writes=True)
        record = p.search(Budget(300)).record
        q = p.circuit.wires("queue.mem[0]")[0]
        select = p.circuit.gates[p.circuit.ff[q]][1][-1]
        (cell,) = [
            v for v in p.circuit.module["cells"].values() if v["connections"].get("Y") == [select]
        ]
        self.assertEqual(cell["type"], "$_AND_")
        cell["connections"]["B"] = ["1"]
        with self.assertRaisesRegex(Error, "changed"):
            p.search(Budget(300))
        with self.assertRaisesRegex(Error, "changed"):
            p.reconstruct(record)
        with self.assertRaisesRegex(Error, "Unknown"):
            Project(self.cfg, self.src, design=p.design, masked_writes=True)

    def test_guard_and_studio_bind_both_write_checks(self):
        from wirewitness.guard import Guard
        from wirewitness.studio import analyze

        g = Guard(self.project.fresh(), timeout=300)
        self.assertEqual(len(g.report()["write_checks"]), 2)
        result = analyze(
            self.cfg,
            self.src,
            checked=False,
            seconds=300,
            capture={"settings": self.opts, "vcd": self.data.decode()},
        )
        self.assertEqual(result["report"]["status"], "ambiguous")
        self.assertEqual(len(result["report"]["write_checks"]), 2)

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "requires Icarus")
    def test_source_compares_event_and_keeps_live_data_strict(self):
        from wirewitness.validation import simulate

        p = Project(
            {**self.cfg, "observed": ["push", "pop", "mark"]},
            self.src,
            design=self.project.design,
            masked_writes=True,
        )
        r = p.search(Budget(300))
        r.validate(300)
        self.assertTrue(r.eda["source_replay"] and r.eda["integration_replay"])
        self.assertEqual(len(r.report()["write_checks"]), 2)
        for run in r.traces["samples"].values():
            for x in run["varying_context"]:
                self.assertEqual(x["signal"], "head")
                self.assertNotEqual(x["cycle"], 3)
                self.assertNotEqual(x["other"], run["signals"]["head"][x["cycle"]])
        files = r.hardware()
        tb = files["source_tb.sv"]
        self.assertIn("Source event sample_bad", tb)
        self.assertIn("Wrapper changed head", tb)
        # Inverting only the user RTL head must still fail, even though
        # its value after reset can be arbitrary while the queue is empty.
        with tempfile.TemporaryDirectory() as td:
            job = Path(td)
            top = self.src["drain.sv"]
            self.assertIn(".o_data(head)", top)
            top = top.replace(
                "    sfifo #(", "    wire its_head; assign head = !its_head;\n    sfifo #("
            ).replace(".o_data(head)", ".o_data(its_head)")
            (job / "mutant.sv").write_text(top)
            names = ["mutant.sv", "sfifo.v", "source_tb.sv", "monitor.sv", "instrumented.sv"]
            for name in names[1:]:
                (job / name).write_text(self.src[name] if name in self.src else files[name])
            with self.assertRaisesRegex(Error, "Wrapper changed head|net head|Source event"):
                simulate(job, "ww_source_replay", names, "WIREWITNESS SOURCE PASS", 300)

    def test_guarded_sites_and_reset_scope(self):
        p = self.project
        with self.assertRaisesRegex(Error, "Unknown"):
            Project(self.cfg, self.src, design=p.design)
        out = Diagnosis(p, self.data, self.opts)
        self.assertEqual(out.status, "ambiguous")
        self.assertEqual(len(out.report()["write_checks"]), 2)
        for row in out.report()["write_checks"]:
            q = out.problems[row["question"]]
            self.assertIn(row["register"], q.label)
            self.assertEqual(sum(label.startswith("undefined:") for label in q.inputs), 2)
            self.assertEqual(q.seeds.count(2), 7)
        # The local write question treats state and inputs as arbitrary.
        # A project constraint does not justify using a live X as data.
        altered = dict(self.src)
        text = altered["drain.sv"]
        self.assertIn(".i_data(mark)", text)
        altered["drain.sv"] = text.replace(".i_data(mark)", ".i_data(pop ? 1'bx : mark)")
        with self.assertRaisesRegex(Error, "Unknown"):
            Project({**self.cfg, "assume": ["!pop"]}, altered, seconds=300, masked_writes=True)

    def test_same_two_wires_at_two_sampling_phases(self):
        pins = ["push=bench.scope.push", "mark=bench.scope.mark"]
        for extra, expected in [
            ({}, ("hidden", "ambiguous", None, None)),
            ({"post": ["empty@3"]}, ("failure", "failure", 5, 3)),
        ]:
            r = RecordedResolution(self.project, self.data, self.opts | extra, pins, timeout=300)
            x = r.report()
            self.assertEqual((x["status"], x["all_readings_status"], r.fixed, r.worst), expected)
            self.assertEqual(len(x["write_checks"]), 2)
            self.assertEqual(sum("X completions" in p.label for p in r.problems), 2)
            if r.worst:
                self.assertEqual(x["spent"], 3)
                readings = {(r.menu[q][0], r.menu[q][1], v) for q, v in x["path"]}
                self.assertEqual(readings, {("push", 1, 1), ("push", 2, 0), ("mark", 1, 1)})
                self.assertFalse(x["post_contract"]["held_inputs"])

    @unittest.skipUnless(PAIR, "requires native Rattle checks")
    def test_replay_regenerates_the_write_questions(self):
        result = Diagnosis(self.project, self.data, self.opts, timeout=300)
        result.certify(timeout=300)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "bundle"
            result.save(path)
            fresh = Diagnosis.replay(self.project, self.data, self.opts, path, 300)
            self.assertEqual(fresh.report(), result.report())
            with (
                patch("wirewitness.writes.attach", return_value={}),
                self.assertRaisesRegex(Error, "obligations|proof"),
            ):
                Diagnosis.replay(self.project, self.data, self.opts, path, 300)
