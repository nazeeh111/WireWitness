// SPDX-License-Identifier: Apache-2.0
// The reference counts consecutive samples opposite to the stored value.
// The raw input keeps affecting the filter while the output is bypassed.
module filter_window_tb #(parameter ENABLED = 0, DELAY = 0);
  localparam STRIDE = ENABLED ? 1 : 2;
  localparam WARM = DELAY ? 1 : 3;
  reg clk_i = 0, rst_ni = 1, enable_i, filter_i;
  wire original_o, filter_o, ww_valid, ww_alarm, ww_sticky;
  prim_filter #(.AsyncOn(0), .Cycles(4)) original(
      .clk_i, .rst_ni, .enable_i, .filter_i, .filter_o(original_o));
  ww_instrumented unit_under_test(.*);
`ifdef ALSO_ATTACHED
  wire [3:0] attached;
  ww_attached ports(.clk_i, .rst_ni, .enable_i, .filter_i,
      .filter_o(attached[3]), .ww_valid(attached[2]),
      .ww_alarm(attached[1]), .ww_sticky(attached[0]));
`endif

  integer age, opposite, resets = 0, samples = 0, decisions = 0;
  integer rises = 0, falls = 0, bypassed = 0, reports = 0, canceled = 0;
  reg stored, previous = 0, sticky, gate;
  // Negative control: a downstream consumer incorrectly masks alarms during bypass.
  wire alarm = ww_alarm && (!gate || enable_i);

  task check_output;
    begin
      if (original.stored_value_q !== stored ||
          original_o !== (enable_i ? stored : filter_i) || filter_o !== original_o)
        $fatal(1, "filter mismatch reset=%0d age=%0d", resets, age);
`ifdef ALSO_ATTACHED
      if (attached !== {filter_o, ww_valid, ww_alarm, ww_sticky})
        $fatal(1, "port wrapper mismatch reset=%0d age=%0d", resets, age);
`endif
    end
  endtask

  task restart;
    begin
      if (DELAY && previous) canceled = canceled + 1;
      rst_ni = 0; filter_i = 0; enable_i = 1; #1;
      if ({ww_valid, ww_alarm} !== 2'b00) $fatal(1, "report during reset");
      clk_i = 1; #1;
      age = 0; opposite = 0; stored = 0; previous = 0; sticky = 0;
      resets = resets + 1;
      check_output;
      if ({ww_valid, ww_alarm, ww_sticky} !== 3'b000) $fatal(1, "sampled reset");
      clk_i = 0; #1; rst_ni = 1;
    end
  endtask

  task sample(input bit raw, input bit en);
    reg next_value, rise, valid, expected;
    begin
      filter_i = raw; enable_i = en; #1;
      check_output;
      opposite = raw == stored ? 0 : opposite + 1;
      next_value = opposite == 4 ? raw : stored;
      if (opposite == 4) opposite = 0;
      rise = !stored && next_value;
      valid = age >= WARM;
      expected = valid && (DELAY ? previous : rise);
      if (ww_valid !== valid || ww_sticky !== sticky)
        $fatal(1, "valid/sticky mismatch reset=%0d age=%0d", resets, age);
      if (alarm !== expected)
        $fatal(1, "alarm mismatch en=%b expected=%b got=%b reset=%0d age=%0d",
               en, expected, alarm, resets, age);
      samples = samples + 1; decisions = decisions + valid;
      rises = rises + rise; falls = falls + (stored && !next_value);
      bypassed = bypassed + (rise && !en); reports = reports + alarm;
      sticky = sticky || expected; previous = rise; stored = next_value;
      clk_i = 1; #1;
      check_output;
      if (ww_sticky !== sticky) $fatal(1, "sticky update");
      clk_i = 0; #1; age = age + 1;
    end
  endtask

  task suffix(input integer word, input integer length);
    integer t;
    for (t=0; t<length; t=t+1)
      sample(word[STRIDE*t], ENABLED || word[STRIDE*t+1]);
  endtask

  integer n, w, s;
  initial begin
    gate = $test$plusargs("gate");
    // Cold starts, including interruptions before either monitor is ready.
    for (n=0; n<=5; n=n+1)
      for (w=0; w<(1 << (STRIDE*n)); w=w+1) begin
        restart;
        suffix(w,n);
      end
    // Four equal inputs set storage. Three further bits set the live history
    // without changing storage. Check every five-edge continuation from each
    // state: three past samples, the target and its one-clock-later report.
    for (s=0; s<16; s=s+1)
      for (w=0; w<(1 << (STRIDE*5)); w=w+1) begin
        restart;
        repeat (4) sample(s[3],1);
        sample(s[2],1); sample(s[1],1); sample(s[0],1);
        if ({original.stored_value_q, original.stored_vector_q[2:0]} !== s[3:0])
          $fatal(1, "state %0d not reached",s);
        suffix(w,5);
      end
    restart;
    if (reports + canceled != rises || !falls || (!ENABLED && !bypassed))
      $fatal(1, "missing event coverage");
    $display("PASS runs=%0d samples=%0d decisions=%0d rises=%0d falls=%0d bypassed=%0d reports=%0d canceled=%0d",
             resets-1, samples, decisions, rises, falls, bypassed, reports, canceled);
    $finish;
  end
endmodule
