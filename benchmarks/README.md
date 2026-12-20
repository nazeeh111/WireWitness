# What does one more clock buy?

On the UART receiver, the cheapest immediate detector requires actions priced at 20, above a budget of 6. **Wait one clock and the existing status signal is sufficient.** Both runs ask about the same internal condition on the same cycle. The [immediate](cases/uart_now.json) and [delayed](cases/uart_rx.json) contracts differ only in delay. The delayed circuit maps to 5 LUT4s and 2 flip-flops in isolation. The fact that no extra observation costs anything does not make the monitor free.

These are bounded instrumentation questions. No failure in an upstream design is alleged. Prices, probe menus and events are experimental choices. All costs are additional to the observations already supplied. A plan can include a bundle of several signals bought together.

## Reproduce

Start at the repository root with the [native checker and EDA tools](../docs/install.md). The scripts fetch only the selected RTL from pinned GitHub revisions and check each SHA-256 before use, including during cache hits. [Source manifest](sources.json) · [Contracts](cases/) · [Raw measurements](results/)

```sh
./ww doctor
python3 benchmarks/run.py --route --repeat 1 --out build/uart-check uart_now uart_rx
```

For the full suite, use fresh output directories. The integrated experiment reads the bundles produced by the first command.

```sh
make bench
make integrated
make scaling
make scope
```

| Command | Output | What is being tested |
| --- | --- | --- |
| [make bench](run.py) | `build/bench/results.json` and per-design bundles | Probe selection, monitor synthesis, proof discovery and replay, standalone hardware |
| [make integrated](integrated.py) | `build/integrated/results.json` | Two mappings of the same lowered design, with and without instrumentation |
| [make scaling](scaling.py) | `build/scaling/results.json` | Sensitivity seeding, numeric vs Boolean price proofs and the UART cut experiment |
| [make scope](wbscope.py) | `build/scope/results.json` and a VCD | A Wishbone readback in Icarus and three mapped trigger variants |

Use the Python scripts directly with `--cache PATH` for an existing set of source files and `--out PATH` for a new run. If a run stops, inspect its per-case JSON files before retrying. A timeout or an unclosed proof is inconclusive. A different Yosys version can change the imported netlist and invalidate replay of an older bundle.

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

The large PicoRV32 instance contributes a small cone to this question. Its result says little about checking a full processor or following transactions over long traces. The two skid-buffer configurations also differ in history and low-power settings, so their cost difference cannot be attributed to reset alone.

### Placement comparison

Each method ran three times per contract, rotating the starting method. WireWitness learns conflicting executions and solves an exact weighted cover. [Z3 Optimize](alternatives.py) replaces the cover solver with weighted soft constraints. A second baseline tries subsets ordered by price, cardinality and index until one is feasible. Two heuristics start from all options and remove each in descending price or source order when feasible. The final ablation disables conflict shrinking and witness simplification. All methods share the imported design, two-run encoding and Z3 SAT oracle.

- The exact methods agreed on cost in all runs. Price-first deletion paid extra on three rows. Source-order deletion paid extra on four.
- **Subset enumeration was faster on all ten rows** by median placement wall time. These menus contain only five to seven options. Enumeration stops at the first feasible plan and omits witness simplification and certification. The benchmark caps enumeration at 16 options.
- Placement timings include process startup and SAT encoding after import. Monitor generation, native proof discovery, EDA, mapping and replay were timed separately once per row. CPU time adds the host and terminated child processes. The recorded host ran Python 3.13.2 on arm64 Darwin with an x86-64 Linux checker launcher, on a shared machine. Wall times vary considerably. The PicoRV32 placement median was 0.97 s, versus 447 s for EDA and 181 s for bundle replay. See [validation environment](../docs/verification.md#validation-environment).

Every recorded placement row passed native checking, fresh import and bundle replay, Icarus monitor simulation, integrated elaboration and Yosys SAT checks. Only the two reset rows record simulations against original source and the instrumented wrapper. These stages address different risks. The trusted translation and the scope of each proof are described in [verification](../docs/verification.md).

## Where the proof matters

[Raw scaling data](results/scaling.json) report one trial for each size. These are structured stress cases with known answers.

- **UART decomposition.** The uncut equivalence question has 185 NAND gates and 25 free bits. It failed to close with a 100,000 discovery limit. Checking 53 local equalities and the residual question at the same per-question limit closed with 157 Boolean leaves. The full placement receipt adds two concrete samples, giving 56 obligations and 159 leaves. The uncut failure alone gives no verdict.
- **Repeated probe choices.** An OR of `n` independent inputs has two unit-price ways to expose each bit. A single-bit change from all zeros forces one choice per bit, so there are exactly `2^n` cheapest covers of cost `n`. At 32 bits, perturbing concrete runs before SAT reduced placement oracle calls from 458 to 3. The 128-bit run closed with 256 offered actions and a 2,352,292-byte transcript. This friendly structure does not model arbitrary interacting constraints.
- **Cost evidence.** With 8 bits the Boolean price question needed 1,681 leaves. At 12 bits it failed to close at a limit of 4,096. The separate integer payment checker closed both price questions and the one at 128 bits. A valid payment is sufficient for a lower bound. Other menus can require a Boolean proof.

## Hardware estimates and scope readback

The first table reports only the standalone monitor. Yosys `synth_ice40` and nextpnr-ice40 target HX8K-CT256 with a 48 MHz goal, seed 1 and unconstrained I/O. The flow allows timing failures. A missing clock estimate supplies no frequency result. One route cannot establish board timing, pin feasibility or repeatability across seeds.

In the [scope experiment](results/wbscope.json), the generated trigger and a hand-written delayed trigger returned the same 32 words in simulation, with a trigger at tag 42. Both complete configurations mapped to 190 LUT4s and 206 FFs. The tool reported 150.761 MHz and 168.379 MHz respectively. Equal area did not imply identical placement. A third, simpler trigger on any write used 183 LUT4s and 198 FFs and had no readback test. It detects a different event. The [recording](../integration/wbscope/readback.vcd) is simulated. No board was used.
