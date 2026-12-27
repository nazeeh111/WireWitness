`timescale 1ns/1ps

// Measure every control transition on the real DUT. The same four prefixes
// reach the four skid states. Only the scoreboard reads internal signals.
module controls;
    reg clk = 0, rst = 1, s = 0, d = 0;
    wire r, v, held, first;
    axis_source dut(.clk(clk), .rst(rst), .s_axis_tvalid(s), .m_axis_tready(d),
                    .s_axis_tready(r), .m_axis_tvalid(v), .held(held), .first(first));
    wire [2:0] state = {dut.skid.genblk1.temp_m_axis_tvalid_reg, v, r};
    wire hit = dut.skid.genblk1.store_axis_input_to_temp && s;

    task automatic tick(input integer command, input echo);
        reg [2:0] prior;
        reg [3:0] word;
        reg inserted;
        begin
            rst = command < 0;
            {s,d} = rst ? 0 : command[1:0];
            #1;
            prior = state;
            word = {s,r,v,d};
            inserted = hit;
            if (!rst && ((^prior === 1'bx) || (inserted !== (word == 14))))
                $fatal(1, "unexpected pre-edge state or event");
            clk = 1;
            #1;
            if (first !== rst || (rst && state !== 3'd0))
                $fatal(1, "reset or first-edge marker mismatch");
            if (held !== (!rst && word[3] && !word[2]))
                $fatal(1, "stall marker mismatch");
            if (echo) $display("%d %d %d %d %d", prior, command, word, inserted, state);
            clk = 0;
            #1;
        end
    endtask

    integer n, i;
    initial begin
        for (n = 0; n < 4; n = n + 1) begin
            for (i = 0; i < 4; i = i + 1) begin
                tick(-1, 0);
                if (n >= 1) tick(0, 0);  // Idle
                if (n >= 2) tick(2, 0);  // Fill
                if (n >= 3) tick(2, 0);  // Spill
                tick(i, 1);
            end
        end
    end
endmodule
