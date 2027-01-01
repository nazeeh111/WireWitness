"""External refinement of the frozen fanout graph and recovered hardware.

Call prove(work) after phase_lab.generate(work). Assumes binary, single-clock
synchronous operation. The first sampled edge clears both circuits. Every
later reset, source request and sink ready input is independent.
"""

import json
import re
import subprocess
from hashlib import sha256
from types import SimpleNamespace

from integration.fanout.study import HERE, oracle
from wirewitness.spec import require


def expand(work):
    """Recover the 52 missing drives from the original Icarus experiment."""
    graph = json.loads((HERE / "graph.json").read_bytes())
    arcs = [(s, w, int(w == 13), t, int(bits, 2)) for s, w, t, bits in graph["moves"]]
    campaign = SimpleNamespace(start=2 * graph["start"], moves=arcs)
    tags, table = oracle(campaign, work, expanded=True)
    require(
        len(tags) == 30 and len(arcs) == 188 and len(table) == 240,
        "Different broadcaster",
    )
    require(all(0 <= tag < 512 for tag in tags.values()), "Unexpected state tag width")
    require(all(0 <= s < 30 for s in tags), "Invalid oracle state")
    require((graph["start"], 0) not in {(s, d) for s, _, _, _, d in arcs}, "Expected an omitted input")
    return graph["start"], tags, table


MITER = """
module refinement(
    input wire clk, reset, send, ready0, ready1,
    output wire mismatch
);
    reg armed = 0;
    wire rst = !armed || reset;
    wire v0, v1, accept, first, held, b0, b1, b_accept, enabled, alarm, sticky;
    wire [3:0] fill, taps;
    fanout_test orig(.clk(clk), .rst(rst), .send(send), .ready0(ready0), .ready1(ready1),
        .valid0(v0), .valid1(v1), .accept_ready(accept), .first(first), .held(held), .fill(fill));
    ww_instrumented dut(.clk(clk), .rst(rst), .send(send), .ready0(ready0), .ready1(ready1),
        .valid0(b0), .valid1(b1), .accept_ready(b_accept), .ww_valid(enabled),
        .ww_alarm(alarm), .ww_sticky(sticky), .ww_taps(taps));
    reg [4:0] state;
    reg [17:0] row;
    reg seen;
    always @* case ({state, send, ready1, ready0})
@ROWS@
        default: row = 0;
    endcase
    wire [8:0] tag = {first, held, accept, v1, v0, fill};
    wire [3:0] pins = {v1, v0, ready1, ready0};
    wire event_13 = v0 && ready0 && v1 && !ready1;
    wire event_7 = v0 && ready0 && !v1 && ready1;
    wire hit = !rst && (event_13 || event_7);
    always @(posedge clk) begin
        armed <= 1;
        state <= rst ? 5'd@START@ : row[4:0];
        seen <= !rst && (seen || hit);
    end
    assign mismatch = armed && (state >= 30 || row[17:9] != tag || row[8:5] != pins ||
        taps != pins || {b0,b1,b_accept} != {v0,v1,accept} ||
        {enabled,alarm,sticky} != {!rst,hit,seen});
endmodule
"""


def prove(work):
    start, tags, table = expand(work)
    sources = " ".join(json.loads((work / "project.json").read_text())["sources"])

    def check(monitor="learned/recovered.sv", bad_arc=False):
        rows = []
        for (s, d), (w, t) in sorted(table.items()):
            if bad_arc and (s, d) == (start, 0):
                require(t == 1, "Changed omitted drive")
                t = 2
            row = (tags[s] << 9) | (w << 5) | t
            rows.append(f"        8'd{s * 8 + d}: row = 18'd{row};")
        body = MITER.replace("@START@", str(start)).replace("@ROWS@", "\n".join(rows))
        (work / "refinement.sv").write_text(body)
        script = (
            f"read_verilog -sv -defer {sources}; hierarchy -check -top fanout_test; "
            "proc; flatten; cd fanout_test; rename dut.ign_fifo_fill fill; "
            "expose w:first w:held w:fill; cd ..; "
            f"read_verilog -sv evidence/instrumented.sv {monitor}; "
            "expose ww_instrumented/w:ww_taps; read_verilog -sv -noautowire refinement.sv; "
            "hierarchy -check -top refinement; proc; flatten; opt; memory_map; opt; "
            "techmap; opt; dffunmap; aigmap; setundef -anyseq; opt_clean; check -assert; "
            "write_aiger -zinit -map graph.map graph.aig"
        )
        subprocess.run(["yosys", "-q", "-p", script], cwd=work, timeout=120, check=True)
        ports = [x.split() for x in (work / "graph.map").read_text().splitlines()]
        inputs = [x[3] for x in ports if x[0] == "input"]
        require(
            sorted(inputs) == ["clk", "ready0", "ready1", "reset", "send"], "Check all input ports"
        )
        require([x[3] for x in ports if x[0] == "output"] == ["mismatch"], "Wrong property")
        with (work / "graph.aig").open("rb") as stream:
            header = stream.readline().split()
        require(
            header[0] == b"aig" and int(header[3]) > 0 and int(header[4]) == 1,
            "Expected a sequential AIG with one mismatch output",
        )
        result = subprocess.check_output(
            ["yosys-abc", "-s", "-c", "read_aiger graph.aig; pdr"], cwd=work, timeout=120, text=True
        )
        return result

    require("Property proved." in check(), "ABC did not establish fanout refinement")
    print("ABC PDR proved the graph, outputs, pins and recovered monitor on all continuations.")
    for name in ("refinement.sv", "graph.aig"):
        print(name, sha256((work / name).read_bytes()).hexdigest())
    for label, args in [
        ("wrong target", {"bad_arc": True}),
        ("missing alarm", {"monitor": "evidence/monitor.sv"}),
    ]:
        match = re.search(r"asserted in frame (\d+)", check(**args))
        require(match, f"ABC did not reject {label}")
        print(f"Rejected {label} at frame {match[1]}")
