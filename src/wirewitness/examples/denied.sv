// Tap a denied request at three points along an existing status pipeline.
// Deliberately use nonzero reset contents to distinguish startup from new events.
module denied(
    input wire clk, reset, request, accept,
    output wire lost,
    output reg [2:0] stages
);
    assign lost = request && !accept;
    always @(posedge clk)
        if (reset) stages <= 3'b101;
        else stages <= {stages[1:0], lost};
endmodule
