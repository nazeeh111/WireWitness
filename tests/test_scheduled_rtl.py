"""Exercise sparse, sticky-dependent rules, including off-schedule register patterns."""

import shutil
import tempfile
import unittest
from pathlib import Path

from wirewitness.common import Error, ProcessFailure, execute, tool
from wirewitness.engine import Project
from wirewitness.scheduled_rtl import ScheduledRTL
from wirewitness.validation import simulate

ICARUS = bool(shutil.which("iverilog") and shutil.which("vvp"))
YOSYS = bool(shutil.which("yosys"))

# The first decision is suppressed during warm-up. Its data write must stand.
# Phase two gives different answers on the same word depending on prior sticky.
ROWS = (
    (0, 0, 0, 0, 1, 1),
    (1, 0, 1, 2, 0, 2),
    (2, 0, 2, 1, 1, 2),
    (2, 1, 2, 1, 0, 1),
    (3, 1, 2, 1, 1, 0),
    (4, 1, 0, 0, 0, 2),
    (4, 1, 2, 3, 1, 1),
)


class Fixture(ScheduledRTL):
    def __init__(self, states=3, start=2, period=3, pins=2, rules=ROWS):
        self.states, self.transient, self.period = states, start, period
        self.delay = min(start, 1)
        self.prior = min(start - self.delay, 1)
        self.fill = self.delay + self.prior
        self.rules = rules
        self.pins = [{"index": i, "net": f"x{i}", "oldest": 0} for i in range(pins)]
        self.width = max(1, pins)
        self.bound = True

    def check_binding(self):
        if not self.bound:
            raise Error("Stale schedule")


def check(job, rtl):
    (job / "monitor.sv").write_text(rtl)
    return execute([tool("yosys"), "-Q", "-s", "step.ys"], cwd=job, timeout=90)


class ScheduledHardware(unittest.TestCase):
    def test_shape_and_binding(self):
        for attr, bad in (
            ("states", 0),
            ("period", 0),
            ("period", 255),
            ("transient", 1),
            ("width", 1),
            ("rules", ROWS + ROWS),
            ("rules", ((5, 0, 0, 0, 0, 1),)),
            ("rules", ((0, 0, 0, 0, 0, 3),)),
        ):
            m = Fixture()
            setattr(m, attr, bad)
            with self.subTest(attr=attr), self.assertRaises(Error):
                m.rtl()
        with self.assertRaises(Error):
            Fixture(1, 0, 1, 0, ((0, 0, 0, 1, 0, 0),)).rtl()
        m = Fixture()
        m.bound = False
        for fn in (m.rtl, m.miter, m.check_script, m.testbench):
            with self.subTest(method=fn.__name__), self.assertRaisesRegex(Error, "Stale schedule"):
                fn()

    @unittest.skipUnless(ICARUS and YOSYS, "requires Yosys and Icarus")
    def test_boundaries_and_zero_width(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            for m in (
                Fixture(1, 0, 1, 0, ((0, 0, 0, 0, 1, 0),)),
                Fixture(1, 0, 2, 1, ((1, 0, 0, 1, 1, 0),)),
                Fixture(2, 0, 1, 1, ((0, 0, 0, 1, 0, 1), (0, 0, 1, 0, 1, 0))),
                Fixture(1, 0, 256, 0, ((0, 0, 0, 0, 1, 0),)),
                Fixture(64, 255, 1, 8, ((0, 0, 0, 255, 0, 63), (255, 1, 63, 0, 1, 0))),
                Fixture(),
            ):
                with self.subTest(k=m.states, start=m.transient, period=m.period):
                    rtl = m.rtl()
                    self.assertEqual("ww_memory" in rtl, m.states > 1)
                    self.assertEqual("phase <=" in rtl, m.transient + m.period > 1)
                    self.assertNotIn("[-1:0]", rtl)
                    (job / "step.sv").write_text(m.miter())
                    (job / "step.ys").write_text(m.check_script())
                    (job / "replay_tb.sv").write_text(m.testbench())
                    log = check(job, rtl)
                    self.assertEqual(log.count("SAT proof finished - no model found: SUCCESS!"), 2)
                    self.assertNotIn("Resizing cell port", log)
                    simulate(
                        job, "ww_replay", ["monitor.sv", "replay_tb.sv"], "WIREWITNESS STREAM PASS", 90
                    )

    @unittest.skipUnless(YOSYS, "requires Yosys")
    def test_unreachable_states_feedback_and_clock(self):
        m = Fixture()
        text = m.rtl()
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            (job / "step.sv").write_text(m.miter())
            (job / "step.ys").write_text(m.check_script())
            for old, new in (
                ("else phase <= 0;", "else phase <= 1;"),  # spare phase
                ("phase <= 3'd2;", "phase <= 3'd0;"),  # wrong wrap
                ("phase >= 3'd2", "phase >= 3'd1"),
                ("phase <= 3'd4", "phase <= 3'd5"),
                ("phase, sticky, ww_memory", "phase, 1'b0, ww_memory"),
                ("sticky <= sticky || alarm", "sticky <= alarm"),
                ("ww_memory <= row", "if (valid) ww_memory <= row"),
                ("8'h0: row = 3'd3;", "8'h0: row = 3'd2;"),  # masked decision
                ("default: row = 0;", "8'h4c: row = 3'd1; default: row = 0;"),  # spare code
                ("default: row = 0;", "default: row = 3'bxxx;"),
                ("assign valid = !clear && ", "assign valid = "),
            ):
                with self.subTest(mutation=new):
                    self.assertEqual(text.count(old), 1)
                    with self.assertRaisesRegex(ProcessFailure, "proof did fail"):
                        check(job, text.replace(old, new))
            for old, new in (
                ("posedge clk", "negedge clk"),
                ("posedge clk", "posedge clear"),
                ("reg [2:0] phase;", "reg [2:0] phase = 0;"),
            ):
                with (
                    self.subTest(mutation=new),
                    self.assertRaisesRegex(ProcessFailure, "Assertion failed"),
                ):
                    check(job, text.replace(old, new))

    @unittest.skipUnless(ICARUS and YOSYS, "requires Yosys and Icarus")
    def test_unobserved_active_low_attachment(self):
        cfg = {
            "top": "sample",
            "sources": ["sample.sv"],
            "clock": "clk",
            "reset": {"signal": "rst_n", "active": 0},
            "event": "q",
            "observed": [],
        }
        rtl = """module sample(input clk, rst_n, output reg q);
            always @(posedge clk) if (!rst_n) q <= 0;
        endmodule"""
        project = Project(cfg, {"sample.sv": rtl})
        m = Fixture(1, 0, 1, 0, ((0, 0, 0, 0, 0, 0),))
        m._origin = project.origin
        m.chosen = ()
        files = m.files(project)
        result = m.validate(project, files, 90)
        self.assertEqual(result["attachment"]["pin_bits"], 0)
        self.assertEqual(result["yosys_step_checks"], 2)
        self.assertEqual((result["simulated_samples"], result["simulated_rules"]), (3, 1))
        self.assertIn("dut_preservation", result)
        files["step.ys"] = ""
        with self.assertRaisesRegex(Error, "reference checks"):
            m.validate(project, files, 90)
