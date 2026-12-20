`timescale 1ns / 1ps
// Replay legal binary control histories from a sampled synchronous reset.
// Layout of u, low bit first: AWVALID, WVALID, BREADY, WAIT, ACK.
module control_tb;
    reg clk = 0, rst;
    reg [4:0] u;
    wire ar, wr, bv, en;
    axil_reg_if_wr dut(
        .clk(clk), .rst(rst),
        .s_axil_awaddr(32'd0), .s_axil_awprot(3'd0),
        .s_axil_awvalid(u[0]), .s_axil_awready(ar),
        .s_axil_wdata(32'd0), .s_axil_wstrb(4'hf),
        .s_axil_wvalid(u[1]), .s_axil_wready(wr),
        .s_axil_bvalid(bv), .s_axil_bready(u[2]),
        .reg_wr_wait(u[3]), .reg_wr_ack(u[4]), .reg_wr_en(en)
    );
    wire [5:0] control = {dut.s_axil_awvalid_reg, dut.s_axil_wvalid_reg,
                          bv, en, dut.timeout_count_reg};
    wire [6:0] pins = {ar, u[2:0], bv, en, wr};
    wire queued = ar && u[0] && wr && u[1] && bv && !u[2];

    // Two independent reference detectors. No state of the DUT is read here.
    reg armed, both_ready;
    wire immediate = armed && ar && u[0] && u[1] && !u[2];
    wire delayed = both_ready && !ar && !wr && !en;
    always @(posedge clk) begin
        if (rst) begin
            armed <= 0;
            both_ready <= 0;
        end else begin
            armed <= !ar || (armed && !u[1] && !u[2]);
            both_ready <= ar && wr;
        end
    end

    task tick;
        begin #1 clk = 1; #1 clk = 0; #1; end
    endtask

    // The timer has no explicit reset. Reach all four images without force.
    task prime(input integer timer);
        begin
            rst = 1; u = 0; tick;
            rst = 0; u = 3; tick;
            u = 0; repeat (3 - timer) tick;
            rst = 1; u = 8; tick;
            rst = 0; #1;
            if (control !== timer[5:0]) $fatal(1, "Unexpected reset image");
        end
    endtask

    integer fd, timer, count, d;
    reg [5:0] old_q;
    reg [6:0] old_pins;
    reg old_hit, warm;
    initial begin
        fd = $fopen("controls.txt", "r");
        if (fd == 0) $fatal(1, "Missing controls");
        while ($fscanf(fd, "%d %d", timer, count) == 2) begin
            prime(timer);
            warm = 0;
            repeat (count) begin
                if ($fscanf(fd, "%d", d) != 1) $fatal(1, "Short trace");
                u = d[4:0]; #1;
                if (queued !== immediate || (warm && delayed !== old_hit))
                    $fatal(1, "Reference detector mismatch");
                warm = 1;
                old_q = control; old_pins = pins; old_hit = queued;
                tick;
                if (^{old_q, old_pins, old_hit, control} === 1'bx)
                    $fatal(1, "Unknown control value");
                $display("ROW %0d %0d %0d %0d %0d", old_q, u, old_pins, old_hit, control);
            end
        end
        $display("DONE");
        $finish;
    end
endmodule
