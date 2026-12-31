// Read only the master control cone. Sampling ignores the MISO data register.
module transitions;
    reg clk = 0;
    reg reset_n, request, miso, sample;
    wire ready, done;
    spi_admission s(clk, reset_n, request, miso, ready, done);
    wire [12:0] tag = {ready, done, s.spi.r_RX_Bit_Count, s.spi.r_Leading_Edge,
        s.spi.r_SPI_Clk_Edges, s.spi.r_SPI_Clk_Count};
    reg [12:0] before_edge;
    reg [3:0] word;
    integer fd, n;
    reg [3:0] row;
    initial begin
        fd = $fopen("stimulus.txt", "r");
        if (!fd) $fatal(1, "No SPI stimulus");
        while (!$feof(fd)) begin
            n = $fscanf(fd, "%b\n", row);
            if (n != 1) $fatal(1, "Bad SPI stimulus");
            {sample, reset_n, request, miso} = row;
            #4;
            word = {request, ready, miso, done};
            before_edge = tag;
            #1 clk = 1;
            #1;
            if (sample) $display("%0d %0d %0d", before_edge, word, tag);
            #4 clk = 0;
        end
        $fclose(fd);
    end
endmodule
