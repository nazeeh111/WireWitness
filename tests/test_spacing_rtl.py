"""Check every local pulse function in Icarus and challenge the all-state step miter."""

import shutil
import tempfile
import unittest
from pathlib import Path

from wirewitness import spacing, spacing_rtl
from wirewitness.common import ProcessFailure, execute, tool


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "requires Icarus")
class PulseFunctions(unittest.TestCase):
    def test_every_compiled_function_on_every_physical_code_input_pair(self):
        definitions, calls, expected = [], [], []
        for length in range(1, spacing.MAX_BLOCK + 1):
            # Distances at or above length all forbid two ones in one block.
            for gap in range(1, min(length, spacing.MAX_RANK + 1) + 1):
                if spacing.cardinalities(length, gap)[-1] > spacing.MAX_ENTRIES:
                    continue
                for first in (False, True):
                    b = spacing.Block.build(length, gap, first)
                    name = f"b_{length}_{gap}_{int(first)}"
                    definitions.extend(spacing_rtl._transition(name, b, first))
                    args = f"q[{b.bits - 1}:0], c[0]" + (", c[1]" if first else "")
                    calls.extend(
                        [
                            f"        for(q=0;q<{1 << b.bits};q=q+1)",
                            "            for(c=0;c<4;c=c+1)",
                            f'                $display("%0d",{name}({args}));',
                        ]
                    )
                    expected.extend(x for row in b.table for x in row)
        body = "\n".join(
            [
                "module run;",
                *definitions,
                "    integer q,c;",
                "    initial begin",
                *calls,
                "    end",
                "endmodule",
                "",
            ]
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "run.sv").write_text(body)
            execute(
                [tool("iverilog"), "-g2012", "-s", "run", "-o", "run.vvp", "run.sv"],
                cwd=path,
                timeout=180,
            )
            actual = execute([tool("vvp"), "run.vvp"], cwd=path, timeout=180)
        self.assertEqual(actual.splitlines(), list(map(str, expected)))


class Fixture(spacing_rtl.SpacedRTL):
    def __init__(self):
        self.blocks = [spacing.Block.build(10, 3, True), spacing.Block.build(3, 3, False)]
        self.bits = sum(b.bits for b in self.blocks)
        self.delay = 13
        self.fill = 17
        self.width = 3
        self.pins = [{"net": k, "index": i} for i, k in enumerate(("issue", "wait_a", "wait_b"))]
        self.candidate = [6, 7]
        self.confirm = [0]


@unittest.skipUnless(shutil.which("yosys"), "requires Yosys")
class PulseCorrespondence(unittest.TestCase):
    def test_arbitrary_state_waives_neither_spares_nor_reset(self):
        m = Fixture()
        text = m.rtl()
        # Corrupt only the outgoing bit from the first block's highest
        # spare code. No legal stream can set this register pattern.
        send = next(s for s in text.splitlines() if " SEND =" in s)
        prefix, raw = send.split("'h")
        mask = int(raw.rstrip(";"), 16)
        self.assertLess(mask, 1 << 63)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / "step.sv").write_text(m.miter())
            (p / "step.ys").write_text(spacing_rtl.CHECK)

            def check(contents):
                (p / "monitor.sv").write_text(contents)
                return execute([tool("yosys"), "-Q", "-s", "step.ys"], cwd=p, timeout=240)

            self.assertEqual(check(text).count("SAT proof finished - no model found: SUCCESS!"), 2)
            for old, new in (
                (send, f"{prefix}'h{mask | 1 << 63:x};"),
                ("ww_memory <= 0;", "ww_memory <= 1;"),
                ("fill <= 0;", "fill <= 1;"),
                ("sticky <= 1;", "sticky <= 0;"),
                ("fill >= 5'd17", "fill == 5'd17"),
                ("assign valid = !clear &&", "assign valid ="),
                ("if (!feed || FREE[state] || drop)", "if (!feed || FREE[state])"),
                ("drop = CANCEL[state] && !resolve;", "drop = CANCEL[state] && resolve;"),
            ):
                with self.subTest(old=old):
                    self.assertEqual(text.count(old), 1)
                    with self.assertRaisesRegex(ProcessFailure, "proof did fail"):
                        check(text.replace(old, new))
            with self.assertRaisesRegex(ProcessFailure, "Assertion failed"):
                check(text.replace("ww_memory;", "ww_memory = 0;"))
            for edge in ("posedge clear", "negedge clk"):
                with (
                    self.subTest(edge=edge),
                    self.assertRaisesRegex(ProcessFailure, "Assertion failed"),
                ):
                    check(text.replace("posedge clk", edge))
