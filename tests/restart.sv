module pending(input clk, rst, send, ack, output reg free, output reg sampled);
  always @(posedge clk or posedge rst)
    if (rst) free <= 1;
    else if (ack) free <= 1;
    else if (send) free <= 0;
  always @(posedge clk)
    sampled <= free;
endmodule

`ifdef TESTBENCH
module tb;
  reg clk=0, rst=0, send=0, ack=0;
  wire free, sampled, ww_valid, ww_alarm, ww_sticky;
  wire ref_free, ref_sampled;
  pending raw(clk, rst, send, ack, ref_free, ref_sampled);
  `TOP wrapped(.*);
  reg expected_sticky;
  integer i,j,pos,patterns,edges,pulses;
  initial begin
    edges=0; pulses=0; patterns=0;
    // Every combination of six (ack, send) pairs, and a restart in any one gap.
    for(i=0;i<4096;i=i+1) for(pos=-1;pos<6;pos=pos+1) begin
      patterns=patterns+1;
      #1 rst=1; #1 clk=1; #1 clk=0; #1 rst=0; expected_sticky=0;
      for(j=0;j<6;j=j+1) begin
        if(pos==j) begin
          pulses=pulses+1;
          #1 rst=1; #1;
          if (ww_valid !== 0 || ww_alarm !== 0 || ww_sticky !== 0 || free !== 1)
            $fatal(1,"pulse mismatch");
          expected_sticky=0;
          #1 rst=0;
        end
        #1 {ack,send}=i >> (2*j);
        #1;
        if ((ww_valid !== 1) || (ww_alarm !== (send && !ref_free)) || (ww_sticky !== expected_sticky))
          $fatal(1,"preedge monitor mismatch");
        if ({free,sampled} !== {ref_free,ref_sampled}) $fatal(1,"preedge port mismatch");
        expected_sticky=expected_sticky || (send && !ref_free);
        #1 clk=1; #1;
        if (ww_sticky !== expected_sticky) $fatal(1,"sticky mismatch");
        if ({free,sampled} !== {ref_free,ref_sampled}) $fatal(1,"postedge port mismatch");
        #1 clk=0; edges=edges+1;
      end
    end
    $display("PASS histories=%0d edges=%0d between-clock resets=%0d",patterns,edges,pulses);
    $finish;
  end
endmodule
`endif
