# One broadcast, two independent sinks

Can output 0 accept a beat while output 1 also has data but cannot advance? Four handshake pins suffice. In display order they are `valid1 valid0 ready1 ready0`. The event is `1101`. With one shared input and two initially empty FIFOs, the words `1000` through `1011` occur only after this event. Those words describe a backlog at output 1 alone. A sticky bit already set cannot expose an extra firing on any of them.

[Explore the new 23-clock recovery](https://nazeeh111.github.io/WireWitness/phase.html) · [Replay the ZIP and inspect the minimum](../../docs/phase.md) · [Every direct allowance](../../benchmarks/trial/phase.md)

The results below preserve the original experiment and the 25-clock default. Subsequent work used this design to develop `trial-diagnose --tighten`. It recovers the same two alarm words in 23 clocks at 12 direct readings or 19 clocks at 15. The new [AnTT example](../../docs/identification-proof.md#the-broadcaster-download) covers the 12-direct case.

## Reproduce the experiment

Run from the repository root with the [project tools](../../docs/install.md). Stage the checked sources together in a fresh directory. This reuses the existing FIFO file. The original test deliberately uses a search limit of zero and retains all four pins.

```sh
python3 -B integration/fanout/study.py --stage build/fanout-src
./ww trial build/fanout-src/project.json --keep-pins --drive-limit 0 -o build/fanout
python3 -B integration/fanout/study.py --native > build/fanout.json
cmp integration/fanout/measured.json build/fanout.json
```

The first test has 14 readings in 54 clocks. No shortest-test claim is made. The [protocol](PROTOCOL.md) and [input record](freeze.json) describe the selection made before comparing the follow-up planners. The broadcaster was new to this study. The project had already used its two dependencies separately.

Keep just one scheduled reference response at a time. For each resulting problem, try the minimum direct allowance and an allowance large enough to read every unresolved word directly. The 28 comparisons concern one design. Some single readings lead to the same remaining tables.

| Kept reading | Direct limit | Remaining tables | Previous clocks | New clocks | Lower bound |
| --- | ---: | ---: | ---: | ---: | ---: |
| Sticky low at 5 | 4 | 8,192 | 39 | 38 | 37 |
| Sticky low at 5 | 13 | 8,192 | 18 | 18 | 14 |
| Sticky high at 39 | 12 | 49,152 | 25 | 25 | 20 |
| Sticky low at 48 | 14 | 16,384 | 19 | 17 | 15 |

**Seven drives got shorter. None of the 28 lower bounds improved.** Gaps of one to five clocks remain in every case. The [raw comparisons](measured.json) preserve every result, including ties. The earlier planner runs in the same host for comparison. The [record of the input selection](freeze.json) is a local timestamp and source pin. It has no independent time attestation.

## What was checked

The wrapper uses two two-entry FIFOs, an incoming skid buffer and an 8-bit constant payload. A shared synchronous reset clears the control state. The source stays quiet on the first released tick and holds its offer through backpressure. Each sink may independently change its readiness every tick.

[The Icarus bench](transitions.sv) follows a shortest prefix to each of the 30 imported control states and exercises all eight input combinations. It checks that sampled control tags identify these states consistently, that the 240 choices reproduce the same 188 distinct transitions, and that every representative drive has the correct word and destination. Swapping the ready pins changes the transition set and must fail. This is a simulation of the original RTL. The tags omit payload RAM and FIFO addresses.

The [comparison](../../benchmarks/trial/retained.py) simulates forced and missing observations as bit vectors over all 65,536 Boolean alarm tables. It checks that each planned reading isolates the intended word on every survivor. These are hypothetical retained values from the reference. The `--native` flag additionally checks the follow-up isolation and price questions through both Rattle programs. The original trial has its own separate CLI proof. The tests do not establish equivalence of arbitrary RTL translations or physical board behavior.

## From the simulated alarm to a second implementation

Both the reference monitor and an alternative that also fires at `0111` pass the sole sticky comparison at edge 39. A fresh diagnosis allows 49,152 tables. Sixteen further readings including twelve direct identify each implementation. The 25-clock follow-up has a lower bound of 20. Both new monitors reproduce the complete readback of their respective devices.

The [hardware check](verify.py) replays each diagnosis before compiling `recovered.sv`. The [miter](check.sv) compares the three user outputs, valid, alarm and sticky with the original RTL and an independent specification of the expected alarm. Yosys SAT compares frames 2 through 13 after an initial common reset, with binary inputs and later resets allowed. Each frame shows outputs before the edge. Sticky reflects the preceding update. Demanding that the second device fire only at `1101` produces a counterexample. This is a bounded check of the control wrapper. It omits variable payloads and does not establish unbounded equivalence of the imported RTL.

| HX8K, CT256 | Pins | LUT4 | Flops | Placed cells | Estimated MHz, seeds 1 / 7 / 29 |
| --- | ---: | ---: | ---: | ---: | --- |
| Original | 8 | 17 | 9 | 20 | 226.552 / 196.078 / 188.076 |
| Recovered reference | 11 | 20 | 10 | 24 | 196.078 / 208.986 / 196.078 |
| Recovered alternative | 11 | 20 | 10 | 24 | 183.251 / 189.072 / 188.076 |

Each monitored build uses the compiler's exposed netlist, the recovered monitor and three observation outputs. The [raw report](physical.json) binds the synthesis commands, mapped graphs and emitted monitors. The [paired placement routine](../width_trial/route.py) uses nextpnr-ice40 with a 48 MHz target, unconstrained pin locations and no board-specific constraints. These are routing estimates. A faster route in one seed is no evidence that the monitor improves timing. The [recorded run](https://github.com/nazeeh111/WireWitness/actions/runs/52857082415) took 14.09 seconds at 89,120 KiB peak resident memory for both recoveries, SAT checks and nine routes on one Ubuntu runner.

```sh
python3 -B integration/fanout/verify.py --out build/fanout-hardware > build/fanout-physical.json
cmp integration/fanout/physical.json build/fanout-physical.json
```

Use a fresh output directory. Omit `--out` to keep only the JSON. In the retained directory, open `reference/report.html` and `fault/report.html` to inspect each capture and its follow-up. The saved netlist is the last mapping. Separate placement reports remain for all nine runs.

## Check all continuations

Run `python3 -B tools/phase_lab.py --pdr` from the repository root. It regenerates the issued drive and alarm, checks the browser ZIP and runs [a product machine](refine.py) using Yosys and ABC. Each of 240 state and input combinations must select the correct successor and pin word. The Icarus fixture proposes the 52 additional input choices that collapse onto the 188 listed transitions. The script checks exact projected set equality and every representative drive.

The miter forces one initial reset. On every subsequent tick it checks the control tag, legal state range, pins, three original user outputs, valid, alarm and the sticky state before the edge. Its independent sticky update includes the new hit or clears on reset. Later resets and all three stimulus bits are unconstrained. Changing one initially omitted drive's destination or omitting the hit at 7 must produce a counterexample. In the [Linux run](https://github.com/nazeeh111/WireWitness/actions/runs/53064377155) ABC reported frames 2 and 4, respectively.

This unbounded result concerns the binary synchronous product constructed by Yosys and solved by ABC. The AnTT proof uses the explicitly quoted graph. The graph expansion, HDL semantics, AIG lowering and ABC verdict remain separate trust boundaries. The three user outputs omit the payload. The fixed source byte, FIFO depth and wrapper matter.

## Sources

[Dan Gisselquist’s upstream broadcaster](https://github.com/ZipCPU/wb2axip/blob/2e8d3bc2d26ddc33d1881022a2a2b9d3f0c16b9b/rtl/axisbroadcast.v) and [skid buffer](https://github.com/ZipCPU/wb2axip/blob/2e8d3bc2d26ddc33d1881022a2a2b9d3f0c16b9b/rtl/skidbuffer.v) retain their original copyright notices for Gisselquist Technology, LLC, 2019–2025, and [Apache 2.0 license](../../LICENSE). The [synchronous FIFO](../stream_fifo/sfifo.v) is dedicated to the public domain in its header. All three are unmodified from the [same pinned revision](upstream.json).
