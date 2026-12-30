# How a short trigger test earns its bounds

[Run a trial](drive.md) · [Worked AXI proof](../integration/axis_scan/trial/README.md) · [Independent comparison](../benchmarks/trial/README.md) · [Trust and replay](verification.md)

WireWitness asks whether observations of a candidate alarm force it to agree with a reference on **every legal input word**. The test can be much shorter than a trace of every response. A proof about the test has to account for the responses we never read.

| Question | Evidence |
| --- | --- |
| Would any wrong alarm pass? | A Boolean refutation over **all** candidates in the chosen family, using exactly the retained readings |
| Would removing this reading matter? | A legal rival that disagrees at that reading and passes all the others |
| How many direct reads are unavoidable? | An invariant of low sticky prefixes, explicit hidden disagreements and a lower bound for hitting every hidden group |
| How many clocks are unavoidable at that budget? | Prices on required events, credit at each control state, local corrections or a lower bound on reset segments |
| Could a different test use fewer readings in total? | Wrong alarms and a bound on which of them any one reading can expose |

## One circuit, two sampling phases

Let `f(w)` be the reference alarm for the current pin word `w` and `g(w)` the candidate. Both are **fixed combinational functions**. Both see the same legal command sequence. Neither can affect the plant. There is one reliable reset, one shared notion of validity and a trusted sticky register for each function.

Each reset consumes a clock and clears both registers. At an ordinary clock the direct site observes `g(w)` **before** the edge. The sticky site observes `previous OR g(w)` **after** the update. A test is sufficient when every candidate agreeing at its chosen sites agrees with `f` on the entire word domain. Inputs on which the alarm can never be evaluated do not count. Equivalence of truth tables does not establish source identity.

The analysis has two scopes. The source monitor must be exact at the project's stated start condition. The trial domain is reachable after a sampled reset. [The compiler](../src/wirewitness/trial.py) reconstructs the transition table on the actual pins of that detector. Two top-level pins may carry the same value without being the same physical position. A different detector, prior or connector can have a different test cost.

### Discarding stale data after a reset

The control projection must have a single reset image. Sometimes the converter clears a valid bit but retains the associated data. In that case the compiler can propose a function `p` that replaces the payload by zero whenever validity is inactive. The following are the important conditions.

- Applying `p` twice is the same as applying it once.
- All resets land at the same projected state, with an actual reset witness.
- For any state `s` and command `u`, command legality agrees between `s` and `p(s)`.
- On legal commands, pins and alarm agree. So do the projected successors, meaning `p(step(s,u)) = p(step(p(s),u))`.

[The reset proof](../theory/quotient/Lib.antt) transfers behavior in both directions, across repeated resets. On the active slice the map is the identity. [The generated question](../src/wirewitness/trial_reset.py) checks the dormant slice before reachability restriction, with a separate validity bit for each successor. This is stronger than comparing only the current output. A hidden bit can matter to a future decision. The hardware retains all its registers.

### Checking each output

The [Project F holdout](../integration/line_trial/README.md) exposed a hard case. The line controller's low control bit can disable a four-bit coordinate payload. The other register bits remain free. Comparing every bit of two successor vectors in a single Boolean question can require a tree that splits on many independent inputs.

When at least 16 inputs are free and at least 16 output pairs have different graph references, the compiler now tries a separate question for each pair. This threshold is a heuristic. The host reconstructs **every** comparison, starting with unconditional equality of command legality. It tests disagreement of the event, each probe and each normalized successor bit under the original legal predicate. Both successors use their own enable. Shared output references already denote the same signal. Each question retains all input positions and every NAND in its own fan-in. The host proposes splits using the fixed dormant guard. Both native programs check the completed transcript. Earlier records without `per_output` still rebuild their original combined question.

The [AnTT proof](../theory/components/Lib.antt) uses the [actual Rattle checker specification](../kernel/specs/Lib.antt) and the native natural-number extension. Its links are explicit.

1. [`Copy.copy-value`](../theory/components/Copy.antt) proves equality of two outputs under a structural correspondence. It permits deleting gates and renumbering retained gates. Input numbers stay fixed. Each retained NAND must read the corresponding earlier wires, in either order.
2. `copied-false` uses `accepted-sound` to read an accepted numeric proof frame with its exact gate, input and tree encoding. It transfers falsity on each admitted assignment back to the original output under that correspondence.
3. `component-laws` derives the projection laws from individual checks. `drive-agreement` gives equal legality, and for a legal drive equal observations, events and projected final states. The drive may have any finite length and may contain repeated resets satisfying the reset policy.

