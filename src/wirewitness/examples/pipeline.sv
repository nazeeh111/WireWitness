// A new request is accepted every cycle. The response lasts for one clock,
// exactly two clocks later. A consumer that cannot accept it loses it.
module pipeline(input wire clk, rst, request, accept, output reg response);
    reg pending;
    always @(posedge clk) begin
        if (rst) begin
            pending <= 1'b0;
            response <= 1'b0;
        end else begin
            pending <= request;
            response <= pending;
        end
    end
endmodule
