# Why one fixed follow-up can identify the alarm

[Run the experiment](identify.md) · [Original trial guarantees](trial-proof.md) · [Independent comparisons](../benchmarks/trial/identification.md) · [Trust boundary](verification.md)

A passing [trial](drive.md) checks agreement with **one reference**. After partial or contradictory measurements, `trial-diagnose` asks a different question. **Which Boolean functions could have produced the readings, and how much more observation would identify the actual function?**

For a consistent record, let **F** count the legal pin words whose alarm values are still unknown. Exactly **F additional readings** suffice in the worst case. Even a deterministic experiment that chooses its next move after seeing each answer cannot guarantee fewer. Some words require direct access to the alarm. The same fixed test can attain both minima. The number of *clocks* depends on the plant and on how much direct access is allowed.

## What the experiment assumes

- One unknown, fixed, memoryless Boolean alarm `g` takes the current pin word as input. Every truth table on the reachable words is admissible before measurement. Unreachable words are outside the recovery goal.
- All captures and the new experiment observe the same device. A sampled reset clears a reliable sticky bit and returns the controller to the trial's repeatable start. Legal drives and pin words are independent of the alarm. The experimenter can replay the commands on any surviving table.
- A direct reading returns `g(w)` before the rising edge for word `w`. A sticky reading returns the OR of the alarms since reset, including that edge, after the update. Each enabled reading costs one bit. Both phases may share a clock. Checks of reset, validity and the driven pin word provide no additional information about `g`.
- The prior record is given. A follow-up starts afresh. Each segment costs a reset clock plus one clock per ordinary move, including the last move of a direct test. A strategy is a finite binary decision tree that must return all legal bits correctly for **every** surviving table.

## From readings to the largest possible table

The *support* of a reading is the set of words contributing to its OR. For a direct reading it is just the current word. For sticky it is the entire prefix since clear. Repetitions of a word refer to one table entry. The [diagnosis proofs](../theory/diagnose/Lib.antt) represent a site by its segment, the number of newest words to drop, and the channel. Lists run newest first. `reading-support` and `zero-iff` justify the set calculation.

1. Form **Z**, the union of all supports read low. Every entry in Z must be zero.
2. Set every other legal entry to one. Call this table **M**. If a high reading's support lies entirely in Z, that row and its covering low rows contradict each other. Otherwise M fits, and every survivor's ones are a subset of M's ones (`solve`, `greatest`, `conflict-iff`).
3. For each high reading, remove Z from its support. A remaining singleton forces its word high. These and only these words are forced high. For any other word outside Z, clearing **just that word** in M still satisfies every high row (`high-iff`, `free-iff`, `canonical-pair`).

Thus each free word has two explicit witnesses. Several free words need not vary independently. In the checked example `shared`, a sticky high after words `1, 1, 0` permits `01`, `10` and `11` in table order `g(0), g(1)`. Clearing both entries fails. Add a direct low on the final word and only `01` survives (`repeated`).

## Why adaptivity cannot reduce worst-case cost

Follow any exact tree along the branch taken by M. For each free word `w`, compare M with the matching table obtained by clearing `w`. Some reading on **this one branch** must separate the pair. Otherwise both follow the same branch to the same output, which is wrong for one of them.

Such a reading must contain `w` and **only forced zeros besides it**. Another possible one would keep the OR high after the deletion. This has two consequences.

- The reading returns exactly `g(w)` on *every* survivor, even those that would have taken a different branch. One reading can separate at most one such pair.
- Replay the branch as a fixed list, starting the decoder at M and writing each isolated bit from its answer. This recovers every legal bit. It inherits any common, answer-independent condition on realized lists, including a conjunction of budgets, because M itself is a survivor.

[Strategy](../theory/strategy/Lib.antt) proves the branch argument in `replay`, `necessary`, `isolates`, `projection` and `one`. The construction is `decoder`, `recover`, `freeze` and `transfer`. A physical schedule can be reused only if it remains legal regardless of the answers. The argument allows arbitrarily long finite experiments. It gives no average-cost guarantee and need not hold under a sparse or one-hot prior, an alarm with memory, feedback or noisy measurements.

