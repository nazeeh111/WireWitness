// SPDX-License-Identifier: Apache-2.0
// Split instruction fetch at PC 2, with a restricted four-word ROM data alphabet.
module fetch(
    input wire clk, rst, beat, upper2, low6,
    output wire complete,
    output wire [31:0] word,
    output wire [31:0] addr,
    output wire cycle
);
    wire [31:0] data = {upper2 ? 16'h006f : 16'h0013,
                        low6 ? 16'h0040 : 16'h0000};

    serv_aligner dut(
        .clk(clk), .rst(rst),
        .i_ibus_adr(32'd2), .i_ibus_cyc(1'b1),
        .o_ibus_rdt(word), .o_ibus_ack(complete),
        .o_wb_ibus_adr(addr), .o_wb_ibus_cyc(cycle),
        .i_wb_ibus_rdt(data), .i_wb_ibus_ack(beat)
    );
endmodule
