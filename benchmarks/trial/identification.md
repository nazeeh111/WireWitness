# What does it cost to identify the alarm?

[Reading search](identification.py) · [Clock search](clocks.py) · [Planner comparison](recovery.py) · [Arbiter simulation](../../integration/arbiter/readout.py)

The task is to recover the **entire unknown Boolean table on legal pin words**. Checking a proposed table can take far fewer samples. The controller is fully controllable, with one repeatable sampled reset. The alarm is fixed, memoryless and has no feedback. A direct read samples the current word's alarm. Sticky returns the OR of all alarms since reset, including the current word. Costs below cover further testing after the initial evidence.

A **belief** is the set of tables still possible. A **free word** has both outputs among those tables. Let **F** count free words. Starting at reset, follow only words forced low. Sticky can isolate any free word on an edge leaving a state reached this way. Let **B** count the remaining free words.

## Can adapting the next reading help?

For every belief tested, one fixed schedule attained both adaptive worst-case minima, **F readings including B direct**. The largest surviving table sets every free word high. Clearing any one of those words also gives a survivor. On the largest table's path, an adaptive strategy must separate each of these alternatives. Each distinguishing read isolates just one free word and works for every survivor. See the [strategy theorems](../../theory/strategy/Lib.antt).

[The reading reference](identification.json) enumerates every reachable sticky query by tracking controller state and the set of words since reset. It starts with all tables and closes the beliefs under both answers to each query. Two dynamic programs independently minimize total and direct reads. Adaptive search tries every informative split and charges its worse branch. Fixed search picks an unresolved pair, tries each separator and applies it to all indistinguishable groups at once. Tests can restart freely here. The second search checks that a single solution reaches both minima.

| Reachable graph family | Controllers | Distinct query menus | Menu and belief pairs | Controller and belief pairs |
|---|---:|---:|---:|---:|
| All subsets of 12 possible edges on two states and three words | 3,032 | 26 | 935 | 120,092 |
| Three states, one distinct outgoing word each plus a fourth at any state, all destinations | 84 | 36 | 4,382 | 10,230 |

All states and words must be reachable from state zero. Identical menus share search results. Of **130,322** controller and belief pairs, 25,600 were already solved and 41,654 had correlated free outputs, with fewer than `2^F` survivors. There are only **5,317** distinct menu and belief pairs. Reusing these pairs makes the observations statistically dependent.

**A prior can reverse the result.** Suppose exactly one of four ordered words fires. A sticky read after the second word selects a half. Reading the first or third prefix on a fresh run identifies the word in two adaptive readings. The best fixed test needs three. This control lies outside the unrestricted Boolean model. The comparison also leaves expected cost and one-shot continuations open.

## How short is the generated drive?

[The clock reference](clocks.json) retains the 84 three-state controllers and the 244 two-state controllers with three or four moves. Of 19,365 controller and belief pairs, 3,296 were solved. Each search starts with a paid reset and tracks state, all tables' latch bits, unresolved table pairs and remaining budgets. Each clock can reset or take a move and sample either channel, both or neither.

Breadth-first search separates all pairs in at most F reads. A second search separates only the largest survivor from its rivals, with unlimited total reads. This lower bound on adaptive worst-case clocks matched the shortest fixed drive at every tested direct allowance from B through F. Both references use Python's standard library without importing WireWitness.

[The comparison](recovery.json) supplies the production [planner](../../src/wirewitness/trial_inference.py) with forced values and branch counts from enumeration. It checks each drive's transitions and distinct answer signatures on all survivors. A separate baseline takes a shortest path from reset per target. The ordering heuristic tries several target orders and finds shortest connections within each order. The current planner also explores other orders, tracking the controller state, whether all prior words in this segment are forced low, the covered targets and the direct count. The optional search stops after a budget of 50,000 outgoing moves including resets, or when the existing schedule already meets its lower bound.

| Comparisons | Ordered heuristic shortest | Current drive shortest | Setup bound exact | Additional distance certificates |
|---|---:|---:|---:|---:|
| 16,069 at minimum direct access B | 14,853 | 16,069 | 14,247 | 1,822 |
| 35,519 over all allowances including B | 30,877 | 35,519 | 29,376 | 6,143 |

At B, separate tests cost 83,740 clocks in total, the ordered heuristic 63,620 and the current planner 61,778. The current planner shortened 7,544 tests relative to separate runs. Of 14,170 cases with B below F, one more direct read reduced the optimum in 4,294. These counts are for the stated finite families. Different budgets on the same graph share structure.

**Where the heuristic lost five clocks.** From reset, word 0 enters a state where 3 loops and 2 exits to a state with only a 1 loop. High sticky readings on prefixes `0 2` and `0 3` leave ten tables. With three direct reads the ordered heuristic drives `0 2 1`, `0 2`, `0 3`, each after reset. That costs ten clocks. A single reset followed by `0 3 2 1` needs five, sampling sticky on 0 then reading directly. The current planner finds this route. Visiting 3 before the irreversible exit saves two restarts.

