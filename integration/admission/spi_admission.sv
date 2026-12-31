// The request is sampled on every fabric edge. Only a request
// with ready high launches a transfer. Rejected requests do not queue.
module spi_admission(
    input wire clk, reset_n, request, miso,
    output wire ready, done
);
    wire [7:0] reply;
    wire serial_clock, mosi;
    SPI_Master #(.SPI_MODE(0), .CLKS_PER_HALF_BIT(2)) spi(
        .i_Rst_L(reset_n), .i_Clk(clk),
        .i_TX_Byte(8'hA5), .i_TX_DV(request && ready),
        .o_TX_Ready(ready), .o_RX_DV(done), .o_RX_Byte(reply),
        .o_SPI_Clk(serial_clock), .i_SPI_MISO(miso), .o_SPI_MOSI(mosi)
    );
endmodule
