module ww_step(
    input wire clk, clear,
    input wire [1:0] probe,
    output wire outputs_ok, state_ok
);
    wire [1:0] memory, following;
    reg [1:0] delayed;
    wire valid, alarm, sticky;
    reg latched;
    ww_monitor dut(.clk(clk), .clear(clear), .probe(probe), .valid(valid),
                   .alarm(alarm), .sticky(sticky), .ww_memory(memory));
    wire match_0 = memory == 2'd0 && probe == 2'd0;
    wire match_1 = memory == 2'd0 && probe == 2'd1;
    wire match_2 = memory == 2'd0 && probe == 2'd2;
    wire match_3 = memory == 2'd0 && probe == 2'd3;
    wire match_4 = memory == 2'd1 && probe == 2'd0;
    wire match_5 = memory == 2'd1 && probe == 2'd1;
    wire match_6 = memory == 2'd1 && probe == 2'd2;
    wire match_7 = memory == 2'd1 && probe == 2'd3;
    wire match_8 = memory == 2'd2 && probe == 2'd0;
    wire match_9 = memory == 2'd2 && probe == 2'd1;
    wire match_10 = memory == 2'd2 && probe == 2'd2;
    wire match_11 = memory == 2'd2 && probe == 2'd3;
    wire match_12 = memory == 2'd3 && probe == 2'd0;
    wire match_13 = memory == 2'd3 && probe == 2'd1;
    wire match_14 = memory == 2'd3 && probe == 2'd2;
    wire match_15 = memory == 2'd3 && probe == 2'd3;
    assign following[0] = match_2 || match_3 || match_6 || match_7 || match_10 || match_11 || match_14 || match_15;
    assign following[1] = match_4 || match_5 || match_6 || match_7 || match_12 || match_13 || match_14 || match_15;
    wire expected = match_8 || match_10 || match_12 || match_14;
    assign outputs_ok = (valid == !clear) && (alarm == (!clear && expected));
    always @(posedge clk) begin
        delayed <= clear ? 0 : following;
        latched <= !clear && (sticky || expected);
    end
    assign state_ok = (memory == delayed) && (sticky == latched);
endmodule
