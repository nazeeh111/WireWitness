"""Two-frame Yosys check of the complete synchronous word transition.

Compare both data rails, the physical RAM read and an arbitrary addressed
write or hold on the same step. The delay theorem is in theory/qdelay.
"""

from __future__ import annotations


def check_script(bank):
    depth = 1 << bank.address
    return f"""read_verilog -sv -noautowire monitor.sv
hierarchy -check -top ww_monitor
proc
select -assert-none a:init t:$meminit* t:*latch*
select -assert-count 1 ww_delay_store/t:$memrd
select -assert-count 1 ww_delay_store/t:$memwr_v2
memory_map
flatten
opt_clean
check -assert
select -assert-none t:*latch* t:*ff* t:$dff %d %u
select -assert-none t:$dff r:CLK_POLARITY=1'1 %d r:CLK_POLARITY=1 %d
select -assert-none t:$dff w:clk %co1:+[$dff,CLK] %d
select -module ww_monitor
select -assert-count {depth} w:store.memory*
expose w:store.memory* w:store.cursor w:store.following w:phase w:word{" w:history" if bank.history_bits else ""}
select -clear
read_verilog -sv -noautowire step.sv
prep -top ww_step -flatten
check -assert
opt -fine
simplemap
opt -fine
sat -verify -seq 1 -enable_undef -set-def-inputs -set-init-def -prove outputs_ok 1
sat -verify -seq 2 -enable_undef -set-def-inputs -set-init-def -prove-skip 1 -prove state_ok 1
"""


def miter(rtl, bank):
    """Read old outputs in parallel and predict the next state without using the emitter."""
    a, w, L = bank.address, bank.width, bank.depth
    phase = rtl.fill.bit_length()
    lanes = {a: i for i, a in enumerate(rtl.ages)}
    gaps = [age for age, _ in bank.blocks]
    regs = [age for age, size in bank.blocks if size == 1]
    columns = bank.columns

    def bus(items):
        return "{" + ", ".join(reversed(items)) + "}"

    def scatter(name):
        return bus([f"{name}[{lanes[t]}]" if t in lanes else "1'b0" for t in [*gaps, rtl.delay]])

    def prior(j):
        bits = []
        for age in gaps:
            if age in columns:
                bits.append(f"(warm && word[{2 * columns.index(age) + j}])")
            else:
                bits.append(f"history[{2 * regs.index(age) + j}]")
        return bus(["1'b0", *bits])

    def pack(ages):
        pairs = []
        for age in ages:
            i = gaps.index(age)
            pairs.extend([f"negative[{i}]", f"positive[{i}]"])
        return bus(pairs)

    ram_ports = "\n".join(f"        .\\store.memory[{i}] (memory[{i}])," for i in range(1 << a))
    history = ""
    update = ""
    condition = ""
    if regs:
        history = f"""    wire [{bank.history_bits - 1}:0] history;
    reg [{bank.history_bits - 1}:0] expected_history;
"""
        update = f"        expected_history <= clear ? 0 : {pack(regs)};\n"
        condition = " && history == expected_history"
    return f"""module ww_step(
    input wire clk, clear,
    input wire [{len(lanes) - 1}:0] probe, present,
    input wire [{a - 1}:0] address,
    output wire outputs_ok, state_ok
);
    localparam integer L = {L}, DUE = {len(gaps)}, FILL = {rtl.fill};
    wire valid, known, alarm, sticky;
    wire [{phase - 1}:0] phase;
    wire [{w - 1}:0] word;
    wire [{w - 1}:0] memory [0:{(1 << a) - 1}];
    wire [{a - 1}:0] cursor, following;
{history}    ww_monitor dut(
{ram_ports}
        .\\store.cursor (cursor), .\\store.following (following), .*
    );

    // A marked reading supplies a fresh positive or negative rail.
    // An absent one passes through both rails of the preceding block.
    wire warm = !clear && phase >= L;
    wire [DUE:0] mask = {scatter("present")};
    wire [DUE:0] bits = {scatter("probe")};
    wire [DUE:0] positive = (bits & mask) | (~mask & {prior(1)});
    wire [DUE:0] negative = (~bits & mask) | (~mask & {prior(0)});
    wire [{w - 1}:0] incoming = {pack(columns)};
    wire ready = !clear && phase == FILL;
    wire answered = ready && (positive[DUE] || negative[DUE]);
    wire hit = ready && positive[DUE];
    wire [{a - 1}:0] next_row = cursor+1 == L ? 0 : cursor+1;
    wire active = !clear && cursor < L && phase <= FILL;
    assign outputs_ok = {{valid,known,alarm}} == {{ready,answered,hit}} &&
        (!active || (following == next_row && cursor != following));

    // Any old binary contents are permitted, including spare codes.
    // On clear only the original controls and direct registers matter.
    reg advance, reset, expected_sticky;
    reg [{a - 1}:0] chosen, expected_cursor;
    reg [{w - 1}:0] expected_slot, expected_word;
    reg [{phase - 1}:0] expected_phase;
    always @(posedge clk) begin
        advance <= active;
        reset <= clear;
        chosen <= address;
        expected_slot <= address == cursor ? incoming : memory[address];
        expected_word <= memory[next_row];
        expected_cursor <= clear ? 0 : next_row;
        expected_phase <= clear ? 0 : phase < FILL ? phase + 1 : phase;
{update}        expected_sticky <= !clear && (sticky || hit);
    end
    wire control = phase == expected_phase && sticky == expected_sticky &&
        cursor == expected_cursor{condition};
    assign state_ok = (!(reset || advance) || control) &&
        (!advance || (word == expected_word && memory[chosen] == expected_slot));
endmodule
"""
