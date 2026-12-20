// A four-slot scheduler. The fourth slot is not on the original debug bus.
module phase(
    input wire clk, rst, advance, request,
    output reg [3:0] slot,
    output wire [2:0] early,
    output wire late_request
);
    always @(posedge clk) begin
        if (rst)
            slot <= 4'b0001;
        else if (advance)
            slot <= {slot[2:0], slot[3]};
    end
    assign early = slot[2:0];
    assign late_request = request && slot[3];
endmodule
