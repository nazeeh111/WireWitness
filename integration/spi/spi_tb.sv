// Use only public ports. Check wire timing, the sampled reply and the
// monitor against independent expectations before the active clock edge.
`timescale 1ns/1ps
module spi_tb #(parameter K = 0);
    reg clk = 0, rst_n = 1, dv = 0, miso = 1;
    reg [7:0] tx = 0;
    wire [7:0] rx;
    wire ready, rx_dv, sclk, mosi;
    wire [11:0] outputs = {ready,rx_dv,rx,sclk,mosi};
    SPI_Master #(.SPI_MODE(0), .CLKS_PER_HALF_BIT(2)) master (
        .i_Rst_L(rst_n), .i_Clk(clk), .i_TX_Byte(tx), .i_TX_DV(dv), .i_SPI_MISO(miso),
        .o_TX_Ready(ready), .o_RX_DV(rx_dv), .o_RX_Byte(rx), .o_SPI_Clk(sclk), .o_SPI_MOSI(mosi)
    );
    wire hv, ha, hs;
    hand #(.K(K)) human(clk, !rst_n, ready, miso, rx_dv, hv, ha, hs);
`ifdef ATTACHED
    wire [11:0] shadow;
    wire valid, alarm, sticky;
    ww_attached instrumented (
        .i_Rst_L(rst_n), .i_Clk(clk), .i_TX_Byte(tx), .i_TX_DV(dv), .i_SPI_MISO(miso),
        .o_TX_Ready(shadow[11]), .o_RX_DV(shadow[10]), .o_RX_Byte(shadow[9:2]),
        .o_SPI_Clk(shadow[1]), .o_SPI_MOSI(shadow[0]),
        .ww_valid(valid), .ww_alarm(alarm), .ww_sticky(sticky)
    );
`endif
    localparam H = K == 0 ? 33 : K == 1 ? 29 : 5;
    integer cycles = 0, age = 0, alarms = 0, answers = 0, bytes_seen = 0;
    reg [32:0] old_ready;
    reg [28:0] old_miso;
    reg v, a, seen;
    task tick;
        begin
            #1;
            v = rst_n && age >= H;
            case (K)
                0: a = v && !ready && !(|old_ready);
                1: a = v && rx_dv && (&old_miso);
                2: a = v && rx_dv && (old_miso[0] ^ old_miso[4]);
            endcase
            if ({hv,ha} !== {v,a} || (cycles && hs !== seen))
                $fatal(1, "Hand monitor mismatch at %0d", cycles);
`ifdef ATTACHED
            if (shadow !== outputs) $fatal(1, "Port mismatch before edge %0d", cycles);
            if ({valid,alarm} !== {v,a} || (cycles && sticky !== seen))
                $fatal(1, "Attached monitor mismatch at %0d", cycles);
`endif
            seen = rst_n && (seen || a);
            alarms = alarms + a;
            answers = answers + v;
            bytes_seen = bytes_seen + rx_dv;
            old_ready = {old_ready[31:0], ready};
            old_miso = {old_miso[27:0], miso};
            age = rst_n ? age+1 : 0;
            clk = 1; #1;
            if (hs !== seen) $fatal(1, "Hand sticky after edge %0d", cycles);
`ifdef ATTACHED
            if (shadow !== outputs || sticky !== seen)
                $fatal(1, "Attached port or sticky mismatch after edge %0d", cycles);
`endif
            clk = 0; #1;
            cycles = cycles + 1;
        end
    endtask
    task rearm;
        begin
            rst_n = 0; dv = 0; tick;
            if (outputs !== 0) $fatal(1, "Reset outputs");
            rst_n = 1; tick;
            if (ready !== 1) $fatal(1, "Not ready after reset");
        end
    endtask
    // Offset 0 accepts the request. Each extra DV postpones the clock
    // generator for a cycle. A one-clock low can land on or between captures.
    task transfer(input [7:0] reply, input integer extra, input integer glitch);
        integer t, u, before_count;
        reg [7:0] expected;
        begin
            if (ready !== 1 || rx_dv !== 0 || sclk !== 0) $fatal(1, "Expected idle");
            before_count = alarms;
            tx = ~reply;
            expected = reply;
            if (glitch >= 3 && glitch % 4 == 3) expected[7-glitch/4] = 0;
            for (t=0; t<=33+extra; t=t+1) begin
                u = t-extra;
                dv = t <= extra;
                miso = (u < 1 || u >= 32) ? !reply[0] : reply[7-u/4];
                if (u == glitch) miso = 0;
                if (ready !== (t == 0) || rx_dv !== (u == 32) ||
                    sclk !== (u >= 4 && (u%4 < 2)))
                    $fatal(1, "Unexpected control at offset %0d",t);
                if (u >= 2 && mosi !== tx[7-(u-2)/4])
                    $fatal(1, "Unexpected MOSI at offset %0d",t);
                if (u == 32 && rx !== expected) $fatal(1, "Expected %h, got %h", expected, rx);
                tick;
            end
            if (alarms - before_count != (K == 0 ? extra :
                    K == 1 ? (reply == 8'hff && glitch == 0) : (expected[0]^expected[1])))
                $fatal(1, "Wrong alarm count for %h extra %0d glitch %0d", reply, extra, glitch);
        end
    endtask
    integer i;
    initial begin
        rearm;
        for (i=0; i<256; i=i+1) transfer(i[7:0],0,0);
        for (i=3; i<=31; i=i+1) transfer(8'hff,0,i);
        transfer(8'hff,1,0);
        transfer(8'h55,8,0);
        dv = 1; tick;
        dv = 0; repeat(13) tick;
        rearm;
        transfer(8'hff,0,0);
        tick;
        if (bytes_seen != 288) $fatal(1, "Incomplete coverage");
        $display("PASS %0d %0d %0d %0d", cycles, bytes_seen, answers, alarms);
        $finish;
    end
endmodule
