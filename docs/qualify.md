# Tell a missing sample from a clear result

[Pulse lab](https://nazeeh111.github.io/WireWitness/loss.html) · [Choose a delay and physical probes](pipeline.md) · [Install](install.md)

At sample 9 in the [switched recording](../integration/erasures/switched.vcd), the alarm is low. Should the engineer clear the fault? **No.** Both readings of the request at sample 4 are missing. A different request at 4 would produce exactly the same observations. A monitor can report that loss at the deadline, without seeing the request.

Use `qualify` on a pipeline plan to preserve its probe wiring and expose a separate `known` signal. Use the original Boolean monitor if you can guarantee at least one reliable reading per event. Both require every clock, truthful presence flags and a shared sampled clear.

## Try the pulse

Use the development checkout with the native checker, Yosys, Z3 and Icarus. This command is newer than 0.6.0. Choose fresh output directories.

```sh
./ww init trial --example denied
./ww allocate trial/project.json --pipeline --delay 5 --history 2 --erasures 1 -o curve
./ww qualify trial/project.json --from-allocation curve --plan b4 --block 3 -o qualified
./ww qualify trial/project.json --replay qualified
```

Look for `probe[0]` at `stages[0]` and `probe[1]` at `stages[1]`. Input `present[i]` says whether lane i is reliable **at this edge**. Sample the data and outputs immediately before each rising edge. Assert `clear` at a rising edge before use and on every DUT reset. The first active sample is 0. In this example, sample 7 is the first deadline, for source sample 2.

| valid | known | alarm | Meaning at sample t |
| --- | --- | --- | --- |
| 0 | 0 | 0 | Clear or warmup. No report is due. |
| 1 | 0 | 0 | No selected copy of event t − 5 arrived. |
| 1 | 1 | 0 | At least one copy arrived. The request was clear. |
| 1 | 1 | 1 | At least one copy arrived. The request was denied. |

`sticky` stores previously reported alarms. Unknown does not clear it or set it. The value before a clear edge still describes the preceding run. On that edge the circuit clears the flag, pending data and warmup counter.

For a standalone monitor compile `monitor.sv`. For the original-source attachment, add the DUT sources and `attached.sv` and use top `ww_attached`. For internal nets, compile `monitor.sv` with `instrumented.sv` and use top `ww_instrumented`. Both wrappers use `ww_present`, `ww_valid`, `ww_known`, `ww_alarm` and `ww_sticky`. The integrator supplies presence flags. A marked reading must be a correct binary value. Unmarked data may be arbitrary. The circuit cannot spot a lying sensor, contradictory copies or resets entirely between samples.

## Why four pending events take seven bits

A launch at time u reaches the first selected tap at u + 1. The report is due at u + 5. In between, four pending results each carry one of three values. All 81 combinations are possible, even with the elapsed clock count and previous alarm history held fixed. A common continuation that loses every subsequent reading will expose the entire sequence, so no two combinations can share one data state.

More generally let k be the **earliest selected lane age**, D the deadline and H the number of initial launches to skip. Fix the pins used by the monitor, including a single lane if that is all the plan uses. Under the [free binary source and shift assumptions](../theory/ternary/Lib.antt), the exact data alphabet has `3^(D−k)` codes. The lower bound uses arbitrary omissions, including a future with no more readings. The matching monitor carries the last marked value for each pending launch and a distinct blank if it has never been seen. The due slot is combinational. At k = D there is no data register. Time and previous sticky are outside the data count.

The original plan `b4` guaranteed one delivery and used four data bits. Here the same name selects the same physical lanes. It does not promise four bits or a minimum-cost purchase for the changed contract. Phase needs three more bits and sticky one. `--block 1` is the default and uses two bits per pending event. `--block 3` packs up to three base-three digits together. No block crosses a tap. In this example the two blocks hold one and three digits, using two and five bits respectively. The total meets the data floor. Larger blocks can cost more logic, and rounding within each block can exceed the floor. Try `--synth` or `--route` to measure the trade on a standalone iCE40 netlist.

On the [128-stage OpenTitan filter](../integration/erasures/qualified/) the default used 428 placed logic cells. Five-digit packing reduced the flip-flop count by 38 but used 1,055 cells. Check the actual mapping before spending logic on a smaller code.

## Use a spare block RAM

Add `--delay-ram` in place of `--block` when several pending events can travel together. The compiler searches for a common delay across gaps and shares one memory between all the columns. An intervening tap always remains a separate observation. If every gap is shorter than two clocks, use direct registers. The [worked example](../integration/erasures/qualified/word.md) reduces a three-tap OpenTitan installation from 490 to 270 estimated logic cells with one RAM. Reproduce the complete comparison with register and two-memory baselines before choosing for your own device.

The JSON distinguishes pending data bits, declared storage with address padding, read and control registers, and actual mapped resources. A mapped block occupies more bits than a small logical memory. The reported word depth is the period of a column. It need not equal the deadline.

## Compare the monitor with a capture

Record the physical probes, their marks and `{ww_valid, ww_known, ww_alarm, ww_sticky}`. [Audit the VCD](flag-audit.md) or [try the changed Known bit](https://nazeeh111.github.io/WireWitness/scan.html#flags). The scan reconstructs the lane order from the qualification. It reports the first impossible word and keeps the event verdict independent of the observed flags.

## Replay and trust

Keep the qualification directory intact. It contains the source allocation record, regenerated monitors, checks and one closed Rattle batch. Replaying it requires the original project and matching toolchain. It does not need the old curve directory or a price search. `--no-eda` on replay skips the additional SAT and simulation checks. Yosys still reads the trusted project and the regenerated monitor.

* [AnTT](../theory/ternary/Lib.antt) gives the data bound, a matching construction, the missing-copy criterion and correctness of known answers on legal traces. For prefixes realized by the free driver it also constructs both source values behind a missing event. [Sampled steps](../theory/qualified/Lib.antt) extend the report semantics to repeated clears, assuming a matching machine step. The packed-block theorem relates the ternary tape to the quotient and remainder used by the cell checks. See the [proof boundary](verification.md#when-every-marked-copy-can-be-absent).
* [Native Rattle](../src/wirewitness/qualified_checks.py) rechecks the original allocation and the NAND questions extracted from the new monitor. These cover every valid code and inserted digit per block, marked overwrites, register clear and store, phase and alarm logic. A clear edge allows arbitrary prior register contents, including unused codewords. The active-edge checks use valid codes. Identical local questions are replayed once. The host is responsible for Yosys import, cut boundaries, row coverage, signal names, physical connections and reconstruction. AnTT does not certify this translation.
* [Yosys and Icarus](../src/wirewitness/qualified_rtl.py) separately compare the transition with Boolean queues, check wiring and DUT preservation, and exercise reset and missing samples. Try `yosys -s step.ys` and `iverilog -g2012 -s ww_replay -o replay monitor.sv replay_tb.sv && vvp -n replay` inside your own freshly generated directory. The CLI regenerates these inputs during replay. It never evaluates a producer's saved script.
* `report.json` separates fresh logical results from measured tool output. A saved mapping is historical. Use `--route` on replay for a new unconstrained placement estimate. There are no physical-board measurements.