**What remains trusted.** These are conditional theorems. The host must supply the graph and input correspondence, account for every output, and relate the original roots to the actual comparison predicates. The reset image is a separate premise. Neither Python graph extraction nor RTL elaboration is verified by the theorem. [Bit-level tests](../tests/test_components.py) compare the two translations on all 1,024 assignments to ten independent bits and check copied gates over 64 deterministic random graphs. [Native controls](../integration/line_trial/verify.py) replay the smaller questions and reject a prematurely terminated proof.

The split method can copy a shared cone many times. If those copies exceed the combined size limit during discovery, WireWitness rebuilds the original single question. A recorded `per_output` proof must still replay as separate questions.

## Which words have to be tested?

Within a reset segment, a word is exposed by continuous sticky observation exactly when it occurs with the reference latch still low. That includes the edge raising it. Once high, no further sticky reading in that segment distinguishes two implementations whose latches are both high.

It suffices to compare the **last low** and **first high** of each segment, using the known reset level when needed. If there is no rise, just use the final low. A candidate matching these endpoints cannot have risen too early or too late. [`endpoint-iff` and `tested-iff`](../theory/firsthit/Lib.antt) give the equivalence with all sticky observations and with agreement at the exposed words. These theorems use newest-first lists within segments. The clock proof uses chronological walks.

A *disagreement group* is an inclusion-minimal nonempty set of legal words on which a member of the family can differ from the reference. Testing at least one point in each such set suffices when the observed points are known.

- In the Boolean family, one rival flips just one word. Every legal word has to be covered.
- For a signed conjunction, consider the literals common to every positive word. A negative word violates a nonempty set of those literals. Group equal violation sets, then keep the minimal sets. Relaxing those literals gives a rival. On the positive side, adding one literal discards precisely the positives that violate it. Also consider the constant-false rival. Again keep the minimal differences. If the target is always false, minterms can single out individual words.

[The conjunction proof](../theory/cube/Lib.antt) handles correlated input domains. [The generator](../src/wirewitness/trial_model.py) constructs groups directly. [A regression](../tests/test_trial.py) independently enumerates all 2,996 target and domain combinations through three pins. The general theorem does not verify the Python bit manipulation.

### From arbitrary readings to a coverage theorem

The planner uses sticky endpoints, but a cheaper hypothetical test could read anywhere. [The site proof](../theory/sites/Lib.antt) starts with **arbitrary sufficient reading positions**. A position names a reset segment, the number of newest words to drop and the sampling phase. A repeated direct reading is charged again. Empty prefixes give a constant response.

1. `changed-sticky` and `isolate` find a disagreement on a selected direct word or on an exposed prefix for any wrong rival. For a sticky mismatch the responsible word can precede the actual reading. The proof can use the larger set of all exposed prefixes because agreement there implies agreement at the selected sites.
2. `sites-complete` and `site-cost` turn those arbitrary positions into the raw-word list needed for the hidden-group bound. Sticky sites contribute no direct cost.
3. `rise` considers a constant-false competitor when some legal word is positive. Even a test catching it only by a later direct reading must have passed a genuine first rise.
4. `site-coverage` constructs a coverage proof from a rival for each mandatory group and the first-rise rule when applicable. `site-clocks` passes that proof into the sparse clock theorem.

The last step requires a legal walk, alignment of the direct words and low prefixes to eligible moves, the local labeling rules, and a charge on walk edges no larger than the number of direct samples. It also needs the price inequalities and any corrections. The host binds a particular generated graph to those hypotheses. The general theorem does not parse its JSON.

## Minimum direct access

Follow only zero-alarm transitions from reset. A word visible on an outgoing edge of any reached state is available with sticky still low. A word outside that set is **blind**. If every member of a disagreement group is blind, a test must include a direct observation from that group. Otherwise the corresponding wrong alarm can match every observation.

A Boolean variable per candidate word says whether it was purchased. Each hidden group needs at least one selected member. The compiler asks the native validator to refute the existence of a cheaper cover and checks a concrete cover at the stated price. [The charging proof](../theory/rawbound/Lib.antt) shows why counting distinct purchases lower-bounds the number of actual readings, even with duplicates. Independent prefixes from reset can visit the chosen raw words and expose the other groups. Together they give a constructive upper bound. This construction requires repeatable reset and attainable words.

