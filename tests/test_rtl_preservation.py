"""Hardware checks independent of the observability and price search."""

from __future__ import annotations

import itertools
import json
import re
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from wirewitness.capture import header, resolve
from wirewitness.common import Budget, Error, execute, tool
from wirewitness.engine import Project
from wirewitness.guard import Guard
from wirewitness.logic import bit
from wirewitness.traces import vcd
from wirewitness.validation import check_observer, check_preservation, simulate

EDA = all(shutil.which(exe) for exe in ("yosys", "z3", "iverilog", "vvp"))
TIME = 300


def project(text, **params):
    return Project(
        {"top": "top", "clock": "clk", "sources": ["top.sv"], **params},
        {"top.sv": text},
        seconds=TIME,
    )


def tap_port(hw):
    return json.loads(hw["miter.json"])["modules"]["ww_exposed"]["ports"]["ww_taps"]


@unittest.skipUnless(EDA, "requires Yosys, Z3 and Icarus")
class PreservationTests(unittest.TestCase):
    def test_detect_wrong_dut_and_probe_even_without_a_reset_witness(self):
        p = project(
            """module top(input clk, a, b, output reg q, output z, aux);
                 initial q = 0;
                 always @(posedge clk) if (b) q <= a;
                 assign z = a & q;
                 assign aux = 1'bx;  // Outside the monitored cone.
               endmodule""",
            event="a",
            observed=["a"],
        )
        result = p.search(Budget(TIME))
        hw = result.hardware()
        self.assertNotIn("source_tb.sv", hw)
        self.assertEqual(
            result.validate(TIME)["dut_preservation"],
            {"state_bits": 1, "dut_output_bits": 3, "tap_bus_bits": 1},
        )
        # These all leave the standalone observer and ideal SAT miter intact.
        changes = [
            ("wrong probe", r"assign ww_taps = [^;]+;", "assign ww_taps = b;", "proof did fail"),
            ("different output", r"assign z = [^;]+;", "assign z = a | q;", "proof did fail"),
            ("forced unknown", r"assign aux = [^;]+;", "assign aux = 1'b0;", "proof did fail"),
            ("different update", r"q <= [^;]+;", "q <= ~q;", "proof did fail"),
            ("wrong edge", "posedge clk", "negedge clk", "register or clock"),
            ("changed power-up", r"reg q = [^;]+;", "reg q = 1'b1;", "initializer changed"),
            ("swapped port", r"\.a\(a\)", ".a(b)", "rewired a DUT port"),
            ("bypassed taps", r"\.probe\(ww_taps\)", ".probe(b)", "observer wiring changed"),
        ]
        with TemporaryDirectory() as directory:
            job = Path(directory)
            (job / "monitor.sv").write_text(hw["monitor.sv"])
            for label, pattern, replacement, reason in changes:
                with self.subTest(mutation=label):
                    mutant, count = re.subn(pattern, replacement, hw["instrumented.sv"])
                    self.assertEqual(count, 1)
                    (job / "instrumented.sv").write_text(mutant)
                    with self.assertRaisesRegex(Error, reason):
                        check_preservation(job, p.circuit, "monitor.sv", TIME, tap_port(hw))
            # A shared alias error in the wrapper and the property miter
            # defeats their comparison. The record still demands input a.
            wrong = {**tap_port(hw), "bits": list(p.circuit.wires("b"))}
            swapped = hw["instrumented.sv"].replace("assign ww_taps = a;", "assign ww_taps = b;")
            self.assertNotEqual(swapped, hw["instrumented.sv"])
            (job / "instrumented.sv").write_text(swapped)
            check_preservation(job, p.circuit, "monitor.sv", TIME, wrong)
            with self.assertRaisesRegex(Error, "observer evidence"):
                check_observer(job, p.circuit, "monitor.sv", result.record, TIME, wrong)

    def test_signed_shift_enable_alias_direction_and_asynchronous_reset(self):
        p = project(
            """module top(input clk, rn, en, input signed [2:4] d, output signed [9:7] q);
                 reg signed [2:4] value;
                 always @(posedge clk or negedge rn)
                     if (!rn) value <= -3'sd3;
                     else if (en) value <= d >>> 1;
                 assign q = value;
               endmodule""",
            event="q == 3'b111",
            reset={"signal": "rn", "active": 0},
            start="reset",
            history=2,
            observed=["q", "d"],
        )
        result = p.search(Budget(TIME))
        self.assertEqual(result.status, "observable")
        eda = result.validate(TIME)
        self.assertTrue(eda["integration_replay"])
        self.assertEqual(eda["dut_preservation"]["state_bits"], 3)
        # Evaluate every two-edge sequence directly. The reset sets -3,
        # disabled writes hold state and negative shifts round down.
        c = p.circuit
        q = [[c.read(b, t) for b in c.wires("q")] for t in range(3)]
        for first, second in itertools.product(range(16), repeat=2):
            state, model = [-3], {}
            for t, index in enumerate((first, second)):
                enabled = bool(index & 8)
                data = index & 7
                model[f"in:{t}:en"] = enabled
                for j in range(3):
                    model[f"in:{t}:d[{4 - j}]"] = bool(data & (1 << j))
                signed = data - 8 if data >= 4 else data
                state.append(signed // 2 if enabled else state[-1])
            values = c.graph.evaluate({k: model.get(k, False) for k in c.graph.names.values()})
            actual = [sum(bit(values, x) << i for i, x in enumerate(word)) for word in q]
            self.assertEqual(actual, [s & 7 for s in state])
        names, _ = header(iter(vcd(result.w, result.traces).split()))
        for signal, index, expected in [("d", 2, 0), ("d", 4, 2), ("q", 9, 0), ("q", 7, 2)]:
            target = f"WireWitness.sample_bad.{signal}"
            self.assertEqual(resolve(names, f"{target}[{index}]"), [(names[target].key, expected)])
        # Recheck the exported shape and both kinds of reset wiring.
        hw = result.hardware()
        changes = [
            (r"\.clear\(!rn\)", ".clear(rn)", "reset"),
            (r"input wire signed \[2:4\] d", "input wire [2:4] d", "port shape"),
            (r"(if \(!rn\) \S+ <= )1'[hb]1;", r"\g<1>1'b0;", "reset or initializer"),
        ]
        with TemporaryDirectory() as directory:
            job = Path(directory)
            (job / "monitor.sv").write_text(hw["monitor.sv"])
            for pattern, replacement, reason in changes:
                with self.subTest(mutation=reason):
                    changed = re.sub(pattern, replacement, hw["instrumented.sv"], count=1)
                    self.assertNotEqual(changed, hw["instrumented.sv"])
                    (job / "instrumented.sv").write_text(changed)
                    with self.assertRaisesRegex(Error, reason):
                        check_preservation(job, p.circuit, "monitor.sv", TIME, tap_port(hw))

    def test_generated_scope_and_ascending_bus(self):
        p = project(
            """module top(input clk, rst, input [0:1] a, b, output [0:1] z);
                for (genvar i = 0; i < 2; i = i + 1) begin : channel
                    (* keep *) wire [2:3] data = {a[i], b[i]};
                    (* keep *) wire bad = data[2] && !data[3];
                    assign z[i] = bad;
                end
            endmodule""",
            reset={"signal": "rst", "active": 1},
            start="reset",
            observed=["channel[1].data"],
            event="channel[1].bad",
        )
        c = p.circuit
        self.assertEqual(c.wires("channel[1].bad"), c.wires("z[1]"))
        self.assertEqual(c.wires("channel[1].data[2]"), c.wires("a[1]"))
        self.assertEqual(c.wires("channel[1].data[3]"), c.wires("b[1]"))
        with self.assertRaisesRegex(Error, "No retained signal"):
            c.wires("channel[1].data[0]")
        with self.assertRaisesRegex(Error, "duplicates a probe"):
            p.window.taps(["channel[1].data", "a[1]"], 0)
        result = p.search(Budget(TIME))
        self.assertEqual(result.status, "observable")
        self.assertTrue(result.validate(TIME)["integration_replay"])
        self.assertNotIn("attached.sv", result.hardware())
        names, _ = header(iter(vcd(result.w, result.traces).split()))
        path = "WireWitness.sample_bad.channel[1].data"
        self.assertEqual(resolve(names, path + "[2]"), [(names[path].key, 0)])

    def test_reject_ambiguous_escaped_bit_gated_clock_and_unknown_data(self):
        for text, expected in [
            (
                r"""module top(input clk, en, input [1:0] data, output z);
                    wire \data[1] = en; assign z=\data[1] ; endmodule""",
                "Ambiguous net name",
            ),
            (
                r"module top(input clk, input \always , output z); assign z=\always ; endmodule",
                "Escaped public identifier",
            ),
            (
                """module top(input clk, a, en, output reg z);
                 always @(posedge (clk & en)) z <= a; endmodule""",
                "gated clock",
            ),
            (
                "module top(input clk, en, a, output z); assign z = en ? 1'bx : a; endmodule",
                "Unknown",
            ),
            (
                """module top(input clk, rst, a, output reg z);
                 always @(posedge clk or posedge rst)
                 if (rst) z<=0; else z<=a; endmodule""",
                "asynchronous reset",
            ),
        ]:
            with self.subTest(rtl=text), self.assertRaisesRegex(Error, expected):
                project(text, event="z")

    def test_names_from_user_rtl_do_not_collide_with_instrumentation(self):
        p = project(
            r"""module top(input clk, dut, observer, obs, actual, can_fail, output z);
                 // An unrelated escaped spelling \clk is harmless.
                 (* keep *) wire ww_event = actual;
                 assign z = dut & observer & obs & actual & can_fail;
               endmodule""",
            event="z",
            observed=["z", "ww_event"],
        )
        result = p.search(Budget(TIME))
        self.assertIn("dut_preservation", result.validate(TIME))
        names, _ = header(iter(vcd(result.w, result.traces).split()))
        self.assertIn("WireWitness.sample_bad.ww_event", names)
        self.assertIn("WireWitness.sample_bad.ww_event_", names)
        guard = Guard(p, timeout=TIME)
        guard.validate(TIME)
        self.assertIn("dut_preservation", guard.eda)

    def test_guard_rejects_error_only_on_a_physically_impossible_word(self):
        # x == 0 is the only forbidden word. Suppressing inconsistent passes
        # the legal-run property and the fixed set of simulation vectors.
        p = project(
            "module top(input clk, input [9:0] x); endmodule",
            event="x[0]",
            assume=["any(x)"],
            observed=["x"],
        )
        guard = Guard(p, timeout=TIME)
        guard.validate(TIME)
        self.assertEqual(
            guard.eda["observer_equivalence"], {"pin_bits": 10, "samples": 1, "word_bits": 10}
        )
        hw = guard.hardware()
        mutant, count = re.subn(
            r"assign inconsistent = [^;]+;",
            "assign inconsistent = 1'b0;",
            hw["guard.sv"],
        )
        self.assertEqual(count, 1)
        with TemporaryDirectory() as directory:
            job = Path(directory)
            for name, text in hw.items():
                (job / name).write_text(text)
            (job / "guard.sv").write_text(mutant)
            simulate(
                job,
                "ww_replay",
                ["guard.sv", "replay_tb.sv"],
                "WIREWITNESS MONITOR PASS",
                TIME,
            )
            log = execute([tool("yosys"), "-Q", "-s", "check.ys"], cwd=job, timeout=TIME)
            self.assertEqual(
                log.count("SAT proof finished - no model found: SUCCESS!"),
                hw["check.ys"].count("sat -verify"),
            )
            with self.assertRaisesRegex(Error, "proof did fail"):
                check_observer(job, p.circuit, "guard.sv", guard.record, TIME, tap_port(hw))

    def test_exact_observer_must_use_the_specified_age(self):
        p = project(
            "module top(input clk, a); endmodule",
            event="past(a, 2)",
            history=2,
            observed=["a"],
        )
        result = p.search(Budget(TIME))
        self.assertEqual(result.validate(TIME)["observer_equivalence"]["word_bits"], 3)
        hw = result.hardware()
        altered = hw["monitor.sv"].replace("past_0[1]", "past_0[0]")
        self.assertNotEqual(altered, hw["monitor.sv"])
        with TemporaryDirectory() as directory:
            job = Path(directory)
            (job / "monitor.sv").write_text(altered)
            with self.assertRaisesRegex(Error, "proof did fail"):
                check_observer(job, p.circuit, "monitor.sv", result.record, TIME, tap_port(hw))
