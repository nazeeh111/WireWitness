// An idle engine can allocate a fixed-duration job on an incoming request.
// Once started, jobs run to completion despite further requests.
module resource #(parameter integer STEPS=8) (
    input wire clk,rst,request,allocated,
    output reg [3:0] age,
    output wire finishing
);
    assign finishing = (age == STEPS);
    always @(posedge clk) begin
        if (rst || finishing)
            age <= 0;
        else if (age != 0 || (request && allocated))
            age <= age + 1'b1;
    end
endmodule
