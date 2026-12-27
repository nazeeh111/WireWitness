"""Read the original RTL through Icarus without WireWitness or Yosys."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "examples/trial"
EX = ROOT / "src/wirewitness/examples"
DS = ROOT / "integration"
SOURCES = {
    "coverage": (
        7,
        8,
        [[], [1]],
        [CASES / "coverage/coverage.sv"],
        """
    wire [6:0] labels;
    wire hit;
    coverage dut(clk,!rst,cmd[2:0],labels,hit);
    wire [7:0] state=dut.mode, word=labels;""",
    ),
    "reserve": (
        3,
        4,
        [[], *([1] + [3] * k for k in range(6))],
        [CASES / "reserve/reserve.sv"],
        """
    wire [2:0] labels;
    wire hit;
    reserve dut(clk,!rst,cmd[1:0],labels,hit);
    wire [7:0] state=dut.q, word=labels;""",
    ),
    "mailbox": (
        3,
        4,
        [[], [1]],
        [EX / "mailbox.sv"],
        """
    wire full;
    mailbox dut(.clk(clk),.rst(rst),.put(cmd[0]),.take(cmd[1]),.payload(8'h79),.full(full));
    wire [7:0] state=full, word={cmd[1],cmd[0],full};
    wire hit=dut.dropped;""",
    ),
    "phase": (
        4,
        4,
        [[1] * k for k in range(4)],
        [EX / "phase.sv"],
        """
    wire [3:0] slot;
    wire [2:0] early;
    wire hit;
    phase dut(.clk(clk),.rst(rst),.request(cmd[1]),.advance(cmd[0]),.slot(slot),.early(early),.late_request(hit));
    wire [7:0] state=slot, word={cmd[1],early};""",
    ),
    "stream_fifo": (
        2,
        4,
        [[2] * k for k in range(9)],
        [DS / "stream_fifo/sfifo.v"],
        """
    wire full;
    wire [3:0] fill;
    sfifo #(.BW(8),.LGFLEN(3),.OPT_WRITE_ON_FULL(0)) dut(
        .i_clk(clk),.i_reset(rst),.i_wr(cmd[1]),.i_rd(cmd[0]),.i_data(8'h59),.o_full(full),.o_fill(fill));
    wire [7:0] state=fill, word={full,cmd[1]};
    wire hit=cmd[1] && full;""",
    ),
    "arbiter": (
        4,
        256,
        [[], *([16 << i] for i in range(4)), *([16 << i, 15] for i in range(3))],
        [DS / "arbiter/priority_encoder.v", DS / "arbiter/arbiter.v"],
        """
    wire [3:0] grant;
    wire [1:0] encoded;
    wire valid;
    arbiter #(.PORTS(4),.ARB_TYPE_ROUND_ROBIN(1),.ARB_BLOCK(1),.ARB_BLOCK_ACK(1),.ARB_LSB_HIGH_PRIORITY(1)) dut(
        clk,rst,cmd[7:4],cmd[3:0],grant,valid,encoded);
    wire [7:0] state={dut.mask_reg,grant}, word={valid,encoded,cmd[0]};
    wire hit=grant[0] && !cmd[0];""",
    ),
    "axis_scan": (
        4,
        4,
        [[], [0], [0, 2], [0, 2, 2]],
        [DS / "axis_scan/axis_register.v"],
        """
    wire ready,valid;
    axis_register #(.DATA_WIDTH(32),.REG_TYPE(2)) dut(
        .clk(clk),.rst(rst),.s_axis_tdata(32'h0),.s_axis_tkeep(4'hf),.s_axis_tvalid(cmd[1]),
        .s_axis_tready(ready),.s_axis_tlast(1'b0),.s_axis_tid(8'h0),.s_axis_tdest(8'h0),.s_axis_tuser(1'b0),
        .m_axis_tready(cmd[0]),.m_axis_tvalid(valid));
    wire [7:0] state={dut.genblk1.temp_m_axis_tvalid_reg,valid,ready},word={cmd[1],ready,valid,cmd[0]};
    wire hit=dut.genblk1.store_axis_input_to_temp && cmd[1];""",
    ),
}


def wires(name, width):
    return [f"{name}[{i}]" for i in range(width)]


# Both lists are ordered from bit zero upward, as wired in the independent benches.
BUS = {
    "coverage": (wires("command", 3), wires("word", 7)),
    "reserve": (wires("command", 2), wires("word", 3)),
    "mailbox": (["put", "take"], ["full", "put", "take"]),
    "phase": (["advance", "request"], [*wires("early", 3), "request"]),
    "stream_fifo": (["i_rd", "i_wr"], ["i_wr", "o_full"]),
    "arbiter": (
        [*wires("acknowledge", 4), *wires("request", 4)],
        ["acknowledge[0]", *wires("grant_encoded", 2), "grant_valid"],
    ),
    "axis_scan": (
        ["m_axis_tready", "s_axis_tvalid"],
        ["m_axis_tready", "m_axis_tvalid", "s_axis_tready", "s_axis_tvalid"],
    ),
}


def project(case):
    if case in ("coverage", "reserve"):
        return CASES / case / "project.json"
    if case in ("mailbox", "phase"):
        return EX / (case + ".json")
    return DS / case / "project.json"


def sample(case, work):
    width, count, prefixes, files, signals = SOURCES[case]
    drives = []
    for prefix in prefixes:
        drives.append(f"for (i=0; i<{count}; i=i+1) begin")
        drives.append("tick(-1,0);")
        drives.extend(f"tick({cmd},0);" for cmd in prefix)
        drives.append("tick(i,1); end")
    source = (
        """
module reference;
    reg clk=0, rst=0, sticky;
    reg [7:0] cmd;
    integer i;
"""
        + signals
        + """
    always @(posedge clk) sticky <= rst ? 0 : sticky | hit;
    task tick(input integer code, input echo);
        reg [7:0] was, w;
        reg old, alarm;
        begin
            rst=(code < 0); cmd=rst ? 0 : code; #1;
            was=state; w=word; old=sticky; alarm=hit;
            clk=1; #1;
            if (rst && sticky!==0) $fatal(1,"clear failed");
            if (!rst && sticky!==(old|alarm)) $fatal(1,"sticky failed");
            if (echo) $display("%d %d %d %d %d",was,w,alarm,state,cmd);
            clk=0; #1;
        end
    endtask
    initial begin
"""
        + "\n".join(drives)
        + """
    end
endmodule
"""
    )
    top = work / "reference.sv"
    top.write_text(source)
    subprocess.run(
        ["iverilog", "-g2012", "-s", "reference", "-o", "reference.vvp", *files, top],
        cwd=work,
        check=True,
        timeout=90,
    )
    output = subprocess.check_output(["vvp", "reference.vvp"], cwd=work, text=True, timeout=90)
    # int() rejects unresolved X or Z as well as unrelated simulator diagnostics.
    moves = [tuple(map(int, row.split())) for row in output.splitlines()]
    states = {s for s, _, _, _, _ in moves}
    if (
        len(moves) != count * len(prefixes)
        or len(states) != len(prefixes)
        or {s for _, _, _, s, _ in moves} - states
        or {(s, cmd) for s, _, _, _, cmd in moves} != {(s, c) for s in states for c in range(count)}
        or any(y not in (0, 1) or not 0 <= w < 2**width for _, w, y, _, _ in moves)
    ):
        raise ValueError(f"{case}: incomplete Icarus graph")
    return moves[0][0], moves, width
