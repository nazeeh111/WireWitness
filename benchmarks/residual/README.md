# How many bits of history must the monitor keep?

The **same Boolean response to every binary probe stream** is required from both circuits. A detector that accepts 64 consecutive good samples can keep a saturated count. A five-sample parity detector must remember all four previous bits. Both conclusions hold even if the common warm-up is extended. These are bounds on data memory for a fixed detector. They exclude the startup counter, sticky flag and alternative choices on unreachable words.

[Run the compiler](../../docs/window-memory.md) · [Raw results](results.json) · [Revision](https://github.com/nazeeh111/WireWitness/tree/c9ea4162636b15d7440315de9cb5b8856129e920) · [Linux run](https://github.com/nazeeh111/WireWitness/actions/runs/50713157096)

## Results

Each arrow compares a bank of shift registers with the verified state encoding. A single number means a tie. FF and LUT4 counts include the startup and sticky logic. The last two columns report medians across three placements of each standalone monitor.

| Window | States | Data bits | FF | LUT4 | Logic cells | MHz |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| AXI-Lite, one clock | 2 | 2 → 1 | 4 → 3 | 6 → 7 | 11 | 241.1 → 238.3 |
| Same function, four clocks | 8 | 11 → 3 | 15 → 7 | 9 → 18 | 25 → 22 | 242.3 → 190.6 |
| OpenTitan filter | 4 | 3 → 2 | 6 → 5 | 8 → 10 | 14 → 13 | 237.5 → 257.6 |
| Dispatch toggle | 2 | 1 | 5 | 7 | 13 → 12 | 242.3 → 266.2 |
| Bank hazard | 3 | 2 | 4 | 6 → 8 | 11 | 238.7 → 238.3 |
| Serial pattern 10101 | 5 | 4 → 3 | 8 → 7 | 8 → 12 | 17 | 209.0 → 241.9 |
| Five-sample parity | 16 | 4 | 8 | 9 → 11 | 17 → 19 | 238.3 |
| 64 good samples | 64 | 126 → 6 | 133 → 13 | 53 → 27 | 183 → 32 | 150.8 → 185.4 |

**When to use it.** If registers are scarce, the encoded design saves data bits on five of eight cases. It costs more LUTs on six. If the target is packed logic cells, four cases improve, three tie and parity gets worse. A resettable code and a shift bank have different reset and packing opportunities even at the same width. The one-bit dispatch toggle illustrates this. Check routing for the actual target before changing a design.

The [measurement driver](study.py) uses `synth_ice40` and nextpnr-ice40 on an HX8K, CT256, at a requested 48 MHz, seeds 1, 7 and 29. Pins are unconstrained. Logic cells are the reported ICESTORM_LC usage for a standalone top. These rates are register-path estimates on tiny monitors. They do not predict whole-design timing, board frequency or electrical behavior. Each method used the same pin order, valid interval, sticky semantics and target. The encoded machine requests preservation of its binary state assignment. With automatic FSM recoding a pilot filter mapping used six FF despite five declared registers.

[Mapped-netlist validation](mapped.md) repeats all 16 mappings and checks every binary sequence after clear using an inductive relation. It includes 64 deliberately faulty netlists. These fresh SAT checks are separate from the historical placement measurements.

## What changes when the controller restricts the inputs?

[Raw comparison and AnTT receipt](legal-results.json) · [Tested revision](https://github.com/nazeeh111/WireWitness/tree/95d51539d65da3ee2c57f6786275743c276065f0) · [Linux replay](https://github.com/nazeeh111/WireWitness/actions/runs/51601586276)

Each row compiles its own sliding detector from the actual RTL and refines that exact table. The pin price and warm-up stay fixed. The first state count preserves the answer even on impossible words. The second allows differences on those words. The last column counts transitions in an independent traversal of the controller, original and packed code, warm-up and delayed event queue from every reachable entry.

| Design and delay | Data states | Data bits | FF / LUT4 | Transitions |
| --- | ---: | ---: | ---: | ---: |
| AXI-Lite D1 | 2 | 1 | 3 / 7 | 472 |
| D2 | 3 | 2 | 5 / 10 | 776 |
| D3 | 5 → 4 | 3 → 2 | 6 / 15 → 5 / 9 | 1,168 |
| D4 | 10 → 6 | 4 → 3 | 8 / 32 → 7 / 15 | 2,016 |
| D5 | 13 → 9 | 4 | 8 / 22 → 8 / 21 | 2,688 |
| D6 | 21 → 13 | 5 → 4 | 9 / 56 → 8 / 36 | 3,992 |
| D7 | 34 → 19 | 6 → 5 | 10 / 94 → 9 / 62 | 5,904 |
| D8 | 55 → 28 | 6 → 5 | 11 / 143 → 10 / 83 | 8,728 |
| OpenTitan filter D0 | 4 | 2 | 5 / 10 | 300 |

All nine lower bounds matched the constructive upper bounds. D5 saves four states but no bits. D4 above has a different off-domain completion than the fixed retiming case.

**Why D6–D8 have two results.** The [first run](legal-results.json) exhausted the 100,000-node search budget for the total detector. Its verdict was unknown. The [follow-up](projection.json) used the same inputs, native checker, budget and EDA versions. The translator eliminated history slots used only by the encoder, [pairing its two reads](../../docs/window-memory.md#projecting-the-encoder-check). Each identity then needed eight free inputs and 48 proof leaves. The legal invariant also shares transition logic after checking that the input bits agree. [Fresh Linux replay](https://github.com/nazeeh111/WireWitness/actions/runs/51606767723) accepted 349 native obligations per legal monitor. At D8, the total-to-legal refinement with synthesis took 6.18 s and replay took 5.70 s on the shared runner. These times exclude the preceding build of the total detector.

```sh
make access-study ACCESS_SWEEP=--sweep
make access-proof
python3 benchmarks/residual/legal.py --compare build/legal-data --sweep
```

The default study omits the additional deadlines and checks D1, D4 and the filter. Use `--sweep` on both commands for all nine. The comparison checks the complete set when requested and the three reference cases on a default build. It excludes elapsed times, compiler binaries and the viewer manifest. For D1 and D4 it also requires the same independent simulations, PDR outcomes and synthesis counts. The [controller experiment](../../integration/axil_write/delay-family.md) checks 74 original outputs, all three observer outputs and seven faulty implementations across the two deadlines. Two additional clock inversions are rejected before solving. Integrated D4 maps to 81 FF and 27 LUT4, versus 74 FF and 13 LUT4 for the bare controller.

## When the state table would have billions of rows

[Raw pulse results](pulse-results.json) · [Tested revision](https://github.com/nazeeh111/WireWitness/tree/ec7c3fd32c7403b7ca096c124a6be2727ac89519) · [Linux reproduction](https://github.com/nazeeh111/WireWitness/actions/runs/51609597035) · [Hand shift and RAM comparison](hand.md)

A [structural resolver](../../docs/pulse.md) compresses delayed events without enumerating the global state set. For AXI-Lite D64, even the minimum count is 55,315,679,788 states. The compiler checks local candidate and confirmation functions, a quiet-age invariant, a matching cycle, a count, distinct physical block types and the block-width lower bound. Each implementation reuses the first 337 native questions from the D4 result. All 17 builds passed fresh native replay and preserved the 74 original outputs in the generated step checks.

| Delay | Max block | Global minimum bits | Data bits used | Standalone FF / LUT4 | Placed cells | Median MHz | Build s | Peak MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 64 | 1 | 36 | 64 | 72 / 13 | 79 | 242.3 | 2.14 | 97.3 |
| 64 | 3 | 36 | 43 | 51 / 56 | 60 | 242.3 | 1.99 | 99.0 |
| 64 | 8 | 36 | 40 | 48 / 231 | 235 | 162.0 | 2.89 | 145.9 |
| 64 | 10 | 36 | 39 | 47 / 354 | 358 | 137.9 | 3.79 | 218.3 |
| 128 | 1 | 71 | 128 | 137 / 14 | 144 | 230.2 | 2.99 | 113.4 |
| 128 | 3 | 71 | 86 | 95 / 98 | 102 | 242.3 | 2.69 | 97.2 |
| 128 | 8 | 71 | 80 | 89 / 435 | 439 | 166.2 | 4.70 | 274.2 |
| 128 | 10 | 71 | 77 | 86 / 816 | 820 | 135.4 | 7.30 | 491.1 |

Each row uses the same three pins and synchronous contract. The cell and frequency columns follow the HX8K settings above, with the same cell count on all three seeds per row. Build time includes the CLI, frontier replay, additional native proofs, EDA verification and mapping. Peak memory is the Linux child high-water mark returned to a fresh parent per CLI invocation. It is not summed across concurrent processes. One run per case on a shared runner establishes feasibility. Retest before using the timings for capacity planning.

Shorter deadlines overlap the generic table method. At D8 the legal table took 10 FF and 83 LUT4. An eight-clock pulse block reached the same five data bits for 10 FF and 46 LUT4. Three-clock blocks needed one more FF but only 14 LUT4. Larger local encoders can be poor implementations even when they save storage. [Integrated measurements](hand.md) show how an available block RAM changes this choice.

An independent [hardware check](../../integration/axil_write/check_spaced.py) uses a protocol proof and inductive refinement to a literal queue. The [driver](pulse.py) also compares all 17 monitors with the original controller in two reset modes over 44,756 Icarus edges. It requests **direct** full-design PDR at D1, D4 and D10, plus mapped comparisons at D4 and D10. Removing any of the three protocol premises at D4 or D10 gives a counterexample in that weaker model.

```sh
# After make access-study
make pulse-study PULSE_FLAGS=--route
make pulse-proof
python3 benchmarks/residual/pulse.py --compare build/pulse --route
make pulse-compare
```

For a smaller run, set `PULSE_FLAGS="--quick --route"` and pass `--quick --route` to the comparison. This runs D4 and D128 with cap three. `make pulse-compare` needs the full set. Use `python3 benchmarks/residual/pulse.py --audit` for an archive-only check with no FPGA tools.

## What was compared

This is a follow-up on known cases, with intentionally favorable and unfavorable synthetic controls. The [fixed signed AND graphs](workloads.py) freeze answers even on words the design cannot generate. The [anchor checks](anchors.py) compare three of them with the original exports. The [CLI exercise](profiles.py) also regenerates the full AXI-Lite write, filter and qualifier cases from RTL, checking source bindings, both hardware descriptions and the extra transition relation. The two sets of three overlap on AXI-Lite and the filter. The other four cases test data-state logic directly.

### A stronger baseline for delayed writes

Let X mean AWREADY and WREADY are both high. Let Y mean they are both low with register write enable also low. The one-clock AXI-Lite response is X on the preceding clock and Y now. Just one stored bit records X.

Retiming that exact response to D ≥ 1 can use D bits, the D−1 pending alarms followed by the previous X. No two adjacent bits are both one since X excludes Y. Every such string is reachable. For each one feed probe word 6, for each zero feed 0, from oldest to newest. A one either ends the string or is followed by zero, so the next word records the pending alarm. Another D zero words reveal the whole string, one bit per step. Its length-D strings are counted by Fibonacci(D+2). At D = 4 this gives eight distinguishable states. Three data bits save eight compared with direct raw histories, **one** compared with delaying the one-bit implementation. This retiming experiment fixes the detector and does not reoptimize the pin menu.

### Two controls

On the 64-sample window, first taking `valid && !error` and shifting that bit for 63 clocks already halves the original 126-bit cost. The optimal data width is six. The hand argument counts the consecutive good samples, capped at 63. A sufficiently long run of additional good readings separates any two different counts by the time to first alarm. The experiment constructs the classes without visiting all 2¹²⁶ raw histories.

Parity also has two possible immediate response functions. It needs **16** distinguishable states. Append four zeros and watch the successive suffix parities. Adjacent XORs recover the four old bits. Grouping by the immediate output alone would have returned the wrong answer.

## Independent checks

- The [oracle](oracle.py) enumerates every relevant prior word on seven small windows, and computes every future output as a truth table over the fresh inputs it uses. It checks the transition from every raw history. For the large qualifier it first checks every literal in the input graph and uses the constructive trailing-count rule. An exhaustive paired traversal starting **after** the common warm-up compares each candidate with its reference independently of state numbering. [Additional tests](test_oracle.py) check 33,172 complete words against hand predicates and challenge machine equivalence with corrupt and redundant states.
- The Rattle checker verifies one unrestricted Boolean question for the alarm and next code, and one for the zero tape, representative histories and classification answers on each example. For the qualifier, a first attempt that split by pin exhausted 100,000 nodes. Interleaving the pins of each sample closed the first question with 129 leaves.
- [Icarus](compare.sv) ran 18,284 edges across eight pairs, checking each reached state against every symbol, plus two overlapping windows and sampled restarts. Yosys checked the output and the next-state relation between each binary machine and its reference history for 16 SAT checks. An early attempt to unroll the 64-state implementation directly for the entire qualifier window hit a 600-second timeout on the development host. The final design compares the shift reference to the project and checks the state relation separately.
- For the two real controllers, both AnTT kernels checked **33 statements per detector** in [the quoted terms](../../theory/residual/Quote.antt). They include the minimum binary width, equivalence with the unreset shift implementation after sampled clears, and the installed validity, alarm and sticky behavior. A restricted reader and the link from the detector to the user's RTL remain separate obligations. [Trust boundaries](../../docs/window-memory.md#what-the-proofs-cover) explain each layer.

## Reproduce

```sh
python3 benchmarks/residual/audit.py
make memory-study MEMORY_ROUTE=--route
make memory-proof
python3 benchmarks/residual/audit.py --compare build/window-memory
```

Run the first command with Python alone. The others use the [pinned toolchain](../../docs/install.md). To omit the 48 routes, leave out `MEMORY_ROUTE=--route`. For repeated builds set `MEMORY_ROOT` to a fresh path for both Make commands and use the same path in the comparison. The [raw file](results.json) binds the Linux compiler and checker. The audit compares the actual proof transcript hashes, hardware, semantic results and AnTT subjects. It excludes timing, process measurements, viewer-dependent manifests and tool binary identities from repeat equality.

The driver first measures peak Python allocation using `tracemalloc`, then repeats the candidate construction seven times with tracing off. This includes construction of the native questions. Median CPU time ranged from 0.112 ms for dispatch to 91.158 ms for the qualifier. The qualifier used 5,510,068 peak traced bytes. One native discovery plus immediate replay took 24.97 ms for that detector. The three complete CLI builds took 1.650 s for AXI-Lite, 1.006 s for the filter and 5.120 s for the qualifier on the shared runner. Time comparisons outside that run deserve caution.
