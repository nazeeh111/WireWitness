// Two sinks may stall independently. The source sends one constant byte
// per accepted transfer and holds valid across backpressure.
module fanout_test(
    input wire clk, rst, send, ready0, ready1,
    output wire valid0, valid1, accept_ready
);
    reg first, held;
    wire offer = !rst && !first && (send || held);
    always @(posedge clk) begin
        if (rst) begin
            first <= 1'b1;
            held <= 1'b0;
        end else begin
            first <= 1'b0;
            held <= offer && !accept_ready;
        end
    end

    wire [15:0] unused_data;
    axisbroadcast #(.C_AXIS_DATA_WIDTH(8), .NM(2), .LGFIFO(1)) dut (
        .S_AXI_ACLK(clk), .S_AXI_ARESETN(!rst),
        .S_AXIS_TVALID(offer), .S_AXIS_TREADY(accept_ready), .S_AXIS_TDATA(8'h3c),
        .M_AXIS_TVALID({valid1,valid0}), .M_AXIS_TREADY({ready1,ready0}),
        .M_AXIS_TDATA(unused_data)
    );
endmodule
