# Did the input settle while the filter was bypassed?

An engineer loses one input sample on a noisy line. The stored value starts low. Four highs in a row make it rise. A multiplexer can show either that stored bit or the raw input. Did the **stored** bit actually rise on edge 3?

These are [two unmodified OpenTitan input filters](https://github.com/lowRISC/opentitan/tree/0d96011f6405bb98cdacc6a09ce9250c2307eda5/hw/ip/prim/rtl). The [vector](vector.json) uses four samples. The [counter](counter.json) uses two bits with `thresh_i = 3` on every active edge. Both run with `AsyncOn = 0`. Reset is asynchronous and active low. The enable controls what you see. **Storage continues updating during bypass.**

**One clock short.** A separate [five-sample experiment](../../docs/allocation.md) asks whether a pulse fell just short of changing the stored value. Inspect the [paired recordings](https://nazeeh111.github.io/WireWitness/allocation.html), [replay instructions](near-miss.md) and [placed hardware](installed.md). The earlier experiments below use four-sample filters.

## Three recordings of the same question

A question mark means the probe lost that bit. Inputs are binary at the DUT. Read each column immediately before its rising edge.

```text
Sample             0 1 2 3 4 5 6 7
Input I            1 1 1 ? 0 1 0 1
Enable E           1 1 1 1 ? ? ? ?
Output O
  accepted         0 0 0 0 0 1 1 1
  rejected         0 0 0 0 0 1 0 0
  bypass           0 0 0 0 0 1 0 1
```

- In [accepted](accepted.vcd), `O6 = 1` when `I6 = 0`. The output must be showing storage. Only an acceptance at 3 could have raised it.
- In [rejected](rejected.vcd), `O6 = 0` could still mean bypass. At sample 7, `O7 = 0` while `I7 = 1`. The stored value must be low. That fourth high never arrived.
- In [bypass](bypass.vcd), output keeps echoing input. Either answer fits. Keep bypass active and alternate the input forever. Neither stored value will change, so both histories can continue with identical visible readings.

The first two decisions take **three** and **four** additional clocks. The third remains ambiguous. In each last ambiguous prefix only recovering `filter_i` at 3 decides both ways. In the separate `extra` case, the enable is known but the two final outputs are lost. Restoring either output or the missing input suffices.

**Can we drop the enable probe?** A follow-up repeats three scans with only I and O mapped. The accepted and rejected recordings keep their original deadlines. In `extra`, the deadline remains unresolved, but the useful readings change. A later output could be showing the current input, so neither lost output now guarantees a decision. Only `I3` suffices. Keep the enable recording if the plan relies on recovering one of those output bits.

## Reuse a monitor's evidence

Run from the repository root with [the native checker and EDA tools](../../docs/install.md). The project offers `filter_i` as the only free tap. Explicit probe mappings add the measurements actually available in this scope recording.

```sh
./ww track integration/filters/vector.json --async-clear --synth -o build/filter
./ww scan integration/filters/vector.json integration/filters/accepted.vcd \
  --scope filter_tb.probe --skip 1 --reset-net filter_tb.probe.rst_ni \
  --probe filter_i=filter_tb.probe.filter_i --probe enable_i=filter_tb.probe.enable_i \
  --probe filter_o=filter_tb.probe.filter_o --anchor reset --at 3 \
  --from-track build/filter -o build/settled
```

Open `build/settled/report.html`. The verdict `failure` means the event expression is true. This is a normal transition. Replace `accepted.vcd` with either other recording and use a fresh output directory. The scan rechecks the control table and uses all measured pins, even though the generated streaming monitor reads only the input.

## Why eight states suffice and seven cannot

The vector and counter projects have 16 and 14 reachable control states respectively. Both reduce to the same three-bit observer. Its state is the stored level and a count from zero to three of consecutive opposing inputs. On a fourth, change the level and reset the count. Emit the event only on a change to high.

Every state is reachable. Feed zero to three ones after reset to obtain the four low states. Feed four ones and then zero to three zeros for the four high states. A suffix of ones separates two low counts by making the larger one fire first. To distinguish two high counts, feed enough zeros to reset the larger one alone, then four ones. Four ones distinguish any low state from any high state.

Even an arbitrarily long fixed input window can fail. Start one path with four lows and the other with four highs. Append the same `01` pair as many times as needed, followed by `111`. Only the first path accepts a rising change on the final edge. The monitor must see every clock since reset.

## Results from the original RTL

[Two clean Linux runs](https://github.com/nazeeh111/WireWitness/actions/runs/50666705412) produced the same [measurement and proof fingerprints](results.json). The [second run](https://github.com/nazeeh111/WireWitness/actions/runs/50667915034) also checked the skipped-reset counterexample. The raw record includes the tool identities, each scan's timeline and native transcript hashes, all 16 fault frames, cell counts and four dual-kernel AnTT receipts. The local protocol predates the first filter import. The public record dates from after development and includes the follow-up projections.

| Original input filter | States | Projected moves | Tracker questions | Questions over ten scans |
|---|---:|---:|---:|---:|
| Vector | 16 | 64 | 130 | 1,532 |
| Counter | 14 | 56 | 114 | 1,389 |

All twenty scans matched the reference. The counts include repeated obligations. The two control models produced identical monitor bytes within each reset style. Either style mapped to **7 LUT4s and 4 flip-flops** in the standalone iCE40 synthesis. One flip-flop stores the sticky alarm. This gives no timing or placement result.

The AnTT checks cover the two projected tables and the `accepted` and `extra_io` examples named below. Both kernels checked all 18 statements with no reported axioms or native extensions. They do not prove Verilog source equivalence. The [holdout](protocol.json) fixes the thresholds and controller sizes. Neither source is a large datapath.

## Reproduce the comparison

```sh
make filters
make filter-proof
python3 integration/filters/audit.py --compare build
```

[The audit](audit.py) compares the full measurement and theorem records. It excludes only the outer hash of each newly generated scan manifest from the receipt comparison. That manifest also binds the local checker identity and the HTML. Native replay separately regenerates the bundle and verifies its manifest. To check the recorded hashes without EDA dependencies, run `python3 integration/filters/audit.py`.

The [protocol](protocol.json) fixes seven cases, sample phase, controls and predictions. These were chosen locally before running WireWitness on the filters. [The independent reference](filter_ref.py) needs only Python and Icarus. It enumerates all 65,536 input and enable trajectories of length eight. The [bench](filter_tb.sv) compares both stored levels before and after each rising edge. The reference event comes from the actual change across the edge. A separate run-length model checks all 524,288 samples.

The first active edge occurs at VCD tick 6. Edge 3 occurs at tick 24. At that timestamp the accepted recording changes the output to one. Its sample still reads zero because all readings use pre-edge values.

Each legal prefix extends to eight edges in this experiment. Intersecting the complete trajectories with each prefix gives the [expected timelines](expected.csv). Mask and value bits from least to most significant are E, I and O. The reference tests every missing bit in each focus's last ambiguous prefix. Cases ending in `_io` are post hoc projections of the same recordings onto two pins.

[The driver](check.py) checks both monitors, their memory transitions, all ten columns of each timeline, paired histories and every recommended reading. It saves and replays the native bundles, checks the generated monitors have identical bytes and simulates that hardware over the same histories. Add `--host-only` for the EDA and host checks alone. Those results are marked `unchecked`.

**Two controls matter.** The counter clears its count to zero on the first differing sample. Changing `thresh_i` to 2 accepts a three-clock pulse. That changes 39,680 rising-event samples across 27,392 trajectories. The separate [reset control](reset_tb.sv) applies four highs three times. The DUT rises on the last clock of each group. In the middle group a reset pulse wholly between rising edges clears the DUT but misses the monitor's synchronous clear. The observed alarm words are `0001`, `0000` and `0001`. Restoring a shared reset edge re-arms the observer.

With [`--async-clear`](../../docs/tracking.md#reset-between-rising-edges) the alarm words are `0001`, `0001` and `0001`. The hardware clears its memory on the pulse and catches the second transition. The native proof of the sampled table is identical across reset styles. The driver checks that identity, pulses both implementations, and repeats the sequential equivalence and mutation checks. A measured between-edge reset still makes the scanner reject the interval. Select a capture starting at a new sampled reset.

### Independent sequential comparison

With `--pdr`, the [Yosys and ABC driver](prove.py) checks each generated `ww_attached` against its original RTL. The [miter](miter.sv) compares the two filters with bypass disabled, then checks the bypass mux, unchanged output, valid, alarm and sticky bits with arbitrary input and enable sequences. It aligns the saved alarm with the actual rise between consecutive stored levels. One common reset edge precedes an arbitrary number of active clocks. Yosys uses `async2sync` for this edge model. Reset pulses between edges are outside the PDR property.

ABC PDR proved the four comparisons at clock edges. For each filter and reset style it produced a counterexample at frame 4 when the comparison counter used a threshold of 2 and at frame 5 for a silent alarm. Tying the wrapper enable to either constant failed at frame 1. The driver keeps the generated circuits, AIGs, port maps and ABC logs. The AIG backend may report the top-level inputs `i` and `e` as unconstrained. Both range freely at every step. This is an external sequential equivalence check.

### Check the projected models in AnTT

For the projected monitor tables, finite-window impossibility, memory bounds and two concrete scan reports, use the [pinned proof tools](../../docs/install.md) after the native run.

```sh
python3 -B tools/check_track.py build/filter-study/vector/track/track.json --out build/filter-vector.json
python3 -B tools/check_track.py build/filter-study/counter/track/track.json --out build/filter-counter.json
python3 -B tools/check_scan_quote.py build/filter-study/vector/accepted --out build/filter-late.json
python3 -B tools/check_scan_quote.py build/filter-study/counter/extra_io --out build/filter-missing.json
```

For a separate proof that reads the emitted [SystemVerilog cases](../../docs/evidence/restart/monitor.sv), use `make restart-proof`. The [two-kernel replay](https://github.com/nazeeh111/WireWitness/actions/runs/50679745668) includes a sticky alarm invariant and both actual and missed between-edge reset behavior. The [vector](../../docs/evidence/restart/vector.track.json) and [counter](../../docs/evidence/restart/counter.track.json) tables in that replay bind the same monitor. In the proof's short counterexample the first group has just one high. That differs from the three groups of four highs in the Icarus control above.

These simulation checks apply to the stated configuration. The native proof checks projected transitions, memory and the requested local scan obligations. Source translation, consumption of the trace and interpretation of the event remain [separate](../../docs/verification.md). No board measurements or behavior of a synchronizer are covered.

The [vector RTL](prim_filter.sv), [counter RTL](prim_filter_ctr.sv), [Apache 2.0 license](LICENSE) and [upstream notice](NOTICE) retain their original bytes. Source hashes appear in the protocol.
