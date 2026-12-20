`timescale 1ns/1ps
`default_nettype none
`ifndef MAPPED
// Both sides launch the same sample. Only msg may cross from sender to receiver.
module registered (
    input wire clk,
    input wire [`NX-1:0] x_in,
    input wire [`NY-1:0] y_in,
    output reg [`NE-1:0] events
);
    (* keep *) reg [`NX-1:0] x;
    (* keep *) reg [`NY-1:0] y;
    (* keep *) wire [`NW-1:0] msg;
    wire [`NE-1:0] e;
    always @(posedge clk) begin
        x <= x_in;
        y <= y_in;
        events <= e;
    end

`ifdef RAW
    // All three saved raw subsets are prefixes in MSB-first order.
    assign msg = x[`NX-1 -: `NW];
`ifdef DIRECT
    direct_rx rx(msg, y, e);
`else
    ww_raw rx(.raw(msg), .y(y), .events(e));
`endif
`elsif HAND
    hand_tx tx(x, msg);
    hand_rx rx(msg, y, e);
`else
    ww_sender tx(.x(x), .code(msg));
    ww_receiver rx(.code(msg), .y(y), .events(e));
`endif
endmodule

`ifdef HAND
module hand_tx(input wire [`NX-1:0] x, output wire [`NW-1:0] code);
`ifdef REQUESTS
    // All zero and all one are uniform. In that case bit 0 distinguishes them.
    wire same;
    uniform_bytes shared(x[3:0], same);
    assign code = {x[4] && (!same || x[0]), x[4] && same};
`elsif ANY
    assign code = {x[2] && x[1], x[0]};
`else
    assign code = x[0] || (x[2] && x[1]);
`endif
endmodule

module hand_rx(input wire [`NW-1:0] code, input wire [`NY-1:0] y, output wire [`NE-1:0] e);
`ifdef REQUESTS
    (* keep *) wire active;
    assign active = y[2] && !y[1];
    assign e = {active && !y[0] && code==1, active && !y[0] && code[1],
                active && y[0] && code==2};
`else
    assign e = {code[`NW-1] && y[1] && !y[0], code[0] && !y[1] && y[0]};
`endif
endmodule
`endif

// Keep the shared test intact through separate mapping.
module uniform_bytes(input wire [3:0] word, output wire same);
    assign same = (&word) || !(|word);
endmodule

`ifdef DIRECT
// Strong raw control for memory requests, with shared terms for a four-input LUT.
module direct_rx(input wire [4:0] word, input wire [2:0] y, output wire [2:0] e);
    wire same;
    uniform_bytes shared(word[3:0], same);
    wire active = word[4] && y[2] && !y[1];
    assign e = {active && !y[0] && same && !word[0],
                active && !y[0] && (!same || word[0]), active && y[0] && !same};
endmodule
`endif
`endif

`ifdef TEST
module registered_tb;
    reg clk = 0;
    reg [`NX-1:0] x;
    reg [`NY-1:0] y;
    reg [`NE-1:0] want, previous;
    reg [`NW-1:0] message;
    reg [`NX+`NY+`NE+`NW-1:0] rows [0:`NROWS-1];
    wire [`NE-1:0] events;
    registered dut(clk, x, y, events);

    integer i;
    initial begin
        $readmemb("vectors.txt", rows);
        // Flush the last event by launching row zero again.
        for (i=0; i<=`NROWS; i=i+1) begin
            {x,y,want,message} = rows[i % `NROWS];
            #5 clk = 1;
            #1;
            if (i && events !== previous) $fatal(1, "Bad capture at edge %0d", i);
            if (dut.msg !== message) $fatal(1, "Bad message at edge %0d", i);
            #4 clk = 0;
            // Perturb both inputs between rising edges to catch bypasses.
            {x,y} = ~{x,y};
            #1;
            if (dut.msg !== message || (i && events !== previous))
                $fatal(1, "Unregistered input at edge %0d", i);
            previous = want;
        end
        $display("PASS %0d", i-1);
        $finish;
    end
endmodule
`endif
`default_nettype wire
