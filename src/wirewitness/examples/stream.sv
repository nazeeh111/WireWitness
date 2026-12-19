// A producer must hold valid and data while the downstream side stalls.
module stream(
    input wire clk, input wire reset_n, input wire valid,
    input wire ready, input wire [3:0] word,
    output reg [3:0] received, output reg completed
);
    (* keep *) wire stalled = valid && !ready;
    (* keep *) reg [3:0] previous;
    (* keep *) wire moved = word != previous;
    always @(posedge clk) begin
        if (!reset_n) begin
            completed <= 0;
            received <= 0;
            previous <= 0;
        end else begin
            previous <= word;
            completed <= ready && valid;
            if (ready && valid)
                received <= word;
        end
    end
endmodule
