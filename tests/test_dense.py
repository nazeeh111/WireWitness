"""Exercise legal recoding, hardware and the distinction from its total reference."""

from __future__ import annotations

import copy
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wirewitness import proof
from wirewitness.common import Error, ProcessFailure, execute, tool
from wirewitness.engine import Project
from wirewitness.horizon import Horizon
from wirewitness.residual_rtl import relation
from wirewitness.spec import load_project

HERE = Path(__file__).resolve().parents[1]
TIME = 480


@unittest.skipUnless(all(shutil.which(t) for t in ("yosys", "z3")), "requires Yosys and Z3")
class LegalImplementation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = Project(
            *load_project(HERE / "integration/axil_write/payload.json"), seconds=TIME
        )
        cls.h = Horizon(cls.project, implement=4, lookback="finite", legal_data=True, timeout=TIME)

    def test_reconstructed_minimum_and_independent_exports(self):
        h, tail = self.h, self.h.tail
        self.assertEqual((tail.memory.k, tail.memory.bits), (10, 4))
        packed = h.report()["monitor"]
        self.assertEqual((packed["data_states"], packed["data_bits"], packed["state_bits"]), (6, 3, 7))
        self.assertEqual(packed["legal_data"]["data_states_lower"], 6)
        self.assertTrue(packed["legal_data"]["all_menu"])
        self.assertEqual(len(tail.access.live_codes), 7)
        dense = h.hardware()["monitor.sv"]
        ref = tail.result.hardware()["monitor.sv"]
        self.assertIn("reg [2:0] code;", dense)
        self.assertIn("reg [3:0] code;", ref)
        self.assertNotEqual(dense, ref)
        self.assertEqual(tail.result.report()["memory"], packed["total_detector"])
        with patch("wirewitness.access.find", side_effect=AssertionError):
            restored = Horizon(self.project, h.record, timeout=TIME)
            self.assertEqual(restored.hardware(), h.hardware())
            self.assertEqual([p.header() for p in h.problems], [p.header() for p in restored.problems])
        for field in (True, None, {}, []):
            with self.subTest(field=field), self.assertRaises(Error):
                Horizon(self.project, {**h.record, "access": field}, timeout=TIME)
        with self.assertRaisesRegex(Error, "Choose one"):
            Horizon(self.project, implement=4, legal_data=True, counter=True)
        with self.assertRaisesRegex(Error, "fresh output"):
            Horizon(self.project, h.record, legal_data=True)

    def test_reset_code_is_independently_checked(self):
        t = self.h.tail
        altered = copy.copy(t.recode)
        altered.initial = 3
        self.assertNotEqual(altered.initial, t.recode.initial)
        with patch.object(t, "recode", altered), self.assertRaisesRegex(Error, "Physical code"):
            t.files(self.project)
        right = t.recode.problem(t.memory)
        wrong = altered.problem(t.memory)
        self.assertNotEqual(right.header(), wrong.header())
        if proof.executable():
            closed = proof.check([right], timeout=TIME)
            with self.assertRaisesRegex(Error, "did not close"):
                proof.check([wrong], closed, timeout=TIME)
        bad = t.result._emit(recode=altered)
        self.assertNotEqual(bad["monitor.sv"], self.h.hardware()["monitor.sv"])
        checked, script = relation(t.memory, t.fill, recode=altered)
        self.assertEqual(checked, self.h.hardware()["relation.sv"])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "monitor.sv").write_text(bad["monitor.sv"])
            (root / "relation.sv").write_text(checked)
            (root / "check.ys").write_text(script)
            with self.assertRaisesRegex(ProcessFailure, "proof did fail"):
                execute([tool("yosys"), "-Q", "-s", "check.ys"], cwd=root, timeout=TIME)

    @unittest.skipUnless(proof.executable(), "requires Rattle")
    def test_refine_an_existing_table_without_minimization_or_changing_its_proofs(self):
        h = self.h
        old = Horizon(self.project, {k: v for k, v in h.record.items() if k != "access"}, timeout=TIME)
        old.certify(timeout=TIME)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "parent"
            old.save(path)
            with patch("wirewitness.residual.discover", side_effect=AssertionError):
                child = Horizon(self.project, source=path, implement=4, legal_data=True, timeout=TIME)
            self.assertEqual(child.record, h.record)
            self.assertEqual(child.prefix, old.trees)
            child.certify(timeout=TIME)
            self.assertEqual(child.trees[:-3], old.trees)
            self.assertEqual(child.hardware()["monitor.sv"], h.hardware()["monitor.sv"])
