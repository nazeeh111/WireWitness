`timescale 1ns/1ps
// SPDX-License-Identifier: Apache-2.0
// Compare the attached and flattened exports to the original FIFO. The
// reference table comes from a separate sweep of the original RTL.
module audit;
    localparam EDGES=`EDGES, WIDTH=`WIDTH;
    localparam DRIVES=1<<(3*EDGES), WORDS=1<<(WIDTH*EDGES);
    reg clk=0, rst=0, push=0, pop=0, mark=0;
    wire full, empty, head;
    wire [1:0] fill;
    wire [4:0] a, b;
    wire [4:0] attached, flat, stand;
    wire [4:0] pins={full,empty,head,fill};
    reg [WIDTH-1:0] test=0;
    reg [3:0] expected [0:DRIVES-1];
    reg [3:0] truth [0:WORDS-1];

    drain original(.*);
`ifdef GUARD
    ww_attached actual(.*, .full(a[4]),.empty(a[3]),.head(a[2]),.fill(a[1:0]),
        .ww_valid(attached[4]),.ww_possible(attached[3]),.ww_certain(attached[2]),
        .ww_ambiguous(attached[1]),.ww_inconsistent(attached[0]));
    ww_instrumented lowered(.*, .full(b[4]),.empty(b[3]),.head(b[2]),.fill(b[1:0]),
        .ww_valid(flat[4]),.ww_possible(flat[3]),.ww_certain(flat[2]),
        .ww_ambiguous(flat[1]),.ww_inconsistent(flat[0]));
    ww_guard unit_test(clk,rst,test,stand[4],stand[3],stand[2],stand[1],stand[0]);
`else
    wire sa,sb;
    ww_attached actual(.*, .full(a[4]),.empty(a[3]),.head(a[2]),.fill(a[1:0]),
        .ww_valid(attached[4]),.ww_alarm(attached[0]),.ww_sticky(sa));
    ww_instrumented lowered(.*, .full(b[4]),.empty(b[3]),.head(b[2]),.fill(b[1:0]),
        .ww_valid(flat[4]),.ww_alarm(flat[0]),.ww_sticky(sb));
    assign attached[3:1]=3'b000;
    assign flat[3:1]=3'b000;
`endif

    integer n,t;
    reg [4:0] want;
    initial begin
        $readmemh("expected.hex",expected);
        for (n=0;n<DRIVES;n=n+1) begin
            rst=1;
            {push,pop,mark}=0;
            #5 clk=1; #5 clk=0; rst=0;
            for(t=0;t<EDGES;t=t+1) begin
                {push,pop,mark}=n >> (3*(EDGES-1-t));
                #4;
                if (pins!==a || pins!==b)
                    $fatal(1,"Changed pre-edge output on %h at %0d",n,t);
                want=(t==EDGES-1)?{1'b1,expected[n]}:5'b0;
                if (attached!==want || flat!==want)
                    $fatal(1,"Wrong verdict at %h:%0d %b %b %b",n,t,attached,flat,want);
                #1 clk=1; #1;
                if (pins!==a || pins!==b)
                    $fatal(1,"Changed post-edge output on %h at %0d",n,t);
`ifndef GUARD
                if (sa!==want[0] || sb!==want[0])
                    $fatal(1,"Sticky disagrees on %h:%0d",n,t);
`endif
                #4 clk=0;
            end
        end
`ifdef GUARD
        // The stand-alone port can be driven with impossible histories too.
        $readmemh("truth.hex",truth);
        for(n=0;n<WORDS;n=n+1) begin
            rst=1; #5 clk=1; #5 clk=0; rst=0;
            for(t=0;t<EDGES;t=t+1) begin
                test=n >> (WIDTH*(EDGES-1-t));
                #4;
                want=(t==EDGES-1)?{1'b1,truth[n]}:5'b0;
                if (stand!==want)
                    $fatal(1,"Guard word %h:%0d %b %b",n,t,stand,want);
                #1 clk=1; #5 clk=0;
            end
        end
        $display("GUARD WORDS %0d",WORDS);
`endif
        $display("DRIVES %0d",DRIVES);
        $finish;
    end
endmodule
