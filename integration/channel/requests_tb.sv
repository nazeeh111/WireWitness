// Exhaust the port contract first. Then drive the same observer from an unmodified CPU.
`timescale 1ns/1ps
`default_nettype none
module channel_tb;
    reg clk = 0, resetn = 0, sweep = 1;
    reg [7:0] pins;
    wire trap, mem_valid, mem_instr;
    wire [31:0] mem_addr, mem_wdata;
    wire [3:0] mem_wstrb;
    reg [31:0] mem_rdata, scratch;
    reg waiting = 0;
    wire mem_ready = mem_valid && (mem_instr || waiting);
    pico_reference dut (
        .clk(clk), .resetn(resetn), .trap(trap),
        .mem_valid(mem_valid), .mem_instr(mem_instr), .mem_ready(mem_ready),
        .mem_addr(mem_addr), .mem_wstrb(mem_wstrb),
        .mem_wdata(mem_wdata), .mem_rdata(mem_rdata)
    );

    wire [4:0] x = sweep ? pins[7:3] : {mem_addr[31], mem_wstrb};
    wire [2:0] y = sweep ? pins[2:0] : {mem_valid, mem_instr, mem_ready};
    wire write, partial;
    requests cut (
        .clk(clk), .resetn(sweep || resetn), .high(x[4]), .mem_wstrb(x[3:0]),
        .mem_valid(y[2]), .mem_instr(y[1]), .mem_ready(y[0]),
        .write(write), .partial(partial)
    );
    wire active = y[2] && !y[1];
    wire [2:0] expected = {active && !y[0] && x[4] && !write,
                           active && !y[0] && x[4] && write,
                           active &&  y[0] && x[4] && partial};
    // Local code for low, high read, high partial write, high full write.
    wire [1:0] flag = !x[4] ? 2'd0 : x[3:0]==0 ? 2'd1 : x[3:0]==15 ? 2'd3 : 2'd2;
    wire [2:0] hand = {active && !y[0] && flag==1, active && !y[0] && flag[1],
                       active && y[0] && flag==2};
    wire [1:0] code;
    wire [2:0] events, raw_events;
    reg wrong_region;
    wire high = !sweep && wrong_region ? 1'b0 : x[4];
    ww_channel channel(.x({high,x[3:0]}), .y(y), .code(code), .events(events));
    ww_raw baseline(.raw(x), .y(y), .events(raw_events));

    // The byte values come from the first load. The last store exposes the second load.
    always @* begin
        case (mem_addr)
            0:  mem_rdata = 32'h800000b7; // lui  x1, 0x80000
            4:  mem_rdata = 32'h02a00113; // addi x2, x0, 42
            8:  mem_rdata = 32'h10202023; // sw   x2, 256(x0)
            12: mem_rdata = 32'h0020a023; // sw   x2, 0(x1)
            16: mem_rdata = 32'h0000a183; // lw   x3, 0(x1)
            20: mem_rdata = 32'h00308023; // sb   x3, 0(x1)
            24: mem_rdata = 32'h003080a3; // sb   x3, 1(x1)
            28: mem_rdata = 32'h00308123; // sb   x3, 2(x1)
            32: mem_rdata = 32'h003081a3; // sb   x3, 3(x1)
            36: mem_rdata = 32'h0000a203; // lw   x4, 0(x1)
            40: mem_rdata = 32'h0040a223; // sw   x4, 4(x1)
            32'h80000000: mem_rdata = scratch;
            default: mem_rdata = 32'h0000006f;
        endcase
    end

    integer i, phase = 0, cycle = 0, lane;
    initial begin
        wrong_region = $test$plusargs("wrong_region");
        for (i=0; i<256; i=i+1) begin
            pins = i[7:0];
            #1;
            if ((^{code,expected}) === 1'bx || events !== expected ||
                raw_events !== expected || hand !== expected)
                $fatal(1, "Interface mismatch x=%b y=%b", x, y);
            $display("ROW %0d %0d %0d %0d", x, y, expected, code);
        end
        sweep = 0;
        repeat (2) begin #5 clk = 1; #5 clk = 0; end
        resetn = 1;
        forever begin #5 clk = 1; #5 clk = 0; end
    end

    always @(posedge clk) begin
        cycle <= cycle + 1;
        if (cycle > 120) $fatal(1, "CPU timeout");
        if (resetn) begin
            if (trap !== 0 || mem_valid === 1'bx || (^expected) === 1'bx ||
                raw_events !== expected || hand !== expected)
                $fatal(1, "Reference mismatch at cycle %0d x=%b y=%b expected=%b raw=%b hand=%b",
                    cycle, x, y, expected, raw_events, hand);
            if (events !== expected) $fatal(1, "Encoded mismatch at CPU phase %0d", phase);
            if (waiting && active !== 1) $fatal(1, "Dropped data request");
            if (active) begin
                if ((^{mem_addr,mem_wstrb,code}) === 1'bx) $fatal(1, "Unknown request");
                $display("CPU %0d %0d %0d %0d %0d", cycle, x, y, expected, code);
                if (mem_addr !== (phase==0 ? 32'h100 : phase==8 ? 32'h80000004 : 32'h80000000))
                    $fatal(1, "Wrong address");
                case (phase)
                    0,1: if ({mem_wstrb,mem_wdata} !== {4'hf,32'd42}) $fatal(1,"Wrong store");
                    2,7: if (mem_wstrb !== 0) $fatal(1,"Expected a load");
                    8: if ({mem_wstrb,mem_wdata} !== {4'hf,32'h2a2a2a2a}) $fatal(1,"Bad readback");
                    default: if (mem_wstrb !== (4'b1 << (phase-3)) ||
                                 mem_wdata[8*(phase-3)+:8] !== 8'd42) $fatal(1,"Bad byte");
                endcase
                waiting <= !waiting;
                if (mem_ready) begin
                    if (mem_addr==32'h80000000)
                        for (lane=0; lane<4; lane=lane+1)
                            if (mem_wstrb[lane]) scratch[lane*8+:8] <= mem_wdata[lane*8+:8];
                    phase <= phase + 1;
                    if (phase==8) begin
                        $display("CHANNEL PASS");
                        #1 $finish;
                    end
                end
            end
        end
    end
endmodule
`default_nettype wire
