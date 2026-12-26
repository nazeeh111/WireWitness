// One launch edge, one capture edge. The original design uses its three
// spare capture flops to echo the launch word. Every case has eight pads.
`default_nettype none
module installed(
    input wire clk, rst_n, raw, enable,
    output reg value, ready, alarm, seen
);
    reg rst_ni, filter_i, enable_i;
    wire filter_o;
    always @(posedge clk) begin
        rst_ni <= rst_n;
        filter_i <= raw;
        enable_i <= enable;
        value <= filter_o;
    end
`ifdef ORIGINAL
    prim_filter #(.AsyncOn(0), .Cycles(5)) unit(
        .clk_i(clk), .rst_ni(rst_ni), .enable_i(enable_i),
        .filter_i(filter_i), .filter_o(filter_o)
    );
    always @(posedge clk) {ready,alarm,seen} <= {rst_ni,filter_i,enable_i};
`else
    wire ww_valid, ww_alarm, ww_sticky;
    ww_instrumented unit(
        .clk_i(clk), .rst_ni(rst_ni), .enable_i(enable_i),
        .filter_i(filter_i), .filter_o(filter_o),
        .ww_valid(ww_valid), .ww_alarm(ww_alarm), .ww_sticky(ww_sticky)
    );
    always @(posedge clk) {ready,alarm,seen} <= {ww_valid,ww_alarm,ww_sticky};
`endif
endmodule
`default_nettype wire
