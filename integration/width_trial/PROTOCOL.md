# Held-out adapter test

This protocol fixes a new module, configuration matrix, target and evaluation rules before inspecting this module for the trial study. The frozen compiler is [045c1fb](https://github.com/nazeeh111/WireWitness/commit/045c1fbfa614b3d3b162c450d1b9161b76a7307c). The other seven designs were available during development.

## Question

Can we test a trigger for **accepting input while an earlier output is stalled** on a stream width converter? Use [Alex Forencich's AXI Stream adapter](https://github.com/alexforencich/verilog-axis/blob/48ff7a7e2ef782cf778d47910cf85835c64b1bce/rtl/axis_adapter.v) at the same revision as the existing skid and arbitration studies. The holdout is a new module and property from a familiar repository. It is a transfer test, not a random sample of FPGA designs.

## Fixed design choices

- Test input/output widths of 8/8, 8/16, 16/8, 8/64 and 64/8 bits. Preserve upstream RTL. Use a wrapper for configuration and source rules. All input bytes are valid. Allow final beats. Disable optional metadata or tie it low.
- Observe input valid, input ready, output valid and output ready. Require all four pins in the test interface. The condition is `s_valid && s_ready && m_valid && !m_ready`. Sample just before a rising edge. Sample the OR latch just after that edge settles.
- Use a common sampled reset. Hold input valid low on the first ordinary edge. If an offered input stalls, keep its valid indication and last flag until acceptance or reset. Use a fixed or deterministically held payload during search. Allow any binary output readiness. These control assumptions cover only part of the AXI Stream protocol.
- Try both signed conjunctions and arbitrary combinational alarms on the legal pin words. Use the normal minimum-raw policy and the default search-state limit. Set the analysis timeout to 300 seconds per invocation stage. Use a separate wall cap per case. Count every reset and every read. Retain outcomes where the reference is constant.

## Checks

For each result, report the raw minimum, clock interval at that price, total reading interval over all drives and selected readings. Report the size of the control projection and the evidence. For each successful bundle, invoke native replay and check the selected sites against independent Icarus traces of the original module. Try every rival Boolean table on the legal words and enumerate signed conjunctions separately. Test preservation of ordinary outputs with varied, stable payloads and backpressure. Publish the stimulus rule and seeds. Compare synthesis and, where feasible, placement of original and instrumented hardware at 8/64 and 64/8. Keep implementation estimates separate from physical measurements.

Every row stays in the table. Record unsupported input, inconclusive search, resource exhaustion, failed checks and open bounds explicitly. Treat any harness repair separately from compiler changes. If the compiler changes, preserve the frozen result and label a new run. Do not extrapolate results to payload-dependent triggers, arbitrary stateful faults, faulty reset, board timing or full bus compliance.
