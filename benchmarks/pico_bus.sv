// A board-independent PicoRV32 boundary for the default configuration.
// Retain the native memory handshake. PCPI and IRQ are disabled in this DUT.
// Unused look-ahead, coprocessor and trace outputs stay inside the design.
`default_nettype none

`define BUS_PINS \
    input wire clk, resetn, mem_ready, \
    input wire [31:0] mem_rdata, \
    output wire trap, mem_valid, mem_instr, \
    output wire [31:0] mem_addr, mem_wdata, \
    output wire [3:0] mem_wstrb

`define CORE_PINS \
    .clk(clk), .resetn(resetn), .trap(trap), \
    .mem_valid(mem_valid), .mem_instr(mem_instr), .mem_ready(mem_ready), \
    .mem_rdata(mem_rdata), .mem_addr(mem_addr), \
    .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb), \
    .pcpi_wr(1'b0), .pcpi_rd(32'b0), .pcpi_wait(1'b0), .pcpi_ready(1'b0), .irq(32'b0)

module pico_reference (`BUS_PINS);
    picorv32 cpu (`CORE_PINS);
endmodule

module pico_observed (`BUS_PINS, output wire valid, alarm, sticky);
    ww_attached cpu (
        `CORE_PINS,
        .ww_valid(valid), .ww_alarm(alarm), .ww_sticky(sticky)
    );
endmodule

`undef CORE_PINS
`undef BUS_PINS
`default_nettype wire
