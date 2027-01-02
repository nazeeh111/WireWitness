`timescale 1ns/1ps
// SPDX-License-Identifier: Apache-2.0
module panel(input wire clk, rst, empty, full, push, pop, mark);
endmodule

module bench;
    reg clk = 0, rst = 1, push = 0, pop = 0, mark = 0;
    wire full, empty, head;
    wire [1:0] fill;
    drain dut(.*);
    panel scope(.*);
    integer n;

    task automatic play(input [11:0] drive);
        integer t, count;
        reg [1:0] tags;
        reg take, put;
        reg [3:0] empties, fulls, after_empty, after_full, ends;
        begin
            rst=1;
            {push,pop,mark}=0;
            #5 clk=1;
            #5 clk=0;
            rst=0;
            tags=0;
            count=0;
            for (t=0;t<4;t=t+1) begin
                {push,pop,mark}=drive[11-3*t -: 3];
                #5;
                if (empty!==(count==0) || full!==(count==2) || fill!==count[1:0])
                    $fatal(1,"Pre-edge status %h at %0d",drive,t);
                if (count!=0 && head!==tags[0])
                    $fatal(1,"Wrong descriptor %h at %0d",drive,t);
                empties[3-t]=empty;
                fulls[3-t]=full;
                ends[3-t]=pop && !empty && head;
                put=push && count<2;
                take=pop && count!=0;
                if (ends[3-t] !== (take && tags[0]))
                    $fatal(1,"Wrong frame boundary %h at %0d",drive,t);
                if (take) begin
                    tags=tags>>1;
                    count=count-1;
                end
                if (put) begin
                    tags[count]=mark;
                    count=count+1;
                end
                clk=1;
                #1;
                if (empty!==(count==0) || full!==(count==2) || fill!==count[1:0])
                    $fatal(1,"Post-edge status %h at %0d",drive,t);
                after_empty[3-t]=empty;
                after_full[3-t]=full;
                #4 clk=0;
            end
            $display("TRACE %03h %01h %01h %01h %01h %01h",
                     drive,empties,fulls,after_empty,after_full,ends);
        end
    endtask

    initial begin
        if ($test$plusargs("sweep")) begin
            for (n=0;n<4096;n=n+1) play(n[11:0]);
        end else begin
            $dumpfile("drain.vcd");
            $dumpvars(1,scope);
            play(12'b100_111_000_010);
        end
        $finish;
    end
endmodule
