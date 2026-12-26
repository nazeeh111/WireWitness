"""Cross-check the exported ternary pipeline against unpacked launch histories."""

import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from wirewitness.common import Error, ProcessFailure, execute, tool
from wirewitness.qualified_rtl import QualifiedRTL, cell, layout
from wirewitness.validation import simulate

ICARUS = shutil.which("iverilog") and shutil.which("vvp")
YOSYS = shutil.which("yosys")


class QualifiedReporter(unittest.TestCase):
    def test_chunk_boundaries_and_sizes(self):
        ages = (17, 0, 2, 11)
        self.assertEqual(layout(ages, 18, 5), [(0, 2), (2, 5), (7, 4), (11, 5), (16, 1), (17, 1)])
        self.assertEqual(layout((4,), 4, 1), [])
        reporter = QualifiedRTL(ages, 18, 13, 5)
        self.assertEqual(
            reporter.stats(),
            {
                "data_bits": 31,
                "phase_bits": 5,
                "sticky_bits": 1,
                "state_bits": 37,
                "blocks": 6,
            },
        )
        rtl = reporter.rtl()
        for length in range(1, 6):
            self.assertEqual(rtl.count(cell(length)), int(length != 3))
        dense = QualifiedRTL((0,), 96, 0, 5)
        self.assertEqual(dense.stats()["data_bits"], 154)
        self.assertEqual(QualifiedRTL((0,), 96, 0, 1).stats()["data_bits"], 192)
        self.assertEqual(QualifiedRTL((0,), 0, 0, 1).stats()["state_bits"], 1)

    def test_invalid_dimensions(self):
        for args in (
            ((), 1, 0, 1),
            ([0], 1, 0, 1),
            ((False,), 1, 0, 1),
            ((0, 0), 1, 0, 1),
            ((-1,), 1, 0, 1),
            ((2,), 1, 0, 1),
            ((0,), True, 0, 1),
            ((0,), 513, 0, 1),
            ((0,), 0, -1, 1),
            ((0,), 0, 513, 1),
            ((0,), 0, False, 1),
            ((0,), 0, 0, 0),
            ((0,), 0, 0, 6),
            ((0,), 0, 0, True),
        ):
            with self.subTest(args=args), self.assertRaises(Error):
                QualifiedRTL(*args)
        for length in (True, 0, 6, 2.0):
            with self.subTest(length=length), self.assertRaises(Error):
                cell(length)

    def test_validation_requires_its_own_bytes(self):
        m = QualifiedRTL((2, 0), 4, 3, 2)
        files = m.files()
        self.assertEqual(set(files), {"monitor.sv", "step.sv", "step.ys", "replay_tb.sv"})
        for key in files:
            for replacement in ("", files[key] + " ", files[key].encode()):
                with self.subTest(key=key), self.assertRaisesRegex(Error, "Changed qualified"):
                    m.validate({**files, key: replacement}, 5)
            with self.assertRaisesRegex(Error, "Changed qualified"):
                m.validate({k: f for k, f in files.items() if k != key}, 5)

    @unittest.skipUnless(ICARUS, "requires Icarus")
    def test_every_valid_cell_input(self):
        # Enumerate all 1089 transitions. Use integer division in this test only.
        design = ["module verify;", "    integer i, j;"]
        checks = []
        for length, width in enumerate((2, 4, 5, 7, 8), 1):
            design += [
                f"    reg [{width - 1}:0] q{length};",
                f"    reg [1:0] t{length};",
                f"    wire [{width - 1}:0] d{length};",
                f"    wire [1:0] out{length};",
                f"    ww_trit_{length} dut{length}(.q(q{length}), .inserted(t{length}),",
                f"        .next_code(d{length}), .oldest(out{length}));",
            ]
            checks += [
                f"        for (i = 0; i < {3**length}; i = i+1)",
                "            for (j = 0; j < 3; j = j+1) begin",
                f"                q{length} = i; t{length} = j; #1;",
                f"                if (d{length} !== (3*i+j) % {3**length} ||",
                f"                    out{length} !== i / {3 ** (length - 1)})",
                f'                    $fatal(1, "Cell {length}, code %0d, digit %0d", i, j);',
                "            end",
            ]
        design += [
            "    initial begin",
            *checks,
            '        $display("CELLS PASS");',
            "    end",
            "endmodule",
            *(cell(length) for length in range(1, 6)),
        ]
        with TemporaryDirectory() as wd:
            job = Path(wd)
            (job / "cells.sv").write_text("\n".join(design))
            simulate(job, "verify", ["cells.sv"], "CELLS PASS", 30)

    @unittest.skipUnless(ICARUS and YOSYS, "requires Icarus and Yosys")
    def test_due_edge_and_arbitrary_omissions(self):
        for ages, d, h, block in (
            ((0,), 0, 0, 1),
            ((5,), 5, 4, 2),
            ((1, 0), 1, 0, 1),
            ((15, 3, 1, 10, 0, 6), 15, 7, 5),  # lengths 1,2,3,4,5 plus a deadline tap
            ((2,), 11, 1, 3),
            ((17, 0, 5, 1), 96, 8, 5),
        ):
            with self.subTest(ages=ages, delay=d, block=block):
                m = QualifiedRTL(ages, d, h, block)
                result = m.validate({**m.files(), "attached.sv": "validated elsewhere"}, 240)
                self.assertEqual(result["yosys_step_checks"], 2)
                self.assertEqual(result["simulated_reset_edges"], 3)
                self.assertGreater(result["simulated_samples"], d + h)

    @unittest.skipUnless(ICARUS and YOSYS, "requires Icarus and Yosys")
    def test_independent_checks_reject_bad_emission(self):
        m = QualifiedRTL((6, 0, 1), 6, 1, 5)
        with TemporaryDirectory() as wd:
            job = Path(wd)
            for name, text in m.files().items():
                (job / name).write_text(text)
            good = m.rtl()
            for old, new in (
                ("present[0] ?", "present[1] ?"),  # wrong deadline receipt
                ("present[2] ?", "1'b1 ?"),  # absent payload leaks into the queue
                ("known = valid && |at_6", "known = valid"),
                ("(tail << 1) + tail", "(tail << 1)"),
                # All-ones history is spare. This mutant agrees on every valid code.
                ("if (clear) history <= 0", "if (clear) history <= &history ? history : 0"),
                ("else if (alarm) sticky", "else if (known) sticky"),
            ):
                with self.subTest(old=old):
                    self.assertEqual(good.count(old), 1)
                    (job / "monitor.sv").write_text(good.replace(old, new))
                    with self.assertRaisesRegex(ProcessFailure, "proof did fail"):
                        execute([tool("yosys"), "-Q", "-s", "step.ys"], cwd=job)
                    with self.assertRaisesRegex(ProcessFailure, "Bad "):
                        simulate(
                            job,
                            "ww_replay",
                            ["monitor.sv", "replay_tb.sv"],
                            "WIREWITNESS STREAM PASS",
                            30,
                        )
            for old, new in (
                ("posedge clk", "negedge clk"),
                ("[2:0] probe, present", "[1:0] probe, present"),
                (
                    "reg [9:0] history;",
                    "reg [9:0] history; reg extra; always @(posedge clk) extra <= clear;",
                ),
            ):
                with self.subTest(old=old):
                    self.assertIn(old, good)
                    (job / "monitor.sv").write_text(good.replace(old, new, 1))
                    with self.assertRaisesRegex(ProcessFailure, "Assertion failed"):
                        execute([tool("yosys"), "-Q", "-s", "step.ys"], cwd=job)
