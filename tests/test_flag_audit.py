"""Compare recorded reporter flags with independent completions and actual captures."""

import itertools
import json
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from wirewitness import flag_audit as audit
from wirewitness import proof
from wirewitness.capture import tap_bus
from wirewitness.common import Error, canonical, execute
from wirewitness.engine import Project, manifest
from wirewitness.pipeline import Pipeline
from wirewitness.qualify import Qualification
from wirewitness.scan import Scan
from wirewitness.spec import load_project

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "src/wirewitness/examples/denied.json"
TOOLS = proof.executable() and all(shutil.which(k) for k in ("yosys", "z3", "iverilog", "vvp"))


class Completions(unittest.TestCase):
    def test_every_arrival_pattern_through_three_lanes(self):
        def accepts(level, bit):
            return level not in "01" or int(level) == bit

        for views in itertools.product(itertools.product("01x", "01z"), repeat=3):
            options = 1
            for flag, data in views:
                options = audit.merge(options, flag, data)
            expect = 0
            for event in (0, 1):
                for present in itertools.product((0, 1), repeat=3):
                    if all(
                        accepts(f, m) and (not m or accepts(d, event))
                        for (f, d), m in zip(views, present, strict=True)
                    ):
                        expect |= (2 << event) if any(present) else 1
            self.assertEqual(options, expect, views)

    def test_every_legal_report_and_partial_bus(self):
        for events, prior in itertools.product(range(1, 16), range(4)):
            for levels in itertools.product("01x", repeat=4):
                seen = int("".join(levels).replace("x", "0"), 2)
                mask = int("".join("0" if v == "x" else "1" for v in levels), 2)
                forecast = after = 0
                for i, word in enumerate(["000", "100", "110", "111"]):
                    for held in range(2):
                        if events & (1 << i) and prior & (1 << held):
                            forecast |= 1 << (i * 2 + held)
                            if all(v == "x" or v == b for v, b in zip(levels, word + str(held))):
                                after |= 2 if held or word == "111" else 1
                self.assertEqual(audit.step(events, prior, mask, seen), (forecast, after))


def capture(rows):
    text = """$scope module top $end
$var wire 1 ! clk $end
$var wire 1 r reset $end
$var wire 1 a tap $end
$var wire 1 m present $end
$var wire 4 f flags [3:0] $end
$upscope $end
$enddefinitions $end
#0
0!
1r
#1
1!
"""
    for t, (bit, mark, flags) in enumerate(rows):
        text += f"#{t * 2 + 2}\n0!\n0r\n{bit}a\n{mark}m\nb{flags} f\n#{t * 2 + 3}\n1!\n"
    return text.encode()


