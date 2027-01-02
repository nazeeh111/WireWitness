"""Acceptance boundary for closed powers and dead out-of-range reads."""

import shutil
import unittest
from pathlib import Path

from wirewitness.common import Error
from wirewitness.engine import Project
from wirewitness.spec import load_project

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "integration/event_queue"


@unittest.skipUnless(shutil.which("yosys"), "requires Yosys")
class ClosedTests(unittest.TestCase):
    def test_original_and_selected_arms(self):
        cfg, files = load_project(HERE / "project.json")
        p = Project(cfg, files)
        self.assertEqual(len(p.window.graph.names), 15)
        arb = "soc_event_arbiter.sv"
        loop = files[arb]
        for before, after in (
            ("j - 2 ** (S - 1) < 0", "j - 2 ** (S - 1) < 1"),
            ("j - 2 ** (S - 1) < 0", "req_i[j]"),
            ("j - 2 ** (S - 1) < 0", "j - 2 ** (S - 1) < 32'sbx"),
            ("j - 2 ** (S - 1) < 0", "j - 2 ** (S - 1) < 0 || req_i[j]"),
        ):
            self.assertEqual(loop.count(before), 1)
            with self.subTest(after=after), self.assertRaisesRegex(Error, "out of bounds"):
                Project(cfg, {**files, arb: loop.replace(before, after)})

    def test_only_statically_bounded_literal_two(self):
        cfg = {"top": "top", "sources": ["top.sv"], "clock": "clk", "event": "o"}

        def load(expr):
            return Project(
                cfg,
                {
                    "top.sv": f"""module top(input wire clk, input wire signed [31:0] a, output wire o);
                wire signed [31:0] b = {expr};
                assign o = b[1];
            endmodule"""
                },
            )

        self.assertEqual(load("2 ** (2-1)").window.event, 1)
        for expr in (
            "2 ** a",
            "a ** (2-1)",
            "2 ** (1-2)",
            "2 ** (16+16)",
            "3 ** (2-1)",
            "2 ** (1'bx+1)",
        ):
            with self.subTest(expr=expr), self.assertRaisesRegex(Error, r"Unsupported cell \$pow"):
                load(expr)

    def test_live_spill_cannot_hide_behind_dead_warning(self):
        cfg, files = load_project(HERE / "project.json")
        arb = "soc_event_arbiter.sv"
        source = files[arb]
        for body in [
            "assign grant_o = gnt & {2{req_i[2]}};",
            "wire extra = g[0][-1]; assign grant_o = gnt;",
        ]:
            with self.subTest(body=body), self.assertRaisesRegex(Error, "out of bounds"):
                Project(cfg, {**files, arb: source.replace("assign grant_o    = gnt;", body)})

    def test_diagnostic_cannot_be_paid_by_an_unrelated_unknown(self):
        # Each source is intentionally on one physical line. A different
        # module, parameter variant or hidden init has the same warning site.
        top = "module top(input wire clk,input wire [1:0] d,output wire o,output wire spill); "
        for source in [
            "module dead(input wire a,output wire y); wire signed [31:0] n=1; "
            "assign y=((2 ** (n-1)) < 2) ? a : (a & 1'bx); endmodule "
            + top
            + "dead i(.a(d[0]),.y(o)); assign spill=d[-1]; endmodule",
            "module m #(parameter P=0)(input wire [1:0] a,output wire y); "
            "wire signed [31:0] n=1; if(P==0) assign y=(n<2) ? a[0] : (a[1] & 1'bx); "
            "else assign y=a[-1]; endmodule\n" + top + "m i(d,o); m #(.P(1)) j(d,spill); endmodule",
            top.replace("wire spill", "reg spill")
            + "wire signed [31:0] n=1; assign o=(n<2) ? d[0] : (d[1] & 1'bx); "
            "initial spill=d[-1]; always @(posedge clk) spill <= d[0]; endmodule",
        ]:
            cfg = {"top": "top", "sources": ["top.sv"], "clock": "clk", "event": "o"}
            with self.subTest(source=source), self.assertRaisesRegex(Error, "out of bounds"):
                Project(cfg, {"top.sv": source})

    def test_each_log_and_folded_bit_must_agree(self):
        from collections import Counter

        from wirewitness.discarded import compare_folded
        from wirewitness.rtl import _check_warnings

        line = "input0.sv:10: Warning: Range select out of bounds on signal x."
        expected = Counter([line])
        _check_warnings(line, expected)
        for log in ("", line + "\n" + line, line.replace(":10:", ":11:")):
            with self.subTest(log=log), self.assertRaises(Error):
                _check_warnings(log, expected)
        net = {"bits": ["1"]}
        design = {"modules": {"top": {"netnames": {"$n": net}}}}
        checks = {("top", "$n", 0): "1"}
        compare_folded(design, checks)
        for bits in ([], ["0"], ["x"], ["z"], [1], [None]):
            net["bits"] = bits
            with self.subTest(bits=bits), self.assertRaisesRegex(Error, "disagree"):
                compare_folded(design, checks)
