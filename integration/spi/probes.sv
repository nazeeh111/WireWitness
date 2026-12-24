// Free probes, including impossible completion strobes. Drive one history per
// predicted class and a common continuation. Every pair must differ in alarm.
`timescale 1ns/1ps
module probes #(parameter K = 0);
    localparam H = K == 0 ? 33 : K == 1 ? 29 : 5;
    localparam COUNT = K == 0 ? 34 : K == 1 ? 30 : 32;
    reg clk = 0, clear, line, strobe;
    wire [2:0] m, h;
    wire [(K==0 ? 0 : 1):0] pins = K==0 ? {1'b0,!line} : {strobe,line};
    ww_monitor emitted(clk,clear,pins,m[2],m[1],m[0]);
    hand #(.K(K)) manual(clk,clear,!line,line,strobe,h[2],h[1],h[0]);
    reg [H:0] signature [0:COUNT-1];
    integer i, j, t;
    reg expected, seen;
    initial begin
        for (i=0; i<COUNT; i=i+1) begin
            clear = 1; line = 0; strobe = 0; #1;
            if (m[2:1] !== 0 || h[2:1] !== 0) $fatal(1,"Clear did not mask");
            clk = 1; #1; clk = 0; #1;
            clear = 0; seen = 0; signature[i] = 0;
            for (t=0; t<=2*H; t=t+1) begin
                strobe = t >= H;
                if (K==2) begin
                    line = t < H ? i[t] : 0;
                    expected = t==5 ? i[0]^i[4] : t>5 && t<10 ? i[t-5] : 0;
                end else begin
                    line = t >= H-i;
                    expected = t >= 2*H-i;
                end
                #1;
                if (m !== {strobe,expected,seen} || h !== m)
                    $fatal(1,"Free probes fail at class %0d clock %0d",i,t);
                if (strobe) signature[i][t-H] = m[1];
                seen = seen || expected;
                clk = 1; #1;
                if (m[0] !== seen || h[0] !== seen) $fatal(1,"Sticky mismatch");
                clk = 0; #1;
            end
            for (j=0; j<i; j=j+1)
                if (signature[i] == signature[j]) $fatal(1,"Indistinguishable pair");
        end
        $display("DISTINCT %0d",COUNT);
        $finish;
    end
endmodule
