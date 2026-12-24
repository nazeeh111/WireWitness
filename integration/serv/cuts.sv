// Additional D4 state separation experiment after the first runs.
// At sample 6 print each prefix, the stored data and four future replies.
// All signals are pre-edge. Bit 0 of a response is the earliest answer.
`default_nettype none
module serv_cuts #(parameter integer TEST = 0);
    reg clk = 0, rst, i_ibus_cyc, i_wb_ibus_ack;
    wire [31:0] i_ibus_adr = 2, i_wb_ibus_rdt = 0;
    wire [31:0] o_ibus_rdt, o_wb_ibus_adr;
    wire o_ibus_ack, o_wb_ibus_cyc, ww_valid, ww_alarm, ww_sticky;
    ww_attached dut(.*);
    wire turn = i_wb_ibus_ack && i_ibus_adr[1];
    wire request = TEST == 2 ? turn && !i_ibus_cyc :
                   TEST == 1 ? turn && o_ibus_ack : turn;
    // Advance and complete permit all five menu bits. Stray uses the
    // three selected bits only. The other two slots are zero padding.
    wire [4:0] reads = {i_ibus_adr[2],o_wb_ibus_adr[2],o_wb_ibus_cyc,
                        TEST == 2 ? 2'b00 : {i_ibus_adr[1],i_wb_ibus_ack}};
    reg [29:0] prefix;
    reg [19:0] suffix;
    reg [3:0] fired, reply;
    reg sticky;
    integer t, state, word, k, future, i;
    task sample(input cyc, ack);
        begin
            rst = t == -1;
            i_ibus_cyc = cyc;
            i_wb_ibus_ack = ack;
            #4;
            if (t >= 0 && t < 6) prefix[t*5+:5] = reads;
            if (t >= 2 && t < 6) fired[t-2] = request;
            if (t == 6) begin
                state = dut.ww_observer.code;
                sticky = ww_sticky;
            end
            if (t >= 6) begin
                if (ww_valid !== 1) $fatal(1,"late startup");
                suffix[(t-6)*5+:5] = reads;
                reply[t-6] = ww_alarm;
            end
            clk = 1; #4; clk = 0; #2;
            t = t + 1;
        end
    endtask
    initial begin
        for (word=0;word<(TEST==2 ? 8 : 16);word=word+1)
        if (TEST!=1 || !(word & (word>>1)))
        for (k=0;k<(TEST==2 ? 3 : 1);k=k+1)
        for (future=0;future<(TEST==2 ? 2 : 1);future=future+1) begin
            t = -1;
            sample(0,0);
            if (TEST == 0) begin
                // All prefixes deliver one early pulse, even at even parity.
                sample(1,1); sample(1,~(^word));
                for (i=0;i<4;i=i+1) sample(1,word[i]);
            end else if (TEST == 1) begin
                sample(1,0); sample(1,word[0]);
                for (i=0;i<4;i=i+1) sample(1,word[i] ^ word[i+1]);
            end else begin
                // Three final rows. Only the unobserved final ACK depends
                // on the future. The first six observed samples stay fixed.
                sample(1,0); sample(1,(^word) ^ (k==2));
                for (i=0;i<3;i=i+1) sample(0,word[i]);
                sample(k==0,(k==2) ^ future[0]);
            end
            repeat (4) sample(1,0);
            if (fired !== reply || sticky !== (TEST == 0))
                $fatal(1,"incorrect response");
            $display("CUT %0d %0d %0d %0d %0d %0d %0d",
                3*word+k,future,prefix,state,sticky,suffix,reply);
        end
        $finish;
    end
endmodule
`default_nettype wire
