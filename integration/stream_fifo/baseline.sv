// Synthesis and simulation controls. Always preserve every source DUT port.
`default_nettype none
module ww_attached (
    input wire i_clk, i_reset, i_wr,
    input wire [7:0] i_data,
    output wire o_full,
    output wire [3:0] o_fill,
    input wire i_rd,
    output wire [7:0] o_data,
    output wire o_empty
`ifndef WW_BARE
    , output wire ww_valid, ww_alarm, output reg ww_sticky
`endif
);
    sfifo #(.BW(8), .LGFLEN(3), .OPT_WRITE_ON_FULL(0)) ww_subject (.*);

`ifndef WW_BARE
`ifdef WW_COUNTER
    // Same two request pins as the generated observer.
    reg [3:0] count;
    wire full = count[3];  // The reachable range is 0 through 8.
    wire push = i_wr && !full;
    wire pop = i_rd && count != 0;
    always @(posedge i_clk)
        if (i_reset) count <= 0;
        else if (push != pop)
            count <= count + (push ? 4'd1 : -4'd1);
`else
    // The direct tap is permitted only in this comparison.
    wire full = o_full;
`endif
    assign ww_valid = !i_reset;
    assign ww_alarm = ww_valid && i_wr && full;
    always @(posedge i_clk)
        if (i_reset) ww_sticky <= 0;
        else if (ww_alarm) ww_sticky <= 1;
`endif
endmodule
`default_nettype wire
