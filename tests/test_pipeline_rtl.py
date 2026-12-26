"""Independent FIFO reference, real wrapper wiring and adversarial pipeline edits."""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wirewitness.common import Error, ProcessFailure, execute, tool
from wirewitness.engine import Project
from wirewitness.pipeline_rtl import ErasureRTL, PipelineRTL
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

    def redundant(self, ages, delay, prior=0):
        w = self.project.window
        index = {t.label: i for i, t in enumerate(w.all_taps)}
        indices = tuple(index[LABEL[a]] for a in ages)
        return ErasureRTL(w, indices, ages=ages, delay=delay, prior=prior)

    def test_erasure_shape_and_binding(self):
        w = self.project.window
        for indices, ages in (
            ((), ()),
            ((0,), (0,)),
            ((0, 1), (0,)),
            ((0,), (0, 1)),
            ([0, 1], (0, 1)),
            ((0, 1), [0, 1]),
            ((0, 0), (0, 1)),
            ((0, True), (0, 1)),
            ((0, -1), (0, 1)),
            ((len(w.all_taps), 1), (0, 1)),
            ((0, 1), (0, True)),
            ((0, 1), (0, 32)),
            ((0, 1), (1, 1)),
            ((0, 1), (1, 0)),
        ):
            with self.subTest(indices=indices, ages=ages), self.assertRaises(Error):
                ErasureRTL(w, indices, ages=ages, delay=31, prior=7)
        m = self.redundant((0, 1, 8, 31), 127, 7)
        self.assertEqual(m.stats()["ages"], [1, 31, 0, 8])
        self.assertEqual(m.stats()["erasures"], 3)
        self.assertEqual(m.stats()["state_bits"], 127 + 8 + 1)
        for name, value in (
            ("ages", (0, 1, 7, 31)),
            ("chosen", m.chosen[::-1]),
            ("pins", m.pins[::-1]),
            ("erasures", 0),
        ):
            changed = self.redundant(m.ages, m.delay, m.prior)
            setattr(changed, name, value)
            with self.subTest(name=name), self.assertRaisesRegex(Error, "monitor subject"):
                changed.files(self.project)

    @unittest.skipUnless(ICARUS, "requires Icarus")
    def test_erasure_deadline_and_gaps(self):
        for ages, d, h in (((0, 1), 1, 0), ((1, 8, 31), 127, 7), ((0, 1, 8, 31), 512, 512)):
            with self.subTest(ages=ages, delay=d):
                m = self.redundant(ages, d, h)
                self.assertEqual(m.stats()["data_bits"], d - ages[0])
                self.assertEqual(m.stats()["phase_bits"], (h + d).bit_length())
                files = m.files(self.project)
                result = m.validate(self.project, files, 120)
                self.assertEqual(result["yosys_step_checks"], 2)
                self.assertEqual(result["simulated_reset_edges"], 3)
                self.assertEqual(result["dut_preservation"]["tap_bus_bits"], len(ages))
                self.assertEqual("attachment" in result, 8 not in ages)

    @unittest.skipUnless(ICARUS, "requires Icarus")
    def test_erasure_alignment_mutations(self):
        # early, launch, path[7] have ages 1, 0 and 8 in physical pin order.
        m = self.redundant((0, 1, 8), 8, 1)
        text = m.rtl()
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            (job / "step.sv").write_text(m.miter())
            (job / "step.ys").write_text(m.check_script())
            (job / "replay_tb.sv").write_text(m.testbench())
            for old, new in (
                ("present[0] ? probe[0] : carried[1]", "carried[1]"),
                ("present[0] ? probe[0] : carried[1]", "probe[0]"),
                ("present[0] ? probe[0]", "present[0] ? 1'bx"),
                ("= carried[7:2];", "= carried[6:1];"),
                ("present[2] ? probe[2]", "present[1] ? probe[2]"),
                ("probe[2] : carried[8]", "probe[2] : carried[7]"),
            ):
                with self.subTest(old=old, new=new):
                    self.assertEqual(text.count(old), 1)
                    with self.assertRaisesRegex(ProcessFailure, "proof did fail"):
                        step(job, text.replace(old, new))
                    with self.assertRaisesRegex(ProcessFailure, "Bad erasure outputs"):
                        simulate(
                            job,
                            "ww_replay",
                            ["monitor.sv", "replay_tb.sv"],
                            "WIREWITNESS STREAM PASS",
                            90,
                        )
            # Changing the empty-slot value cannot affect any covered answer.
            # The total transition check must still reject it.
            with self.assertRaisesRegex(ProcessFailure, "proof did fail"):
                step(job, text.replace("{history, 1'b0}", "{history, 1'b1}"))
            for old, new in (
                (
                    "input wire [2:0] probe, present,",
                    "input wire [2:0] probe, input wire [1:0] present,",
                ),
                (
                    "reg [7:0] history;",
                    "reg [7:0] history; reg [2:0] saved; always @(posedge clk) saved <= present;",
                ),
            ):
                with self.subTest(old=old), self.assertRaisesRegex(ProcessFailure, "Assertion failed"):
                    step(job, text.replace(old, new))

    @unittest.skipUnless(ICARUS, "requires Icarus")
    def test_erasure_wrapper_integrity(self):
        p = self.project
        m = self.redundant((0, 1), 1)
        wrappers = m.files(p)
        for filename, emitter, mask, error in (
            (
                "instrumented.sv",
                "instrumented",
                "{ww_present[0], ww_present[1]}",
                "Wrapper observer wiring changed",
            ),
            (
                "attached.sv",
                "source_attachment",
                "{1'b1, ww_present[0]}",
                "Observer or probe wiring changed",
            ),
        ):
            # Simulate a bug in the emitter before the export is fingerprinted.
            with self.subTest(filename=filename):
                wrapper = wrappers[filename]
                bad = wrapper.replace(".present(ww_present)", f".present({mask})")
                self.assertNotEqual(wrapper, bad)
                with patch("wirewitness.stream_rtl." + emitter, return_value=bad):
                    files = m.files(p)
                with self.assertRaisesRegex(Error, error):
                    m.validate(p, files, 120)

    @unittest.skipUnless(ICARUS, "requires Icarus")
    def test_installed_erasure_reporter(self):
        p = self.project
        m = self.redundant((0, 1, 31), 31, 7)
        self.assertEqual(m.stats()["ages"], [1, 31, 0])
        files = m.files(p)
        for name in ("instrumented.sv", "attached.sv"):
            files[name] = files[name].replace(" and monitor.sv.", " and b31-monitor.sv.")
        result = self.redundant(m.ages, 31, 7).validate(p, files, 120)
        self.assertEqual(result["attachment"]["pin_bits"], 3)
        self.assertEqual(result["simulated_samples"], 160)
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            for name, src in {"chain.sv": DUT, "bench.sv": ERASURE_BENCH, **files}.items():
                (job / name).write_text(src)
            simulate(
                job,
                "verify",
                ["chain.sv", "bench.sv", "monitor.sv", "attached.sv", "instrumented.sv"],
                "ERASURE PASS",
                90,
            )

    @unittest.skipUnless(ICARUS, "requires Icarus")
    def test_unsampled_dut_reset_can_corrupt_a_late_copy(self):
        # Real asynchronous plant, synchronous observer. A pulse between
        # edges leaves elapsed time live while destroying a pending event.
        dut = Path(__file__).resolve().parents[1] / "integration" / "filters" / "prim_filter.sv"
        cfg = {
            "top": "prim_filter",
            "sources": [dut.name],
            "parameters": {"Cycles": 4, "AsyncOn": 0},
            "clock": "clk_i",
            "reset": {"signal": "rst_ni", "active": 0},
            "start": "reachable",
            "event": "filter_i",
            "observed": ["stored_vector_q[0]", "stored_vector_q[2]"],
        }
        p = Project(cfg, {dut.name: dut.read_text()})
        m = ErasureRTL(p.window, (0, 1), ages=(1, 3), delay=3, prior=0)
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            (job / "monitor.sv").write_text(m.rtl())
            (job / "pulse.sv").write_text(PULSE_BENCH)
            simulate(job, "pulse", [str(dut), "monitor.sv", "pulse.sv"], "PULSE PASS", 90)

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


