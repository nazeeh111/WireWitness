`timescale 1ns/1ps
// SPDX-License-Identifier: Apache-2.0
module pins(input wire clk,rst,complete,beat,upper2,low6);
endmodule

module bench;
    reg clk=0, rst=1, beat=0, upper2=0, low6=0;
    wire complete, cycle;
    wire [31:0] addr, word;
    fetch dut(.*);
    pins scope(.*);

    integer n, t;
    reg [3:0] completions, hits;
    reg first_valid, first_bit;
    reg [31:0] expected;
    task automatic examine(input [11:0] drive);
        begin
            rst=1;
            {beat,upper2,low6}=0;
            #5 clk=1;
            #5 clk=0;
            rst=0;
            first_valid=0;
            first_bit=0;
            for (t=0; t<4; t=t+1) begin
                {beat,upper2,low6}=drive[11-3*t -: 3];
                #5;
                if (cycle!==1'b1 || addr!==(first_valid ? 32'd6 : 32'd2))
                    $fatal(1, "Bad request at %h:%0d",drive,t);
                if (complete!==(first_valid && beat))
                    $fatal(1, "Bad completion at %h:%0d",drive,t);
                if (complete) begin
                    expected={low6 ? 16'h0040 : 16'h0000,
                              first_bit ? 16'h006f : 16'h0013};
                    if (word!==expected)
                        $fatal(1, "Bad assembly at %h:%0d",drive,t);
                end
                completions[3-t]=complete;
                hits[3-t]=complete && word==32'h0000006f;
                if (hits[3-t] !== (complete && first_bit && !low6))
                    $fatal(1, "Wrong signature at %h:%0d",drive,t);
                if (beat) begin
                    if (!first_valid) first_bit=upper2;
                    first_valid=!first_valid;
                end
                clk=1;
                #5 clk=0;
            end
            $display("TRACE %03h %01h %01h",drive,completions,hits);
        end
    endtask

    initial begin
        if ($test$plusargs("enumerate")) begin
            for (n=0;n<4096;n=n+1) examine(n[11:0]);
        end else begin
            $dumpfile("fetch.vcd");
            $dumpvars(1,scope);
            examine(12'b001_110_011_100);
        end
        $finish;
    end
endmodule