### Which readings must be direct?

Start at reset and follow only edges labeled by words in Z. A free word is sticky-accessible exactly when it labels **an outgoing edge** of a reached state. Reading sticky there isolates the word. Conversely, the first occurrence of a sticky-isolated word must have been preceded only by forced zeros.

Let **B** count the remaining free words. They each require a direct reading, even with unlimited clocks. Any state set containing reset and closed under all Z edges suffices to prove a word blocked if no edge leaving the set's states carries that word. A legal path to each selected site gives the other direction. Use sticky for accessible words and direct for blocked ones, restarting whenever needed. The F-reading plan then uses exactly B direct readings (`strategy.excluded`, `strategy.certify`).

For example, suppose every segment visits `a` then `b`, and the only prior reading is a final sticky high. Both words are free. One more sticky reading after `a` and a direct reading before the `b` edge recover the table in three clocks including reset. On M, the sticky bit is already high when `b` arrives. No number of sticky observations can distinguish `11` from `10`. This is [`strategy.two`](../theory/strategy/Lib.antt).

## Lower bounds at a direct-reading budget

Let **D** be the permitted direct count, with D ≥ B. Let **C** count clocks on the M branch. In the [clock proofs](../theory/clock/Lib.antt), `Paid` requires every queried segment on that branch to appear in the list of charged segments. It allows many sites per segment and relaxes the ordering of observations. Any physical schedule supplies such a list. The lower bound alone does not construct a legal schedule.

Each distinct free word must occur on a physical move (`visited`). One segment can isolate at most one distinct free word through sticky, since that word must be the first high on M (`one-per-segment`). For F > 0, `minimum` therefore gives

```text
C ≥ F + max(1, F − D)
```

The host strengthens this bound using setup distances.

**If D < F**, at least `k = F − D` distinct targets require sticky. For each sticky-accessible free word, let `d(w)` be the shortest number of forced-zero moves from reset to a state with an outgoing `w` edge. Each such isolation costs a reset and its own prefix. Those moves cannot also visit free words. Sort the setup costs `1 + d(w)` from smallest to largest.

```text
C ≥ F + sum of the first k setup costs
```

The formal `tradeoff` theorem accepts prices `p(w)` bounded by a common direct price `q` and by one plus the source rank on every eligible edge carrying `w`. It proves `C ≥ F + max(0, sum of prices − qD)`. Choose `q` equal to the kth setup cost. Give each accessible word the smaller of its cost and `q`, and each blocked word price `q`. The other D words pay `q` each, canceling the subtraction. Ties are harmless. At D = B, `joint` also connects the minimum-direct plan to its clock bound.

**If D ≥ F > 0**, let `n` be the shortest prefix before *any* free word. This prefix can contain forced ones as well as forced zeros. Charge it once, since later direct readings can reuse the drive. The `first-access` theorem gives `C ≥ F + 1 + n`. With F = 0 no follow-up is needed.

Both arguments use local rank certificates. Reset has rank zero. Every allowed prefix edge from a ranked state must reach a ranked state with rank at most one greater. Hence the source rank lower-bounds the prefix length on *every* path of that kind, including paths with cycles.

### Where the bound loses information

Suppose the first word is known high and a command chooses one of two disjoint branches at that edge. Each branch loops on a different free word. Both require direct access. The first-access bound gives four clocks, but seeing both branches takes six. Each needs its own reset, known word and target. [The regression](../tests/test_trial_inference.py) checks this gap.

Read `recovery.clock_optimal` only at `clock_bound_at_direct`. Equality with `clock_lower` proves optimality there. A gap leaves the optimum open. When the requested budget is below B, `within_budget` is false and the displayed schedule uses B. The host caps the effective allowance at F. The [planner](../src/wirewitness/trial_inference.py) tries several orders and choices of direct sites. A feasible plan can miss the shortest drive.

## When the setup bound is loose

