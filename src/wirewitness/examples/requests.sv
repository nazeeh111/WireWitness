// PicoRV32 memory interface cut. Accept every combination at the pins.
// high = mem_addr[31]. The only sampled address bit is the region selector.
module requests(
    input wire clk, resetn,
    input wire mem_valid, mem_ready, mem_instr, high,
    input wire [3:0] mem_wstrb,
    output wire write, partial
);
    assign write = |mem_wstrb;
    assign partial = write && !(&mem_wstrb);
endmodule
