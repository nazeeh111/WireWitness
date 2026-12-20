// Two UARTs share just the clock and reset. Yosys exposes the three
// internal registers on the upstream module before reading this miter.
`default_nettype none
module compare_uart (
    input wire clk, rst,
    input wire rxd_a, ready_a, rxd_b, ready_b,
    input wire [15:0] prescale_a, prescale_b,
    input wire [4:0] bought,
    output wire [26:0] state_a, state_b,
    output wire collision, now_error, late_error, busy_collision
);
    wire line_a, valid_a, busy_a, overrun_a;
    wire line_b, valid_b, busy_b, overrun_b;
    wire [3:0] count_a, count_b;
    wire [18:0] timer_a, timer_b;
    uart_rx a (
        .clk(clk), .rst(rst), .rxd(rxd_a), .prescale(prescale_a), .m_axis_tready(ready_a),
        .rxd_reg(line_a), .bit_cnt(count_a), .prescale_reg(timer_a),
        .m_axis_tvalid(valid_a), .busy(busy_a), .overrun_error(overrun_a)
    );
    uart_rx b (
        .clk(clk), .rst(rst), .rxd(rxd_b), .prescale(prescale_b), .m_axis_tready(ready_b),
        .rxd_reg(line_b), .bit_cnt(count_b), .prescale_reg(timer_b),
        .m_axis_tvalid(valid_b), .busy(busy_b), .overrun_error(overrun_b)
    );
    wire target_a = valid_a && line_a && count_a == 1 && timer_a == 0;
    wire target_b = valid_b && line_b && count_b == 1 && timer_b == 0;
    assign state_a = {overrun_a, busy_a, line_a, valid_a, count_a, timer_a};
    assign state_b = {overrun_b, busy_b, line_b, valid_b, count_b, timer_b};
    wire free_equal = {busy_a, overrun_a} == {busy_b, overrun_b};
    wire [4:0] differences = {
        {count_a, timer_a} != {count_b, timer_b},
        valid_a != valid_b, timer_a != timer_b, count_a != count_b, line_a != line_b
    };
    assign collision = free_equal && !(|(bought & differences)) && (target_a != target_b);

    // The packed order follows pin indices 24 down to 0. The prescale
    // bits in this monitor are ordered lexicographically by net name.
    wire [24:0] probes = {line_a, timer_a[9:1], timer_a[18:10], timer_a[0], valid_a, count_a};
    wire now_valid, now_alarm, late_valid, late_alarm;
    observer_now immediate (.clk(clk), .clear(rst), .probe(probes),
                            .valid(now_valid), .alarm(now_alarm));
    observer_late delayed (.clk(clk), .clear(rst), .probe(overrun_a),
                           .valid(late_valid), .alarm(late_alarm));
    reg previous, hidden;
    always @(posedge clk) begin
        previous <= target_a;
        hidden <= free_equal && target_a != target_b;
    end
    assign now_error = !now_valid || now_alarm != target_a;
    assign late_error = !late_valid || late_alarm != previous || overrun_a != previous;
    // The old free word and the new busy bit can still agree on opposite targets.
    assign busy_collision = hidden && busy_a == busy_b;
endmodule
`default_nettype wire
