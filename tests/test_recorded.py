"""Learn before reading the extra channels. Verify actual answers on the same recording."""

import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from wirewitness import proof, replay
from wirewitness.capture import options
from wirewitness.cli import main
from wirewitness.common import Error, canonical
from wirewitness.engine import Project, write_files
from wirewitness.recorded import RecordedResolution
from wirewitness.resolution import Resolution
from wirewitness.spec import load_project

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks/explanations/line"))
from fixture import stage

PAIR = proof.executable() and replay.executable(proof.executable())
PIN = "drawing=bench.drawing"


@unittest.skipUnless(
    shutil.which("yosys") and shutil.which("z3") and shutil.which("iverilog") and shutil.which("vvp"),
    "requires EDA suite",
)
class RecordedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory(prefix="actual run ")
        cls.addClassCleanup(cls.work.cleanup)
        cls.folder = Path(cls.work.name) / "line"
        cls.data = stage(ROOT, cls.folder).read_bytes()
        cls.project = Project(*load_project(cls.folder / "project.json"), seconds=300)
        cls.settings = options(
            cls.project.spec, "bench", skip=1, mapping={"busy": "bench.busy"}, reset="bench.rst"
        )

    def case(self, available, raw=None):
        return RecordedResolution(
            self.project, self.data if raw is None else raw, self.settings, available, timeout=300
        )

    def test_which_recorded_sample_and_when(self):
        r = self.case([PIN, "done=bench.done"])
        x = r.report()
        self.assertEqual((x["known_bits"], len(x["readings"]), x["omitted_unknown"]), (8, 16, 0))
        self.assertEqual((x["fixed_cost"], x["worst_cost"], x["spent"]), (1, 1, 1))
        ((index, answer),) = x["path"]
        self.assertEqual(
            x["readings"][index], {"signal": "drawing", "cycle": 5, "time": 65000, "cost": 1}
        )
        self.assertEqual((answer, x["status"], x["all_readings_status"]), (0, "failure", "failure"))
        self.assertNotIn("next", x)
        # The planner never receives extra values. A manual menu must present
        # the same circuit problems with the same observation frontier.
        offers = [f"{item['signal']}@{item['cycle']}=1" for item in x["readings"]]
        manual = Resolution(self.project, self.data, self.settings, offers, timeout=300)
        self.assertEqual(
            [p.summary() for p in manual.problems],
            [p.summary() for p in r.problems[: len(manual.problems)]],
        )
        self.assertEqual(manual.follow("1")["status"], "clear")

    def test_further_status_data_can_still_leave_ambiguity(self):
        r = self.case(["done=bench.done", "req=bench.req"])
        self.assertIsNone(r.worst)
        self.assertEqual(r.report()["status"], "hidden")
        self.assertEqual(r.report()["all_readings_status"], "ambiguous")

    def test_no_policy_and_known_answer_can_coexist(self):
        # bad = d2 AND NOT d4. Only d2 is offered, and the recording has
        # d2=0. The answer is clear here, but d2=1 could leave it unsettled.
        from test_capture import CFG, RTL, dump

        p = Project(CFG, {"c.sv": RTL})
        cfg = options(
            p.spec, clock="sim.clk", skip=1, mapping={"d[3]": "sim.data[3]"}, reset="sim.reset"
        )

        def ask(wave):
            return RecordedResolution(p, wave, cfg, ["d[2]=sim.data[2]"])

        x = ask(dump("000")).report()
        self.assertEqual((x["status"], x["all_readings_status"]), ("hidden", "clear"))
        self.assertEqual(ask(dump("100")).report()["all_readings_status"], "ambiguous")
        with self.assertRaisesRegex(Error, "no known samples"):
            ask(dump("x00"))

    def test_extra_inconsistency_never_produces_a_policy_verdict(self):
        from test_capture import CFG, RTL, dump

        p = Project(CFG, {"c.sv": RTL})
        cfg = options(p.spec, clock="sim.clk", skip=1, mapping={"d": "sim.data"}, reset="sim.reset")
        x = RecordedResolution(p, dump("100", "0"), cfg, ["bad=sim.fail"]).report()
        self.assertEqual((x["status"], x["spent"], x["path"]), ("inconsistent", None, []))
        self.assertNotIn("next", x)

    def test_menu_validation_and_answer_source(self):
        for channels in (
            ["oe"],
            ["oe=bench.oe", "oe=bench.req"],
            ["busy=bench.busy"],
            ["done=bench.busy"],
            ["oe=missing"],
        ):
            with self.subTest(channels=channels), self.assertRaises(Error):
                self.case(channels)
        args = [
            "resolve",
            str(self.folder / "project.json"),
            str(self.folder / "capture.vcd"),
            "--scope",
            "bench",
            "--skip",
            "1",
            "--probe",
            "busy=bench.busy",
            "--reset-net",
            "bench.rst",
            "--available",
            PIN,
            "--explore",
            "--json",
        ]
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(main(args), 0)
        x = json.loads(out.getvalue())
        self.assertEqual((x["proof"], x["status"], x["path"]), ("unchecked", "failure", [[5, 0]]))
        with redirect_stderr(StringIO()) as err:
            self.assertEqual(main([*args, "--answers", "1"]), 2)
        self.assertIn("Omit --answers", err.getvalue())

    @unittest.skipUnless(PAIR, "requires both native checkers")
    def test_native_replay_binds_the_extra_channels_and_answer(self):
        available = [PIN, "done=bench.done"]
        r = self.case(available)
        r.certify(300)
        self.assertTrue(r.trees.replay_hash)
        root = Path(self.work.name)
        path = root / "reply"
        r.save(path)

        def verify(p, extra):
            return RecordedResolution.replay(self.project, self.data, self.settings, extra, p, 300)

        with patch(
            "wirewitness.solver.Oracle.__init__", side_effect=AssertionError("search in replay")
        ):
            self.assertEqual(verify(path, available[::-1]).report(), r.report())
            with self.assertRaisesRegex(Error, "changed"):
                verify(path, [PIN])
            files = r.files()
            x = json.loads(files["report.json"])
            x["path"][0][1] = 1
            x["status"] = "clear"
            files["report.json"] = canonical(x)
            write_files(root / "forged", r.binding, files)
            with self.assertRaisesRegex(Error, "Regenerated report"):
                verify(root / "forged", available)
