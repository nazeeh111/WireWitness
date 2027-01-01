"""Stage an eight-edge line-drawer recording in a fresh directory."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

PINS = {
    "draw_line_1d.sv": "716f734eedb952c61c253d40bf4803d9e2cec7b4350bee589da48433c8edd326",
    "line_source.sv": "bc3cb89cb7c75f5a3fab1ed1bc89e85bb53b511e4d8be634bc76794ad5ba7010",
}
PROJECT = {
    "top": "line_source",
    "sources": list(PINS),
    "clock": "clk",
    "reset": {"signal": "rst", "active": 1},
    "start": "reset",
    "history": 5,
    "delay": 2,
    "event": "busy && !oe && (x == 4'd3)",
    "observed": ["req", "oe", "drawing", "busy", "done"],
}
SETTINGS = {
    "clock": "bench.clk",
    "reset": "bench.rst",
    "skip": 1,
    "map": {signal: "bench." + signal for signal in PROJECT["observed"]},
}
BENCH = """`timescale 1ns/1ps
module bench;
    reg clk=0, rst=1, req=0, oe=0;
    wire signed [3:0] x;
    wire drawing, busy, done;
    line_source dut(.*);
    task tick(input request, input enable);
        begin
            req=request; oe=enable;
            #5 clk=1;
            #5 clk=0;
        end
    endtask
    initial begin
        $dumpfile("capture.vcd");
        $dumpvars(0, clk, rst, req, oe, drawing, busy, done);
        tick(0,0);
        rst=0;
        tick(1,1); tick(0,1); tick(0,1); tick(0,0);
        tick(0,1); tick(0,0); tick(0,1); tick(1,1);
        $finish;
    end
endmodule
"""


def stage(root, out):
    """Use the vendored files from a checkout or an extracted release."""
    out.mkdir()
    for name, expected in PINS.items():
        source = (root / "integration/line_trial" / name).read_bytes()
        if sha256(source).hexdigest() != expected:
            raise ValueError(f"Changed line source {name}")
        (out / name).write_bytes(source)
    (out / "project.json").write_text(json.dumps(PROJECT, indent=2) + "\n")
    (out / "bench.sv").write_text(BENCH)
    compile_args = ["iverilog", "-g2012", "-s", "bench", "-o", "bench.vvp", *PINS, "bench.sv"]
    for args in (compile_args, ["vvp", "bench.vvp"]):
        subprocess.run(args, cwd=out, stdout=subprocess.PIPE, check=True, timeout=60)
    path = out / "capture.vcd"
    path.write_bytes(re.sub(rb"^\$date\n[^\n]*\n\$end\n", b"", path.read_bytes()))
    return path


if __name__ == "__main__":
    import sys

    stage(Path(sys.argv[1]), Path(sys.argv[2]))
