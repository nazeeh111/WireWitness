"""Negative controls for iCE40 observer translation validation."""

import shutil
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from benchmarks.residual import mapped, workloads
from wirewitness.common import Budget, Error, ProcessFailure, canonical, digest, execute, parse_json
from wirewitness.hardware import monitor
from wirewitness.residual import Memory
from wirewitness.synthesis import Detector


def observer(case):
    taps = [
        SimpleNamespace(key=f"{p['net']}@{i}", label=p["net"], age=i)
        for p in case["pins"]
        for i in range(p["oldest"] + 1)
    ]
    detector = Detector.restore(case["detector"], {t.key for t in taps})
    spec = SimpleNamespace(last=case["fill"], delay=case["delay"], start="any")
    window = SimpleNamespace(all_taps=taps, spec=spec)
    memory = Memory(detector, case["pins"], case["fill"], Budget())
    return memory.k, monitor(window, detector, direct_start=True, memory=memory)


TRACE = """`timescale 1ns/1ps
module trace;
    reg clk = 0, clear;
    reg [2:0] probe;
    wire rv, ra, bv, ba;
    ww_monitor rtl(.clk(clk), .clear(clear), .probe(probe), .valid(rv), .alarm(ra));
    broken map(.clk(clk), .clear(clear), .probe(probe), .valid(bv), .alarm(ba));
    task sample(input c, input [2:0] x);
        begin
            clear = c;
            probe = x;
            #10;
            $display("%b%b %b%b", rv, ra, bv, ba);
            clk = 1;
            #1;
            clk = 0;
        end
    endtask
    initial begin
        sample(1, 0);
        sample(0, 6);
        sample(0, 0);
    end
endmodule
"""


@unittest.skipUnless(
    shutil.which("yosys") and shutil.which("yosys-config"), "requires Yosys with iCE40 cells"
)
class MappedChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.states, cls.source = observer(workloads.qualify(3))
        with tempfile.TemporaryDirectory() as job:
            wd = Path(job)
            (wd / "source.sv").write_text(cls.source)
            cls.gate = mapped.synthesize(wd, "ww_monitor")

    def check(self, source):
        with tempfile.TemporaryDirectory() as job:
            wd = Path(job)
            (wd / "source.sv").write_text(source)
            return mapped.verify(wd, "ww_monitor", self.gate)

    def test_spare_code_is_part_of_relation(self):
        self.assertEqual(self.states, 3)
        row = self.check(self.source)
        self.assertEqual(row["after_sampled_clear"], "inductive")
        self.assertEqual(row["highest_linked_code"], 3)
        # Code 3 cannot occur after clear. Its default transition still has to match.
        bad = self.source.replace("default: update = ", "default: update = ~", 1)
        self.assertNotEqual(bad, self.source)
        with self.assertRaisesRegex(ProcessFailure, "proof did fail"):
            self.check(bad)

    def test_both_clocks_are_audited(self):
        bad = deepcopy(self.gate)
        ff = next(c for c in bad["cells"].values() if c["type"].startswith("SB_DFF"))
        ff["connections"]["C"] = bad["ports"]["clear"]["bits"]
        with self.assertRaisesRegex(Error, "primitive or clock"):
            mapped.check_map(bad)
        ff["connections"]["C"] = bad["ports"]["clk"]["bits"]
        ff["connections"]["D"] = bad["ports"]["clk"]["bits"]
        with self.assertRaisesRegex(Error, "Clock used as data"):
            mapped.check_map(bad)
        with self.assertRaisesRegex(Error, "shared rising-edge clock"):
            self.check(self.source.replace("posedge clk", "negedge clk"))

    def test_disallow_source_initialization(self):
        source = self.source.replace("reg [1:0] fill;", "reg [1:0] fill = 0;")
        self.assertNotEqual(source, self.source)
        with self.assertRaisesRegex(ProcessFailure, "selection is not empty"):
            self.check(source)

    def test_fingerprint_and_cell_boundaries(self):
        bad = deepcopy(self.gate)
        bad["attributes"]["src"] = "moved.sv"
        lut = next(c for c in bad["cells"].values() if c["type"] == "SB_LUT4")
        lut["attributes"].pop("src", None)
        self.assertEqual(mapped.fingerprint(bad), mapped.fingerprint(self.gate))
        lut["parameters"]["LUT_INIT"] = "x" * 16
        self.assertNotEqual(mapped.fingerprint(bad), mapped.fingerprint(self.gate))
        with self.assertRaisesRegex(Error, "binary LUT"):
            mapped.check_map(bad)
        lut["type"] = "uninterpreted"
        with self.assertRaisesRegex(Error, "Unsupported mapped primitive"):
            mapped.check_map(bad)

    def test_all_data_bits_must_be_accounted_for(self):
        alias = deepcopy(self.gate)
        code = alias["netnames"]["code"]["bits"]
        code[1] = code[0]
        with self.assertRaisesRegex(Error, "cover the original registers"):
            mapped.check_map(alias)
        tied = deepcopy(self.gate)
        tied["ports"]["probe"]["bits"] = tied["ports"]["clear"]["bits"]
        with self.assertRaisesRegex(Error, "distinct wires"):
            mapped.check_map(tied)

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "requires Icarus")
    def test_documented_axi_x_fault_after_clear(self):
        _, source = observer(workloads.axil())
        study = parse_json((mapped.HERE / "results.json").read_text())["study"]["results"]
        axi = next(c for c in study if c["name"] == "axil_d1")
        self.assertEqual(digest(source.encode()), axi["sha256"]["monitor.sv"])
        with tempfile.TemporaryDirectory() as job:
            wd = Path(job)
            (wd / "source.sv").write_text(source)
            gate = mapped.synthesize(wd, "ww_monitor")
            x = next(net for label, net, _ in mapped.mutants(gate) if label == "alarm_x")
            (wd / "fault.json").write_bytes(canonical({"modules": {"broken": x}}))
            execute(["yosys", "-p", "read_json fault.json; write_verilog -noattr fault.v"], cwd=wd)
            (wd / "cells_sim.v").write_bytes(mapped.cell_models())
            (wd / "trace.sv").write_text(TRACE)
            execute(
                [
                    "iverilog",
                    "-g2012",
                    "-DNO_ICE40_DEFAULT_ASSIGNMENTS",
                    "-s",
                    "trace",
                    "-o",
                    "run",
                    "trace.sv",
                    "source.sv",
                    "fault.v",
                    "cells_sim.v",
                ],
                cwd=wd,
            )
            rows = execute(["vvp", "run"], cwd=wd).splitlines()
            self.assertEqual(rows, ["00 0x", "00 0x", "11 1x"])
