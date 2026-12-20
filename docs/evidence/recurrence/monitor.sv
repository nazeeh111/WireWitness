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
    reg [3:0] ww_memory;
    wire top = ww_memory[3];
    wire low_bits = |ww_memory[2:0];
    wire restart = clear || (top == low_bits);
    wire up = probe[1] && low_bits;
    wire down = probe[0];
    wire advance = restart || (up ^ down);
    wire [3:0] step = ww_memory + (down ? -4'd1 : 4'd1);
    wire decision = (probe[1] && top && !low_bits);
    assign valid = !clear;
    assign alarm = valid && decision;
    // Zero and unused codes restart the upper bits. Only zero may launch a step.
    always @(posedge clk) if (advance) begin
        if (restart) ww_memory[3:1] <= 0;
        else ww_memory[3:1] <= step[3:1];
        if (clear) ww_memory[0] <= 0;
        else ww_memory[0] <= !ww_memory[0] && !(top && low_bits) && (top || low_bits || probe[1]);
    end
    always @(posedge clk)
        if (clear) sticky <= 0;
        else if (decision) sticky <= 1;
endmodule
