// A controller with a reserved status range. Before the first reset,
// the otherwise unused phase 7 can occur. Its all-ones code is an
// alarm as well. Reset keeps subsequent operation in states 0 through 6.
module reserve(
    input wire clk, rst_n, input wire [1:0] command,
    output wire [2:0] word, output wire hit);
    reg [2:0] q;
    always @(posedge clk)
        if (!rst_n) q <= 0;
        else if (q == 0) q <= command[0];
        else if (q == 1) q <= command == 3 ? 2 : 1;
        else if (q == 6) q <= 1;
        else q <= q + 1;
    assign word = q == 7 ? {1'b1, command} :
                  q == 0 ? (command[0] ? 3'd0 : 3'd4) :
                  q == 1 ? (command == 0 ? 3'd1 : command == 1 ? 3'd2 : 3'd0) :
                  q == 6 ? 3'd3 : 3'd0;
    assign hit = !word[2] || (&word[1:0]);
endmodule
