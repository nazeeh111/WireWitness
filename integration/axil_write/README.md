# A second AXI-Lite write arrives while the first response waits

The address and data channels can handshake on different clocks. Suppose a trace already records **AWREADY**. Did the slave just accept both halves of a fresh write while the previous response was still blocked? This is a queueing event. It need not indicate a protocol violation.

[Alex Forencich's AXI-Lite write interface](https://github.com/alexforencich/verilog-axi/blob/516bd5dadc3365b7f9e225d2af8fe0b8d804fe53/rtl/axil_reg_if_wr.v#L71-L142) has separate address, data and response slots. The [unchanged upstream file](axil_reg_if_wr.v) retains its MIT notice. This module and repository were new to this benchmark. Other designs by the same author appeared in earlier WireWitness experiments. We chose this example after reading its RTL and froze the [profile](project.json) and [predictions](protocol.json) before running the compiler.

Already logging addresses and data? [Keep all 71 payload bits and explain a missing write-enable sample](payload.md).

Each additional live pin costs one unit. The target is evaluated immediately before the rising edge. In the equations, AW, W and B names abbreviate the corresponding `s_axil_` ports.

| Evidence available | Minimum extra pins | One optimal choice |
| --- | ---: | --- |
| Current decision using any fixed suffix | 5 | AWVALID, WVALID, BREADY, WREADY, BVALID |
| Current decision tracking from reset | 3 | AWVALID, WVALID, BREADY |
| Decision one or more clocks later | 2 | WREADY, reg_wr_en |

The continuous price curve is the main experiment. The fixed-suffix comparison and the one-bit implementation below are [follow-up checks](history.json) on the same profile.

## Replay the comparison

With Icarus and WireWitness installed, run from this directory. The first command needs only Python and Icarus. The second also runs the compiler and native replay in a fresh directory. Append `--ww /path/to/WireWitness/ww` for a source checkout.

```sh
python3 check.py --reference-only --out reference-run
python3 check.py --out comparison
```

Compare `comparison/results.json` with the [recorded results](results.json). The [reference run](https://github.com/nazeeh111/WireWitness/actions/runs/50694381971) covered 64 probe subsets, 1,673 simulated samples and 265 native questions on the continuous curve.

Open `comparison/proof/report.json` and inspect the `pair-*.vcd` traces. After a completed transfer leaves a response pending, change just one input at the marked sample. The three conflicts rule out every two-pin plan for an immediate decision.

| Input changed at the target | Pins that distinguish that pair at D0 | Pins that can distinguish it after waiting |
| --- | --- | --- |
| Omit the address offer | AWVALID | The free AWREADY also changes on the next edge. |
| Omit the data offer | WVALID | WVALID or WREADY |
| Accept the previous response | BREADY | BREADY, BVALID or reg_wr_en |

In the last two rows, hold BREADY and the register acknowledgement low and assert `reg_wr_wait` from the following sample onward. Both executions of each pair return to their own state on every further edge. The two sets of possible separating pins are disjoint, so waiting any finite time still costs at least two. Remove the wait on the response-accepted branch and the timeout breaks that pair after five clocks.

## Why one bit of memory works

A rising AWREADY means the slave completed a write and emptied both input slots. While AWREADY is high, the condition we need to remember is that a response is pending and the data slot is empty. While it is low, arm the detector for the next rise.

```text
armed at reset = 0
hit now        = armed && AWREADY && AWVALID && WVALID && !BREADY
armed next     = !AWREADY || (armed && !WVALID && !BREADY)
```

No fixed suffix can replace that bit on these pins. Prepare an empty slave with a pending response, then compare it with an empty slave without one. Alternatively, keep the response pending on both sides and put data in just one slot. Each pair can sit idle for arbitrarily many matching clocks before the target. Only BVALID in the first pair or WREADY in the second reveals the difference. These two additional singleton requirements bring the fixed-suffix minimum to five.

Waiting one clock changes the calculation. Simultaneous falling ready signals identify both accepts. A pending response inhibits the newly assembled register write.

```text
hit at t = AWREADY[t] && WREADY[t]
           && !AWREADY[t+1] && !WREADY[t+1] && !reg_wr_en[t+1]
```

There are six tied two-pin choices. Combine either WVALID or WREADY with any of BREADY, BVALID or `reg_wr_en`. Some choices need earlier history. [The reference](reference.py) propagates sets of possible states for all 64 purchases. Eight work immediately, 34 first work after one clock and 22 never work.

## Scope of the evidence

- The synchronous reset clears the slots and register enable. It leaves the two-bit timeout counter without an explicit reset assignment. [The bench](control_tb.sv) reaches all four reset images through prior transactions and a new reset edge. It tests every one of 32 binary control drives from all 17 reachable control states. The 544 combinations give 208 distinct projected moves.
- The input payload is fixed in simulation. The control model assumes no fairness, bounded backpressure, AXI traffic rules or exclusion between wait and acknowledgement. The lower-bound loops rely on the stated stall contract.
- Python checks the [one-bit relation](memory.json) on 768 admissible state, drive and observer combinations and the delayed formula on all 17,408 adjacent drive pairs in the control graph. Icarus separately tests both formulas on the driven traces. Full CLI replay checks the generated price obligations separately. The handwritten detectors are independent references. Their correctness checks use the finite control model and simulation.
