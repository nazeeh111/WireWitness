`timescale 1ns/1ps
module readback_tb;
    reg clk = 0, rst = 1, put = 0, take = 0;
    reg [7:0] payload = 0;
    reg [15:0] tag = 0;
    reg cyc = 0, stb = 0, addr = 0;
    wire [31:0] rdata;
    wire [7:0] data;
    wire wb_ack, stall, irq, ack, full, valid, alarm, sticky;
    integer i;
    integer interrupts = 0;
    integer triggers = 0;
    reg [15:0] last_tag;
    mailbox_capture dut (
        .clk(clk), .rst(rst), .put(put), .take(take), .payload(payload), .tag(tag),
        .wb_cyc(cyc), .wb_stb(stb), .wb_addr(addr), .wb_we(1'b0),
        .wb_wdata(32'b0), .wb_sel(4'hf), .wb_rdata(rdata), .wb_ack(wb_ack),
        .wb_stall(stall), .irq(irq), .data(data), .ack(ack), .full(full),
        .valid(valid), .alarm(alarm), .sticky(sticky)
    );

    // One request beat followed by its response. Hold CYC throughout.
    task automatic tick;
        begin
            #4;
            if (!rst && tag >= 10 && alarm !== (tag == 42))
                $fatal(1,"wrong trigger at sample %d",tag);
            if (irq) interrupts = interrupts+1;
            #1 clk = 1; #5 clk = 0;
        end
    endtask
    task automatic read_word(input reg address);
        begin
            cyc = 1; stb = 1; addr = address;
            if (stall !== 0) $fatal(1,"unexpected bus stall");
            tick();
            stb = 0;
            tick();
            if (!wb_ack) $fatal(1,"no Wishbone acknowledgement");
            cyc = 0;
        end
    endtask

    initial begin
        repeat (3) tick();
        rst = 0;
        // Sample 40 fills the slot. Sample 41 attempts to overwrite it.
        // At 42 the absence of acknowledgement distinguishes the failure.
        for (i=0; i<60; i=i+1) begin
            tag = i;
            put = (i==40 || i==41);
            payload = i;
            tick();
        end
        if (interrupts!=1 || !sticky || data!==8'd40 || !full)
            $fatal(1,"bad captured state or interrupt count");
        read_word(0);
        if (rdata[31:28] !== 4'b0111) $fatal(1,"scope did not stop %h",rdata);
        for (i=0; i<32; i=i+1) begin
            read_word(1);
            if (^rdata === 1'bx) $fatal(1,"unknown sample");
            if (i && rdata[31:16] != last_tag + 1'b1) $fatal(1,"discontinuous samples");
            last_tag = rdata[31:16];
            if (rdata[14]) begin
                triggers = triggers + 1;
                if (last_tag!=42 || rdata[12] || !rdata[13])
                    $fatal(1,"wrong word triggered the scope");
            end
            $display("CAPTURE %08x",rdata);
        end
        if (triggers!=1) $fatal(1,"wrong number of recorded triggers");
        $display("WIREWITNESS SCOPE PASS");
        $finish;
    end
endmodule
