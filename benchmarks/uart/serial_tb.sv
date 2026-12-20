// Drive two 8-N-1 frames, eight rising edges per bit. Count reset edges too.
`timescale 1ns/1ps
`default_nettype none
module uart_trial #(parameter MODE = 0);
    reg clk = 0, rst = 1, rxd = 1, ready;
    wire [7:0] data;
    wire valid, overrun_error, busy, framing;
    uart_rx rx (
        .clk(clk), .rst(rst), .rxd(rxd), .prescale(16'd1),
        .m_axis_tdata(data), .m_axis_tready(ready), .m_axis_tvalid(valid),
        .overrun_error(overrun_error), .busy(busy), .frame_error(framing)
    );
    wire [24:0] probes = {rx.rxd_reg, rx.prescale_reg[9:1], rx.prescale_reg[18:10],
                          rx.prescale_reg[0], valid, rx.bit_cnt};
    wire now_valid, now_alarm, late_valid, late_alarm;
    observer_now immediate (.clk(clk), .clear(rst), .probe(probes),
                            .valid(now_valid), .alarm(now_alarm));
    observer_late delayed (.clk(clk), .clear(rst), .probe(overrun_error),
                           .valid(late_valid), .alarm(late_alarm));
    wire target = valid && rx.rxd_reg && rx.bit_cnt == 1 && rx.prescale_reg == 0;
    integer sample = 0;
    reg previous = 0;
    task tick;
        begin
            // Modes 2 and 3 move a single ready pulse by one edge.
            ready = MODE == 0 || sample >= 166 || (MODE == 2 && sample == 162) ||
                    (MODE == 3 && sample == 161);
            #4;
            if (!rst) begin
                if (framing !== 1'b0 || (^{valid, target}) === 1'bx)
                    $fatal(1, "Unexpected UART state at sample %d", sample);
                if (now_valid !== 1 || now_alarm !== target || late_valid !== (sample > 2) ||
                        late_alarm !== previous || overrun_error !== previous)
                    $fatal(1, "Incorrect detector output at sample %d", sample);
                if (valid && ready) $display("ACCEPT %0d %02h", sample, data);
                if (now_alarm) $display("NOW %0d", sample);
                if (late_alarm) $display("LATE %0d", sample);
                previous = target;
            end
            #1 clk = 1; #5 clk = 0;
            sample = sample + 1;
        end
    endtask
    task send_frame(input [7:0] value);
        integer i;
        begin
            rxd = 0; repeat (8) tick;
            for (i = 0; i < 8; i = i + 1) begin
                rxd = value[i]; repeat (8) tick;
            end
            rxd = 1; repeat (8) tick;
        end
    endtask
    initial begin
        if (MODE == 2) begin
            $dumpfile("uart.vcd");
            $dumpvars(0, clk, rst, rxd, ready, valid, data, busy, overrun_error, framing,
                         now_valid, now_alarm, late_valid, late_alarm);
        end
        repeat (2) tick;
        rst = 0;
        repeat (4) tick;
        send_frame(8'ha5);
        send_frame(8'h3c);
        repeat (4) tick;
        $display("END %0d", sample);
    end
endmodule
`default_nettype wire
