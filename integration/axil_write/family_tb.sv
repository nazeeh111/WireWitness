// SPDX-License-Identifier: Apache-2.0
// For D = 1 ... M, realize every D-bit word with at least two zeros
// between ones. Check the literal event stream and the common suffix.
`timescale 1ns/1ps
`default_nettype none
module family_tb #(parameter M = 20);
    reg clk = 0, rst;
    reg [4:0] u;
    wire ar, wr, bv, en;
    axil_reg_if_wr dut(
        .clk(clk), .rst(rst),
        .s_axil_awaddr(32'h4000_002c), .s_axil_awprot(3'd2), .s_axil_awvalid(u[0]),
        .s_axil_awready(ar), .s_axil_wdata(32'h5a05_84f0), .s_axil_wstrb(4'hf),
        .s_axil_wvalid(u[1]), .s_axil_wready(wr), .s_axil_bvalid(bv),
        .s_axil_bready(u[2]), .reg_wr_wait(u[3]), .reg_wr_ack(u[4]), .reg_wr_en(en)
    );
    wire queued = ar && u[0] && wr && u[1] && bv && !u[2];
    integer d, h, i, count, edges = 0;
    task step(input [4:0] control, input expect_hit, input suffix);
        begin
            u = control; #1;
            if (!rst && queued !== expect_hit)
                $fatal(1,"Wrong event D=%0d h=%0d i=%0d",d,h,i);
            if (suffix && {ar, wr, bv, en, u} !== 9'b0010_00000)
                $fatal(1,"Different common suffix D=%0d h=%0d i=%0d",d,h,i);
            clk=1; #1; clk=0; #1;
            edges = edges + 1;
        end
    endtask
    initial begin
        for(d=1; d<=M; d=d+1) begin
            count = 0;
            for(h=0; h<(1<<d); h=h+1) begin
                if ((h & ((h>>1)|(h>>2)))==0) begin
                    rst=1; step(0,0,0); rst=0;
                    step(3,0,0); step(16,0,0); step(h==0 ? 1 : 0,0,0);
                    for(i=0; i<d; i=i+1) begin
                        if (h[i]) step(3,1,0);
                        else if (h==0 && i==0) step(2,0,0);
                        else if ((h>>i) && i>0 && h[i-1]) step(4,0,0);
                        else if ((h>>i) && i>1 && h[i-2]) step(16,0,0);
                        else step(0,0,0);
                    end
                    repeat(d) step(0,0,1);
                    count = count + 1;
                end
            end
            $display("ROW %0d %0d",d,count);
        end
        $display("EDGES %0d", edges);
        $finish;
    end
endmodule
`default_nettype wire
