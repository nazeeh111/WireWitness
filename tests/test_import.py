"""Import boundary regressions using real Yosys and four-state simulation."""

import shutil
import tempfile
import unittest
from pathlib import Path

from wirewitness import proof
from wirewitness.channel import Channel
from wirewitness.common import Error, execute
from wirewitness.definedness import CheckedInputs
from wirewitness.engine import Netlist, Project
from wirewitness.logic import bit
from wirewitness.rtl import Circuit

SPEC = {"top": "example", "clock": "clk", "event": "o", "sources": ["in.sv"]}
# Before guarding X, opt_expr -keepdc could choose s outright. The second
# case still had another masked X and could pass an irrelevant flag check.
SOURCE = """`define UNSET 1'bx
module example(input clk, s, d, q, output o, masked, shifted, literal);
    wire sel = `UNSET;
    assign o = sel ? d : s;
    wire maybe = q ? 1'bx : o;
    assign masked = !q && maybe;
    assign shifted = sel << s;
    assign literal = 'x ? d : s;
endmodule
"""
TB = """
module tb;
    reg [2:0] sample;
    wire [3:0] out;
    example uut(1'b0, sample[0], sample[1], sample[2], out[0], out[1], out[2], out[3]);
    integer i;
    initial for (i=0; i<8; i=i+1) begin
        sample = i;
        #1 $display("%b", out);
    end
endmodule
"""


def read(source):
    p = Netlist(SPEC, {"in.sv": source})
    return CheckedInputs(Circuit(p.design, p.spec))


@unittest.skipUnless(shutil.which("yosys"), "requires Yosys")
class ImportTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "requires Icarus")
    def test_ordinary_and_masked_selectors_against_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "check.sv").write_text(SOURCE + TB)
            execute(["iverilog", "-g2012", "-s", "tb", "-o", "test", "check.sv"], cwd=tmp)
            trace = execute(["vvp", "test"], cwd=tmp).splitlines()
        self.assertEqual(len(trace), 8)
        c = read(SOURCE)
        for index, out in enumerate(("o", "masked", "shifted", "literal")):
            sig = c.wires(out)[0]
            with self.subTest(output=out):
                with self.assertRaisesRegex(Error, "Unknown"):
                    c.circuit.read(sig, 0)
                value, flag = c.pair(sig)
                for sample, vector in enumerate(trace):
                    state = {f"in:0:{k}": (sample >> j) & 1 for j, k in enumerate("sdq")}
                    result = c.raw.evaluate(state)
                    observed = "x" if bit(result, flag) else str(int(bit(result, value)))
                    self.assertEqual(observed, vector[-1 - index], (out, sample, vector))

    @unittest.skipUnless(proof.executable(), "needs native checker")
    def test_neither_channel_verdict_survives_a_lost_selector(self):
        for event in ("o", "masked"):
            cfg = {**SPEC, "event": event, "observed": ["q"]}
            with self.assertRaisesRegex(Error, "Unknown"):
                Project(cfg, {"in.sv": SOURCE})
            p = Netlist(cfg, {"in.sv": SOURCE})
            for send in (["s"], ["d"]):
                with (
                    self.subTest(event=event, send=send),
                    self.assertRaisesRegex(Error, "Could not rule out X"),
                ):
                    Channel(p, send, timeout=240)

    def test_partial_addresses_including_overflow_and_underflow(self):
        c = read("""module example(input clk, input [2:0] i, input [3:0] d,
            output o, wide, short, prev, output [1:0] part);
                assign o = d[i[1:0]];
                assign wide = d[i];
                wire [2:0] t = d[2:0];
                assign short = t[i[1:0]];
                assign prev = d[i - 1];
                assign part = d[i +: 2];
            endmodule""")
        c.circuit.read(c.wires("o")[0], 0)
        outputs = [
            ("wide", lambda i: (i, i < 4)),
            ("short", lambda i: (i % 4, i % 4 < 3)),
            ("prev", lambda i: (i - 1, 1 <= i <= 4)),
            ("part", lambda i: (i, i < 3)),
        ]
        for out, table in outputs:
            for offset, sig in enumerate(c.wires(out)):
                value, flag = c.pair(sig)
                for i in range(8):
                    index, valid = table(i)
                    for d in range(16):
                        state = {f"in:0:i[{j}]": (i >> j) & 1 for j in range(3)}
                        state.update({f"in:0:d[{j}]": (d >> j) & 1 for j in range(4)})
                        result = c.raw.evaluate(state)
                        self.assertEqual(bit(result, flag), not valid, (out, i, d))
                        if valid:
                            self.assertEqual(
                                bit(result, value), (d >> (index + offset)) & 1, (out, i, d)
                            )

    def test_zero_divisor_is_never_a_boolean_implementation(self):
        for op in ("/", "%"):
            for divisor in ("s", "0", "1'b0"):
                with (
                    self.subTest(op=op, divisor=divisor),
                    self.assertRaisesRegex(Error, "zero divisor|Unknown"),
                ):
                    Project(
                        SPEC,
                        {
                            "in.sv": f"""module example(input clk, s, d, output o);
                        assign o = d {op} {divisor};
                    endmodule"""
                        },
                    )
        c = read("""module example(input clk, input [1:0] d, output o);
            assign o = d / 2;
        endmodule""")
        ref = c.read(c.wires("o")[0], 0)
        for d in range(4):
            result = c.graph.evaluate({"in:0:d[0]": d & 1, "in:0:d[1]": d >> 1})
            self.assertEqual(bit(result, ref), d // 2)
