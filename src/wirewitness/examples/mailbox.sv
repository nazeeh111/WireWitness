// Single-slot mailbox. A write coincident with a read replaces the item.
// The debug header exports the request and a registered acknowledgement.
module mailbox (
    input  wire       clk,
    input  wire       rst,
    input  wire       put,
    input  wire       take,
    input  wire [7:0] payload,
    output reg        ack,
    output reg  [7:0] data,
    output reg        full
);
    wire space_now = !full || take;
    (* keep *) wire dropped = put && !space_now;

    always @(posedge clk) begin
        if (rst) begin
            full <= 1'b0;
            ack  <= 1'b0;
            data <= 8'h00;
        end else begin
            ack <= put && space_now;
            if (put && space_now) begin
                data <= payload;
                full <= 1'b1;
            end else if (take) begin
                full <= 1'b0;
            end
        end
    end
endmodule
