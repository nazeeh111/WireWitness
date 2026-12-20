"""A skipped pulse can invalidate the reachable-state assumption."""

import shutil
import tempfile
import unittest
from pathlib import Path

from wirewitness.capture import options, sample
from wirewitness.common import Error, execute, tool
from wirewitness.engine import Project
from wirewitness.scan import Scan, sample_words

TIME = 240
RTL = """module hold(input clk,rst,permit,output reg a,b);
    always @(posedge clk or posedge rst)
        if (rst) a <= 0; else if (permit) a <= 1;
    always @(posedge clk)
        if (rst) b <= 0; else if (permit) b <= 1;
endmodule"""
CFG = {
    "top": "hold",
    "clock": "clk",
    "reset": {"signal": "rst", "active": 1},
    "sources": ["hold.sv"],
    "start": "reachable",
    "observed": ["permit"],
    "event": "a ^ b",
}
TB = """module tb;
    reg clk=0, rst=0, permit=0;
    wire a,b;
    hold dut(.*);
    initial begin
        $dumpfile("mixed.vcd"); $dumpvars(0,tb);
        #1 rst=1; #1 clk=1; #1 clk=0;
        #1 rst=0; permit=1; #1 clk=1; #1 clk=0;
        #1 rst=1; #1 rst=0; permit=0;
        repeat (2) begin
            #1 $display("Before %0t %b %b %b",$time,a,b,a^b); clk=1; #1 clk=0;
        end
        #1 rst=1; #1 clk=1; #1 clk=0;
        #1 rst=0;
        #1 $display("Before %0t %b %b %b",$time,a,b,a^b); clk=1; #1 clk=0;
        $finish;
    end
endmodule"""
DUMP = b"""$var wire 1 c clk $end
$var wire 1 r rst $end
$var wire 1 p permit $end
$enddefinitions $end
#0 0c 1r 0p
#1 1c
#2 0c 1r
#3 0r 1p
#4 1c
#5 0c 0p
#6 1c
#7 0c
#8 1c
"""


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "needs Yosys and Z3")
class CaptureEntryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = Project(CFG, {"hold.sv": RTL}, seconds=TIME)

    def test_unknowns_and_coincident_pulses_survive_skips(self):
        w = self.p.window
        cfg = options(w.spec, reset="rst", skip=3)
        self.assertEqual(sample(w, DUMP, cfg).times, [8])
        for changes in (b"1r 0r", b"xr 0r", b"zr 0r", b"1r #4 0r"):
            with self.subTest(changes=changes):
                raw = DUMP.replace(b"#4 1c", b"#4 1c " + changes)
                with self.assertRaisesRegex(Error, "reset.*tick 4"):
                    sample(w, raw, cfg)
                with self.assertRaisesRegex(Error, "reset.*tick 4"):
                    sample_words(w, raw, cfg, "reachable")
        with self.assertRaisesRegex(Error, "reset.*tick 3"):
            sample_words(w, DUMP.replace(b"#3 0r", b"#3 0r 1r 0r"), {**cfg, "skip": 1}, "reset")

    def test_no_measured_reset_or_unrestricted_state_has_no_prefix_claim(self):
        raw = DUMP.replace(b"#4 1c", b"#4 1c 1r 0r")
        any_state = Project({**CFG, "start": "any"}, {"hold.sv": RTL}, seconds=TIME)
        cfg = options(any_state.spec, reset="rst", skip=3)
        self.assertEqual(sample(any_state.window, raw, cfg).times, [8])
        self.assertEqual(sample(self.p.window, raw, {**cfg, "reset": None}).times, [8])

    def test_active_low_recovery_and_unknown_first_reset(self):
        source = RTL.replace("posedge rst", "negedge rst").replace("if (rst)", "if (!rst)")
        p = Project(
            {**CFG, "reset": {"signal": "rst", "active": 0}}, {"hold.sv": source}, seconds=TIME
        )
        raw = DUMP.replace(b"1r", b"_r").replace(b"0r", b"1r").replace(b"_r", b"0r")
        cfg = options(p.spec, reset="rst", skip=1)
        self.assertEqual(sample_words(p.window, raw, cfg, "reset")[0], [4, 6, 8])
        unknown = raw.replace(b"0c 0r 0p", b"0c 0p").replace(b"#2 0c 0r", b"#2 0c")
        with self.assertRaisesRegex(Error, "reset.*tick 1"):
            sample_words(p.window, unknown, cfg, "reachable")
        bad = raw.replace(b"#5 0c", b"#5 0c 0r 1r")
        with self.assertRaisesRegex(Error, "reset.*tick 5"):
            sample_words(p.window, bad, {**cfg, "skip": 3}, "reachable")
        repaired = bad.replace(b"#6 1c", b"#5 0r #6 1c 1r")
        for anchor in ("reachable", "reset"):
            self.assertEqual(sample_words(p.window, repaired, {**cfg, "skip": 3}, anchor)[0], [8])

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "needs Icarus")
    def test_icarus_mismatch_persists_until_next_common_reset_edge(self):
        with tempfile.TemporaryDirectory() as folder:
            wd = Path(folder)
            (wd / "mixed.sv").write_text(RTL + "\n" + TB)
            execute([tool("iverilog"), "-g2012", "-o", "a.out", "mixed.sv"], cwd=wd, timeout=TIME)
            out = execute([tool("vvp"), "a.out"], cwd=wd, timeout=TIME)
            raw = (wd / "mixed.vcd").read_bytes()
        self.assertEqual(
            [line for line in out.splitlines() if line.startswith("Before")],
            ["Before 9 0 1 1", "Before 11 0 1 1", "Before 17 0 0 0"],
        )
        cfg = options(self.p.spec, "tb.dut", skip=5, reset="tb.dut.rst")
        for skip in (2, 3):
            with self.subTest(skip=skip):
                with self.assertRaisesRegex(Error, "reset.*tick 7"):
                    Scan(self.p, raw, {**cfg, "skip": skip}, timeout=TIME)
                with self.assertRaisesRegex(Error, "reset.*tick 7"):
                    sample(self.p.window, raw, {**cfg, "skip": skip})
        for anchor in ("reset", "reachable"):
            result = Scan(self.p, raw, cfg, anchor=anchor, target=0, timeout=TIME)
            self.assertEqual(result.times, [17])
            self.assertEqual(result.report()["focus"]["verdict"], "clear")
