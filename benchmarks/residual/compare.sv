// The expectations come from the independent window evaluator in oracle.py.
// Check both implementations before every rising edge and sticky after it.
module compare #(parameter integer WIDTH = 1);
    reg clk = 0, clear, expect_valid, expect_alarm, was_sticky;
    reg [WIDTH-1:0] probe;
    wire [2:0] original, compiled;
    ww_reference baseline(clk, clear, probe, original[2], original[1], original[0]);
    ww_monitor subject(clk, clear, probe, compiled[2], compiled[1], compiled[0]);
    integer n = 0, fd, size;
    initial begin
        fd = $fopen("stimuli.txt","r");
        if (!fd) $fatal(1,"No stimulus");
        while (!$feof(fd)) begin
            size = $fscanf(fd,"%d %d %d %d\n", clear, probe, expect_valid, expect_alarm);
            if (size != 4) $fatal(1,"Truncated input");
            #1;
            if (original[2:1] !== {expect_valid,expect_alarm} ||
                compiled[2:1] !== {expect_valid,expect_alarm})
                $fatal(1,"Wrong decision at %0d",n);
            if (n && (original[0] !== was_sticky || compiled[0] !== was_sticky))
                $fatal(1,"Wrong sticky before edge %0d",n);
            was_sticky = !clear && (was_sticky || expect_alarm);
            clk = 1; #1;
            if (original[0] !== was_sticky || compiled[0] !== was_sticky)
                $fatal(1,"Wrong sticky after edge %0d",n);
            n = n + 1;
            clk = 0; #1;
        end
        $display("PASS %0d",n);
        $finish;
    end
endmodule
