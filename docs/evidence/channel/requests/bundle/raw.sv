module ww_raw(
    input wire [4:0] raw,
    input wire [2:0] y,
    output wire [2:0] events
);
    wire g0 = y[1] ? 1'b0 : y[0];
    wire g1 = y[2] ? g0 : 1'b0;
    wire g2 = raw[0] ? g1 : 1'b0;
    wire g3 = raw[1] ? g1 : g2;
    wire g4 = raw[2] ? g1 : g3;
    wire g5 = raw[0] ? 1'b0 : g1;
    wire g6 = raw[1] ? g5 : g1;
    wire g7 = raw[2] ? g6 : g1;
    wire g8 = raw[3] ? g7 : g4;
    wire g9 = raw[4] ? g8 : 1'b0;
    assign events[0] = g9;
    wire g10 = y[1] ? 1'b0 : ~y[0];
    wire g11 = y[2] ? g10 : 1'b0;
    wire g12 = raw[0] ? g11 : 1'b0;
    wire g13 = raw[1] ? g11 : g12;
    wire g14 = raw[2] ? g11 : g13;
    wire g15 = raw[3] ? g11 : g14;
    wire g16 = raw[4] ? g15 : 1'b0;
    assign events[1] = g16;
    wire g17 = raw[0] ? 1'b0 : g11;
    wire g18 = raw[1] ? 1'b0 : g17;
    wire g19 = raw[2] ? 1'b0 : g18;
    wire g20 = raw[3] ? 1'b0 : g19;
    wire g21 = raw[4] ? g20 : 1'b0;
    assign events[2] = g21;
endmodule
