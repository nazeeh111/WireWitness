// The learned implementation is constrained only on the legal words 0..14.
module compare(
    input wire clk, clear,
    input wire [3:0] probe,
    output wire legal, same_sticky, cleared, same_outputs, different_alarm
);
    wire original_valid, learned_valid;
    wire original_alarm, learned_alarm;
    wire original_sticky, learned_sticky;
    ww_monitor source(clk, clear, probe, original_valid, original_alarm, original_sticky);
    learned_monitor learned(clk, clear, probe, learned_valid, learned_alarm, learned_sticky);
    assign legal = probe != 4'b1111;
    assign same_sticky = original_sticky == learned_sticky;
    assign cleared = !original_sticky && !learned_sticky;
    assign different_alarm = original_alarm != learned_alarm;
    assign same_outputs = (original_valid == learned_valid) && !different_alarm && same_sticky;
endmodule

// Check the domain assumption against the original RTL, including every
// binary register assignment even if it cannot be reached from reset.
module controller_domain(
    input wire clk, rst,
    input wire [2:0] lane,
    output wire legal
);
    wire [3:0] status;
    wire busy;
    branch_test dut(clk, rst, lane, status, busy);
    assign legal = status != 4'b1111;
endmodule
