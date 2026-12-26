# Follow a pulse across the clocks

[Open the pulse lab](https://nazeeh111.github.io/WireWitness/loss.html) · [Download for offline use](loss.html) · [Install](install.md)

A request arrives without an acceptance at sample 4. Tap A carries that fact at sample 5 and tap B at 6. The monitor has until sample 9 to report it.

Both recordings below retain **one bit every clock**. In the second recording both copies of the *same* event disappear. The alarm stays low even though its timing flag is high.

| Recorded in Icarus | Sample 5 | Sample 6 | What the probes establish about sample 4 | Alarm at 9 |
| --- | --- | --- | --- | --- |
| [Fixed lane](../integration/erasures/fixed.vcd) | B carries event 3 | B carries event 4 | Denied, first known at 6 | 1 |
| [Switch once](../integration/erasures/switched.vcd) | B carries event 3 | A carries event 5 | Either value still fits the entire trace | 0, missed |

In the lab, choose **Keep tap B at 6**. The answer changes even though the recorder has the same width. Click individual tap cells to try other masks. The **Known** trace comes from a second monitor with the same tap wiring, replaying the recorded data in Icarus. For the switched recording, the alarm and Known are both zero at 9. The low alarm is inconclusive. The original fixed lane produces two ones. Edits calculate a new example in the browser. The two recording presets use simulator values and archived diagnoses.

## Build the monitor

These commands use the source checkout. For the packaged CLI, replace `./ww` with `wirewitness`. Use fresh output paths.

```sh
./ww init trial --example denied
./ww allocate trial/project.json --pipeline --delay 5 --history 2 \
  --erasures 1 --data-bits 4 -o monitors
./ww allocate trial/project.json --replay monitors --data-states 15
```

Open `monitors/report.html`. The [RTL](../src/wirewitness/examples/denied.sv) shifts `request && !accept` through three existing registers, initially `101`. The event itself is free. The early group exposes ages 1 and 2 for 7. The late group exposes ages 1 and 3 for 11. Both expose the same age 1.

| Data capacity | Minimum probe price | Tap ages used | Extra RTL storage including phase and sticky |
| --- | ---: | --- | ---: |
| 1–7 states | Infeasible | — | — |
| 8–15 states | 18 | 2 and 3 | 7 flip-flops |
| 16 states and up | 7 | 1 and 2 | 8 flip-flops |

The two monitors each use two data wires and two presence wires. Buying a group grants access to all its signals. The circuit connects only the pins it uses. Prices come from the project. Optimize this charge separately from routed area.

The reset edge is followed by active sample 0. Sample just **before** each rising edge. History 2 means the first owed event is at sample 2. Delay 5 means the first valid answer is at sample 7. The sticky output before an edge reports earlier valid alarms. Clear must span a rising edge at startup and whenever the design resets. An asynchronous reset pulse between edges could invalidate the observed copies.

### Wire it up

Choose one matching pair of files, for example `b4-monitor.sv` with `b4-attached.sv` and the original RTL, or `b4-monitor.sv` with `b4-instrumented.sv`. The former observes named design ports. The latter includes the flattened design and exposes internal signals to the monitor. Use fresh module names or separate builds for different plans.

Drive `ww_present[i]` on either wrapper, or `present[i]` on the standalone monitor, high when `probe[i]` carries its true binary value. The comment on each probe in the monitor names the physical signal and its age. Packed bits follow signal-label order, which can differ from age order. Clear, presence and data use the same sample. The wrappers leave acquisition of the presence flags to the integrator.

For each owed event at time `u ≥ H`, at least one of the selected copies must be present at its own arrival time `u + age[i]`. Missed data on the other lanes may be arbitrary. The monitor carries the earliest available value and overwrites it on a later valid copy. No mask history is stored. **Valid means the deadline has arrived.** This circuit does not detect a violation of the delivery assumption. A failed sensor that silently supplies a wrong bit, a missing clock or a delayed validity flag is outside the model.

### Distinguish a clear result from a missed sample

If the delivery assumption can break, keep the same lanes and generate a [monitor with a known bit](qualify.md). It reports an unknown result when every selected copy of a due event is absent. This costs extra memory because a pending event now has three possible readings.

### When the input has a long history

[Open the long-delay planner](https://nazeeh111.github.io/WireWitness/deep.html) or use [the offline copy](deep.html). Choose **2¹²⁷ − 1**, then **2¹²⁷**. The price drops from five to one. The first choice retains the age-127 tap and needs only 96 data bits. Allowing exactly one more code makes it possible to keep the earlier sample in a 127-bit reporter instead. Download the project and [replay either choice](../integration/erasures/deep/replay.md).

The [128-stage OpenTitan study](../integration/erasures/deep/README.md) varies the loss budget from zero to three. At a 127-clock deadline, the two designs tolerating one missing copy use 96 or 127 data registers. The cheaper probe menu requires 31 more registers. A separate induction checks the three redundant installations against the original filter.

The study also shows why every reset must reach an edge. A pulse between samples 40 and 41 clears the filter's delay line. The reporter misses that reset and still expects the old data. At sample 134 a late zero overwrites a correctly received one, even though `valid` remains high. Hold reset across a rising edge to restart both histories.

## Diagnose a recording

```sh
./ww scan trial/project.json integration/erasures/switched.vcd \
  --from-allocation monitors --plan b4 \
  --tap-bus top.tap --present-bus top.present \
  --clock top.clk --reset-net top.reset --skip 1 --anchor reset \
  --at 4 -o finding
```

Open `finding/report.html` or read `finding/timeline.csv`. Run the same command with `--replay finding` in place of `-o finding` to reconstruct the pin order, verify the allocation and replay the scan.

The lab's reference signal comes from the original RTL. This scan receives only the two flagged taps. Neither the source event nor the alarm is given to the decoder. The testbench deliberately inverts the payload on missing lanes. A zero, X or Z presence flag suppresses the sample. A high flag with X or Z data still leaves the value unknown.

The `delivery` column audits the flags independently for each source event. A complete set of arrivals is `received` if any copy was marked present, `lost` if all flags were zero, and `uncertain` otherwise. The last few events are `pending` when the end of the recording cuts off their possible arrivals. A pending event can already have a definite verdict. No delivery assumption is used to conclude an event's value. The CLI with a checked plan and `--anchor reset` reports the first affected alarm deadline in the capture if the monitor shared that reset. This excludes startup events and alarms due after the last recorded edge. An independently rearmed monitor can have different deadlines.

For event 4, each of four individual readings would resolve the switched capture. They are `lost` at 4, `stages[0]` at 5, `stages[1]` at 6 or `stages[2]` at 7. The list includes signals outside this purchase for planning a follow-up capture. If you have a trace already masked with X, use explicit `--probe NET=PATH` mappings with `scan --pipeline`. This omits the separate flag audit.

## Bring another design

Use the [project format](projects.md) with `start` set to `reachable`, a declared reset, and a current-cycle event. The event may be a derived Boolean expression. Every offered bit must be that event or an unconditional, positive copy on one shared register chain. Both binary event values must be independently realizable under the assumptions on each active edge. Assumptions and the event use at most 128 primary input bits. Every stage needs a fixed sampled reset value.

Choose `--pipeline` for this specific model. Omit `--erasures` when the pins always work. The ordinary allocator can handle state-dependent or gated behavior at smaller scales. A failed match, timeout or resource limit is inconclusive. Only a checked collision or memory bound rules out a design. The pipeline path supports up to 512 stages, delay and history up to 512 each, 512 tap bits, 256 groups and 64 distinct implementations. A continuous capture maps up to 128 pins. Other size and proof-work limits can bind earlier.

Try the [JPEG and CORDIC experiment](../integration/transport/README.md) for a real 127-cycle deadline. Its controls show how a flush or a stall can break the copy assumption.

The monitor can rearm independently from an arbitrary binary shift-register word. The price proof still uses two runs starting from the quoted reset vector. The scanner uses the anchor from the capture. The delivery column includes all complete diagonals, including launches before H, so an audited loss need not correspond to an owed alarm.

## Reproduce the evidence

```sh
python3 -B integration/erasures/run.py --out build/missing --compare
python3 -B tools/loss_lab.py --replay
python3 -B tools/deep_lab.py --replay
make pipeline-proof
make erasure-proof
```

The first command additionally needs nextpnr for the standalone routes. It compares the original, source attachment, flattened installation and a separate observer with corrupt payloads on absent lanes. The two lab commands recheck the downloadable bundles. The last two need [both pinned AnTT checkers](install.md). They check four intact-tap examples and five with erasures. These include the pulse lab’s decoded purchase, exact sparse labels and monitor equations. File digests link that example to the native transcript. Read the [method and proof boundary](../benchmarks/pipeline/README.md) before using any result as a design guarantee.
