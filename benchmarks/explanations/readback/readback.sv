// SPDX-License-Identifier: Apache-2.0
// Present one update at each active rise. Backpressure inhibits only the write.
module readback(
    input wire clk, rst, blocked, slot, mark,
    output wire seen, stored
);
    reg seen0, seen1;
    always @(posedge clk)
        if (rst) begin
            seen0 <= 1'b0;
            seen1 <= 1'b0;
        end else if (!blocked) begin
            if (slot) seen1 <= 1'b1;
            else seen0 <= 1'b1;
        end
    assign seen = slot ? seen1 : seen0;

    // The upstream memory has an asynchronous read port. Both clock
    // inputs are tied to the same clock. There is no FIFO controller.
    fifomem #(.DATASIZE(1), .ADDRSIZE(1)) ram(
        .wclk(clk), .wclken(!rst), .wfull(blocked),
        .waddr(slot), .wdata(mark),
        .rclk(clk), .rclken(1'b1), .raddr(slot), .rdata(stored)
    );
endmodule
