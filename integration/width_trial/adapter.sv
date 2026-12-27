// Three bookkeeping bits constrain legal command sequences. None drives
// the converter. Search holds data at zero. Simulation varies valid data.
module adapter #(
    parameter IN_BITS = 8,
    parameter OUT_BITS = 16
) (
    input wire clk, rst, s_valid, s_last, m_ready,
    input wire [IN_BITS-1:0] s_data,
    output wire s_ready, m_valid, m_last,
    output wire [OUT_BITS-1:0] m_data,
    output wire [OUT_BITS/8-1:0] m_keep,
    output reg first, held, saved_last
);
    axis_adapter #(
        .S_DATA_WIDTH(IN_BITS), .M_DATA_WIDTH(OUT_BITS),
        .S_KEEP_ENABLE(1), .M_KEEP_ENABLE(1),
        .ID_ENABLE(0), .DEST_ENABLE(0), .USER_ENABLE(0)
    ) core (
        .clk(clk), .rst(rst),
        .s_axis_tvalid(s_valid), .s_axis_tready(s_ready),
        .s_axis_tlast(s_last), .s_axis_tdata(s_data), .s_axis_tkeep({(IN_BITS/8){1'b1}}),
        .s_axis_tid(8'd0), .s_axis_tdest(8'd0), .s_axis_tuser(1'b0),
        .m_axis_tvalid(m_valid), .m_axis_tready(m_ready),
        .m_axis_tlast(m_last), .m_axis_tdata(m_data), .m_axis_tkeep(m_keep)
    );

    always @(posedge clk) begin
        first <= rst;
        held <= !rst && s_valid && !s_ready;
        saved_last <= !rst && s_valid && !s_ready && s_last;
    end
endmodule
