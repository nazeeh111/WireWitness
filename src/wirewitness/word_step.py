"""Independent two-frame Yosys check for the shared-memory reporter.

Ghost queues contain the receipt and value of *each* pending event. One
arbitrary physical address and the next read address suffice to induct on
the correspondence. No initial contents or power-of-two period are assumed.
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
    first = min(rtl.ages)
    r = rtl.delay - first
    lanes = {a: i for i, a in enumerate(rtl.ages)}

    def scatter(name):
        return (
            "{"
            + ", ".join(
                f"{name}[{lanes[a]}]" if a in lanes else "1'b0"
                for a in range(rtl.delay, first - 1, -1)
            )
            + "}"
        )

    def packed(indices):
        return (
            "{" + ", ".join(f"high[{i}], (seen[{i}] && !high[{i}])" for i in reversed(indices)) + "}"
        )

    a, w, L = bank.address, bank.width, bank.depth
    phase = rtl.fill.bit_length()
    ram_ports = "\n".join(f"        .\\store.memory[{i}] (memory[{i}])," for i in range(1 << a))
    ff = [age - first for age, length in bank.blocks if length == 1]
    age_ports = f"    wire [{2 * len(ff) - 1}:0] history;\n" if ff else ""
    check_history = f"\n        && history == {packed(ff)}" if ff else ""
    starts = [age - first for age in bank.columns]
    last = packed([s + L - 1 for s in starts])
    offsets = packed([f"{s}+dist1-1" for s in starts])
    return f"""module ww_step(
    input wire clk, clear,
    input wire [{len(lanes) - 1}:0] probe, present,
    input wire [{a - 1}:0] address,
    output wire outputs_ok, state_ok
);
    localparam integer L = {L}, R = {r}, FILL = {rtl.fill};
    wire valid, known, alarm, sticky;
    wire [{phase - 1}:0] phase;
    wire [{w - 1}:0] word;
    wire [{w - 1}:0] memory [0:{(1 << a) - 1}];
    wire [{a - 1}:0] cursor, following;
{age_ports}    ww_monitor dut(
{ram_ports}
        .\\store.cursor (cursor), .\\store.following (following), .*
    );
    // One bit per slot for each of received and high. The leftmost
    // slot is combinational and leaves the queue on this edge.
    reg [R-1:0] seen, high;
    reg [{phase - 1}:0] elapsed;
    reg held, applied;
    reg [{a - 1}:0] chosen;
    wire [R:0] mask = {scatter("present")};
    wire [R:0] bits = {scatter("probe")};
    wire [R:0] got = mask | {{seen,1'b0}};
    wire [R:0] value = (bits & mask) | ({{high,1'b0}} & ~mask);
    wire ready = !clear && elapsed == FILL;
    wire answered = ready && got[R];
    wire hit = answered && value[R];

    // Before its first live write a row may contain arbitrary data.
    // Distance zero is dead. The oldest word has its own read register.
    function automatic live(input [{a - 1}:0] index);
        reg [{a}:0] dist1;
        reg [{w - 1}:0] expected;
        begin
            dist1 = cursor >= index ? cursor - index : cursor + L - index;
            expected = {offsets};
            live = index >= L || index == cursor ||
                (elapsed < dist1 ? expected == 0 : memory[index] == expected);
        end
    endfunction
    wire [{w - 1}:0] oldest = {last};
    wire invariant = elapsed <= FILL && phase == elapsed && cursor < L &&
        held == sticky && (high & ~seen) == 0 &&
        (elapsed < L ? oldest == 0 : word == oldest){check_history};
    wire [{a - 1}:0] next_row = cursor+1 == L ? 0 : cursor+1;
    wire applies = clear || (invariant && live(address) && live(next_row));
    assign outputs_ok = (!applies ||
        ({{valid,known,alarm}} == {{ready,answered,hit}} &&
         (clear || (following == next_row && cursor != following))));
    always @(posedge clk) begin
        chosen <= address;
        applied <= applies;
        seen <= clear ? 0 : got[R-1:0];
        high <= clear ? 0 : value[R-1:0];
        held <= !clear && (held || hit);
        elapsed <= clear ? 0 : elapsed < FILL ? elapsed + 1 : elapsed;
    end
    assign state_ok = !applied || (invariant && live(chosen));
endmodule
"""
