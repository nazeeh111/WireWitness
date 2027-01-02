`timescale 1ns/1ps
// SPDX-License-Identifier: Apache-2.0
module panel(input wire clk, rst, blocked, slot, mark, seen);
endmodule

module bench;
    reg clk=0, rst=1, blocked=0, slot=0, mark=0;
    wire seen, stored;
    readback dut(.*);
    panel scope(.*);
    integer n, seed;
    reg [15:0] result, reference;

    // Warm both words using only ordinary writes. The capture does not
    // include these writes. Every timed sweep row starts again at reset.
    task automatic warm(input [1:0] contents);
        begin
            rst=0; blocked=0;
            slot=0; mark=contents[0]; #5 clk=1; #5 clk=0;
            slot=1; mark=contents[1]; #5 clk=1; #5 clk=0;
        end
    endtask

    task automatic play(input [11:0] drive, output [15:0] row);
        integer i, j;
        reg valid, value;
        reg [3:0] blocked_log, seen_log, prior, later;
        begin
            rst=1;
            {blocked,slot,mark}=0;
            #5 clk=1;
            #5 clk=0;
            rst=0;
            for(i=0;i<4;i=i+1) begin
                {blocked,slot,mark}=drive[11-3*i -: 3];
                #5;
                // Reconstruct from accepted earlier writes alone. No
                // register contents or shadow RAM enter this calculation.
                valid=0;
                value=0;
                for(j=0;j<i;j=j+1)
                    if (!drive[11-3*j] && drive[10-3*j]==slot) begin
                        valid=1;
                        value=drive[9-3*j];
                    end
                blocked_log[3-i]=blocked;
                seen_log[3-i]=seen;
                prior[3-i]=seen && stored;
                if (seen!==valid || prior[3-i]!==value)
                    $fatal(1,"Pre-edge mismatch at %03h edge %0d",drive,i);
                clk=1;
                #1;
                later[3-i]=seen && stored;
                if (seen!==(valid || !blocked) || later[3-i]!==(blocked ? value : mark))
                    $fatal(1,"Settled mismatch at %03h edge %0d",drive,i);
                #4 clk=0;
            end
            row={blocked_log,seen_log,prior,later};
        end
    endtask

    initial begin
        if ($test$plusargs("sweep")) begin
            for(n=0;n<4096;n=n+1) begin
                for(seed=0;seed<4;seed=seed+1) begin
                    warm(seed[1:0]);
                    play(n[11:0],result);
                    if (seed!=0 && reference!==result) $fatal(1,"Initial RAM sensitivity");
                    reference=result;
                end
                $display("TRACE %03h %01h %01h %01h %01h",n[11:0],
                         result[15:12],result[11:8],result[7:4],result[3:0]);
            end
        end else begin
            $dumpfile("readback.vcd");
            $dumpvars(1,scope);
            play(12'b000_011_110_010,result);
            $display("TRACE %03h %01h %01h %01h %01h",12'o0362,
                     result[15:12],result[11:8],result[7:4],result[3:0]);
        end
        $finish;
    end
endmodule
