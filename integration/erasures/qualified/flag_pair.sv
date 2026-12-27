// Run both histories with restored Known, then the two alternative marks.
// Only marks, marked data and flags are evidence. Enable was not captured.
module flag_pair;
    reg clk=0, rst_n=0, enable=0, value=0;
    reg [2:0] present=0, observed;
    reg [3:0] expected;
    wire original, attached;
    wire [3:0] actual;
    prim_filter #(.Cycles(128), .AsyncOn(0)) ref_filter (
        .clk_i(clk), .rst_ni(rst_n), .enable_i(enable), .filter_i(value), .filter_o(original)
    );
    ww_instrumented inst (
        .clk_i(clk), .rst_ni(rst_n), .enable_i(enable), .filter_i(value), .filter_o(attached),
        .ww_present(present), .ww_valid(actual[3]), .ww_known(actual[2]),
        .ww_alarm(actual[1]), .ww_sticky(actual[0])
    );

    integer f, side, t;
    initial begin
        f=$fopen("witness.txt","r");
        if (!f) $fatal(1,"missing input");
        for (side=0; side<4; side=side+1) begin
            rst_n=0; value=0; enable=0; present=0;
            #1; clk=1; #1; clk=0; #1; rst_n=1;
            for (t=0; t<900; t=t+1) begin
                if ($fscanf(f,"%b %b %b %b",value,present,observed,expected)!=4)
                    $fatal(1,"missing row at %0d",t);
                if (t==14 && value!==(side==1)) $fatal(1,"wrong value for launch 14");
                enable=(t%4!=0);
                #1;
                if ((inst.ww_taps & present)!==(observed & present))
                    $fatal(1,"marked tap differs at %0d on side %0d",t,side);
                if (expected!==actual) $fatal(1,"wrong flags at %0d on side %0d",t,side);
                if (original!==attached) $fatal(1,"filter differs before edge %0d",t);
                clk=1; #1;
                if (original!==attached) $fatal(1,"filter differs after edge %0d",t);
                clk=0; #1;
            end
        end
        $fclose(f);
        $display("Matched all four histories at 900 edges each");
        $finish;
    end
endmodule
