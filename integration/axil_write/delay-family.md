# How many states must the AXI-Lite monitor remember?

At a delay of four clocks, the controller admits six distinct pending answers. **Three data bits are necessary and sufficient.** A six-state machine has room for exactly the distinctions the reporter needs. It also has a startup counter and sticky flag. The lower bound allows the reporter to see every one of the 78 bits in [the project](payload.json). The matching upper bound uses three of them.

This is a result for [this write interface](axil_reg_if_wr.v), the stated event and a fixed positive delay. Observe each active edge, including idle cycles. Start after a rising edge with reset asserted. A sampled clear cancels pending reports. Valid indicates completed warm-up and sticky records past delivered alarms. Charge all other information retained from the past to the reporter's data state.

## Six histories, one continuation

Drive a write and acknowledge it, leaving a response pending. At the next four clocks apply one row below. A number gives the control inputs as an unsigned word. The bits from least to most significant are AWVALID, WVALID, BREADY, register wait and register acknowledge. Thus 3 offers address and data together. Keep the address, protection, data and byte strobes constant across all six experiments.

| Initial two samples | Next four samples | Common final four samples | Alarm in the final four samples |
| --- | --- | --- | --- |
| 3, 16 | 1, 2, 0, 0 | 0, 0, 0, 0 | 0000 |
| 3, 16 | 3, 0, 0, 0 | 0, 0, 0, 0 | 1000 |
| 3, 16 | 0, 3, 0, 0 | 0, 0, 0, 0 | 0100 |
| 3, 16 | 0, 0, 3, 0 | 0, 0, 0, 0 | 0010 |
| 3, 16 | 0, 0, 0, 3 | 0, 0, 0, 0 | 0001 |
| 3, 16 | 3, 4, 16, 3 | 0, 0, 0, 0 | 1001 |

The first history offers address and data on separate edges. The last one accepts a write under backpressure, consumes the older response, completes the new write and accepts another write under backpressure. At the cut before the common four clocks all six runs have the same age, valid high and sticky clear. During those four clocks both ready signals are low, BVALID is high, register enable is low and every offered bit agrees. If two histories shared one data state, a deterministic machine would have to give identical answers on this continuation. Every row needs its own state.

## Every positive delay

Let E be the specified event. Write X when both channels are ready and Y when both ready signals and register enable are low. Two facts follow from the [RTL](axil_reg_if_wr.v).

1. E at t equals X at t AND Y at t+1. At X both slots are empty. Their next occupancy is exactly the pair of incoming valid bits. If both enter, register enable stays low exactly when an older response remains stalled.
2. E at t rules out X at t+1 and t+2. Both slots fill and register enable is low for the next clock. The slots therefore remain full for at least one more clock, even if BREADY rises immediately.

These identities apply across consecutive active samples. They are separate assertions in the [symbolic miter](observer_miter.sv).

For delay D, store the D-bit string of E from t−D through t−2 followed by X at t−1. Pad initially missing entries with zeros. Use Y at t to resolve the last candidate, report the oldest bit when valid, discard it and append the new X. For D = 1 the lone candidate is resolved just before reporting. By the two identities, adjacent ones in this string must be separated by at least two zeros. Encode only these strings. Any unused transition can have an arbitrary in-range default.

The number N(D) of such strings is given by N(0) = 1, N(1) = 2, N(2) = 3 and

**N(D) = N(D−1) + N(D−3)** for D ≥ 3.

A string starts with either 0 or 100. These two cases leave D−1 and D−3 positions free. This gives an upper bound with ⌈log₂ N(D)⌉ data bits.

For the matching lower bound, select any such D-bit string with at least one 1. Begin with controls 3, 16, 0. On the next D samples drive 3 for every 1. After every 1 except the last, drive 4 then 16 to release the previous response and acknowledge the held write. Drive 0 elsewhere. For the all-zero string begin with 3, 16, 1 and drive 2 followed by zeros through the D samples. No simultaneous acceptance under stall occurs in this case. Either way the last D samples have exactly the desired event pattern and both slots end occupied with the response stalled. No alarm has yet reached the sticky flag. Give the same D idle samples to all histories. All 78 menu bits agree and the required replies reproduce the chosen string. Therefore any correct reporter needs at least N(D) data states.

[Both AnTT kernels](../../docs/evidence/axi-spacing.json) check the all-delay construction on the decoded controller. [The proof](../../theory/access/WriteFamily.antt) uses an equivalent construction with a quiet self-loop and a three-clock return cycle. It gives the exact bit requirement for every positive D. The direct SystemVerilog quotation in this proof is for D = 4. For other delays the mathematical existence of a minimum-width encoding alone says nothing about the size, timing or correctness of a particular emitted circuit.

## Replay and scope

Use a fresh output directory for each command.

```sh
./ww horizon integration/axil_write/payload.json --lookback finite --implement 4 --legal-data -o build/d4
python3 integration/axil_write/check_observer.py build/d4 --delay 4 --out build/observer-d4
```

[The test driver](check_observer.py) reads the actual controller and emitted files. It imports no solver, compiler or projected-state model. [The testbench](observer_tb.sv) generates the six pre-edge traces in `six.json`, then tests cancellation exactly on a reporting edge, backpressure, blocked writes, timeout, all 32 control inputs and changing payload. [The family test](family_tb.sv) generates every spaced string through D = 20 on the controller and checks its raw event sequence and common continuation. This latter test exercises the histories themselves. It does not synthesize monitors for those twenty deadlines.

The driver asks ABC PDR about the source attachment, the flattened wrapper, an independently cleared monitor and a fresh iCE40 synthesis of the attachment. It compares all 74 original output bits on the wrapper and mapped paths. The integrated comparisons retain the original power-up values and use the Yosys cell simulation library for the map. The independently cleared monitor path instead releases the DUT register initializers before checking, requires a sampled DUT reset for the first monitored interval and permits arbitrary later re-arms. Valid and alarm must already be masked on each clear. Sticky contains the preceding value until that edge updates it. Failed proofs, timeouts and arbitrary tool errors do not count as detected mutations.

These are binary, single-clock digital models. The symbolic checks use Yosys and ABC with the associated translation assumptions. The planned bit count excludes fill and sticky. Neither timing closure nor operation on a physical FPGA follows from the checks.