PULSE_BENCH = """module pulse;
    reg clk = 0, rst_n = 1, launch = 0;
    localparam [2:0] HIT = 3'b110, QUIET = 3'b100, WAITING = 3'b000;
    wire y;
    wire [2:0] both, early;
    prim_filter #(.AsyncOn(0), .Cycles(4)) dut(clk, rst_n, 1'b0, launch, y);
    wire [1:0] data = {dut.stored_vector_q[2], dut.stored_vector_q[0]};
    ww_monitor a(clk, !rst_n, data, 2'b11, both[2], both[1], both[0]);
    ww_monitor b(clk, !rst_n, data, 2'b01, early[2], early[1], early[0]);
    integer e, t;
    initial begin
        for (e = 0; e < 3; e = e+1) begin
            rst_n = 0; #1; clk = 1; #1; clk = 0; rst_n = 1;
            for (t = 0; t <= 3; t = t+1) begin
                launch = t == 0;
                if (t == 2 && e > 0) begin
                    rst_n = 0; #1;
                    if (e == 1) rst_n = 1;
                end
                #1;
                if (t == 1 && data[0] !== 1) $fatal(1, "Missing early copy");
                if (t == 3) begin
                    if (e == 0 && {both, early} !== {HIT, HIT}) $fatal(1, "Uninterrupted");
                    if (e == 1 && {both, early} !== {QUIET, HIT}) $fatal(1, "Missed pulse");
                    if (e == 2 && {both, early} !== {WAITING, WAITING}) $fatal(1, "Sampled clear");
                end
                clk = 1; #1; clk = 0; rst_n = 1;
            end
        end
        $display("PULSE PASS");
        $finish;
    end
endmodule
"""


