// An arbitrary first bank followed by an unbounded burst in one pair.
// Once denied, no bank is accessible until the next sampled reset.
module burst_window (
    input  wire       clk,
    input  wire       rst,
    input  wire [5:0] request,
    output wire [5:0] bank,
    output wire       denied
);
    localparam OPEN = 2'd0, PICK = 2'd1, LOCKED = 2'd2, CLOSED = 2'd3;
    reg [1:0] phase;
    reg [3:0] region;

    assign denied = request[5] || phase == CLOSED;
    assign bank = denied ? 6'd32 :
                  (phase == LOCKED ? {1'b0, region, request[0]} : request);

    always @(posedge clk) begin
        if (rst) begin
            phase <= OPEN;
            region <= 4'd0;
        end else if (denied) begin
            phase <= CLOSED;
            region <= 4'd0;
        end else if (phase == OPEN) begin
            phase <= PICK;
        end else if (phase == PICK) begin
            phase <= LOCKED;
            region <= request[4:1];
        end
    end
endmodule
