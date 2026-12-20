`timescale 1ns/1ps
module router_tb;
  reg clk = 0, rst = 1, issue = 0;
  reg [1:0] lane = 0;
  reg [3:0] full = 0;
  wire reply, lost;
  router dut(.*);
  initial begin
    $dumpfile("router.vcd");
    $dumpvars(1, router_tb);
    #5 clk = 1;
    #5 clk = 0; rst = 0; issue = 1; lane = 2;
    #5 clk = 1;
    #5 clk = 0; issue = 0; lane = 1; full = 4'b0101;
    #4 if (reply !== 1 || lost !== 1) $fatal(1, "Expected a lost reply");
    #1 clk = 1;
    #5 clk = 0;
    $finish;
  end
endmodule
