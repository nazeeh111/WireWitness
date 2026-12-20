module ww_replay;
    reg clk = 0, clear = 0, latched = 0;
    reg [1:0] probe = 0;
    wire valid, alarm, sticky;
    ww_monitor dut(.*);
    task reset_step;
        begin
            clear = 1; #1;
            if (valid !== 0 || alarm !== 0) $fatal(1, "Clear outputs");
            clk = 1; #1; clk = 0; latched = 0;
            if (dut.ww_memory !== 0 || sticky !== 0) $fatal(1, "Reset");
        end
    endtask
    task sample(input [1:0] word, input expected, input [1:0] future);
        begin
            clear = 0; probe = word; #1;
            if (valid !== 1 || alarm !== expected || sticky !== latched) $fatal(1, "Outputs");
            latched = latched || expected;
            clk = 1; #1; clk = 0;
            if (dut.ww_memory !== future || sticky !== latched) $fatal(1, "Update");
        end
    endtask
    initial begin
        reset_step;
        sample(2'd0, 0, 0);
        reset_step;
        sample(2'd1, 0, 0);
        reset_step;
        sample(2'd2, 0, 1);
        reset_step;
        sample(2'd3, 0, 1);
        reset_step;
        sample(2'd2, 0, 1);
        sample(2'd0, 0, 2);
        reset_step;
        sample(2'd2, 0, 1);
        sample(2'd1, 0, 2);
        reset_step;
        sample(2'd2, 0, 1);
        sample(2'd2, 0, 3);
        reset_step;
        sample(2'd2, 0, 1);
        sample(2'd3, 0, 3);
        reset_step;
        sample(2'd2, 0, 1);
        sample(2'd0, 0, 2);
        sample(2'd0, 1, 0);
        reset_step;
        sample(2'd2, 0, 1);
        sample(2'd0, 0, 2);
        sample(2'd1, 0, 0);
        reset_step;
        sample(2'd2, 0, 1);
        sample(2'd0, 0, 2);
        sample(2'd2, 1, 1);
        reset_step;
        sample(2'd2, 0, 1);
        sample(2'd0, 0, 2);
        sample(2'd3, 0, 1);
        reset_step;
        sample(2'd2, 0, 1);
        sample(2'd2, 0, 3);
        sample(2'd0, 1, 2);
        reset_step;
        sample(2'd2, 0, 1);
        sample(2'd2, 0, 3);
        sample(2'd1, 0, 2);
        reset_step;
        sample(2'd2, 0, 1);
        sample(2'd2, 0, 3);
        sample(2'd2, 1, 3);
        reset_step;
        sample(2'd2, 0, 1);
        sample(2'd2, 0, 3);
        sample(2'd3, 0, 3);
        $display("WIREWITNESS STREAM PASS");
        $finish;
    end
endmodule
