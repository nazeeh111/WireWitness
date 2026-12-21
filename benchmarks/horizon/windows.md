# Paying for history on a live bus

Start with [the six-project explorer](https://nazeeh111.github.io/WireWitness/horizon.html). Choose **OpenTitan · input filter** and keep the deadline at zero. The recorded output, reset, costs and event are identical in all three views. Only the information available to the monitor changes.

| Available information | Cheapest immediate decision | One clock later |
| --- | --- | --- |
| Every reading from reset | 4, watch the raw input | 2, watch the stored bit |
| A fixed window beginning anywhere reachable | 6, watch both and keep three earlier input samples | 2, no earlier samples |
| Target and later clocks only | Hidden even with both probes | 2, no earlier samples |

The readout after one clock uses **two consecutive samples** of the stored bit. It needs no sample before the target and still stores one bit between the target and report. The comparison illustrates three distinct costs. Live pin price, lookback in clocks and data flip-flops are different quantities.

## What the measurements cover

This is a follow-up on [the delay experiment](README.md). We knew the [profile results](window_protocol.json) before this measurement. The [Linux run](https://github.com/nazeeh111/WireWitness/actions/runs/50700691039) recorded [all trials, proof counts, file digests, peak allocation estimates and tool versions](window_results.json). The command below rebuilds eight RTL projections from source, measures search on their transition tables and exports seven implementations. Use [the measured revision](https://github.com/nazeeh111/WireWitness/tree/58c45f1383343a6767cb4d5fbb9ba1286163df60) for the original discovery code and the [pinned tools](../../docs/install.md).

```sh
python3 benchmarks/horizon/window_study.py --out build/windows
python3 benchmarks/horizon/check_filter_window.py build/windows --out build/filter-window
python3 benchmarks/horizon/test_windows.py
python3 benchmarks/horizon/check_windows.py
```

For just the filter exports append `--filters` to the first command. Compare `build/windows/measurements.json` with `study` and `build/filter-window/results.json` with `simulation` in the raw file. The latter contains the digests of the files consumed by Icarus. Runtime, memory, the checker executable and transcript identities can vary with the build. Counts and semantic comparisons are checked within the experiment.

### Eight designs and profiles

Each entry gives the minimum price followed by **H**, the shortest lookback among the cheapest purchases. A dash denotes an impossible decision. A repeated result applies to the remaining eligible deadlines.

| Profile | D = 0 | D = 1 | D = 2 | D ≥ 4 |
| --- | --- | --- | --- | --- |
| [AXI-Lite](../../integration/axil_write/) | 5 / 0 | 2 / 0 | 2 / 0 | 2 / 0 |
| [AXI skid](../../integration/axis_scan/) | 6 / 0 | 2 / 0 | 2 / 0 | 2 / 0 |
| Skid, downstream only | — | — | — | — |
| [Eight-entry FIFO](../../integration/stream_fifo/) | 3 / 0 | 3 / 0 | 3 / 0 | 3 / 0 |
| [OpenTitan](../../integration/filters/), bypass permitted | 6 / 3 | 2 / 0 | 2 / 0 | 2 / 0 |
| OpenTitan, enabled | 4 / 3 | 0 / 0 | 0 / 0 | 0 / 0 |
| [Dispatch](../../src/wirewitness/examples/dispatch.json) | 8 / 0 | 5 / 0 | 2 / 0 | 0 / 0 |
| [Pipeline alignment](../../src/wirewitness/examples/alignment.json) | — | 0 / 1 | 0 / 1 | 0 / 1 |

For all eight profiles D = 3 matches D = 2. The compiler checked 808 native obligations across the eight curves and 1,017 across the implementations, counting reuse. Each implementation was replayed and checked with Yosys and Icarus. The two independent references agreed on all 904 combinations of purchase, history and delay up to stabilization on the eight models. Their common input is the compiler’s live transition relation. This comparison cannot detect a mistaken RTL translation.

The [independent small-system test](check_windows.py) covers 8,214 two-state projections plus 256 weighted examples. It compares 17,518 deadline answers with the state-set method, including minimum history and membership among tied optima. It checks 6,124 uses of opposing executions and 639 secondary lower bounds. The 150 empty projections are checked only for eligibility. This test exercises discovery in Python. The native rejection checks on actual circuits are [separate](../../tests/test_history.py).

### Synthesized monitors

| Monitor | Price | H | Data bits | LUT4 | FF including startup and sticky |
| --- | ---: | ---: | ---: | ---: | ---: |
| AXI-Lite now | 5 | 0 | 0 | 5 | 1 |
| AXI-Lite after one clock | 2 | 0 | 2 | 6 | 4 |
| Filter now, either profile | 6 or 4 | 3 | 3 | 8 | 6 |
| Filter after one clock, either profile | 2 or 0 | 0 | 1 | 4 | 3 |
| Pipeline after one clock | 0 | 1 | 2 | 6 | 5 |

These are standalone Yosys iCE40 estimates. On AXI-Lite, fewer probes cost more logic and state. There is no place-and-route timing or physical board measurement in this study. The [earlier delay study](README.md) includes timing estimates on a separate implementation set.

The [filter bench](filter_window_tb.sv) drives both the original and instrumented RTL. It tests every legal startup prefix through five active edges and all legal five-edge continuations from each of 16 stored states. A counter in the bench changes the independent reference value after four consecutive opposite inputs. [Python](check_filter_window.py) separately predicts the aggregate counts. For each sample the bench checks external outputs and the detector, including warm-up, reset and sticky timing. The enabled cases also exercise the wrapper.

| Per observer | Reset histories | Active samples | Stored rises | While bypassed | Immediate reports | One-clock reports | Pending at reset |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Bypass permitted | 17,749 | 202,980 | 9,872 | 840 | 9,872 | 9,536 | 336 |
| Always enabled | 575 | 6,402 | 309 | 0 | 309 | 298 | 11 |

All differences in alarm counts came from the **last sample before a sampled reset**. A delayed detector owes no answer after reset. The counts include state preparation and repeated prefixes. They measure coverage of this finite test. They do not estimate field event rates. An incorrect gate suppressing the alarm while bypassed failed for both delays. Hold enable low, supply four highs then a low. Storage rises at sample 3 while the visible output simply echoes the input. Neither the proof nor the bench here permits a reset pulse that misses the sampling edge.

## Search time and memory

The [study](window_study.py) starts each search with the same explicit indexed moves, reset image, free mask and priced masks in memory. It measures CPU and elapsed time over nine repetitions, rotating the method order. Garbage collection runs before each timing. One warm result supplies the expected curve. A separate `tracemalloc` pass measures Python allocation peaks. Neither the timers nor those peaks include RTL importing, native checking or hardware tools. The outer run records process high-water marks separately. They include the hardware work and cannot be attributed to a search method.

- [Paired layers](pair_layers.py) adapts [Liu et al.](https://doi.org/10.1016/j.automatica.2020.109291) and [Zhang and Giua](https://arxiv.org/pdf/1910.13768#page=12) to synchronous steps with an opposed event on one transition.
- [State sets](windows.py) keeps maximal sets of possible states per word length in either direction.
- [WireWitness](../../src/wirewitness/horizon_graph.py) searches for changes in the minimum price and the shortest history at that price. It produces concrete paths, rank tables and suggested charges. Native proof construction and checking are timed outside this comparison.

Both references construct a table per distinct projection, enumerate every purchase, then query each delay through their common stabilization limit. The compiler directly returns intervals, including one optimal plan per interval. The references also return all ties. These are three complete implementations of the same price and history calculation with different extra outputs. This experiment does not measure the authors’ software.

| Median CPU time in milliseconds | Paired layers | State sets | WireWitness |
| --- | ---: | ---: | ---: |
| AXI-Lite, 64 purchases | 41.512 | 15.175 | 21.461 |
| Filter, bypass permitted | 1.400 | 1.157 | 7.587 |
| Dispatch | 6.090 | 4.622 | 11.666 |
| FIFO | 0.603 | 0.322 | 0.577 |
| Ten-position ring | 1.153 | 20.710 | 1.304 |
| Twelve separate required pins | 53.348 | 93.495 | 1.076 |

**Negative result for the initial implementation.** On all eight RTL profiles at least one reference used less CPU for discovery. With only a few candidate groups, enumeration is a strong baseline. The rank implementation allocated about 1.0 MB of traced Python objects on AXI-Lite, against about 0.13 MB for the set method. These measurements include the work of proposing witnesses, before proof construction. On that design the separate native step alone took approximately 152 ms.

**Two different scaling limits.** A ring position carries a hidden bit. Wrapping around replaces it with the current input. Ten positions yield 1,024 incomparable maximal images, costing the set solver about 3.7 MB in traced allocations. Conversely, on the required-pins family each individual pin distinguishes one event from the all-zero case. The correct answer is all pins. The references enumerate 4,096 purchases at twelve pins. We explicitly skip them above that point. The rank search used 97 products and 79.326 ms of median CPU time at 96 pins. This favorable one-state construction says little about difficult weighted covers. The larger synthetic cases compare algorithms without native proofs.

The `last` control has two legal clocks and can report the second event for free. Delaying one clock forces it to report the first, which costs two. At the next deadline there is no target. In the `split` control a single opposed edge separates two repeatable idle regions. Rejecting only cycles through an opposed edge would miss this permanent ambiguity.

### Compact products in the release candidate

A fixed window can start in any pair of reachable states. The [revised search](https://github.com/nazeeh111/WireWitness/commit/05fa5a0fcb617c2a9096cb4f2a62bd2de0c61ba8) numbers each ordered pair once, keeps projected effects in integer adjacency lists and looks up physical input moves only along returned witnesses. It preserves the order of both executions. A pair that swaps its two states every step needs two steps to close. The move reader checks the event tags again at the marked edge because the same endpoints can admit both agreeing and disagreeing events.

The [repeat on Linux](https://github.com/nazeeh111/WireWitness/actions/runs/50704047737) used the same protocol. The [raw second run](window_compact.json) reproduces every original price, attainable tie at the shortest history, all eight proof transcript hashes and the seven monitor digests. Both hardware simulations under both enable policies returned identical counts. These are separate jobs on shared runners, so the differences include machine and load effects. Compare methods within the same job.

| CPU median, ms | Paired layers | State sets | Compact product | Peak traced bytes for compact product |
| --- | ---: | ---: | ---: | ---: |
| AXI-Lite | 52.497 | 18.944 | 5.401 | 178,004 |
| Filter, bypass permitted | 1.829 | 1.453 | 3.755 | 169,304 |
| Dispatch | 7.474 | 5.750 | 5.383 | 360,940 |
| FIFO | 0.793 | 0.381 | 0.313 | 38,952 |
| Ten-position ring | 1.604 | 25.107 | 0.724 | 148,872 |
| Twelve required pins | 70.927 | 121.555 | 1.269 | 60,312 |


Of eight RTL profiles the compact search had the lowest median CPU time on three. At four required pins paired layers still won, 0.239 ms to 0.346 ms. At 96 pins the compiler alone took 51.460 ms and 1,270,196 traced bytes. Neither experiment includes a physical board. See the [concrete proof of the filter optima and two generated monitors](../../docs/verification.md#an-implemented-opentitan-window-from-reset-to-sticky).
