`default_nettype none
// The proof script exposes the original enum as an additional output of
// the flattened DUT. No register is forced or replaced.
module line_relation (
    input wire clk, rst, req, oe,
    output reg [2:0] phase,
    output wire related, visible, busy, done
);
    wire [31:0] rtl_state;
    wire [3:0] x;
    wire drawing;
    line_source dut (
        .clk(clk), .rst(rst), .req(req), .oe(oe),
        .busy(busy), .done(done), .drawing(drawing), .x(x), .rtl_state(rtl_state)
    );

    // 0 idle, 1..4 holding the next coordinate, 5 completion.
    wire active = phase >= 1 && phase <= 4;
    wire [3:0] position = phase - 4'd1;
    always @(posedge clk)
        if (rst)
            phase <= 0;
        else if (active)
            phase <= phase + oe;
        else
            phase <= req ? 1 : 0;

    // x can be unknown after reset. While paused it must already hold
    // the right value, since the next input may enable drawing.
    assign related = phase <= 5 && rtl_state == {31'd0, active}
        && busy == active && done == (phase == 5)
        && (!active || x == position) && (!done || x == 4'd3);
    assign visible = drawing == (active && oe) && (!drawing || x == position);
endmodule
