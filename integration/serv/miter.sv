// Actual DUT, a literal event queue, and both forms of attachment.
// Select TEST=0 for advance, 1 for complete and 2 for stray.
`default_nettype none
module serv_miter #(parameter integer D=4, TEST=0) (
    input wire clk, rst, rearm, i_ibus_cyc, i_wb_ibus_ack,
    input wire [31:0] i_ibus_adr, i_wb_ibus_rdt,
    output wire mismatch
);
    wire o_ibus_ack, o_wb_ibus_cyc;
    wire [31:0] o_ibus_rdt, o_wb_ibus_adr;
    serv_aligner original(.*);

    wire phase = i_ibus_adr[2] ^ o_wb_ibus_adr[2];
    wire advance = i_wb_ibus_ack && i_ibus_adr[1];
    wire complete = advance && o_ibus_ack;
    wire stray = advance && !i_ibus_cyc;
    wire selected = TEST == 2 ? stray : TEST == 1 ? complete : advance;

    // Check all three one-clock identities over the running RTL.
    reg initialized = 0, fresh, old_phase, old_cycle;
    reg [2:0] answers;
    always @(posedge clk) begin
        if (rst) initialized <= 1;
        fresh <= !rst;
        old_phase <= phase;
        old_cycle <= o_wb_ibus_cyc;
        answers <= {stray,complete,advance};
    end
    wire changed = phase ^ old_phase;
    wire wrong_rule = initialized && !rst && fresh &&
        (answers != {changed && !old_cycle, old_phase && !phase, changed});

`ifdef RULES
    assign mismatch = wrong_rule;
`else
    wire ww_valid, ww_alarm, ww_sticky;
`ifdef REARM
    wire clear = rst || rearm;
    wire [1:0] pins = {o_wb_ibus_adr[2], i_ibus_adr[2]};
    localparam integer WIDTH = TEST == 2 ? 3 : 2;
    wire [WIDTH-1:0] probe = TEST == 2 ? {o_wb_ibus_cyc, pins} : pins;
    ww_monitor subject(.clk(clk), .clear(clear), .probe(probe),
        .valid(ww_valid), .alarm(ww_alarm), .sticky(ww_sticky));
    wire port_mismatch = 0;
`else
    wire clear = rst;
    wire ack, cycle;
    wire [31:0] data, address;
`ifdef FLAT
    ww_instrumented subject(
`else
    ww_attached subject(
`endif
        .o_ibus_ack(ack), .o_wb_ibus_cyc(cycle),
        .o_ibus_rdt(data), .o_wb_ibus_adr(address), .*
    );
    wire port_mismatch = {data,ack,address,cycle} !=
        {o_ibus_rdt,o_ibus_ack,o_wb_ibus_adr,o_wb_ibus_cyc};
`endif
    reg [D-1:0] history, active;
    reg latched;
    wire ready = !clear && active[D-1];
    wire hit = ready && history[D-1];
    always @(posedge clk) begin
        if (clear) begin
            history <= 0;
            active <= 0;
            latched <= 0;
        end else begin
            history <= (history << 1) | {{(D-1){1'b0}},selected};
            active <= (active << 1) | {{(D-1){1'b0}},1'b1};
            latched <= latched || hit;
        end
    end
    // The first observed reset initializes the comparison. Later clears
    // suppress valid and alarm but sticky still has its preceding value.
    assign mismatch = wrong_rule || (clear && (ww_valid || ww_alarm)) ||
        (initialized && (port_mismatch ||
         {ready,hit,latched} != {ww_valid,ww_alarm,ww_sticky}));
`endif
endmodule
`default_nettype wire
