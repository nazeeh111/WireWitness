// One-step reference for the archived arbitrary-entry mailbox monitor.
// Seed the three state registers and old sticky independently on each trial.
// This deliberately includes states that reset cannot reach.
`timescale 1ns/1ps
module mailbox_check;
    reg clk = 0;
    reg clear, put, take, old_full, old_ack, old_sticky;
    reg [7:0] payload, old_data;
    wire full, ack, alarm, sticky, valid;
    wire [7:0] data;

    mailbox dut(
        .clk(clk), .rst(clear), .put(put), .take(take), .payload(payload),
        .full(full), .ack(ack), .data(data)
    );
    ww_monitor observed(
        .clk(clk), .clear(clear), .probe({take, put, full}),
        .valid(valid), .alarm(alarm), .sticky(sticky)
    );

    reg drop, write, expected_alarm;
    integer entry, alarms;
    initial begin
        alarms = 0;
        for (entry = 0; entry < (1 << 22); entry = entry + 1) begin
            {payload, old_data, old_ack, old_sticky, clear, put, old_full, take} = entry[21:0];
            dut.full = old_full;
            dut.ack = old_ack;
            dut.data = old_data;
            observed.sticky = old_sticky;
            #1;
            drop = put && old_full && !take;
            write = put && !drop;
            expected_alarm = !clear && drop;
            if (dut.dropped !== drop || valid !== !clear || alarm !== expected_alarm)
                $fatal(1, "Pre-edge disagreement at %h", entry);
            alarms = alarms + expected_alarm;
            clk = 1;
            #1;
            if (sticky !== (!clear && (old_sticky || drop)))
                $fatal(1, "Sticky disagreement at %h", entry);
            if (full !== (!clear && (write || (old_full && !take))) ||
                ack !== (!clear && write) ||
                data !== (clear ? 8'h00 : (write ? payload : old_data)))
                $fatal(1, "Mailbox transition disagreement at %h", entry);
            clk = 0;
        end
        if (alarms != 262144) $fatal(1, "Wrong alarm total");
        $display("PASS %0d transitions, %0d alarms", entry, alarms);
        $finish;
    end
endmodule
