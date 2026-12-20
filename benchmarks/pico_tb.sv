// Run the same program twice in lockstep. Only the reference drives memory.
`timescale 1ns/1ps
`default_nettype none

module cpu_tb;
    reg clk = 0, resetn = 0;
    always #5 clk = !clk;
    wire trap, mem_valid, mem_instr, got_trap, got_valid, got_instr;
    wire [31:0] mem_addr, mem_wdata, got_addr, got_wdata;
    wire [3:0] mem_wstrb, got_wstrb;
    wire valid, alarm, sticky;
    reg [31:0] mem_rdata, scratch;
    integer cycle = 0, phase = 0, waits = 0;
    reg seen = 0;
    wire mem_ready = mem_valid && (mem_instr || mem_addr == 32'h80000004 || waits == 3);
    // The second data transfer is the only high-address store with wait states.
    wire expected = phase == 1 && mem_valid && !mem_instr && !mem_ready;

    pico_reference reference (
        .clk(clk), .resetn(resetn), .mem_ready(mem_ready), .mem_rdata(mem_rdata),
        .trap(trap), .mem_valid(mem_valid), .mem_instr(mem_instr),
        .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb)
    );
    pico_observed observed (
        .clk(clk), .resetn(resetn), .mem_ready(mem_ready), .mem_rdata(mem_rdata),
        .trap(got_trap), .mem_valid(got_valid), .mem_instr(got_instr),
        .mem_addr(got_addr), .mem_wdata(got_wdata), .mem_wstrb(got_wstrb),
        .valid(valid), .alarm(alarm), .sticky(sticky)
    );

    // Six RV32I instructions. The final store writes the value read back
    // from scratch, so a bad write or a bad load fails the test.
    always @* begin
        case (mem_addr)
            32'h00: mem_rdata = 32'h800000b7; // lui  x1, 0x80000
            32'h04: mem_rdata = 32'h02a00113; // addi x2, x0, 42
            32'h08: mem_rdata = 32'h10202023; // sw   x2, 256(x0)
            32'h0c: mem_rdata = 32'h0020a023; // sw   x2, 0(x1)
            32'h10: mem_rdata = 32'h0000a183; // lw   x3, 0(x1)
            32'h14: mem_rdata = 32'h0030a223; // sw   x3, 4(x1)
            32'h80000000: mem_rdata = scratch;
            default: mem_rdata = 32'h0000006f; // jal x0, 0
        endcase
    end

    initial begin
        $dumpfile("bus.vcd");
        $dumpvars(0, clk, resetn, trap, mem_valid, mem_ready, mem_instr, mem_addr,
                     mem_wstrb, mem_wdata, mem_rdata, valid, alarm, sticky);
        repeat (2) @(negedge clk);
        resetn = 1;
    end

    always @(posedge clk) begin
        cycle <= cycle + 1;
        if (cycle > 120) $fatal(1, "Load/store program timed out");
        if (resetn) begin
            if ({trap, mem_valid, mem_instr, mem_addr, mem_wdata, mem_wstrb} !==
                {got_trap, got_valid, got_instr, got_addr, got_wdata, got_wstrb})
                $fatal(1, "Public outputs diverged at cycle %d", cycle);
            if (trap !== 1'b0 || (^mem_valid) === 1'bx)
                $fatal(1, "Invalid CPU state at cycle %d", cycle);
            if (mem_valid && (^{mem_instr, mem_ready, mem_addr, mem_wstrb}) === 1'bx)
                $fatal(1, "Unknown active request at cycle %d", cycle);
            if (valid !== 1'b1 || alarm !== expected || sticky !== seen)
                $fatal(1, "Wrong trigger at cycle %d", cycle);
            if (expected) seen <= 1;
            if (waits != 0 && (!mem_valid || mem_instr))
                $fatal(1, "Lost data transfer at cycle %d", cycle);
            if (mem_valid && !mem_instr) begin
                if (phase != 2 && {mem_wstrb, mem_wdata} !== {4'hf, 32'd42})
                    $fatal(1, "Wrong stored value");
                case (phase)
                    0: if (mem_addr != 32'h100) $fatal(1, "Expected low store");
                    1: if (mem_addr != 32'h80000000) $fatal(1, "Expected high store");
                    2: if (mem_addr != 32'h80000000 || mem_wstrb != 0) $fatal(1, "Expected load");
                    3: if (mem_addr != 32'h80000004) $fatal(1, "Expected immediate store");
                endcase
                $display("TRANSFER %0d %0d %b %b", phase, cycle, mem_ready, alarm);
                if (!mem_ready)
                    waits <= waits + 1;
                else begin
                    if (waits != (phase == 3 ? 0 : 3)) $fatal(1, "Wrong stall length");
                    if (phase == 1) scratch <= mem_wdata;
                    if (phase == 3) begin
                        if (!seen) $fatal(1, "Missed every target stall");
                        $display("WIREWITNESS CPU PASS");
                        #1 $finish;
                    end
                    waits <= 0;
                    phase <= phase + 1;
                end
            end
        end
    end
endmodule

`default_nettype wire
