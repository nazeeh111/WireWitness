// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// Compare unmodified RTL with both generated integrations on identical drives.
// u from low bit to high is AWVALID, WVALID, BREADY, WAIT, ACK.
module wide_axi_tb;
    reg clk = 0, rst = 1, hole = 0;
    reg [4:0] u;
    reg [70:0] payload;
    wire [31:0] s_axil_awaddr = payload[70:39];
    wire [2:0] s_axil_awprot = payload[38:36];
    wire [31:0] s_axil_wdata = payload[35:4];
    wire [3:0] s_axil_wstrb = payload[3:0];
    wire [73:0] original, flat, ports;
    wire [2:0] flat_status, port_status;
`define BUS(y) .clk(clk), .rst(rst), .s_axil_awaddr, .s_axil_awprot, .s_axil_wdata, .s_axil_wstrb, \
    .s_axil_awvalid(u[0]), .s_axil_wvalid(u[1]), .s_axil_bready(u[2]), \
    .reg_wr_wait(u[3]), .reg_wr_ack(u[4]), .s_axil_awready(y[0]), .s_axil_wready(y[1]), \
    .s_axil_bvalid(y[2]), .reg_wr_en(y[3]), .s_axil_bresp(y[5:4]), \
    .reg_wr_addr(y[37:6]), .reg_wr_data(y[69:38]), .reg_wr_strb(y[73:70])
`define STATUS(y) .ww_valid(y[2]), .ww_alarm(y[1]), .ww_sticky(y[0])
    axil_reg_if_wr dut(`BUS(original));
    ww_instrumented flattened(`BUS(flat), `STATUS(flat_status));
    ww_attached attached(`BUS(ports), `STATUS(port_status));
`undef BUS
`undef STATUS

    // The holes exist only on the scope. DUT inputs stay binary.
    wire s_axil_awready = original[0], s_axil_wready = original[1];
    wire reg_wr_en = original[3];
    wire missing_en = hole ? 1'bx : reg_wr_en;
    wire [31:0] partial_data = hole ? {1'bz, s_axil_wdata[30:0]} : s_axil_wdata;
    wire [5:0] state = {dut.s_axil_awvalid_reg, dut.s_axil_wvalid_reg,
                         original[2], original[3], dut.timeout_count_reg};
    // Negative control. Wire BVALID to the monitor pin for register enable.
    wire wrong;
    ww_monitor miswired(.clk, .clear(rst), .probe({s_axil_wready, s_axil_awready, original[2]}),
                        .alarm(wrong), .valid(), .sticky());
    integer fd, timer, count, t, age, errors = 0;
    reg address, data, response, active, hit, prior, sticky;
    reg [31:0] addr_q, data_q;
    reg [3:0] strobe_q;

    task tick;
        begin #1; clk = 1; #1; clk = 0; #1; end
    endtask

    task check_outputs;
        begin
            if (original !== {strobe_q, data_q, addr_q, 2'b00,
                    address && data && !response, response, !data, !address})
                $fatal(1, "reference output mismatch at sample %0d", t);
            if (flat !== original || ports !== original || port_status !== flat_status)
                $fatal(1, "integration mismatch at sample %0d", t);
        end
    endtask

    initial begin
        fd = $fopen("drives.txt", "r");
        if (!fd || $fscanf(fd, "%d %d", timer, count) != 2) $fatal(1, "missing drives");
        // Timeout survives reset. Reach the cited image with ordinary clocks.
        u = 0; payload = 0; tick;
        rst = 0; u = 3; tick;
        u = 0; repeat (3-timer) tick;
        rst = 1; u = 8; #1;
        if ($test$plusargs("capture")) begin
            $dumpfile("capture.vcd");
            $dumpvars(0,clk,rst,s_axil_awaddr,s_axil_awprot,s_axil_wdata,s_axil_wstrb,
                      s_axil_awready,s_axil_wready,reg_wr_en,missing_en,partial_data);
        end
        tick;
        if (state !== timer[5:0] || flat_status !== 3'b000 || port_status !== 3'b000)
            $fatal(1, "sampled reset mismatch");
        rst = 0;
        address = 0; data = 0; response = 0; age = 0; prior = 0; sticky = 0;
        addr_q = 0; data_q = 0; strobe_q = 0;
        for (t=0; t<count; t=t+1) begin
            if ($fscanf(fd, "%h %h", u, payload) != 2) $fatal(1, "short stimulus");
            hole = t == count-1;
            #1;
            check_outputs;
            hit = !address && u[0] && !data && u[1] && response && !u[2];
            if (flat_status !== {t!=0, prior, sticky})
                $fatal(1, "alarm timing mismatch at sample %0d", t);
            $display("ROW %0d %h %h %h %h %b %b", t, state, u, payload, original, hit, flat_status);
            if (wrong !== 1'b0 && wrong !== 1'b1) $fatal(1, "uninitialized negative control");
            if (wrong != prior) errors = errors + 1;
            prior = hit; sticky = sticky || flat_status[1];
            // The interface samples even invalid data whenever its slot is empty.
            if (!address) addr_q = s_axil_awaddr;
            if (!data) begin data_q = s_axil_wdata; strobe_q = s_axil_wstrb; end
            active = address && data && !response;
            if (active && (u[4] || age == 3)) begin
                address = 0; data = 0; response = 1; age = 0;
            end else begin
                if (active && !u[3]) age = age + 1;
                address = address || u[0];
                data = data || u[1];
                response = response && !u[2];
            end
            tick;
            check_outputs;
            if (flat_status[0] !== sticky) $fatal(1, "sticky update mismatch at sample %0d", t);
        end
        if ($test$plusargs("capture") && !errors) $fatal(1, "miswiring was not detected");
        $display("MISWIRED %0d", errors);
        $display("PASS %0d", count);
        $finish;
    end
endmodule
