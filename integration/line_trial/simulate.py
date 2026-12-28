"""Compare hand-model traces with the original line drawer and optional instrumented RTL."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
BENCH = """`timescale 1ns/1ps
module line_compare;
    reg clk = 0, rst, req, oe, want_busy, want_done, want_drawing, check_x;
    reg [3:0] want_x;
    reg [10:0] samples [0:@LAST@];
    integer i;
    wire busy, done, drawing;
    wire signed [3:0] x;
    line_source original(.clk(clk), .rst(rst), .req(req), .oe(oe),
        .busy(busy), .done(done), .drawing(drawing), .x(x));

`ifdef COMPARE_EXPORT
    wire other_busy, other_done, other_drawing;
    wire signed [3:0] other_x;
    ww_instrumented installed(.clk(clk), .rst(rst), .req(req), .oe(oe),
        .busy(other_busy), .done(other_done), .drawing(other_drawing), .x(other_x));
`endif

    task compare_outputs;
        begin
            if ((^{busy,done,drawing} === 1'bx) || ((busy || done) && (^x === 1'bx)))
                $fatal(1, "LINE unknown output edge=%0d", i+1);
`ifdef COMPARE_EXPORT
            if ({busy,done,drawing} !== {other_busy,other_done,other_drawing})
                $fatal(1, "LINE changed status edge=%0d", i+1);
            if ((busy || done) && x !== other_x)
                $fatal(1, "LINE changed coordinate edge=%0d", i+1);
`endif
        end
    endtask

    initial begin
        $readmemb("samples.mem", samples);
        for (i=0; i<=@LAST@; i=i+1) begin
            {rst,req,oe,want_busy,want_done,want_drawing,check_x,want_x} = samples[i];
            #4;
            if (!rst) begin
                compare_outputs();
                if (busy !== want_busy)
                    $fatal(1, "LINE busy mismatch edge=%0d expected=%b got=%b", i+1, want_busy, busy);
                if ({done,drawing} !== {want_done,want_drawing})
                    $fatal(1, "LINE status mismatch edge=%0d", i+1);
                if (check_x && x !== want_x)
                    $fatal(1, "LINE coordinate mismatch edge=%0d", i+1);
            end
            #1 clk = 1;
            #1;
            compare_outputs();
            if (rst && {busy,done,drawing} !== 3'b000)
                $fatal(1, "LINE reset mismatch edge=%0d", i+1);
            #4 clk = 0;
        end
        $display("LINE PASS edges=%0d", i);
        $finish;
    end
endmodule
"""


def check(work, traces, *, evidence=None, invert=False):
    """Each pre-edge tuple is (reset, req, oe, busy, done, drawing, x or None).

    Begin each trace with a sampled reset. Idle x is unspecified. The caller
    supplies a following ordinary command to inspect a modeled successor.
    Compare both sample phases, including x while paused and at completion.
    """
    rows = []
    fault = None
    active = coords = 0
    for trace in traces:
        if not trace or not trace[0][0]:
            raise ValueError("Every trace needs an initial reset")
        for rst, req, oe, busy, done, drawing, x in trace:
            if rst:
                if (rst, req, oe) != (1, 0, 0):
                    raise ValueError("Expected a quiet reset")
                rows.append("10000000000")
                continue
            if any(type(v) is not int or v not in (0, 1) for v in (rst, req, oe, busy, done, drawing)):
                raise ValueError("Expected binary commands and status")
            if (x is None and drawing) or (x is not None and (type(x) is not int or not 0 <= x <= 3)):
                raise ValueError("Expected a valid coordinate when drawing")
            if invert and not active:
                fault = f"LINE busy mismatch edge={len(rows) + 1} expected={1 - busy} got={busy}"
                busy = 1 - busy
            active += 1
            coords += x is not None
            rows.append(f"0{req}{oe}{busy}{done}{drawing}{int(x is not None)}{x or 0:04b}")
    if not active:
        raise ValueError("No ordinary commands")

    work = Path(work)
    samples = ("\n".join(rows) + "\n").encode("ascii")
    (work / "samples.mem").write_bytes(samples)
    (work / "compare.sv").write_text(BENCH.replace("@LAST@", str(len(rows) - 1)))
    args = ["iverilog", "-g2012", "-s", "line_compare", "-o", "compare.vvp"]
    if evidence is not None:
        source = Path(evidence).resolve()
        args.extend(["-DCOMPARE_EXPORT", source / "instrumented.sv", source / "monitor.sv"])
    args.extend([HERE / "draw_line_1d.sv", HERE / "line_source.sv", "compare.sv"])
    subprocess.run(args, cwd=work, check=True, timeout=90)
    run = subprocess.run(
        ["vvp", "compare.vvp"], cwd=work, check=False, capture_output=True, timeout=90, text=True
    )
    output = run.stdout + run.stderr
    if fault:
        if run.returncode != 1 or fault not in output or "LINE PASS" in output:
            raise ValueError(f"Missing busy negative control. {output}")
        return {"rejected": fault}
    if run.returncode or run.stdout.splitlines().count(f"LINE PASS edges={len(rows)}") != 1:
        raise ValueError(f"Line simulation failed. {output}")
    return {
        "traces": len(traces),
        "edges": len(rows),
        "ordinary": active,
        "coordinates": coords,
        "instrumented": evidence is not None,
        "samples_sha256": hashlib.sha256(samples).hexdigest(),
    }
