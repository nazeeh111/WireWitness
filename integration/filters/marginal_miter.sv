// Rising-edge comparison. First edge in reset. Other inputs unconstrained.
// MODE 0 exported flattened bundle, 1 separate monitor clear, 2 source wrapper.
`default_nettype none
module marginal_miter #(
    parameter integer WIDTH=3, MODE=0, FAULT=0
) (
    input wire clk, rst, rearm, i, e,
    output wire mismatch
);
    reg started = 0;
    wire reset = !started || rst;
    wire clear = reset || ((MODE == 1) && rearm);
    wire original, exported, valid, alarm, sticky;
    prim_filter #(.AsyncOn(0), .Cycles(5)) gold(
        .clk_i(clk), .rst_ni(!reset), .filter_i(i), .enable_i(e), .filter_o(original)
    );
    generate
        if (MODE == 1) begin : separate
            wire [WIDTH-1:0] bus;
            ww_exposed tapped (
                .clk_i(clk), .rst_ni(!reset), .filter_i(i), .enable_i(e),
                .filter_o(exported), .ww_taps(bus)
            );
            ww_monitor observer (
                .clk(clk), .clear(FAULT == 3 ? reset : clear), .probe(bus),
                .valid(valid), .alarm(alarm), .sticky(sticky)
            );
        end else if (MODE == 2) begin : source
            ww_attached attached (
                .clk_i(clk), .rst_ni(!reset), .filter_i(i), .enable_i(e),
                .filter_o(exported), .ww_valid(valid), .ww_alarm(alarm), .ww_sticky(sticky)
            );
        end else begin : flat
            ww_instrumented bundled (
                .clk_i(clk), .rst_ni(!reset), .filter_i(i), .enable_i(e),
                .filter_o(exported), .ww_valid(valid), .ww_alarm(alarm), .ww_sticky(sticky)
            );
        end
    endgenerate

    // No reading of the original storage or taps in the reference.
    // Opposite-level runs saturate on their fifth sample even during bypass.
    reg [2:0] highs, lows;
    reg held, earlier;
    reg [3:0] active;
    wire ready = !clear && active[3];
    wire rejected = ready && (e || FAULT == 2) && !i && !held &&
        (highs == (FAULT == 1 ? 3'd3 : 3'd4));
    always @(posedge clk) begin
        started <= 1;
        if (reset) begin
            highs <= 0;
            lows <= 0;
            held <= 0;
        end else begin
            highs <= !i ? 0 : (highs == 5 ? highs : highs + 1'b1);
            lows <= i ? 0 : (lows == 5 ? lows : lows + 1'b1);
            if (i && highs == 4) held <= 1;
            if (!i && lows == 4) held <= 0;
        end
        active <= clear ? 0 : {active[2:0], 1'b1};
        earlier <= !clear && (earlier || rejected);
    end
    wire wrong_port = original != exported || (!reset && original != (e ? held : i));
    assign mismatch = (clear && (valid || alarm)) || (started && (wrong_port ||
        {ready, rejected, earlier} != {valid, alarm, sticky}));
endmodule
`default_nettype wire
