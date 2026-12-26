"""Independent FIFO reference, real wrapper wiring and adversarial pipeline edits."""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wirewitness.common import Error, ProcessFailure, execute, tool
from wirewitness.engine import Project
from wirewitness.pipeline_rtl import PipelineRTL
from wirewitness.validation import simulate

ICARUS = shutil.which("iverilog") and shutil.which("vvp")
DUT = """module chain(input clk, rst_n, launch, output early, late);
    reg [30:0] path;
    always @(posedge clk) if (!rst_n) path <= 0; else path <= {path[29:0], launch};
    assign early = path[0];
    assign late = path[30];
endmodule
"""
LABEL = {0: "launch", 1: "early", 8: "path[7]", 31: "late"}


def step(job, text):
    (job / "monitor.sv").write_text(text)
    return execute([tool("yosys"), "-Q", "-s", "step.ys"], cwd=job)


@unittest.skipUnless(shutil.which("yosys"), "requires Yosys")
class PipelineHardware(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cfg = {
            "top": "chain",
            "sources": ["chain.sv"],
            "clock": "clk",
            "reset": {"signal": "rst_n", "active": 0},
            "start": "reachable",
            "event": "launch",
            "observed": list(LABEL.values()),
        }
        cls.project = Project(cfg, {"chain.sv": DUT})

    def monitor(self, age, delay, prior):
        w = self.project.window
        index = next(i for i, t in enumerate(w.all_taps) if t.label == LABEL[age])
        return PipelineRTL(w, index, age=age, delay=delay, prior=prior)

    def test_shape_and_binding(self):
        w = self.project.window
        for i, age, d, h in (
            (-1, 0, 0, 0),
            (len(w.all_taps), 0, 0, 0),
            (False, 0, 0, 0),
            (0, -1, 0, 0),
            (0, False, 0, 0),
            (0, 0, -1, 0),
            (0, 1, 0, 0),
            (0, 0, 513, 0),
            (0, 0, 0, 513),
            (0, 0, 0, True),
        ):
            with self.subTest(i=i, age=age, delay=d, prior=h), self.assertRaises(Error):
                PipelineRTL(w, i, age=age, delay=d, prior=h)
        for name, value in (("prior", 4), ("age", 0), ("delay", 5), ("chosen", (2,)), ("pins", [])):
            m = self.monitor(1, 4, 1)
            setattr(m, name, value)
            for method in (m.stats, m.rtl, m.miter, m.check_script, m.testbench):
                with self.subTest(name=name, method=method.__name__), self.assertRaises(Error):
                    method()
        other = Project(self.project.cfg, {"chain.sv": DUT + "\n"}, design=self.project.design)
        with self.assertRaisesRegex(Error, "Project or RTL"):
            self.monitor(1, 4, 1).files(other)
        empty = self.project.fresh()
        empty.window.all_taps.clear()
        with self.assertRaisesRegex(Error, "probe binding"):
            self.monitor(1, 4, 1).files(empty)
        with self.assertRaisesRegex(Error, "probe binding"):
            self.monitor(1, 4, 1).validate(empty, {}, 90)

    @unittest.skipUnless(ICARUS, "requires Icarus")
    def test_zero_fields_fill_and_maximum_delay(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            for age, d, h in ((0, 0, 0), (1, 1, 4), (1, 2, 0), (31, 127, 7), (0, 512, 512)):
                with self.subTest(age=age, delay=d, prior=h):
                    m = self.monitor(age, d, h)
                    text = m.rtl()
                    self.assertEqual(m.stats()["state_bits"], d - age + (d + h).bit_length() + 1)
                    self.assertEqual("reg [" in text, d + h > 0)
                    self.assertEqual("history" in text, d > age)
                    self.assertNotIn("[-1:0]", text)
                    (job / "step.sv").write_text(m.miter())
                    (job / "step.ys").write_text(m.check_script())
                    (job / "replay_tb.sv").write_text(m.testbench())
                    log = step(job, text)
                    self.assertEqual(log.count("SAT proof finished - no model found: SUCCESS!"), 2)
                    self.assertNotIn("Resizing cell port", log)
                    simulate(
                        job, "ww_replay", ["monitor.sv", "replay_tb.sv"], "WIREWITNESS STREAM PASS", 90
                    )

    def test_arbitrary_state_mutations(self):
        m = self.monitor(1, 4, 1)
        text = m.rtl()
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            (job / "step.sv").write_text(m.miter())
            (job / "step.ys").write_text(m.check_script())
            for old, new in (
                ("phase != LAST", "phase < LAST"),  # differs only on spare patterns
                ("phase == LAST", "phase >= LAST"),
                ("valid && history[2]", "valid && history[1]"),
                ("!clear && (phase", "(phase"),
                ("history <= 0", "history <= 1"),
                ("history[1:0]", "history[2:1]"),
                ("else history <=", "else if (valid) history <="),
                ("else if (alarm) sticky <= 1", "else sticky <= alarm"),
            ):
                with self.subTest(new=new), self.assertRaisesRegex(ProcessFailure, "proof did fail"):
                    self.assertEqual(text.count(old), 1)
                    step(job, text.replace(old, new))
            for bad_clock in ("negedge clk", "posedge clear", "posedge clk or posedge clear"):
                with (
                    self.subTest(edge=bad_clock),
                    self.assertRaisesRegex(ProcessFailure, "Assertion failed"),
                ):
                    step(job, text.replace("posedge clk", bad_clock, 1))

    @unittest.skipUnless(ICARUS, "requires Icarus")
    def test_preservation_rejects_an_emitter_error(self):
        # This mutation precedes fingerprinting. It must be detected on
        # the actual imported wrapper even though the file hashes agree.
        m = self.monitor(8, 127, 7)
        wrapper = m.files(self.project)["instrumented.sv"]
        self.assertEqual(wrapper.count(".clear(!rst_n)"), 1)
        wrong = wrapper.replace(".clear(!rst_n)", ".clear(rst_n)")
        with patch("wirewitness.stream_rtl.instrumented", return_value=wrong):
            files = m.files(self.project)
        with self.assertRaisesRegex(Error, "Missing inversion of active-low reset"):
            m.validate(self.project, files, 120)

    @unittest.skipUnless(ICARUS, "requires Icarus")
    def test_installed_net_and_port(self):
        p = self.project
        for age in (8, 31):
            m = self.monitor(age, 127, 7)
            self.assertEqual(m.pins, [{"net": LABEL[age], "index": 0, "oldest": 0}])
            files = m.files(p)
            if age == 31:
                # Use the exact filenames annotated by the joint allocation.
                for name in ("instrumented.sv", "attached.sv"):
                    files[name] = files[name].replace(" and monitor.sv.", " and b96-monitor.sv.")
            self.assertEqual("attached.sv" in files, age == 31)
            if age == 8:
                # A fresh reporter computes its own expected bytes.
                result = self.monitor(age, 127, 7).validate(p, files, 120)
            else:
                # The ordinary install should lower the large wrapper just once.
                with patch("wirewitness.stream_rtl.instrumented", side_effect=AssertionError):
                    result = m.validate(p, files, 120)
            self.assertEqual(result["yosys_step_checks"], 2)
            self.assertEqual(result["simulated_reset_edges"], 3)
            self.assertEqual(result["simulated_samples"], 3 * 134 + 127 - age + 9)
            self.assertEqual(
                result["dut_preservation"], {"state_bits": 31, "dut_output_bits": 2, "tap_bus_bits": 1}
            )
            if age == 31:
                self.assertEqual(result["attachment"]["pin_bits"], 1)
                self.assertEqual(m.stats()["data_bits"], 96)
                with tempfile.TemporaryDirectory() as tmp:
                    job = Path(tmp)
                    for name, src in {"chain.sv": DUT, "bench.sv": BENCH, **files}.items():
                        (job / name).write_text(src)
                    simulate(
                        job,
                        "verify",
                        ["chain.sv", "bench.sv", "monitor.sv", "attached.sv", "instrumented.sv"],
                        "PIPELINE PASS",
                        90,
                    )
        for name in ("step.ys", "step.sv", "monitor.sv", "instrumented.sv", "attached.sv"):
            with self.subTest(name=name), self.assertRaisesRegex(Error, "Changed pipeline export"):
                m.validate(p, {**files, name: ""}, 90)


# Deliberately compare against launches, without using the tap age or
# shift length. The standalone observer also sees an independent rearm.
BENCH = """module verify;
    reg clk = 0, rst_n, launch, rearm;
    wire early, late, ready, hit, seen;
    wire [4:0] a, b;
    chain reference(clk, rst_n, launch, early, late);
    ww_attached attached(clk, rst_n, launch, a[4], a[3], a[2], a[1], a[0]);
    ww_instrumented flat(clk, rst_n, launch, b[4], b[3], b[2], b[1], b[0]);
    ww_monitor standalone(clk, rearm, late, ready, hit, seen);
    integer i, epoch, start, different = 0;
    reg samples [0:639];
    reg v, h, s, vr, hr, sr;
    initial begin
        for (i = 0; i < 640; i = i+1) begin
            rst_n = i != 0 && i != 362;
            rearm = !rst_n || i == 148 || i == 499;
            launch = i % 5 == 3 || i % 9 == 1;
            samples[i] = launch;
            #1;
            v = rst_n && i >= epoch+134;
            h = v ? samples[i-127] : 0;
            vr = !rearm && i >= start+134;
            hr = vr ? samples[i-127] : 0;
            if (i > 0) begin
                if (a !== {early, late, v, h, s} || b !== a) $fatal(1, "Wiring at %0d", i);
                if ({ready, hit, seen} !== {vr, hr, sr}) $fatal(1, "Rearm at %0d", i);
                if (h && !hr) different = different + 1;
            end
            if (!rst_n) epoch = i+1;
            if (rearm) start = i+1;
            s = rst_n && (s || h);
            sr = !rearm && (sr || hr);
            clk = 1; #1; clk = 0;
        end
        if (!different) $fatal(1, "Expected a suppressed alarm");
        $display("PIPELINE PASS");
        $finish;
    end
endmodule
"""
