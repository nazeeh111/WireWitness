"""The qualified reporter must survive reconstruction and reject broken gates."""

import json
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from wirewitness import proof
from wirewitness.common import Error, canonical, execute
from wirewitness.engine import Project, manifest
from wirewitness.pipeline import Pipeline
from wirewitness.qualified_checks import questions
from wirewitness.qualified_rtl import QualifiedRTL
from wirewitness.qualify import Qualification
from wirewitness.spec import load_project

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "src/wirewitness/examples/denied.json"
EDA = all(shutil.which(k) for k in ("yosys", "z3", "iverilog", "vvp"))


@unittest.skipUnless(shutil.which("yosys"), "needs Yosys")
class FiniteCuts(unittest.TestCase):
    def test_zero_delay_and_deduplication(self):
        for ages, d, b in [((0,), 0, 1), ((7, 0, 3), 7, 2), ((127, 31), 127, 5), ((0,), 512, 1)]:
            with self.subTest(ages=ages, d=d):
                rtl = QualifiedRTL(ages, d, 0, b)
                cuts = questions(rtl, rtl.rtl(), 90)
                self.assertEqual(sum(q.label.startswith("Clear or store") for q in cuts), int(d > 0))
                self.assertLessEqual(len(cuts), 8)
                if b == 5:
                    self.assertIn(729, [len(q.rows) for q in cuts])
                # Exercise the translation independently of the native checker.
                for q in cuts:
                    for row in q.rows:
                        wires = list(row)
                        for i, j in q.gates:
                            wires.append(not (wires[i] and wires[j]))
                        self.assertFalse(wires[q.root], (q.label, row))

    def test_structural_rejections(self):
        rtl = QualifiedRTL((2, 0), 5, 1, 3)
        body = rtl.rtl()
        for before, after in (
            ("present[1] ?", "present[0] ?"),
            (".q(history[3:0])", ".q({history[0],history[3:1]})"),
            ("always @(posedge clk)", "always @(negedge clk)"),
            ("output wire valid, known", "output wire extra, valid, known"),
        ):
            with self.subTest(change=after):
                bad = body.replace(before, after, 1)
                self.assertNotEqual(bad, body)
                with self.assertRaises(Error):
                    questions(rtl, bad, 90)

    @unittest.skipUnless(proof.executable(), "needs the native checker")
    def test_arbitrary_spare_code_on_clear(self):
        rtl = QualifiedRTL((1, 2), 5, 2, 1)
        body = rtl.rtl()
        good = questions(rtl, body, 90)
        self.assertEqual(len(good[-1].rows), 20)
        proof.check(good)
        for before, after in (
            ("if (clear) sticky <= 0;", "if (clear) sticky <= &from_4;"),
            ("valid && |from_4;", "(valid && |from_4) || (clear && &from_4);"),
        ):
            with self.subTest(change=after):
                self.assertEqual(body.count(before), 1)
                wrong = questions(rtl, body.replace(before, after), 90)
                with self.assertRaisesRegex(Error, "Rattle did not close"):
                    proof.check(wrong)

    @unittest.skipUnless(proof.executable(), "needs the native checker")
    def test_native_rejects_broken_equations(self):
        rtl = QualifiedRTL((1, 2), 5, 2, 3)
        body = rtl.rtl()
        proof.check(questions(rtl, body, 90))
        # All are legal circuits. Require native rejection after successful
        # elaboration and expansion, not just a mismatch of source digests.
        for before, after in (
            ("(tail << 1)", "(tail << 2)"),
            ("present[0] ?", "!present[0] ?"),
            ("if (clear) history <= 0", "if (clear) history <= '1"),
            ("phase == LAST", "phase != LAST"),
            ("|from_2", "from_2[0]"),
            ("else if (alarm) sticky", "else if (!alarm) sticky"),
        ):
            with self.subTest(change=after):
                bad = body.replace(before, after, 1)
                self.assertNotEqual(body, bad)
                wrong = questions(rtl, bad, 90)
                with self.assertRaisesRegex(Error, "Rattle did not close"):
                    proof.check(wrong)