@unittest.skipUnless(TOOLS, "requires native Rattle and the FPGA tools")
class Reports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = p = Project(*load_project(EXAMPLE))
        cls.q = q = Qualification(Pipeline(p, delay=0), "b0")
        q.certify()
        cls.cfg = {
            "clock": "top.clk",
            "skip": 1,
            "reset": "top.reset",
            "map": {"lost": "top.tap"},
            "present": {"lost": "top.present"},
        }
        cls.options = {"anchor": "reset", "qualification": q, "report_bus": "top.flags"}

    def build(self, rows):
        s = Scan(self.project, capture(rows), self.cfg, **self.options)
        s.certify()
        return s

    def test_unknown_inputs_partial_masks_and_prior_sticky(self):
        rows = [("x", "1", "11x0"), ("1", "0", "1000"), ("0", "1", "1101")]
        s = self.build(rows)
        self.assertEqual(s.report()["status"], "compatible")
        r = s.report()["flag_audit"]
        self.assertEqual(r["status"], "mismatch")
        self.assertEqual(
            r["first_mismatch"],
            {"sample": 2, "time": 7, "source": 2, "observed": "1101", "expected": ["1100"]},
        )
        self.assertEqual(s.audit.timeline(1), ("1000", "1000 1001"))
        self.assertEqual(self.build(rows[:2]).report()["flag_audit"]["status"], "compatible")
        # A wildcard presence could have been absent or delivered the captured
        # low. Neither choice admits an alarm. Its value alone cannot settle the event.
        wrong = self.build([("0", "z", "1110")])
        self.assertEqual(wrong.report()["focus"]["verdict"], "ambiguous")
        self.assertEqual(wrong.report()["flag_audit"]["first_mismatch"]["expected"], ["1000", "1100"])
        high = self.build([("1", "1", "1110"), ("z", "0", "1001")])
        self.assertEqual(high.report()["flag_audit"]["status"], "match")
        self.assertEqual(high.report()["flag_audit"]["exact"], 2)

    def test_reject_changed_matrix_answers(self):
        scan = self.build([("0", "x", "1xx0"), ("1", "1", "1110")])
        for p in scan.problems[-2:]:
            row = bytearray(p.rows[0])
            row[-1] ^= 1
            with self.assertRaisesRegex(Error, "Rattle did not close"):
                proof.check([replace(p, rows=(bytes(row), *p.rows[1:]))])

    def test_replay_and_output_binding(self):
        rows = [("x", "0", "1000"), ("x", "1", "1100")]
        scan = self.build(rows)
        with tempfile.TemporaryDirectory() as wd:
            path = Path(wd) / "audit"
            scan.save(path)
            replay = Scan.replay(self.project, capture(rows), self.cfg, path, **self.options)
            self.assertEqual(replay.report(), scan.report())
            with self.assertRaisesRegex(Error, "Project, inputs"):
                Scan.replay(
                    self.project,
                    capture(rows),
                    self.cfg,
                    path,
                    **{**self.options, "report_bus": "changed"},
                )
            data = {p.name: p.read_bytes() for p in path.iterdir() if p.name != "manifest.json"}
            forged = json.loads(data["report.json"])
            forged["flag_audit"]["status"] = "match"
            data["report.json"] = canonical(forged)
            (path / "report.json").write_bytes(data["report.json"])
            (path / "manifest.json").write_bytes(canonical(manifest(scan.binding, data)))
            with self.assertRaisesRegex(Error, "Regenerated report"):
                Scan.replay(self.project, capture(rows), self.cfg, path, **self.options)
        for options in (
            {"anchor": "reachable"},
            {"report_bus": "top.present"},
            {"report_bus": "top.tap"},
        ):
            with self.subTest(options=options), self.assertRaises(Error):
                Scan(self.project, capture(rows), self.cfg, **{**self.options, **options})

    def test_qualified_cli_on_real_three_lane_data(self):
        root = ROOT / "integration"
        source = root / "erasures/qualified/marked.vcd"
        with tempfile.TemporaryDirectory() as wd:
            path = Path(wd)
            shutil.copyfile(root / "filters/prim_filter.sv", path / "prim_filter.sv")
            config = shutil.copyfile(root / "erasures/deep/project.json", path / "project.json")
            p = Project(*load_project(config))
            q = Qualification(Pipeline(p, delay=127, history=7, erasures=2), "b127", delay_ram=True)
            q.certify(timeout=300)
            q.validate(timeout=420)
            q.save(path / "monitor")
            args = [
                ROOT / "ww",
                "scan",
                config,
                source,
                "--from-qualification",
                path / "monitor",
                "--tap-bus",
                "capture.probe",
                "--present-bus",
                "capture.present",
                "--report-bus",
                "capture.flags",
                "--clock",
                "capture.clk",
                "--reset-net",
                "capture.rst_n",
                "--skip",
                "1",
                "--anchor",
                "reset",
                "--at",
                "7",
                "--json",
            ]
            made = json.loads(execute([*args, "-o", path / "out"], timeout=420))
            self.assertEqual(made, json.loads(execute([*args, "--replay", path / "out"], timeout=420)))
            self.assertEqual(made["samples"], 900)
            report = made["flag_audit"]
            self.assertEqual((report["status"], report["exact"], report["partial"]), ("match", 900, 0))
            self.assertEqual(made["proof"], "rattle")
            self.assertEqual(len(tap_bus(source.read_bytes(), "capture.probe", q.pins)), 3)
            self.assertIn(b"reported_flags,possible_flags", (path / "out/timeline.csv").read_bytes())


if __name__ == "__main__":
    unittest.main()
