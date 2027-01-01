// SPDX-License-Identifier: Apache-2.0
// Two event sources contending for one recipient.
// As in soc_event_generator, only the granted source is acknowledged.
// The aggregate warning includes an arrival even when the same queue drains.
module dispatch(
    input wire clk, rst_n,
    input wire pulse0, pulse1, ready,
    output wire valid, tag, warning
);
    wire [1:0] request, grant;
    wire ack0 = grant[0] && ready;
    wire ack1 = grant[1] && ready;
    wire err0, err1;

    soc_event_queue q0 (
        .clk_i(clk), .rstn_i(rst_n), .event_i(pulse0),
        .event_ack_i(ack0), .event_o(request[0]), .err_o(err0)
    );
    soc_event_queue q1 (
        .clk_i(clk), .rstn_i(rst_n), .event_i(pulse1),
        .event_ack_i(ack1), .event_o(request[1]), .err_o(err1)
    );
    soc_event_arbiter #(.EVNT_NUM(2)) arb (
        .clk_i(clk), .rstn_i(rst_n), .req_i(request), .grant_o(grant),
        .grant_ack_i(ready), .anyGrant_o(valid)
    );

    assign warning = err0 || err1;
    assign tag = grant[1];
endmodule