**What was checked.** [Both Rattle programs](https://github.com/nazeeh111/WireWitness/actions/runs/52657310276) checked 66,723 fixed questions covering isolation, direct access, setup prices and the additional [distance inequalities](../../docs/identification-proof.md). The 293 batches contain 28,468,303 NAND gates. The JSON records a digest of the concatenated replay frames. A single Ubuntu run of `recovery.py --native` took 44.35 seconds and reported 38,192 KiB maximum resident size under GNU time. This includes the reference searches, frame construction and verification. It is a single observation, with no claim about typical end-to-end performance. The 210,600,759 bytes of frames are regenerated in batches.

The input partition into fixed and free words comes from the independent table enumerator. No VCD, RTL elaboration, assumption translation or physical measurement is verified in this sweep. In the JSON, `certifiable` counts equality with the setup price alone. `distance_certificates` counts additional closed gaps. The largest distance table here has 30 rows.

**An earlier experiment.** At B the clock reference also prices the cheapest intervening moves before each direct target, from reset or another target's destination. This raises tight cases from 14,247 to 15,447 after subtracting solved cases from both JSON counts. The production [entry price](entry.md) now includes this case and also permits carrying credit through a paid visit. In the `mutual_predecessors` control two loops each claim the other as predecessor, ignoring the cost of entering the loop state. Both bounds give four clocks and the minimum is six.

## Where planning stops short

The table below freezes the 0.12.0 planner. The [subsequent comparison](entry.md#large-branching-controllers) checks the shorter production drive and its lower bound.

[Independent tests](frontier.py) track the physical sticky bit of the largest possible table and each one-word deletion. They compare that simulation to the smaller graph used for crediting words. On 64 three-state graphs with five words, four assignments of forced bits and all direct allowances, both searches agreed on 1,280 cases. The 272 cases with insufficient direct access have no solution at the tested allowance.

A useful negative control has paths `x y a` and `y x b`. At two direct readings, taking sticky on each first word and saving direct access for a and b costs eight clocks. A deliberately incorrect search forces direct readings of fresh words after sticky rises. It returns ten. The [checker](../../src/wirewitness/trial_cutoff.py) must include the choice to pass an unread word.

For the [larger comparison](frontier.json), each reset picks one of n branches. Branch i presents a free word Aᵢ, a known high and then a repeating free word Bᵢ. Every Bᵢ requires direct access. No segment can visit two branches. Every branch therefore costs at least four clocks including reset. Sticky on Aᵢ and direct on Bᵢ attain this price. A separate simulator distinguishes all compatible tables on that drive.

| Branches | Tables | Minimum by argument | Setup lower bound | Ordered | 0.12.0 default | 250,000 moves |
|---|---:|---:|---:|---:|---:|---:|
| 5 | 1,024 | 20 | 15 | 30 | 20 | 20 |
| 6 | 4,096 | 24 | 18 | 36 | 24 | 24 |
| 7 | 16,384 | 28 | 21 | 42 | 42 | 28 |

The last graph has only 15 states and 21 moves. The ordered heuristic groups the sticky sites first and pays for another reset before each direct site. Bounded exploration can exhaust its budget before finding the interleaved route. The higher limit is a Python experiment. This table reports host search and independent simulation. The separate sparse proof has its own size limits.

## Does a cycle bound improve existing RTL tests?

This separate [screen](controllers.py) concerns **checking a reference alarm**. It fixes connectors on reused projects, removes probe purchasing and sets the drive search limit to zero. [Raw records](controllers.json) include added observations, source digests, moves and uninterrupted walks. No case improved the existing reading lower bound.

| Project | Non-alarm words | Existing reading bound | Result |
|---|---:|---:|---|
| AXI Stream | 15 | 9 | At most 12 per segment gives only three readings including the hit |
| Arbiter | 9 | 2 | A 16-move quiet walk visits all nine |
| SERV aligner | 14 | 4 | A 16-move walk visits all 14 |
| OpenTitan filter | 14 | 11 | A 32-move walk visits all 14 |
| AXI-Lite write | — | — | Multiple reset images prevent a deterministic trial |

The last two successful walks include hits. They rule out a smaller cap on **all** segments, while a low sticky reading requires a quiet prefix. A failed greedy walk is inconclusive. These designs were already known during development.

## Reproduce from the repository root

Use Python 3.10 or later and the [project toolchain](../../docs/install.md) with both native programs. Omit `--native` to generate identical input frames without checking them. The last command checks the existing JSON directly.

```sh
python3 -B -O benchmarks/trial/identification.py | cmp benchmarks/trial/identification.json -
python3 -B -O benchmarks/trial/clocks.py | cmp benchmarks/trial/clocks.json -
python3 -B -O benchmarks/trial/recovery.py --native > build/trial-recovery.json
cmp benchmarks/trial/recovery.json build/trial-recovery.json
python3 -B -O benchmarks/trial/frontier.py --compare | cmp benchmarks/trial/frontier.json -
python3 -B benchmarks/trial/controllers.py
```

The small graphs deliberately permit exhaustive table enumeration. These studies focus on readings and clocks. They do not evaluate waveform parsing, RTL equivalence or physical FPGA timing.
