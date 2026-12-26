// Compare the mapped registered harness with the original port and an
// independent run counter. The first launch asserts reset. Later inputs
// are arbitrary each sampled edge. A full reset pulse must be sampled.
`default_nettype none
module installed_miter(
    input wire clk, rst_n, raw, enable,
    output wire mismatch
);
    reg [2:0] past = 0;
    wire launch_n = past[0] && rst_n;
    wire value, ready, alarm, seen;
    installed observed(
        .clk(clk), .rst_n(launch_n), .raw(raw), .enable(enable),
        .value(value), .ready(ready), .alarm(alarm), .seen(seen)
    );
    reg e, d, run_n;
    reg original_q, expected_q, ready_q, alarm_q, seen_q;
    wire original;
    prim_filter #(.AsyncOn(0), .Cycles(5)) reference (
        .clk_i(clk), .rst_ni(run_n), .enable_i(e), .filter_i(d),
        .filter_o(original)
    );
    reg [2:0] highs, lows;
    reg [3:0] active;
    reg held, earlier;
    wire valid = run_n && active[3];
    wire hit = valid && e && !d && !held && (highs == 4);
    always @(posedge clk) begin
        past <= {past[1:0], 1'b1};
        {run_n, d, e} <= {launch_n, raw, enable};
        original_q <= original;
        expected_q <= e ? (held && run_n) : d;
        if (!run_n) begin
            highs <= 0;
            lows <= 0;
            held <= 0;
        end else begin
            highs <= !d ? 0 : (highs == 5 ? highs : highs + 1'b1);
            lows <= d ? 0 : (lows == 5 ? lows : lows + 1'b1);
            if (d && highs == 4) held <= 1;
            if (!d && lows == 4) held <= 0;
        end
        active <= run_n ? {active[2:0], 1'b1} : 0;
        earlier <= run_n && (hit || earlier);
`ifdef ORIGINAL
        {ready_q,alarm_q,seen_q} <= {run_n,d,e};
`else
        {ready_q,alarm_q,seen_q} <= {valid,hit,earlier};
`endif
    end
    // Ignore only the uninitialized pipeline and the sticky capture
    // on the very first reset edge, which still reads the old flag.
    assign mismatch = (past[1] && ({original_q,expected_q,ready_q,alarm_q} !=
                                  {value,value,ready,alarm})) ||
                      (past[2] && seen_q != seen);
endmodule
`default_nettype wire
