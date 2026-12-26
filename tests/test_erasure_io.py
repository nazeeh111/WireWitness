"""Round-trip signed pin labels, independent rearming and flagged startup losses."""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from wirewitness import proof
from wirewitness.capture import tap_bus, validate
from wirewitness.common import Error, execute, tool
from wirewitness.engine import Project
from wirewitness.pipeline import Pipeline
from wirewitness.scan import Scan
from wirewitness.spec import load_project, nets

ROOT = Path(__file__).resolve().parents[1]
RTL = """module stream(input clk,resetn,val,ready,flush,
    output pulse,output reg [-1:0] pipe);
assign pulse = val & ready;
always @(posedge clk)
    if (!resetn) pipe <= 2'b00;
    else pipe <= {pipe[0],pulse};
endmodule
"""
PROJECT = {
    "top": "stream",
    "sources": ["stream.sv"],
    "clock": "clk",
    "reset": {"signal": "resetn", "active": 0},
    "start": "reachable",
    "event": "val && ready",
    "assume": ["!flush || !val"],
    "observed": ["pulse"],
    "candidates": [{"name": "history", "cost": 1, "signals": ["pipe"]}],
}
BENCH = """module tb;
reg clk=0, resetn=0, val=0, ready=1, flush=0;
reg [1:0] present=0;
wire [-1:0] pipe;
wire [1:0] probe = {pipe[0],pipe[-1]};
wire pulse,valid,alarm,sticky;
ww_attached dut(clk,resetn,val,ready,flush,pulse,pipe,present,valid,alarm,sticky);
task tick;
    input x;
    input [1:0] flags;
    input due, expected;
    begin
        val=x; present=flags; #2;
        if (valid !== due || alarm !== expected) $fatal(1,"wrong alarm");
        clk=1; #2; clk=0; #1;
    end
endtask
initial begin
    $dumpfile("trace.vcd"); $dumpvars(0,tb);
    tick(0,0,0,0); resetn=1;
    tick(1,3,0,0); tick(0,1,0,0); tick(1,2,0,0); tick(0,3,0,0);
    tick(1,3,1,1); tick(1,3,1,0); tick(0,3,1,1);
    $finish;
end
endmodule
"""


def settings(data, pins):
    return {
        "clock": "tb.clk",
        "reset": "tb.resetn",
        "skip": 1,
        "map": tap_bus(data, "tb.probe", pins),
        "present": tap_bus(data, "tb.present", pins),
    }


def simulate(wd, folder):
    execute(
        [
            tool("iverilog"),
            "-g2012",
            "-s",
            "tb",
            "-o",
            "sim",
            "tb.sv",
            "stream.sv",
            folder / "b1-monitor.sv",
            folder / "b1-attached.sv",
        ],
        cwd=wd,
    )
    execute([tool("vvp"), "-n", "sim"], cwd=wd)
    return (wd / "trace.vcd").read_bytes()


def setup(wd):
    (wd / "stream.sv").write_text(RTL)
    (wd / "project.json").write_text(json.dumps(PROJECT))
    (wd / "tb.sv").write_text(BENCH)


class SignedPin(unittest.TestCase):
    def test_negative_selector_only_at_the_end_of_a_capture_label(self):
        def mapping(key):
            validate({"clock": "C", "reset": None, "skip": 0, "map": {key: "D"}})

        mapping("g[3].pipe[-1]")
        with self.assertRaises(Error):
            nets(["g[3].pipe[-1]"], "project")
        for key in ("g[-1].q", "x[--1]", "x[-0]", "x[-01]", "q[+1]", "x[-2:0]", "x[1][-2]"):
            with self.assertRaises(Error, msg=key):
                mapping(key)


