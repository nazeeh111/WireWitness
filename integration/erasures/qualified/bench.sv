`default_nettype none
// OpenTitan prim_filter, Cycles=128, AsyncOn=0. Both b96 pins are internal.
// Check the original source, instrumented design, standalone reporter with
// unreliable absent payloads and independent two-rail implementation together.
module ww_qualified_bench;
    reg clk = 0, rst_n = 1, en = 0, x = 0;
    reg [1:0] present;
    wire original_y, installed_y;
    wire [3:0] installed, direct, reference;
    prim_filter #(.AsyncOn(0), .Cycles(128)) original (
        .clk_i(clk), .rst_ni(rst_n), .enable_i(en), .filter_i(x), .filter_o(original_y)
    );
    ww_instrumented wrapper (
        .clk_i(clk), .rst_ni(rst_n), .enable_i(en), .filter_i(x), .filter_o(installed_y),
        .ww_present(present), .ww_valid(installed[3]), .ww_known(installed[2]),
        .ww_alarm(installed[1]), .ww_sticky(installed[0])
    );
    wire [1:0] taps = {original.stored_vector_q[30],original.stored_vector_q[126]};
    wire [1:0] noise = x ? 2'bxx : ~taps;
    wire [1:0] probe = (present & taps) | (~present & noise);
    ww_monitor candidate(clk,!rst_n,probe,present,direct[3],direct[2],direct[1],direct[0]);
    ww_reference baseline(clk,!rst_n,probe,present,reference[3],reference[2],reference[1],reference[0]);

    localparam integer N = 640;
    reg source [0:N-1], early [0:N-1];
    reg [31:0] rnd = 32'hf741bc90;
    reg due, received, failed, prior;
    reg [3:0] expected;
    integer ep, t, samples = 0, live = 0, known = 0, hits = 0;
    integer unknown = 0, hidden_hits = 0, moving_unknown = 0;
    initial begin
        for (ep = 0; ep < 8; ep = ep+1) begin
            // Cancel an epoch just before its first result, then rearm after
            // clear, unknown and failing epochs. Each reset covers a clock edge.
            rst_n = 0; present = 0; #1;
            if (|{installed[3:1],direct[3:1],reference[3:1]} !== 1'b0 ||
                (ep && {installed[0],direct[0],reference[0]} !== {3{prior}}))
                $fatal(1,"Clear before edge ep=%0d",ep);
            clk = 1; #1; clk = 0;
            if ({installed,direct,reference} !== 12'b0)
                $fatal(1,"Clear after edge ep=%0d",ep);
            rst_n = 1; prior = 0;
            for (t = 0; t < (ep == 0 ? 134 : N); t = t+1) begin
                rnd = {rnd[30:0],rnd[31]^rnd[21]^rnd[1]^rnd[0]};
                en = rnd[7];
                x = ep == 1 ? t < 300 : rnd[3];
                case (ep)
                    1: present = 2'b11;
                    2: present = 2'b00;
                    3: present = 2'b10;
                    4: present = 2'b01;
                    // One lane per clock. Switching every 96 clocks loses
                    // both copies of some launches and delivers both for others.
                    5: present = (t / 96) % 2 ? 2'b01 : 2'b10;
                    default: present = rnd[1:0];
                endcase
                // Score from original launches and actual delivery times,
                // without stepping either monitor's internal state machine.
                source[t] = x;
                early[t] = present[1];
                due = t >= 134;
                received = due && (early[t-96] || present[0]);
                failed = received && source[t-127];
                expected = {due,received,failed,prior};
                #1;
                if (installed_y !== original_y || wrapper.ww_taps !== taps)
                    $fatal(1,"DUT mismatch ep=%0d t=%0d",ep,t);
                if (installed !== expected || direct !== expected || reference !== expected)
                    $fatal(1,"Report ep=%0d t=%0d want=%b installed=%b direct=%b ref=%b",
                           ep,t,expected,installed,direct,reference);
                samples = samples + 1;
                live = live + due;
                known = known + received;
                hits = hits + failed;
                if (due && !received) begin
                    unknown = unknown + 1;
                    hidden_hits = hidden_hits + source[t-127];
                    if (ep == 5) moving_unknown = moving_unknown + 1;
                end
                prior = prior || failed;
                clk = 1; #1; clk = 0;
                if ({installed[0],direct[0],reference[0]} !== {3{prior}} ||
                    installed_y !== original_y)
                    $fatal(1,"Post-edge ep=%0d t=%0d",ep,t);
            end
        end
        if (live != 7*(N-134) || live != known+unknown || hits == 0 || hits == known ||
            hidden_hits == 0 || hidden_hits == unknown || moving_unknown == 0)
            $fatal(1,"Missing coverage");
        $display("PASS samples=%0d live=%0d known=%0d hits=%0d unknown=%0d hidden_hits=%0d moving_unknown=%0d resets=%0d",
                 samples,live,known,hits,unknown,hidden_hits,moving_unknown,ep);
        $finish;
    end
endmodule
`default_nettype wire
