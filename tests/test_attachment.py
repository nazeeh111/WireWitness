"""Direct, hierarchy-preserving monitors, including ascending and offset ports."""

import shutil
import tempfile
import unittest
from pathlib import Path

from wirewitness.attachment import check_attachment, source_attachment, unavailable_pins
from wirewitness.common import Budget, Error
from wirewitness.engine import Project
from wirewitness.guard import Guard
from wirewitness.hardware import monitor, probe_map
from wirewitness.validation import simulate

RTL = """
module ranged #(parameter MODE = 0) (
    input wire clk, rst_n,
    input wire signed [0:3] up,
    input wire [8:5] down,
    input wire [4:4] tag,
    input wire launch,
    output wire ready
);
    wire inside_dut = launch && tag;
    assign ready = MODE ? launch : ~launch;
endmodule
"""
CFG = {
    "top": "ranged",
    "sources": ["ranged.sv"],
    "clock": "clk",
    "reset": {"signal": "rst_n", "active": 0},
    "parameters": {"MODE": 1},
    "event": "up[0] && !up[3] && down[5] && !down[8] && tag[4] && launch",
    "observed": ["up[0]", "up[3]", "down[5]", "down[8]", "tag[4]", "launch[0]"],
}
TEST = """
module tb;
    reg clk = 0, rst_n = 0;
    reg signed [0:3] up;
    reg [8:5] down;
    reg tag, launch;
    wire ready, valid, alarm, sticky;
    ww_attached actual (.clk(clk), .rst_n(rst_n), .up(up), .down(down), .tag(tag),
        .launch(launch), .ready(ready), .ww_valid(valid), .ww_alarm(alarm), .ww_sticky(sticky));
    integer v;
    initial begin
        up=0; down=0; tag=0; launch=0;
        #1 clk=1; #1 clk=0;
        if ({valid,alarm,sticky} !== 3'b000) $fatal(1, "Reset");
        rst_n=1;
        for (v=0; v<64; v=v+1) begin
            {up[0], up[3], down[5], down[8], tag, launch}=v;
            #1;
            if (!valid || ready !== launch || alarm !== (v == 6'b101011))
                $fatal(1, "Vector %d", v);
            clk=1; #1 clk=0;
        end
        if (sticky !== 1'b1) $fatal(1, "Sticky");
        $display("ATTACHMENT PASS");
    end
endmodule
"""


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "Requires Yosys and Z3")
class AttachmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = Project(CFG, {"ranged.sv": RTL})
        cls.d = cls.p.search(Budget()).detector
        cls.pins = probe_map(cls.p.window, cls.d)
        cls.body = monitor(cls.p.window, cls.d)
        cls.wrapper = source_attachment(cls.p.circuit, cls.pins)

    def test_netlist(self):
        checked = check_attachment(self.p.circuit, self.pins, self.p.sources, self.body, self.wrapper)
        self.assertEqual(checked["pin_bits"], 6)
        self.assertEqual(checked["dut_ports"], 7)
        self.assertIn(".clear(!rst_n)", self.wrapper)
        self.assertNotIn("launch[0]", self.wrapper)

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Requires Icarus")
    def test_pin_order_in_simulation(self):
        with tempfile.TemporaryDirectory() as wd:
            files = {
                **self.p.sources,
                "monitor.sv": self.body,
                "attached.sv": self.wrapper,
                "tb.sv": TEST,
            }
            for name, content in files.items():
                (Path(wd) / name).write_text(content)
            simulate(Path(wd), "tb", list(files), "ATTACHMENT PASS", 120)

    def test_rejects_miswiring(self):
        for old, new in (
            ("up[0]", "up[3]"),
            (".clk(clk)", ".clk(launch)"),
            (".clear(!rst_n)", ".clear(rst_n)"),
            (".MODE(1)", ".MODE(0)"),
            (".ready(ready)", ".ready()"),
            ("[0:3]", "[3:0]"),
        ):
            with self.subTest(change=old):
                self.assertIn(old, self.wrapper)
                with self.assertRaises(Error):
                    check_attachment(
                        self.p.circuit,
                        self.pins,
                        self.p.sources,
                        self.body,
                        self.wrapper.replace(old, new),
                    )

    def test_missing_internal(self):
        pins = [{"net": "inside_dut", "index": 0}]
        self.assertEqual(unavailable_pins(self.p.circuit, pins), ["inside_dut"])
        self.assertIsNone(source_attachment(self.p.circuit, pins))

    def test_guard_with_independent_clear(self):
        cfg = {**CFG, "observed": ["launch"]}
        del cfg["reset"]
        p = Project(cfg, {"ranged.sv": RTL})
        d = Guard(p).detector
        pins = probe_map(p.window, d)
        body = monitor(p.window, d, guard=True)
        text = source_attachment(p.circuit, pins, guard=True)
        self.assertIn("input wire ww_clear", text)
        check_attachment(p.circuit, pins, p.sources, body, text, guard=True)

    def test_constant(self):
        cfg = {**CFG, "event": "launch || !launch", "observed": []}
        p = Project(cfg, {"ranged.sv": RTL})
        body = monitor(p.window, p.search(Budget()).detector)
        text = source_attachment(p.circuit, [])
        self.assertIn(".probe(1'b0)", text)
        check_attachment(p.circuit, [], p.sources, body, text)
