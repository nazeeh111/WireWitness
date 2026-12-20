// Sample both store enables before the edge that updates the skid registers.
`timescale 1ns/1ps
`default_nettype none
module channel_tb;
    reg clk = 0, rst, s, d;
    reg [31:0] data;
    wire r, v;
    wire [31:0] out_data;
    axis_register #(.DATA_WIDTH(32), .REG_TYPE(2)) dut (
        .clk(clk), .rst(rst), .s_axis_tvalid(s), .s_axis_tready(r),
        .s_axis_tdata(data), .s_axis_tkeep(4'hf), .s_axis_tlast(1'b0),
        .s_axis_tid(8'd0), .s_axis_tdest(8'd0), .s_axis_tuser(1'b0),
        .m_axis_tvalid(v), .m_axis_tready(d), .m_axis_tdata(out_data)
    );
    wire t = dut.genblk1.temp_m_axis_tvalid_reg;
    wire [2:0] x = {s, v, t};
    wire [1:0] y = {r, d};
    wire [1:0] expected = {dut.genblk1.store_axis_input_to_temp && s,
                           dut.genblk1.store_axis_temp_to_output && t};
    wire [1:0] events, raw_events;
`ifdef ANY
    wire [1:0] code;
    wire [1:0] raw_flags = {s && v, t};
    wire [1:0] hand = {raw_flags[1] && r && !d, raw_flags[0] && !r && d};
    ww_raw baseline(.raw(x), .y(y), .events(raw_events));
`else
    wire code;
    wire flag = t || (s && v);
    wire [1:0] hand = {flag && r && !d, flag && !r && d};
    ww_raw baseline(.raw({s, v}), .y(y), .events(raw_events));
`endif
    ww_channel channel(.x(x), .y(y), .code(code), .events(events));

    integer sent, taken, i;
    task tick;
        begin
            #1 clk = 1;
            #1 clk = 0;
        end
    endtask

    task step(input [1:0] sd, input record_row);
        begin
            {s, d} = sd;
            data = sent + 1;
            #1;
            if ((^{x,y,expected,code}) === 1'bx || events !== expected ||
                hand !== expected || raw_events !== expected)
                $fatal(1, "Skid disagreement x=%b y=%b expected=%b got=%b", x,y,expected,events);
            if (record_row) $display("ROW %0d %0d %0d %0d", x, y, expected, code);
`ifndef ANY
            if (v !== (sent != taken) || (v && out_data !== taken + 1))
                $fatal(1, "Skid payload missing or out of order");
            if (s && r) sent = sent + 1;
            if (v && d) taken = taken + 1;
`endif
            tick();
        end
    endtask

    initial begin
        // A synchronous reset must clear the controls for every initial state and input.
        rst = 1;
        data = 0;
        for (i=0; i<32; i=i+1) begin
            {dut.genblk1.s_axis_tready_reg, dut.genblk1.m_axis_tvalid_reg,
             dut.genblk1.temp_m_axis_tvalid_reg, s, d} = i[4:0];
            tick();
            if ({r,v,t} !== 3'b000) $fatal(1, "Reset failed");
        end
        sent = 0;
`ifdef ANY
        rst = 0;
        for (i=0; i<32; i=i+1) begin
            {dut.genblk1.s_axis_tready_reg, dut.genblk1.m_axis_tvalid_reg,
             dut.genblk1.temp_m_axis_tvalid_reg} = i[4:2];
            step(i[1:0], 1);
        end
`else
        // Walk the prefix 00,10,10 to reach RVT=000,100,110,011 from reset.
        for (i=0; i<16; i=i+1) begin
            rst = 1;
            tick();
            rst = 0;
            sent = 0;
            taken = 0;
            if (i >= 4) step(2'b00, 0);
            if (i >= 8) step(2'b10, 0);
            if (i >= 12) step(2'b10, 0);
            step(i[1:0], 1);
            step(2'b01, 0);
            step(2'b01, 0);
            if (sent != taken || v !== 0 || t !== 0) $fatal(1, "Incomplete drain");
        end
`endif
        $display("CHANNEL PASS");
        $finish;
    end
endmodule
`default_nettype wire
