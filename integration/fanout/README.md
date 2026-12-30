# One broadcast, two independent sinks

Can output 0 accept a beat while output 1 also has data but cannot advance? Four handshake pins suffice. In display order they are `valid1 valid0 ready1 ready0`. The event is `1101`. With one shared input and two initially empty FIFOs, the words `1000` through `1011` occur only after this event. Those words describe a backlog at output 1 alone. A sticky bit already set cannot expose an extra firing on any of them.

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

## Sources

[Dan Gisselquist’s upstream broadcaster](https://github.com/ZipCPU/wb2axip/blob/2e8d3bc2d26ddc33d1881022a2a2b9d3f0c16b9b/rtl/axisbroadcast.v) and [skid buffer](https://github.com/ZipCPU/wb2axip/blob/2e8d3bc2d26ddc33d1881022a2a2b9d3f0c16b9b/rtl/skidbuffer.v) retain their original copyright notices for Gisselquist Technology, LLC, 2019–2025, and [Apache 2.0 license](../../LICENSE). The [synchronous FIFO](../stream_fifo/sfifo.v) is dedicated to the public domain in its header. All three are unmodified from the [same pinned revision](upstream.json).
