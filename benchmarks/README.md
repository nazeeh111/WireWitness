# What does one more clock buy?

On the UART receiver, the cheapest immediate detector requires actions priced at 20, above a budget of 6. **Wait one clock and the existing status signal is sufficient.** Both runs ask about the same internal condition on the same cycle. The [immediate](cases/uart_now.json) and [delayed](cases/uart_rx.json) contracts differ only in delay. The delayed circuit maps to 5 LUT4s and 2 flip-flops in isolation. [Drive the original UART with two serial frames](uart.md) to see why the overrun bit can rise even when both bytes are delivered.

Delay can also **raise** the price. A [follow-up FIFO experiment](fifo.md) checks that case against every short input sequence, all 388 probe subsets across five contracts, and 640 guard decisions. Run `python3 benchmarks/queue_reference.py` for an independent cross-check with only the Python standard library.

For a waveform you can inspect directly, [boot PicoRV32 in Icarus](pico.md). Three memory stalls have the same status bits. Only the transfer beginning at cycle 23 should raise the alarm.

Each RTL observation result has a specified sampling window and entry condition. No failure in an upstream design is alleged. Prices, probe menus and events are experimental choices. All costs are additional to the observations already supplied. A plan can include a bundle of several signals bought together.

## How many times do I have to read a trigger?

On [Project F](../integration/line_trial/README.md), two conditions on the same pins require eight and zero direct readings respectively. The [prefix study](trial/prefix.md) compares lower bounds over 10,192 small cases, including 156 where overlapping faults give a strictly better certificate than pairwise separation. It also records eight larger cases where the additional search returned no improvement.

[Recovering an unknown alarm](trial/phase.md) compares the default and optional planners on every direct budget for two controllers. The first SPI evaluation closed only five of 85 intervals. See the preserved inputs, wider price study and corrected results.

[Independent trial search](trial/README.md) compares a direct-only test, a search over surviving alarm functions and a planner that tracks the groups of differences still to be tested. It includes raw timings, process memory controls, a pricing ablation and native replay for seven designs and two families. The independent reference is faster on several small inputs.

The [AXI traffic comparison](../integration/axis_scan/trial/README.md) also varies the reset and source stability rules. The [width converter holdout](../integration/width_trial/README.md) keeps all ten first-contact failures and the ten results after compiler changes. The latter study includes simulation of ordinary stream outputs, enumeration of the alternative alarms and 18 iCE40 routing runs. With identical legal pin words, a widener requires four direct readings and a narrower converter can use just two sticky readings.

## Can a delayed copy survive a missing sample?

[The pipeline study](pipeline/) derives the data bound for repeated copies, including a [900-case purchase oracle](pipeline/oracle.py), [ordering and MaxSAT comparison](pipeline/prices.md) and paired Icarus captures. [JPEG and CORDIC](../integration/transport/results.md) use 127-clock deadlines. [Three OpenTitan installations](../integration/erasures/deep/) add event-wise erasures, a missed-reset counterexample and independent Yosys induction. Each study lists the checked model and its exclusions.

[If both copies disappear](../integration/erasures/qualified/), a separate known bit makes the loss visible. On a 128-stage OpenTitan filter, five-digit packing saved 38 flip-flops but cost 627 more placed logic cells than one digit per slot. The study compares all five packings with a handwritten reporter under identical masks.

## Can another wire save memory?

[Probe allocation](allocation/README.md) measures 97 trials against an external Mealy minimizer, including every purchase on an OpenTitan filter and a SERV fetch-aligner question. All 86 returned tables are available for replay. The [installed comparison](../integration/filters/installed.md) maps 26 variants and routes 78 designs on the same iCE40 endpoint layout. In one control, retaining signal names still allowed synthesis to share all four history registers with the filter.

## Can I keep the probes and use fewer registers?

[Eight pairs of monitors](residual/) compare shifting the raw probes with retaining only the data needed to answer future queries. They include two third-party designs, a 64-sample qualifier, a parity counterexample, 18,284 simulated edges and 48 seeded iCE40 placements. The cases measure data-state minima separately from mapped area and estimated frequency.

