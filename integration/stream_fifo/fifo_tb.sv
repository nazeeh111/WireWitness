// Compare the unmodified RTL and its attachment against a byte queue.
// No hierarchical reads or forced internal state.
`timescale 1ns/1ps
`default_nettype none
module fifo_tb;
    reg clk = 0, rst, wr, rd;
    reg [7:0] data;
    wire full, empty, got_full, got_empty, valid, alarm, sticky;
    wire [3:0] fill, got_fill;
    wire [7:0] head, got_head;

    sfifo #(.BW(8), .LGFLEN(3), .OPT_WRITE_ON_FULL(0)) original (
        .i_clk(clk), .i_reset(rst), .i_wr(wr), .i_rd(rd), .i_data(data),
        .o_full(full), .o_empty(empty), .o_fill(fill), .o_data(head)
    );
    ww_attached attached (
        .i_clk(clk), .i_reset(rst), .i_wr(wr), .i_rd(rd), .i_data(data),
        .o_full(got_full), .o_empty(got_empty), .o_fill(got_fill), .o_data(got_head),
        .ww_valid(valid), .ww_alarm(alarm), .ww_sticky(sticky)
    );

    reg [63:0] queue;
    integer size = 0, cycles = 0, resets = 0, alarms = 0, underflows = 0;
    integer both_full = 0, both_empty = 0;
    reg latched = 0;

    task check;
        begin
            if (full !== (size == 8) || empty !== (size == 0) || fill !== size[3:0])
                $fatal(1, "Reference flags at cycle %0d, size %0d", cycles, size);
            if ({got_full, got_empty, got_fill} !== {full, empty, fill})
                $fatal(1, "Changed DUT flags at cycle %0d", cycles);
            // There is no defined head while the FIFO is empty.
            if (size != 0 && head !== queue[7:0])
                $fatal(1, "Reference data at cycle %0d", cycles);
            if (size != 0 && got_head !== head)
                $fatal(1, "Changed DUT data at cycle %0d", cycles);
            if (valid !== !rst)
                $fatal(1, "Valid disagreement at cycle %0d", cycles);
            if (alarm !== (!rst && wr && size == 8))
                $fatal(1, "Alarm disagreement at cycle %0d, size %0d, wr %b rd %b",
                       cycles, size, wr, rd);
            if (sticky !== latched)
                $fatal(1, "Sticky disagreement at cycle %0d", cycles);
        end
    endtask

    task tick(input clear, input [1:0] request, input [7:0] payload);
        reg push, pop;
        begin
            {rst, wr, rd, data} = {clear, request, payload};
            #1;
            if (cycles > 0) check;  // Sticky is undefined before the first reset edge.
            if (rst) begin
                size = 0;
                latched = 0;
                resets = resets + 1;
            end else begin
                // Decide both grants from the pre-edge size. At full, only a
                // read can succeed. At empty, only a write can succeed.
                push = wr && size < 8;
                pop = rd && size > 0;
                latched = latched || (wr && !push);
                alarms = alarms + (wr && !push);
                underflows = underflows + (rd && !pop);
                if (rd && wr && !push) both_full = both_full + 1;
                if (rd && wr && !pop) both_empty = both_empty + 1;
                if (pop) begin
                    queue = queue >> 8;
                    size = size - 1;
                end
                if (push) begin
                    queue[8*size +: 8] = data;
                    size = size + 1;
                end
            end
            clk = 1;
            #1;
            check;  // Updated DUT and sticky, combinational alarm for held inputs.
            clk = 0;
            cycles = cycles + 1;
        end
    endtask

    integer prior, level, op, byte_in, active_cases = 0, reset_cases = 0;
    reg [31:0] random_word = 32'h9528b147;
    initial begin
        // Short counterexamples for crossed taps, ignored simultaneous
        // requests at full, and failure to retain the first alarm.
        tick(1, 0, 0);
        repeat (8) tick(0, 2'b10, cycles[7:0]);
        tick(0, 2'b11, 8'h5a);
        tick(0, 2'b00, 0);

        // Construct every (prior sticky, occupancy) with real requests.
        // Sweep every request and byte, then drain to check accepted data.
        for (prior = 0; prior < 2; prior = prior + 1)
            for (level = 0; level <= 8; level = level + 1)
                for (op = 0; op < 8; op = op + 1)
                    for (byte_in = 0; byte_in < (op[2] ? 1 : 256); byte_in = byte_in + 1) begin
                        tick(1, 0, 0);
                        repeat (prior == 1 ? 9 : level) tick(0, 2'b10, cycles[7:0]);
                        if (prior == 1) repeat (8-level) tick(0, 2'b01, 0);
                        if (size != level || latched !== prior[0]) $fatal(1, "Bad prefix");
                        tick(op[2], op[1:0], byte_in[7:0]);
                        if (op[2]) reset_cases = reset_cases + 1;
                        else active_cases = active_cases + 1;
                        while (size > 0) tick(0, 2'b01, 0);
                    end

        // Equal time since reset and identical last 4,097 input samples.
        for (level = 0; level <= 8; level = level + 8) begin
            tick(1, 0, 0);
            repeat (8) tick(0, level == 8 ? 2'b10 : 2'b00, 8'h3c);
            repeat (4096) tick(0, 2'b00, 0);
            tick(0, 2'b10, 8'ha5);
            if (latched !== (level == 8)) $fatal(1, "Lost long history");
        end

        // Repeated overflow, simultaneous requests at both boundaries,
        // pointer wrap, stale data after drain, then deterministic stress.
        repeat (32) tick(0, 2'b10, cycles[7:0]);
        repeat (1024) tick(0, 2'b11, cycles[7:0]);
        repeat (32) tick(0, 2'b01, cycles[7:0]);
        repeat (1024) tick(0, 2'b11, cycles[7:0]);
        repeat (8192) begin
            random_word = random_word ^ (random_word << 13);
            random_word = random_word ^ (random_word >> 17);
            random_word = random_word ^ (random_word << 5);
            tick(random_word[17:10] == 0, random_word[1:0], random_word[9:2]);
        end
        if (active_cases != 18432 || reset_cases != 72 || alarms == 0 || underflows == 0)
            $fatal(1, "Incomplete coverage");
        $write("PASS active_cases=%0d reset_cases=%0d cycles=%0d resets=%0d ",
               active_cases, reset_cases, cycles, resets);
        $display("alarms=%0d underflows=%0d both_full=%0d both_empty=%0d",
                 alarms, underflows, both_full, both_empty);
        $finish;
    end
endmodule
`default_nettype wire
