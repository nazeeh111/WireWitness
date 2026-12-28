# How a short trigger test earns its bounds

[Run a trial](drive.md) · [Worked AXI proof](../integration/axis_scan/trial/README.md) · [Independent comparison](../benchmarks/trial/README.md) · [Trust and replay](verification.md)

WireWitness asks whether observations of a candidate alarm force it to agree with a reference on **every legal input word**. The test can be much shorter than a trace of every response. A proof about the test has to account for the responses we never read.

| Question | Evidence |
| --- | --- |
| Would any wrong alarm pass? | A Boolean refutation over **all** candidates in the chosen family, using exactly the retained readings |
| Would removing this reading matter? | A legal rival that disagrees at that reading and passes all the others |
| How many direct reads are unavoidable? | An invariant of low sticky prefixes, explicit hidden disagreements and a lower bound for hitting every hidden group |
| How many clocks are unavoidable at that budget? | Prices on required events, credit at each control state and a finite table of stronger local bounds |
| Could a different test use fewer readings in total? | A set of wrong alarms, plus an invariant proving one observation can expose at most one of them |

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

A quiet edge must propagate all previous possibilities and any new charged mistake. If it introduces a mistake, the source can allow only that same rival or none. A mixed mark at a merge does not imply two rivals have fired on one history. [The tag proof](../theory/tag/Lib.antt) and [packing proof](../theory/packing/Lib.antt) turn these checks into a bound for any finite drive. The [independent width oracle](../integration/width_trial/README.md#count-readings-without-the-compiler) checks the same objective by enumerating reachable word sets and solving a cover over all rival tables. The selected packing need not be maximum. Even the largest such packing can be weaker than the true minimum, as [this three-word example](drive.md#what-an-optimum-means) shows.

## What replay checks

- The Python host reconstructs the source detector, projects the circuit, builds the graph, checks paths and reads, generates [Boolean questions](../src/wirewitness/trial_claims.py) and regenerates exported files. A replay takes the trusted source project separately.
- Native Rattle checks the encoded refutations. They include the monitor and plant questions, the low-prefix invariant, any cheaper hidden cover, goal prices and local corrections, the exact surviving-alarm test, the advertised deletion faults and separation checks. The confined reader rechecks the completed byte stream. Replaying that stream alone establishes no RTL provenance.
- AnTT checks the reusable mathematics. In addition, [the concrete unrestricted AXI instance](../theory/readcount/Lib.antt) needs four direct reads, nine readings overall and [21 clocks](../theory/firsthit/Lib.antt) at minimum direct access. A quoted test attains the bounds. The [separate audit](../integration/axis_scan/trial/quote.py) checks the correspondence of that quotation to the original Icarus graph. Other designs do not inherit those concrete numbers.
- Yosys and Icarus independently check generated hardware, including a passing reference and a failing replacement. Synthesis, placement and simulation are external evidence. The RTL front end, host translation and binding, compiler toolchain, test delivery, binary settling and physical sampling are trust boundaries. These results do not cover arbitrary faulty storage, feedback, asynchronous acquisition or physical board timing.

Run `make check-logic` for the [general proof records](evidence/antt.json), `make trial-study` for the studies, or [a single trial](drive.md#compile-the-experiment) for both forms of native replay. See [the verification model](verification.md) for the rest of the toolchain.
