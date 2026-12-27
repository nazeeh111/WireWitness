// This reference instantiates the original RTL directly. The control
// domain and the Icarus comparison have no dependency on the compiler.
`timescale 1ns/1ps
module width_reference #(parameter IB=8, OB=16) (
    input wire clk, rst, s_valid, s_last, m_ready,
    input wire [IB-1:0] s_data,
    output wire s_ready, m_valid, m_last, possible,
    output wire [OB-1:0] m_data,
    output wire [OB/8-1:0] m_keep
);
    axis_adapter #(
        .S_DATA_WIDTH(IB), .M_DATA_WIDTH(OB), .S_KEEP_ENABLE(1), .M_KEEP_ENABLE(1),
        .ID_ENABLE(0), .DEST_ENABLE(0), .USER_ENABLE(0)
    ) original (
        .clk(clk), .rst(rst), .s_axis_tvalid(s_valid), .s_axis_tready(s_ready),
        .s_axis_tdata(s_data), .s_axis_tlast(s_last), .s_axis_tkeep({(IB/8){1'b1}}),
        .s_axis_tid(8'd0), .s_axis_tdest(8'd0), .s_axis_tuser(1'b0),
        .m_axis_tvalid(m_valid), .m_axis_tready(m_ready), .m_axis_tlast(m_last),
        .m_axis_tdata(m_data), .m_axis_tkeep(m_keep)
    );

    // The equal-width path is a bypass. In either conversion direction
    // a busy input buffer requires a valid output. Check this by SAT.
    assign possible = IB == OB ? (s_valid == m_valid && s_ready == m_ready) : s_ready || m_valid;
endmodule

`ifndef WW_DOMAIN
module width_test #(parameter IB=8, OB=16);
    reg clk=0, rst, s_valid, s_last, m_ready;
    reg [IB-1:0] s_data;
    wire s_ready, m_valid, m_last, possible;
    wire [OB-1:0] m_data;
    wire [OB/8-1:0] m_keep;
    width_reference #(.IB(IB), .OB(OB)) golden (.*);

    wire ready, valid, last, first, held, saved_last, ww_valid, ww_alarm, ww_sticky;
    wire [OB-1:0] data;
    wire [OB/8-1:0] keep;
    ww_instrumented installed (
        .clk(clk), .rst(rst), .s_data(s_data), .s_valid(s_valid), .s_last(s_last),
        .m_ready(m_ready), .s_ready(ready), .m_valid(valid), .m_last(last),
        .m_data(data), .m_keep(keep), .first(first), .held(held), .saved_last(saved_last),
        .ww_valid(ww_valid), .ww_alarm(ww_alarm), .ww_sticky(ww_sticky)
    );
    wire [3:0] pins = {s_valid, s_ready, m_valid, m_ready};
    reg after_reset, stalled, stalled_last, sticky;
    reg [IB-1:0] stalled_data;
    reg [15:0] seen=0;
    integer inputs=0, outputs=0, holds=0, hits=0;
    integer invert;
    // A negative control flips bit zero of each accepted output at the comparator.
    wire [OB-1:0] observed = data ^ {{(OB-1){1'b0}}, invert[0] && m_valid && m_ready};

    task automatic tick(input integer phase);
        reg [3:0] word;
        reg alarm;
        begin
            #4;
            word = pins;
            alarm = !rst && s_valid && s_ready && m_valid && !m_ready;
            if (!rst) begin
                if (after_reset && s_valid) $fatal(1, "source valid after reset");
                if (stalled && (!s_valid || s_last !== stalled_last || s_data !== stalled_data))
                    $fatal(1, "unstable source");
                if (possible !== 1 || ^pins === 1'bx || installed.ww_taps !== pins)
                    $fatal(1, "unknown or changed probes");
                if ({s_ready,m_valid,m_last,m_keep} !== {ready,valid,last,keep})
                    $fatal(1, "changed stream controls");
                if (m_data !== observed) $fatal(1, "changed stream data");
                if (m_valid && ^{m_last,m_keep,m_data} === 1'bx)
                    $fatal(1, "unknown valid output");
                if (phase == 1) seen[word] = 1'b1;
                if (phase == 2) begin
                    inputs = inputs + (s_valid && s_ready);
                    outputs = outputs + (m_valid && m_ready);
                    holds = holds + (s_valid && !s_ready);
                    hits = hits + alarm;
                end
            end
            if (ww_valid !== !rst || ww_alarm !== alarm) $fatal(1, "changed alarm");
            sticky = !rst && (sticky || alarm);
            after_reset = rst;
            stalled = !rst && s_valid && !s_ready;
            stalled_last = stalled && s_last;
            stalled_data = s_data;
            #1 clk = 1; #1;
            if ({first,held,saved_last} !== {after_reset,stalled,stalled_last})
                $fatal(1, "changed source bookkeeping");
            if (ww_sticky !== sticky) $fatal(1, "changed sticky");
            if (phase == 0) $display("EDGE %0d %0b %0b", rst ? 16 : word, alarm, sticky);
            #4 clk = 0;
        end
    endtask

    // Xorshift32. Advance three times per edge, including resets and stalls.
    reg [31:0] rng;
    task advance;
        begin
            rng = rng ^ (rng << 13);
            rng = rng ^ (rng >> 17);
            rng = rng ^ (rng << 5);
        end
    endtask
    integer file, n, count, extra, cycles, i;
    reg [63:0] payload;
    initial begin
        invert = $test$plusargs("invert");
        file = $fopen("commands.txt", "r");
        n = $fscanf(file, "%d %d %d %h", count, extra, cycles, rng);
        if (n != 4) $fatal(1, "missing stimulus");
        for (i=0; i<count+extra; i=i+1) begin
            n = $fscanf(file, "%b %b %b %b", rst, s_valid, s_last, m_ready);
            if (n != 4) $fatal(1, "short stimulus");
            s_data = 0;
            tick(i < count ? 0 : 1);
        end
        $fclose(file);
        for (i=0; i<cycles; i=i+1) begin
            advance();
            rst = i % 509 == 0;
            m_ready = rng[0];
            s_valid = !rst && !after_reset && (stalled || |rng[2:1]);
            s_last = stalled ? stalled_last : rng[3];
            advance(); payload[31:0] = rng;
            advance(); payload[63:32] = rng;
            s_data = stalled ? stalled_data : payload[IB-1:0];
            tick(2);
        end
        $display("CHECK %0d %0d %0d %0d %0d", seen, inputs, outputs, holds, hits);
    end
endmodule
`endif
