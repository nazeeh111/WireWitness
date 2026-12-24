// Compare the generated filter and the upstream RTL. Only the recording
// loses one reading. No unknown is driven into either implementation.
`timescale 1ns/1ps
`default_nettype none
module near_miss #(parameter integer WIDTH=3);
    reg clk_i=0, rst_ni=0, filter_i=0, enable_i=1;
    always #5 clk_i = !clk_i;
    wire filter_o, original, ww_valid, ww_alarm, ww_sticky;
    prim_filter #(.AsyncOn(0), .Cycles(5)) gold (
        .clk_i(clk_i), .rst_ni(rst_ni), .filter_i(filter_i),
        .enable_i(enable_i), .filter_o(original)
    );
    ww_instrumented dut(.*);
    integer i;
    wire [WIDTH-1:0] captured = {
        dut.ww_taps[WIDTH-1:2], i == 1 ? 1'bx : dut.ww_taps[1], dut.ww_taps[0]
    };
    initial begin
        $dumpfile("pulse.vcd");
        $dumpvars(0, clk_i, rst_ni, captured);
        @(negedge clk_i);
        rst_ni=1;
        for (i=0; i<16; i=i+1) begin
            // First pulse falls just short. The second lasts long
            // enough to change the stored level, even during bypass.
            filter_i = (i<4) || (i>=9 && i<14);
            enable_i = i!=2 && i!=13;
            #4;
            if ($bits(dut.ww_taps)!=WIDTH ||
                dut.ww_taps[2:0] !== {filter_o,filter_i,enable_i} || original !== filter_o)
                $fatal(1, "Unexpected DUT port or bus at sample %0d",i);
            if (ww_valid !== (i>=4) || ww_alarm !== (i==4) || ww_sticky !== (i>4))
                $fatal(1, "Wrong monitor at sample %0d",i);
            $display("SAMPLE %0d %b %b %b %b",i,captured,ww_valid,ww_alarm,ww_sticky);
            @(negedge clk_i);
        end
        $display("PASS near miss");
        $finish;
    end
endmodule
`default_nettype wire
