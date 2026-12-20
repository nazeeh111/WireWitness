// Compare the source attachment against its external behavior, with all
// present inputs and all register values at the first sample unconstrained.
`default_nettype none
module skid_miter (
    input wire i_clk, i_reset, i_ready, i_valid,
    input wire [31:0] i_data,
    output wire arbitrary_error, first_error, later_error
);
    wire o_ready, o_valid, valid, alarm, sticky;
    ww_attached observed (
        .i_clk(i_clk), .i_reset(i_reset), .i_valid(i_valid), .i_data(i_data),
        .i_ready(i_ready), .o_ready(o_ready), .o_valid(o_valid),
        .ww_valid(valid), .ww_alarm(alarm), .ww_sticky(sticky)
    );
    wire hit = !o_ready && o_valid && !i_ready;
    assign arbitrary_error = hit != (!o_ready && !i_ready);
    assign first_error = hit || valid || alarm || sticky;
    assign later_error = !valid || (alarm != hit);
endmodule
`default_nettype wire
