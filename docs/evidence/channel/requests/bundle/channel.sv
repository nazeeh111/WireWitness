// Packed MSB first. Logical widths: x=5, y=3, code=2, events=3.
// A zero-width port has one dummy bit. Only the listed Boolean rows are specified.
module ww_sender(
    input wire [4:0] x,
    output wire [1:0] code
);
    wire g0 = x[1] ? 1'b0 : ~x[0];
    wire g1 = x[2] ? 1'b0 : g0;
    wire g2 = x[1] ? x[0] : 1'b0;
    wire g3 = x[2] ? g2 : 1'b0;
    wire g4 = x[3] ? g3 : g1;
    wire g5 = x[4] ? g4 : 1'b0;
    assign code[0] = g5;
    wire g6 = x[1] ? 1'b1 : x[0];
    wire g7 = x[2] ? 1'b1 : g6;
    wire g8 = x[3] ? 1'b1 : g7;
    wire g9 = x[4] ? g8 : 1'b0;
    assign code[1] = g9;
endmodule

module ww_receiver(
    input wire [1:0] code,
    input wire [2:0] y,
    output wire [2:0] events
);
    wire g0 = y[1] ? 1'b0 : y[0];
    wire g1 = y[2] ? g0 : 1'b0;
    wire g2 = code[0] ? 1'b0 : g1;
    wire g3 = code[1] ? g2 : 1'b0;
    assign events[0] = g3;
    wire g4 = y[1] ? 1'b0 : ~y[0];
    wire g5 = y[2] ? g4 : 1'b0;
    wire g6 = code[1] ? g5 : 1'b0;
    assign events[1] = g6;
    wire g7 = code[0] ? g5 : 1'b0;
    wire g8 = code[1] ? 1'b0 : g7;
    assign events[2] = g8;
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
