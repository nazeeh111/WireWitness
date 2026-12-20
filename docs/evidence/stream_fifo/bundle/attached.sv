// Compile with the original RTL and monitor.sv. Use ww_attached as top.
module ww_attached (
    input wire i_clk,
    input wire i_reset,
    input wire i_wr,
    input wire [7:0] i_data,
    output wire o_full,
    output wire [3:0] o_fill,
    input wire i_rd,
    output wire [7:0] o_data,
    output wire o_empty,
    output wire ww_valid,
    output wire ww_alarm,
    output wire ww_sticky
);
    sfifo #(.BW(8), .LGFLEN(3), .OPT_WRITE_ON_FULL(0)) ww_subject (
        .i_clk(i_clk),
        .i_reset(i_reset),
        .i_wr(i_wr),
        .i_data(i_data),
        .o_full(o_full),
        .o_fill(o_fill),
        .i_rd(i_rd),
        .o_data(o_data),
        .o_empty(o_empty)
    );
    ww_monitor ww_observer (
        .clk(i_clk),
        .clear(i_reset),
        .probe({i_wr, i_rd}),
        .valid(ww_valid),
        .alarm(ww_alarm),
        .sticky(ww_sticky)
    );
endmodule
