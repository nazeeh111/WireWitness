// First read the subject and expose the six internal nets after flattening.
// Then read the invariant around the unchanged original and installation.
// PLAN selects physical lane ages [127,31], [0,31] or [0,127,31] for 0,1,2.
`default_nettype none
`ifdef SUBJECT
module subject(input wire clk, run, x, en, input wire [`W-1:0] present,
    output wire dut, installed, valid, alarm, sticky);
    prim_filter #(.AsyncOn(0), .Cycles(128)) original (
        .clk_i(clk), .rst_ni(run), .enable_i(en), .filter_i(x), .filter_o(dut)
    );
    ww_instrumented wrapper (
        .clk_i(clk), .rst_ni(run), .enable_i(en), .filter_i(x), .filter_o(installed),
        .ww_present(present), .ww_valid(valid), .ww_alarm(alarm), .ww_sticky(sticky)
    );
endmodule
`else
module invariant(input wire clk, clear, x, en, input wire [`W-1:0] present, output wire ok);
    localparam integer K = `PLAN == 0 ? 31 : 0;
    reg started = 0;
    wire run = started && !clear;
    wire dut, installed, valid, alarm, sticky, orig_held, new_held;
    wire [127:0] orig_q, new_q;
    wire [7:0] phase;
    wire [126:K] slots;
    subject check (
        .clk(clk), .run(run), .x(x), .en(en), .present(present),
        .dut(dut), .installed(installed), .valid(valid), .alarm(alarm), .sticky(sticky),
        .\original.stored_vector_q (orig_q), .\original.stored_value_q (orig_held),
        .\wrapper.dut.stored_vector_q (new_q), .\wrapper.dut.stored_value_q (new_held),
        .\wrapper.observer.phase (phase), .\wrapper.observer.history (slots)
    );

    // Ghost state. Bit j represents the event from j+1 samples ago.
    // Accumulate *flags* independently of the implementation, which
    // shifts data and overwrites it in place without storing flags.
    reg [126:0] data, received;
    reg [7:0] count;
    reg earlier;
    wire [2:0] mask = present;
    wire launch = `PLAN != 0 && mask[0];
    wire early = `PLAN == 2 ? mask[2] : mask[1];
    wire late = `PLAN == 0 ? mask[0] : `PLAN == 2 && mask[1];
    wire [127:0] arrivals = {late, 95'd0, early, 30'd0, launch};
    wire [127:0] seen = {received,1'b0} | arrivals;
    wire ready = run && count == 134;
    wire hit = ready && seen[127] && data[126];
    always @(posedge clk) begin
        started <= 1;
        data <= run ? {data[125:0],x} : 0;
        received <= run ? seen[126:0] : 0;
        count <= !run ? 0 : count < 134 ? count + 1 : count;
        earlier <= run && (earlier || hit);
    end
    // At age j+1 the stored bit is one exactly for a high event with
    // at least one delivery so far. The unused MSB has age 128.
    assign ok = !started || (
        {dut,ready,hit,earlier} == {installed,valid,alarm,sticky} &&
        count <= 134 && phase == count && (K == 0 || received[30:0] == 0) &&
        slots == (data[126:K] & received[126:K]) &&
        (!run || (orig_q[126:0] == data && new_q[126:0] == data && orig_held == new_held))
    );
endmodule
`endif
`default_nettype wire
