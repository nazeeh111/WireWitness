"""Compare recorded reporter flags with independent completions and actual captures."""

import csv
import itertools
import json
import shutil
import tempfile
import unittest
from collections import Counter
from dataclasses import replace
from pathlib import Path

from wirewitness import flag_audit as audit
from wirewitness import proof
from wirewitness.capture import tap_bus
from wirewitness.common import Budget, Error, canonical, execute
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
            {
                "sample": 2,
                "time": 7,
                "source": 2,
                "observed": "1101",
                "expected": ["1100"],
                "reports": {"start": 1, "needs_reset": False},
            },
        )
        anchored = self.build([("1", "0", "100x"), ("0", "1", "1101")])
        self.assertEqual(
            anchored.report()["flag_audit"]["first_mismatch"]["reports"],
            {"start": 0, "needs_reset": True},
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

    def test_shortest_conflict_against_independent_event_histories(self):
        # One physical pin at the deadline. Enumerate concrete emissions
        # independently of merge(), step(), and the backwards recurrence.
        alphabet = [
            ("0", "1", "110x", ("110",)),
            ("1", "1", "1110", ("111",)),
            ("1", "1", "1111", ("111",)),
            ("x", "0", "1000", ("100",)),
            ("x", "0", "1001", ("100",)),
            ("0", "0", "111x", ("100",)),
            ("1", "z", "1xx0", ("100", "111")),
            ("x", "1", "11xx", ("110", "111")),
            ("x", "x", "xxxx", ("100", "110", "111")),
        ]

        def possible(span, incoming):
            for events in itertools.product(*(row[3] for row in span)):
                for sticky in incoming:
                    for event, row in zip(events, span, strict=True):
                        word = event + sticky
                        if not all(m in ("x", b) for m, b in zip(row[2], word, strict=True)):
                            break
                        if event == "111":
                            sticky = "1"
                    else:
                        return True
            return False

        budget = Budget(90)
        tape = audit.Audit(self.q, "top.flags")
        kinds = set()
        for stream in itertools.product(alphabet, repeat=4):
            end = next((i for i in range(4) if not possible(stream[: i + 1], "0")), None)
            if end is None:
                continue
            start = next(
                (i for i in range(end, -1, -1) if not possible(stream[i : end + 1], "01")), None
            )
            kinds.add(start)
            tape.recorded.clear()
            tape.allowed.clear()
            for bit, mark, flags, _ in stream:
                tape.start(flags)
                tape.lane("lost", mark, bit)
            self.assertEqual(
                tape._suffix(end, set(), budget),
                {"start": start or 0, "needs_reset": start is None},
                stream,
            )
        self.assertEqual(kinds, {None, 0, 1, 2, 3})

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

    def test_single_flip_explanations_bind_the_original_input(self):
        # The prefix would accept flipping Sticky at t=1. The entire trace
        # excludes it because the third word also has Sticky low.
        rows = [("x", "1", "1110"), ("0", "1", "1100"), ("0", "1", "1100")]
        raw = capture(rows)
        opts = {**self.options, "single_flips": True}
        scan = Scan(self.project, raw, self.cfg, **opts)
        scan.certify()
        self.assertIn("single_flips", scan.binding)
        self.assertIn("qualification", scan.binding)
        self.assertIn("report_bus", scan.binding)
        audit_result = scan.report()["flag_audit"]
        self.assertEqual(audit_result["first_mismatch"]["sample"], 1)
        self.assertEqual(
            audit_result["single_flips"],
            {
                "status": "checked",
                "count": 1,
                "counts": {"report": 1, "present": 0, "probe": 0},
                "examples": [
                    {
                        "sample": 0,
                        "time": 3,
                        "field": "report",
                        "bit": 1,
                        "name": "alarm",
                        "before": 1,
                        "after": 0,
                        "source": 0,
                        "report": 0,
                    }
                ],
            },
        )
        self.assertEqual(scan.audit.flips.masks["report"], [2, 0, 0])
        self.assertEqual(scan.report()["counts"], self.build(rows).report()["counts"])
        for matrix in scan.problems[-2:]:
            row = bytearray(matrix.rows[0])
            row[-1] ^= 1
            with self.assertRaisesRegex(Error, "Rattle did not close"):
                proof.check([replace(matrix, rows=(bytes(row), *matrix.rows[1:]))])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "changes"
            scan.save(path)
            replay = Scan.replay(self.project, raw, self.cfg, path, **opts)
            self.assertEqual(replay.report(), scan.report())
            with self.assertRaisesRegex(Error, "Project, inputs"):
                Scan.replay(self.project, raw, self.cfg, path, **self.options)
            files = {p.name: p.read_bytes() for p in path.iterdir() if p.name != "manifest.json"}
            old = files["timeline.csv"]
            files["timeline.csv"] = old.replace(b",0x2,0x0,0x0\n", b",0x0,0x0,0x0\n", 1)
            self.assertNotEqual(old, files["timeline.csv"])
            (path / "timeline.csv").write_bytes(files["timeline.csv"])
            (path / "manifest.json").write_bytes(canonical(manifest(scan.binding, files)))
            with self.assertRaisesRegex(Error, "Regenerated timeline"):
                Scan.replay(self.project, raw, self.cfg, path, **opts)
        with self.assertRaisesRegex(Error, "--single-flips"):
            Scan(self.project, raw, self.cfg, **{**opts, "report_bus": None})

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
                "14",
                "--json",
            ]
            made = json.loads(execute([*args, "-o", path / "out"], timeout=420))
            self.assertEqual(made, json.loads(execute([*args, "--replay", path / "out"], timeout=420)))
            self.assertEqual(made["samples"], 900)
            report = made["flag_audit"]
            self.assertEqual((report["status"], report["exact"], report["partial"]), ("match", 900, 0))
            self.assertEqual(made["proof"], "rattle")
            self.assertEqual(len(tap_bus(source.read_bytes(), "capture.probe", q.pins)), 3)
            with (path / "out/timeline.csv").open() as f:
                entries = list(csv.DictReader(f))
            self.assertEqual(
                Counter(r["reported_flags"][:3] for r in entries),
                {"000": 134, "100": 99, "110": 348, "111": 319},
            )
            self.assertTrue(all(r["reported_flags"] == r["possible_flags"] for r in entries))
            # At the transition level, fix each recorded event and the sticky
            # value reconstructed from prior alarms. Try every one-bit error.
            held = 0
            for r in entries:
                word = int(r["reported_flags"], 2)
                event = ["000", "100", "110", "111"].index(r["reported_flags"][:3])
                self.assertEqual(word & 1, held)
                for bit in range(4):
                    _, after = audit.step(1 << event, 1 << held, 15, word ^ (1 << bit))
                    self.assertEqual(after, 0)
                held |= int(event == 3)

            # Change just Known for one interval immediately before a real edge.
            # A bad report cannot turn an unobserved launch into a known clear.
            bad = path / "changed.vcd"
            old, new = b"#17049\nb1001 %\n", b"#17049\nb1101 %\n"
            data = source.read_bytes()
            self.assertEqual(data.count(old), 1)
            bad.write_bytes(data.replace(old, new))
            args[3] = bad
            mismatch = json.loads(execute([*args, "-o", path / "changed"], timeout=420))
            self.assertEqual(mismatch["focus"]["verdict"], "ambiguous")
            self.assertEqual(mismatch["focus"], made["focus"])
            self.assertEqual(mismatch["counts"], made["counts"])
            self.assertEqual(mismatch["flag_audit"]["status"], "mismatch")
            self.assertEqual(
                mismatch["flag_audit"]["first_mismatch"],
                {
                    "sample": 141,
                    "time": 17050,
                    "source": 14,
                    "observed": "1101",
                    "expected": ["1001"],
                    "reports": {"start": 141, "needs_reset": False},
                },
            )

            trials = [*args, "--single-flips"]
            result = json.loads(execute([*trials, "-o", path / "hypotheses"], timeout=420))
            self.assertEqual(
                result, json.loads(execute([*trials, "--replay", path / "hypotheses"], timeout=420))
            )
            text = execute(
                [*(v for v in trials if v != "--json"), "--replay", path / "hypotheses"], timeout=420
            )
            self.assertIn("Extra probe · after report 141", text)
            self.assertEqual(text.count("Installed lane"), 3)
            self.assertEqual(result["focus"], mismatch["focus"])
            self.assertEqual(result["counts"], mismatch["counts"])
            self.assertEqual(
                result["flag_audit"]["first_mismatch"], mismatch["flag_audit"]["first_mismatch"]
            )
            flips = result["flag_audit"]["single_flips"]
            self.assertEqual(flips["count"], 3)
            self.assertEqual(
                [
                    (p["field"], p["bit"], p["sample"], p["source"], p["report"])
                    for p in flips["examples"]
                ],
                [
                    ("present", 2, 45, 14, 141),
                    ("report", 2, 141, 14, 141),
                    ("present", 1, 141, 14, 141),
                ],
            )
            with (path / "hypotheses/timeline.csv").open() as f:
                words = [
                    (r["flip_report"], r["flip_present"], r["flip_probe"]) for r in csv.DictReader(f)
                ]
            self.assertEqual(
                {k: r for k, r in enumerate(words) if any(int(x, 16) for x in r)},
                {45: ("0x0", "0x4", "0x0"), 141: ("0x4", "0x2", "0x0")},
            )
            self.assertEqual(bad.read_bytes(), data.replace(old, new))
            # One wrong payload, then disagreement at another tap. Check
            # reset padding, skipped launches, a due row and the pending tail.
            for before, after, first, launches in (
                (b"#16626\nb101 #", b"#16626\nb111 #", 0, [(0, 1, None, None)]),
                (b"#16626\nb101 #", b"#16626\nb100 #", 31, [(0, 0, 0, None)]),
                (b"#16647\nb100 #", b"#16647\nb101 #", 38, [(7, 0, 7, 134)]),
                (
                    b"#18954\nb1111 %\nb110 #",
                    b"#18954\nb1111 %\nb111 #",
                    807,
                    [(776, 0, 776, None), (807, 2, 776, None)],
                ),
            ):
                self.assertEqual(data.count(before), 1)
                raw = data.replace(before, after)
                scan = Scan(
                    p,
                    raw,
                    made["settings"],
                    qualification=q,
                    single_flips=True,
                    report_bus="capture.flags",
                    anchor="reset",
                    timeout=300,
                )
                scan.certify(timeout=300)
                result = scan.report()
                self.assertEqual(result["status"], "inconsistent")
                self.assertEqual(result["first_conflict"], first)
                issue = result["flag_audit"]
                self.assertEqual(issue["status"], "inconsistent_inputs")
                self.assertNotIn("first_mismatch", issue)
                self.assertEqual(issue["single_flips"]["count"], 2 * len(launches))
                self.assertEqual(
                    [
                        (x["sample"], x["bit"], x["source"], x["report"], x["field"])
                        for x in issue["single_flips"]["examples"]
                    ],
                    [(*site, kind) for site in launches for kind in ("present", "probe")],
                )
                self.assertTrue(all(not scan.audit.timeline(j)[1] for j in range(900)))
            self.assertEqual(source.read_bytes(), data)


if __name__ == "__main__":
    unittest.main()
