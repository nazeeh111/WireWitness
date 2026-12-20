// Packed MSB first. Logical widths: x=5, y=3, code=2, events=3.
// A zero-width port has one dummy bit. Only the listed Boolean rows are specified.
module ww_sender(
    input wire [4:0] x,
    output wire [1:0] code
);
    wire g0;
    ww_sender_predicate_0 pred0(.x({x[3], x[2], x[1], x[0]}),.y(g0));
    // LUT 1 · 4'b1000
    wire g1 = (g0 ? x[4] : 1'b0);
    // LUT 2 · 8'b10001100
    wire g2 = (g0 ? (x[4] ? x[3] : 1'b0) : x[4]);
    assign code[0] = g1;
    assign code[1] = g2;
endmodule

(* keep_hierarchy *) module ww_sender_predicate_0(input wire [3:0] x, output wire y);
    // LUT 0 · 16'b1000000000000001
    assign y = (x[3] ? (x[2] ? (x[1] ? x[0] : 1'b0) : 1'b0) : (x[2] ? 1'b0 : (x[1] ? 1'b0 : ~x[0])));
endmodule

module ww_receiver(
    input wire [1:0] code,
    input wire [2:0] y,
    output wire [2:0] events
);
    wire g0;
    ww_receiver_predicate_0 pred0(.x({y[2], y[1]}),.y(g0));
    // LUT 1 · 16'b0010000000000000
    wire g1 = (g0 ? (code[1] ? (code[0] ? 1'b0 : y[0]) : 1'b0) : 1'b0);
    // LUT 2 · 8'b01000000
    wire g2 = (g0 ? (code[1] ? ~y[0] : 1'b0) : 1'b0);
    // LUT 3 · 16'b0000010000000000
    wire g3 = (g0 ? (code[1] ? 1'b0 : (code[0] ? ~y[0] : 1'b0)) : 1'b0);
    assign events[0] = g1;
    assign events[1] = g2;
    assign events[2] = g3;
endmodule

(* keep_hierarchy *) module ww_receiver_predicate_0(input wire [1:0] x, output wire y);
    // LUT 0 · 4'b0100
    assign y = (x[1] ? ~x[0] : 1'b0);
endmodule

module ww_channel(
    input wire [4:0] x,
    input wire [2:0] y,
    output wire [1:0] code,
    output wire [2:0] events
);
    ww_sender tx(.x(x), .code(code));
    ww_receiver rx(.code(code), .y(y), .events(events));
endmodule
