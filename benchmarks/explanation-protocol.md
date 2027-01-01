# A first test on an unfamiliar recording

We want to know which recorded bits an engineer must keep to justify a decision. The price is one per known data bit at one pre-edge sample. Clock alignment, reset and the project assumptions stay fixed. Losing a row erases all of its mapped data. Losing a wire erases one mapped bit at every time. Neither removes a clock from the circuit.

## Commitment before opening the fixture

A separate contributor selected one design already distributed in WireWitness, a new experiment, an event, a measurement window and a pin mapping. The fixture was generated twice with Icarus and checked against a single host execution before selection. The contributor reported no explanation search. The project had prior exposure to the RTL. This is internal separation of the tasks, with no external blinding or timestamp authority.

The SHA-256 of the fixture's two-entry checksum manifest is `82eaf3bae0f868e8f4f0715b5f07614a841b50167c6001ce7b96bf9ff0283551`. This commit freezes the planner and the protocol before the planner author examines the fixture. The development cases include the AXI Stream register and the OpenTitan filter. The [first AXI run](https://github.com/nazeeh111/WireWitness/actions/runs/53113243602) exhausted native proof search. Guiding the same checker with suggested splits [closed the next run](https://github.com/nazeeh111/WireWitness/actions/runs/53117769243).

## Scoring

1. Keep the complete supplied window and explicit mapping. Run ordinary deletion, then minimum retention with no loss and with one bit, one edge or one wire erased. Use default proof fuel and a 120 second analysis or external check timeout per invocation. Record the **first** results, including limits, errors and unproved proposals. A failed check gives no conclusion. Replay checked results without search.
2. Compare to direct RTL reasoning. Use an independent simulator sweep or a trace-constrained SAT or SMT query for each possible event value. Do not use omitted inputs, the original testbench drive or internal state as observed facts. Compare the verdict, number of readings, loss model and evidence that a smaller reason cannot work. Where feasible compare all minimum choices. Report independent uncertainty explicitly.
3. For an ambiguous trace record opposing executions. If another signal in the same recording can settle the question, identify the access actually required. Otherwise name the missing distinction. A new simulation or probe cannot retroactively change the recorded history.
4. Keep later changes separate. If a failure motivates a fix, report the old case as development data thereafter and try the fix on a different case. Report the design and constraints in every comparison. A single case says nothing about typical performance or external adoption.
