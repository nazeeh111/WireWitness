// SPDX-License-Identifier: Apache-2.0
// A second write arrives while a previous response remains stalled.
`timescale 1ns/1ps
`default_nettype none
module observer_tb #(parameter integer D = 4);
    reg clk = 0, rst, rearm;
    reg [31:0] s_axil_awaddr, s_axil_wdata;
    reg [2:0] s_axil_awprot;
    reg [3:0] s_axil_wstrb;
    reg s_axil_awvalid, s_axil_wvalid, s_axil_bready, reg_wr_wait, reg_wr_ack;
    wire mismatch;
    observer_miter #(.D(D)) dut(.*);

    integer cycles = 0, reports = 0, queued = 0, cancelled = 0, blocked = 0;
    integer accepted = 0, draws = 0, resets = 0, clears = 0;
    integer row = -1, sample = 0;
    reg [31:0] controls = 0;
    // Controls [0..4] = AWVALID, WVALID, BREADY, WAIT and ACK in that order.
    task drive(input [4:0] u, input flush, input restart);
        begin
            rst = flush;
            rearm = restart;
            {reg_wr_ack, reg_wr_wait, s_axil_bready, s_axil_wvalid, s_axil_awvalid} = u;
            #1;
            if (mismatch !== 0) $fatal(1,"Pre-edge mismatch at %0d",cycles);
            if (rst) resets = resets + 1;
            if (dut.clear) begin
                clears = clears + 1;
                if (dut.active[D-1] && dut.pending[D-1]) cancelled = cancelled + 1;
            end else begin
                controls[u] = 1;
                if (dut.queued) queued = queued + 1;
                if (dut.ww_alarm) reports = reports + 1;
                if (dut.ar && dut.wr && (&u[1:0])) accepted = accepted + 1;
                if (!dut.ar && !dut.wr && (&u[1:0])) blocked = blocked + 1;
                if (!u) draws = draws + 1;
            end
`ifdef RECORD
            if (row >= 0) begin
                $display("TRACE %0d %0d %0d %b %0d %b", row, sample, u,
                    dut.attached.ww_observer.probe, dut.attached.ww_observer.code,
                    {dut.ar, dut.wr, dut.bv, dut.en, dut.queued,
                     dut.ww_valid, dut.ww_alarm, dut.ww_sticky});
                sample = sample + 1;
            end
`endif
            clk = 1; #1;
            if (mismatch !== 0) $fatal(1,"Post-edge mismatch at %0d",cycles);
`ifdef RECORD
            if (row >= 0)
                $display("POST %0d %0d %b", row, sample-1, dut.ww_sticky);
`endif
            clk = 0; #1;
            cycles = cycles + 1;
        end
    endtask
    task tick(input [4:0] u);
        begin drive(u,0,0); end
    endtask
    task reset_all;
        begin drive(0,1,0); end
    endtask
    task target;
        begin tick(3); tick(16); tick(3); end
    endtask
    integer i;
    initial begin
        s_axil_awaddr = 32'h4000_002c;
        s_axil_wdata = 32'h5a05_84f0;
        s_axil_awprot = 2;
        s_axil_wstrb = 15;
`ifdef RECORD
        $display("PAYLOAD %h %h %h %h", s_axil_awaddr, s_axil_awprot, s_axil_wdata, s_axil_wstrb);
`endif
        // Six histories. One common four-sample continuation.
        for (i=0; i<6; i=i+1) begin
            reset_all;
            sample = 0;
            row = i;
            tick(3); tick(16);
            case (i)
                0: begin tick(1); tick(2); tick(0); tick(0); end
                1: begin tick(3); tick(0); tick(0); tick(0); end
                2: begin tick(0); tick(3); tick(0); tick(0); end
                3: begin tick(0); tick(0); tick(3); tick(0); end
                4: begin tick(0); tick(0); tick(0); tick(3); end
                5: begin tick(3); tick(4); tick(16); tick(3); end
            endcase
            repeat (4) tick(0);
            row = -1;
        end

        // Cancel an alarm exactly at its reporting edge, on a DUT reset and
        // separately on monitor re-arm. The latter is effective only in RESTART.
        reset_all; target; repeat (D-1) tick(0); reset_all;
        target; repeat (D-1) tick(0); drive(0,0,1);
        repeat (D+1) tick(0);
        // Blocked offers, skewed acceptances, backpressure and timer expiry.
        reset_all; tick(2); tick(1); tick(3); tick(11); tick(0); tick(0);
        tick(0); tick(7); tick(16); tick(4);
        for (i=0; i<1024; i=i+1) begin
            s_axil_awaddr = 32'h09a4_e00c * i;
            s_axil_wdata = 32'h7345_6301 * i;
            s_axil_awprot = i[2:0];
            s_axil_wstrb = i[6:3];
            drive(i[4:0] ^ i[5:1], i%97 == 13, i%83 == 79);
        end
        if (!(&controls) || !cancelled || !queued || !reports || !blocked || !accepted || !draws)
            $fatal(1,"Coverage failure");
        $display("PASS %0d %0d %0d %0d %0d %0d %0d %0d %0d",
                 cycles, queued, reports, cancelled, accepted, blocked, draws, resets, clears);
        $finish;
    end
endmodule
`default_nettype wire
