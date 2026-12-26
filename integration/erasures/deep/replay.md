# Recover a late OpenTitan input

WireWitness compiled two monitors for the raw input of the unmodified 128-cycle lowRISC filter. The alarm at sample t reports the value at t−127. Counting starts at zero after reset. The first valid alarm is at 134. This experiment allows one flagged loss per input across its two copies.

Install the [WireWitness host, native checker and EDA tools](https://github.com/nazeeh111/WireWitness/blob/main/docs/install.md). From this extracted directory, run

```sh
wirewitness allocate project.json --replay evidence --data-bits 96
wirewitness allocate project.json --replay evidence --data-states 170141183460469231731687303715884105727
wirewitness allocate project.json --replay evidence --data-bits 127
```

The first two commands select `b96` at price five. The second budget is one code short of 2^127. The last selects `b127` at price one. Prices cover access to probes. Phase and sticky take another nine bits.

Use one monitor and its matching instrumented design in `evidence/`. Connect `ww_present[i]` high for a truthful reading on bit i at that edge. For `b96` the physical bit order is age 127 on bit 0 and age 31 on bit 1. A launch at 7 must be marked present on bit 1 at 38 or on bit 0 at 134. For `b127` the ages are 0 on bit 0 and 31 on bit 1.

A sampled active-low reset starts a new history. Every reset of the filter must span a rising edge. The monitor does not detect a missed reset or a violation of the delivery assumption. A high valid bit tracks time only.

The [experiment](https://github.com/nazeeh111/WireWitness/tree/main/integration/erasures/deep) includes simulations, a missed-reset counterexample, external induction and unconstrained iCE40 estimates. The browser uses recorded measurements. The host reconstructs and checks the evidence on replay. This is a two-state sampled model with trusted RTL elaboration and proof translation.

The original `prim_filter.sv`, `LICENSE` and `NOTICE` are from lowRISC. The flattened designs include synthesized versions of the parameterized filter and generated WireWitness instrumentation. See `WIREWITNESS-LICENSE.txt` and `WIREWITNESS-NOTICE.txt` for the WireWitness distribution.
