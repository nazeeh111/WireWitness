`timescale 1ns/1ps

// Only this probe scope is recorded. Missing data never drives the original DUT.
module axis_scope(input wire clk, rst, s_axis_tvalid, s_axis_tready,
                  input wire m_axis_tvalid, m_axis_tready);
endmodule

module axis_bench;
    reg clk = 0, rst = 1, s = 0, d = 0;
    wire r, v;
    axis_register #(.DATA_WIDTH(32), .REG_TYPE(2)) dut (
        .clk(clk), .rst(rst), .s_axis_tvalid(s), .s_axis_tready(r),
        .s_axis_tdata(32'd0), .s_axis_tkeep(4'hf), .s_axis_tlast(1'b0),
        .s_axis_tid(8'd0), .s_axis_tdest(8'd0), .s_axis_tuser(1'b0),
        .m_axis_tvalid(v), .m_axis_tready(d)
    );
    wire inserted = dut.genblk1.store_axis_input_to_temp && s;
    wire [3:0] pins = {s, r, v, d};

    reg [31:0] hide = 0, invert = 0;
    reg [3:0] masked = 0, flipped = 0;
    reg odd = 0;
    wire [3:0] visible;
    for (genvar b = 0; b < 4; b = b + 1) begin : scope_mask
        assign visible[b] = masked[b] ? (odd ? 1'bz : 1'bx) : pins[b] ^ flipped[b];
    end
    axis_scope probe(clk, rst, visible[3], visible[2], visible[1], visible[0]);

    task automatic run_path(input reg [15:0] sd);
        integer i;
        reg [31:0] readings;
        reg [7:0] events;
        begin
            rst = 1;
            {s, d} = 0;
            masked = 0;
            flipped = 0;
            odd = 0;
            #1 clk = 1;
            #1 clk = 0;
            #1 rst = 0;
            for (i = 0; i < 8; i = i + 1) begin
                {s, d} = sd[15-2*i -: 2];
                masked = hide[31-4*i -: 4];
                flipped = invert[31-4*i -: 4];
                odd = i[0];
                #1;
                if ((^pins === 1'bx) || (inserted !== (s && r && v && !d)))
                    $fatal(1, "Unknown control or incorrect spill at SD=%h index=%0d", sd, i);
                readings[31-4*i -: 4] = pins;
                events[7-i] = inserted;
                clk = 1;
                #1 clk = 0;
                #1;
            end
            $display("PATH %04x %08x %02x", sd, readings, events);
        end
    endtask

    integer j;
    reg [15:0] stimulus;
    initial begin
        if ($test$plusargs("sweep")) begin
            for (j = 0; j < 65536; j = j + 1)
                run_path(j[15:0]);
        end else begin
            if (!$value$plusargs("sd=%h", stimulus) || !$value$plusargs("hide=%h", hide)
                    || !$value$plusargs("invert=%h", invert))
                $fatal(1, "Supply SD, hide and invert words");
            $dumpfile("capture.vcd");
            $dumpvars(1, probe);
            run_path(stimulus);
        end
        $finish;
    end
endmodule
