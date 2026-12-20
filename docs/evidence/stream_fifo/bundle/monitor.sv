// Sample immediately before each rising edge. Assert clear with the DUT reset.
// The observer needs every active clock from reset, including idle clocks.
// probe[0] = i_rd
// probe[1] = i_wr
module ww_monitor (
    input wire clk, clear,
    input wire [1:0] probe,
    output wire valid, alarm,
    output reg sticky
);
    reg [3:0] ww_memory, next_state;
    reg decision;
    assign valid = !clear;
    assign alarm = valid && decision;
    always @* begin
        case ({ww_memory, probe})
            6'd0: {decision, next_state} = 5'd0;
            6'd1: {decision, next_state} = 5'd0;
            6'd2: {decision, next_state} = 5'd1;
            6'd3: {decision, next_state} = 5'd1;
            6'd4: {decision, next_state} = 5'd1;
            6'd5: {decision, next_state} = 5'd0;
            6'd6: {decision, next_state} = 5'd2;
            6'd7: {decision, next_state} = 5'd1;
            6'd8: {decision, next_state} = 5'd2;
            6'd9: {decision, next_state} = 5'd1;
            6'd10: {decision, next_state} = 5'd3;
            6'd11: {decision, next_state} = 5'd2;
            6'd12: {decision, next_state} = 5'd3;
            6'd13: {decision, next_state} = 5'd2;
            6'd14: {decision, next_state} = 5'd4;
            6'd15: {decision, next_state} = 5'd3;
            6'd16: {decision, next_state} = 5'd4;
            6'd17: {decision, next_state} = 5'd3;
            6'd18: {decision, next_state} = 5'd5;
            6'd19: {decision, next_state} = 5'd4;
            6'd20: {decision, next_state} = 5'd5;
            6'd21: {decision, next_state} = 5'd4;
            6'd22: {decision, next_state} = 5'd6;
            6'd23: {decision, next_state} = 5'd5;
            6'd24: {decision, next_state} = 5'd6;
            6'd25: {decision, next_state} = 5'd5;
            6'd26: {decision, next_state} = 5'd7;
            6'd27: {decision, next_state} = 5'd6;
            6'd28: {decision, next_state} = 5'd7;
            6'd29: {decision, next_state} = 5'd6;
            6'd30: {decision, next_state} = 5'd8;
            6'd31: {decision, next_state} = 5'd7;
            6'd32: {decision, next_state} = 5'd8;
            6'd33: {decision, next_state} = 5'd7;
            6'd34: {decision, next_state} = 5'd24;
            6'd35: {decision, next_state} = 5'd23;
            default: {decision, next_state} = 0;
        endcase
    end
    always @(posedge clk) begin
        if (clear) begin
            ww_memory <= 0;
            sticky <= 0;
        end else begin
            ww_memory <= next_state;
            if (decision) sticky <= 1;
        end
    end
endmodule
