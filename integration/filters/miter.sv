`default_nettype none
// The first edge is the common reset. After that I and E are unconstrained.
// A full edge separates the current stored output from the previous one.
module filter_miter #(parameter [1:0] THRESH=2'd3)(
    input wire clk, i, e, output wire mismatch
);
    reg live=0, seen, previous, delayed_alarm, earlier;
    wire held, counted, orig, port_value, valid, alarm, sticky;
    prim_filter #(.AsyncOn(0),.Cycles(4)) unmasked (
        .clk_i(clk), .rst_ni(live), .filter_i(i), .enable_i(1'b1), .filter_o(held)
    );
    prim_filter_ctr #(.AsyncOn(0),.CntWidth(2)) count (
        .clk_i(clk), .rst_ni(live), .filter_i(i), .enable_i(1'b1),
        .thresh_i(THRESH), .filter_o(counted)
    );
`ifdef COUNTER
    prim_filter_ctr #(.AsyncOn(0),.CntWidth(2)) gold (
        .thresh_i(2'd3),
`else
    prim_filter #(.AsyncOn(0),.Cycles(4)) gold (
`endif
        .clk_i(clk), .rst_ni(live), .filter_i(i), .enable_i(e), .filter_o(orig)
    );
    ww_attached candidate (
`ifdef COUNTER
        .thresh_i(2'd3),
`endif
        .clk_i(clk), .rst_ni(live), .filter_i(i), .enable_i(e), .filter_o(port_value),
        .ww_valid(valid), .ww_alarm(alarm), .ww_sticky(sticky)
    );
    wire rose = seen && !previous && held;
    always @(posedge clk) begin
        live <= 1;
        seen <= live;
        previous <= held;
        delayed_alarm <= alarm;
        earlier <= live && (earlier || rose);
    end
    assign mismatch = live && (
        held != counted || orig != (e ? held : i) || port_value != orig ||
        !valid || (seen && delayed_alarm != rose) || sticky != (earlier || rose));
endmodule
`default_nettype wire
