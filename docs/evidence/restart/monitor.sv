// Sample immediately before each rising edge. Assert clear with the DUT reset.
// The observer needs every active clock from reset, including idle clocks.
// Active-high asynchronous clear. Observe recovery and removal constraints.
// probe[0] = filter_i
module ww_monitor (
    input wire clk, clear,
    input wire [0:0] probe,
    output wire valid, alarm,
    output reg sticky
);
    reg [2:0] ww_memory, next_state;
    reg decision;
    assign valid = !clear;
    assign alarm = valid && decision;
    always @* begin
        case ({ww_memory, probe})
            4'd0: {decision, next_state} = 4'd0;
            4'd1: {decision, next_state} = 4'd1;
            4'd2: {decision, next_state} = 4'd0;
            4'd3: {decision, next_state} = 4'd2;
            4'd4: {decision, next_state} = 4'd0;
            4'd5: {decision, next_state} = 4'd3;
            4'd6: {decision, next_state} = 4'd0;
            4'd7: {decision, next_state} = 4'd12;
            4'd8: {decision, next_state} = 4'd5;
            4'd9: {decision, next_state} = 4'd4;
            4'd10: {decision, next_state} = 4'd6;
            4'd11: {decision, next_state} = 4'd4;
            4'd12: {decision, next_state} = 4'd7;
            4'd13: {decision, next_state} = 4'd4;
            4'd14: {decision, next_state} = 4'd0;
            4'd15: {decision, next_state} = 4'd4;
            default: {decision, next_state} = 0;
        endcase
    end
    always @(posedge clk or posedge clear) begin
        if (clear) begin
            ww_memory <= 0;
            sticky <= 0;
        end else begin
            ww_memory <= next_state;
            if (decision) sticky <= 1;
        end
    end
endmodule
