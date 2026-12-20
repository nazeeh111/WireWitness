`timescale 1ns/1ns
`default_nettype none

// Deliberate contract violation between the first and second groups.
// A reset edge before the third group synchronizes the observer again.
module reset_tb;
    reg clk=0, rst_n=1;
    wire a,b,alarm,valid;
    prim_filter #(.AsyncOn(0),.Cycles(4)) vec (
        .clk_i(clk), .rst_ni(rst_n), .filter_i(1'b1), .enable_i(1'b1), .filter_o(a)
    );
    prim_filter_ctr #(.AsyncOn(0),.CntWidth(2)) ctr (
        .clk_i(clk), .rst_ni(rst_n), .filter_i(1'b1), .enable_i(1'b1),
        .filter_o(b), .thresh_i(2'd3)
    );
    ww_monitor observer(.clk(clk), .clear(!rst_n), .probe(1'b1),
                        .valid(valid), .alarm(alarm), .sticky());
    integer g,t;
    reg [3:0] observed;
    initial begin
        for (g=0; g<3; g=g+1) begin
            #1 rst_n=0;
            #1;
            if (valid !== 0 || alarm !== 0 || a !== 0 || b !== 0) $fatal(1,"Reset failure");
            if (g!=1) clk=1;
            #1 clk=0;
            #1 rst_n=1;
            for (t=0; t<4; t=t+1) begin
                #1;
                if (valid !== 1 || a !== 0 || b !== 0) $fatal(1,"Pre-edge mismatch");
                observed[3-t]=alarm;
                clk=1;
                #1 clk=0;
                if (a !== (t==3) || b !== (t==3)) $fatal(1,"Wrong stable transition");
            end
            if (g!=1 && observed !== 4'b0001) $fatal(1,"Aligned monitor mismatch");
            $display("GROUP %0d %04b",g,observed);
        end
        $finish;
    end
endmodule