@unittest.skipUnless(EDA, "needs Yosys, Z3 and Icarus")
class FixedPins(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = Project(*load_project(PROJECT))
        cls.source = Pipeline(cls.project, delay=5, history=2, erasures=1)

    def test_fixed_plan_and_binding(self):
        obj = Qualification(self.source, "b4", block=3)
        report = obj.report()
        self.assertEqual([p["age"] for p in report["pins"]], [1, 2])
        self.assertEqual(report["fixed_probe_cost"], 7)
        self.assertEqual(
            report["monitor"],
            {
                "trits": 4,
                "block": 3,
                "data_codes": 81,
                "data_bit_floor": 7,
                "data_bits": 7,
                "phase_bits": 3,
                "sticky_bits": 1,
                "state_bits": 11,
                "blocks": 2,
            },
        )
        with self.assertRaisesRegex(Error, "Unknown pipeline plan"):
            Qualification(self.source, "b400")
        for field in [obj.pins[0], obj.record, obj._hardware]:
            field["extra"] = "changed"
            with self.assertRaisesRegex(Error, "Changed qualification"):
                obj.files()
            del field["extra"]
        spec = obj.project.spec
        obj.project.spec = replace(spec, event="accept", clock="accept")
        with self.assertRaisesRegex(Error, "Project or RTL changed"):
            obj.files()
        obj.project.spec = spec
        obj.project.sources["denied.sv"] += "\n"
        with self.assertRaisesRegex(Error, "Project or RTL changed"):
            obj.validate()

    def test_one_lane_deadline(self):
        plan = Pipeline(self.project, delay=3)
        obj = Qualification(plan, "b0")
        report = obj.report()
        self.assertEqual(report["monitor"]["data_codes"], 1)
        self.assertEqual(report["monitor"]["data_bits"], 0)
        self.assertEqual(report["pins"][0]["age"], 3)
        obj.validate()
        self.assertEqual(obj.eda["yosys_step_checks"], 2)

    @unittest.skipUnless(proof.executable(), "needs the native checker")
    def test_cli_and_self_contained_replay(self):
        with tempfile.TemporaryDirectory() as wd:
            root = Path(wd)
            curve, out = root / "curve", root / "qualified"
            src = Pipeline(self.project, self.source.record)
            src.certify()
            src.save(curve)
            args = [ROOT / "ww", "qualify", PROJECT, "--json"]
            made = json.loads(
                execute(
                    [*args, "--from-allocation", curve, "--plan", "b4", "--block", "3", "-o", out],
                    timeout=300,
                )
            )
            self.assertEqual(made["proof"], "rattle")
            self.assertGreater(made["reporter_questions"], 0)
            self.assertEqual(json.loads(execute([*args, "--replay", out], timeout=300)), made)
            with (
                patch(
                    "wirewitness.pipeline.frontier", side_effect=AssertionError("unexpected search")
                ),
                patch(
                    "wirewitness.allocation.Allocation.replay",
                    side_effect=AssertionError("external allocation"),
                ),
            ):
                replay = Qualification.replay(self.project, out, eda=False)
                self.assertEqual(replay.report(), {**made, "eda": {}})
            # Rehash the changed payload exactly as a dishonest producer could.
            data = {k.name: k.read_bytes() for k in out.iterdir() if k.name != "manifest.json"}
            for key in (
                "monitor.sv",
                "step.ys",
                "step.sv",
                "replay_tb.sv",
                "closed.ww",
                "attached.sv",
            ):
                with self.subTest(change=key):
                    forged = {**data, key: data[key] + b"\n"}
                    (out / key).write_bytes(forged[key])
                    (out / "manifest.json").write_bytes(
                        canonical(manifest(self.project.binding, forged))
                    )
                    with self.assertRaisesRegex(Error, "Regenerated " + key):
                        Qualification.replay(self.project, out, eda=False)
                    (out / key).write_bytes(data[key])


if __name__ == "__main__":
    unittest.main()
