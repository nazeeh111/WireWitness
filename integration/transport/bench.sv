`timescale 1ns/1ps
// Slots correspond to pre-edge samples. Each epoch begins at a sampled reset.
module witness #(parameter integer D=127, A=1);
    reg clk=1, clear=1, variant;
    reg [7:0] pattern;
    integer t, mode;
    function automatic bit event_at(input [7:0] word, input integer slot);
        event_at = slot >= 0 && slot < 8 ? word[slot] : 1'b0;
    endfunction
    wire launch = event_at(pattern,t);
    wire paired = (mode == 2);
    wire [63:0] data = mode == 0 && !clear && t < 8 ?
        ((pattern+1) * 64'h9e3779b97f4a7c15) ^ ((t+1) * 64'h517cc1b727220a95) : 0;
    `include "device.vh"
    wire valid, alarm, sticky;
    ww_monitor reporter(.clk(clk),.clear(clear),.probe(taps[A]),
                        .valid(valid),.alarm(alarm),.sticky(sticky));

    reg held, due, target;
    integer active=0, resets=0, reports=0, hits=0, same=0, paired_samples=0;
    task automatic sample(input integer slot, bits, image, kind);
        integer j;
        begin
            #5 clk=0;
            t=slot; clear=(slot<0); pattern=bits; variant=image; mode=kind;
            #5;
            if (mode==0 && !variant && pattern==8'hb5 && t<A+12)
                $display("sample %0d %0d %0d",t,taps[A],launch);
            due = !clear && t >= D;
            target = due && event_at(pattern,t-D);
            if ({valid,alarm} !== {due,target})
                $fatal(1,"report t=%0d pattern=%0d mode=%0d expected=%b%b got=%b%b",
                       t,pattern,mode,due,target,valid,alarm);
            if (clear) begin
                resets=resets+1;
                held=0;
            end else begin
                active=active+1;
                reports=reports+due;
                hits=hits+target;
                if (sticky !== held) $fatal(1,"sticky before edge %0d",t);
                held=held || target;
                if ((^watched) === 1'bx || (^original) === 1'bx)
                    $fatal(1,"unknown DUT output t=%0d",t);
                if (!paired) begin
                    if (original !== watched) $fatal(1,"output mismatch t=%0d",t);
                    same=same+1;
                end else paired_samples=paired_samples+1;
                for (j=1; j<=LAST; j=j+1) begin
                    if (taps[j] !== event_at(pattern,t-j))
                        $fatal(1,"tap %0d t=%0d pattern=%0d",j,t,pattern);
                    if (mode==1 && taps[j]) $display("pulse %0d %0d",j,t);
                end
                check_device;
            end
            clk=1;
            #1;
            if (sticky !== held) $fatal(1,"sticky after edge %0d",t);
        end
    endtask

    task automatic epoch(input integer bits, image, kind, length);
        integer k;
        begin
            sample(-1,bits,image,kind);
            for (k=0; k<length; k=k+1) sample(k,bits,image,kind);
        end
    endtask
    localparam integer FULL = D+20 > LAST+10 ? D+20 : LAST+10;
    integer pass_no, word;
    initial begin
        for (pass_no=0; pass_no<PASSES; pass_no=pass_no+1)
            for (word=0; word<256; word=word+1)
                epoch(word,pass_no,word==1 && !pass_no ? 1 : 0,FULL);
        epoch(1,1,2,FULL); // two different launches and identical available output traces
        epoch(1,0,3,D-1); // cancel before the first due sample
        epoch(1,0,4,FULL);
        epoch(1,0,3,D);   // cancel exactly on the first due sample
        epoch(1,0,4,FULL);
        finish_device;
        $display("pass %0d %0d %0d %0d %0d %0d",resets,active,reports,hits,same,paired_samples);
        $finish;
    end
endmodule
