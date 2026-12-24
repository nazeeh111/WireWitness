// SPDX-License-Identifier: Apache-2.0
// The reference observes the actual unmodified slave. All top-level inputs
// stay unconstrained. Each formal step represents one rising clock edge.
`default_nettype none
module observer_miter #(parameter integer D = 4) (
    input wire clk, rst, rearm,
    input wire [31:0] s_axil_awaddr, s_axil_wdata,
    input wire [2:0] s_axil_awprot,
    input wire [3:0] s_axil_wstrb,
    input wire s_axil_awvalid, s_axil_wvalid, s_axil_bready, reg_wr_wait, reg_wr_ack,
    output wire mismatch
);
    wire ar, wr, bv, en;
    wire [31:0] addr, data;
    wire [1:0] resp;
    wire [3:0] strb;
    axil_reg_if_wr original(
        .s_axil_awready(ar), .s_axil_wready(wr),
        .s_axil_bvalid(bv), .s_axil_bresp(resp),
        .reg_wr_addr(addr), .reg_wr_data(data), .reg_wr_strb(strb), .reg_wr_en(en), .*
    );

    wire ww_valid, ww_alarm, ww_sticky;
`ifdef RESTART
    // The same device keeps running when the monitor clears on its own.
    wire clear = rst || rearm;
    wire wrong_port = 1'b0;
    ww_monitor observer(.clk(clk), .clear(clear), .probe({wr, ar, en}),
                        .valid(ww_valid), .alarm(ww_alarm), .sticky(ww_sticky));
`else
    wire clear = rst;
    wire s_axil_awready, s_axil_wready, s_axil_bvalid, reg_wr_en;
    wire [31:0] reg_wr_addr, reg_wr_data;
    wire [3:0] reg_wr_strb;
    wire [1:0] s_axil_bresp;
`ifdef FLAT
    ww_instrumented attached(.*);
`else
    ww_attached attached(.*);
`endif
    wire wrong_port =
        {ar, wr, bv, resp, en, addr, data, strb} !=
        {s_axil_awready, s_axil_wready, s_axil_bvalid, s_axil_bresp,
         reg_wr_en, reg_wr_addr, reg_wr_data, reg_wr_strb};
`endif

    // Literal simultaneous handshakes and a stalled previous response.
    // No inferred trigger, code table or plant graph enters this scoreboard.
    wire queued = ar && s_axil_awvalid && wr && s_axil_wvalid && bv && !s_axil_bready;
    reg sampled_reset = 0;
    reg [D-1:0] active, pending;
    reg latched;
    wire ready = !clear && active[D-1];
    wire hit = ready && pending[D-1];
    always @(posedge clk) begin
        if (rst) sampled_reset <= 1;
        if (clear) begin
            active <= 0;
            pending <= 0;
            latched <= 0;
        end else begin
            active <= (active << 1) | {{(D-1){1'b0}}, 1'b1};
            pending <= (pending << 1) | {{(D-1){1'b0}}, queued};
            latched <= latched || hit;
        end
    end

    // Deadline-independent facts, separate from the literal event queue.
    // The next sample resolves a pending write. No new ready pair can
    // occur in the two samples immediately following a queued write.
    reg both_ready, recent, previous;
    always @(posedge clk) begin
        both_ready <= !clear && ar && wr;
        recent <= !clear && queued;
        previous <= !clear && recent;
    end
    wire resolved = both_ready && !ar && !wr && !en;
    wire protocol_error = sampled_reset && !clear &&
        ((resolved != recent) || ((recent || previous) && ar && wr));

    // Sticky is the previously stored value even on the edge that clears it.
    // At that edge valid and alarm must already be masked.
    assign mismatch = protocol_error || wrong_port || (clear && (ww_valid || ww_alarm)) ||
        (sampled_reset && ({ready, hit, latched} != {ww_valid, ww_alarm, ww_sticky}));
endmodule
`default_nettype wire
