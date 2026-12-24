// Two actual monitors on the unmodified AXI-Lite source, plus the same
// pair with arbitrary raw probes. The expected histories are bit queues.
`timescale 1ns / 1ps
module verify;
    reg clk = 0, rst;
    reg [31:0] s_axil_awaddr, s_axil_wdata;
    reg [2:0] s_axil_awprot, probe;
    reg [3:0] s_axil_wstrb;
    reg s_axil_awvalid, s_axil_wvalid, s_axil_bready, reg_wr_wait, reg_wr_ack;
    wire s_axil_awready, s_axil_wready, s_axil_bvalid, reg_wr_en;
    wire [1:0] s_axil_bresp;
    wire [31:0] reg_wr_addr, reg_wr_data;
    wire [3:0] reg_wr_strb;
    wire ww_valid, ww_alarm, ww_sticky;
    ww_attached actual(.*);
    wire [2:0] pins = {s_axil_wready,s_axil_awready,reg_wr_en};
    wire trigger = s_axil_awready && s_axil_awvalid && s_axil_wready &&
                   s_axil_wvalid && s_axil_bvalid && !s_axil_bready;
    wire bank_valid, bank_alarm, bank_sticky;
    ww_bank bank(clk,rst,pins,bank_valid,bank_alarm,bank_sticky);

    wire rv, ra, rs, bv, ba, bs;
    ww_monitor raw(clk,rst,probe,rv,ra,rs);
    ww_bank coded(clk,rst,probe,bv,ba,bs);

    integer age = 0, edges = 0, resets = 0, wraps = 0, count = 0;
    integer random_hits = 0, mismatch = 0, seed = 251224;
    integer i, j;
    reg [127:0] events, heads, confirmations, addresses = 0;
    reg ready, hit, latched, raw_hit, raw_sticky, witness = 0;
    task step(input clear, input [4:0] drive, input [2:0] word);
    begin
        rst = clear;
        {s_axil_wvalid,s_axil_bready,s_axil_awvalid,reg_wr_wait,reg_wr_ack} = drive;
        {s_axil_awprot,s_axil_awaddr,s_axil_wstrb,s_axil_wdata} =
            {$random(seed),$random(seed),$random(seed)};
        probe = word;
        #1;
        ready = !clear && (age >= 128);
        hit = ready && events[127];
        raw_hit = ready && heads[127] && confirmations[126];
        if ({ww_valid,ww_alarm} !== {ready,hit} ||
            {bank_valid,bank_alarm} !== {ready,hit})
            $fatal(1, "AXI mismatch at %0d age %0d", edges, age);
        if ({rv,ra} !== {ready,raw_hit} || bv !== ready)
            $fatal(1, "Raw mismatch at %0d age %0d", edges, age);
        if (edges > 0) begin
            if (ww_sticky !== latched || bank_sticky !== latched || rs !== raw_sticky)
                $fatal(1, "Pre-edge sticky mismatch at %0d", edges);
            if (raw.cursor !== age[6:0] || raw.read_slot !== ((age+2) % 128) ||
                raw.read_slot === raw.cursor || raw.warmed !== (age >= 128))
                $fatal(1, "Circular address mismatch at %0d", edges);
            if (clear) addresses[age[6:0]] = 1'b1;
        end
        if (witness && !clear && (age==128 || age==130)) begin
            if ({rv,ra,bv,ba} !== 4'b1110) $fatal(1, "Missing separation at %0d", age);
            $display("Off-controller witness at age %0d RAM %0d bank %0d", age, ra, ba);
            mismatch = mismatch + 1;
        end
        count = count + hit;
        random_hits = random_hits + raw_hit;
        latched = !clear && (latched || hit);
        raw_sticky = !clear && (raw_sticky || raw_hit);
        if (clear) begin
            events = 0; heads = 0; confirmations = 0;
            age = 0; resets = resets + 1;
        end else begin
            events = {events[126:0],trigger};
            heads = {heads[126:0],(word >= 6)};
            confirmations = {confirmations[126:0],(word == 0)};
            age = age + 1;
            if ((age % 128) == 0) wraps = wraps + 1;
        end
        clk = 1; #1;
        if (ww_sticky !== latched || bank_sticky !== latched || rs !== raw_sticky)
            $fatal(1, "Post-edge sticky mismatch at %0d", edges);
        clk = 0; #1; edges = edges + 1;
    end
    endtask
    initial begin
        // Consecutive clears and an off-controller witness.
        step(1,0,3'bxxx); step(1,31,3'bxxx);
        witness = 1;
        step(0,21,6); step(0,1,0); step(0,7,6); step(0,19,0);
        repeat(48) begin
            step(0,11,0); step(0,1,0); step(0,23,0);
        end
        witness = 0;
        // Interrupt at every write address, including around the deadline.
        for (i=0; i<128; i=i+1) begin
            step(1,$random(seed),$random(seed));
            for (j=0; j<128+i; j=j+1) step(0,$random(seed),$random(seed));
        end
        step(1,0,7);
        repeat (2048) step(0,$random(seed),$random(seed));
        if (mismatch != 2 || addresses !== {128{1'b1}} || count < 5 || random_hits < 2)
            $fatal(1, "Insufficient coverage");
        $display("PASS edges=%0d resets=%0d wraps=%0d AXI_hits=%0d raw_hits=%0d", edges,resets,wraps,count,random_hits);
        $finish;
    end
endmodule
