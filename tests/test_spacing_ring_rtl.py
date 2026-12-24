"""Exercise uninitialized storage, wrap, synchronous clear and formal ring checks."""

import shutil
import tempfile
import unittest
from pathlib import Path

from wirewitness import validation
from wirewitness.common import Error, ProcessFailure, execute, tool
from wirewitness.spacing_ring_rtl import RingRTL


class Fixture(RingRTL):
    def __init__(self, delay, prior=0):
        self.delay = delay
        self.prior = prior
        self.fill = delay + prior
        self.address_bits = (self.fill - 1).bit_length()
        self.width = 3
        self.pins = [{"net": k, "index": i} for i, k in enumerate(("fire", "ack", "enable"))]
        # Arbitrary predicates, independent of the AXI example.
        self.candidate = [1, 5]
        self.confirm = [2, 3]


class RingStorage(unittest.TestCase):
    def test_geometry_and_masks(self):
        for delay, prior in ((2, 0), (129, 0), (4, -1), (4, 129)):
            with self.subTest(delay=delay, prior=prior), self.assertRaises(Error):
                Fixture(delay, prior).rtl()
        for field, value in (("address_bits", 2), ("fill", 7), ("candidate", [-1]), ("confirm", [8])):
            m = Fixture(5, 4)
            setattr(m, field, value)
            with self.subTest(field=field), self.assertRaises(Error):
                m.rtl()

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "requires Icarus")
    def test_initial_unknowns_deadline_clear_and_wrap(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            for d, prior in ((3, 0), (4, 0), (5, 4), (128, 128)):
                with self.subTest(delay=d, prior=prior):
                    m = Fixture(d, prior)
                    (p / "monitor.sv").write_text(m.rtl())
                    (p / "test.sv").write_text(m.testbench())
                    validation.simulate(
                        p, "ww_replay", ["monitor.sv", "test.sv"], "WIREWITNESS STREAM PASS", 120
                    )

    @unittest.skipUnless(shutil.which("yosys"), "requires Yosys")
    def test_induction_and_clock_guards(self):
        m = Fixture(5, 4)
        source = m.rtl()
        with tempfile.TemporaryDirectory() as tmp:
            wd = Path(tmp)
            (wd / "step.sv").write_text(m.miter())
            (wd / "step.ys").write_text(m.check_script())

            def check(rtl):
                (wd / "monitor.sv").write_text(rtl)
                return execute([tool("yosys"), "-Q", "-s", "step.ys"], cwd=wd, timeout=120)

            log = check(source)
            self.assertEqual(log.count("SAT proof finished - no model found: SUCCESS!"), 2)
            self.assertNotIn("Resizing cell port", log)
            for old, new in (
                ("cursor - 4'd3", "cursor - 4'd2"),
                ("cursor - 4'd3", "cursor - 4'd0"),
                ("cursor == 4'd8", "cursor == 4'd7"),
                ("cursor <= 0;", "cursor <= 1;"),
                ("cursor + 1'b1", "cursor + 1'b0"),
                ("assign valid = !clear &&", "assign valid ="),
                ("sticky <= 1;", "sticky <= 0;"),
                ("pending && confirm", "pending && !confirm"),
                ("pending <= candidate", "pending <= !candidate"),
            ):
                with self.subTest(old=old, new=new):
                    self.assertEqual(source.count(old), 1)
                    with self.assertRaisesRegex(ProcessFailure, "proof did fail"):
                        check(source.replace(old, new))

            structural = "Assertion failed|Expected connection not present"
            # A port reroute that aliases only on clear is invisible to outputs.
            # Check actual primitive connections before lowering the memory.
            for old, new in (
                ("memory[read_slot]", "memory[clear ? cursor : read_slot]"),
                ("memory[cursor]", "memory[read_slot]"),
                ("reg delayed;", "reg delayed; initial memory[0] = 0;"),
                ("reg delayed;", "reg delayed = 0;"),
            ):
                with self.subTest(old=old, new=new):
                    self.assertEqual(source.count(old), 1)
                    with self.assertRaisesRegex(ProcessFailure, structural):
                        check(source.replace(old, new))
            clk = "posedge clk"
            before, between, after = source.split(clk)
            for edge in ("negedge clk", "posedge clear"):
                for first, second in ((edge, clk), (clk, edge)):
                    with (
                        self.subTest(memory=first, control=second),
                        self.assertRaisesRegex(ProcessFailure, structural),
                    ):
                        check(before + first + between + second + after)
