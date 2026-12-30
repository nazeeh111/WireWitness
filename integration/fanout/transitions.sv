// Sample the original controller just before and after each selected rising edge.
// The tag records control only. It never inspects either FIFO's RAM or addresses.
module transitions;
    reg clk = 0;
    reg rst, send, ready1, ready0, sample;
    wire valid0, valid1, accept_ready;
    fanout_test t(clk, rst, send, ready0, ready1, valid0, valid1, accept_ready);
    wire [8:0] state = {t.first, t.held, accept_ready, valid1, valid0, t.dut.ign_fifo_fill};
    wire [3:0] pins = {valid1, valid0, ready1, ready0};
    reg [8:0] source;
    reg [3:0] word;
    integer fd, n;
    reg [4:0] row;

    initial begin
        fd = $fopen("stimulus.txt", "r");
        if (!fd) $fatal(1, "missing stimulus");
        while (!$feof(fd)) begin
            n = $fscanf(fd, "%b\n", row);
            if (n != 1) $fatal(1, "bad stimulus");
            {sample, rst, send, ready1, ready0} = row;
            #4;
            source = state;
            word = pins;
            #1 clk = 1;
            #1;
            if (sample) $display("%0d %0d %0d", source, word, state);
            #4 clk = 0;
        end
        $fclose(fd);
    end
endmodule
