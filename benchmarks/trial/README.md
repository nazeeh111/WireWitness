# What does sticky save?

The AXI skid buffer has 16 reachable combinations of its four control pins. An unrestricted combinational alarm could be wrong on exactly one combination. Reading the raw alarm alone requires 16 samples. An already available sticky output reduces that to **four direct samples**, at the same 21 clocks. Even if we read sticky after every edge of every possible drive, **15 wrong truth tables** agree with the reference.

The [prefix cover study](prefix.md) separately measures the lower bound for total readings on 10,192 small graphs and target combinations, including cases where the original packing is loose.

[Single-word prices](capacity.md) bound how much a reading can reveal. The same calculation suggests a drive and a clock proof. See the 127-word graph, small exhaustive controls and examples where the bound is loose.

[How short can a follow-up test be?](phase.md) The two-phase comparison reports all 103 broadcaster budgets, all 85 budgets on a separate SPI task and a counterexample. It keeps the original results alongside a post hoc correction.

For the inverse question, [identify a trigger from incomplete measurements](identification.md). Recovering a whole table can take more readings than testing a single reference. The comparison includes adaptive queries, legal drive lengths and a case where bounded search stops early.

[How much can the follow-up cost?](entry.md) compares measured captures across releases, every pair of retained readings on the three external labs and a new two-sink broadcaster. The held-out graph remains difficult.

## Independent results

Each pair is **direct alarm readings / clocks**. Minimize direct readings first, then clocks including the mandatory first clear and every later clear. A direct reading sees the alarm just before an active edge. A sticky reading sees the updated latch just after it. The mixed test permits any number of sticky readings at zero cost. The direct-only baseline also chooses when to sample and can skip arbitrary edges. It has no access to sticky.

| Original circuit | Icarus rows | Mixed, conjunction | Direct only, conjunction | Mixed, Boolean | Direct only, Boolean |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Mailbox](../../src/wirewitness/examples/mailbox.sv) | 8 | 0 / 5 | 4 / 5 | 0 / 9 | 8 / 9 |
| [Phase scheduler](../../src/wirewitness/examples/phase.sv) | 16 | 0 / 6 | 5 / 6 | 0 / 9 | 8 / 9 |
| [ZipCPU FIFO](../../integration/stream_fifo/sfifo.v) | 36 | 0 / 11 | 3 / 11 | 0 / 12 | 4 / 12 |
| [Round-robin arbiter](../../integration/arbiter/arbiter.v) | 2,048 | 0 / 6 | 5 / 6 | 0 / 11 | 10 / 11 |
| [AXI skid buffer](../../integration/axis_scan/axis_register.v) | 16 | 1 / 7 | 5 / 7 | 4 / 21 | 16 / 21 |
| [Reserved outputs](../../examples/trial/reserve/reserve.sv) | 28 | 1 / 9 | 3 / 5 | 3 / 11 | 5 / 11 |
| [Overlapping faults](../../examples/trial/coverage/coverage.sv) | 16 | 2 / 5 | 3 / 5 | 7 / 10 | 9 / 10 |

Time and access can conflict. On the reserved-output circuit, minimizing direct readings for conjunctions buys the one sample that covers several faults. Reaching that word takes nine clocks. A direct-only test with three reads finishes in five. The [raw results](reference.json) include witnesses, graph hashes, reachable words, survivor counts and search effort. These seven designs are a fixed regression set. They were available during development.

