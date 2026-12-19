// Synchronous mailbox, 32-word ZipCPU WBScope and a one-cycle trigger.
// Supply wbscope.v separately. The benchmark also instantiates reference
// variants. Use TRIGGER=2 with the compiler output for deployment.
module mailbox_capture #(
    parameter integer TRIGGER = 2,
    parameter [4:0] LOG_WORDS = 5
) (
    input wire clk, rst, put, take,
    input wire [7:0] payload,
    input wire [15:0] tag,
    input wire wb_cyc, wb_stb, wb_we, wb_addr,
    input wire [31:0] wb_wdata,
    input wire [3:0] wb_sel,
    output wire wb_stall, wb_ack,
    output wire [31:0] wb_rdata,
    output wire irq,
    output wire [7:0] data,
    output wire full, ack, valid, alarm, sticky
);
    mailbox system_under_test (
        .clk(clk), .rst(rst), .put(put), .take(take), .payload(payload),
        .data(data), .full(full), .ack(ack)
    );

    generate
        if (TRIGGER == 2) begin : compiled
            // Pin order from report.json for the bundled mailbox at delay 1.
            ww_monitor monitor (
                .clk(clk), .clear(rst), .probe({put,ack}),
                .valid(valid), .alarm(alarm), .sticky(sticky)
            );
        end else if (TRIGGER == 1) begin : manual
            // Hand-designed reference with the same ten-sample warmup.
            reg previous_put, remembered;
            reg [3:0] age;
            always @(posedge clk) begin
                previous_put <= put;
                if (rst) begin
                    age <= 0;
                    remembered <= 0;
                end else begin
                    if (age < 10) age <= age + 1'b1;
                    if (alarm) remembered <= 1;
                end
            end
            assign valid = !rst && age >= 10;
            assign alarm = valid && previous_put && !ack;
            assign sticky = remembered;
        end else begin : raw
            // Reference cost of the scope triggered by any write request.
            assign valid = !rst;
            assign alarm = valid && put;
            assign sticky = 1'b0;
        end
    endgenerate

    // Every word exposes the two exact samples used by the delayed monitor.
    // [15] sticky, [14] trigger, [13] valid, [12] ack, [11] put.
    wire [31:0] captured = {tag, sticky, alarm, valid, ack, put, payload, 3'b000};
    wbscope #(.LGMEM(LOG_WORDS), .BUSW(32), .SYNCHRONOUS(1'b1),
              .DEFAULT_HOLDOFF(20'd4)) scope (
        .i_data_clk(clk), .i_ce(1'b1), .i_trigger(alarm), .i_data(captured),
        .i_wb_clk(clk), .i_wb_cyc(wb_cyc), .i_wb_stb(wb_stb), .i_wb_we(wb_we),
        .i_wb_addr(wb_addr), .i_wb_data(wb_wdata), .i_wb_sel(wb_sel),
        .o_wb_stall(wb_stall), .o_wb_ack(wb_ack), .o_wb_data(wb_rdata),
        .o_interrupt(irq)
    );
endmodule
