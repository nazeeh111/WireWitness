// After reset, two setup slots can address banks 0, 1 and 2.
// Bank code 3 rejects a reserved selector or an expired slot.
module boot_window (
    input wire clk, rst,
    input wire [1:0] request,
    output wire [1:0] bank,
    output wire denied
);
    reg [1:0] used;
    always @(posedge clk)
        if (rst) used <= 2'b00;
        else used <= {used[0], 1'b1};

    assign bank = used[1] ? 2'b11 : request;
    assign denied = bank == 2'b11;
endmodule
