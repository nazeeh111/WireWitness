"""Check implementation, proof rejection, mixed reset choices and historical bundles."""

import unittest
from copy import deepcopy
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from unittest.mock import patch

from wirewitness import proof, recurrence
from wirewitness.common import Error, canonical
from wirewitness.engine import Project, read_files, write_files
from wirewitness.spec import load_project
from wirewitness.tracking import Tracker

TIME = 420
ROOT = Path(__file__).resolve().parents[1]


def bounded(n):
    src = f"""module ring(input clk,rst_n,inc,output reg [2:0] q);
    always @(posedge clk or negedge rst_n)
        if (!rst_n) q <= 0;
        else if (inc && q != 3'd{n}) q <= q + 1'b1;
    endmodule"""
    return Project(
        {
            "top": "ring",
            "clock": "clk",
            "reset": {"signal": "rst_n", "active": 0},
            "sources": ["ring.sv"],
            "start": "reachable",
            "event": f"inc && q == 3'd{n}",
            "observed": ["inc"],
        },
        {"ring.sv": src},
        seconds=TIME,
    )


@unittest.skipUnless(which("yosys") and which("z3"), "needs Yosys and Z3")
class RecurrenceIntegration(unittest.TestCase):
    @unittest.skipUnless(which("iverilog") and which("vvp"), "needs Icarus")
    def test_async_saturation_and_unused_codes(self):
        for last in (4, 5):
            with self.subTest(last=last):
                t = Tracker(bounded(last), recurrence=True, async_clear=True, timeout=TIME)
                self.assertEqual(t.report()["memory"]["states"], last + 1)
                self.assertFalse(t.record["recurrence"]["wrap"])
                t.validate(TIME)
                self.assertEqual(t.eda["yosys_step_checks"], 3)
                self.assertEqual(t.eda["simulated_reset_pulses"], 2 * (last + 1))
                if proof.executable():
                    t.certify(timeout=TIME)
                files = dict(t.hardware())
                files["monitor.sv"] = files["monitor.sv"].replace(" or posedge clear", "")
                with self.assertRaisesRegex(Error, "Async assertion"):
                    t.monitor.validate(t.project, files, TIME)

    def test_not_every_observer_is_a_counter(self):
        p = Project(*load_project(ROOT / "src/wirewitness/examples/pipeline.json"), seconds=TIME)
        with self.assertRaisesRegex(Error, "No supported arithmetic"):
            Tracker(p, recurrence=True, timeout=TIME)
        t = Tracker(p, timeout=TIME)
        self.assertNotIn("recurrence", t.record)
        self.assertEqual(t.report()["memory"]["states"], 4)
        for bad in (None, 0, True, [], {"bands": []}):
            with self.subTest(bad=bad), self.assertRaises(Error):
                Tracker(p, record=t.record | {"recurrence": bad}, timeout=TIME)

    @unittest.skipUnless(proof.executable(), "needs the native Rattle checker")
    def test_implementation_changes_are_detected_without_rediscovering_the_plan(self):
        cfg, src = load_project(ROOT / "src/wirewitness/examples/phase.json")
        cfg.update(observed=["advance", "request"], candidates=[])
        p = Project(cfg, src, seconds=TIME)
        t = Tracker(p, recurrence=True, timeout=TIME)
        self.assertTrue(t.record["recurrence"]["wrap"])
        self.assertEqual(t.report()["memory"]["states"], 4)
        self.assertGreater(len(t.problems[-1].gates), 1)
        self.assertEqual(set(t.problems[-1].seeds[2:]), {2})
        t.certify(timeout=TIME)
        self.assertNotEqual(t.trees[-1], [0])
        wrong = deepcopy(t.record)
        wrong["recurrence"]["up"] = 0
        corrupt = Tracker(p, record=wrong, timeout=TIME)
        self.assertEqual(corrupt.problems[:-1], t.problems[:-1])
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check([corrupt.problems[-1]], [t.trees[-1]], timeout=TIME)
        with TemporaryDirectory() as folder:
            out = Path(folder) / "saved"
            t.save(out)
            with (
                patch.object(recurrence, "discover", side_effect=AssertionError),
                patch("wirewitness.solver.Oracle.sat", side_effect=AssertionError),
            ):
                checked = Tracker.replay(p, out, timeout=TIME, eda=False)
            self.assertEqual(checked.hardware(), t.hardware())
            data = read_files(out, p.binding)
            for field, value in (
                ("track.json", canonical(wrong)),
                ("monitor.sv", data["monitor.sv"] + b"\n"),
            ):
                with self.subTest(field=field):
                    forged = Path(folder) / field
                    write_files(forged, p.binding, data | {field: value})
                    with self.assertRaisesRegex(Error, "Proof obligations differ|Regenerated monitor"):
                        Tracker.replay(p, forged, timeout=TIME, eda=False)
