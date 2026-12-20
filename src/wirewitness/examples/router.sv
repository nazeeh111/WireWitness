// Return one credit response a cycle after each issue.
// A reply to a full lane is lost. All inputs are sampled before the rising edge.
module router(
    input  wire       clk, rst, issue,
    input  wire [1:0] lane,
    input  wire [3:0] full,
    output reg        reply,
    output wire       lost
);
    reg [1:0] route;
    always @(posedge clk) begin
        if (rst) begin
            reply <= 1'b0;
            route <= 2'b00;
        end else begin
            reply <= issue;
            if (issue)
                route <= lane;
        end
    end
    assign lost = reply && full[route];
endmodule
