`timescale 1ns/1ns
`default_nettype none

// The masking circuit sits only at the probe. The DUT sees binary requests.
module fifo_probe(
    input wire i_clk, i_reset, i_rd, i_wr, o_full
`ifdef WITH_FILL
    , input wire [3:0] o_fill
`endif
);
endmodule

module fifo_scan_tb;
    reg clk=0, rst=1, rd=0, wr=0;
    wire full, empty;
    wire [3:0] fill;
    sfifo #(.BW(8), .LGFLEN(3), .OPT_WRITE_ON_FULL(1'b0)) dut (
        .i_clk(clk), .i_reset(rst), .i_rd(rd), .i_wr(wr),
        .i_data(8'h2d), .o_data(), .o_full(full), .o_empty(empty), .o_fill(fill)
    );
    reg [2:0] keep_mask=0;
    wire [2:0] pins={full,wr,rd};
    wire [2:0] shown;
    for (genvar j=0; j<3; j=j+1) begin : gate
        assign shown[j] = keep_mask[j] ? pins[j] : 1'bx;
    end
    reg [3:0] mask_fill=0;
`ifdef WITH_FILL
    wire [3:0] shown_fill;
    for (genvar b=0; b<4; b=b+1) begin : fill_gate
        assign shown_fill[b] = mask_fill[b] ? fill[b] : 1'bx;
    end
    fifo_probe probe(clk,rst,shown[0],shown[1],shown[2],shown_fill);
`else
    fifo_probe probe(clk,rst,shown[0],shown[1],shown[2]);
`endif

    integer fd, n, i;
    reg [3:0] before_fill;
    reg [12:0] stimulus;
    initial begin
        if (!$value$plusargs("n=%d", n)) $fatal(1, "Specify the sample count");
        fd = $fopen("traffic.hex", "r");
        if (fd==0) $fatal(1, "Cannot open traffic");
        $dumpfile("capture.vcd");
        $dumpvars(1,probe);
        #1 clk=1;
        #1 clk=0;
        rst=0;
        for (i=0; i<n; i=i+1) begin
            if ($fscanf(fd, "%h", stimulus) != 1)
                $fatal(1, "No stimulus at %0d", i);
            {mask_fill,before_fill,keep_mask,wr,rd} = stimulus;
            #1;
            if (fill !== before_fill || full !== (before_fill==8) || empty !== (before_fill==0))
                $fatal(1, "Wrong occupancy at %0d", i);
            clk=1;
            #1 clk=0;
        end
        $fclose(fd);
        $display("SIMULATED %0d", n);
        $finish;
    end
endmodule

`default_nettype wire
