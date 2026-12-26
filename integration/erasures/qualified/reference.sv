`default_nettype none
// Hand-written baseline for deep/project.json, E=1, b96.
// A source bit first reaches probe[1] at age 31 and probe[0] at age 127.
// Hold the early receipt and payload separately for the intervening 96 edges.
module ww_reference (
    input wire clk, clear,
    input wire [1:0] probe, present,
    output wire valid, known, alarm,
    output reg sticky
);
    reg [95:0] seen, data;
    reg [7:0] elapsed;
    assign valid = !clear && elapsed == 134;  // 127 clocks plus 7 of warmup
    assign known = valid && (seen[95] || present[0]);
    // Two marked copies must agree. Either one suffices to witness failure.
    assign alarm = valid && ((seen[95] && data[95]) || (present[0] && probe[0]));
    always @(posedge clk) begin
        if (clear) begin
            seen <= 0;
            data <= 0;
            elapsed <= 0;
            sticky <= 0;
        end else begin
            seen <= {seen[94:0],present[1]};
            data <= {data[94:0],probe[1]};
            if (elapsed < 134) elapsed <= elapsed + 1'b1;
            sticky <= sticky || alarm;
        end
    end
endmodule
`default_nettype wire
