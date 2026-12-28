# How far can one reading reach?

[Try eleven banks](https://nazeeh111.github.io/WireWitness/drive.html?case=wide-boolean) · [Raw measurements](capacity.json) · [Reproduce](capacity.py) · [Proof and assumptions](../../docs/trial-proof.md#charging-individual-faults)

A low sticky sample can exclude many wrong alarms at once. Enumerating every group can take exponential space. For some controllers a single integer per state suffices. We give a price to each single-word error and bound the total price any one reading can expose. The same state information suggests clock prices and test commands. Both lower bounds must survive separate checks.

## Two setup slots

With eleven banks and a denial code, a wrong alarm can flip its output on any one of the twelve words. Assign one point to a bank and two to denial. Before a hit, at most two banks fit in the setup window. At or after a hit, only the missed first hit could make a sticky reading disagree. Each direct read tests one word. **One reading covers at most two points on any drive. Thirteen points need seven readings.**

For `n` banks and `k` slots in this study, the same argument needs at least one reading for denial and at least `ceil(n/k)` for banks. A test must issue every bank word and denial at least once. Each group of at most `k` banks needs its own reset. Partition the banks into groups, insert a reset before each group and test denial immediately after the first full group. This attains both prices without a direct sample. Each bank occurs on a segment whose final low rules out every false positive in that segment. The high after the first segment then forces a true denial. This sufficiency argument includes errors on several words at once.

## Results

All 17 [previously measured windows](prefix.md) reached both formulas with the new construction, including the eight where the prefix method returned the original reading bound of two. These examples informed the design of the method. They are synthetic scaling controls, not a held-out population.

| Banks | Slots | Independent prefixes, clocks | Constructed clocks | Readings | Price bytes | Host ms | Peak KiB | Native ms |
| --: | --: | --: | --: | --: | --: | --: | --: | --: |
| 3 | 2 | 8 | 6 | 3 | 49 | 3.48 | 381 | 7.73 |
| 11 | 2 | 24 | 18 | 7 | 65 | 9.97 | 1,519 | 16.30 |
| 13 | 6 | 28 | 17 | 4 | 77 | 26.55 | 3,860 | 35.85 |
| 32 | 2 | 66 | 49 | 17 | 107 | 34.61 | 6,402 | 45.78 |

**A stress case with shortcuts.** A separate 85-state graph offers 42 triples of bank words twice in order and then a denial. Nine extra choices per slot can skip forward. The 1,009 moves have 127 distinct words. The constructor prefers unused words that leave the most credit for later. It uses 129 clocks with two resets and three readings, against 341 clocks for the independent prefixes. The clock lower bound here allows zero direct reads. A denial leads back to the start with sticky still high, so extra access matters to the pricing argument.

This case exposed a real implementation limit. Building every edge comparison at the width of the total bill needed more than 524,288 gates. The [current encoder](../../src/wirewitness/trial_claims.py) checks discarded high bits and carries and uses 397,841 NANDs for the clock question. The per-word reading question needs another 246,430. The reading price data alone occupy 536 bytes. The full five-question transcript occupies 9,146,216 bytes. Construction took 665 ms at the median, peaked at 89,828 KiB of traced Python allocations and used 658 ms for one native run. A compact mathematical certificate can still be expensive to encode.

## Where the method loses

The [four-word corpus](prefix.py) has 6,272 Boolean cases. An independent search keeps all 16 truth tables and their simultaneous latch levels. It computes minimum readings with unrestricted direct access. A second breadth-first search finds the shortest drive for each direct budget from zero through four, including impossibility. It samples sticky after every edge for free and can also sample the raw bit. There is no benefit from paying twice for the same word when minimizing time.

- The price construction returned a table in 2,800 cases. Counting absent tables as the trivial bound of one, it beat disjoint packing 104 times and was weaker 3,256 times. Taking the larger of the two matched every exact reading count on this corpus. For example, a word on a reachable low cycle receives no credit because repetitions are charged. The prefix method can still remember that this word occurred.
- Of 4,600 nontrivial scaled clock bounds tried at feasible budgets, only **868** were tight. None exceeded the reference optimum. These are tests of the pricing component. The planner keeps an existing clock bound when stronger and can use search to close gaps.
- No completeness claim follows for larger or different graphs. The shortcut can fail to construct a matching drive. A weak certificate or a resource limit leaves a gap, not a proof of impossibility.

## Method and reproduction

```sh
python3 -B benchmarks/trial/capacity.py
python3 -B benchmarks/trial/capacity.py --native
python3 -B benchmarks/trial/capacity.py --out build/capacity-local.json
```

The first command reruns both small searches, regenerates the schedules, assembles the native questions with the recorded split trees and compares transcript hashes. The second also submits them to both Rattle programs. The third records new measurements in a fresh file and requires both programs. The [recorded Linux run](https://github.com/nazeeh111/WireWitness/actions/runs/52339652884) generated and replayed 90 questions in 18 transcripts totaling 11,626,333 bytes.

Each large case checks conformance over all Boolean alarms, deletion witnesses, packing, clock price and reading price. At 127 legal words the first question has 127 free bits. Its split tree represents a proof over all assignments without listing the truth tables. The small oracle is a Python comparison. These benchmarks start at the control graph. [A separate RTL test](https://github.com/nazeeh111/WireWitness/actions/runs/52336205311) imports the eleven-bank controller and verifies its generated artifacts.

The baseline is `trial_search._simple`, a shortest prefix per uncovered obligation from reset. It is the fallback when product search runs out of room. This comparison is with that fallback, not a speedup over the full previous planner. The study calls the constructive method on all 18 graphs with solver calls disabled. The CLI first tries it above eight disagreement groups. Small cases retain the existing planner and may use the interactive prefix proof.

Host time is the median of seven warm runs of drive construction, deletion witness selection, price checking and compilation of the five questions on Linux x86-64 with CPython 3.13.18. The peak comes from a separate `tracemalloc` run. Native time is one wall measurement of `proof.check` including serialization, search and replay. No timing includes building the software or importing RTL. Process memory outside the traced allocations is excluded. Price bytes count only the canonical `read_capacity` object. NANDs measure verification work. Neither is an FPGA resource estimate.
