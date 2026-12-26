"""End-to-end and rejection checks for time-dependent implementations."""

import shutil
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from test_allocation_oracle import fixtures

from wirewitness import proof
from wirewitness.allocation import Allocation
from wirewitness.common import Error, digest
from wirewitness.engine import Project

NATIVE = bool(proof.executable())


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "needs Yosys and Z3")
class ScheduledReporter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, d, h, cfg, rtl, _, _ = next(case for case in fixtures() if case[0] == "combined")
        cls.project = Project(cfg, {"sample.sv": rtl})
        cls.curve = Allocation(cls.project, delay=d, history=h)

    def test_structure(self):
        a = self.curve
        self.assertEqual([(q.states, q.cost) for q in a.points], [(2, 0)])
        self.assertTrue(a.complete)
        self.assertTrue(a.record["cuts"][0]["packing"]["reachable"])
        stats = a.points[0].tail.stats()
        self.assertEqual(stats["state_bits"], 2 + stats["phase_bits"])
        self.assertGreater(stats["transient"] + stats["period"], a.time.fill + 1)
        for change in (
            lambda r: r["cuts"][0]["packing"].pop("reachable"),
            lambda r: r["cuts"][0]["packing"].update(reachable=1),
            lambda r: r["plans"][0].update(memory={}),
            lambda r: r["plans"][0]["scheduled"].update(states=1),
            lambda r: r["plans"][0]["scheduled"].update(period=0),
            lambda r: r["plans"][0]["scheduled"]["rules"].pop(0),
            lambda r: r["plans"][0]["scheduled"]["rules"].reverse(),
            lambda r: r["plans"][0]["scheduled"]["rules"][0].__setitem__(5, True),
        ):
            record = deepcopy(a.record)
            change(record)
            with self.assertRaises(Error):
                Allocation(self.project, record)
        with patch("wirewitness.schedule_search.find", return_value=None):
            partial = Allocation(self.project, delay=a.time.delay, history=a.time.prior)
            self.assertFalse(partial.complete)
        with patch("wirewitness.schedule_search.find", side_effect=AssertionError):
            b = Allocation(self.project, a.record)
        b.points[0].tail.transient += 1
        with self.assertRaisesRegex(Error, "proof subject"):
            b.hardware()

    @unittest.skipUnless(NATIVE, "needs Rattle")
    def test_native_rejects_changed_answers(self):
        # Both changes preserve the structurally computed reachable relation.
        # A cold answer is masked. At a live transition with prior sticky
        # set the new value of sticky is one regardless of the alarm.
        a = self.curve
        proof.check(a.points[0].tail.problems, timeout=90)
        for previous in (0, 1):
            record = deepcopy(a.record)
            rules = record["plans"][0]["scheduled"]["rules"]
            rule = next(
                row
                for row in rules
                if row[1] == previous and (row[0] >= a.time.fill) == bool(previous)
            )
            rule[4] ^= 1
            wrong = Allocation(self.project, record)
            with self.assertRaisesRegex(Error, "did not close"):
                proof.check(wrong.points[0].tail.problems, timeout=90)

    @unittest.skipUnless(NATIVE, "needs Rattle")
    def test_wrong_alarm_with_matching_rom_and_receipts(self):
        # Once sticky is set, a changed valid alarm can leave every
        # successor intact. Rebuild the entire export around that lie.
        a = Allocation(self.project, self.curve.record)
        a.certify()
        record = deepcopy(a.record)
        rules = record["plans"][0]["scheduled"]["rules"]
        next(row for row in rules if row[1] and row[0] >= a.time.fill)[4] ^= 1
        wrong = Allocation(self.project, record)
        transcript = proof.frame(wrong.problems, a.trees)
        wrong.trees = proof.Checked(a.trees, a.trees.kernel_hash, digest(transcript))
        self.assertNotEqual(a.files()["s2-monitor.sv"], wrong.files()["s2-monitor.sv"])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "altered"
            wrong.save(path)
            with self.assertRaisesRegex(Error, "did not close"):
                Allocation.replay(self.project, path, eda=False)

    @unittest.skipUnless(
        NATIVE and shutil.which("iverilog") and shutil.which("vvp"), "needs Rattle and Icarus"
    )
    def test_export(self):
        a = Allocation(self.project, self.curve.record)
        a.certify()
        a.validate()
        self.assertEqual(a.eda["s2"]["yosys_step_checks"], 2)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bundle"
            a.save(path)
            for suffix in ("attached", "instrumented"):
                self.assertIn("s2-monitor.sv", (path / f"s2-{suffix}.sv").read_text())
            with (
                patch("wirewitness.solver.Oracle", side_effect=AssertionError),
                patch("wirewitness.schedule_search.find", side_effect=AssertionError),
            ):
                b = Allocation.replay(self.project, path)
            self.assertEqual(a.report(), b.report())
