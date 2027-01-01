# Shorter tests for an unknown alarm

[Open the 23-clock experiment](https://nazeeh111.github.io/WireWitness/phase.html) · [Follow the measurement](../../docs/phase.md) · [Read the proof](../../docs/identification-proof.md#two-phase-prices)

How fast can a device disclose its alarm table after one sticky or direct reading? Compare two numbers at the same limit on direct measurements. A **drive** is an attainable number of clocks, including reset. A **lower bound** is a cost every exact test must pay in the worst case. Equality certifies a minimum under the stated model. A gap leaves the optimum open.

| Design and experiment | Budgets | Shorter drives | Higher bounds | Matching drive and bound | Total drive clocks before → after |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Two-sink broadcaster](phase/fanout.json) · development | 103 | 84 | 103 | 103 | 2,459 → 2,316 |
| [SPI admission](phase/admission.json) · first evaluation | 85 | 36 | 80 | 5 | 10,909 → 10,839 |
| [Same SPI inputs](phase/admission-final.json) · after inspecting the failures | 85 | 39 | 80 | 85 | 10,909 → 10,833 |

The broadcaster motivated the changes. **The held-out result is five matching bounds in 85 cases.** The last row shows what happened after changing two resource limits. Each row counts correlated budgets on one circuit. Repeated observations may leave the same compatible tables. The totals sum separate experiments, with no estimate of real-world frequency or speedup.

## What changed on the broadcaster?

The [earlier comparison](entry.md) used only the minimum and maximum useful allowances. None of the 28 endpoint comparisons closed. At those same endpoints `--tighten` now saves 39 clocks across 22 shorter drives and six ties. All 28 meet their bounds. The new screen adds every intermediate allowance. Across all 103, 84 drives improve and none get longer.

