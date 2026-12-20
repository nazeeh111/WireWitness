// Packed MSB first. Logical widths: x=3, y=2, code=1, events=2.
// A zero-width port has one dummy bit. Only the listed Boolean rows are specified.
module ww_sender(
    input wire [2:0] x,
    output wire [0:0] code
);
    wire g0 = x[1] ? x[0] : 1'b0;
    wire g1 = x[2] ? x[1] : g0;
    assign code[0] = g1;
endmodule

module ww_receiver(
    input wire [0:0] code,
    input wire [1:0] y,
    output wire [1:0] events
);
    wire g0 = y[1] ? 1'b0 : y[0];
    wire g1 = code[0] ? g0 : 1'b0;
    assign events[0] = g1;
    wire g2 = y[1] ? ~y[0] : 1'b0;
    wire g3 = code[0] ? g2 : 1'b0;
    assign events[1] = g3;
endmodule

module ww_channel(
    input wire [2:0] x,
    input wire [1:0] y,
    output wire [0:0] code,
    output wire [1:0] events
);
    ww_sender tx(.x(x), .code(code));
    ww_receiver rx(.code(code), .y(y), .events(events));
endmodule
