// A receiver records the accept flag, but its pins are all the scope can reach.
module link(input wire clk, rst, valid, error, output reg accepted);
    always @(posedge clk) begin
        if (rst) accepted <= 1'b0;
        else accepted <= valid && !error;
    end
endmodule
