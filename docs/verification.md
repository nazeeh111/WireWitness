# What a checked result means

A WireWitness result is relative to a specific project, a two-state interpretation of its Yosys netlist, and an observation contract. A bounded experiment specifies a window. A continuous one specifies an initial reset and a symbol on every subsequent clock. **Rattle checks the concrete questions.** The host decides which questions express the project. The distinction matters when diagnosing a real failure.

## Claims at a glance

| Result | What must hold |
| --- | --- |
| `observable` | All legal executions agree with the detector at the decision sample. It reads only already available samples. Both outcomes have witnesses. |
| `repair` | The same property holds with the purchased taps. No lower-priced selection of offered actions admits any exact deterministic observer of the same window. |
| `over_budget` | An exact minimum-price repair exists, but costs more than the project budget. The generated files illustrate the over-budget design. |
| `hidden` | One legal failing execution and one legal clear execution agree on every available observation, including every offered action. |
| `constant` | At least one legal execution exists. All legal executions give the same answer. Check the assumptions, reachability model and target time. |
| `diagnose` | The declared probe readings permit exactly the reported set of outcomes. A supplied decisive subset is irredundant under deletion. |
| [`horizon`](horizon.md) | Each interval gives the minimum fixed price of observing a transition D clocks later for every legal history with enough future samples, or an all-menu obstruction. |
| [`scan`](scan.md) | For each retained edge, report the event values at that time and after all observations, plus the earliest deciding clock. Report a contradiction if no complete history fits. |
| `resolve` | A fixed set and a branching policy each decide the event at their minimum respective costs. Costs are measured over the supplied same-run reading menu. [Read the exact proof split](readings.md). |
| `track` | A causal alarm must be exact at every legal sample after reset. A reachable opposed pair from reset refutes every such observer on the specified pins. A memory optimum requires a matching state lower bound. [See the precise contract](tracking.md). |
| `encode` | A [stateless sender and receiver](channels.md) recover all required bits at minimum crossing width, or a pair with equal sender and receiver inputs proves impossibility. The minimum number of unencoded wires is a separate cost. |
| `variants` | Replays each minimum-price plan. A complete listing adds a separate exclusion for any other optimum. A capped list can be partial. [See the comparison contract](variants.md). |
| `guard` | Two predicates describe exactly the observations compatible with failure and with clear behavior. The claim is for one fixed selection. |

All universal claims above require the translation and runtime assumptions below. `--explore` withholds the checked designation. An error, interrupted job or exhausted proof budget gives no new certified conclusion.

## Mathematical model

Let `X` be the legal runs and `E(x)` the event at sample `H`. For a choice of probes `P`, let `Oₚ(x)` be the ordered bits available by `H + D`. An observer is any total Boolean function `A` of this word. It is exact if `A(Oₚ(x)) = E(x)` for every legal run. Its output on unreachable words is unrestricted.

[The AnTT theory](../theory/src/Lib.antt) proves the following generic facts.

- `necessary` and `impossible` give the obstruction. A pair with equal observations and different event values rules out **every** such detector.
- Both `factor` and `sufficient` assume uniformity, meaning all legal runs with the same observations agree on the event. The first uses representatives. The second constructs a table from a complete finite enumeration and a sound equality decision on words. The compiler can synthesize other circuits without enumerating the domain.
- `must-hit` and `lower-bound` transfer a family of real collisions to a necessary covering problem. The latter is conditional on excluding cheaper covers.
- `reachable-iff` derives equality with all legal prefix endpoints from universal closure and well-founded predecessor evidence. `transfer-exact` and `transfer-collision` explain why the two directions have different roles. [The scheduler instance](reachability.md) connects the proofs to a concrete NAND transition.
- `tight`, `ambiguity` and `certain` connect constructive images of observations to the capabilities of any detector using those observations.

Assumptions apply at every sample from 0 through H + D, including delay samples. They do not constrain the preceding reset edge. Reset stays inactive during the window. For designs with asynchronous reset, this condition applies continuously between the sampled edges as well. A measured reset line is checked when supplied to `diagnose`. An omitted reset line is a user assumption. With `reachable` entry, the constraints also apply on every ordinary edge before the window. The observed evidence can begin after any finite such prefix.

