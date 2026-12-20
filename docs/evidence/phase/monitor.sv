// WireWitness. Sample the combinational outputs just before each rising edge.
// Target age 0. Discard the first 0 samples after clear.
// Assert synchronous clear for at least one edge before use.
// probe[0] = early[0]
// probe[1] = early[1]
// probe[2] = early[2]
// probe[3] = request
module ww_monitor (
    input  wire clk,
    input  wire clear,
    input  wire [3:0] probe,
    output wire valid,
    output wire alarm,
    output reg  sticky
);
    assign valid = !clear && 1'b1;
    wire gate_6 = ~probe[1] & ~probe[0];
    wire gate_7 = ~probe[2] & probe[3];
    wire gate_8 = gate_6 & gate_7;
    assign alarm = valid && gate_8;
    always @(posedge clk) begin
        if (clear) sticky <= 1'b0;
        else if (alarm) sticky <= 1'b1;
    end
endmodule
