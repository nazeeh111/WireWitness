// Two setup slots, 11 banks and one denial code. All four-bit selectors
// are legal test inputs. The bank code saturates when access is denied.
module wide_window (
    input wire clk, rst,
    input wire [3:0] request,
    output wire [3:0] bank,
    output wire denied
);
    reg [1:0] used;
    always @(posedge clk)
        if (rst) used <= 2'b00;
        else used <= {used[0], 1'b1};

    assign bank = used[1] || request >= 4'd11 ? 4'd11 : request;
    assign denied = bank == 4'd11;
endmodule
