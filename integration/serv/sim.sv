`default_nettype none
module serv_tb #(parameter integer D=4, TEST=0);
    reg clk = 0, rst, rearm, i_ibus_cyc, i_wb_ibus_ack;
    reg [31:0] i_ibus_adr, i_wb_ibus_rdt;
    wire mismatch;
    serv_miter #(.D(D),.TEST(TEST)) dut(.*);
    integer i, edges = 0, wraps = 0, stalls = 0, adv = 0, done = 0, stray = 0;
    integer alarms = 0, cancelled = 0, clears = 0;
    reg [31:0] seen = 0;
    reg [15:0] saved;

    task tick(input reset, arm, cyc, ack, input [31:0] addr);
        begin
            rst = reset;
            rearm = arm;
            i_ibus_cyc = cyc;
            i_wb_ibus_ack = ack;
            i_ibus_adr = addr;
            i_wb_ibus_rdt = 32'h34e7_2012 + edges * 32'h71c5_09a9;
            #4;
            if (mismatch !== 0) $fatal(1,"pre-edge mismatch at %0d",edges);
            if (dut.clear) begin
                clears = clears + 1;
                if (dut.initialized && dut.active[D-1] && dut.history[D-1])
                    cancelled = cancelled + 1;
            end else begin
                seen[{dut.phase,cyc,ack,addr[2:1]}] = 1;
                if (dut.phase && (&addr[31:2])) wraps = wraps + 1;
                if (cyc && !ack) stalls = stalls + 1;
                if (dut.advance) adv = adv + 1;
                if (dut.complete) done = done + 1;
                if (dut.stray) stray = stray + 1;
                if (dut.ww_alarm) alarms = alarms + 1;
            end
            if (dut.initialized && dut.phase &&
                dut.o_ibus_rdt !== {i_wb_ibus_rdt[15:0], saved})
                $fatal(1,"unexpected word assembly at %0d",edges);
            if (ack) saved = i_wb_ibus_rdt[31:16];
            clk = 1; #4;
            if (dut.ww_sticky !== dut.latched) $fatal(1,"sticky mismatch at %0d",edges);
            clk = 0; #2; edges = edges + 1;
        end
    endtask

    task cancel(input local_only);
        begin
            tick(1,0,0,0,0);
            tick(0,0,1,1,2);
            tick(0,0,0,1,32'hffff_fffe); // qualifies for all three questions
            repeat (D-1) tick(0,0,1,0,0);
            tick(!local_only,local_only,0,0,0);
        end
    endtask
    initial begin
        cancel(0);
        cancel(1);
        // Both phases at every combination of cycle, ack and address bits.
        for (i=0;i<32;i=i+1) begin
            tick(1,0,0,0,0);
            if (i[4]) tick(0,0,1,1,2);
            tick(0,0,i[3],i[2],{29'h1fffffff,i[1:0],1'b0});
        end
        // Alternating phase and changing payload across several pointer wraps.
        for (i=0;i<640;i=i+1) tick(0,0,i[1],1,32'hffff_fffe);
        for (i=0;i<512;i=i+1)
            tick(i%157==19,i%191==61,i[3]^i[6],i[5]^i[2],i*32'h9e37_79b2);
        repeat (D+1) tick(0,0,1,0,0);
        if (!(&seen) || !wraps || !stalls || !done || !stray || !cancelled || alarms < 300)
            $fatal(1,"insufficient stimulus coverage");
        $display("PASS %0d %0d %0d %0d %0d %0d %0d %0d %0d",
            edges,clears,wraps,stalls,adv,done,stray,alarms,cancelled);
        $finish;
    end
endmodule
`default_nettype wire
