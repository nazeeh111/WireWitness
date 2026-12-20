module ww_raw(
    input wire [2:0] raw,
    input wire [1:0] y,
    output wire [1:0] events
);
    wire g0 = y[1] ? 1'b0 : y[0];
    wire g1 = raw[0] ? g0 : 1'b0;
    assign events[0] = g1;
    wire g2 = y[1] ? ~y[0] : 1'b0;
    wire g3 = raw[1] ? g2 : 1'b0;
    wire g4 = raw[2] ? g3 : 1'b0;
    assign events[1] = g4;
endmodule
