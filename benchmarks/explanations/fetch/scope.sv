`timescale 1ns/1ps
// SPDX-License-Identifier: Apache-2.0
// Deliberately vary one contract at a time around the original SERV aligner.
module channel(input wire clk, rst, beat, upper2, low6, alt,
               output wire done, output wire [31:0] result);
    wire [31:0] data = {upper2 ? 16'h006f : 16'h0013,
                        low6 ? 16'h0040 : 16'h0000};
    serv_aligner s(
        .clk(clk), .rst(rst),
        .i_ibus_adr(32'd2), .i_ibus_cyc(1'b1),
        .i_wb_ibus_rdt(data ^ (alt ? 32'h00080000 : 0)),
        .i_wb_ibus_ack(beat), .o_ibus_ack(done), .o_ibus_rdt(result)
    );
endmodule

module challenge;
    reg clk=0, rst=0, warm=0, beat=0, loose=0, upper2=0, low6=0;
    wire [4:0] done;
    wire [31:0] word [0:4];
    fetch original(.clk(clk), .rst(rst || warm), .beat(beat),
                   .upper2(upper2), .low6(low6), .complete(done[0]), .word(word[0]));
    // Same three observed bits. Permit a different unobserved upper-halfword bit.
    channel wide(clk,rst||warm,beat,upper2,low6,1'b1,done[1],word[1]);
    // A prior unobserved transaction initialized a pending halfword.
    channel old0(clk,rst,beat||warm,upper2&&!warm,low6,1'b0,done[2],word[2]);
    channel old1(clk,rst,beat||warm,upper2||warm,low6,1'b0,done[3],word[3]);
    // Drop the hold assumption. Active-edge inputs remain race free.
    channel change(clk,rst||warm,loose,upper2,low6,1'b0,done[4],word[4]);

    integer d,i,j;
    reg [3:0] pre[0:4], post[0:4];
    reg [4:0] hit;
    reg [31:0] last, changed;
    initial begin
        for(d=0;d<4096;d=d+1) begin
            rst=1; beat=0; loose=0;
            #5 clk=1; #5 clk=0;
            rst=0; warm=1;
            #5 clk=1; #5 clk=0;
            warm=0;
            for(i=0;i<4;i=i+1) begin
                {beat,upper2,low6}=d[11-3*i -: 3];
                loose=beat;
                #5;
                for(j=0;j<5;j=j+1) begin
                    pre[j][3-i]=done[j];
                    hit[j]=done[j] && (word[j]==32'h0000006f);
                end
                last=done[0] ? word[0] : 0;
                changed=done[1] ? word[1] : 0;
                clk=1;
                loose <= i==1;
                #1;
                for(j=0;j<5;j=j+1) post[j][3-i]=done[j];
                #4 clk=0;
            end
            if(pre[0]!==pre[1] || post[0]!==post[1] || pre[2]!==pre[3])
                $fatal(1,"Uncontrolled comparison at %h",d);
            $display("CASE %03h %h%h %h %h%h %b %h %h",
                     d[11:0],pre[0],post[0],pre[2],pre[4],post[4],hit,last,changed);
        end
        $finish;
    end
endmodule
