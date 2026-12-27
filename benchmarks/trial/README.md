# What does sticky save?

The AXI skid buffer has 16 reachable combinations of its four control pins. An unrestricted combinational alarm could be wrong on exactly one combination. Reading the raw alarm alone requires 16 samples. An already available sticky output reduces that to **four direct samples**, at the same 21 clocks. Even if we read sticky after every edge of every possible drive, **15 wrong truth tables** agree with the reference.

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

**AXI inputs are unconstrained at the pins.** The test driver may drop upstream valid during a stall or assert valid on the first ordinary cycle. These are the [original project](../../integration/axis_scan/project.json) assumptions. Do not use those test vectors as a bus compliance test. The results assume binary settled signals, a trusted shared reset and sticky latch, no feedback, and a deterministic combinational alarm. “Conjunction” allows any AND of signed pin literals, including constants. “Boolean” allows any truth table on the reachable words. Counts distinguish behavior on that domain. There is no claim about arbitrary RTL, physical timing, minimum sticky reads or the price of tracing all these pins.

## Reproduce

From the checkout root, run the first command with Python 3.10+ and Icarus Verilog. The second adds the [WireWitness installation](../../docs/install.md), including Yosys, Z3 and both Rattle programs.

```sh
python3 -B benchmarks/trial/run.py --compare
python3 -B benchmarks/trial/run.py --compare --native
```

To keep a new independent result, replace `--compare` with `--out build/trial-reference.json` and use a fresh path.

1. [The benches](fixtures.py) reach each control state by a prefix from reset. They sample every control command there, including commands with identical effects. No internal register is forced. All 2,168 rows must give binary results and a closed, deterministic graph on the 36 chosen control states. Payloads are fixed in simulation. Sufficiency of the chosen control projection is an assumption of this oracle. The compiler separately checks its own projected transitions. The mailbox uses zero history. On the FIFO the two alarm inputs `i_wr` and `o_full` are both made available to isolate test scheduling from probe purchase.
2. [The reference](oracle.py) enumerates rival truth tables directly, with no WireWitness or solver imports. Dijkstra tracks the circuit state, sticky bit when observed and the set of still-compatible rivals. It explores every distinct command effect, a clear, and choices to read or skip the direct alarm. A direct reading that cannot eliminate a rival is dominated. Each search stops at its first settled empty set of rivals. It aborts after 380,000 distinct states.
3. For the 16-word Boolean case the search uses only the 16 single-entry mistakes. This relaxation supplies a lower bound. The selected test must also defeat all 65,535 wrong truth tables by separate simulation. Any survivor aborts the benchmark. For every family, `indistinguishable_by_sticky` separately counts wrong tables whose sticky levels agree on every reachable joint state. Resets return both latches to the known start.
4. With `--native` the runner invokes `ww trial` and `--replay` on each project and both families, checks the standalone transcript and requires the positive and negative EDA controls. It sends each returned command through the independent Icarus graph, compares all probe words, alarms and latch values, and tests **only the readings selected by the compiler** against every rival. It also checks the compiler’s example fault and both components of the stated optimum. The oracle and comparison are host checks separate from Rattle and AnTT.

### Reading a saved witness

In each reference result, `commands` contains one integer per ordinary edge and `null` for every reset. Bit zero corresponds to the first name in `commands_lsb`. The same convention applies to `pins_lsb`. `raw_edges` uses one-based clock indices counting clears. The mixed reference observes sticky on every ordinary edge. WireWitness can use fewer sticky readings and choose different commands at the same cost.

The RTL digests cover the original file bytes. The project digest covers the JSON presented to the CLI, before the mailbox’s command-line history override. The graph digest covers the initial control state, the ordered rows and the word width. A row stores the entering state, probe word, alarm, successor and input command. JSON digests use UTF-8 with sorted keys, compact separators and no trailing newline.

## Search cost

```sh
python3 -B benchmarks/trial/run.py --compare --measure build/trial-timing.json --repeat 3
```

Each mixed search starts a fresh Python process with the same Icarus table. The order alternates by repetition. Both methods must reproduce the independent optimum and defeat every rival. The direct-only baseline is outside these measurements.

- `ns` measures wall time in nanoseconds from model construction through drive reconstruction. This includes rival generation needed for Dijkstra, or Z3 startup, price checking and selection of canonical sticky samples for WireWitness. It excludes interpreter startup, imports, input decoding, Icarus sampling, RTL compilation and native checks.
- `replay_ns` measures a separate host cross-check. Each worker rebuilds the reference model and simulates all rivals on its selected readings. We also compare WireWitness's reported steps to the sampled graph. For AXI Boolean, generating and testing the 65,535 rivals **here** is essential to confirm the relaxed reference search met its lower bound.

### Memory controls

`host_before_bytes` and `host_peak_bytes` are absolute worker RSS high-water marks just before and after search. Both include the interpreter, imports and input. Replay runs after these measurements. Linux uses the current process image's [VmHWM](https://man7.org/linux/man-pages/man5/proc_pid_status.5.html), an approximate counter. macOS uses `ru_maxrss` in bytes. `rusage_peak_bytes` retains the worker's raw maximum RSS converted to bytes as a diagnostic. On Linux this can include the driver's resident pages inherited between fork and exec. [Linux preserves this maximum across exec](https://github.com/torvalds/linux/blob/v6.8/fs/exec.c#L990).

`child_peak_bytes` is the [waited-child maximum](https://man7.org/linux/man-pages/man2/getrusage.2.html) sampled after search. Workers start with no waited children. The reference launches none. The planner launches Z3, potentially through a wrapper. The child figure includes launch overhead and can include pre-exec pages from the worker. Treat it as a launch measurement. It cannot isolate the solver's memory use, especially when it falls below the worker peak. Peaks can occur at different times and must not be added.

After the timed runs, `memory_control` repeats both worker launches on a one-state graph while the driver holds a 64 MiB buffer. The two tiny searches must each report a host peak below the buffer size. Compare their `host_peak_bytes` and `rusage_peak_bytes` to see whether the legacy counter picked up the driver. The control can also fail on unusually large interpreter builds.

`expanded` counts visited search nodes including the successful one. The reference settles circuit/response/rival-set states. WireWitness expands states with pending obligations and a raw-reading budget. One expansion can cost very different amounts. The reference is limited to 16 legal Boolean words and eight conjunction pins. Neither the timings nor node counts measure end-to-end compiler speed.
