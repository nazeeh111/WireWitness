module cordic_stream (
  input wire i_clk, i_reset, i_aux,
  input wire signed [12:0] i_xval, i_yval,
  input wire [19:0] i_phase,
  output wire signed [12:0] o_xval, o_yval,
  output wire o_aux
);
  cordic dut (
    .i_clk(i_clk), .i_reset(i_reset), .i_ce(1'b1),
    .i_aux(i_aux), .i_xval(i_xval), .i_yval(i_yval),
    .i_phase(i_phase), .o_xval(o_xval), .o_yval(o_yval), .o_aux(o_aux)
  );
endmodule
