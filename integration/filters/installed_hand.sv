// Taps in order of increasing age after enable, input and filter output.
// Compare the recurrences in marginal_ref.py with two direct history shifts.
`default_nettype none
module ww_monitor (
    input wire clk, clear,
    input wire [`WIDTH-1:0] probe,
    output wire valid, alarm, output reg sticky
);
    localparam integer MODE = `MANUAL;
    wire raw = probe[1];
    wire full;
    reg [2:0] fill;
    always @(posedge clk) begin
        if (clear) fill <= 0;
        else if (!fill[2]) fill <= fill + 1'b1;
        sticky <= !clear && (alarm || sticky);
    end
    assign valid = !clear && fill[2];
    assign alarm = valid && probe[0] && !raw && !probe[2] && full;
    generate
        if (MODE == 1) begin : direct
            assign full = &probe[6:3];
        end else if (MODE == 2) begin : alternate
            reg second_and_fourth;
            always @(posedge clk)
                second_and_fourth <= !clear && probe[3] && probe[4];
            assign full = second_and_fourth && probe[3] && probe[4];
        end else if (MODE == 3) begin : combined
            // One-hot states encode q3*(1+q1*q4) on legal histories.
            reg [1:0] code;
            always @(posedge clk)
                code <= (clear || !probe[3]) ? 0 : ((raw && |code) ? 2 : 1);
            assign full = code[1] && probe[3];
        end else if (MODE == 5) begin : counted
            reg [2:0] highs;
            always @(posedge clk)
                if (clear || !raw) highs <= 0;
                else if (!highs[2]) highs <= highs + 1'b1;
            assign full = highs[2];
        end else begin : shifted
            reg [3:0] history;
            if (MODE == 6) begin : synchronous
                always @(posedge clk)
                    if (clear) history <= 0;
                    else history <= {history[2:0], raw};
            end else begin : asynchronous
                always @(posedge clk or posedge clear)
                    if (clear) history <= 0;
                    else history <= {history[2:0], raw};
            end
            assign full = &history;
        end
    endgenerate
endmodule
`default_nettype wire
