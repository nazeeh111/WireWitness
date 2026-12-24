// SPDX-License-Identifier: Apache-2.0
// AXI-Lite queued-write reporter. D >= 1 full active clocks of latency.
// probe = {WREADY, AWREADY, reg_wr_en}. Sample just before the rising edge.
// A sampled clear discards pending events. Old storage is masked by valid.
module ww_monitor #(parameter integer D = 4, parameter integer RING = 0) (
    input wire clk, clear,
    input wire [2:0] probe,
    output wire valid, alarm,
    output reg sticky
);
    localparam bit SRAM = (RING != 0) && D > 2;
    localparam integer A = $clog2(SRAM ? D : D+1);
    localparam [A-1:0] GOAL = A'(SRAM ? D-1 : D);
    reg [A-1:0] cursor;
    reg filled;
    wire warmed = SRAM ? filled : cursor >= GOAL;
    reg both;
    wire resolved = both && !(|probe);
    wire delayed;
    assign valid = !clear && warmed;
    assign alarm = valid && delayed;
    always @(posedge clk) begin
        both <= &probe[2:1];
        if (clear) begin
            cursor <= 0;
            filled <= 0;
            sticky <= 0;
        end else begin
            // When using RAM the fill counter doubles as a write address.
            if (SRAM || cursor < GOAL) cursor <= cursor + 1'b1;
            if (SRAM && cursor == GOAL) filled <= 1;
            if (alarm) sticky <= 1;
        end
    end
    generate if (D == 1) begin
        assign delayed = resolved;
    end else if (SRAM) begin : ring
        // One sample resolves the event, a second clocks the RAM output.
        // A power-of-two depth greater than D-2 keeps the addresses apart.
        localparam [A-1:0] DISTANCE = A'(D-2);
        wire [A-1:0] head = cursor - DISTANCE;
        (* ram_style = "block" *) reg memory [0:(1<<A)-1];
        reg data;
        always @(posedge clk) begin
            if (!clear) memory[cursor] <= resolved;
            data <= memory[head];
        end
        assign delayed = data;
    end else begin : shift
        reg [D-2:0] history;
        always @(posedge clk)
            history <= (history << 1) | {{(D-2){1'b0}}, resolved};
        assign delayed = history[D-2];
    end endgenerate
endmodule
