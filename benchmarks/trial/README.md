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

Each sample starts a fresh process on the same Icarus table. The order alternates by repetition. Both mixed searches must reproduce the independent optimum and defeat every rival. The timer covers model construction and finding the drive, including Z3 startup in WireWitness. It excludes Python startup, imports, Icarus sampling, final exhaustive replay, RTL compilation and native checking. `ns` is elapsed nanoseconds. `host_peak_bytes` and `child_peak_bytes` are the absolute host and largest waited-child RSS high-water marks on Linux or macOS, sampled just after search. The host figure includes the interpreter. They are separate peaks taken over potentially different intervals.

`expanded` counts visited search nodes including the successful one. The reference settles circuit/response/rival-set states. WireWitness expands states with pending obligations and a raw-reading budget. One expansion can cost very different amounts. The reference is limited to 16 legal Boolean words and eight conjunction pins. Neither the timings nor node counts measure end-to-end compiler speed.
