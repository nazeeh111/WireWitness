// Two elaborations let the invariant see real registers without modifying the export.
`default_nettype none
`ifdef SUBJECT
module subject(input wire clk, run, x, en, input wire [1:0] present,
    output wire dut, installed, valid, known, alarm, sticky);
    prim_filter #(.AsyncOn(0), .Cycles(128)) original (
        .clk_i(clk), .rst_ni(run), .enable_i(en), .filter_i(x), .filter_o(dut)
    );
    ww_instrumented wrapper (
        .clk_i(clk), .rst_ni(run), .enable_i(en), .filter_i(x), .filter_o(installed),
        .ww_present(present), .ww_valid(valid), .ww_known(known), .ww_alarm(alarm), .ww_sticky(sticky)
    );
endmodule
`else
module invariant(input wire clk, clear, x, en, input wire [1:0] present, output wire ok);
    localparam integer B = `BLOCK, W = $clog2(3**B);
    localparam integer N = 96/B * W + $clog2(3**(96%B));
    reg started = 0;
    wire run = started && !clear;
    wire dut, installed, valid, known, alarm, sticky, old_y, new_y;
    wire [127:0] old_q, new_q;
    wire [7:0] phase;
    wire [N-1:0] actual, expected;
    subject check (
        .clk(clk), .run(run), .x(x), .en(en), .present(present),
        .dut(dut), .installed(installed), .valid(valid), .known(known), .alarm(alarm), .sticky(sticky),
        .\original.stored_vector_q (old_q), .\original.stored_value_q (old_y),
        .\wrapper.dut.stored_vector_q (new_q), .\wrapper.dut.stored_value_q (new_y),
        .\wrapper.observer.phase (phase), .\wrapper.observer.history (actual)
    );

    // Ghost queues track actual inputs and receipt times. An early reading
    // enters 31 clocks after launch, reaches the final tap 96 clocks later.
    reg [126:0] source;
    reg [95:0] early;
    reg [7:0] count;
    reg held;
    wire ready = run && count == 134;
    wire answered = ready && (early[95] || present[0]);
    wire hit = answered && source[126];
    always @(posedge clk) begin
        started <= 1;
        source <= run ? {source[125:0], x} : 0;
        early <= run ? {early[94:0], present[1]} : 0;
        count <= !run ? 0 : count < 134 ? count + 1 : count;
        held <= run && (held || hit);
    end

    // Little-endian base-three interpretation of the ghost queues. No
    // subtraction, oldest-digit comparator or DUT transition expression.
    for (genvar i=0; i<96; i=i+B) begin: block
        localparam integer L = i+B > 96 ? 96-i : B;
        localparam integer A = $clog2(3**L);
        wire [A-1:0] sum [0:L];
        assign sum[0] = 0;
        for (genvar j=0; j<L; j=j+1) begin: trit
            assign sum[j+1] = sum[j] +
                (early[i+j] ? (source[31+i+j] ? 2 : 1)*(3**j) : 0);
        end
        assign expected[(i/B)*W+:A] = sum[L];
    end
    assign ok = !started || (
        {dut,ready,answered,hit,held} == {installed,valid,known,alarm,sticky} &&
        count <= 134 && phase == count && actual == expected &&
        (!run || (old_q[126:0] == source && new_q[126:0] == source && old_y == new_y))
    );
endmodule
`endif
`default_nettype wire
