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

For a loose setup price the host tries at most 1,024 rows and 4,096 outgoing moves including resets for the distance certificate. A size limit on this optional construction leaves the earlier bound in force. Claiming the larger price still requires both native checkers. Discovery uses an independent 50,000-move limit and keeps a feasible schedule when interrupted. [The seven-branch example](../benchmarks/trial/identification.md#where-planning-stops-short) shows why a gap matters.

## What the executable evidence checks

[Diagnosis](../src/wirewitness/trial_diagnose.py) replays the original trial and reads enabled samples through the [waveform parser](../src/wirewitness/trial_wave.py). The [question builder](../src/wirewitness/trial_inference_claims.py) combines host checks with finite NAND obligations.

| Stage | Evidence |
| --- | --- |
| `consequences` | The host reconstructs supports from the schedule. The circuit checks the low union and the named reasons for high entries or a conflict. |
| `alternatives` | A selector ranges over M and every individual free-word deletion. Chronological sticky updates and direct levels must reproduce the observed bits. |
| `isolates` | The host checks path indices, connectivity and unique targets. The circuit checks closure, exclusion for mandatory direct targets and forced-zero setup for sticky sites. |
| `setup_clocks`, `tradeoff` | The host selects the graph, targets and allowance. The circuits check rank inequalities, prefix charges, ordering when selecting a subset, and the sum. An optional direct purchase also needs a valid plan. |

[Both native Rattle programs](../src/wirewitness/proof.py) must accept the completed Boolean evidence. Replaying `closed.ww` checks those questions alone. Use `trial-diagnose --replay` with the original inputs to also rebuild the questions and artifacts. The [AnTT receipt](evidence/antt.json) records 19 diagnosis, 24 strategy, 16 clock and 12 distance claims in both kernels, with zero axioms and zero native items for those claims. [The check driver](../tools/check_antt.py) selects the statements.

These are separate checks. The host still binds RTL, legal words, reset semantics, capture bytes, graph, sites and prices to the questions. No theorem verifies that entire translation, the [generated readback RTL](../src/wirewitness/trial_rtl.py), the origin of a measurement or electrical timing. Survivor counts and first-split estimates are host calculations. The [end-to-end tests](../tests/test_trial_diagnose.py) exercise replay, mismatches and modified artifacts. A failed or resource-limited check gives no new certified verdict.
