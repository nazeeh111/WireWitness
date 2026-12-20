// Three legal levels. The client may query the endpoint only outside the middle.
// 0 query, 1 decrease by one, 2 increase by one, 3 idle.
module level(input wire clk, rst, input wire [1:0] cmd, output reg [1:0] count);
    always @(posedge clk) begin
        if (rst)
            count <= 0;
        else if (cmd == 1 && count != 0)
            count <= count - 1'b1;
        else if (cmd == 2 && count != 2)
            count <= count + 1'b1;
    end
endmodule
