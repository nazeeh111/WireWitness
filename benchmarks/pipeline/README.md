# How much state does a delayed event cost?

[Run the experiment](../../docs/pipeline.md) · [External RTL](../../integration/transport/results.md) · [Deep filter](../../integration/erasures/deep/) · [Recordings](../../integration/erasures/) · [Concrete proof receipts](../../docs/evidence/pipeline-quotes.json)

## Result

Consider one freely variable Boolean event at a module boundary. A tap of age `a` samples the event from `a` clocks earlier, with the circuit's own shift-register contents supplying the initial prefix. A group purchase exposes a fixed set of these taps. Groups may overlap. Count each age once. Its aliases share one loss domain.

An answer about event `u` is due at `u + D` for every `u ≥ H`. At most `E` selected timely copies of any one event can be missing, with absence flagged at the time of reading. A diagonal of readings for the same source time can therefore span several clocks. The class of allowed losses includes permanently missing lanes.

Let `k` be the **(E+1)th latest distinct selected age at most D**.

* If no such age exists, the deadline is impossible at any data capacity. Erase all timely copies. Two streams differing at the first owed event remain indistinguishable through its deadline.
* Otherwise the exact minimum is **2^(D−k) data codes**, or **D−k bits**. This bound applies even to a monitor that knows the elapsed sample number and the prescribed previous sticky flag.

This is an unbounded statement about legal active samples in a reset epoch. It counts the information retained by a deterministic reporter. Startup control, sticky storage, validity wires, extra debug plumbing and the existing circuit state are outside the charge. The lab reports the actual declared monitor bits separately.

### Lower bound

Erase the E latest timely ages. Set the first H events to zero. Then choose any word of length D−k, followed by zeros. These executions exist because the event can be driven legally to either value at every step. Immediately before the first live report all histories are at time H+D with the same sticky value. Their data codes must be distinct.

Take two words whose first difference is at position j. Their surviving ages at most k have finished carrying the entire word before the cut at H+D. Every age greater than D still reads events before the first difference through time H+D+j. Thus the observed continuation from the cut through that deadline is identical, including all presence flags. The required answer at that deadline differs. Equal codes would contradict determinism. The argument also covers a zero-bit bypass, with one data code.

### Construction

Connect only the E+1 latest timely ages. Initialize a zero candidate for the event arriving at age k. On the way to age D, replace the candidate with each later reliable observation of that event. Use one register per step and a combinational output at the deadline. At least one of these E+1 copies arrives, and all present copies agree. No delivery history needs to be stored. The [emitter](../../src/wirewitness/pipeline_rtl.py) shifts the candidates of all outstanding events simultaneously.

The law fails under a superficially similar model. A per-clock allowance of one erasure can destroy tap A at time 5 and tap B at time 6, both carrying source 4. The [switched recording](../../integration/erasures/switched.vcd) exhibits that violation. Unflagged corruptions, arbitrary input restrictions, feedback and independently erased replicas of the same age require different arguments.

## From state capacity to price

At a capacity U of at least one code, let `w = floor(log2 U)`. An exact reporter is possible precisely when the purchase exposes E+1 distinct ages in the closed interval `[max(0,D−w), D]`. Expand this interval one offered age at a time. Emit an implementation whenever the best cost drops.

For E=0 nonnegative prices make a single purchase sufficient, unless a free pin already works. For positive E, choosing groups by price per pin can double-count a shared age. The [planner](../../src/wirewitness/coverage.py) processes the actions in order. At each boundary the state records how many distinct eligible ages are covered and which of them occur in future groups. Only those repeated ages can affect a later gain. Histories with the same key keep the cheapest cost. Hitting the target ends the search on that branch.

For m groups, target q=E+1 and maximum of b live ages, there are at most `m q 2^b` nonterminal keys for one interval, before pruning. Each actual expansion also pays for bit operations and storing the witness. The action order matters. Even a sparse menu can create many live ages. With more than eight groups the planner tries the supplied order, two stable sorts by the first and last shared age and the reverses of those sorts. It minimizes the largest number of shared columns in a transition among these choices, then the sum over transitions, on the full interval. It uses that order throughout the curve. Evidence carries the permutation when it changes. Replay checks that every original action occurs exactly once and rebuilds the price questions without running the heuristic or optimizing. The order need not be best. This algorithm can still be exponential. Work caps and timeouts return no verdict.

### Verifying an optimum without optimizing again

For a claimed minimum C retain only sparse price labels strictly below C. The initial free key must have label zero. For each listed state reconstruct both possible decisions. The next label must be at most the current label plus the price of that decision. A missing child or a successful child has label C. A final unsuccessful child can have label zero. A path spending less than C must stay represented and can never reach success. The selected purchase supplies the complementary upper bound.

Replay checks the lower bound at the **right** end of each storage interval. The implementation at the left end still works throughout, and cheaper plans cannot become feasible before the next break. The final price uses every eligible age, so it applies without any finite upper capacity limit.

The [native matrix translation](../../src/wirewitness/coverage_matrix.py) places the two edges of every retained row on a shared NAND graph. It packs the union of the two adjacent live sets. Eligible ages confined to the current group contribute a constant count. Each edge checks distinct gains, retirement, the success test and the price inequality with full carry. The executable is the same Rattle checker that handles circuit identities. A matrix alone does not identify its physical problem. For example, moving the same overlap pattern to more distant ages can yield identical row bytes. Bundle replay always rebuilds the rows from the project, timing and ordered menu.

## Proof map