[Longer AXI-Lite delays](residual/#when-the-state-table-would-have-billions-of-rows) compare minimum information with physical implementations. The [installed comparison](residual/hand.md) includes a hand shift register, a hand RAM and two generated monitors at 64 and 128 clocks. The same DUT and probes appear in every row.

[Three SPI questions](../integration/spi/) were published before the first attempt on Nandland’s controller. The follow-up keeps the earlier search limits and negative control in view. It compares the same detector implemented by shifts, minimum-state logic and inferred counters against hand implementations.

[The SERV fetch aligner](../integration/serv/results.md) needed more than one bit between readings. Compare the twelve registered trials with a two-bit encoder, the original limits, the 64-clock RAM map and the measured cost of saving registers. The [eight purchase subsets](../integration/serv/menu.md) show when another tap actually reduces the minimum memory.

## What if the decision can wait?

[Compare every fixed reporting delay](horizon/README.md) on eleven profiles. The experiment independently enumerates all 50 priced menus, then compiles default and compact observers at the feasible price changes. It includes cases where a smaller price costs more logic and cases where no later sample can help.

[How much earlier history do I need?](horizon/windows.md) compares fixed and arbitrary lookback, reports where enumeration wins, and measures two implementations of the paired-state search on eight RTL profiles. It includes a [concrete proof](../docs/verification.md#an-implemented-opentitan-window-from-reset-to-sticky) of both OpenTitan window monitors.

[Keep the data bus](../integration/axil_write/payload.md) compares three ways to analyze a real AXI-Lite write interface. Only two finish within the test budget. The wide run also checks five captured timelines, including a missing control reading.

## How long can the trace be?

[The FIFO capture study](scan/README.md) follows a missing write decision through 200,015 samples, checks a separate arithmetic model, and measures how changing the observation mask affects proof size. [The AXI experiment](../integration/axis_scan/README.md) compares 74 shorter traces with every eight-edge binary input sequence. They are separate experiments from the original twelve-suite inventory below.

## Does the proof work on the full circuit?

[The joint certificate study](model_proofs/README.md) uses the same ten RTL contracts, with a later checker and the same selected costs. The [recorded comparisons](model_proofs/report.md) separate discovery from replay. Under the stated budgets, changing the split variable by branch closed ten direct questions. The fixed-order controls closed eight or nine. On the delayed UART a fixed order extracted from the completed tree achieves exactly the same 26 leaves. On the AXI FIFO even that control exhausted its allowance. This experiment cannot exclude better fixed orders.

The complete automatic replay grew from 84,451 to 144,336 bytes when strengthened with direct evidence. This time and size cost belongs to checking. It adds no gates to the exported trigger. [Replay the ten direct questions alone](model_proofs/forced.ww) by passing the file to the current native checker and requiring exit zero and the final `CLOSED` line.

## Do fewer wires mean less logic?

For [three event contracts](../integration/channel/MAPPING.md), the compiler and hand-packed codes match in crossing width and mapped LUT count. In 14 of 15 held-out paired placements the narrower bus used fewer routing switches. Across the entire registered path that happened only five times. The [raw routes](../integration/channel/mapped.json), [independent enumeration](../integration/channel/lut_bounds.py) and [native evidence](../integration/channel/LUT_PROOF.md) distinguish physical estimates, finite checks and cost assumptions.

## Reproduce

[Raw measurements](results/) · [Source manifest](sources.json) · [Contracts](cases/) · [Recorded inputs and checksums](results/provenance.json)

From the repository root, run `python3 benchmarks/audit` with Python 3.10 or later. It checks the inventory, placement medians, cross-references between the monitor and integration runs, the FIFO truth tables and the native refusal records. This is a consistency check. The inventory is unsigned. This command reads the data without executing the native checker.

### Which version?

The measurements use the [8d25e44 compiler and proof sources](https://github.com/nazeeh111/WireWitness/tree/8d25e44239f952cb6a1917161684647a5b49f057) with **the drivers in this benchmarks directory**. To repeat the recorded experiment after the compiler has changed, overlay these drivers on the measured revision in a fresh directory. Start in a checkout containing that commit.

```sh
mkdir -p build
mkdir build/bench-revision
git archive 8d25e44239f952cb6a1917161684647a5b49f057 | tar -xf - -C build/bench-revision
cp -R benchmarks/. build/bench-revision/benchmarks/
cd build/bench-revision
python3 benchmarks/audit --checkout .
```

Follow the [installation instructions](../docs/install.md) for the native checker and the 2026-10-25 OSS CAD Suite. Build the checker from the measured revision for this reproduction. The optional `--kernel PATH` audit compares executable bytes. Different builds can have different digests. To run a new experiment with today's compiler, work directly in its checkout and retain the new results separately.

The scripts fetch the selected RTL from pinned GitHub revisions and check each SHA-256 before use, including during cache hits. A different Yosys version can change the imported netlist. Use one checkout throughout bundle creation and replay. Regenerated hardware, reports and proofs are compared byte for byte where required.

### Try the UART first

```sh
./ww doctor
python3 benchmarks/run.py --route --repeat 1 --out build/uart-check uart_now uart_rx
./ww verify build/uart-check/uart_rx.wwproj build/uart-check/uart_rx --timeout 1800
```

The generated `.wwproj` files include the source text and exact configuration. Open one in the local studio or pass it to the CLI. Only the measurements and compact evidence are checked in.

For two native checks that need no source import or EDA tools, run the following. The first [alters five FIFO claims](fifo.md#why-no-two-unit-plan-works). The second [changes a proof search limit](#how-many-search-nodes-does-the-price-proof-need).

```sh
python3 benchmarks/reject.py build/wirewitness-kernel
python3 benchmarks/audit/limits.py build/wirewitness-kernel
```

### Full run

For the full suite, use fresh output directories. The UART, integration and PicoRV32 experiments read bundles produced by the first command.

```sh
python3 benchmarks/run.py --route --repeat 3 --timeout 1800
python3 benchmarks/uart --timeout 1800
python3 benchmarks/integrated.py --route --timeout 1800
python3 benchmarks/integrated.py --direct --route --timeout 1800
python3 benchmarks/pico.py --route --bundle build/bench/picorv32
python3 benchmarks/scaling.py --sizes 128 64 32 16 12 8 4
python3 benchmarks/cycles --timeout 1800
make scope
python3 benchmarks/holdout.py --route --timeout 1800 \
  missing_read write_on_full_late normal_now write_on_full_now normal_late
python3 benchmarks/ties.py --timeout 1800
python3 benchmarks/reads.py --out build/fifo-reads --timeout 1800
python3 benchmarks/reachable.py --timeout 1800
python3 benchmarks/audit --compare placement build/bench --compare holdout build/holdout
```

| Command | Output | What is being tested |
| --- | --- | --- |
| [run.py](run.py) | `build/bench/results.json` and per-design bundles | Probe selection, monitor synthesis, proof discovery and replay, standalone hardware |
| [uart](uart/__main__.py) | `build/uart-source/results.json` and `uart.vcd` | [All 32 immediate probe selections](uart.md#why-the-immediate-price-is-20), two monitors, four ready schedules and two diagnoses |
| [integrated.py](integrated.py) | `build/integrated/results.json` | Two mappings of the same lowered design, with and without instrumentation |
| [integrated.py --direct](integrated.py) | `build/direct/results.json` | Attach the same monitor to the original source through top-level ports |
| [pico.py](pico.py) | `build/pico/results.json` and `bus.vcd` | [Boot the original and instrumented CPU together](pico.md) and replay five diagnoses |
| [scaling.py](scaling.py) | `build/scaling/results.json` | Sensitivity seeding, numeric vs Boolean price proofs and the UART cut experiment |
| [cycles](cycles/__main__.py) | `build/cycles/results.json` | [Overlapping two-wire groups](#when-integer-charges-cannot-reach-the-minimum) and the Boolean fallback |
| [holdout.py](holdout.py) | `build/holdout/results.json` | An [independent RTL oracle](sfifo_tb.sv), exhaustive subset comparison and guard replay |
| [ties.py](ties.py) | `build/ties/results.json` | [Every minimum-price FIFO plan](fifo.md#two-cheapest-plans-two-hardware-costs) with three placement seeds |
| [reads.py](reads.py) | `build/fifo-reads/results.json` | [Adaptive readback](fifo.md#which-archived-bit-should-i-retrieve-next) versus all fixed subsets and branching orders |
| [reachable.py](reachable.py) | `build/reachable/results.json` | [Reachable skid-buffer states](#when-arbitrary-state-asks-for-an-unnecessary-probe) versus an independent queue |
| [make scope](wbscope.py) | `build/scope/results.json` and a VCD | A Wishbone readback in Icarus and three mapped trigger variants |

The RTL drivers accept `--cache PATH` for existing source files and `--out PATH` for a fresh run. If a run stops, inspect per-case files and the final summary before retrying. A timeout or an unclosed proof is inconclusive.

Use `--compare NAME DIRECTORY` with any recorded suite name such as `placement`, `pico` or `cycles`. This compares the full suite after removing runtime and memory figures and reporting differences in tool and host metadata. It still compares solver calls, selected actions, hardware counts, clock estimates and evidence digests. A changed measurement warrants inspection. The audit does not infer a regression from it.

## Ten questions on seven RTL modules

[Recorded placement results](results/placement.json) include the tool versions, checker digest, input bindings, solver calls, CPU and wall times, native transcript sizes, validation outcomes and iCE40 mapping. Each row links to its exact configuration. H counts samples before the target, D counts samples after it. The two reset rows apply only to the first complete window after an active reset edge. Other rows allow any initial state, which can include unreachable states.

| Contract | H / D | State bits | Cone nodes | Minimum | Price-first deletion | Source-order deletion | LUT4 / FF |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [AXI stream register](cases/axis_register.json) | 2 / 0 | 111 | 73 | 2 | 2 | 3 | 8 / 3 |
| [AXI stream FIFO](cases/axis_fifo.json) | 1 / 0 | 556 | 200 | 2 | 2 | 4 | 5 / 2 |
| [UART overrun now](cases/uart_now.json) | 0 / 0 | 44 | 51 | **20** | 20 | 20 | 14 / 1 |
| [UART overrun delayed](cases/uart_rx.json) | 0 / 1 | 44 | 810 | **0** | 0 | 0 | 5 / 2 |
| [Skid buffer](cases/skidbuffer.json) | 2 / 0 | 66 | 35 | 3 | 3 | 3 | 8 / 3 |
| [Ibex counter](cases/ibex_counter.json) | 0 / 0 | 32 | 101 | 33 | 34 | 34 | 15 / 1 |
| [AXI-Lite response](cases/easyaxil.json) | 1 / 0 | 163 | 25 | 4 | 5 | 4 | 7 / 2 |
| [PicoRV32 store](cases/picorv32.json) | 0 / 0 | 2,410 | 21 | 4 | 4 | 4 | 5 / 1 |
| [Skid buffer after reset](cases/skidbuffer_reset.json) | 4 / 0 | 66 | 45 | 2 | 2 | 3 | 14 / 13 |
| [AXI-Lite after reset](cases/easyaxil_reset.json) | 4 / 0 | 163 | 53 | 4 | 5 | 4 | 8 / 4 |

State bits count the imported registers. Cone nodes include the unrolled logic for the event, legal runs, existing probes and all offered taps. The large PicoRV32 instance contributes a small cone to this question. Its result says little about checking a full processor or following transactions over long traces. The two skid-buffer configurations also differ in history and low-power settings, so their cost difference cannot be attributed to reset alone.

### Placement comparison

Each method ran three times per contract, rotating the starting method. WireWitness learns conflicting executions and solves an exact weighted cover. The [MaxSMT baseline](alternatives.py) replaces the cover solver with [Z3 Optimize](https://www.microsoft.com/en-us/research/wp-content/uploads/2016/02/nbjorner-nuz.pdf). Every learned conflict is a hard constraint. Avoiding a purchase is a soft constraint weighted by its price. A second baseline tries subsets ordered by price, cardinality and index until one is feasible. Two heuristics start from all options and remove each in descending price or source order when feasible. The final ablation disables conflict shrinking and witness simplification. All methods share the imported design, two-run encoding and Z3 SAT oracle.

This is a comparison of search strategies inside a shared compiler. The cost objective has precedents in [minimum-cost sensor selection](https://cdn.aaai.org/ojs/8225/8225-13-11752-1-2-20201228.pdf) and [observation selection by weighted hitting sets](https://arxiv.org/abs/2612.24721v1). We did not benchmark those implementations. See [related work](../docs/research.md) for differences in assumptions.

- The exact methods agreed on price in all runs. Price-first deletion paid extra on three rows. Source-order deletion paid extra on four.
- **Subset enumeration had lower median placement CPU and wall time on all ten rows.** The menus contain five to seven options. Enumeration stops at the first feasible subset and omits witness simplification and certification. The driver caps enumeration at 16 options.
- MaxSMT had lower median CPU time on one row and lower median wall time on two. Disabling shrinking and witness simplification lowered both medians on nine rows. Delayed UART was the exception. With three repetitions and a busy shared host these counts describe this run only.
- Placement time includes process startup for the solvers and SAT encoding after import. The driver measures monitor generation, proof discovery, EDA, mapping and replay separately once per row. In the PicoRV32 case the median WireWitness placement time was 0.865 s, versus 321 s for EDA and 99 s for replay.

Every recorded placement row passed native checking, fresh import and bundle replay, Icarus monitor simulation, integrated elaboration and Yosys SAT checks. The EDA record includes a one-step comparison for all live DUT state, output and tap bits, plus a separate comparison of the emitted monitor to its Boolean graph on arbitrary probe words. Only the two reset rows record simulations against original source and the instrumented wrapper. These stages address different risks. The trusted translation and the scope of each proof are described in [verification](../docs/verification.md).

## When arbitrary state asks for an unnecessary probe

Consider a registered [ZipCPU skid buffer](https://github.com/ZipCPU/wb2axip/blob/2e8d3bc2d26ddc33d1881022a2a2b9d3f0c16b9b/rtl/skidbuffer.v#L114-L209) with `OPT_LOWPOWER=1`. The scope has `o_ready` and `i_ready`. Does the output hold a valid item while the skid slot is full and the downstream side is stalled?

```verilog
!o_ready && o_valid && !i_ready
```

At width one, all three contracts use the same event and zero history or delay. They differ only in which entry states are legal.

| Start condition | Result |
| --- | --- |
| Arbitrary state | A free initial state can have a full skid slot and an invalid output. The extra `o_valid` probe costs one. |
| First sample after reset | The buffer is empty. A constant false result is correct for this one sample. |
| Reachable from reset | A full skid slot implies a valid output. The existing ready signals suffice at every eligible sample. |

The [experiment](reachable.py) compares the certified state set to an independent encoding of the possible queues. With payload width `W`, the buffer holds zero, one or two items. Low-power mode clears data in unused slots, leaving `1 + 2^W + 2^(2W)` states. The [Icarus testbench](skid_tb.sv) constructs each queue by pushing from reset and then applies every combination of input validity, data and downstream readiness. It checks the resulting queue, exposed outputs and, where a monitor was generated, the alarm and sticky bit.

| Width | Register bits | Queue states | Source transitions simulated | Result |
| ---: | ---: | ---: | ---: | --- |
| 1 | 4 | 7 | 56 | Complete state set checked |
| 2 | 6 | 21 | 336 | Complete state set checked |
| 3 | 8 | 73 | 2,336 | Complete state set checked |
| 4 | 10 | 273 | 17,472 | Unknown at the 128-state cap |
| 32 | 66 | — | — | Unknown at the 64-register cap |

At width four the testbench still checks the original RTL. Simulation does not replace the missing state certificate. The [recorded runs](results/reachable.json) include both limits. Reproduce them with `python3 benchmarks/reachable.py`. This experiment deliberately uses a different property, parameter set and probe menu from the 32-bit placement cases.

### A one-edge alternative at width 32

Can we still omit `o_valid` when the exact reachability run hits its register limit? Try the same event on the **second** sample of each arbitrary-entry window. This changes the start-up requirement. It adds no delay after the target.

| Width 32 contract | Price | What the result covers |
| --- | ---: | --- |
| Arbitrary entry, H = 0 | 1 | Any individual sample, even a full slot with an invalid output |
| First sample after reset | 0 | The event is always false on that sample |
| Arbitrary entry, H = 1 | 0 | Every sample preceded by an ordinary edge |

The last detector uses `!o_ready && !i_ready`. It stores no probe history. Its valid flag still needs one warm-up bit, and it has a sticky bit. After reset, the one sample it skips cannot be a hit. The two separate native checks on the first and later samples supply this argument. They leave the 66-bit reachable state set unknown.

A [separate Yosys script](skid.ys) checks the [source attachment](skid_miter.sv) with initial values removed. It requires a counterexample to the ready-only rule on an arbitrary first sample. It then checks the actual RTL with one preceding edge. After a reset edge the event, valid, alarm and sticky outputs must all be low. After an ordinary edge valid must be high and the alarm must match the event. The second sample has reset inactive in both queries. These are external SAT checks. The general reset and window contract is described in [the project guide](../docs/projects.md#time-and-domain).

## Where the proof matters

[Raw scaling data](results/scaling.json) report one trial for each size. These are structured stress cases with known answers.

- **UART decomposition.** Before local substitutions, the equivalence question has 185 NAND gates and 25 free bits. The raw field `uncut` refers to this step. Both versions start from the [same depth-16 proof boundary](results/uart.json). It failed to close with a 100,000 discovery limit. Checking 53 local equalities and the residual question at the same per-question limit closed with 157 Boolean leaves. The full placement receipt adds two concrete samples, giving 56 obligations and 159 leaves. Failure to close the original question alone gives no verdict.
- **Repeated probe choices.** An OR of `n` independent inputs has two unit-price ways to expose each bit. A single-bit change from all zeros forces one choice per bit, so there are exactly `2^n` cheapest covers of cost `n`. At 32 bits, perturbing concrete runs before SAT reduced placement oracle calls from 458 to 3. The 128-bit run closed with 256 offered actions and a 2,423,038-byte transcript. This friendly structure does not model arbitrary interacting constraints.
- **Cost evidence.** With 8 bits the Boolean price question needed 1,681 leaves. At 12 bits it failed to close at a limit of 4,096. The checker closed both linked price questions and the one at 128 bits. At 128 bits it checked a 203,118-byte model-and-price frame, including the actual opposing input vectors. A valid payment is sufficient for a lower bound. Other menus can require a Boolean proof.

### How many search nodes does the price proof need?

For the 12-lane Boolean price question, the checker returned exit 1 with 4,096 discovery nodes. At 400,000 it found a tree with 57,121 leaves. The [pinned search](https://github.com/nazeeh111/WireWitness/blob/8d25e44239f952cb6a1917161684647a5b49f057/kernel/src/main.rt#L444-L464) spends one unit per visited node. The tree is full and binary, so it needs `2 × 57,121 − 1 = 114,241` visits.

[The boundary experiment](results/limits.json) changes only the final integer of [the original request](results/queries/lanes-boolean.ww). At 114,240 the checker returned 1. At 114,241 it closed with the same tree. The [driver](audit/limits.py) then supplied that tree for explicit replay. The Boolean replay frame was 406,732 bytes. The [linked model and charge frame](results/queries/lanes-bound.ww) for this price was 2,268 bytes. These are two encodings for a particular question. A different search order can change the threshold.

The [four requests](results/queries/) include both UART trials as well, one with the original question and one with the local equalities and residual. Run `python3 benchmarks/audit/limits.py build/wirewitness-kernel --regenerate build/queries` to derive them again with the compiler, Yosys and Z3. The script checks the request digests against the scaling run before submitting them. For UART the required node count without substitutions remains unknown.

### When integer charges cannot reach the minimum

Keep the same OR event on six input lanes. Each available action exposes **two** wires for one unit. Every wire appears in two actions. Connect the lanes in one cycle or split them into two triangles. Only the membership of the pairs changes.

- Every lane must be exposed. Otherwise the all-zero input and a one on that single lane look identical. Covering every lane suffices because the detector can OR the readings.
- On an even cycle, alternate pairs cover every lane. The same number of unit charges is feasible by choosing alternate singleton changes. No two chosen lanes share an action.
- A triangle needs two purchases, but supports only one unit of integer charge. Any two single-lane changes share a separating action of price one. Changing more lanes only adds separating actions. Thus even the strongest integer bound leaves a gap.

| Lanes | Pair groups | Minimum | Cheapest plans | Largest integer charge total | Price check |
| ---: | --- | ---: | ---: | ---: | --- |
| 6 | One cycle | 3 | 2 | 3 | Linked bound |
| 6 | Two triangles | 4 | 9 | 2 | Boolean, 24 leaves |
| 12 | One cycle | 6 | 2 | 6 | Linked bound |
| 12 | Four triangles | 8 | 81 | 4 | Boolean, 315 leaves |

[The experiment](cycles/__main__.py) exhausts both the purchase subsets and the independent sets of charged lanes. The [records](results/cycles.json) show the same imported netlist and byte-identical emitted monitor within each width. All four results passed native replay and EDA. Each price proof uses the actual learned conflicts. The exhaustive reference separately reasons over every lane.

For six lanes in two triangles, inspect the [purchase and collisions](results/triangles/experiment.json), [ten proof questions](results/triangles/proof.json) and [native transcript](results/triangles/closed.ww). Both AnTT kernels also checked [all ten supplied Boolean statements](results/triangles/antt.json). Question 8 rules out a cheaper cover by a 24-leaf split tree. The translation from prices and conflict masks to that Boolean formula is trusted. Recheck with [AnTT](../docs/verification.md#concrete-antt-replay).

```sh
python3 tools/quote.py benchmarks/results/triangles/closed.ww 0 1 2 3 4 5 6 7 8 9 --out build/triangles
python3 tools/check_quote.py build/triangles --transcript benchmarks/results/triangles/closed.ww
```

## Comparing recorded and current runs

The [earlier ten-contract data](https://github.com/nazeeh111/WireWitness/blob/639b05d314f7073c2a8e3001ce5c5a792e1f7055/benchmarks/results/placement.json) used the first experiment format and raw Yosys JSON digests. The measured importer normalizes paths and build metadata. In `wirewitness.experiment/2`, Rattle also evaluates the supplied observation model when checking integer price bounds and impossibility.

The [inventory](results/provenance.json) records the compiler revision, checker SHA-256, benchmark inputs and raw measurements. All suites use the same compiler module bytes and native checker. Module hashes cover a canonical JSON object mapping visible top-level Python filenames to file digests, with sorted keys, compact separators and a trailing newline. The host and driver folders are hashed separately.

Three unrelated drivers changed after placement. They handle integration, readback and negative testing. The equal-price and reachability runs used earlier benchmark snapshots with identical compiler bytes. We retained those measurements, including their original metadata. The inventory lists the differing module hashes for each snapshot. A null entry means the file was absent. For those two runs, the relevant changes are an extra tool version field and rejection of duplicate arguments. The reachability checks and all three placement seeds in the equal-price comparison are unchanged.

## Runtime and memory

Each row covers one invocation with the requested EDA work. Wall time starts in the driver’s `main` function and ends before writing the final summary. CPU time covers the Python process since launch and its waited-for children. The recorded environment ran Python 3.13.2 on arm64 Darwin with an x86-64 Linux checker launcher. The source caches were warm. The shared host ran concurrent workloads. Wall time varied considerably even across nominally similar jobs. See the [validation environment](../docs/verification.md#validation-environment).

| Suite | CPU s | Wall s | Host peak MiB | Largest child MiB |
| --- | ---: | ---: | ---: | ---: |
| [Ten contracts](results/placement.json) | 74.2 | 1,217.0 | 183.6 | 1,345.9 |
| [Original UART and serial tests](results/uart.json) | 6.6 | 123.1 | 31.8 | 806.8 |
| [Flattened integration](results/integrated.json) | 110.5 | 2,396.6 | 160.5 | 1,092.2 |
| [Direct attachment](results/direct.json) | 80.0 | 1,843.3 | 143.2 | 837.2 |
| [PicoRV32 memory bus](results/pico.json) | 62.7 | 1,510.7 | 134.3 | 834.8 |
| [Scaling and ablation](results/scaling.json) | 18.7 | 253.5 | 55.2 | 1,289.7 |
| [Overlapping groups](results/cycles.json) | 8.3 | 114.5 | 25.9 | 708.0 |
| [Wishbone readback](results/wbscope.json) | 15.1 | 264.9 | 27.0 | 878.1 |
| [Exhaustive FIFO](results/holdout.json) | 45.1 | 791.1 | 27.9 | 1,336.4 |
| [Equal prices](results/ties.json) | 75.0 | 2,031.2 | 26.1 | 925.1 |
| [Adaptive readback](results/reads.json) | 3.3 | 48.2 | 27.7 | 1,315.0 |
| [Reachability](results/reachable.json) | 23.2 | 433.9 | 29.0 | 841.9 |

The two `process_usage` memory fields use `getrusage` and report separate maxima for the host and children. Do not sum them to estimate concurrent peak usage. The script converts [Linux KiB](https://man7.org/linux/man-pages/man2/getrusage.2.html) to bytes and uses [Darwin bytes](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/man/man2/getrusage.2) directly.

## Hardware estimates and scope readback

The ten-contract table reports only the standalone monitor. Yosys `synth_ice40` and nextpnr-ice40 target HX8K-CT256 with a 48 MHz goal, seed 1 and unconstrained I/O. The flow allows timing failures. A missing clock estimate supplies no frequency result. One route cannot establish board timing, pin feasibility or repeatability across seeds.

The [flattened comparison](results/integrated.json) maps the lowered DUT with and without `ww_monitor`. The [direct comparison](results/direct.json) uses the original RTL and the same verified monitor, connected by `attached.sv`. Both retain the original ports. The source wrapper was available for eight contracts. Each passed structural checks on port order, clock, reset, parameters and probe bits. Both reset experiments also passed simulation against original source.

**The choice of integration can matter more than the monitor.** In the AXI stream FIFO, lowering maps the memory to logic before target-specific synthesis. The resulting DUT uses 380 LUT4s and 377 FFs before instrumentation and 388 LUT4s and 379 FFs afterward. In the direct flow it uses 32 LUT4s and 37 FFs before instrumentation and 38 LUT4s and 39 FFs afterward. Both direct variants retain two block RAMs and ten carry cells. The flattened variants use neither. When all selected probes are ports, consider the [source wrapper](../docs/hardware.md) first.

| Contract | Flattened Δ LUT4 / FF | Source Δ LUT4 / FF | Source MHz before → after |
| --- | ---: | ---: | ---: |
| `axis_register` | +7 / +3 | +7 / +3 | 181.9 → 190.8 |
| `axis_fifo` | +8 / +2 | +6 / +2 | 188.1 → 184.7 |
| `uart_rx` | +5 / +2 | +5 / +2 | 128.6 → 143.5 |
| `uart_now` | +4 / +1 | Internal probes | — |
| `skidbuffer` | +6 / +3 | +6 / +3 | 220.8 → 195.8 |
| `ibex_counter` | +2 / +1 | Internal probes | — |
| `easyaxil` | +6 / +2 | +6 / +2 | 202.5 → 204.8 |
| `picorv32` | -21 / +1 | +10 / +1 | No route |
| `skidbuffer_reset` | +13 / +13 | +13 / +13 | 222.3 → 148.5 |
| `easyaxil_reset` | +8 / +4 | +8 / +4 | 202.5 → 188.1 |

The two reset rows also add one carry cell each in both flows. RAM use stays constant within every before-and-after pair. A small detector can cause a large relative change. The reset skid buffer with the source attachment grows from 73 to 98 placed logic cells, about 34%. Its estimated frequency falls from 222.3 to 148.5 MHz in this placement.

Both flattened UART wrappers start at 106 LUT4s and 44 FFs. The immediate detector adds 4 LUT4s and 1 FF. The delayed one adds 5 LUT4s and 2 FFs. Comparing isolated monitor counts alone would give the opposite area ranking.

All four full-interface PicoRV32 placement attempts failed across the two integration flows. The processor required 409 I/O cells before instrumentation and 412 afterward. The package offers 206. With the measured nextpnr version, the integration driver recognizes exit 125 with both an explicit placement error and an I/O count above capacity. It records that failure and repeats synthesis for area alone. Timeouts and unrecognized tool errors stop the run. The standalone monitor routed, but there is **no timing result with the full external interface**. In the flattened comparison the mapped total changed from 3,761 to 3,740 LUT4s and added one FF. A negative LUT delta reflects how mapping changed across the whole design.

A [second PicoRV32 experiment](pico.md) exposes the native memory bus instead, keeping the entire CPU in the design. Three data transfers stall with the same three scope readings. Only one should raise the alarm.

In the [scope experiment](results/wbscope.json), the generated trigger and a hand-written delayed trigger returned the same 32 words in simulation, with a trigger at tag 42. Both complete configurations mapped to 190 LUT4s and 206 FFs. The tool reported 150.761 MHz and 168.379 MHz respectively. Equal area did not imply identical placement. A third, simpler trigger on any write used 183 LUT4s and 198 FFs and had no readback test. It detects a different event. The [recording](../integration/wbscope/readback.vcd) is simulated. No board was used.
