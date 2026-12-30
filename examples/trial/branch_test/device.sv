// A replacement monitor for the seven-lane self-test. The implementation
// deliberately answers 1 at 1111, which the controller never supplies.
module ww_monitor (
    input  wire       clk,
    input  wire       clear,
    input  wire [3:0] probe,
    output wire       valid,
    output wire       alarm,
    output reg        sticky
);
    assign valid = !clear;
    assign alarm = valid && (probe[0] || &probe[3:1]);
    always @(posedge clk) begin
        if (clear)
            sticky <= 1'b0;
        else
            sticky <= sticky | alarm;
    end
endmodule
