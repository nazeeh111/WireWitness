module ww_raw(
    input wire [4:0] raw,
    input wire [2:0] y,
    output wire [2:0] events
);
    wire g0;
    ww_raw_predicate_0 pred0(.x({raw[4], y[2], y[1]}),.y(g0));
    wire g1;
    ww_raw_predicate_1 pred1(.x({raw[3], raw[2], raw[1], raw[0]}),.y(g1));
    // LUT 2 · 8'b00001000
    wire g2 = (g1 ? 1'b0 : (g0 ? y[0] : 1'b0));
    // LUT 3 · 16'b0100000001010000
    wire g3 = (g1 ? (g0 ? (raw[3] ? ~y[0] : 1'b0) : 1'b0) : (g0 ? ~y[0] : 1'b0));
    // LUT 4 · 16'b0001000000000000
    wire g4 = (g1 ? (g0 ? (raw[3] ? 1'b0 : ~y[0]) : 1'b0) : 1'b0);
    assign events[0] = g2;
    assign events[1] = g3;
    assign events[2] = g4;
endmodule

(* keep_hierarchy *) module ww_raw_predicate_0(input wire [2:0] x, output wire y);
    // LUT 0 · 8'b01000000
    assign y = (x[2] ? (x[1] ? ~x[0] : 1'b0) : 1'b0);
endmodule

(* keep_hierarchy *) module ww_raw_predicate_1(input wire [3:0] x, output wire y);
    // LUT 1 · 16'b1000000000000001
    assign y = (x[3] ? (x[2] ? (x[1] ? x[0] : 1'b0) : 1'b0) : (x[2] ? 1'b0 : (x[1] ? 1'b0 : ~x[0])));
endmodule
