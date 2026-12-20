`timescale 1ns/1ps
// Replay an arbitrary pre-edge sample by loading the selected upstream registers.
// The first three designs expose combinational controls. UART needs one real edge.
module cut_tb;
    integer i;
    reg clk = 0;
`ifdef I2C_MASTER
    reg [4:0] x;
    reg [2:0] y;
    i2c_master d(.clk(clk), .rst(1'b0), .s_axis_cmd_address(7'h2a),
        .s_axis_cmd_start(x[4]), .s_axis_cmd_read(x[3]), .s_axis_cmd_write(x[2]),
        .s_axis_cmd_write_multiple(x[1]), .s_axis_cmd_stop(x[0]),
        .s_axis_cmd_valid(y[2]), .stop_on_idle(y[0]));
    task sample;
        d.state_reg = d.STATE_ACTIVE_WRITE;
        d.phy_state_reg = d.PHY_STATE_ACTIVE;
        d.addr_reg = 7'h2a;
        d.s_axis_cmd_ready_reg = y[1];
        #1;
        $display("ROW %d %d %d", x, y, {d.phy_start_bit, d.phy_stop_bit, d.s_axis_data_tready_next});
    endtask
`elsif I2C_SLAVE
    reg [5:0] x;
    reg [1:0] y;
    i2c_slave d(.clk(clk), .rst(1'b0), .m_axis_data_tready(y[1]), .release_bus(y[0]));
    task sample;
        d.state_reg = d.STATE_WRITE_1;
        d.sda_i_reg = 1;
        d.last_sda_i_reg = 1;
        {d.scl_i_reg, d.last_scl_i_reg, d.scl_o_reg, d.data_valid_reg,
            d.data_out_reg_valid_reg, d.m_axis_data_tvalid_reg} = x;
        #1;
        $display("ROW %d %d %d", x, y, {!d.scl_o_next, d.state_next == d.STATE_WRITE_2,
            d.data_out_reg_valid_next, d.m_axis_data_tvalid_next});
    endtask
`elsif AXIS_TAP
    reg [4:0] x;
    reg [1:0] y;
    axis_tap d(.clk(clk), .rst(1'b0), .tap_axis_tready(x[2]),
        .tap_axis_tvalid(x[1]), .tap_axis_tlast(x[0]));
    task sample;
        d.state_reg = x[4:3];
        {d.m_axis_tready_int_reg, d.frame_reg} = y;
        #1;
        $display("ROW %d %d %d", x, y, {d.store_last_word, d.m_axis_tvalid_int,
            d.m_axis_tlast_int, d.state_next == d.STATE_WAIT});
    endtask
`elsif UART_TX
    reg [4:0] x;
    reg [2:0] y;
    uart_tx d(.clk(clk), .rst(1'b0), .s_axis_tvalid(y[2]), .s_axis_tdata(8'h55), .prescale(16'd8));
    task sample;
        d.prescale_reg = 0;
        d.bit_cnt = x[4:1];
        d.data_reg = {8'hca, x[0]};
        {d.txd_reg, d.s_axis_tready_reg} = y[1:0];
        #1; clk = 1; #1;
        $display("ROW %d %d %d", x, y, {d.txd, d.s_axis_tready, d.bit_cnt == 0});
        clk = 0;
    endtask
`endif
    initial begin
        #1;
        for (i = 0; i < (1 << ($bits(x)+$bits(y))); i = i+1) begin
            {x, y} = i;
            sample();
        end
        $display("CUT PASS");
        $finish;
    end
endmodule
