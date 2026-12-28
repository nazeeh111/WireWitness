"""Adversarial controls for clocked reset projections and fixed connectors."""

from __future__ import annotations

import shutil
import unittest
from itertools import product
from unittest.mock import patch

from wirewitness import proof, trial_reset
from wirewitness.common import Budget, Error
from wirewitness.engine import Project
from wirewitness.parameters import variants
from wirewitness.plant import live_registers
from wirewitness.trial import Trial

YOSYS = bool(shutil.which("yosys"))
EDA = YOSYS and all(shutil.which(t) for t in ("z3", "iverilog", "vvp"))


def project(text, *, observed=("pin",), event="pin", assume=(), ports=False, width=None):
    cfg = {
        "top": "dut",
        "clock": "clk",
        "reset": {"signal": "rst", "active": 1},
        "sources": ["dut.sv"],
        "event": event,
        "start": "any",
        "observed": list(observed),
        "assume": list(assume),
    }
    if width is not None:
        cfg["parameters"] = {"W": width}
    return Project(cfg, {"dut.sv": text}, port_aliases=ports)


GUARDED = """module dut #(parameter W=2)(input clk,rst,d, output wire pin);
initial begin
    if (W != 2) begin
        $error("Unexpected width");
        $finish;
    end
end
assign pin = d;
endmodule
"""


class DiagnosticTests(unittest.TestCase):
    def test_tightly_scoped_preflight(self):
        check, hardware = variants(GUARDED)
        self.assertIn("!== 1'b1", check)
        self.assertNotIn("$error", hardware)
        self.assertIn("initial begin", hardware)
        self.assertEqual(check.count("\n"), GUARDED.count("\n"))
        self.assertEqual(len(hardware), len(GUARDED))
        self.assertEqual(hardware.index("assign pin"), GUARDED.index("assign pin"))
        for extra in ("x = 0;", "force a = 1;", "if (d) $stop;", "#10;", "/*", "end"):
            mixed = GUARDED.replace("$finish;", f"$finish; {extra}")
            self.assertEqual(variants(mixed), (mixed, mixed))

    @unittest.skipUnless(YOSYS, "requires Yosys")
    def test_diagnostic_is_one_generate_item(self):
        header, rest = GUARDED.split("initial begin")
        guard = "initial begin" + rest.split("assign pin")[0]
        child = """module child #(parameter INV=0)(input d, output pin);
assign pin=INV ? !d : d;
endmodule
"""
        # The disabled initial is a generate body. Deleting it would
        # disable the defparam and silently change the pin's polarity.
        src = (
            header
            + guard
            + "child u(d,pin);\nif (W==1)\n"
            + guard
            + "defparam u.INV=1;\nendmodule\n"
            + child
        )
        w = project(src, observed=("d",)).window
        self.assertEqual(w.event, -w.observed[0].ref)
        # A check-only generate-if must not consume this original else.
        for more in ("", guard.removeprefix("initial begin\n").removesuffix("end\n")):
            multi = guard.removesuffix("end\n") + more + "end\n"
            src = header + guard + "if (W==1)\n" + multi + "else assign pin=d;\nendmodule\n"
            w = project(src, observed=("d",)).window
            self.assertEqual(w.event, w.observed[0].ref)

    @unittest.skipUnless(YOSYS, "requires Yosys")
    def test_tied_scalar_is_one_position_on_issue_and_replay(self):
        source = """module dut(input clk, rst, d, output wire a, b);
assign a=1'b0;
assign b=1'b0;
endmodule
"""
        internal = """module dut(input clk, rst, d, output wire q);
wire zero=1'b0;
assign q=d ^ zero;
endmodule
"""
        for ports in (False, True):
            with self.subTest(ports=ports):
                project(source, observed=("d", "a", "b"), event="d", ports=ports)
                for rtl, net in ((source, "a"), (internal, "zero")):
                    with self.assertRaisesRegex(Error, "duplicates a probe"):
                        project(rtl, observed=("d", net, net + "[0]"), event="d", ports=ports)
                single = source.replace("output wire a, b", "output wire [3:3] a, b")
                with self.assertRaisesRegex(Error, "duplicates a probe"):
                    project(single, observed=("d", "a", "a[3]"), event="d", ports=ports)

    @unittest.skipUnless(YOSYS, "requires Yosys")
    def test_unknown_active_and_dynamic_guards(self):
        p = project(GUARDED, width=2)
        self.assertEqual(p.window.event, p.window.observed[0].ref)
        for expr in ("W == 2", "d", "1'bx", "1'bz"):
            with self.subTest(expr=expr), self.assertRaises(Error):
                project(GUARDED.replace("W != 2", expr), width=2)
        with self.assertRaises(Error):
            project(GUARDED, width=4)
        with self.assertRaisesRegex(Error, "Unknown|high-impedance"):
            project(GUARDED.replace("pin = d", "pin = 1'bx"), width=2)


