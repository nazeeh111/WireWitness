# Probe price, data memory and replay cost

[Try the planner](https://nazeeh111.github.io/WireWitness/allocation.html) · [Proof split](../../docs/verification.md#pricing-probes-against-data-memory) · [Raw measurements](paired.json) · [Returned machines](machines.json) · [Linux toolchain](runner.json)

## Can an independent minimizer find the same implementations?

We compared data-state counts with [MeMin](https://embedded.cs.uni-saarland.de/MeMin.php), Abel and Reineke's incomplete Mealy machine minimizer. We supplied the same pin menu and a fixed phase schedule for each purchase. An independent implementation [constructs the legal observation contexts](memin.py) from all reachable starting states, includes unfinished executions and leaves impossible inputs unspecified. We check each returned KISS machine twice.

1. Run its product with an independently written plant, event queue, elapsed clock and sticky update. Visit every reachable transition. An undefined input on a legal path fails the test.
2. Treat its rules as a candidate implementation. Renumber the reset code to zero and [submit it to WireWitness](check_machines.py) on the imported RTL. Reconstruct its support and check the base and all steps with native Rattle. This establishes an upper bound under the host translation assumptions. MeMin's optimality result is never used to price a purchase.

Of 97 trials, 11 had opposed outputs on the same observation history before minimization. All 86 returned machines passed both checks. The independent products contain 24,451 transitions. The RTL-derived products contain 24,439. Twelve rows collapse because the unused register in `already` is absent from the live control cone. The [raw record](paired.json) separates product steps, obligations, wall times and peak resident memory. No timed-out or failed minimization was counted as a collision.

| Workload | Purchases | Delay | History | Nondominated pairs (data states, price) |
| --- | ---: | ---: | ---: | --- |
| [OpenTitan pulse](../../integration/filters/marginal.json) | 16 | 0 | 4 | (1, 4), (2, 2), (3, 1), (5, 0) |
| [SERV fetch](../../integration/serv/stray.json) | 8 | 4 | 0 | (16, 3), (24, 1) |

Both curves agree with `ww allocate`. SERV has no answer from three data bits even if every tap is free. Four bits require all three paid wires. The [other 73 trials](../../tests/test_allocation_oracle.py) comprise 64 purchases on 14 small systems and nine changes to timing or feedback. They include terminal paths, grouped actions and a full-menu obstruction. The filter and SERV designs had been studied before this comparison. They provide varied applications but are not blind holdouts.

### What changed when the clock was allowed to help?

Each row gives MeMin's returned data states. The baseline clock saturates at first validity. A schedule (L, P) runs through L transient phases, then P repeating phases. Feedback supplies the previous sticky bit. This bit has a mandatory update. Startup consumes the same code budget as every other step.

| Case | Saturating, no feedback | Saturating, feedback | (L, P) | Scheduled, no feedback | Scheduled, feedback |
| --- | ---: | ---: | --- | ---: | ---: |
| time | 3 | 3 | (3, 1) | 2 | 2 |
| feedback | 3 | 3 | (3, 2) | 3 | 2 |
| combined | 3 | 3 | (5, 1) | 3 | 2 |

This changes the required data width from two bits to one. Extra phase bits can consume that saving. In `feedback`, allowing an arbitrary three-input truth table to initialize the two codes would suggest a spurious stationary solution. Only 88 of 256 truth tables can be realized from a reset code through three binary updates. The [exhaustive control](../../tests/test_allocation_oracle.py) checks this distinction. These tests do not prove that perpetual alternation is required. [Five separate AnTT quotations](../../docs/evidence/schedules.json) prove a minimum at a fixed purchase for the compiler's own schedules.

## What does it cost to validate the machines?

The [paired runner](paired.py) alternates expanded then shared, shared then expanded, twice. Each arm starts a fresh Python process on the same KISS bytes, the same RTL and the same native program. Both arms regenerate the plant questions once per design, import each proposed observer, construct and serialize the step obligations and check the evidence. One encoding duplicates the NAND network for each transition. The other checks a [single graph against a matrix](../../docs/frame.md#many-rows-on-a-single-circuit) of concrete rows.

| Linux x86-64, four trials per encoding | Expanded | Shared |
| --- | ---: | ---: |
| Native questions | 642 | 642 |
| Uncompressed transcript bytes | 45,866,402 | 3,474,704 |
| Median wall time | 7.681 s | 2.418 s |
| Range | 7.630–7.731 s | 2.368–2.469 s |
| Median driver peak RSS | 387,018,752 B | 35,434,496 B |

In this [single runner experiment](https://github.com/nazeeh111/WireWitness/actions/runs/51905374761), the replay input shrank by 13.2× and the wall time by 3.18×. The largest child RSS includes the inherited address space, so these figures cannot isolate the checker's own memory. Timings exclude minimization, compiling a new observer, EDA equivalence checks and placement. The separate MeMin processes took just 245 ms in total with 85 ms to construct their inputs. Validating the results took considerably longer than finding them. This comparison supports sharing the step graph. It establishes no speed advantage over MeMin and no general scaling factor.

## Reproduce

The [86 result tables](machines.json) were [regenerated on Linux](https://github.com/nazeeh111/WireWitness/actions/runs/51908202448). All match the original SHA-256 digests. From the repository root, the first command needs only Python. It regenerates every KISS input and checks every output against the independent reference. The second also needs the [EDA and native tools](../../docs/install.md). It verifies the shared encoding against every recorded native transcript digest. Neither requires MeMin.

```sh
python3 -B benchmarks/allocation/paired.py --audit benchmarks/allocation/paired.json
make allocation-compare
```

To repeat minimization and measure both encodings, use fresh output paths, GCC and the [pinned external MeMin source](https://github.com/andreas-abel/MeMin/tree/42106d010eb22cdc1309142bb78c6dda1ae5b66d). Its executable and sources are separate from the WireWitness distribution.

```sh
mkdir -p build
git clone --no-checkout https://github.com/andreas-abel/MeMin.git build/memin
(
  cd build/memin
  git checkout --detach 42106d010eb22cdc1309142bb78c6dda1ae5b66d
  g++ -std=gnu++11 -O2 -fpermissive -I./minisat *.cpp minisat/core/Solver.cc \
    minisat/utils/Options.cc minisat/utils/System.cc -o ../MeMin
)
python3 -B benchmarks/allocation/memin.py --memin build/MeMin --out build/comparison --timeout 15
python3 -B benchmarks/allocation/paired.py --input build/comparison --out build/pair
python3 -B benchmarks/allocation/paired.py --audit build/pair/paired.json
```

A different toolchain may produce different equally valid machines. The paired runner requires identical inputs across arms and repeatable transcripts within each arm. Keep incomplete results if the time limit is reached. For installed area, timing and negative controls see the [separate physical comparison](../../integration/filters/installed.md).