@unittest.skipUnless(all(map(shutil.which, ("yosys", "z3", "iverilog", "vvp"))), "needs EDA tools")
class PackedCapture(unittest.TestCase):
    def test_reversed_ages_on_a_negative_output_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            wd = Path(tmp)
            setup(wd)
            p = Project(*load_project(wd / "project.json"))
            line = Pipeline(p, delay=2, history=2, erasures=1)
            (q,) = line.points
            self.assertEqual(q.tail.stats()["ages"], [2, 1])
            for k, v in line.hardware()[q.name].items():
                if k in ("monitor.sv", "attached.sv"):
                    (wd / f"b1-{k}").write_text(v)
            data = simulate(wd, wd)
            opts = settings(data, q.tail.pins)
            self.assertEqual(opts["map"], {"pipe[-1]": "tb.probe[0]", "pipe[0]": "tb.probe[1]"})
            s = Scan(p, data, opts, anchor="reset", target=0, pipeline=True)
            expected = s.report()
            self.assertEqual(expected["focus"]["verdict"], "ambiguous")
            self.assertEqual(expected["delivery"]["lost"], 1)
            self.assertEqual(expected["delivery"]["first_lost"], 0)
            self.assertIn("no fully lost event", s.delivery.loss_note((2, 2)))
            self.assertIn("sample 2 for event 0", s.delivery.loss_note((0, 2)))
            self.assertIn("no fully lost event", s.delivery.loss_note((0, len(s.times))))
            self.assertIn("Check the monitor reset", s.delivery.loss_note(None))
            # The LSB of this packed input is the negative-index tap. Its
            # payload decides launch zero only if both known and present.
            for bit, verdict in (
                ("1", "failure"),
                ("0", "clear"),
                ("x", "ambiguous"),
                ("z", "ambiguous"),
            ):
                trace = f"""$scope module tb $end
$var reg 1 C clk $end
$var reg 1 R resetn $end
$var wire 2 D probe [1:0] $end
$var wire 2 P present [1:0] $end
$upscope $end
$enddefinitions $end
#0 0C 0R b00 D b00 P
#5 1C
#10 0C 1R
#15 1C
#20 0C
#25 1C
#30 0C b0{bit} D b01 P
#35 1C
""".encode()
                partial = Scan(
                    p, trace, settings(trace, q.tail.pins), anchor="reset", target=0, pipeline=True
                )
                self.assertEqual(partial.report()["focus"]["verdict"], verdict)
                self.assertEqual(partial.delivery.status(0), "received")
            # Neither the settings object nor the public report owns the evidence.
            edited = s.report()
            opts["map"]["pipe[-1]"] = "tb.pulse"
            edited["signals"][0] = "bogus"
            edited["settings"]["present"]["pipe[-1]"] = "tb.probe[0]"
            edited["binding"]["sources"].clear()
            self.assertEqual(s.report(), expected)
            self.assertTrue(p.binding["sources"])
            wrong = settings(data, q.tail.pins)
            wrong["map"] = {"pipe[-2]": "tb.probe[0]"}
            del wrong["present"]
            with self.assertRaisesRegex(Error, "No retained signal"):
                Scan(p, data, wrong, anchor="reset", target=0, pipeline=True)

    @unittest.skipUnless(proof.executable(), "needs native checker")
    def test_checked_cli_packed_bus_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            wd = Path(tmp)
            setup(wd)

            def ww(*args):
                return execute(
                    [sys.executable, "-B", ROOT / "ww", *args, "--timeout", "420"], cwd=wd, timeout=900
                )

            ww(
                "allocate",
                "project.json",
                "--pipeline",
                "--history",
                "2",
                "--delay",
                "2",
                "--erasures",
                "1",
                "-o",
                "plans",
            )
            simulate(wd, wd / "plans")
            args = (
                "scan",
                "project.json",
                "trace.vcd",
                "--clock",
                "tb.clk",
                "--reset-net",
                "tb.resetn",
                "--skip",
                "1",
                "--anchor",
                "reset",
                "--from-allocation",
                "plans",
                "--plan",
                "b1",
                "--tap-bus",
                "tb.probe",
                "--present-bus",
                "tb.present",
                "--at",
                "0",
            )
            built = json.loads(ww(*args, "-o", "finding", "--json"))
            self.assertEqual(built["proof"], "rattle")
            self.assertEqual(built["focus"]["verdict"], "ambiguous")
            self.assertEqual(built["settings"]["map"]["pipe[-1]"], "tb.probe[0]")
            self.assertEqual(built, json.loads(ww(*args, "--replay", "finding", "--json")))
            self.assertIn("no fully lost event", ww(*args, "--replay", "finding"))
