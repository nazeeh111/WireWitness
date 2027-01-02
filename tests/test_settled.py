"""Second observations on the same clock edge of the same execution."""

import io
import json
import runpy
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from itertools import product
from pathlib import Path

from wirewitness import proof, replay
from wirewitness.capture import options, sample
from wirewitness.cli import main
from wirewitness.common import Error
from wirewitness.diagnosis import Diagnosis
from wirewitness.engine import Project
from wirewitness.explanation import Explanation, loss_groups
from wirewitness.logic import bit
from wirewitness.priority import IncidentFrontier
from wirewitness.recorded import RecordedResolution
from wirewitness.spec import load_project

ROOT = Path(__file__).resolve().parents[1]
FETCH = ROOT / "benchmarks/explanations/fetch"
PINS = ("beat", "upper2", "low6")
AVAILABLE = [f"{k}=bench.scope.{k}" for k in PINS]
HELD = {"post": ["complete@1"], "hold": ["beat"]}
EDA = all(shutil.which(tool) for tool in ("yosys", "z3", "iverilog", "vvp"))
PAIR = proof.executable() and replay.executable(proof.executable())


@unittest.skipUnless(EDA, "needs the EDA suite")
class PostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.path = Path(cls.tmp.name) / "fetch"
        stage = runpy.run_path(str(FETCH / "stage.py"))["stage"]
        cls.raw, rows, sha = stage(ROOT, cls.path)
        if (
            cls.raw != (FETCH / "fetch.vcd").read_bytes()
            or len(rows) != 4096
            or sha != "63f36c186f393ea9d9565747a8906e2b7a640c150335bcd90d3e3161bb3253f2"
        ):
            raise ValueError("Changed input")
        cls.p = Project(*load_project(cls.path / "project.json"), seconds=300)
        cls.options = options(cls.p.spec, "bench.scope", skip=1, reset="bench.scope.rst")

    def test_post_is_a_separate_observation(self):
        fetched = self.raw
        original = sample(self.p.fresh().window, fetched, self.options)
        self.assertEqual([int(f.value) for f in original.facts], [0, 0, 0, 1])
        self.assertFalse(original.supplement())
        q = self.options | HELD
        # Repeated times form one post sample. Neither textual order nor
        # the levels at the next timestamp change the two observations.
        for data in (fetched, fetched.replace(b'1#\n1"', b'1"\n#25000\n1#')):
            observed = sample(self.p.fresh().window, data, q)
            before, after = observed.facts[1:3]
            self.assertEqual((before.cycle, before.value, before.post), (1, False, False))
            self.assertEqual((after.cycle, after.value, after.post), (1, True, True))
            self.assertEqual(after.report()["phase"], "post")
            self.assertEqual(loss_groups(observed.facts, "edge"), [1, 2, 2, 3, 4])
            self.assertEqual(loss_groups(observed.facts, "wire"), [1] * 5)
            self.assertEqual(loss_groups(observed.facts, "bit"), list(range(1, 6)))
            self.assertEqual(
                observed.supplement()["post_samples"],
                [{"signal": "complete", "cycle": 1, "time": 25000, "value": 1}],
            )

    def test_post_level_unknown_or_conflicting_is_never_chosen(self):
        for level in (b"x#", b"z#", b"0#\n#25000\n1#"):
            data = self.raw.replace(b"#25000\n1#", b"#25000\n" + level)
            x = sample(self.p.fresh().window, data, self.options | HELD)
            self.assertEqual((x.unknown, len(x.facts)), (1, 4))
            self.assertIsNone(x.supplement()["post_samples"][0]["value"])
            self.assertEqual(x.facts, sample(self.p.fresh().window, data, self.options).facts)

    def test_fail_closed_on_invalid_inputs(self):
        for add in (
            {"post": "complete@1"},
            {"post": []},
            {"post": ["beat@1"]},
            {"post": ["complete@4"]},
            {"post": ["complete@1", "complete@01"]},
            {"post": ["complete", "complete@2"]},
            {"post": ["complete@-1"]},
            {"hold": ["beat"]},
            HELD | {"hold": ["beat", "beat[0]"]},
            HELD | {"hold": ["complete"]},
            HELD | {"hold": ["rst"]},
            HELD | {"hold": ["clk"]},
        ):
            with self.subTest(add=add), self.assertRaises(Error):
                sample(self.p.fresh().window, self.raw, self.options | add)
        crest = self.raw.replace(b"#25000\n", b"#25000\n1%\n0%\n")
        with self.assertRaisesRegex(Error, "Reset changed"):
            sample(self.p.fresh().window, crest, self.options | HELD)
        # The hold might be unobserved in the primary recording. Check the
        # extra mapped inputs as well, without giving their values to search.
        pulse = self.raw.replace(b"#25000\n", b"#25000\n0!\n1!\n")
        with self.assertRaisesRegex(Error, "contradicts --hold"):
            RecordedResolution(self.p, pulse, self.options | HELD, AVAILABLE)

    def test_next_pre_and_post_inputs_are_independent(self):
        p = self.p.fresh()
        s = self.options | {"post": ["complete@1"]}
        cap = sample(p.window, self.raw, s)
        c = p.window.circuit
        self.assertIn("post:1:beat", c.graph.names.values())
        # Drive 0xa9c acknowledges earlier. Beat is low before edges 1
        # and 2, but rising just after edge 1 mimics this panel. Without
        # an explicit hold neither pre value controls the post sample.
        for drive, post in product((0x39C, 0xA9C), (0, 1)):
            values = dict.fromkeys(c.graph.names.values(), False)
            for t in range(4):
                for j, pin in enumerate(PINS):
                    values[f"in:{t}:{pin}"] = bool(drive & 1 << (11 - 3 * t - j))
            values["post:1:beat"] = bool(post)
            v = c.graph.evaluate(values)
            self.assertEqual(all(bit(v, f.literal()) for f in cap.facts), bool(post))
            self.assertEqual(bit(v, p.window.event), drive == 0x39C)
        unheld = RecordedResolution(self.p, self.raw, s, AVAILABLE[1:])
        held = RecordedResolution(self.p, self.raw, self.options | HELD, AVAILABLE[1:])
        self.assertEqual((unheld.worst, unheld.whole.status), (None, "ambiguous"))
        self.assertEqual((held.fixed, held.worst, held.whole.status), (2, 2, "failure"))
        self.assertNotIn("post:1:beat", held.w.graph.names.values())

    def test_same_post_inputs_are_shared_but_adjacent_samples_are_free(self):
        p = Project(
            {
                "top": "both",
                "sources": ["b.sv"],
                "clock": "clk",
                "history": 1,
                "observed": ["x", "nx"],
                "event": "x",
            },
            {"b.sv": "module both(input clk, x, output nx); assign nx=~x; endmodule"},
        )
        data = b"""$var wire 1 c clk $end
$var wire 1 x x $end
$var wire 1 n nx $end
$enddefinitions $end
#0
0c
0x
1n
#5
1c
1x
0n
#10
0c
0x
1n
#15
1c
"""
        opts = options(p.spec) | {"post": ["x@0", "nx@0"]}
        result = Diagnosis(p, data, opts)
        self.assertEqual(result.status, "clear")
        self.assertEqual(
            result.report()["samples"]["clear"]["post"][0]["signals"], {"x": "1", "nx": "0"}
        )
        # Both post observations use one shared vector. A free input
        # independently chosen for each expression could accept x == ~x.
        impossible = data.replace(b"1x\n0n", b"1x\n1n")
        self.assertEqual(Diagnosis(p, impossible, opts).status, "inconsistent")
        with self.assertRaisesRegex(Error, "contradicts --hold"):
            Diagnosis(p, data, opts | {"hold": ["x"]})

    def test_frontier_prices_before_and_after(self):
        for extra, fixed, worst, here in [
            ({}, 6, 4, 3),
            ({"post": ["complete@1"]}, 4, 3, 3),
            (HELD, 2, 2, 2),
        ]:
            with self.subTest(extra=extra):
                result = IncidentFrontier(self.p, self.raw, self.options | extra, AVAILABLE)
                r = result.report()
                self.assertEqual((result.fixed, result.worst), (fixed, worst))
                self.assertEqual([(p["worst"], p["spent"]) for p in r["frontier"]], [(worst, here)])
                self.assertEqual(r["status"], "failure")
                self.assertEqual(r["known_bits"], 4 + int(bool(extra)))
                self.assertTrue(result.files()["compatible.vcd"])
                if extra == HELD:
                    self.assertEqual(r["post_contract"]["held_inputs"], ["beat"])
                    self.assertEqual(r["path"], [[5, 1], [10, 0]])

    def test_compatible_waveforms_retain_both_phases(self):
        for extra in (HELD, {"post": ["complete@1"]}):
            q = Diagnosis(self.p, self.raw, self.options | extra)
            self.assertEqual(q.status, "ambiguous")
            wave = q.files()["compatible.vcd"]
            for side in ("bad", "clear"):
                s = options(self.p.spec, "WireWitness.sample_" + side, "WireWitness.clk")
                cap = sample(self.p.fresh().window, wave, s | extra)
                self.assertEqual(
                    [f.report() for f in cap.facts], [f.report() for f in q.capture.facts]
                )
                self.assertEqual(q.traces["samples"][side]["post"][0]["signals"]["beat"], "1")

    def test_measured_bit_minimum_includes_the_post_sample(self):
        q = (
            self.options
            | {"post": ["complete"], "hold": ["beat"]}
            | {"map": {k: "bench.scope." + k for k in ("complete", "upper2", "low6")}}
        )
        e = Explanation(self.p, self.raw, q)
        r = e.report()
        self.assertEqual((r["size"], r["status"], r["known_bits"]), (4, "failure", 16))
        self.assertEqual(
            {(f["signal"], f["cycle"], f.get("phase", "pre")) for f in r["reason"]},
            {
                ("complete", 1, "post"),
                ("complete", 3, "pre"),
                ("upper2", 1, "pre"),
                ("low6", 3, "pre"),
            },
        )
        self.assertTrue(e.files()["opponents.vcd"])

    @unittest.skipUnless(PAIR, "requires native Rattle checks")
    def test_cli_only_two_auxiliary_channels_and_changed_timing(self):
        out = Path(self.tmp.name) / "policy"
        args = [
            "resolve",
            str(self.path / "project.json"),
            str(self.path / "fetch.vcd"),
            "--scope",
            "bench.scope",
            "--skip",
            "1",
            "--reset-net",
            "bench.scope.rst",
            "--available",
            AVAILABLE[1],
            "--available",
            AVAILABLE[2],
            "--json",
            "--frontier",
            "--post",
            "complete@1",
        ]

        def command(extra, expect=0):
            stdout, stderr = io.StringIO(), io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                got = main(args + extra)
            if expect:
                self.assertTrue(got)
                self.assertNotIn('"proof": "rattle"', stdout.getvalue())
                return stderr.getvalue()
            self.assertEqual(got, 0, stderr.getvalue())
            return json.loads(stdout.getvalue())

        r = command(["--hold", "beat", "-o", str(out)])
        self.assertEqual(
            (r["proof"], r["fixed_cost"], r["worst_cost"], r["spent"]), ("rattle", 2, 2, 2)
        )
        self.assertEqual(command(["--replay", str(out), "--hold", "beat"]), r)
        self.assertTrue(command(["--replay", str(out)], expect=1))
