# When could you first know?

At sample 2 an AXI stream is stalled. The trace loses input valid. Did another beat enter the temporary register? At sample 5 the receiver accepts the old output. If the buffer has another beat, output valid will still be high at sample 6.

[Open the interactive recording](https://nazeeh111.github.io/WireWitness/scan.html) or open [scan.html](scan.html) offline. Choose **Stop at 5**. Both answers fit. Select **Two histories** to see the missing values in two legal executions. Return to **Capture** and choose **See sample 6**. Try **0**, **?** and **1** under **Change one reading**. Each selects a separately checked recording. Only the downstream valid bit at sample 6 changes among their sampled observations.

For a recording made with `ww allocate`, use `--from-allocation BUNDLE --plan s3 --tap-bus PATH` with the plan name and packed wire path from your design. [Try two recordings of the same pulse](allocation.md#use-the-hardware-and-the-captured-bus) to see how one extra history wire can recover a lost input. The plan identifies the sampled bus. The target of `--at` stays in event time.

The example calls the event a spill. Using the skid slot is normal behavior. The CLI uses `failure` for a true event even if the engineer is counting a perfectly legal operation.

For a pipeline recording with missing samples, supply `--present-bus` as well as `--tap-bus`. The [pulse lab](pipeline.md#diagnose-a-recording) reconstructs the physical age of each bit from the allocation. It reports missing or uncertain delivery separately from what the waveform establishes about the event.

For a monitor built with `ww qualify`, [check the four recorded flags](flag-audit.md) with `--from-qualification` and `--report-bus`. [Follow a single launch across three taps](https://nazeeh111.github.io/WireWitness/scan.html#flags) and find the recorded Known bit that conflicts with the marked taps. Add `--single-flips` to [list every single-bit explanation](flag-audit.md#find-every-single-bit-explanation). Flag words never supply evidence for the event verdict.

## Try the actual evidence

From the repository root with [Yosys and the native Rattle checker](install.md), replay this example. It needs no Z3 search.

```sh
./ww scan integration/axis_scan/project.json integration/axis_scan/refill.vcd \
  --scope axis_bench.probe --skip 1 --reset-net axis_bench.probe.rst \
  --anchor reset --at 2 --replay docs/evidence/axis_scan/refill
```

To build a new report, include Z3 and replace the last line with `--anchor reset --at 2 -o build/spill`. Open `build/spill/report.html`. Replace the input with [unresolved.vcd](../integration/axis_scan/unresolved.vcd) and use a fresh directory to see all five options. Replaying any saved bundle needs the original project, capture, mappings, entry rule and target.

| Observation in the unresolved recording | What would establish that a beat entered at sample 2? |
| --- | --- |
| `s_axis_tvalid` at 2 | Read 1. The input offered a valid beat. |
| `s_axis_tready` at 3, 4 or 5 | Read 0 at **any one** of these edges. The skid buffer has no spare slot. |
| `m_axis_tvalid` at 6 | Read 1. Another beat was waiting behind the first one. |

In every row the opposite value rules out insertion. Each conclusion accounts for **all** executions fitting that recording. Use a deeper log, another instrument from the same run, or a signal you can recover exactly. Sampling a new execution can answer a different question.

## Scan your design

1. Use a [supported project](projects.md) with a reset, `"start": "reachable"` and zero `history` and `delay`. Name a Boolean `event` evaluated on each active edge. List available nets in `observed`. Live candidates also enter the menu of possible readings. Price and storage optimization belong to design-time planning.
2. Record every clock and keep the reset line. Map names by scope or explicitly, for example `--probe request=tb.input_valid --probe grant=tb.output_valid`. Explicit mappings replace the default set. Only named signal levels constrain the model. Other offered bits may still be proposed as useful measurements. A VCD alias cannot supply two distinct RTL wires.
3. Choose the entry domain and the sample to explain. Without `--at` the scanner prioritizes the longest finite delay, then an unresolved sample, then a detected event. The entire timeline is independent of this choice.

```sh
./ww track my/project.json -o build/control
./ww scan my/project.json tb.vcd --scope tb.dut --clock tb.clk \
  --reset-net tb.rst --skip 1 --anchor reset --at 20 \
  --from-track build/control -o build/capture
```

`--from-horizon DIR` can reuse the controller in a [delay frontier](horizon.md). This does not silently add purchased probes to a recording. Map the readings you actually captured with `--probe`.

With `--tap-bus PATH`, give the complete VCD name of the packed monitor input and supply the hardware bundle through `--from-track` or `--from-horizon`. The scanner rechecks the monitor and expands the bus from the rightmost bit using its actual physical pin order. A compact implementation can omit some of the planned live taps. A placeholder for an empty probe bus is not data. See [a complete simulation with a missing bit](../integration/dispatch/README.md).

`--from-track` reuses the transition relation and its proof trees. The checker revisits the plant claims. The previously chosen monitor and its cost play no role. Omit the flag to construct the table during the scan.

**Entry matters.** `--anchor reset` needs a measured reset asserted on the last skipped rising edge. The first retained sample follows it immediately. With the default `--anchor reachable` the trace can start in any control state reachable after reset. This admits histories of different ages. Use this mode when the scope began recording midway through a run. Both modes require inactive reset on retained edges. For asynchronous reset, pulses during the recording also invalidate the interval. `--skip` cannot erase an earlier measured partial reset. If the line asserted or became unknown in the skipped prefix, a subsequent skipped rising edge must already see it asserted. An ordinary clock cannot in general restore reachability. If the reset line is omitted in reachable mode, inactive reset is an assumption. Split a recording containing multiple resets.

`--anchor reset` uses **every possible reset state**. It checks the reset level on the skipped edge and discards the other readings there. For example, if reset loads a register from a data pin, a one on the first retained clock may still be consistent even if the skipped data pin was zero. The certificate binds the bytes of the entire recording, but the diagnosis concerns the retained segment.

For a wide recording, [`--independent`](horizon.md#already-recording-an-entire-data-bus) can share a transition across arbitrary words of verified input buses. Fresh scans choose this automatically when the structural lower bound exceeds the table limit. Replay retains your known readings in **both** concrete histories. See [a 71-bit AXI-Lite capture](../integration/axil_write/payload.md).

**Phase matters.** A sample sees values just before all changes at a rising edge's timestamp, even when the dump lists a data update before the clock. In [refill.vcd](../integration/axis_scan/refill.vcd) the clock and output valid change at tick 22000. The sampled value is still 1. X and Z on data pins are missing measurements. Clock gaps, ambiguous edge changes and selected named events are rejected. Correct probe wiring, a complete clock record and the [two-state RTL interpretation](projects.md#unknowns-during-rtl-import) remain assumptions.

A whole input or output bus in the project can expand into a signed RTL index. For example, an output declared `[-1:0]` has a bit called `pipe[-1]`. Packed replay uses that exact pin label. Manual `--probe 'pipe[-1]=tb.trace[0]'` mappings also accept a negative index on the final component. Name the whole vector in the project. Expression and generate-scope selectors still require nonnegative indices.

## Read the result

[The CSV](evidence/axis_scan/refill/timeline.csv) has one row per retained rising edge. Indices start at zero. `time` uses the VCD's own ticks. In the two hexadecimal masks bit 0 names the first tap in `report.json`'s `signals` array. A zero in `known_mask` means the corresponding bit of `observed_word` imposes no constraint.

- `online` uses readings through the row's own clock. `verdict` uses the complete capture.
- `clear` and `failure` mean all compatible paths agree. `decided_at` is the first sample that forced that answer. `delay` is the number of additional clocks. A blank decision means no such clock in this trace.
- `ambiguous` means there are two legal executions with opposite event values. It leaves open what another sample might reveal. For a delayed answer the two paths end immediately before the decisive sample. For a still ambiguous answer they include every sample.
- `inconsistent` invalidates the **whole** capture. Inspect `first_conflict`, the first index with no compatible prefix. Earlier online results describe shorter recordings only. Check the scope, reset, phase, assumptions and RTL revision before diagnosing the device.
- `single_reads` counts the tap and sample positions that would decide either way in the last ambiguous prefix. `nearest` lists up to 32, with earlier samples first on ties. `failure_if` states the value that implies the event. A count of zero leaves the possibility of combinations of readings. A null count means the question did not arise.

For a single finite window with a priced same-run menu, [`ww resolve`](readings.md) can compute a minimum-cost fixed set and a worst-case optimal adaptive policy. To synthesize hardware for **future** executions, use [`ww track`](tracking.md) or [`ww build`](projects.md). A delay observed on one trace is no guarantee on future executions.

## How one reverse pass finds the deadline for every row

Let `F[i]` be the set of possible states just before sample `i` after matching all earlier samples. Each table row carries the source, word, event, destination and an input witness. A row fits when it agrees on every known bit. The forward pass computes `F[i+1]` by following such rows from `F[i]`. If the set becomes empty the capture contradicts the model.

For event value `b` at sample `i`, define `H[i,b]` as the greatest **exclusive end** of a compatible prefix that includes this event value, defaulting to `i` when the value is impossible even now. These are `clear_end` and `failure_end` in the CSV. At least one horizon equals the capture length `T` on a consistent run. When both equal `T`, ambiguity persists. Otherwise the shorter horizon is the first decisive **sample index**. In the example the two ends at sample 2 are 6 and 8. The clear path matches samples 0 through 5 and fails at 6.

For each suffix start, the reverse pass tracks the states able to reach each possible end. Increasing the required end can only shrink this set. Retain the last end of each nonempty plateau. At most one set per control state survives, even on a very long capture. At each preceding edge intersect the two event-specific predecessor masks with the forward set **before** merging equal unions. A value can disappear while the union stays unchanged. [The AnTT counterexample](../theory/hindsight/Lib.antt) is named `merge-trap`.

For the chosen ambiguous prefix, condition the two passes on each target value in turn. A single legal pair agreeing on a complete word rules out every one-bit reading at that clock. A differing word only identifies candidates. For each remaining clock, find all pin values occurring on clear paths and on event paths. A missing pin decides exactly when these two nonempty sets are disjoint. The exhibited difference alone gives no sufficiency guarantee.

## Prove a short capture in AnTT

This exporter accepts **explicit tables only** (`wirewitness.scan/1`). For a symbolic scan (`wirewitness.scan/2`), including an automatic projection, use `ww scan --replay`. The general [input-substitution theorem](verification.md#independent-payloads) is separate from a quotation of your recording.

Run two checks on a small capture. First replay it with `ww scan --replay` against the original RTL and VCD. Next use the same saved directory as an argument to [the quotation tool](../tools/check_scan_quote.py). This second check takes the projected transition table, sampled words and reported answers as the mathematical problem.

```sh
# Readable source only. No checker is invoked.
python3 tools/check_scan_quote.py docs/evidence/axis_scan/refill --emit build/refill.antt

# Check both kernels with the pinned Linux AnTT tools and standard library.
python3 tools/check_scan_quote.py docs/evidence/axis_scan/refill \
  --keep build/refill-objects --out build/refill-proof.json
```

For your own scan substitute `build/spill` or another bundle path for `docs/evidence/axis_scan/refill`. Keep proof outputs outside that directory. Use fresh paths. [Installation](install.md#community-bootstrap) covers the pinned tools. The proof scripts and library sources ship in the checkout and Linux archive.

The generated statements bind the online and final answers, both exclusive ends, the first deciding index, the focus and the boundary of the compatible prefix. On a compatible capture with an initially ambiguous focus the additional claims cite the actual rows of the opposing histories and check the entire matrix of missing readings, including positions beyond the nearest 32 displayed. An omitted unknown bit must have a value shared by opposing histories. A recommendation must determine the event in **both** directions. The final statement checks the reported sample, pin index and polarity against a traversal of this matrix in increasing distance from the focus, stopping after 32 entries.

The exporter accepts up to 16 states, 64 moves, 128 tap bits and 32 samples. The product of those four sizes must be at most 150,000. Each of `scan.json`, `report.json` and `timeline.csv` may occupy up to 2 MiB, with a 1 MiB manifest. Larger captures can still use native replay. The proof covers sample indices. Physical times, parser behavior, the mapping of bits to wires and the translation from the RTL remain separate obligations.

## What you can check

- [Rattle](../kernel/src/main.rt) checks the plant witnesses and coverage, plus the [local Boolean transfer questions](../src/wirewitness/scan_transfer.py). Repeated requests with identical inputs reuse the same checked result. If a direct transcript would exceed the transfer limits, the host tries to cover groups of requests with one checked question whose inputs can vary. All answers stay fixed. The [FIFO study](../benchmarks/scan/README.md) describes this fallback. The transcript alone does not bind a VCD to RTL. Replay regenerates the requests and reports.
- [AnTT](../theory/hindsight/Lib.antt) proves the mathematical recurrence over finite paths, including dead ends, the first contradiction, decision delay and the two orientations of a decisive reading. [Four concrete AXI quotations](evidence/axis_scan/antt.json) check the timelines, boundaries, opposing paths and recommendations for the displayed recordings. Run `make check-logic` and `make scan-proof` with the pinned Linux tools.
- The [independent experiment](../integration/axis_scan/README.md) compares against every eight-edge input history of an unmodified RTL skid register. This is simulation evidence. [The proof boundary](verification.md#whole-capture-diagnosis) includes RTL translation, sampled names and timing, quotation and the host's compressed traversal.

The scanner accepts up to 32 MiB of VCD, 250,000 retained edges, 128 tap bits, 64 control register bits, 128 reachable states and 4,096 distinct moves. Transfer construction has separate limits on tap and move combinations, 8,192 distinct transfers and 5,000,000 words of local obligations. Any one can bind first. A limit gives **no verdict**. Up to 4,096 samples get an offline interactive report. Larger captures retain the CSV, JSON, proof and manifest.
