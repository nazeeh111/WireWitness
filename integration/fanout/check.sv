// Use the actual regenerated pin order. The four wires are internal.
module fanout_instrumented(
    input wire clk, rst, send, ready0, ready1,
    output wire valid0, valid1, accept_ready,
    output wire enabled, alarm, sticky
);
    wire [3:0] pins;
    ww_exposed dut(
        .clk(clk), .rst(rst), .send(send), .ready0(ready0), .ready1(ready1),
        .valid0(valid0), .valid1(valid1), .accept_ready(accept_ready), .ww_taps(pins)
    );
    ww_monitor monitor(.clk(clk), .clear(rst), .probe(pins),
                       .valid(enabled), .alarm(alarm), .sticky(sticky));
endmodule

// Independent specification against the original broadcaster. The test
// commands omit all but one comparison, but this miter observes every edge.
module preservation #(parameter EXTRA_HIT = 0)(
    input wire clk, rst, send, ready0, ready1,
    output wire agrees
);
    wire a0, a1, a_ready, b0, b1, b_ready;
    wire enabled, alarm, sticky;
    fanout_test original(clk, rst, send, ready0, ready1, a0, a1, a_ready);
    fanout_instrumented installed(clk, rst, send, ready0, ready1,
                                  b0, b1, b_ready, enabled, alarm, sticky);
    wire event_13 = a0 && ready0 && a1 && !ready1;
    wire event_7 = a0 && ready0 && !a1 && ready1;
    wire expected = !rst && (event_13 || (EXTRA_HIT && event_7));
    reg seen;
    always @(posedge clk) begin
        if (rst)
            seen <= 1'b0;
        else
            seen <= seen | expected;
    end
    assign agrees = {a0, a1, a_ready, !rst, expected, seen}
                  == {b0, b1, b_ready, enabled, alarm, sticky};
endmodule
