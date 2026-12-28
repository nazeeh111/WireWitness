`default_nettype none
// Loaded after the proof script exposes the existing register and tap
// signals on both RTL modules. No register is replaced or initialized.
module wide_relation (
    input wire clk, rst,
    input wire [3:0] request,
    output wire related, visible,
    output reg [1:0] phase,
    output reg held
);
    wire [1:0] original_used, copied_used;
    wire [3:0] original_bank, copied_bank, taps;
    wire original_denied, copied_denied, valid, alarm, sticky;

    wide_window original (
        .clk(clk), .rst(rst), .request(request),
        .bank(original_bank), .denied(original_denied), .used(original_used)
    );
    ww_instrumented copy (
        .clk(clk), .rst(rst), .request(request),
        .bank(copied_bank), .denied(copied_denied), .ww_valid(valid),
        .ww_alarm(alarm), .ww_sticky(sticky), .used(copied_used), .ww_taps(taps)
    );

    // Independent specification. Count accepted setup clocks, saturating at 2.
    wire reject = phase == 2 || request > 10;
    wire [3:0] word = reject ? 11 : request;
    always @(posedge clk) begin
        if (rst) begin
            phase <= 0;
            held <= 0;
        end else begin
            if (phase < 2) phase <= phase + 1'b1;
            held <= held || reject;
        end
    end

    wire [1:0] shift = {phase == 2, phase != 0};
    assign related = phase <= 2 && original_used == shift &&
                     copied_used == shift && sticky == held;
    assign visible = original_bank == word && original_denied == reject &&
                     copied_bank == word && copied_denied == reject &&
                     taps == word && valid == !rst && alarm == (!rst && reject);
endmodule
`default_nettype wire