## Clock cost at a given access budget

The planning graph tracks a control state and the reference sticky level. The search additionally tracks outstanding goals and direct reads already used. An ordinary transition can discharge relevant groups while the previous level is low. After a hit, reaching a relevant word costs a direct sample if it is to count. A separate goal can require a first rise. Reset edges clear the level and cost one clock.

Give each goal a nonnegative price, each vertex a nonnegative credit and each charged direct read a nonnegative weight. For every edge require

```text
price of all goals marked by the edge + credit after
    ≤ 1 clock + credit before + weight × direct charge
```

Sum along a walk. Intermediate credits cancel. Every mandatory goal was marked at least once and all prices are nonnegative. The initial reset adds one more clock. Subtract the starting credit and the weighted direct allowance from the total price to obtain a lower bound on the remaining clocks.

[The sparse proof](../theory/sparse/Lib.antt) also permits a stronger bound at selected search states. The default remaining bound is the outstanding price minus current credit and remaining weighted allowance, floored at zero. A replacement must dominate that value, respect the terminal condition and cost at most one plus the successor bound on **every** allowed edge, including edges leaving the table. These checks are local. An untrusted A* search can propose rows from its distances without certifying its heap operations or a particular tie break.

[The search](../src/wirewitness/trial_search.py) can skip clock pricing on a tight disjoint walk. It tries up to 512 stored states with unit prices and one fresh group per ordinary edge. Otherwise Z3 proposes integer prices. A search cap can lead to a longer drive assembled from reset prefixes. Corrections are omitted above 512 entries or 2,048 outgoing edges. The report only calls the result optimal when the bounds meet.

## How many readings in total?

For one drive, a deletion witness proves that a retained reading cannot simply be removed. To reason about moving the readings, compute every raw and sticky site at which each witness could be detected. Rivals with pairwise disjoint detecting sites require distinct readings. [The fixed-drive proof](../theory/disjoint/Lib.antt) allows rearrangement and repetition.

For all drives, charge several rivals such that one alarm word can contradict at most one of them. That settles direct observations. On the first true reference alarm, at most one of these rivals can remain low. Later highs cannot create a second discrepancy. The difficult part is **before** the first true alarm. Two false positives on one quiet path can be caught by a single sticky reading.

[Discovery](../src/wirewitness/trial_separation.py) propagates sets of possible earlier mistakes along quiet edges. It separates conflicting rivals, greedily chooses a compatible subset and compresses the information at each control state to one of four cases.

| Mark | Meaning on a reference-low history |
| --- | --- |
| Zero | No charged rival could have fired |
| A rival number | Only that rival could have fired |
| Mixed | Different histories may have seen different rivals |
| Outside | The state cannot be reached while the reference remains low |