At edge 39 the original test has a single enabled sticky reading. A high permits 49,152 of the 65,536 possible tables. At the minimum allowance of 12 direct readings, version 0.13.0 gave a feasible 25-clock drive with a lower bound of 20. The new interval is **23 to 23**. Raising the allowance to 15 drops both costs to 19. The [download proof](../../docs/phase.md#how-far-does-the-evidence-reach) specializes to the 12-direct case. The other budgets use finite Rattle checks and the general argument.

## Where the first SPI comparison failed

The [commitment](https://github.com/nazeeh111/WireWitness/commit/b364f76db0766ee82b1c4d8786147ccc066846db) records the [protocol](phase-protocol.md) and input hashes before the planner authors examined the design. A separate agent selected an admission wrapper around the previously vendored Nandland SPI master. The controller dimensions and ten-site eligibility result were known. The wrapper and event were new to this study. The [selection record](../../integration/admission/EXPERIMENT.md) documents the failed cleanup attempt and the scope of the input check. This was an internal separation of work, with no external timestamp or independent blinding authority.

The controller takes 34 states. The first optimizer allowed prices and levels only from 0 to 31. [Trying 63, 255 and 511](https://github.com/nazeeh111/WireWitness/actions/runs/52998708384) gave the same stronger solver bounds on these inputs. The first search also reserved work for every possible frontier in advance. Three cases declined a search that would have fit the work budget. With byte-sized levels and a charge only for outgoing moves on frontiers actually visited, all 85 cases close. The conservative memory check remains.

One example keeps the low sticky reading at edge 143. It forces `0000` and `1110` low. Of the original twelve legal words, ten remain free. At five direct readings the original interval is 21 to 146 clocks, the frozen refinement gives 129 to 146, and the post hoc refinement gives 144 to 144. [The hardware test](../../tests/check_spi_phase.py) drives the original and final schedules in Icarus, recovers `1010`, rejects a response shifted by one clock and checks the two monitors after reset in Yosys. It does not prove the full SPI protocol.

## How to interpret the comparison

- [The driver](phase.py) imports the pinned RTL and reconstructs the original experiment. It keeps one scheduled response at its reference value for each site and tries the minimum feasible direct allowance through the number of free words. All ten SPI and fourteen broadcaster sites leave ambiguity. `cap` is an allowance. `direct` is actual usage.
- The control calls the 0.13.0 planning path in the same process. A [separate upgrade test](../../tests/check_trial_upgrade.py) also compares the released 0.13.0 distribution to the new CLI on an actual broadcaster VCD. It returns the old answers to the new reader and attempts to relabel them as the new test.
- [Independent simulation](retained.py) checks the latch and answers in parallel over every surviving table. It tests the old and new drives, including reset placement, input legality, distinct targets and the direct budget. The [frozen run](https://github.com/nazeeh111/WireWitness/actions/runs/52996535906) and [post hoc run](https://github.com/nazeeh111/WireWitness/actions/runs/53002021330) checked the finite questions in both programs. The final totals are 323 broadcaster and 325 SPI questions. A saved JSON file alone does not demonstrate execution.
- The lower-bound certificate stores four levels per controller state, a price per free word and one direct surcharge. Z3 supplies candidate integers. The versioned replay path checks the integers without Z3. The packed breadth-first search uses a bit per subset and can still grow exponentially. The compiler retains a valid earlier bound and drive when these optional refinements decline. See [limits and fallbacks](../../docs/identify.md#spend-more-search-on-an-open-gap).

## Independent checks and a negative example

[The controls](phase_control.py) compare the packed planner to independent pair separation on 328 small controllers and all 35,519 tested budgets, including 5,280 interior choices. The planner matched every optimum and found no answer at one fewer clock. Every returned schedule gave different answers for every pair of surviving tables. This is exhaustive within the [specified small suite](clocks.py), with host-side checks.

On 84 repeated-label synthetic controllers, [adaptive search](adaptive.py) separately tracks each possible latch value and allows simultaneous sticky and direct readings. Priors can be correlated and need not arise from a capture on that controller. The packed schedules match all 248 adaptive optima. The better of setup and one-phase prices is tight 217 times. The two-phase price is tight 232 times, stronger 17 times and weaker twice. Retaining the larger closes 234 cases. These figures isolate structural bounds before sparse distance proofs. [Raw counts](phase/control.json) and [1,245 native questions](https://github.com/nazeeh111/WireWitness/actions/runs/53010402835) include the following counterexample.

A reset lets you choose either of two absorbing states via a known-zero word. Each has two free self-loop words. You need four readings, two entries and two resets, hence eight clocks. With four direct reads allowed, a self-loop that never changes phase earns at most one plus the surcharge. Only the distinguished word can recover the cost of entering a branch. Its price is at most three plus the surcharge. After the budget debit, the bound is at most **six**. The method can therefore leave a gap even with unlimited time to choose its coefficients.

## Reproduce

Use the [pinned environment](../../docs/install.md). `make recovery-study` runs both fresh simulations and native comparisons. To collect a separate timing record, choose fresh output paths and run

```sh
set -eo pipefail
export PYTHONPATH="$PWD/src"
mkdir -p build
python3 -B benchmarks/trial/phase.py admission --native --timings build/spi-times.json \
  | cmp benchmarks/trial/phase/admission-final.json -
python3 -B benchmarks/trial/phase.py fanout --native --timings build/broadcast-times.json \
  | cmp benchmarks/trial/phase/fanout.json -
python3 -B benchmarks/trial/phase_control.py --native | cmp benchmarks/trial/phase/control.json -
```

To reproduce the frozen SPI result, start at the root of [the preserved revision](https://github.com/nazeeh111/WireWitness/tree/dade9fc756afb2f3064b074d169ae7e554d67a9e). Run only the admission experiment there. The separate control script and the post hoc results were added later.

```sh
set -eo pipefail
PYTHONPATH="$PWD/src" python3 -B benchmarks/trial/phase.py admission --native \
  | cmp benchmarks/trial/phase/admission.json -
```

The broadcaster output was byte-identical across the two runs. Replaying a saved bundle checks its evidence. A new Z3 build may choose different coefficients for an equally strong price. Exact transcript comparisons use the pinned version.

| Final run | Complete invocation | Baseline planning | Packed search and drive | Price proposal and construction | Peak child RSS through this run |
| --- | ---: | ---: | ---: | ---: | ---: |
| SPI | 22.29 s | 4.45 s | 1.54 s | 7.86 s | 57,156 KiB |
| Broadcaster | 20.60 s | 2.77 s | 2.27 s | 8.94 s | 57,156 KiB |

[First raw timings](phase/runtime.json) · [Final raw timings](phase/runtime-final.json). Each file records a single Linux run on an Intel Xeon 6975P-C with Python 3.13, Yosys 0.70+219 and Z3 4.15.5. Stage times sum over all budgets. Whole time includes import, Icarus, independent simulation, native replay and output. The baseline timer excludes the common minimum-direct calculation. Memory is the running child-process high-water mark from `getrusage` with SPI first. It is neither a per-case figure nor a sum of simultaneous processes. These additional seconds buy smaller tests or better evidence. They are a cost of the optional search.