[Asynchronous clear for tracking](tracking.md#reset-between-rising-edges) reuses the same Rattle obligations about a sampled transition table. A host check requires a common asynchronous reset and compares its forced bit vector to the single initial state. Yosys SAT uses `async2sync` for sampled steps. Icarus also pulses clear between rising edges after every rule and checks the emitted memory, valid and sticky outputs. [The filter experiment](../integration/filters/README.md) contrasts the two reset styles on the same input sequence. The between-edge behavior depends on RTL generation and digital simulation. No theorem covers reset distribution, electrical timing or metastability.

These theorems abstract over a type of runs. The host supplies its finite interpretation. A proof over all arbitrary-entry windows applies at each full window satisfying the assumptions. An arbitrary-entry counterexample can start in an unreachable state. A reset experiment addresses only the first full window after the specified reset edge. It does not establish that later windows are safe.

## Native checking

[The executable](../kernel/src/main.rt) checks Boolean trees, payment ledgers and claims about a concrete observation network. Their mathematical definitions and inductive proofs live in [Lib.antt](../kernel/specs/Lib.antt). The Rattle compiler checks the procedure contracts using the supplied [invariants](../kernel/proofs/Invariants.antt) and [proof rules](../kernel/proofs/Lib.antt), then checks the linked program in its `verdict` step.

### Checking the exported evidence

Discovery and replay use distinct inputs. After discovering a proof, the current host sends the **exact bytes of `closed.ww`** back through the same native executable before issuing a receipt. It requires a successful exit, the same complete proof output and the same checker digest. Both invocations share one timeout. When the first input already is the final replay frame, one invocation suffices. This also covers batches that mix a supplied proof prefix with discovery.

A [negative control](../tests/test_native_transport.py) replaces the discovered tree for `x && !x` with a well-shaped terminal-only response. The proof needs a split on `x`. The actual kernel rejects the corrupted frame. This protects against issuance of a tree damaged during output. It does not prove the OS, runtime, byte parser or a malicious substitute executable correct. The historical benchmark timings predate this additional replay unless otherwise indicated.

### Exact consumption of Boolean proof words

A checker could prove a sound property of the wrong circuit if its reader interpreted the gate operands in the wrong order, chose the wrong root or consumed an extra word belonging to the next question. The [ordinary replay reader](../kernel/src/main.rt) carries a contract for the **remaining words** across every step, from the first rail to the last branch of the proof tree.

1. `start_batch` reverses the forward vector and reads the header. On success the original list is 771, the positive case count and the reverse of the remaining stack.
2. `read_problem` binds the input rails, number of free inputs, ordered gate pairs, output index and mode. A gate can reference only earlier wires. `tree` reads exactly one preorder tree with bounded split indices and depth. `prefix-unique` and `unique-tail` make the tree and unread suffix unique.
3. `request` can return `Answer(t)` only after checking the decoded question against that very tree. In [the specification](../kernel/specs/Lib.antt), `recognized-sound` identifies its operands, tree, consumed words and falsity for every compatible assignment. `concrete-answer` supplies at least one compatible assignment and rules out reading a default value from a missing wire.

`singleton-answer` composes the two successful contracts on a shared intermediate stack. For a forward list encoding one ordinary Boolean replay, the returned count is one, the returned tree is the supplied one, and the remaining list is empty. Every operand fetch is defined and every compatible input evaluates to a defined false output. This is a conditional theorem about decoded natural numbers. It does not establish success on every well-formed question. The search branch, typed model and payment calls have distinct guarantees. The proof does not cover the byte tokenizer, batch loop, final `CLOSED` string, process status or output device.

The [Linux build](https://github.com/nazeeh111/WireWitness/actions/runs/51593926580) checked contracts and compared outputs and exit statuses on [88 inputs](evidence/reader.json), including 19 archived batches. Eleven [single-change controls](../tests/frames/mutations.py) failed at the intended proof obligations. Three concern the joint checker with a circuit prefix. [Both AnTT kernels](https://github.com/nazeeh111/WireWitness/actions/runs/51590419811) checked the general statements. One control exchanges the operands of every NAND pair. The truth table remains identical. The order of the consumed words no longer agrees with the contract. These failures exercise the proof conditions. They cannot establish that the conditions capture every intended property.

After `make community`, reproduce both checks on Linux. Each control builds in an isolated temporary directory and requires a proof rejection at the intended function. A missing compiler, syntax error or timeout is not evidence of rejection.

```sh
python3 tests/frames/vectors.py build/wirewitness-kernel --corpus . --out build/reader.json
python3 tests/frames/mutations.py --out build/reader-mutations.json
```

The fourteen archived example bundles in `docs/evidence` retain their [0.2.0 producer identity](evidence/rattle-0.2.0.json). [The evidence audit](../tools/check_evidence.py) checks that identity against the archived build, then uses the new reader record to check each input hash, exit status and the expected output reconstructed from all of the saved trees. The [fresh mailbox, packed FIFO and adaptive policy quotations](https://github.com/nazeeh111/WireWitness/actions/runs/51593926580) use the current specification. Their statement digests are unchanged.

### Boolean claims

The checker numbers primary inputs first and appends the output of each NAND gate. Each input has two rails, meaning that 0 or 1 is possible. A definite false input admits only 0, a definite true input only 1, and a free input both. For NAND, 0 is possible if both arguments can be 1. A 1 is possible if either can be 0. Lost correlations may keep an impossible 1 alive. The abstract evaluation may then need a split.

A leaf closes if the root cannot be 1. A split supplies the two subtrees obtained by forcing a particular input to 0 and 1. Both branches must close. The spec proves transfer soundness, preservation of the pointwise relation under gate evaluation, and coverage under splits. The `certify` contract says that a true result implies the root evaluates to false **for every concrete input list admitted by the original rails**. A malicious choice of splits cannot drop a matching execution. Discovery can fail to find a small tree.

### Weighted minimum

Each row holds the residual price of every action and its bit in one witnessed difference set. A charge of `d` subtracts `d` from every action marked in that row. `charge` checks affordability and each next price. `funded` also requires the remaining claim to be exhausted exactly. `minimum` has a universally quantified postcondition over selections. Every selection hitting all charged rows costs at least the claim, even if it pays for more than one separator in a row. The inductive proof `dual-sound` uses natural numbers. The executable checks machine-word subtraction before performing it.

A numeric ledger alone assumes that every effective selection must hit its rows. The [model-bound format](frame.md) passes **one NAND graph**, the legal and event wires, free and purchasable groups, trial input vectors and payments to the native checker. It evaluates both sides of each trial on this graph. It requires pinned constants, legality, opposite events, agreement on free observations and agreement on every unmarked group. `collision-hit` then proves that every exact deterministic classifier must hit the marks. `bound-sound` connects this fact to `dual-sound`. The Rattle function `bound` establishes the combined claim for the supplied network. A separate `hidden` question and `hidden-sound` rule out any exact classifier of the complete observation word. These lower and impossibility claims do not depend on a particular detector family.

The [independent two-bit reference](../tests/test_model_bound.py) enumerates 1,440 truth-table, menu and price cases. Of these, 324 need no purchase, 288 are impossible with every offered group and 820 have a tight integral payment bound. In the remaining eight, even optimal integral packing leaves a gap. A weak lower bound must never be promoted to a minimum.

The integer charges are sufficient evidence, and some optima have no such integer certificate. In that case, the translator builds a Boolean problem for the conjunction of a cover and a strictly lower price. A closed tree excludes that conjunction. The host is responsible for the weighted threshold encoding on this path.

### One theorem for the detector and its price

The [native `optimal` procedure](../kernel/src/main.rt) checks a concrete detector against the very same network that supplies the price witnesses. It has a total contract for the mathematical procedure. Parsing, search, selecting the circuit and binding that circuit to RTL remain separate. Three conclusions follow when the procedure returns true.

1. The selected groups have the claimed total price.
2. On **every** input with the two fixed constants and a true legal endpoint, the supplied detector returns the event. Detector inputs are constants, free readings and the selected groups in order. The detector cannot address an arbitrary internal DUT wire.
3. No cheaper selection admits **any** exact deterministic function of its own observations. This part does not restrict alternative implementations to the supplied gate vocabulary.

[`project-sound` and `exact-sound`](../kernel/specs/Lib.antt) transfer the projected rails and the successful split tree to concrete inputs. `optimal-sound` combines that implication with the witnessed payment. A zero-cost question checks the price and detector with an empty ledger. Separate sample witnesses ensure a nonempty domain and distinguish a constant event from a nonconstant one.

A [joint prefix proof](frame.md#joint-proof-with-a-shared-gate-prefix) can branch on internal rails. The host moves the fan-in of used observation ports to the start of the NAND graph, keeping final inversions in the suffix where possible. Rattle evaluates this prefix once over the abstract inputs. `run-append` proves that concatenation preserves execution. `prefix-exact-sound` transfers the checked suffix cover to the full circuit. `prefix-optimal-sound` combines that conclusion with price and collisions evaluated from the original input vectors on **every** gate. Each witness must still realize its claimed observations. No internal rail is added to the detector bus.

The host still has to translate RTL and wire indices correctly. A [permutation test](../tests/test_prefix.py) independently compares every endpoint before and after reordering on 4,576 evaluations. [Three small examples](../tests/check_prefix_quotation.py) also reconstruct the entire optimum claim as AnTT terms. Both kernels accept the positive cases. Five altered claims fail at the expected type checks. Dispatch from a raw joint frame to the typed arguments remains outside the ordinary Boolean reader theorem.

Use `--full-model` on `build`, `demo`, `sweep` or `verify` to require a joint result or a checked hidden pair. `--explore` only builds a proposed set of questions. On a checked build, inspect `certificate_path` in `report.json` or the JSON output.

| Path | Evidence |
| --- | --- |
| `optimum` | Joint question plus an independently translated disagreement check |
| `hidden` | A conflicting pair for the complete word on one circuit |
| `bound_and_miter` | A model-bound price and a separate equivalence check |
| `cover_and_miter` | Boolean exclusion of every cheaper hitting set and a separate equivalence check |
| `miter` | A zero-cost detector with a separate equivalence check |

The last three are useful when full-cone splitting is costly or a tight integral payment is unavailable. They rely on additional host correspondence between separate questions. Direct mode refuses these paths. Replay of an older version 2 experiment reconstructs its original questions. Version 3 records when the direct question is required. A failed native check never triggers an automatic downgrade. Exit 3 denotes an identified resource limit, including native search fuel. Exit 2 denotes an error such as invalid evidence. Neither is an impossibility certificate.

[The finite reference set](../tests/test_optimum.py) includes all 1,144 tight or free cases from the two-bit population. It independently synthesizes a sum of minterms, including repeated tap occurrences. Tests change gate polarity, the proposed price, selected actions, witnesses and split advice. Correct payment alone must never rescue an incorrect detector.

## How the questions bind to the problem

The [replayer](../src/wirewitness/engine.py) takes the original trusted project separately. It imports RTL again, checks file and netlist identities and reconstructs every question. The supplied question list, optimizer results and stored logs cannot establish a verdict on their own.

1. [Existence and collisions](../src/wirewitness/obligations.py) are concrete evaluations. The host fixes every relevant primary bit. The native checker must establish legality, the requested event values, equal current probes and the **complete** difference mask across available actions.
2. The selected graph may read only paid or current samples. Its recomputed price determines the lower bound. Each numeric charge refers to a checked collision. The required coverage and the selected price are rederived from the project.
3. A positive result needs the absence of a legal disagreement between event and detector. The translator can replace upstream logic by shared free boundary bits. Since every real execution gives such a valuation, the relaxation can make proof harder. It cannot remove a real execution when constructed faithfully.
4. [Local substitutions](../src/wirewitness/cuts.py) are proposals. Each needs its own universal equality on a common boundary, followed by the residual check. Replay restricts the order to earlier wires, disallows stale aliases and rejects an unaccounted input. The soundness of composing the translated substitutions remains part of the host reasoning.
5. [Guards](../src/wirewitness/images.py) check both directions for each outcome. The forward check rules out a missed real execution. The inverse check evaluates a proposed hidden-input function for every accepted word and requires a legal execution of the right class reproducing that word.
6. [Capture analysis](../src/wirewitness/diagnosis.py) checks a witness for every reported possible class. For an exclusion, a universal problem rules out the other class under a subset of readings. One additional execution per retained reading establishes that the remaining subset alone cannot force the conclusion. A contradictory capture excludes all legal executions under its reason. The base model must be feasible.

7. [Reachable windows](../src/wirewitness/reach.py) have reset-image, origin and closure obligations. The general theorem is separate from the host binding between those premises, the transition model and the bit-vector decision diagram.
8. [Read policies](../src/wirewitness/resolution.py) have their own circuit miter, concrete witness rows, a host-checked adversary graph and [optional direct AnTT proof](readings.md). The ordinary runtime does not invoke AnTT separately on that graph.

The runtime proof does not depend on the SAT solver finding a particular answer. Native replay skips placement, Z3 and projection synthesis. Yosys is still required to reconstruct the model and generated integration.

## Continuous observation

[The tracker](../src/wirewitness/tracking.py) restricts the register cone by following ordinary next-state dependencies to closure. Rattle checks a reset-reachability certificate on those bits, exact initial-state membership, concrete transition witnesses, universal coverage, and one alarm and update condition per related plant and observer state. The host must include every relevant dependency, build the same queries as the hardware model, and faithfully reassemble their premises.

An independent [reset test](../tests/restart.sv) compares both exported wrappers to a pending-transfer module. Icarus checks all 4,096 six-command histories, with no pulse and with one pulse in each of six positions. Per wrapper this exercises 172,032 ordinary clocks and 24,576 between-clock pulses. The design has an active-high asynchronous bit that resets to one and a synchronous bit outside the monitor cone.

The [general proof](../theory/src/Lib.antt) `stream-sound` carries a simulation relation along an arbitrary legal finite prefix. `history-conflict` excludes all deterministic functions of identical histories ending in different events. `no-lookback` allows a detector to wait for any fixed number of earlier samples. Equal readings on a cycle followed by a conflicting exit give it two full windows demanding different answers.

With `make tracking-proof`, [the concrete FIFO proof](evidence/stream_fifo/antt.json) establishes these claims on a projected table. It also gives an injection of nine cases into the memory of every exact Mealy observer on the selected pins. All physical input assignments that yield the same labeled transition can share an abstract drive. The quotation alone cannot establish which RTL input vectors produced those moves, the price of another plan or a property of pin assignments beyond the quoted table. [The full replay](tracking.md) checks those other obligations separately. In particular, a changed input witness can leave the abstract AnTT term unchanged while invalidating native replay.

**From exported rows to restarted monitoring.** The optional [`--monitor` quotation](tracking.md#check-the-exported-monitor-and-later-resets) parses the generated case template, checks its sensitivity list and decodes each concatenated address and result independently. [AnTT](../theory/restart/Suffix.antt) compares the cells with the Mealy table, composes steps with the observer relation and proves the pre-edge alarm and post-edge sticky history at each index of an infinite stream of legal commands. A shared reset edge reinitializes both machines. Only an asynchronous monitor models a between-edge pulse as a reset. A proof over command streams does not establish pulse detection on a physical part.

[The pipeline](evidence/restart/pipeline.json) and the [vector](evidence/restart/vector.json) and [counter](evidence/restart/counter.json) filters have independently reproducible receipts. The two filters share the same [case rows](evidence/restart/monitor.sv). Both have proved spurious and missed alarms if the observer misses a pulse. [Seven deliberately false claims](../tests/check_restart_rejections.py) test that a valid-looking wrong case, incorrect output gating and other reset errors actually fail elaboration. The template reader and assignment of real pins, clock events and reset states to mathematical commands remain trusted. Arithmetic observers use a different implementation check.

For a **finite** window, the [rank theorem and constructive search](../theory/finite/Suffix.antt) apply on the reachable table. A matched move takes the pair rank down by at least one until zero, where equal observations require equal events and the successor rank stays zero. The function `window-alarm` searches the legal runs with the given suffix. The [pipeline proof](evidence/pipeline/antt.json) proves this function correct on full windows and excludes both smaller depths with one pair of histories. The search function is a mathematical reference. The generated SystemVerilog follows the independently checked Mealy machine. Direct finite quotation currently supports at most 32 state and drive combinations after padding, and at most 64 previous samples.

## Fixed-delay observation

[Horizon](horizon.md) uses the tracker’s projected register closure and initial image. Every sample carries a letter, including idle cycles. For a purchased menu the event at index t must be a function of the letters from reset through t + D. A prefix that ends before that edge owes no such answer.

[The rank library](../theory/horizon/Lib.antt) proves the equivalence between a deterministic delayed observer and the absence of an opposed matched pair. Its executable criterion `check` accepts a pre-target relation and positive post-target ranks. `checked-observer` gives a decoder, `rank-complete` constructs a ranking at each feasible deadline and `rank-minimal` bounds valid ranks on each proposed domain. `must-distinguish` states the condition on any improved projection at a **given** deadline. `no-finite-delay` requires a nonempty matched loop **after** the disputed event. This is different from the tracker's lookback obstruction, which pumps a prefix **before** a later disagreement.

[The monitor library](../theory/pending/Lib.antt) uses the same horizon rows and observation type. `additive` proves that equal-future grouping and sharing equal incoming equations with matching resets preserve each OR of support bits. The invariant quantifies over every group sharing a register. `ranked-monitor` connects a checked relation and rank to the delayed stream output, assuming the layer representation, trimming and local register conditions. `every-word` also handles empty support, the warm-up interval and sticky behavior. A clocked clear restarts the machine. There is no asynchronous-pulse guarantee.

The [dual-kernel receipt](evidence/antt.json) lists 42 horizon and 60 monitor claims, all without axioms or native answers. The priced pipeline and the two-support-register example in those libraries are concrete mathematical instances. They do not represent an arbitrary user's RTL.

On a real project the [translator](../src/wirewitness/horizon_claims.py) reconstructs a separate native NAND question. It binds projected bits to each move, checks the ordering of distinct symbol classes and equality within each class, and issues all matched-step membership and descent checks. A special case checks equality of event bits within each class when no memory is needed. A missing initial pair, missing successor or unranked conflict makes the question fail. The [lower-bound translator](../src/wirewitness/horizon_witness.py) uses the native model checks on actual marked reset executions, including active-step legality and loop closure. The host associates each pair with the relevant interval, computes the projection and composes the obligations.

For default hardware, the host checks the sparse grouping, reset and coefficient structure. Rattle compares every distinct emitted input predicate with its exact word set. At up to twelve live support and probe bits combined, an extra Rattle query checks the full related update. Yosys separately checks the emitted update against arbitrary related supports. The optional compact window uses the bounded detector and price proof on the same reachable control domain. Its direct implementation assumes legal inputs and only checks warm-up for validity. The project reader, assignment of physical bits, extraction of the relevant rows, binding to the AnTT conditions, HDL emission and external tools remain outside a complete compiler-correctness theorem.

### Fixed windows and a real deadline

With `--lookback finite` the second objective is the shortest history among all cheapest plans. In the [fixed-window library](../theory/window/Lib.antt), `window-iff` characterizes functional detection by two matching paths joined at a single opposed transition. `checked-window` proves the coverage rule for the submitted two rank tables. `canonical-iff` gives completeness via a bounded construction. Both directions use the same step relation. `past-iff` and `both-iff` characterize failure over every finite history or over every finite history and delay. In the latter case, one pair can repeat a leading and a trailing loop independently. The two starts can have different reset prefixes. With n reachable states, n² ordered pairs suffice as a history cutoff whenever a finite history suffices.

The statements assume that every row source is a valid entry, observation equality agrees with the selected projection and the table describes the legal steps. On their own, they allow an empty language. The [duration library](../theory/terminal/Lib.antt) checks exactly which lengths are possible. For N states, label a state by its maximum number of outgoing steps, using N for an unbounded supply. A finite label decreases on every step and a positive one has a successor exactly one lower. An infinite label has an infinite successor. `run-iff` uses an attained maximum over the initial states. `terminal-deadline` and `unbounded-deadline` connect that maximum with eligibility and decoder existence. Both libraries use the ordinary AnTT definitions with no native extensions or axioms. See the [window](https://github.com/nazeeh111/WireWitness/actions/runs/50696438802) and [duration](https://github.com/nazeeh111/WireWitness/actions/runs/50698633506) checks.

For a user project, `extent_claim` reconstructs a NAND network for the duration labels and their maximum. The history condition uses a second set of decreasing labels in `rank_claim`. The reader for a [marked witness](../src/wirewitness/horizon_witness.py) supplies both initial states as inputs, checks membership in the reachable domain and executes each legal step. Repeated segments must return to the same state on both sides. A proof against a shorter lookback is a separate lower bound. It can need a different set of separating pins even if it reuses the same execution pair. Clipping a prefix changes the replay’s initial states and removes those early differences. For a finite domain the price lower bound is checked at the longest eligible history. All of these checks depend on the host for the correspondence between rows, clips and translated proof inputs.

The [interval library](../theory/interval/Lib.antt) connects eligible lengths, pair separators and weighted charges to the optimization objective. `interval` proves the two optima for every intervening deadline. `terminal-band` uses the longest eligible history when future deadlines can run out. `now-optimal` and `later-optimal` prove that the pipeline’s pending bit costs one at every deadline. The earliest response-only plan starts at delay one. At that point it saves one previous sample relative to the request pin. [Both kernels](https://github.com/nazeeh111/WireWitness/actions/runs/50700867966) checked 26 statements without axioms or native extensions. The [RTL regression](../tests/test_history.py) separately generates and checks the decisions at delays zero, one and three.

### A price proof on the actual AXI download

`make horizon-proof` extracts all ten bundles for the six [interactive examples](https://nazeeh111.github.io/WireWitness/horizon.html), checks their archived native frames and generated hardware and then quotes the one-clock AXI example into AnTT. Run in a clean build directory or choose a fresh `HORIZON_PROOF=build/another-delay-proof`. For the default location the following commands inspect the generated input and the receipt.

```sh
python3 tools/check_horizon_quote.py build/horizon-proof/skid --rtl --emit build/skid-source
cat build/horizon-proof/axi.json
```

`--emit` only writes terms. The [Linux replay](https://github.com/nazeeh111/WireWitness/actions/runs/50694381971) checked [29 statements](evidence/axi-horizon.json) with both kernels without native extensions or axioms. CI compares the new receipt with the recorded one, including the hashes of the attachment, monitor, rank data and three scan manifests. The [reader](../tools/check_horizon_quote.py) binds the raw sixteen-row transition relation, reset image, two purchased masks, ranks and opposed paths in the downloaded bundle. [The concrete proof](../theory/horizon/Skid.antt) checks the two rank tables and the linked histories. With downstream ready and valid free, let v be the price of upstream valid and r that of upstream ready. `budget-iff` states that a budget b suffices at delay d exactly if **v ≤ b or (d ≥ 1 and r ≤ b)**. It ranges over nonnegative integer prices, every subset and every deterministic decoder. At the example prices the optimum drops from 4 to 2. The loop rules out downstream-only detection at every finite delay.

The same rows interpret the first four samples of three [recorded AXI traces](scan.md). For the disputed sample 2, filling the missing upstream-ready reading at sample 3 decides the event. The theorem is about that prefix and those masks. The independent VCD reader supplies the bits and timestamps.

With `--rtl` a [narrow reader](../tools/horizon_rtl_terms.py) checks the attachment and decodes the one-bit monitor from `monitor.sv`. [The RTL terms](../theory/horizon/SkidRTL.antt) compare all binary combinations of the three current register bits, clear and probe, then relate the output to arbitrary legal command histories. After a sampled clear the first active edge cannot fire. Later alarms report the preceding edge. Sticky collects the reported events and clears at restart. Two equal-age histories reach the same final input and the same warm-up and sticky flags but demand different alarms. `history-register-needed` proves that those flags and even the entire current word cannot replace the data distinction. The grammar, attachment comparison and interpretation as two-state sampled logic are trusted. Timing, unknown values, asynchronous pulses and arbitrary SystemVerilog fall outside this quotation.

### An implemented OpenTitan window from reset to sticky

Run `make window-study` and then `make window-proof` in a checkout with the [proof tools](install.md). This builds the two bypass-permitted monitors, checks the [quoted inputs](../tools/check_filter_quote.py) with both kernels, then tests broken layouts, witnesses and equations. Inspect the terms separately with `python3 tools/check_filter_quote.py build/windows --emit build/filter-terms`. Emitting terms alone checks no theorem.

The [Linux run](https://github.com/nazeeh111/WireWitness/actions/runs/50705849262) checked [53 statements](evidence/filter-window.json) without axioms or native extensions. In the [concrete proof](../theory/horizon/Filter.antt) each of 16 control states has a reset path. The 64 actual table rows and the two-input transition equations agree in both directions. Paired paths establish the lower bounds. For **every** nonnegative delay and lookback, `window-iff` characterizes the sufficient purchases. With enable and output already available, the first fixed-window optimum costs 6 and needs three prior readings. With a full prefix from reset the immediate optimum costs 4. Every positive deadline costs 2 in both regimes. The [measurements](../benchmarks/horizon/windows.md) distinguish price, lookback and registers.

`installed` connects each emitted wrapper and monitor to the pre-edge output, valid, alarm and sticky on arbitrary finite binary histories after a sampled clear. It allows unknown initial **binary** state and repeated sampled resets. Hardware was read back at delays zero and one. Longer delays use the mathematical decoder result and would require retaining the decision. `unsampled` exhibits a false alarm when an asynchronous reset fits between two sampling edges. The alternative two-bit trailing count and its lower bound concern the specified data memory with fill and sticky separate. The immediate shift implementation in this pair uses three data bits.

We trust the correspondence of a hand-written recurrence to [the pinned RTL](../integration/filters/prim_filter.sv) and a narrow [equation reader](../tools/filter_rtl_terms.py) that rejects unfamiliar layouts. These proofs do not verify general SystemVerilog parsing, Yosys, physical timing or the host search.

### Independent payloads

The [payload library](../theory/payload/Lib.antt) separates two premises. A common legal replacement for every move preserves the source, event, retained word and successor. Any opposed pair can use the same replacement and still be opposed. Conversely every retained move has a concrete representative. This transfers detection, eligible deadlines, optimal menu price and minimum lookback at that price. A group containing both control and payload bits still costs the full group price.

A **specific capture** may include arbitrary nonzero readings. We need the stronger property that every retained move can realize **all the omitted inputs together**. This preserves the set of compatible event labels, the verdict and the earliest decisive delay. A checked counterexample with legal words 00 and 11 explains the need. Both bits can vary. Dropping them separately would declare a contradictory 01 reading clear. The [two-kernel run](https://github.com/nazeeh111/WireWitness/actions/runs/50704712744) checked 28 claims on finite histories under these premises.

In [the executable](../src/wirewitness/plant.py) a structural pass proposes distinct input identities. Rattle checks each identity, coverage of every legal control move and the converse question with **all** selected inputs simultaneously free. Paired lower bounds still use complete physical words. The [scan](../src/wirewitness/scan.py) preserves masks and fills known values back into both reconstructed stimuli. A replay always uses the representation named by its certificate. The host connects tap numbers to VCD bits, packs the symbolic rows and applies the substitutions. The theorem does not verify this Python code or the input frontend. [Independent RTL replays](../integration/axil_write/payload.md) test those connections.

## Legal-stream memory

[Example and replay](window-memory.md#what-if-the-rtl-forbids-some-readings) · [General argument](../theory/access/Lib.antt) · [Certificate reconstruction](../src/wirewitness/access.py)

The legal variant retains the total detector’s proofs and adds three Boolean questions.

1. From the sampled reset image, replay every path used by each fixed **observed** history. Check legal inputs, state updates and a common value for the OR of all alarms delivered before the cut. Check all observed samples agree within each history. For every pair, check matching continuation observations and a disagreement of the required delayed event. That event can precede the cut.
2. Include the cleared data code at **every** reachable projected state. Require closure on all plant transitions. Whenever a code uses a different representative, require equal alarms and the same packed successor for each admitted state and move.
3. Check the physical reset code and every transition of the reduced table against the representative semantics, including spare register codes. Independently, Yosys compares the emitted monitor to tapes in each representative class and checks reset and sticky update.

[Both AnTT kernels](https://github.com/nazeeh111/WireWitness/actions/runs/51596668162) check the 27 selected `access` statements with no axioms or native extensions. `later-snapshot` and `later-bits` allow a common cut later than the first valid time because sticky has not yet been set. `linked` and `recoded-correct` transfer the original answer through the invariant. `dense-upper` constructs a binary implementation given enough codes. These results depend on the interpretation of the finite model and the construction of the Boolean questions.

The [sticky feedback library](../theory/sticky/Lib.antt) allows either common bit. `matches` derives its value from the delayed events after validity starts. `snapshot` requires a single observed history per vertex even when different comparisons use different hidden executions. `project` preserves this condition under pointwise recoding. `feedback-states` and `feedback-width` apply to deterministic machines whose output and update can both depend on elapsed active time and the true pre-edge sticky register. Only valid alarms set that register. A sampled clear restarts the epoch. The theorem assumes the checked path and observation relations. The Python certificate translation and RTL frontend remain trusted.

`make access-study` compiles AXI-Lite and OpenTitan, replays both versions, traverses the reachable product against an event queue and exercises the [independent AXI-Lite checks](../integration/axil_write/delay-family.md#replay-and-scope). `make access-proof` asks both AnTT kernels about the four-clock case and runs changed-input controls.

### The decoded four-clock AXI-Lite controller

The [two-kernel receipt](../benchmarks/residual/legal-results.json) includes 45 selected statements in 188 admitted declarations, no native extensions and no reported axioms. The [Linux run](https://github.com/nazeeh111/WireWitness/actions/runs/51601586276) also exercises malformed inputs and false claims. Use `make access-study` followed by `make access-proof`. For inspection, run `python3 tools/check_access_quote.py build/legal-data/axil_d4-legal --emit build/terms-d4`.

What is joined in this instance?

- [The reader](../tools/access_terms.py) follows the live combinational cone in `miter.json`. The proof compares its six control registers, five control inputs and three monitor taps against explicit [controller equations](../theory/access/Write.antt). Across 17 reachable control states, each of the 544 control choices corresponds to the projected table of 208 moves. Payload values remain arbitrary. No payload bit appears in this control cone.
- `separation` handles the 15 comparisons between six fixed prefixes. `concrete-lower` allows the real sticky bit as feedback. `menu-states` rules out fewer than six data states even for a reporter given a function of the complete 78-bit menu. `fixed-states` and `fixed-width` cover a fixed starting image as well. The two unreset timeout bits cannot affect the bus trace after reset because the empty address slot forces a reload.
- `queue-invariant` links the controller state and the original detector code to the pending event queue. A search proposes the entries. The proof checks their preservation on every move. `compact-correct` connects that queue to the six-state implementation.
- [The installed monitor](../theory/access/WriteRTL.antt) uses the register and output equations read from the entire generated module. `wired` checks all eight data patterns, including two spare codes, against all eight input words. `reset-exact` covers delayed responses after sampled reset, and `sticky-law` checks the recorded alarm history.

This links two **decoded** circuits. The user’s choice of event, original RTL elaboration, interpretation of the decoded gates, Python readers, wiring review and bit order are trusted. The checks pin the project, controller and source attachment by hash. Separate ABC PDR comparisons test original, flattened, independently cleared and iCE40-mapped circuits. They are external solver results. No argument here establishes analog reset behavior, a routed netlist or physical timing.

### Why the bound holds at every positive delay

[The extended receipt](evidence/axi-spacing.json) preserves the 45 four-clock statements and adds 18 family results in 222 declarations overall. [Both kernels](https://github.com/nazeeh111/WireWitness/actions/runs/51604967706) checked the same decoded controller and monitor subjects without native extensions or reported axioms. [WriteFamily.antt](../theory/access/WriteFamily.antt) establishes the following facts.

1. The ready pair marks a candidate. Both ready bits low with register write enable low on the next clock confirm it. A candidate excludes events on the two preceding clocks. The [generic spacing proof](../theory/spacing/Lib.antt) constructs a reversible numbering of pending strings with two zeros between ones.
2. From reset the controller can reach S12 quietly. Move 168 holds that state. Moves 170, 51 and 157 return to it with a pulse on the last move. Padding with the quiet loop realizes every allowed pending string at a common age with no earlier positive reports. Identical subsequent samples reveal the strings one bit at a time. The lower bound allows sticky feedback.
3. `family-width` gives necessity and sufficiency for D ≥ 1. `fixed-delay-width` specializes to a known reset valuation. `family-bank` covers a chain of local encoders satisfying the stated table equations. `family-layout` constructs such tables with sufficient capacities. The [potential argument](../theory/potential/Lib.antt) gives a separate lower bound for partitions restricted to admissible block lengths. It measures the sum of local widths, which can exceed the global minimum.

The [worked example](../integration/axil_write/delay-family.md) describes the sampling convention. This derivation does not read arbitrary segmented SystemVerilog implementations. An installed observer needs a separate check of its physical codes, pin order, startup and transition equations.

### A decoded 128-clock pulse implementation

A [further quotation](evidence/axi-bank.json) specializes the block implementation to the 128-clock, three-sample limit. On [Linux](https://github.com/nazeeh111/WireWitness/actions/runs/51612448129), both AnTT kernels checked 95 selected statements in 326 admitted declarations. This includes all 63 previous statements. No native extensions or axioms appear in this instance.

- [The reader](../tools/bank_terms.py) requires the same controller, menu, transition rows, frontier, attachment and instrumented design as D4. It reads every line of the D128 monitor and recovers bit selectors, literal masks and control constants. It accepts a narrow module shape.
- [The wiring proof](../theory/access/WriteBank.antt) covers every binary assignment to 86 stored data bits and the three probes. The first two registers each hold one sample, followed by 42 two-bit codes for three samples each. `bank-all-clocks` compares the combined six-register control evolution with the standalone one, the pre-edge valid and alarm outputs with the warm-up interval and delayed event, and post-edge sticky with delivered alarms. The initial sampled reset is required. Later sampled resets can recur at arbitrary times.
- [The cost proof](../theory/access/WriteCosts.antt) checks 2,329,656,394,758,689,636,371 states in binary, proves 71 bits necessary and sufficient without the block restriction, and proves 86 optimal with complete independent codebooks spanning at most three samples. Eight fill bits and one sticky bit take this implementation to 95 declared registers. There is no minimum-area claim.

Rebuild with `make access-study`, `make pulse-study PULSE_FLAGS=--quick` and `make pulse-proof`. [Changed-input tests](../tests/check_access_rejections.py) distinguish structural rejections from changes that reach type checking. The hashes of `monitor.sv`, `attached.sv`, `horizon.json` and `closed.ww` must match the [placement study](../benchmarks/residual/pulse-results.json). Interpreting the decoded binary equations, RTL elaboration and the two readers remain trusted. The full 74-bit output comparison and cell mapping are independent EDA checks.

## Whole-capture diagnosis

[`ww scan`](scan.md) uses the same closed control relation as `ww track`. Starting states are either the exact reset image or the entire reachable domain. Each VCD sample supplies a mask and the values at its known positions. Missing bits impose no restriction. A history must fit every sample in the selected prefix, with adjacent state labels equal. A legal finite history needs no outgoing transition after its last edge.

**Native replay.** The checker receives the state and move witnesses, closure obligations and distinct [NAND queries](../src/wirewitness/scan_transfer.py) for each requested transition, overlap or reading. Direct requests pin their input masks and proposed outputs. If exact-key reuse would exhaust the transfer budget, the host can replace the direct set by partially pinned inputs called cubes. Outputs stay fixed. Each positive predecessor or successor bit retains a witness. Each row leading to an absent bit retains an unavailable state or a mismatch. These are suggestions for proof compression. A closed query excludes even a single incorrect output bit for every completion of its free seeds. The host intersects a column index for each input bit, then checks the selected question against the original arguments, pinned answers and network. [Mutation tests](../tests/test_scan_cubes.py) corrupt that lookup and remove a required seed. The host reconstructs this list from the original VCD, settings and plant, checks the supplied proof trees and regenerates all files. It is trusted for key reuse, chronology, equality of adjacent states, the paired-word shortcut and translation to NAND.

**Why a question can cover several requests.** [The transfer proof](../theory/transfer/Lib.antt) imports the [same NAND specification](../kernel/specs/Lib.antt) used by the Rattle checker. `candidate-iff` proves membership at a single question index, requiring the same operation, the same two output words and compatible input fields. `winner` selects the first surviving index. `index-guard` connects that test to flat rail replay under a shared field layout. `layout-trap` exhibits two different layouts that flatten to the same bits. `batch-sound` applies `Nand.sound` to each covered request in a supplied list of closed questions. `recheck-sound` describes the independent guard on a selected graph and root. `projection-sound` and `overlap-projection` justify sufficient input masks. The [concrete transcription test](../tests/check_transfer_theory.py) matches one small NAND network to the quotation and checks both directions of the AXI support calculation.

**Factoring.** `transfer-factor` proves a law about two-rail NAND semantics. Each expanded product must have the same factors as some original product and conversely. Under that premise the result is unchanged even on unknown rails. `small-equivalent` and `grouped-equivalent` instantiate exact replay on two emitted pairs of graphs. [Binding tests](../tests/check_factor_theory.py) check the gates and every combination of the two rails for each input. [Negative controls](../tests/check_factor_rejections.py) require twelve incorrect statements to fail. The proof covers the stated law and concrete graphs. The host chooses the factors for arbitrary inputs, connects them to transition rows and constructs the final network.

The [two-kernel record](evidence/antt.json) covers 51 transfer claims with the native `nat` extension. The [upstream checker](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/antt/docs/core-checker.md) reports the proved kernel's dependencies in `both` mode. A separate ARM run with `new` gave the same statement and dependency content hashes for all 51. The numbers of dependencies taking native answers differed on 39. For example, `batch-sound` reported 10 on ARM and 39 in the Linux dual run. The stored receipts retain the Linux counts. The mathematical theorem takes the schema, binding between operation and graph, list of requests and successful checks as premises. Python builds these objects. Coverage of a list does not establish that the host supplied every request needed by a waveform. The test and the theorem have separate jobs.

**Formal recurrence.** [The general library](../theory/hindsight/Lib.antt) ranges over a finite list of legal moves, an initial mask, a word matcher and a correct state equality test. `all-clocks` connects the mathematical sweep to all compatible histories. `first-conflict` identifies a failing prefix boundary. `reads-complete` uses a common history for the target and reading in either order, including a simultaneous reading. When both event values are live, the two orientation flags cover every total one-bit decoder. `rejects-overlap` explains why a shared bit in two opposing paths suffices to discard it. `pair-trap` refutes using a differing pair as evidence of sufficiency.

**Concrete replay.** `make scan-proof` uses [an independent capture reader](../integration/axis_scan/axis_scan.py) and [a term generator](../tools/check_scan_quote.py) to state the four AXI results. Each timeline, focus and boundary is quoted, including the first impossible sample of the conflicting trace. Three pairs of opposing paths name actual move indices. Three advice claims check all 13 recommended readings, their positions and polarities. [The two-kernel receipt](evidence/axis_scan/antt.json) records 18 claims, 540 admitted declarations and no native extensions or reported axioms. These theorems concern the quoted table and samples. The relation to RTL, VCD parsing, absolute timestamp arithmetic and host code remain separate. The [independent simulation](../integration/axis_scan/README.md) and native obligations test parts of that correspondence.

**Other recordings.** The quotation tool accepts `wirewitness.scan/1` only. Symbolic scans, even when chosen automatically, need `ww scan --replay` and are outside this concrete exporter. [Check a short scan](scan.md#prove-a-short-capture-in-antt) with its own generated finite state type. The [loader](../tools/scan_bundle.py) parses the projected table, initial mask, row indices and CSV. [The emitter](../tools/scan_export.py) proposes state-specific prefix and suffix equations. AnTT checks them, the absolute decision and horizon indices and, when applicable, every offered or excluded reading. [The generic export of the refill recording](evidence/axis_scan/export.json) has six checked claims and 383 admitted declarations without a native extension. `checked-display` compares the exact first 32 entries, including pin order and polarity, with a traversal of the full advice matrix. The quote does not import the original RTL or resample the VCD. Use both verification paths. [Five negative controls](../tests/check_scan_rejections.py) rehash modified records before generating claims. The unchanged recording must elaborate and each altered claim must produce a type mismatch.

## One-way channel

[Channel replay](channels.md#evidence) establishes sample realization and coverage, a direct circuit claim for each received answer bit, and separate Boolean exclusions of a cheaper raw subset and a narrower code. The host binds the sender-only expressions and the received words, constructs the graph and validates the clique used for color renaming. In an impossible case, two verified realizations and a shared circuit conflict are sufficient. Their scope is marked `conflicting_pair`.

`make channel-proof` checks [AnTT proofs](../theory/channel/Lib.antt) on three published feasible channel tables and the [conflicting CPU pair](evidence/channel/hidden/bundle/channel.json). The algebraic result excludes any smaller fixed-width alphabet on the supplied rows. The host still connects those rows to the hardware. [The integration experiment](../integration/channel/README.md) separately compares the actual hardware with the upstream RTL and a hand implementation.

For `--min-inputs`, the host also derives [necessary input differences](channels.md#what-the-extra-certificate-proves) from groups of sender words that cannot all stay merged. Rattle closes the resulting coloring and price questions. The optional [skid control proof](../integration/channel/CONTROL.md) takes a different route. It proves coverage and realizability for every finite active prefix of a Boolean recurrence, then forces the one-bit partition and every used receiver cell. The [checked statements](evidence/channel/axis/control.json) include pointwise agreement with the simulated control transitions and exported circuits. Icarus, pin selection and transcription into Boolean observations remain trusted.

```sh
make channels
make axis-proof
```

The [general AnTT library](../theory/support/README.md) proves the quotient argument for arbitrary encoders and decoders, conditional on real conflicting endpoints, a noncolorable quotient, cover lower bounds and a working code. The register instance proves the obstruction and cover bound directly on 16 rows. The Python implementation constructs these premises for general projects. A [separate comparison](../tests/check_support.py) checks the proposed support and each recorded constraint by enumerating partitions on two small alphabets.

### Unknowns inside a combinational channel

The [importer](projects.md#unknowns-during-rtl-import) uses temporary symbolic drivers to prevent early optimization of X-valued controls. The guarantee starts with the resulting netlist. Yosys can leave unknown constants in inactive branches. On arbitrary-entry single-sample channels WireWitness can [prove independence from these constants](../theory/rails/README.md). For every affected bit it carries a representative value and a conservative flag that marks possible dependence on X. Native Rattle must exclude that flag across all Boolean inputs and register states with reset inactive, before applying project assumptions. A failed exclusion gives no verdict. This exception to the ordinary strict reader does not apply to Z, other commands or sequential reset reasoning.

`rail-value` and `independent` [prove](../theory/rails/Lib.antt) the implication for abstract expressions. `make cell-proof` runs Icarus on the Yosys primitive library and [rebuilds 24 agreement statements](evidence/cells/antt.json) covering 52 binary rows and 264 value/flag combinations. These checks bind the measured tables to abstract primitives. They do not formalize simulation, the construction of a graph from a full netlist, signal names or Verilog four-state semantics.

### Factored hardware

With `encode --lut4` the [record](evidence/channel/requests/bundle/channel.json) includes the ordered LUT input indices, integer masks and output indices for the sender, decoder and raw alternative. Number input pins from the least significant bit, then gates in topological order. The first gate input selects bit zero of the mask address. Output indices start with the least significant output.

The [translator](../src/wirewitness/channel_lut.py) rejects forward references and dependencies on unselected inputs. It interprets each mask as a NAND multiplexer tree. Rattle checks all three translated blocks on their required input rows and uses the sender and receiver networks directly in the per-event circuit obligations. The two-wire message and unmodified side bits are the only data reaching the receiver. [Mutations](../tests/test_channel_lut.py) independently change each of the three masks while preserving valid shape and width.

The host still supplies index, table and HDL translation. The [memory example](../integration/channel/LUT_PROOF.md) also checks necessary conditions against all permutations of its four message labels. The final count argument uses the stated single-output LUT model. AnTT's general message theorem concerns the rows and encoder table. Gate mapping, four-state simulation, area and routed timing have their own evidence.

## Concrete AnTT replay

The [one-cycle mailbox example](evidence/mailbox/report.json) binds the bundled mailbox sources with `history = 0` and `delay = 0`. This directory is a compact proof example. To regenerate a complete checked bundle, use the first two commands below.

```sh
./ww build src/wirewitness/examples/mailbox.json --history 0 --full-model -o build/mailbox
./ww verify src/wirewitness/examples/mailbox.json build/mailbox --history 0 --full-model
python3 tools/quote.py docs/evidence/mailbox/closed.ww 0 1 2 3 4 5 --out build/quoted
python3 tools/check_quote.py build/quoted --transcript docs/evidence/mailbox/closed.ww
```

The last two commands require the pinned upstream checkout and the two AnTT tools. [quote.py](../tools/quote.py) imports no compiler modules. It writes the mathematical checker definitions plus concrete gates, rails, tree terms and charges to `build/quoted/src/Lib.antt`. Read the theorem statements alongside [the frame](evidence/mailbox/closed.ww). The two sample proofs, two pair proofs, joint optimum and independent detector miter can be checked without executing WireWitness. The [receipt](evidence/mailbox/antt.json) covers six concrete claims, including `question4` for the selected plan, price and detector. Both kernels checked this source with 164 admitted declarations, the `nat` extension and no reported axioms. Large questions can exceed reduction or elaboration limits. Quotation has explicit size caps and accepts selected zero-based question numbers.

For a quick native audit, feed `closed.ww` to `wirewitness-kernel`. Require exit status zero and the final `CLOSED` line. The kernel echoes the checked trees. This checks precisely the supplied mathematical questions. Use full project replay to test their correspondence to the source and exported artifacts.

### Check the recovered FIFO's actual proof tree

Run `make tape-proof` after setting up [the pinned AnTT tools](install.md). Compare the [ranked observer](evidence/ranked-table.json) and the [gate-level proof](evidence/tape.json). The first speaks about a projected machine on every legal prefix. The second proves that question 75 of the [native transcript](evidence/recurrence/closed.ww) has a closed tree, then uses the original `sound` theorem to show that its mismatch bit is false for every assignment consistent with the seeds. The host translates the arithmetic and reference table into this question. A [third receipt](evidence/fifo-arithmetic.json) checks the implementation from a different direction. A strict reader parses the generated [arithmetic SystemVerilog](evidence/recurrence/monitor.sv), independently recovers the masks and emits Boolean terms for the register logic. `all-edges` covers all 16 register codes, four probe words, both clear levels and both sticky values. `continuous-monitor` connects these steps to the projected FIFO and its simulation relation for every index of a legal command stream. The [two-kernel run](https://github.com/nazeeh111/WireWitness/actions/runs/50683317051) reports 12 claims, 173 declarations, no axioms and no native extensions. The arithmetic reader and translation of the source template remain trusted. A [coherent mutation](../tests/check_restart_rejections.py) changes both the alarm band and the emitted decision to rank seven. The original table requires rank eight, so the changed proof must fail.

```sh
python3 tools/check_tape.py docs/evidence/recurrence/closed.ww 75 --keep build/fifo-terms
```

Inspect `build/fifo-terms/lanes/src/Lib.antt`. The emitted input includes the original gate references, root number, two constant seeds, eight free seeds and the same 152-leaf tree. [The tests](../tests/test_tape.py) parse the quotation back into its original question, check each rail against all 256 binary inputs and [require eight changes to fail](../tests/check_tape_rejections.py).

A single direct reduction exceeded a 1 GiB per-task limit on ARM. [The packed proof](../theory/tape/Suffix.antt) assigns one bit position to each leaf, storing possible-zero and possible-one masks for every wire. `operation-sound` derives the original NAND operation at any such position. The proof checks both argument indices, the two output masks of every gate, the leaf inputs at each fork and the root. Joining small pages of checked gates derives the original `closed` proposition. An incorrect mask cannot justify a new answer. The masks are proposed by Python. AnTT checks their use under the native `nat` extension. [Both kernels](https://github.com/nazeeh111/WireWitness/actions/runs/50682530512) checked the original FIFO comparison with 287 declarations and no reported axioms.

The [exporter](../tools/check_tape.py) takes one Boolean question from a closed transcript. The caps are 512 gates, 64 seeds, 256 leaves, 4,096 seed–leaf pairs, 64 splits in a path and 128 MiB per transcript. A size bound does not guarantee successful elaboration. `--emit` only writes source. Use the ordinary [direct quotation](#concrete-antt-replay) for small joint price questions.

## What is trusted

| Boundary | Status |
| --- | --- |
| Generic observability facts and checker lemmas | Machine checked in AnTT. [The receipt](evidence/antt.json) lists the statements checked with both kernels. No axioms were reported for these statements. The checker specs use the native `nat` extension. |
| Executable Boolean, price and detector procedures | Rattle checked the procedure contracts. The ordinary Boolean replay binds the exact word prefix and suffix. The full mixed-batch protocol, text I/O, host binding and result printing still require independent review. |
| Search | Z3, weighted cover, local fingerprints, cube growth, parity fitting and projection propose advice. Their optimality or completeness is never the sole basis of a positive claim. |
| Execution environment | The resolved local checker and any `WIREWITNESS_RUNNER` launcher are trusted. `WIREWITNESS_KERNEL` can override PATH or the checkout. A substituted launcher can produce arbitrary responses. A digest inside an untrusted bundle does not authenticate those processes. |
| Translation | Trusted Python and Yosys. This includes the expression grammar, cell semantics, unrolling, graph simplification, correspondence of pairs and prices, question construction and certificate framing. |
| Compiler | Trust the pinned Rattle and AnTT toolchains, their documented assumptions and the dependency caches actually used. See the upstream [threat model](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/THREAT_MODEL.md) and [backend refinement](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/refinement). |
| Hardware | HDL emission, Yosys equivalence checks, Icarus simulations, FPGA mapping and routing use separate tools. No theorem here establishes physical placement, metastability behavior, timing closure, or correct operation on a board. |

Review [Rattle’s documented assumptions and known limitations](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/THREAT_MODEL.md). The proof applies to the compiler's internal program. Upstream documents front-end miscompilations and stale-cache issues. The project uses fresh proof directories for its own elaboration and [asks for the actual statements by name](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/antt/docs/core-checker.md). The community build still trusts its pinned compiler, library and logic artifacts.

The host regenerates the HDL and test files before comparing their bytes. Where applicable, verification runs EDA checks on regenerated files and trusted sources unless `--no-eda` is selected. Hidden results have no monitor, and arbitrary-entry experiments have no original-source replay. Capture evidence uses its own replay path without an EDA stage. The manifest detects file changes. It is unsigned. A stored tool version, producer binary digest, historical EDA outcome or timing measurement does not establish provenance or become a theorem. Offline HTML is active content. Rebuild reports from trusted inputs before opening third-party HTML.

## Validation environment

The [recorded build](evidence/rattle.json) ran on an [Ubuntu 24.04 x86-64 runner](https://github.com/nazeeh111/WireWitness/actions/runs/51593926580) using the pinned community kit, two threads and `ulimit -v 8388608`. The [build driver](../tools/build_kernel.py) records the compiler, upstream revision, source digests and separate theorem and verdict outputs. Rattle may choose a different library implementation when given more virtual memory. Compare the actual executable digest as well as the source and theorem records. Earlier receipts include runs under an x86-64 Linux compatibility layer on Apple Silicon.

The build used cached upstream logic and standard-library theorems. Content checks on inputs and matching file digests establish identity for the files compared. They cannot replace the independent derivation of those upstream theorems. Full compiler bootstrap and independent backend rechecking remain outside the recorded result.
