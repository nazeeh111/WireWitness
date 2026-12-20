// Record the actual generated bus and a second copy missing one bit.
// A check at #4 sees the settled inputs just before the next rising edge.
`timescale 1ns/1ps
module tb;
    reg clk=0, rst=1, offer=0, ready=0;
    always #5 clk = !clk;
    wire [4:0] original, monitored;
    wire valid, alarm, sticky;
    dispatch reference(clk, rst, offer, ready, original[0], original[1],
                       original[2], original[3], original[4]);
    ww_instrumented dut(clk, rst, offer, ready, monitored[0], monitored[1],
                        monitored[2], monitored[3], monitored[4], valid, alarm, sticky);

    integer i;
    wire [1:0] obscured = {i == 1 ? 1'bx : dut.ww_taps[1], dut.ww_taps[0]};
    wire [6:5] shifted = dut.ww_taps;
    wire [0:1] ascending = dut.ww_taps;
    reg due = 0, seen = 0;
    initial begin
        $dumpfile("dispatch.vcd");
        $dumpvars(0, clk, rst, dut.ww_taps, obscured, shifted, ascending, valid, alarm, sticky);
        @(negedge clk);
        rst=0;
        for (i=0; i<8; i=i+1) begin
            case (i)
                0,3,4: {offer,ready}=2'b10;
                1,5:   {offer,ready}=2'b11;
                6:     {offer,ready}=2'b01;
                default: {offer,ready}=2'b00;
            endcase
            #4;
            if (original !== monitored || dut.ww_taps !== {original[1],offer})
                $fatal(1,"DUT or tap mismatch at sample %0d",i);
            if (valid !== (i>0) || alarm !== due || sticky !== seen)
                $fatal(1,"Monitor mismatch at sample %0d",i);
            $display("SAMPLE %0d %b %b %b %b",i,offer && !ready,valid,alarm,sticky);
            seen = seen || due;
            due = offer && !ready;
            @(negedge clk);
        end
        $display("PASS dispatch");
        $finish;
    end
endmodule
