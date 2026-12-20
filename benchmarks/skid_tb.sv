// Construct every logical queue by pushing from reset. At each one, try
// every combination of payload, input validity and downstream readiness.
`timescale 1ns/1ps
`default_nettype none

module skid_tb #(parameter WIDTH = 1);
    reg clk = 0, rst, put, take;
    reg [WIDTH-1:0] data;
    wire ready, valid;
    wire [WIDTH-1:0] front;
    skidbuffer #(.DW(WIDTH), .OPT_LOWPOWER(1)) reference (
        .i_clk(clk), .i_reset(rst), .i_valid(put), .i_ready(take), .i_data(data),
        .o_valid(valid), .o_ready(ready), .o_data(front)
    );
`ifndef SOURCE_ONLY
    wire got_ready, got_valid, enabled, alarm, sticky;
    wire [WIDTH-1:0] got_front;
    ww_attached observed (
        .i_clk(clk), .i_reset(rst), .i_valid(put), .i_ready(take), .i_data(data),
        .o_valid(got_valid), .o_ready(got_ready), .o_data(got_front),
        .ww_valid(enabled), .ww_alarm(alarm), .ww_sticky(sticky)
    );
`endif

    task tick;
        begin #1 clk = 1; #1 clk = 0; #1; end
    endtask

    task check_state(input integer size, input [WIDTH-1:0] head, tail);
        begin
            if (valid !== (size > 0) || ready !== (size < 2) || front !== head ||
                reference.LOGIC.r_valid !== (size == 2) || reference.LOGIC.r_data !== tail)
                $fatal(1, "Queue invariant failed for size %d", size);
`ifndef SOURCE_ONLY
            if ({got_ready, got_valid, got_front} !== {ready, valid, front})
                $fatal(1, "Instrumented outputs changed");
`endif
        end
    endtask

    integer n, q, stim, after_size, transitions = 0;
    reg [WIDTH-1:0] head, tail, after_head, after_tail;
    reg fire;
    initial begin
        for (n = 0; n <= 2; n = n + 1)
        for (q = 0; q < (1 << (WIDTH*n)); q = q + 1)
        for (stim = 0; stim < (4 << WIDTH); stim = stim + 1) begin
            rst = 1;
            {put, take, data} = stim;
            tick; rst = 0;
            check_state(0, 0, 0);
            head = q; tail = q >> WIDTH;
            put = 1; take = 0;
            if (n > 0) begin data = head; tick; end
            if (n > 1) begin data = tail; tick; end
            {put, take, data} = stim;
            #1;
            check_state(n, head, tail);
            fire = n == 2 && !take;
`ifndef SOURCE_ONLY
            if (enabled !== 1'b1 || alarm !== fire || sticky !== 1'b0)
                $fatal(1, "Wrong full-stall verdict");
`endif
            // A full queue cannot accept a new element even on a pop.
            after_size = n - (take && n > 0) + (put && n < 2);
            after_head = n > 0 && !take ? head : (n == 2 ? tail : (put ? data : 0));
            after_tail = after_size == 2 ? (n == 2 ? tail : data) : 0;
            tick;
            check_state(after_size, after_head, after_tail);
`ifndef SOURCE_ONLY
            if (sticky !== fire) $fatal(1, "Wrong retained verdict");
`endif
            transitions = transitions + 1;
        end
        $display("QUEUE PASS %0d", transitions);
    end
endmodule

`default_nettype wire
