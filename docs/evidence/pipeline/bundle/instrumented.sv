module ww_exposed(clk, rst, request, accept, response, ww_taps);
  input clk;
  wire clk;
  input rst;
  wire rst;
  input request;
  wire request;
  input accept;
  wire accept;
  output response;
  reg response;
  output [1:0] ww_taps;
  wire [1:0] ww_taps;
  wire _0_;
  wire _1_;
  wire _2_;
  wire _3_;
  wire _4_;
  wire _5_;
  reg pending;
  always @(posedge clk)
    response <= _2_;
  always @(posedge clk)
    pending <= _4_;
  assign _2_ = rst ? 1'h0 : pending;
  assign _4_ = rst ? 1'h0 : request;
  assign _0_ = _4_;
  assign _1_ = _2_;
  assign _3_ = rst;
  assign _5_ = rst;
  assign ww_taps[1] = request;
  assign ww_taps[0] = accept;
endmodule

// Compile this file and monitor.sv. Use ww_instrumented as top.
module ww_instrumented (
    input wire clk,
    input wire rst,
    input wire request,
    input wire accept,
    output wire response,
    output wire ww_valid,
    output wire ww_alarm,
    output wire ww_sticky
);
    wire [1:0] ww_taps;
    ww_exposed dut (
        .clk(clk),
        .rst(rst),
        .request(request),
        .accept(accept),
        .response(response),
        .ww_taps(ww_taps)
    );
    ww_monitor observer (.clk(clk), .clear(rst), .probe(ww_taps),
                         .valid(ww_valid), .alarm(ww_alarm), .sticky(ww_sticky));
endmodule
