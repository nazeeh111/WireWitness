// A fresh full signal from the original DUT anchors the event.
// Before the first synchronous reset edge the monitor has no contract.
`default_nettype none
module fifo_equiv (
    input wire i_clk, i_reset, i_wr, i_rd,
    input wire [7:0] i_data,
    output wire disagreement
);
    wire full, empty, got_full, got_empty, valid, alarm, sticky;
    wire [3:0] fill, got_fill;
    wire [7:0] head, got_head;
    sfifo #(.BW(8), .LGFLEN(3), .OPT_WRITE_ON_FULL(0)) gold (
        .i_clk(i_clk), .i_reset(i_reset), .i_wr(i_wr), .i_rd(i_rd),
        .i_data(i_data), .o_full(full), .o_empty(empty), .o_fill(fill), .o_data(head)
    );
    ww_attached attached (
        .i_clk(i_clk), .i_reset(i_reset), .i_wr(i_wr), .i_rd(i_rd),
        .i_data(i_data), .o_full(got_full), .o_empty(got_empty), .o_fill(got_fill),
        .o_data(got_head), .ww_valid(valid), .ww_alarm(alarm), .ww_sticky(sticky)
    );
    reg started = 0, captured;
    always @(posedge i_clk)
        if (i_reset) begin
            started <= 1;
            captured <= 0;
        end else if (i_wr && full) captured <= 1;

    // With the FIFO empty no data byte is promised.
    assign disagreement = started && (
        {got_full, got_empty, got_fill} != {full, empty, fill} ||
        (!empty && got_head != head) ||
        {valid, alarm, sticky} != {!i_reset, !i_reset && i_wr && full, captured});
endmodule
`default_nettype wire