A quiet edge must propagate all previous possibilities and any new charged mistake. If it introduces a mistake, the source can allow only that same rival or none. A mixed mark at a merge does not imply two rivals have fired on one history. [The tag proof](../theory/tag/Lib.antt) and [packing proof](../theory/packing/Lib.antt) turn these checks into a bound for any finite drive. The [independent width oracle](../integration/width_trial/README.md#count-readings-without-the-compiler) checks the same objective by enumerating reachable word sets and solving a cover over all rival tables. The selected packing need not be maximum. Even the largest such packing can be weaker than the true minimum, as [this three-word example](#one-reading-can-expose-several-faults) shows.

## One reading can expose several faults

After reset, suppose a drive can visit any two out of three words and then repeats its second word forever. The reference is zero. Every pair of single-entry errors can be caught together by a low sticky reading. Pairwise separation gives only one. Yet no reading checks all three, so two are necessary. The [tests](../tests/test_trial_cover.py) include this case, two independent copies of it and a six-fault example where every pair can share a reading yet two readings still fall short.

**What can one observation rule out?** Represent a set of rival alarms by a bit mask. Each direct read can expose the rivals that disagree on that word. A low sticky read can expose the union of those sets since reset. A high sticky discrepancy requires missing the **first** true event. The direct mask on that earlier edge already contains every such rival. This last substitution is only used to bound total readings, without pricing direct access.

[The search](../src/wirewitness/trial_cover.py) keeps the inclusion-maximal masks attainable while the reference stays low, separately at each control state. At the same state, a larger mask remains larger under any common continuation. At a merge keep incomparable histories separate. For example, the sets `{0,1}` and `{0,2}` at expiry do not imply any history can test `{0,1,2}`. The frontier is the surviving list of masks. The menu contains maximal masks from these frontiers and all direct sites.

**Prove the lower bound without rerunning search.** Start with a set of wrong alarms that still need detecting. Choose one alarm as a pivot. Any conclusive test contains a reading exposing it. For every menu entry containing that pivot, remove all rivals the entry could expose and show the remaining set still needs one fewer reading. A final nonempty set needs at least one. Store identical subproblems only once. Extra masks make the proof harder but remain sound.

- [Native Rattle questions](../src/wirewitness/trial_claims.py) check the candidate tables, inclusions on quiet moves, domination by menu entries, pivot membership and all residual branches. The Python host reconstructs the graph, the fixed inputs and the question structure. A saved `prefix_cover` contains the state frontiers and residual layers, beginning at a lower bound of two.
- [AnTT prefix induction](../theory/envelope/Lib.antt) derives domination of every raw and sticky site on arbitrary finite reset segments from the local rules. [The residual theorem](../theory/envelope/Residual.antt) deletes one actual occurrence of a reading, preserving every needed detection outside its mask. `global-bound` gives the result for every sufficient list, including repeated reads. The theorem assumes the local conditions. It does not verify the Python encoder.
- [A constructed experiment](drive.md#two-setup-slots-three-readings) supplies the upper bound. The compiler declares a minimum only when its bounds coincide. [The independent study](../benchmarks/trial/prefix.md) includes agreements, strict improvements and exhausted work limits.

## Charging individual faults

[Read the AnTT statements](../theory/capacity/Lib.antt) · [Native questions](../src/wirewitness/trial_claims.py) · [Discovery](../src/wirewitness/trial_capacity.py) · [Measurements](../benchmarks/trial/capacity.md)

For Boolean alarms, choose one rival per legal word. Each rival inverts just that word. Assign each a nonnegative integer price. Write `q` for the maximum charge allowed per reading. The proof needs a state allowance between zero and `q` on a set containing the reset image. For each move out of that set where the reference stays low, the successor must remain in the set. Its allowance must cover the preceding allowance plus the price of the current word. Each single word must itself cost at most `q`.

A direct sample distinguishes just the corresponding single flip. During an all-low prefix, any rival detected by sticky must have fired on some occurrence of its word. The allowance bounds the sum even if occurrences repeat. After the first high, every rival that would fire on that first hit already has its sticky bit set. A discrepancy can only come from missing that hit. These local checks therefore bound the price of the distinct rivals exposed by **any single reading**, including one much later on another drive. Every sufficient experiment must distinguish all charged rivals. With total price `P`, it needs at least `ceil(P / q)` readings.

The [history and site theorems](../theory/capacity/Lib.antt) prove the argument for arbitrary finite reset segments satisfying the stated local hypotheses. `more-than` uses a strict inequality to rule out an integer budget. `minimum` goes further for the abstract three-bank controller. It constructs the transition, price and sufficiency proofs for two legal segments and three sticky readings, against all functions from the four codes to a Boolean. It also gives the universal lower bound. Its segments list the latest word first. It does not establish a translation from the SystemVerilog or a byte binding to this testbench.

**Discovery.** A positive price on a quiet cycle could accumulate without bound. The proposer charges zero to each word on such a cycle and one to other words seen before a hit. A longest-path allowance on the resulting graph determines `q`. Positive words and words visible only after a hit get price `q`. This is one feasible pricing strategy. The host checks the recorded inequalities without recomputing a longest path. The native question reconstructs every single-flip truth table and checks local sums, closure and the strict total threshold. The decoder currently supports up to 128 legal words, 1,024 moves and `q` through 128.

### Reusing prices for clocks

For a scaled certificate, each step after the mandatory initial reset supplies `q` units. A direct reading supplies either zero or one extra unit, as specified by `clock_direct_debit`. A clock credit is attached to each reachable pair of control state and sticky level. Every legal arc, including a later reset, must pay its hit fees and the destination credit from these units and its source credit.

`scaled-bill` telescopes these inequalities along any walk that covers the obligations. `scaled-clocks` excludes `b` steps after reset when the total fees exceed `q × b` plus the permitted extra units and the starting credit. The resulting lower bound is `b + 2` clocks including reset. Both statements assume the walk, coverage and debit bound. In the zero-debit case use an identically zero surcharge and a zero cap, irrespective of how many direct readings are taken. As for the integer certificate, [coverage](#from-arbitrary-readings-to-a-coverage-theorem) and the host construction of the graph matter.

For an eleven-bank example `q = 2`. Each bank word has clock fee three, denial has fee two and the extra first-rise obligation has fee zero. A quiet state with one unit already used has one left. This credit also works after the first rise, even with no extra debit. Sixteen more clocks after reset can pay at most `2 × 16 + 2 = 34`, short of the required `11 × 3 + 2 = 35`. Eighteen clocks suffice.

A fresh search can try to attain the prices directly. It chooses a new quiet word first, preferring a successor with more credit, and resets when no fresh word is available. Above eight groups this shortcut can avoid the search over subsets. It must reach both bounds. Otherwise the ordinary planner runs. The host can still use a better scaled clock price on an existing drive. Exhausting the optional question size budget leaves the earlier method available. Replay requires the exact declared proof. Scaled proofs and sparse corrections cannot be combined. A replayed `read_capacity` does not rely on discovering the same prices again.

## Distinct words on cycles

[Run the 32-bank example](drive.md#thirty-two-banks-and-no-time-limit) · [AnTT induction](../theory/cycles/Lib.antt) · [Joint theorem](../theory/visits/Lib.antt) · [Host proposal](../src/wirewitness/trial_visits.py) · [Native question builder](../src/wirewitness/trial_claims.py)

Repeating a non-alarm word a million times adds no new single-word fault to a sticky test. Yet a positive charge for each occurrence on a reachable quiet loop eventually exceeds any finite allowance. For Boolean alarms we can instead bound the number of **distinct** non-alarm words seen between resets. The bound also limits what direct access can save in clocks.

### What the checker needs

Write `low(w)` for the singleton set containing the current word if its reference alarm is zero, or the empty set otherwise. For each control state `s`, record a set `W(s)` of reserved non-alarm words and an integer level `h(s)` between zero and the proposed cap `q`. A reserve counts against the cap in advance. Let `size` count distinct elements. Check these two inequalities.

```text
size(W(start)) ≤ h(start)
h(s) + size((W(t) ∪ low(w)) ∖ W(s)) ≤ h(t)     for every ordinary move s → t labeled w
```

The second line counts only destination reservations and current words outside the source reserve. After any prefix reaching `s`, the set of non-alarm words already seen, **together with** `W(s)`, has size at most `h(s)`. The first line starts the induction. The second line pays for everything that could be added at the next move. It can count a word twice across moves if a reservation expires. That weakens the bound safely. Reset starts the argument again.

The rule includes the edge that raises sticky and all later moves. A quiet-prefix argument alone would miss words that require direct sampling after an alarm. In a [regression](../tests/test_trial_visits.py), reset followed by words 0, 1, 3 and 2 suffices in five clocks. Word 3 raises sticky and word 2 is checked directly. Ignoring the transition on word 3 would allow a false claim of six clocks.

### Two prices from one invariant

Suppose there are `L` non-alarm words and `P` alarm words on the legal domain. Let `G = ceil(L / q)`, the least number of groups of size at most `q` that can hold all non-alarm words. Each word has a rival that flips only that word.

- **Readings ≥ P + G.** A low sticky reading can catch at most `q` extra-alarm rivals. A high sticky reading can catch only the rival that missed the first hit, and a direct reading can catch only the rival for its word. Each alarm word therefore needs its own reading, separate from the readings that catch extra alarms.
- **Clocks ≥ L + P + G.** Every word must occur or its rival would pass. Each ordinary clock visits one word. At least `G` segments are needed to visit the non-alarm words, each beginning with a reset clock. No direct-access allowance enters this bound.

In the [burst controller](../examples/trial/burst_window/burst_window.sv), the first bank takes one unit. Entering a locked pair reserves both of its members at once. The second bank belongs to the pair, so this transition adds only two units. Repeating either bank now adds zero. Denial adds zero and permits no further banks. Thus `L = 32`, `P = 1`, `q = 3` give 12 readings and 44 clocks. The emitted test attains both. The [independent oracle](../integration/burst_trial/README.md) finds 32 singleton, 496 pair and 480 triple bank sets.

### What is proved and what is proposed

The [cycles library](../theory/cycles/Lib.antt) proves the set invariant and its consequences for arbitrary finite traces. Its `minimum` is a separate constructive four-word example with three readings and six clocks. Its `no-scalar` rules out the earlier occurrence-based certificate for those particular prices. The [visits library](../theory/visits/Lib.antt) specializes the invariant to single-word Boolean flips. Given the tag, transition, reset and local certificate hypotheses, `joint` derives both bounds for any sufficient set of reading positions on legal segments. It uses separate strict comparisons `q × r < L` and `q × k < L` to derive at least `P + r + 1` readings and `L + P + k + 1` clocks. Neither library parses a particular RTL file or a trial archive.

The Python host supplies the graph, word order, rival encoding and correspondence to those hypotheses. It reconstructs a fixed-input NAND question checking each rival, the initial reserve, all transitions, level caps, arithmetic carries and both strict comparisons. The two native Rattle programs check the refutation. [Tests](../tests/test_trial_visits.py) alter levels, reservations, the cap and each lower bound separately. Replay requires the recorded proof even if discovery could find a different one.

**Limits.** The `distinct_words` certificate supports Boolean alarms with at least one non-alarm word, at most 128 legal words and at most 1,024 distinct moves. The proposer reserves words internal to each strongly connected component of the graph without reset edges, then propagates levels. It may overcount across components or fail to improve the existing reading bound. On more than eight disagreement groups, the planner can try a drive attaining both bounds before searching subsets. Failing to construct such a drive leaves other methods available. The [controller screen](../benchmarks/trial/identification.md) includes designs where the method buys nothing.

## From downloaded commands to a minimum

Choose **AXI · Free inputs · 21 clocks** in the [trigger lab](https://nazeeh111.github.io/WireWitness/drive.html) and take the ZIP. This proof covers its original `evidence/trial.sv`. The proof applies to the unchanged experiment from 0.10.0 and to the same ZIP in the current lab. An edited `experiment.sv` is a separate experiment.

**The clock number is part of the experiment.** For instance, words 10 and 14 differ only in the input-ready bit. The intended detector fires on 14. A replacement that ignores input ready also fires on 10. The first hit at edge 6 leaves sticky high, so the direct read at edge 7 is the only remaining evidence of the difference.

| Edges, including resets | What the test reads | What a passing detector must do |
| --- | --- | --- |
| 1–5 | Sticky low after 5 | Stay low on 9, 5, 4 and 13 |
| 6 | Sticky high after 6 | Fire on 14 |
| 7–11 | Raw low before 7, 8, 9 and 11 | Stay low on 10, 2, 11 and 3. Edge 10 repeats 14 |
| 12–17 | Sticky low after 17 | Stay low on 8, 12, 15, 6 and 7 |
| 18–19 and 20–21 | Sticky low after 19 and 21 | Stay low on 1 and 0 |

That accounts for all 16 words. **Move only the direct read from edge 7 to edge 10** and the replacement passes. The cost stays at 21 clocks, four direct reads and nine total reads. [AnTT proves this counterexample](../theory/issued/Lib.antt) in `missed-fault`. The [independent tests](../tests/test_issued.py) enumerate all 65,536 truth tables. They find one survivor on the download, two after the move, and 255 when the sample positions from the [hand-written drive](../integration/axis_scan/trial/README.md#four-direct-reads-nine-in-total) are transplanted onto these commands. Each intact test is conclusive. The mixed test lets 254 wrong alarms through.

### What the proof connects

1. [The host](../tools/check_issued.py) reads the embedded ZIP, checks its project and manifest, and compares the displayed case. It checks the fixed header and footer by digest and copies the intervening 1,398 bytes as [21 lines of byte values](../theory/issued/Bytes.antt), including spaces and newlines.
2. [The AXI instance](../theory/issued/Syntax.antt) of the [AnTT grammar](../theory/commands/Lib.antt) spells each command from 11 bits and a fixed decimal edge label. `matches-block` proves the candidate emits exactly those lines. `unique-decoding` proves no other list of commands has that spelling.
3. [The semantics](../theory/issued/Proof.antt) reconstruct the word from the two drive bits and two internal status bits. The [instance](../theory/issued/Lib.antt) verifies a walk on the quoted AXI graph, checks active probe fields and reference answers even at disabled reads, and requires canonical resets. A reset consumes a clock, clears history and has both masks off. Its printed probe field is a placeholder. Actual taps on reset need not be zero.
4. Each selected raw bit refers to the word immediately before that edge. Each selected sticky bit refers to the segment through that edge, after the update. `criterion` proves that passing the printed comparisons forces agreement on every legal word exactly when the [read-count proof](../theory/readcount/Lib.antt) calls those readings sufficient, provided the reference passes.
5. `issued-minimum` joins these facts. For any competing finite walk from boot, the proof derives legal prefixes from the transitions. Missing a word would leave its single-entry fault invisible. The [clock bound](../theory/firsthit/Lib.antt) and the two read bounds therefore apply together, with no horizon supplied by the planner. The lower bound even permits arbitrary masks in the abstract comparison class. Attainment uses the actual reset and sample rules.

The model is a deterministic, memoryless Boolean replacement on the four pins, with trusted valid, shared synchronous reset and sticky storage. The traffic here is unrestricted pin stimulus, including sequences a protocol-compliant AXI source would avoid. These are three simultaneous minima on one graph. This says nothing about minimum routed area. The proof does not interpret arbitrary SystemVerilog. The host extraction, fixed wrapper, [graph correspondence](../integration/axis_scan/trial/quote.py), simulator and physical signal delivery remain outside the kernels.

### Repeat the checks

From a current source checkout, compare the unedited ZIP member and rerun the truth-table tests. With Icarus installed the AXI portion runs eight simulations on the delivered instrumented design, switching the monitor, sample position and `WW_REFERENCE` mode. The ordinary bench catches the extra alarm at 64,000 ps. The moved bench misses it. Full reference checking catches it on both.

```sh
python3 -B tools/check_issued.py --bench /path/to/evidence/trial.sv
python3 -B tests/test_issued.py -v
```

The first command only checks bytes. Omit `--bench` to use just the embedded copy. With the [pinned Linux proof tools](install.md) run `python3 -B tests/check_issued_rejections.py`. It checks both the AXI and [eleven-bank](#the-eleven-bank-download) cases. For AXI, it first replays the positive case in both kernels. A byte-only change must fail at `matches-block`. Four further changes alter both bytes and typed fields so their spellings agree. They must fail at alignment, walk membership, the reference response and conclusive coverage respectively. [See the run](https://github.com/nazeeh111/WireWitness/actions/runs/52251432675) and [statement receipts](evidence/antt.json).

## The eleven-bank download

[Open the lab](https://nazeeh111.github.io/WireWitness/drive.html?case=wide-boolean) and save the ZIP. Why does the same two-clock setup interval need both a sticky low and a sticky high?

| Edge | Bank presented | Original sample | If sampled earlier |
| ---: | --- | --- | --- |
| 1 | Reset | Clear sticky | Clear sticky |
| 2 | 10 | — | Low |
| 3 | 9 | Low | — |
| 4 | Denied | High | High |

The low **after 3** rules out a pulse on either bank. A low after 2 leaves bank 9 unresolved. When denial comes, an erroneous pulse at 3 and a correct pulse at 4 both produce the expected high at 4. The rest of the drive never tests bank 9 again. Exactly three tables pass the earlier schedule. They fire on denial only, on bank 9 only or on both. Only the first passes the original.

### What the two kernels check

1. [The byte block](../theory/wide/Bytes.antt) contains all 1,233 bytes between the fixed prefix and trailer of `evidence/trial.sv`. The [common grammar](../theory/commands/Lib.antt) proves that joins of fields have a unique decomposition even with an unknown suffix. The four-bit instance fixes the literal syntax, decimal edge labels, two read masks and every other field. [`wide.unique-decoding`](../theory/wide/Lib.antt) admits just one list of commands with that spelling.
2. `selector` and `bank` relate the four-bit request and saturation logic to a bank code. `step` connects the two shift-register bits to the three control phases for every request. `detector-correct` checks the comparator equation. `reference` checks every active probe word and both reference levels, including those with reads disabled. Reset clears sticky, suppresses the alarm and disables reads. The first clear permits arbitrary initial binary state. A printed reset probe is a placeholder. At edge 5 the active bank logic still presents denial before the reset takes effect.
3. `correspondence` runs the commands with **any** replacement Boolean table. It proves equality with the abstract readings in clock number, phase and value. `conclusive` derives agreement on all twelve legal words from passing this particular sequence. There is no assumption that the replacement has only one faulty entry.
4. [`eleven.required`](../theory/eleven/Lib.antt) derives coverage from sufficiency. A word never presented leaves a one-word rival undetected. The price arguments then apply to every finite sequence of legal segments with a reset per segment. They allow arbitrary direct and sticky sites. `wide.issued-minimum` ties the byte-decoded schedule to those two minima. Seven readings and eighteen clocks suffice together, and neither can be reduced with more direct access.
5. `wide.missed-fault` keeps the requests, eighteen clocks and seven readings, changes the sampling edge and exhibits the extra bank 9 alarm. The original selection rejects it from every initial state.

The [dual-kernel run](https://github.com/nazeeh111/WireWitness/actions/runs/52371234286) also required rejection of a changed byte block, four paired edits to bytes and commands, and a shifted abstract reading. See the [claims and input digests](evidence/antt.json). These are instance proofs for the two issued schedules. Newly compiled tests receive Rattle questions and transcripts, with no automatic AnTT theorem about their text.

### Check the implementation boundary

```sh
python3 -B tools/check_issued.py --case wide-boolean --bench /path/to/evidence/trial.sv
python3 -B tests/test_issued.py -v
python3 -B tests/check_issued_rejections.py
```

The last command requires the pinned AnTT tools and standard library. Omit `--bench` in the first command to compare only the checked-in lab with its quotation. Run `python3 -B tools/check_evidence.py` to compare the returned design, monitor and command digests with the archived proof receipt. The host checks the ZIP, source identity, wrapper digests and correspondence between the quoted lines and the file. AnTT models the command language and explicit logic equations. It assumes their stated two-state interpretation. It does not parse general SystemVerilog, execute the simulator or verify synthesis.

The [independent tests](../tests/test_issued.py) simulate all 4,096 tables from all eight binary initial settings of the two shift bits and the sticky register. Dropping each read in turn admits 6, 1, 3, 3, 3, 3 and 1 wrong tables. The reference and twelve single-word alternatives reach 80 joint states and expose 67 distinct sets of faults. A separate search needs seven reads to cover these faults and 18 clocks to visit every word. With Icarus, dropping one literal in the delivered monitor produces the bank 9 fault. Checking every pre-edge alarm catches it at 24,000 ps. The selected sticky bit catches it at 26,000 ps. The edited selection misses it.

With Yosys, a [separate relation](../tests/wide_relation.sv) compares the source and exported RTL to a saturating counter. The [SAT script](../tests/wide.ys) checks reset from arbitrary state, preservation under every request including another reset, and equality of both designs' outputs, probes, validity and alarm in a related state. It exposes existing state wires only. A witness starts at undefined register values and reaches both setup slots, expiry and a latched denial. The wrong comparator must fail on a real request for bank 9. This is external RTL evidence, separate from both proof kernels.

## What replay checks

- The Python host reconstructs the source detector, projects the circuit, builds the graph, checks paths and reads, generates [Boolean questions](../src/wirewitness/trial_claims.py) and regenerates exported files. A replay takes the trusted source project separately.
- Native Rattle checks the encoded refutations. They include the monitor and plant questions, the low-prefix invariant, any cheaper hidden cover, goal prices and local corrections, the exact surviving-alarm test, the advertised deletion faults and separation checks. The confined reader rechecks the completed byte stream. Replaying that stream alone establishes no RTL provenance.
- AnTT checks the reusable mathematics, the [hand-written AXI drive](../theory/readcount/Lib.antt) and the [distinct downloaded drive](../theory/issued/Lib.antt). Both attain the same three minima on the unrestricted graph. Other designs do not inherit those numbers. [Identifying an unknown alarm](identify.md) has a separate objective and proof.
- Yosys and Icarus independently check generated hardware, including a passing reference and a failing replacement. Synthesis, placement and simulation are external evidence. The RTL front end, host translation and binding, compiler toolchain, test delivery, binary settling and physical sampling are trust boundaries. These results do not cover arbitrary faulty storage, feedback, asynchronous acquisition or physical board timing.

Run `make check-logic` for the [general proof records](evidence/antt.json), `make trial-study` for the studies, or [a single trial](drive.md#compile-the-experiment) for both forms of native replay. See [the verification model](verification.md) for the rest of the toolchain.
