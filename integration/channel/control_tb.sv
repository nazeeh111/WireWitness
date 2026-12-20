// Enumerate both edges of the control recurrence and all circuit inputs.
`timescale 1ns/1ps
`default_nettype none
module control_tb;
    reg clk = 0, rst, s, d;
    wire r, v;
    axis_register #(.DATA_WIDTH(32), .REG_TYPE(2)) dut (
        .clk(clk), .rst(rst), .s_axis_tvalid(s), .s_axis_tready(r),
        .s_axis_tdata(32'd0), .s_axis_tkeep(4'hf), .s_axis_tlast(1'b0),
        .s_axis_tid(8'd0), .s_axis_tdest(8'd0), .s_axis_tuser(1'b0),
        .m_axis_tvalid(v), .m_axis_tready(d)
    );
    wire t = dut.genblk1.temp_m_axis_tvalid_reg;
    wire [1:0] events = {dut.genblk1.store_axis_input_to_temp && s,
                         dut.genblk1.store_axis_temp_to_output && t};
    reg [1:0] sample;
    reg [2:0] x;
    reg c;
    reg [1:0] y;
    wire tx, code;
    wire [1:0] rx, decoded, raw;
    ww_sender sender(.x(x), .code(tx));
    ww_receiver receiver(.code(c), .y(y), .events(rx));
    ww_channel both(.x(x), .y(y), .code(code), .events(decoded));
    ww_raw baseline(.raw(x[2:1]), .y(y), .events(raw));

    integer i;
    initial begin
        for (i=0; i<64; i=i+1) begin
            {rst, dut.genblk1.s_axis_tready_reg, dut.genblk1.m_axis_tvalid_reg,
             dut.genblk1.temp_m_axis_tvalid_reg, s, d} = i[5:0];
            #1;
            if ({rst,r,v,t,s,d} !== i[5:0]) $fatal(1, "Control deposit failed");
            sample = events;
            #1 clk = 1;
            #1 clk = 0;
            $display("EDGE %0d %0d %0d", i, {r,v,t}, sample);
        end
        for (i=0; i<32; i=i+1) begin
            {x,y} = i[4:0];
            c = i[2];
            #1;
            $display("WIRE %0d %0d %0d %0d %0d %0d", i, tx, rx, code, decoded, raw);
        end
        $display("CONTROL PASS");
        $finish;
    end
endmodule
`default_nettype wire
