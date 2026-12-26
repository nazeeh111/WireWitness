`default_nettype none
// PLAN 0 = [127,31], 1 = [0,31], 2 = [0,127,31], LSB first.
module exercise;
    localparam integer W = `PLAN == 2 ? 3 : 2;
    reg clk = 0, rst_n = 1, en = 0, x = 0, prior = 0, held;
    wire signal, installed, valid, alarm, sticky, v, h, s;
    reg [W-1:0] present, noise;
    prim_filter #(.AsyncOn(0), .Cycles(128)) original (
        .clk_i(clk), .rst_ni(rst_n), .enable_i(en), .filter_i(x), .filter_o(signal)
    );
    wire early = original.stored_vector_q[30];
    wire late = original.stored_vector_q[126];
    wire [W-1:0] taps = `PLAN == 0 ? {early,late} : `PLAN == 1 ? {early,x} : {early,late,x};
    wire [W-1:0] garbled = (taps & present) | (noise & ~present);
    ww_monitor direct(clk, !rst_n, garbled, present, v, h, s);
    ww_instrumented wrapper (
        .clk_i(clk), .rst_ni(rst_n), .enable_i(en), .filter_i(x), .filter_o(installed),
        .ww_present(present), .ww_valid(valid), .ww_alarm(alarm), .ww_sticky(sticky)
    );

    reg [W-1:0] keep [0:599];
    reg event_at [0:599], ready, answer;
    reg [127:0] window;
    integer seed = 47371, rnd, ep, t, live = 0, hits = 0, samples = 0, blank = 0, full = 0;
    initial begin
        for (ep = 0; ep < 18; ep = ep + 1) begin
            #1; rst_n = 0; present = 0; noise = 0; #1;
            if ({v,h,valid,alarm} !== 4'b0000 || (ep > 0 && {sticky,s} !== {prior,prior}))
                $fatal(1,"Bad clear pre-edge");
            clk = 1; #1; clk = 0; prior = 0; window = 0; held = 0;
            if ({sticky,s} !== 2'b00) $fatal(1,"Failed clear");
            rst_n = 1;
            for (t = 0; t < (ep % 6 == 0 ? 100 : 600); t = t + 1) begin
                // Use the same data and enable streams for all three plans.
                rnd = $random(seed);
                x = rnd[4]; en = rnd[3]; noise = rnd[W-1:0];
                if (ep % 6 == 1) x = t == 6 || t == 7 || t == 472 || t == 473;
                if (ep % 6 == 2) x = t < 300;
                if (ep % 2 == 1) noise = 'x;
                // Decide which copies survive at *launch*. Apply the bits
                // at their own arrival times, even across a run of losses.
                case (ep % 6)
                    1: keep[t] = `PLAN == 0 ? 2 : 1;  // earliest lane only
                    2: keep[t] = 1 << (t % W);
                    3: keep[t] = 1 << ((t / 53) % W);
                    4: keep[t] = '1;
                    default: keep[t] = 1 << (rnd[15:8] % W);
                endcase
                present[0] = `PLAN == 0 ? (t >= 127 ? keep[t-127][0] : 0) : keep[t][0];
                present[W-1] = t >= 31 ? keep[t-31][W-1] : 0;
                if (`PLAN == 2) present[1] = t >= 127 ? keep[t-127][1] : 0;

                event_at[t] = x;
                ready = t >= 134;
                answer = ready ? event_at[t-127] : 1'b0;
                #1;
                if (original.stored_vector_q !== window || signal !== (en ? held : x) ||
                    installed !== signal) $fatal(1,"Filter mismatch ep=%0d t=%0d",ep,t);
                if ({v,h,s} !== {ready,answer,prior} || {valid,alarm,sticky} !== {v,h,s})
                    $fatal(1,"Report mismatch ep=%0d t=%0d",ep,t);
                window = {window[126:0],x};
                if (&window) held = 1;
                if (~|window) held = 0;
                prior = prior || answer;
                samples = samples + 1; live = live + ready; hits = hits + answer;
                if (ready && !present) blank = blank + 1;
                if (ready && &present) full = full + 1;
                clk = 1; #1; clk = 0;
                if ({sticky,s} !== {prior,prior}) $fatal(1,"Sticky update");
            end
        end
        if (live != 6990 || samples != 9300 || hits == 0 || hits == live || blank == 0 || full == 0)
            $fatal(1,"Coverage missing");
        $display("PASS samples=%0d live=%0d hits=%0d blank=%0d full=%0d resets=%0d",
                 samples,live,hits,blank,full,ep);
        $finish;
    end
endmodule

// Use PLAN 0. The pulse is deliberately outside the sampled-reset contract.
module pulse;
    reg clk = 0, rst_n = 1, x = 0;
    wire [1:0] taps = {dut.stored_vector_q[30],dut.stored_vector_q[126]};
    wire v1, h1, s1, v2, h2, s2, y;
    prim_filter #(.AsyncOn(0), .Cycles(128)) dut(clk,rst_n,1'b0,x,y);
    ww_monitor both(clk,!rst_n,taps,2'b11,v1,h1,s1);
    ww_monitor early(clk,!rst_n,taps,2'b10,v2,h2,s2);
    integer ep, t;
    initial begin
        for (ep = 0; ep < 3; ep = ep + 1) begin
            rst_n = 0; #1; clk = 1; #1; clk = 0; rst_n = 1; #1;
            for (t = 0; t <= 134; t = t + 1) begin
                x = t == 7;
                if (t == 41 && ep > 0) begin
                    rst_n = 0; #1;
                    if (ep == 1) begin rst_n = 1; #1; end
                end
                #1;
                if (t == 38 && taps[1] !== 1) $fatal(1,"Early copy absent");
                if (t == 134) begin
                    if (ep == 0 && {taps[0],v1,h1,v2,h2} !== 5'b11111) $fatal(1,"No reset");
                    if (ep == 1 && {taps[0],v1,h1,v2,h2} !== 5'b01011) $fatal(1,"Missed pulse");
                    if (ep == 2 && {taps[0],v1,h1,v2,h2} !== 5'b00000) $fatal(1,"Sampled");
                    $display("PULSE %0d late=%0d valid=%0d both=%0d early=%0d",ep,taps[0],v1,h1,h2);
                end
                clk = 1; #1; clk = 0; rst_n = 1;
            end
        end
        $finish;
    end
endmodule
`default_nettype wire
