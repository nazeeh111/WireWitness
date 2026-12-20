// Drive the original RTL. Read occupancy after the edge to determine the
// event independently of the compiler's pre-edge Boolean expression.
`timescale 1ns/1ps
`default_nettype none

module enumerate_fifo #(parameter DELAY = 0, WRITE_ON_FULL = 0);
    localparam TARGET = 2;
    localparam LAST = TARGET + DELAY;
    localparam RUNS = 1 << (3 * (LAST + 2)); // Include inputs at the reset edge.
    reg clk, rst, wr, rd, data;
    wire full, empty, value;
    wire [1:0] fill;

    sfifo #(.BW(1), .LGFLEN(1), .OPT_WRITE_ON_FULL(WRITE_ON_FULL)) reference (
        .i_clk(clk), .i_reset(rst), .i_wr(wr), .i_data(data), .i_rd(rd),
        .o_full(full), .o_fill(fill), .o_empty(empty), .o_data(value)
    );
`ifndef HIDDEN
    wire got_full, got_empty, got_data, valid, alarm, sticky;
    wire [1:0] got_fill;
    ww_instrumented instrumented (
        .i_clk(clk), .i_reset(rst), .i_wr(wr), .i_data(data), .i_rd(rd),
        .o_full(got_full), .o_fill(got_fill), .o_empty(got_empty), .o_data(got_data),
        .ww_valid(valid), .ww_alarm(alarm), .ww_sticky(sticky)
    );
    reg fired;
`endif

    integer run, sample;
    reg [6*(LAST+1)-1:0] measurements;
    reg [1:0] occupancy;
    reg hit;
    initial begin
        clk = 0;
        for (run = 0; run < RUNS; run = run + 1) begin
            rst = 1;
            {wr, rd, data} = run[2:0];
            #1 clk = 1;
            #1 clk = 0;
            rst = 0;
            measurements = 0;
            hit = 1'bx;
            for (sample = 0; sample <= LAST; sample = sample + 1) begin
                {wr, rd, data} = run >> (3 * (sample + 1));
                #1;
                if ((^{full, fill, empty}) === 1'bx || fill > 2)
                    $fatal(1, "Invalid reference state %d at %d", run, sample);
                measurements = (measurements << 6) | {wr, full, rd, fill[0], empty, data};
                occupancy = fill;
`ifndef HIDDEN
                if ({full, fill, empty} !== {got_full, got_fill, got_empty})
                    $fatal(1, "Control outputs changed %d at %d", run, sample);
                // The unreset data RAM has no defined output while empty.
                if (!empty && ((^value) === 1'bx || value !== got_data))
                    $fatal(1, "Valid data changed %d at %d", run, sample);
                if (valid !== (sample == LAST) || sticky !== 1'b0 ||
                    (sample < LAST && alarm !== 1'b0))
                    $fatal(1, "Monitor timing mismatch %d at %d", run, sample);
                fired = alarm;
`endif
                clk = 1;
                #1;
                if (sample == TARGET) hit = occupancy == 1 && fill == 2;
                clk = 0;
            end
`ifndef HIDDEN
            if (fired !== hit || sticky !== hit || valid !== 1'b0 || alarm !== 1'b0)
                $fatal(1, "Alarm or retention mismatch %d", run);
`endif
            $display("RUN %0d %h %b", run, measurements, hit);
        end
    end
endmodule

// Exercise even the input words which no execution can produce.
module enumerate_words #(parameter DELAY = 0);
    localparam LAST = 2 + DELAY;
    reg clk, clear;
    reg [1:0] probe; // {o_full, i_wr}, checked against the generated pin map
    wire valid, possible, certain, ambiguous, inconsistent;
    ww_guard observer (clk, clear, probe, valid, possible, certain, ambiguous, inconsistent);

    integer word, sample;
    initial begin
        clk = 0;
        for (word = 0; word < (1 << (2 * (LAST + 1))); word = word + 1) begin
            clear = 1;
            probe = 0;
            #1 clk = 1;
            #1 clk = 0;
            clear = 0;
            for (sample = 0; sample <= LAST; sample = sample + 1) begin
                probe = word >> (2 * (LAST - sample));
                #1;
                if (sample == LAST) begin
                    if (valid !== 1'b1) $fatal(1, "Missing guard decision");
                    $display("WORD %0d %b", word, {possible, certain, ambiguous, inconsistent});
                end else if ({valid, possible, certain, ambiguous, inconsistent} !== 5'b0)
                    $fatal(1, "Early guard decision");
                clk = 1;
                #1 clk = 0;
            end
        end
    end
endmodule

`default_nettype wire
