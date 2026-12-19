// Two independent ports write the same location. Port B wins.
module writers(
    input wire clk, input wire rst,
    input wire write_a, input wire write_b,
    input wire [1:0] data_a, input wire [1:0] data_b,
    output reg [1:0] held,
    output wire busy
);
    assign busy = write_a || write_b;
    always @(posedge clk) begin
        if (rst) held <= 0;
        else if (write_b) held <= data_b;
        else if (write_a) held <= data_a;
    end
endmodule
