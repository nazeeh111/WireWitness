`timescale 1ns/1ps
// SPDX-License-Identifier: Apache-2.0
module taps(input wire clk, rst_n, ready, valid, tag, warning, pulse0, pulse1);
endmodule

module bench;
    reg clk = 0, rst_n = 0, pulse0 = 0, pulse1 = 0, ready = 0;
    wire valid, tag, warning;
    dispatch dut(.*);
    taps scope(.*);

    // This observer counts data movement independently from the warning.
    // It inspects state only in simulation. No state goes into the VCD.
    integer pre, post;
    reg [19:0] panel;
    reg [4:0] deficit;
    reg target;
    integer t, index;
    task automatic run(input [14:0] word);
        begin
            rst_n = 0;
            {pulse0,pulse1,ready} = 0;
            #5 clk = 1;
            #5 clk = 0;
            #2 rst_n = 1;
            panel = 0;
            deficit = 0;
            for (t = 0; t < 5; t = t+1) begin
                {pulse0,pulse1,ready} = word[14-3*t -: 3];
                #3;
                if ((^{valid,tag,warning,dut.q0.r_event_count,dut.q1.r_event_count}) === 1'bx)
                    $fatal(1,"nonbinary RTL response");
                panel = {panel[15:0],ready,valid,tag,warning};
                pre = dut.q0.r_event_count + dut.q1.r_event_count + pulse0 + pulse1
                    - (ready && valid);
                target = (dut.err0 && !dut.ack0) || (dut.err1 && !dut.ack1);
                clk = 1;
                #2;
                post = dut.q0.r_event_count + dut.q1.r_event_count;
                if (post > pre || pre-post > 2) $fatal(1,"invalid counter accounting");
                if (target !== (post < pre)) $fatal(1,"warning differs from accounting");
                deficit = {deficit[3:0],(post < pre)};
                #3 clk = 0;
                #2;
            end
            $display("TRACE %04h %05h %02h", word, panel, deficit);
        end
    endtask

    initial begin
        if ($test$plusargs("enum")) begin
            for (index = 0; index < 32768; index = index+1)
                run(index[14:0]);
        end else begin
            $dumpfile("dispatch.vcd");
            $dumpvars(1,scope);
            // A burst of peripheral events while the consumer is stalled.
            run(15'b110_010_010_000_111);
        end
        $finish;
    end
endmodule