**AXI inputs are unconstrained at the pins.** The test driver may drop upstream valid during a stall or assert valid on the first ordinary cycle. These are the [original project](../../integration/axis_scan/project.json) assumptions. Do not use those test vectors as a bus compliance test. The results assume binary settled signals, a trusted shared reset and sticky latch, no feedback, and a deterministic combinational alarm. “Conjunction” allows any AND of signed pin literals, including constants. “Boolean” allows any truth table on the reachable words. Counts distinguish behavior on that domain. The mixed search does not price sticky reads. The [compiler results](native.json) separately close a lower bound on **total** readings on each of these 14 cases. This leaves open the fewest sticky samples at a different direct budget. Physical timing and probe acquisition costs need separate measurements. See [the held-out width converters](../../integration/width_trial/README.md) for one such comparison and [a concrete gap](../../docs/drive.md#what-an-optimum-means) where the total-reading bound is loose.

## Reproduce

From the checkout root, run the first command with Python 3.10+ and Icarus Verilog. The second adds the [WireWitness installation](../../docs/install.md), including Yosys, Z3 and both Rattle programs.

```sh
python3 -B benchmarks/trial/run.py --compare
python3 -B benchmarks/trial/run.py --compare --native --receipts build/trial-native.json
python3 -B benchmarks/trial/audit.py --receipts build/trial-native.json
```

The comparison checks the two [producer identities](../../tools/trial_receipts.py) separately. The archive names the distributed Rattle binaries. The new run must name the actual installed binaries. This permits [both build modes](../../docs/install.md#reproducing-the-release-binaries) while still requiring identical transcript digests, test steps, proof counts, prices and hardware digests.

To keep a new independent result, replace `--compare` with `--out build/trial-reference.json` and use a fresh path.

1. [The benches](fixtures.py) reach each control state by a prefix from reset. They sample every control command there, including commands with identical effects. No internal register is forced. All 2,168 rows must give binary results and a closed, deterministic graph on the 36 chosen control states. Payloads are fixed in simulation. Sufficiency of the chosen control projection is an assumption of this oracle. The compiler separately checks its own projected transitions. The mailbox uses zero history. On the FIFO the two alarm inputs `i_wr` and `o_full` are both made available to isolate test scheduling from probe purchase.
2. [The reference](oracle.py) enumerates rival truth tables directly, with no WireWitness or solver imports. Dijkstra tracks the circuit state, sticky bit when observed and the set of still-compatible rivals. It explores every distinct command effect, a clear, and choices to read or skip the direct alarm. A direct reading that cannot eliminate a rival is dominated. Each search stops at its first settled empty set of rivals. It aborts after 380,000 distinct states.
3. For the 16-word Boolean case the search uses only the 16 single-entry mistakes. This relaxation supplies a lower bound. The selected test must also defeat all 65,535 wrong truth tables by separate simulation. Any survivor aborts the benchmark. For every family, `indistinguishable_by_sticky` separately counts wrong tables whose sticky levels agree on every reachable joint state. Resets return both latches to the known start.
4. With `--native` the runner invokes `ww trial` and `--replay` on each project and both families, checks the standalone transcript and requires the positive and negative EDA controls. It sends each returned command through the independent Icarus graph, compares all probe words, alarms and latch values, and tests **only the readings selected by the compiler** against every rival. It also checks the compiler’s example fault and both components of the stated optimum. The oracle and comparison are host checks separate from Rattle and AnTT.

### Reading a saved witness

In each reference result, `commands` contains one integer per ordinary edge and `null` for every reset. Bit zero corresponds to the first name in `commands_lsb`. The same convention applies to `pins_lsb`. `raw_edges` uses one-based clock indices counting clears. The mixed reference observes sticky on every ordinary edge. WireWitness can use fewer sticky readings and choose different commands at the same cost.

The RTL digests cover the original file bytes. The project digest covers the JSON presented to the CLI, before the mailbox’s command-line history override. The graph digest covers the initial control state, the ordered rows and the word width. A row stores the entering state, probe word, alarm, successor and input command. JSON digests use UTF-8 with sorted keys, compact separators and no trailing newline.

## Search cost

[Raw Linux samples](timing-linux.json) · [Native trial records](native.json) · [Audit script](audit.py)

| Design / family | Reads | Default ms | Priced ms | Reference ms | Host peak MiB |
| --- | ---: | ---: | ---: | ---: | --- |
| arbiter / boolean * | 2 | 7.43 | 47.05 | 55.85 | 22.6 / 23.5 / 23.1 |
| arbiter / cube * | 2 | 6.25 | 40.37 | 11.53 | 22.3 / 23.1 / 20.7 |
| axis_scan / boolean | 9 | 32.17 | 31.31 | 504.27 | 23.2 / 23.2 / 59.7 |
| axis_scan / cube | 3 | 17.02 | 16.39 | 14.56 | 21.1 / 21.1 / 20.6 |
| coverage / boolean * | 9 | 0.47 | 17.29 | 3.18 | 21.0 / 21.1 / 19.5 |
| coverage / cube | 3 | 31.47 | 30.95 | 6.49 | 21.1 / 21.1 / 19.4 |
| mailbox / boolean * | 2 | 0.16 | 16.96 | 2.28 | 21.0 / 21.1 / 19.5 |
| mailbox / cube * | 2 | 0.14 | 16.59 | 0.48 | 21.0 / 21.1 / 19.4 |
| phase / boolean * | 2 | 0.20 | 17.52 | 2.20 | 21.0 / 21.1 / 19.5 |
| phase / cube * | 2 | 0.18 | 17.17 | 0.72 | 21.0 / 21.1 / 19.4 |
| reserve / boolean | 5 | 16.99 | 16.94 | 0.25 | 21.1 / 21.1 / 19.4 |
| reserve / cube | 3 | 31.41 | 31.02 | 0.18 | 21.1 / 21.1 / 19.4 |
| stream_fifo / boolean | 2 | 18.45 | 18.69 | 0.17 | 21.1 / 21.1 / 19.4 |
| stream_fifo / cube | 2 | 18.44 | 18.47 | 0.14 | 21.1 / 21.1 / 19.5 |

Times are median search wall milliseconds. The three memory values are the largest worker peaks in MiB in the same column order. A star means the default search launched no child in any repeat. The timed code starts from the same sampled transitions for all methods. The reads column comes from the separate native run.

- **Default** tries a short walk when the disagreement groups are disjoint. Every ordinary edge must hit a fresh group. It looks at most 512 stored states ahead. Reaching the target immediately certifies the bound of one reset plus one edge per group.
- **Priced** skips that shortcut and asks Z3 for prices before A* search. Both versions include direct-access selection and can launch a solver for that step.
- **Reference** runs the independent Dijkstra search above.

On AXI Boolean, the default explores 4,413 states and the reference settles 142,626. The reference still beats both compiler variants on several tiny problems. For FIFO conjunctions, the priced search expands just 13 states against 30 for the reference, yet takes 18.47 ms against 0.14 ms. The savings in state exploration do not pay for the extra processes there. The samples establish these observations on one machine. They do not predict a general speedup.


```sh
python3 -B benchmarks/trial/run.py --compare --measure build/trial-timing.json --repeat 6
```

[The measurement run](https://github.com/nazeeh111/WireWitness/actions/runs/52142418889) used Linux x86-64, Python 3.13.18 and Z3 4.15.5. Each mixed search starts a fresh Python process. The order rotates by one method on each of six repetitions so that each method runs first, second and third twice per case. All 252 workers must reproduce the independent optimum and defeat every rival. The direct-only baseline is outside these measurements. `audit.py` checks the reference digest, sample counts, objective values, stable expansion counts, memory controls and printed table. A new timing run will vary.

- `ns` measures wall time in nanoseconds from model construction through drive reconstruction. This includes rival generation needed for Dijkstra, or Z3 startup, price checking and selection of canonical sticky samples for WireWitness. It excludes interpreter startup, imports, input decoding, Icarus sampling, RTL compilation and native checks.
- `replay_ns` measures a separate host cross-check. Each worker rebuilds the reference model and simulates all rivals on its selected readings. We also compare WireWitness's reported steps to the sampled graph. For AXI Boolean, generating and testing the 65,535 rivals **here** is essential to confirm the relaxed reference search met its lower bound.

### Memory controls

`host_before_bytes` and `host_peak_bytes` are absolute worker RSS high-water marks just before and after search. Both include the interpreter, imports and input. Replay runs after these measurements. Linux uses the current process image's [VmHWM](https://man7.org/linux/man-pages/man5/proc_pid_status.5.html), an approximate counter. macOS uses `ru_maxrss` in bytes. `rusage_peak_bytes` retains the worker's raw maximum RSS converted to bytes as a diagnostic. On Linux this can include the driver's resident pages inherited between fork and exec. [Linux preserves this maximum across exec](https://github.com/torvalds/linux/blob/v6.8/fs/exec.c#L990).

`child_peak_bytes` is the [waited-child maximum](https://man7.org/linux/man-pages/man2/getrusage.2.html) sampled after search. Workers start with no waited children. The reference launches none. The priced search launches Z3, potentially through a wrapper. The default search sometimes avoids it. The child figure includes launch overhead and can include pre-exec pages from the worker. Treat it as a launch measurement. It cannot isolate the solver's memory use, especially when it falls below the worker peak. Peaks can occur at different times and must not be added.

After the timed runs, `memory_control` repeats all three worker launches on a one-state graph while the driver holds a 64 MiB buffer. The three tiny searches must each report a host peak below the buffer size. Compare their `host_peak_bytes` and `rusage_peak_bytes` to see whether the legacy counter picked up the driver. In this run the launch counter was 130.0 MiB on the tiny problem, compared with 19.3–20.9 MiB for the worker images. The control can also fail on unusually large interpreter builds.

`expanded` counts visited search nodes including the successful one. The reference settles circuit/response/rival-set states. WireWitness expands states with pending obligations and a raw-reading budget. One expansion can cost very different amounts. The reference is limited to 16 legal Boolean words and eight conjunction pins. Neither the timings nor node counts measure end-to-end compiler speed.
