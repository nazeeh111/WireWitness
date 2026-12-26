// Every active frame has exactly one missing lane. Only the location changes.
`timescale 1ns/1ns
module top;
    reg clk = 0, reset = 1, request = 0, accept = 0;
    reg [1:0] present = 0;
    wire event_in;
    wire [2:0] stages;
    denied original(.clk(clk), .reset(reset), .request(request), .accept(accept),
                    .lost(event_in), .stages(stages));

    // Supply wrong data on absent lanes. Reading those bits as real samples
    // would break both the monitor and the recording analysis.
    wire [1:0] tap = stages[1:0] ^ ~present;
    wire valid, alarm, sticky;
    ww_monitor transported(.clk(clk), .clear(reset), .probe(tap), .present(present),
                           .valid(valid), .alarm(alarm), .sticky(sticky));
    wire [2:0] flat_stages, attached_stages;
    wire flat_lost, flat_valid, flat_alarm, flat_sticky;
    wire rtl_lost, rtl_valid, rtl_alarm, rtl_sticky;
    ww_instrumented flat(.clk(clk), .reset(reset), .request(request), .accept(accept),
                         .lost(flat_lost), .stages(flat_stages), .ww_present(present),
                         .ww_valid(flat_valid), .ww_alarm(flat_alarm), .ww_sticky(flat_sticky));
    ww_attached attached(.clk(clk), .reset(reset), .request(request), .accept(accept),
                         .lost(rtl_lost), .stages(attached_stages), .ww_present(present),
                         .ww_valid(rtl_valid), .ww_alarm(rtl_alarm), .ww_sticky(rtl_sticky));

    reg enabled, expected, remembered;
    integer t, swapped, misses;
    initial begin
        swapped = $test$plusargs("switch");
        $dumpfile("capture.vcd");
        $dumpvars(0, clk, reset, request, accept, event_in, stages, tap, present, valid, alarm, sticky);
        #5 clk = 1;
        #5 clk = 0;
        reset = 0;
        remembered = 0;
        misses = 0;
        for (t=0; t<16; t=t+1) begin
            request = (t==2 || t==4 || t==7 || t==11);
            accept = (t==2 || t==11);
            present = (swapped && t==6) ? 2'b01 : 2'b10;
            #4;
            if ({flat_lost,flat_stages,rtl_lost,attached_stages}
                !== {2{event_in,stages}}) $fatal(1,"DUT changed at %0d",t);
            if (event_in !== (t==4 || t==7)) $fatal(1,"Unexpected event at %0d",t);
            if ({flat_valid,flat_alarm,flat_sticky,rtl_valid,rtl_alarm,rtl_sticky}
                !== {2{valid,alarm,sticky}}) $fatal(1,"Wrapper changed an answer at %0d",t);
            enabled = t>=7;
            expected = t==9 || t==12;
            if (valid !== enabled || sticky !== remembered) $fatal(1,"Phase or sticky at %0d",t);
            if (alarm !== expected) begin
                // At t=5 lane 0 missed source 4. At t=6 lane 1 can miss it too.
                if (!swapped || t!=9 || alarm!==0) $fatal(1,"Unpredicted mismatch at %0d",t);
                misses=misses+1;
            end
            remembered = remembered || alarm;
            #1 clk=1;
            #5 clk=0;
        end
        if (misses!=swapped) $fatal(1,"The loss counterexample did not fire");
        $display("WIREWITNESS 16 SAMPLES, %0d MISSED", misses);
        $finish;
    end
endmodule