The [AXI example](identify.md#price-two-missing-axi-samples) needs five clocks. Charging the two targets and one setup gives only three. The design must first enter the state where the final word is actually possible. A [finite distance certificate](../src/wirewitness/trial_cutoff.py) captures this additional constraint.

After the initial sampled reset, track four things.

1. The controller state.
2. Whether every word in this segment so far is forced low. Call this a quiet prefix.
3. The set of free words already credited, represented as a bit mask.
4. The number of direct credits used up to the allowance.

Each clock either resets or follows a legal edge. A reset starts a quiet segment in the reset image and preserves the credits and their count. The first free word encountered on a quiet prefix gets credit immediately. A possible high ends quiet, even if unread. On a dirty prefix, the model may skip a new target or take a direct credit if budget remains. The skip is essential when a later reset can expose the same word through sticky.

**Why a credit can come before the corresponding reading.** Follow an exact strategy on the largest surviving table. For each free word w, there must be a reading distinguishing the table with only w cleared. If sticky distinguishes it, the first w in that segment followed only forced zeros. Even a later sticky reading can be charged there. If a direct measurement distinguishes it, a direct credit may be assigned at an earlier occurrence of w. The proof keeps a count of direct witnesses for still-uncovered words. Each token spent removes at least one outstanding witness. The projection uses at most the original budget.

In `clock.json` each row is `[state, quiet, mask, used, distance]`, with bit zero indexing the first entry of `free_words`. Give every missing row the proposed lower bound C. The initial distance is at most one, each successor distance at most its predecessor plus one, and every fully covered row has distance at least C. Induction shows that every complete drive costs at least C. Unlisted sources already have distance C, so their outgoing inequalities follow from the common cap. Cycles impose no time horizon.

[`cutoff.adaptive` and `cutoff.worst-case`](../theory/cutoff/Lib.antt) connect these inequalities to the actual exact strategy and paid reset segments. The proof allows a direct and sticky observation on the same edge. The host assigns the finite indices, bit positions, allowance and transitions. The NAND circuit checks the supplied ranks against reset, ordinary successors, the initial state and the target condition. Its inputs are rebuilt on replay. The theorem does not check that the host emitted this circuit from the RTL.

For a loose setup price the host tries at most 1,024 rows and 4,096 outgoing moves including resets for the distance certificate. If the distance certificate exceeds its limit the compiler tries compressed prices. Both native checkers must still accept any stronger price. The 50,000-move limit on the original joint search is independent of certificate size. [The seven-branch example](../benchmarks/trial/entry.md#large-branching-controllers) shows why a second approach helps.

## Pricing the next distinct word

A reset or a detour can cost more than the sampling edge. When the setup price leaves a gap and the distance table is too large, [entry prices](../src/wirewitness/trial_entry.py) use the previous **distinct** target to bound the cost of reaching the next one. They also account for a visit that several targets need to repeat.

For each free word `w`, let `h(w,s)` be a credit at controller state `s`. Before the latch could have risen, use a common credit `Q(s)`. A word earns its price `p(w)` the first time it is credited on the maximum table's branch. The local conditions for each transition from `s` to `t` carrying word `w` are as follows.

- All credits, prices, reserves and the direct surcharge `T` are nonnegative. At reset `Q` is at most one. The reset itself costs one clock.
- At every state `h(x,s) ≤ Q(s)`. Each `h` increases by at most one per move. Along a forced-zero edge `Q` also grows by at most one.
- If `w` is a target, `R(t,w)` bounds what any **other** target can retain at `t`. Require `h(x,t) ≤ R(t,w)` for each such `x`. Both inequalities below must hold on **every** edge carrying `w`.

```text
p(w) + R(t,w) ≤ Q(s) + 1
p(w) + R(t,w) ≤ h(w,s) + 1 + T
```

The first inequality covers a quiet prefix. The second covers direct access after a possible hit. Take the sum of earned prices plus `Q` if still quiet, or the maximum credit of an uncollected target otherwise (zero for an empty set). A move that adds no new word increases this quantity by at most one. A new word earns `p(w)`, and the next maximum is at most `R(t,w)` because every remaining target differs from `w`. Subtract the accumulated direct surcharges, saturating at zero. The resulting score increases by at most one per clock, including resets.

[`entry.joint-cut`](../theory/entry/Lib.antt) and [`cutoff.adaptive`](../theory/cutoff/Lib.antt) therefore give **C ≥ max(0, Σ p(w) − T D)** on the maximum-table branch under the earlier assumptions. For a nonempty target list, `entry.joint-residual` gives the same lower bound on a common worst-case clock budget for an exact adaptive strategy. The strategy may pass an unread word, or use both channels at one edge.

### Finding small certificates

Start with `R = 0`. Seed each free edge's destination with cost zero and the name of its word. Seed reset with cost one and a separate name. A breadth-first traversal keeps the two nearest **different** names at each state. For target `w`, take the first distance whose origin is not `w`. A third arrival cannot help because at most one origin is excluded. A second traversal follows only forced-zero words for `Q`. A sufficiently high finite rank represents an unreachable quiet state.

Only the nearest origin's own word can need a larger distance. A row therefore stores a base, one exceptional word, its peak and the quiet rank. Check the destination base against the source base and the destination peak against **the source level for the destination's exceptional word**. To bound the remaining credit, use the peak unless the entering word is the exception, in which case use the base. [`entrypack.expand-residual`](../theory/entrypack/Lib.antt) proves that these comparisons imply the per-word conditions.

The compiler also tries letting one destination retain a unit of credit after **every** paid entry into it. Raise its base and peak to at least one. This preserves growth because each incoming edge costs one. Deduct the retained unit when pricing each incoming occurrence. A word can now have price zero. Its repeated visits can support several exits without paying twice for the same clock. Discovery tries a bounded set of states and keeps the stronger price. The theorem permits more general reserves.

Take the cheapest direct price before surcharge and the cheapest sticky price over quiet-reachable sources for each target, accounting for the reserve. For `k = F − D` required sticky readings choose the kth cheapest finite difference between sticky and direct prices as `T`, or zero when k is zero. Each target pays the smaller of its sticky price and its direct price plus `T`. D surcharges cancel the budget debit. This maximizes the bound for those per-word costs. It need not give the best ranks or a tight bound.

[The AXI example](../benchmarks/trial/entry.md) illustrates why a repeat can be unavoidable. Discovery separately tries to continue from a sticky test to nearby direct targets before restarting. If needed it moves one test at a time around expensive gaps and recomputes a shortest path for that order. Only equality between a valid drive and a checked bound warrants `clock_optimal`.

## Two-phase prices

[Run the broadcaster test](phase.md) · [Inspect the score](https://nazeeh111.github.io/WireWitness/phase.html) · [Compare the methods](../benchmarks/trial/phase.md)

The set of credited words survives a reset. Its full bit mask can be expensive to represent in a certificate. Keep **one bit** of this set to select between two price rules. Choose one free word `g`. The phase `b` is zero until `g` earns credit, then one forever. Even a visit to `g` need not change phase. A skipped visit after an earlier possible hit earns nothing.

For each state `s` and phase `b` use nonnegative integer levels `H(b,s)` on an ordinary prefix and `Q(b,s)` on a quiet prefix. A quiet prefix contains only forced zeros since reset. Let `p(w)` be the one-time fee for free word `w`, `T` the direct surcharge and `D` the direct allowance. In either phase require

```text
Q(b,root) ≤ 1
H(b,s) ≤ Q(b,s)
H(b,t) ≤ H(b,s) + 1                     for every move s → w → t
Q(b,t) ≤ Q(b,s) + 1                     when w is forced low
```

If a move first credits a free `w` it leaves an ordinary prefix. For `w` different from `g` use both phase pairs `(0,0)` and `(1,1)`. For `g` use only `(0,1)`. For each permitted pair `(b,c)` check both inequalities, even if a particular drive uses just one mode.

```text
p(w) + H(c,t) ≤ Q(b,s) + 1
p(w) + H(c,t) ≤ H(b,s) + 1 + T
```

The score is the sum of fees for credited words plus the current level, minus `T` times the direct credits spent, saturating at zero. The ordinary growth inequality also covers a quiet prefix becoming dirty without earning credit, since `H ≤ Q`. A reset changes the level to at most one and preserves the credits. The two inequalities pay for both the fee and the new reserve on a first credit. Thus the score grows by at most one per clock. Covering every free word leaves a score at least `max(0, Σ p(w) − D T)`.

[`anchor.joint-cut`](../theory/anchor/Lib.antt) supplies the distance invariant for [`cutoff.worst-case`](../theory/cutoff/Lib.antt). `anchor.joint` gives the lower bound on a common worst-case clock limit for an exact adaptive test. The maximum compatible table supplies a branch on which all the credits are necessary. Another branch may take longer. The proof covers deterministic strategies that choose their next measurements based on earlier answers.

### A strict separation

Start at A. A single gate word moves A to B. Either exit x or y returns B to A. With all three words free and three direct reads available, the drive **reset, gate, x, gate, y** takes five clocks. The setup bound gives four. Even arbitrary uncompressed levels and remainders satisfying the earlier `entry.Residual` rules give at most four after the budget debit. [`fork.one-phase`](../theory/fork/Lib.antt) proves that ceiling by canceling the levels on these three moves.

Use x as the distinguished word. Set fees for gate, x and y to 0, 3 and 2. Before x, set ordinary levels on A and B to 1 and 2. Afterwards use 0 and 1. Quiet levels are always 1 and 2, with no direct surcharge. [`fork.five` and `fork.lower`](../theory/fork/Lib.antt) prove the new lower bound. `fork.route` and `fork.upper` exhibit the matching exact decoder. This separates two small certificate families. The full distance construction can also solve this small instance. A [two-branch example](../benchmarks/trial/phase.md#independent-checks-and-a-negative-example) shows the limit of a single distinguished word.

### The broadcaster download

On the [recorded high at edge 39](phase.md), the possible sticky causes are words 0 and 13. The graph has 30 controller states and 188 distinct labeled transitions. Each reset segment in the AnTT model records its words newest first. An empty segment has a reset cost. Direct alarm and post-edge sticky use distinct sites.

| Native statements | Scope |
| --- | --- |
| [`broadcaster.flexible` and `access`](../theory/broadcaster/Lib.antt) | Every legal four-bit word can have either alarm value in some compatible table. One surviving table forces at least 16 readings including 12 direct in each exact strategy. |
| [`broadcaster.checked`, `tariff` and `minimum`](../theory/broadcaster/Lib.antt) | The local conditions hold on the listed graph. A common budget allowing at most 12 direct readings must allow at least 23 clocks. |
| [`instrument.trace`, `coverage`, `paid`, `exact`, `counts` and `upper`](../theory/instrument/Lib.antt) | The chosen graph edges connect in four reset segments. The decoder is exact and attains 23 clocks, 16 readings and 12 direct. |
| [`instrument.issued`, `recorded` and `identified`](../theory/instrument/Lib.antt) | The serialized commands match the quoted calls. The alarm high at 7 and 13 fits the prior and prints the quoted replies. Any compatible table with those replies agrees on all 16 legal words. |

[The host binding](../tools/check_broadcaster.py) compares the exact triples, levels, fees and pin order with the graph and download. [The input labels](../theory/instrument/Bytes.antt) cover indices 0 through 35, including every active move used by this drive. Wrapper bytes are checked by digest. The upper proof concerns these selected command and reply blocks. The VCD interpretation and SystemVerilog implementation are checked separately as described in [the hardware comparison](phase.md#how-far-does-the-evidence-reach).

## The seven-lane download

[Try the recorded investigation](recovery.md) or [open the report](https://nazeeh111.github.io/WireWitness/recover.html). The [model](../theory/lanes/Model.antt) assumes a direct high on 14 after the prefix 0,14. It lists 21 ordinary transitions, the 14 still-free words and 15 compressed rank rows. The statements use all finite traces starting at reset, including arbitrary repetitions in the terminal state. They run independently of the host's search and NAND generator.

| Checked statements | What follows |
| --- | --- |
| `lanes.step`, `follow`, `aligned` | From every safe phase of the [controller model](../theory/lanes/Lib.antt), every 3-bit input preserves a legal trace. Inputs 6 and 7 select the same lane. The issued active words and resets agree with that model. |
| `lanes.Model.price` and `minimum` | The local prices force at least 28 clocks in the worst case for any exact adaptive strategy, regardless of direct allowance. |
| `optimal`, `paid` and `enabled` | A decoder identifies every legal bit in 28 clocks with 14 readings, seven direct. The all-high branch forces both reading minima. The issued schedule enables exactly these sites. |
| `issued` | Serializing the schedule yields the 28 quoted `ww_read` rows byte for byte. |
| `recorded` and `identified` | The model alarm fits the prior and prints the 14 recorded response rows. Every alarm matching those bytes and the prior agrees with it on all 15 legal words. |
| `lanes.Monitor.source` and `replay` | A [single list of eight four-bit constants](../theory/lanes/Monitor.antt) generates all 470 bytes of `recovered.sv` in a fixed template. Independently evaluating those same bits reproduces the prior and all reply rows. |
| `table`, `exact`, `reset`, `edge` and `history` | The modeled expression agrees with every surviving alarm at every legal word. Its latch clears on reset and agrees with the specified sticky update on every finite sequence of legal words since clear. |

[The host check](../tools/check_lanes.py) compares the [AnTT literals](../theory/lanes/Bytes.antt) to the downloaded `readback.sv` and [readings.txt](../examples/trial/branch_test/readings.txt). The blocks contain 1,559 and 339 bytes respectively including line endings. The host pins the surrounding wrapper and framing by digest and checks the individual download against the ZIP. The host also compares every byte of the recovered file with the quoted source. The AnTT argument concerns the serialized rows, the explicit controller and the modeled monitor expression. The serializer fixes the ports and wrapper. The proof does not parse arbitrary HDL or verify a SystemVerilog compiler. Interpreting SystemVerilog and the VCD, establishing that the physical machine implements this model and attributing the measurements to one device remain external. [Four Yosys checks](recovery.md#check-the-hardware-independently) test the implementation boundary separately.

## What the executable evidence checks

[Diagnosis](../src/wirewitness/trial_diagnose.py) replays the original trial and reads enabled samples through the [waveform parser](../src/wirewitness/trial_wave.py). The [question builder](../src/wirewitness/trial_inference_claims.py) combines host checks with finite NAND obligations.

| Stage | Evidence |
| --- | --- |
| `consequences` | The host reconstructs supports from the schedule. The circuit checks the low union and the named reasons for high entries or a conflict. |
| `alternatives` | A selector ranges over M and every individual free-word deletion. Chronological sticky updates and direct levels must reproduce the observed bits. |
| `isolates` | The host checks path indices, connectivity and unique targets. The circuit checks closure, exclusion for mandatory direct targets and forced-zero setup for sticky sites. |
| `setup_clocks`, `tradeoff` | The host selects the graph, targets and allowance. The circuits check rank inequalities, prefix charges, ordering when selecting a subset, and the sum. An optional direct purchase also needs a valid plan. |
| `trial_anchor.question` | The host binds state and word rows to the phase selector. The circuit checks both phase rules and resets, the exact sum and every carry. |
| `entry.question` | Given the host-selected exceptional word per state and optional reserve state, the circuit checks rank order, both growth constraints, the remaining credit, both affordability inequalities, arithmetic carries and the sum after charging the direct allowance. |

[Both native Rattle programs](../src/wirewitness/proof.py) must accept the completed Boolean evidence. Replaying `closed.ww` checks those questions alone. Use `trial-diagnose --replay` with the original inputs to also rebuild the questions and artifacts. The [AnTT receipt](evidence/antt.json) records 19 diagnosis, 24 strategy, 16 clock, 12 distance, 16 entry-price and 20 seven-lane claims in both kernels, with zero axioms and zero native items for those claims. [The check driver](../tools/check_antt.py) selects the statements.

These are separate checks. The host still binds RTL, legal words, reset semantics, capture bytes, graph, sites and prices to the questions. No theorem verifies that entire translation, the [generated readback RTL](../src/wirewitness/trial_rtl.py), the origin of a measurement or electrical timing. Survivor counts and first-split estimates are host calculations. The [end-to-end tests](../tests/test_trial_diagnose.py) exercise replay, mismatches and modified artifacts. A failed or resource-limited check gives no new certified verdict.
