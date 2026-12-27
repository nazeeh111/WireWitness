// Bookkeeping for source assumptions. Neither register drives the skid buffer.
module axis_source (
    input wire clk, rst, s_axis_tvalid, m_axis_tready,
    output wire s_axis_tready, m_axis_tvalid,
    output reg held, first
);
    axis_register #(.DATA_WIDTH(32), .REG_TYPE(2)) skid (
        .clk(clk), .rst(rst), .s_axis_tvalid(s_axis_tvalid), .s_axis_tready(s_axis_tready),
        .s_axis_tdata(32'd0), .s_axis_tkeep(4'hf), .s_axis_tlast(1'b0),
        .s_axis_tid(8'd0), .s_axis_tdest(8'd0), .s_axis_tuser(1'b0),
        .m_axis_tvalid(m_axis_tvalid), .m_axis_tready(m_axis_tready)
    );

    always @(posedge clk) begin
        if (rst) held <= 1'b0;
        else held <= s_axis_tvalid && !s_axis_tready;
        first <= rst;
    end
endmodule