# Each mask belongs to one event. Its bits arrive at three different
# edges. The wrappers carry the original payload. A standalone monitor
# sees X on every missing lane and has its own synchronous rearm.
ERASURE_BENCH = """module verify;
    reg clk = 0, rst_n, launch, rearm;
    wire early, late, ready, hit, seen;
    wire [4:0] a, b;
    reg [2:0] keep [0:479];
    reg [2:0] present;
    wire [2:0] payload = ({launch, late, early} & present) | (3'bxxx & ~present);
    chain reference(clk, rst_n, launch, early, late);
    ww_attached attached(clk, rst_n, launch, a[4], a[3], present, a[2], a[1], a[0]);
    ww_instrumented flat(clk, rst_n, launch, b[4], b[3], present, b[2], b[1], b[0]);
    ww_monitor standalone(clk, rearm, payload, present, ready, hit, seen);

    integer i, epoch, start, blank = 0, different = 0;
    reg samples [0:479];
    reg v, h, s, vr, hr, sr;
    initial begin
        for (i = 0; i < 480; i = i+1) begin
            rst_n = i != 0 && i != 275;
            rearm = !rst_n || i == 111 || i == 355;
            launch = i < 384 ? i % 13 < 4 || i % 11 == 4 : i == 390;
            samples[i] = launch;
            case (i / 40 % 4)
                0: keep[i] = 3'b100;
                1: keep[i] = 3'b010;
                2: keep[i] = 3'b001;
                3: keep[i] = 3'b001 << (i%3);
            endcase
            present = {keep[i][2], i >= 31 ? keep[i-31][1] : 1'b0, i > 0 ? keep[i-1][0] : 1'b0};
            // Deliberately exceed the contract on just event 390. One
            // missing bit per edge suffices to hide all three copies.
            if (i >= 384) present = {i != 390, i != 421, i != 391};
            #1;
            v = rst_n && i >= epoch+38;
            h = v && i != 421 ? samples[i-31] : 0;
            vr = !rearm && i >= start+38;
            hr = vr && i != 421 ? samples[i-31] : 0;
            if (i > 0) begin
                if (a !== {early, late, v, h, s} || b !== a) $fatal(1, "Installed at %0d", i);
                if ({ready, hit, seen} !== {vr, hr, sr}) $fatal(1, "Rearm at %0d", i);
                if (h && !hr) different = different+1;
                if (v && !present) blank = blank+1;
            end
            if (!rst_n) epoch = i+1;
            if (rearm) start = i+1;
            s = rst_n && (s || h);
            sr = !rearm && (sr || hr);
            clk = 1; #1; clk = 0;
        end
        if (!different || !blank) $fatal(1, "Missing coverage");
        $display("ERASURE PASS");
        $finish;
    end
endmodule
"""
