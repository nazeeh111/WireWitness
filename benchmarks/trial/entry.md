# How much can a follow-up drive cost?

[Try the recorded example](https://nazeeh111.github.io/WireWitness/recover.html) · [Reproduce the measurement](../../docs/recovery.md) · [Proof and assumptions](../../docs/identification-proof.md#pricing-the-next-distinct-word) · [Earlier experiments](identification.md)

On the AXI Stream skid buffer with unconstrained inputs, keep only the direct alarm reading at edge 7. It is low. There are 32,768 possible alarms on the 16 legal four-bit words. How quickly can you identify the one in the device?

**Twenty clocks suffice, including four resets. Even unlimited direct access cannot save the twentieth clock.** The old lower bound was 16. The old drive took 24. The new drive uses eleven direct readings and four sticky readings.

## The extra visit

Allow all binary source and sink inputs for this experiment. Read each word left to right as `s_axis_tvalid s_axis_tready m_axis_tvalid m_axis_tready`. The captured low fixes `1010`. Every other word needs an isolating reading on the worst branch.

1. Fifteen different words require at least fifteen active edges.
2. Four of them, `0000`, `0001`, `1000` and `1001`, occur only at the first active edge after reset. Charge four resets.
3. Both `0011` and `1011` leave state 3 for state 2 in the imported graph. The only entrance to state 3 is labeled `1110`. Observing both exits requires at least two visits to `1110`. Only one visit can count as a new word. Charge one more clock.

The machine-readable certificate lets state 3 retain a unit of credit. It charges zero for `1110` and two each for the two exits. This covers both entries and both exits, including the repeat. [Entry prices](../../src/wirewitness/trial_entry.py) check these inequalities on the graph. The checker does not need an enumerated search over visited subsets.

## Direct comparison to the released compiler

The [upgrade test](../../tests/check_trial_upgrade.py) obtains the original drive from the SHA-256-pinned 0.12.0 Linux distribution. Both hosts read the same generated Icarus VCD at the same direct allowance. The stimulus uses the original reference monitor. Both drives run in Icarus and both recovered monitors must answer their respective tests identically.

| AXI input rules | Retained response | Tables | Direct limit | 0.12.0 lower / drive | New lower / drive |
| --- | --- | ---: | ---: | ---: | ---: |
| Hold through stalls, quiet first cycle | `alarm@11 = 0` | 8,192 | 13 | 14 / 19 | 15 / 15 |
| Unconstrained | `alarm@11 = 0` | 32,768 | 15 | 16 / 23 | 19 / 19 |
| Unconstrained | `alarm@7 = 0` | 32,768 | 15 | 16 / 24 | 20 / 20 |

[Linux run with alternative checker builds](https://github.com/nazeeh111/WireWitness/actions/runs/52838038423) · [Run with release checker builds](https://github.com/nazeeh111/WireWitness/actions/runs/52844013127). All three new schedules take eleven direct readings. The limits in the table are allowances. The older results remain replayable.

## Fixed graphs and all surviving tables

[The comparison](retained.py) uses the [published control graphs](../../docs/drive.html) and checks them against their embedded ZIPs. It tries each scheduled reading in isolation, with its reference value. For each ambiguity it compares the minimum direct allowance and an allowance equal to the number of free words. The earlier planner runs in the same process. Only the three rows above additionally compare two installed releases on actual capture bytes.

A bit vector represents each pin word across **all** Boolean tables. The reference simulation follows every proposed move, updates the physical latch in parallel, selects survivors and checks that each requested reading returns the target bit on every survivor. Both follow-up schedules must isolate every free word once and obey the budget. The two native Rattle programs check the generated isolation and price questions.

| [One retained site](retained.json) | Budgets | Shorter drives | Higher bounds | Meet bound | Combined clocks before / after |
| --- | ---: | ---: | ---: | ---: | ---: |
| AXI with both traffic rules | 14 | 11 | 13 | 14 | 266 / 229 |
| AXI with free inputs | 18 | 16 | 16 | 18 | 431 / 375 |
| Four-port arbiter | 4 | 0 | 0 | 4 | 29 / 29 |
| All | 36 | 27 | 29 | 36 | 726 / 633 |

These were development cases. The modest sample and repeated controller structures preclude a population estimate. The [118 native questions](https://github.com/nazeeh111/WireWitness/actions/runs/52844013127) cover isolation and prices for these comparisons. The graph import and bit-vector simulation are external.

**A second check after freezing the planner.** [All chronological pairs](pairs.json) from the same three tests give 58 pairs. The first answer must agree with the reference because a mismatch terminates the harness. Both possible final answers give 116 records. Two arbiter records already identify the table. The other 114 give 228 endpoint comparisons. **224 meet the bound**, up from 13. The planner shortens 166 drives. Four cases retain a one-clock gap.

| Input rules | Sites | Answers | Direct limit | Lower / drive |
| --- | --- | --- | ---: | ---: |
| AXI with both rules | `sticky@5 alarm@9` | 0, 0 or 0, 1 | 9 | 11 / 12 |
| AXI with free inputs | `alarm@9 sticky@19` or `alarm@9 sticky@21` | 0, 0 | 7 | 25 / 26 |

**An unseen controller.** The two-sink [ZipCPU broadcaster](../../integration/fanout/README.md) was held out. Of its [28 comparisons](../../integration/fanout/measured.json), seven shortened, no price improved and none closed. The remaining intervals span one to five clocks. The setup and entry conditions do not capture all the costs of moving between FIFO states. The protocol, inputs and planner hashes are recorded with the experiment.

## Independent searches and ablations

[Separate shortest paths](entry.py) recompute the price for each word without the two-origin compression or the one-state reserve. On the [same small exhaustive suite](identification.md) of 35,519 direct allowances, the compressed unreserved price matches this separate calculation in every case. It beats the setup bound 4,241 times and loses 4,502 times. Taking the larger raises the tight count from 29,376 to 33,463, a gain of 4,087. The earlier distance certificates already close the 6,143 gaps on these small graphs. The benefit here is a smaller alternative representation on graphs that exceed the distance-table limit. A greedy chain alone is shortest in 30,758 cases.

On 16 three-state graphs with repeated labels, four fixed-bit assignments and varying allowances, 112 budgets were insufficient and 208 feasible. Of the feasible cases, setup was tight on 144, unreserved entry prices on 136 and their maximum on 168. Removing the direct surcharge made the entry price loose in every case. These cases simulate the maximum table and each one-word deletion.

[The adaptive check](adaptive.py) uses a separate finite-horizon decision procedure. It explicitly carries a latch for each surviving table, offers free sticky reads and allows simultaneous direct reads. Every possible answer must have a winning continuation. Synthetic priors can contain correlated OR constraints that need not arise from an actual capture on that controller. Out of 350 seeded draws, 236 are ambiguous and 62 have correlated priors. For 639 feasible allowances no tested bound exceeds the adaptive optimum. The unreserved bound is tight on 461 and the strengthened one on 478. The chain alone is suboptimal 107 times. [Two examples and a deliberately excessive charge](adaptive.json) are retained. This comparison uses Python evaluation of seeded gates. It is independent of the strategy theorem and separate from native replay.

## Large, branching controllers

Each reset selects one of n branches. Each branch emits a free word, a known high, then a different free word that repeats. A single segment can visit only one branch. Its last word needs direct access. The [earlier search](frontier.json) first lost the short drive at seven branches.

| Branches | Unresolved words | Previous clocks | New lower / drive | Rank rows | Price gates |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 5 | 10 | 20 | 20 / 20 | 11 | 8,584 |
| 7 | 14 | 42 | 28 / 28 | 15 | 13,380 |
| 24 | 48 | 144 | 96 / 96 | 49 | 49,734 |
| 63 | 126 | 378 | 252 / 252 | 127 | 155,762 |

[Raw results](entry.json) include every tested size. The largest row has 189 moves. A separate rank for every target at every state would need 16,002 levels. There are 2¹²⁶ surviving tables. The experiment checks a single drive and a compact price without generating the tables. These are constructed controller graphs. The [seven-lane case](../../docs/recovery.md) also has actual RTL, an issued command and reply proof and a hardware comparison.

## Reproduce

From a [built checkout or Linux archive](../../docs/install.md) with both native checkers, run the following under Bash. `make trial-study` includes the same comparisons. `--native` changes whether the transcript is checked. The JSON alone cannot establish that either executable ran.

```sh
set -eo pipefail
export PYTHONPATH="$PWD/src"
python3 -B benchmarks/trial/entry.py --native | cmp benchmarks/trial/entry.json -
python3 -B benchmarks/trial/adaptive.py | cmp benchmarks/trial/adaptive.json -
python3 -B benchmarks/trial/retained.py --native | cmp benchmarks/trial/retained.json -
python3 -B benchmarks/trial/retained.py --pairs --native | cmp benchmarks/trial/pairs.json -
python3 -B integration/fanout/study.py --native | cmp integration/fanout/measured.json -
```

Each row below is a single GNU time observation on a GitHub-hosted Ubuntu runner. These are whole command measurements including Python, generation and verification. They do not estimate typical end-user latency. The [one-site run](https://github.com/nazeeh111/WireWitness/actions/runs/52838038423) used the normal CI builds. The [entry study](https://github.com/nazeeh111/WireWitness/actions/runs/52753969798) and [paired and held-out runs](https://github.com/nazeeh111/WireWitness/actions/runs/52854959078) used the released pair.

| Study | Questions | Seconds | Peak KiB |
| --- | ---: | ---: | ---: |
| Unreserved prices and branch scaling | 4,279 | 15.50 | 73,564 |
| One retained reading | 118 | 1.33 | 50,980 |
| Two retained readings | 745 | 6.00 | 84,256 |
| Broadcaster plus Icarus transition comparison | 70 | 1.88 | 54,396 |
