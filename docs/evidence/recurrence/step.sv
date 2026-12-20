module ww_step(
    input wire clk, clear,
    input wire [1:0] probe,
    output wire outputs_ok, state_ok
);
    wire [3:0] memory, following;
    reg [3:0] delayed;
    wire valid, alarm, sticky;
    reg latched;
    ww_monitor dut(.clk(clk), .clear(clear), .probe(probe), .valid(valid),
                   .alarm(alarm), .sticky(sticky), .ww_memory(memory));
    wire match_0 = memory == 4'd0 && probe == 2'd0;
    wire match_1 = memory == 4'd0 && probe == 2'd1;
    wire match_2 = memory == 4'd0 && probe == 2'd2;
    wire match_3 = memory == 4'd0 && probe == 2'd3;
    wire match_4 = memory == 4'd1 && probe == 2'd0;
    wire match_5 = memory == 4'd1 && probe == 2'd1;
    wire match_6 = memory == 4'd1 && probe == 2'd2;
    wire match_7 = memory == 4'd1 && probe == 2'd3;
    wire match_8 = memory == 4'd2 && probe == 2'd0;
    wire match_9 = memory == 4'd2 && probe == 2'd1;
    wire match_10 = memory == 4'd2 && probe == 2'd2;
    wire match_11 = memory == 4'd2 && probe == 2'd3;
    wire match_12 = memory == 4'd3 && probe == 2'd0;
    wire match_13 = memory == 4'd3 && probe == 2'd1;
    wire match_14 = memory == 4'd3 && probe == 2'd2;
    wire match_15 = memory == 4'd3 && probe == 2'd3;
    wire match_16 = memory == 4'd4 && probe == 2'd0;
    wire match_17 = memory == 4'd4 && probe == 2'd1;
    wire match_18 = memory == 4'd4 && probe == 2'd2;
    wire match_19 = memory == 4'd4 && probe == 2'd3;
    wire match_20 = memory == 4'd5 && probe == 2'd0;
    wire match_21 = memory == 4'd5 && probe == 2'd1;
    wire match_22 = memory == 4'd5 && probe == 2'd2;
    wire match_23 = memory == 4'd5 && probe == 2'd3;
    wire match_24 = memory == 4'd6 && probe == 2'd0;
    wire match_25 = memory == 4'd6 && probe == 2'd1;
    wire match_26 = memory == 4'd6 && probe == 2'd2;
    wire match_27 = memory == 4'd6 && probe == 2'd3;
    wire match_28 = memory == 4'd7 && probe == 2'd0;
    wire match_29 = memory == 4'd7 && probe == 2'd1;
    wire match_30 = memory == 4'd7 && probe == 2'd2;
    wire match_31 = memory == 4'd7 && probe == 2'd3;
    wire match_32 = memory == 4'd8 && probe == 2'd0;
    wire match_33 = memory == 4'd8 && probe == 2'd1;
    wire match_34 = memory == 4'd8 && probe == 2'd2;
    wire match_35 = memory == 4'd8 && probe == 2'd3;
    assign following[0] = match_2 || match_3 || match_4 || match_7 || match_9 || match_10 || match_12 || match_15 || match_17 || match_18 || match_20 || match_23 || match_25 || match_26 || match_28 || match_31 || match_33 || match_35;
    assign following[1] = match_6 || match_8 || match_10 || match_11 || match_12 || match_13 || match_15 || match_17 || match_22 || match_24 || match_26 || match_27 || match_28 || match_29 || match_31 || match_33 || match_35;
    assign following[2] = match_14 || match_16 || match_18 || match_19 || match_20 || match_21 || match_22 || match_23 || match_24 || match_25 || match_26 || match_27 || match_28 || match_29 || match_31 || match_33 || match_35;
    assign following[3] = match_30 || match_32 || match_34;
    wire expected = match_34 || match_35;
    assign outputs_ok = (valid == !clear) && (alarm == (!clear && expected));
    always @(posedge clk) begin
        delayed <= clear ? 0 : following;
        latched <= !clear && (sticky || expected);
    end
    assign state_ok = (memory == delayed) && (sticky == latched);
endmodule
