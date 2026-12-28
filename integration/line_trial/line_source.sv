// Project F line drawing, signed horizontal coordinates 0 through 3.
`default_nettype none
`timescale 1ns/1ps
module line_source (
    input wire clk, rst, req, oe,
    output wire signed [3:0] x,
    output wire drawing, busy, done
);
    draw_line_1d #(.CORDW(4)) line (
        .clk(clk), .rst(rst), .start(req), .oe(oe),
        .x0(4'sd0), .x1(4'sd3), .x(x), .drawing(drawing),
        .busy(busy), .done(done)
    );
endmodule
