// SPDX-License-Identifier: Apache-2.0
// A two-slot descriptor queue. The stored bit marks end of frame.
module drain(
    input wire clk, rst, push, pop, mark,
    output wire full, empty, head,
    output wire [1:0] fill
);
    sfifo #(
        .BW(1), .LGFLEN(1), .OPT_ASYNC_READ(1'b1),
        .OPT_WRITE_ON_FULL(1'b0), .OPT_READ_ON_EMPTY(1'b0)
    ) queue (
        .i_clk(clk), .i_reset(rst),
        .i_wr(push), .i_data(mark), .i_rd(pop),
        .o_full(full), .o_empty(empty), .o_fill(fill), .o_data(head)
    );
endmodule