def exact(question):
    free = [i for i, value in enumerate(question.seeds) if value == 2]
    if len(free) > 10:
        raise AssertionError("Reference too large")
    for command in product((0, 1), repeat=len(free)):
        vals = question.seeds.copy()
        for i, value in zip(free, command, strict=True):
            vals[i] = value
        for a, b in question.gates:
            vals.append(1 - vals[a] * vals[b])
        if vals[question.root]:
            return False
    return True


@unittest.skipUnless(EDA, "requires Yosys, Z3 and Icarus")
class TrialResetTests(unittest.TestCase):
    RTL = """module dut(input clk,rst,take,data,hold, output wire pin);
reg valid, saved;
always @(posedge clk) begin
    valid <= !rst && take;
    if (!rst && take) saved <= data;
end
assign pin = valid && saved;
endmodule
"""

    def test_repeated_reset_and_enable_polarity(self):
        for active in (0, 1):
            source = self.RTL
            if not active:
                source = source.replace("valid <= !rst && take", "valid <= rst || !take")
                source = source.replace("pin = valid", "pin = !valid")
            p = project(source)
            test = Trial(p)
            self.assertEqual(test.report()["normalization"]["active"], active)
            self.assertEqual(len(test.plant.initial), 1)
            self.assertEqual(len(test.plant.states), 3)
            self.assertEqual(test.report()["legal_words"], [0, 1])
            q = next(x for x in test.problems if x.label.startswith("Invalid payload"))
            self.assertTrue(exact(q))
            if proof.executable():
                proof.check([q])
            with patch("wirewitness.solver.Oracle.__init__", side_effect=AssertionError("search")):
                again = Trial(p, record=test.record)
            self.assertEqual(again.problems, test.problems)
            test.validate(90)

    def test_bad_projection(self):
        # Changes can appear now, through input legality, or on a later edge.
        for bug, options in (
            ("unmasked", {"observed": ("saved", "valid")}),
            ("legality", {"assume": ("!saved",)}),
            ("alarm", {"event": "saved"}),
            ("future", {}),
        ):
            with self.subTest(bug=bug):
                source = self.RTL
                if bug == "future":
                    source = source.replace("if (!rst && take)", "if (!rst && take && !hold)")
                p = project(source, **options)
                w = p.window
                regs = live_registers(w)
                enable = w.circuit.wires("valid")[0]
                payload = w.circuit.wires("saved")[0]
                doc = {"enable": enable, "active": 1, "payload": [payload]}
                mask = trial_reset.Mask(regs, doc)
                self.assertIsNone(trial_reset.discover(w, regs, Budget(30)))
                q = mask.question(w, regs)
                self.assertFalse(exact(q))
                if proof.executable():
                    with self.assertRaisesRegex(Error, "did not close"):
                        proof.check([q])
                for bad in ({"enable": payload}, {"payload": [payload, payload]}, {"active": True}):
                    with self.assertRaises(Error):
                        trial_reset.Mask(regs, {**doc, **bad})

    def test_aliased_vector_connectors(self):
        for bounds in ("[1:0]", "[0:1]", "[0:-1]"):
            with self.subTest(bounds=bounds):
                src = (
                    f"module dut(input clk,rst, input {bounds} d, output {bounds} y); "
                    "assign y=d; endmodule\n"
                )
                args = {"observed": ("d", "y"), "event": "d[0] && !y[0]"}
                with self.assertRaisesRegex(Error, "duplicates a probe"):
                    project(src, **args)
                with self.assertRaisesRegex(Error, "duplicates a probe"):
                    project(src, observed=("d", "d[0]"), event="d[0]", ports=True)
                p = project(src, ports=True, **args)
                test = Trial(p, keep_pins=True)
                self.assertEqual(test.report()["legal_words"], [0, 5, 10, 15])
                self.assertEqual(test.report()["alarm_words"], [])
                self.assertEqual(test.files(), Trial(p, record=test.record).files())
                test.validate(90)
                self.assertEqual(test.source.eda["observer_equivalence"]["pin_bits"], 4)

    def test_alias_connector(self):
        source = "module dut(input clk,rst,d,output wire y); assign y=d; endmodule\n"
        args = {"observed": ("d", "y"), "event": "d && !y"}
        with self.assertRaisesRegex(Error, "duplicates a probe"):
            project(source, **args)
        with self.assertRaisesRegex(Error, "duplicates a probe"):
            project(source, ports=True, observed=("d", "d[0]"), event="d")
        p = project(source, ports=True, **args)
        test = Trial(p, keep_pins=True)
        self.assertEqual(test.report()["pins_lsb"], ["d", "y"])
        self.assertEqual(test.report()["legal_words"], [0, 3])
        self.assertEqual(test.report()["alarm_words"], [])
        self.assertEqual(test.files(), Trial(p, record=test.record).files())
        test.validate(90)
        self.assertEqual(test.source.eda["observer_equivalence"]["pin_bits"], 2)


if __name__ == "__main__":
    unittest.main()