| Layer | Checked statement | Remaining boundary |
| --- | --- | --- |
| [Wires](../../theory/wires/Lib.antt), [groups](../../theory/grouped/Lib.antt) and [lags](../../theory/lags/Lib.antt) | From ordered NAND roots, steering inputs and a shift relation to a reporter and code lower bound | RTL elaboration, selection of cones and construction of graph terms |
| [Stepped monitor](../../theory/stepped/Lib.antt) | Matching phase, data, sticky and alarm equations imply correct reports after a sampled clear, including arbitrary old state at clear | [Reader](../../tools/stepped_terms.py) for the fixed single-pin HDL template and physical pin binding |
| [Erasures](../../theory/erasures/Lib.antt) and [coverage](../../theory/coverage/Lib.antt) | Constructive overwrite policy, static-loss restriction and equivalence to coverage of the allowed age interval | The validity flags must tell the truth and the per-event premise must hold |
| [Frontier](../../theory/frontier/Lib.antt), [columns](../../theory/columns/Lib.antt), [Bellman](../../theory/bellman/Lib.antt) and [market](../../theory/market/Lib.antt) | Counting selected ages, retiring columns, projecting the gain, soundness of Boolean sparse-table acceptance, transfer to price intervals and impossibility | Turning a physical menu and serialized table into those mathematical values |
| [Arithmetic](../../theory/ripple/Lib.antt) | Unsigned interpretation of population reductions, retained carry and borrow comparison | The concrete NAND builder and table-to-row wiring |
| [Rattle contracts](../../kernel/specs/Lib.antt) | A successful matrix question has a false root on every supplied row | Choice and completeness of the questions, host, byte transport and toolchain |

Run `make check-logic` for general theorems. Run `make pipeline-proof` for [four concrete intact-tap instances](quotes.py). The exact checked terms [at this revision](https://github.com/nazeeh111/WireWitness/actions/runs/51925780156) cover 21 selected claims for denied requests, 16 for the OpenTitan input, six for a menu that arrives too late and ten for a zero-storage, zero-delay case. Both AnTT kernels checked all 53 with the `nat` extension and no reported axioms. Ten deliberate changes to the terms were rejected. These receipts include graph and purchase evidence as well as step and repeated sampled-reset claims where a monitor exists.

Run `make erasure-proof` to replay the [four erasure quotations](../../docs/evidence/erasure-quotes.json). Both kernels [checked 88 selected statements](https://github.com/nazeeh111/WireWitness/actions/runs/51935642957), with `nat` and no reported axioms. Five altered subjects failed. The [generator](../../tools/erasure_terms.py) quotes the circuit, group and age assignments, the selected physical occurrences and **the actual stored price labels**. AnTT computes acceptance directly. The examples include a repeated age that remains live between groups, a gap in storage widths and a deadline for which every purchase fails. In the pulse lab the checker also matches the input binding and SHA-256 digests of the purchase, native transcript and monitors. Those monitor hashes establish file identity.

The present-wire implementation is separately checked using Icarus and a Yosys one-step miter with arbitrary binary register values. These tools, VCD decoding and place-and-route are outside the proof kernels. No physical FPGA was used.

## Independent comparisons

[What makes a price expensive to prove?](prices.md) compares two action orders, greedy buying and a direct weighted MaxSAT formulation on seven interval problems. For 24 overlapping pair offers, reordering cut the price table from 10,068 to 275 labels. A dense 24-group instance still hit the work limit.

[Run the purchase oracle](oracle.py) with `python3 -B benchmarks/pipeline/oracle.py --native --compare`. The seed fixes 900 small menus on one Yosys-imported shift register with an alias. The reference enumerates purchases and fixed lost lanes, simulates distinguishable prefixes, finds maximum cliques and tests a shift-and-replace construction. It agreed on 416 impossible cases and 600 price points across the remaining cases. A separate bit-parallel evaluator read 4,576 rows across 532 price matrices. [Linux replay](https://github.com/nazeeh111/WireWitness/actions/runs/51940648228) accepted all 532 in Rattle and rejected the same tables with every claimed minimum raised by one. The [record](oracle.json) includes a digest of the ordered trials. These are small-instance comparisons. The theorem supplies the extension to moving omissions.

## Prior work and scope

Hardware compilation of stream monitors and static memory bounds are established topics. [FPGA Stream-Monitoring of Real-time Properties](https://arxiv.org/abs/2003.12477) compiles RTLola specifications to synthesizable hardware. [Stream-based Online and Offline Monitoring under Measurement Noise](https://arxiv.org/abs/2608.13211) studies online memory and offline feasibility with uncertain measurements. WireWitness restricts the structural path to a free event with multiple named copies in the input circuit. It gives an information minimum over all permitted reporters for those copies, prices specific physical groups and reuses the pin order on a recording.

Deadline-constrained recovery also has a substantial literature, including [burst and isolated erasures](https://arxiv.org/abs/1208.0072) and [sliding-window channels](https://arxiv.org/abs/2405.06621). This problem uses existing uncoded copies and a per-event validity constraint. There is no encoder design or channel-rate claim.

The idea of forgetting completed portions of a combinatorial search has many precedents, including [frontier-based search](https://globals.ieice.org/en_transactions/fundamentals/10.1587/transfun.E100.A.1773/_p). The specific contribution here is the connection between delayed-tap coverage, a compact checkable price table, a streaming implementation and replay against a waveform. No priority claim is made for repetition, dynamic programming, shift-register lower bounds or frontier compression in isolation.
