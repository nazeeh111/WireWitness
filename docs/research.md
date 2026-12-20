# What makes an observation sufficient?

Suppose a scope records a write request and an acknowledgement. Can an engineer tell whether the write was dropped? Recovering almost every register could still leave the answer uncertain. One well-timed bit could settle it.

WireWitness combines established methods from logic synthesis, diagnosis and runtime verification. Its focus is a **replayable answer to a specific RTL question**. The same sampled circuit model drives probe selection, witness generation, detector synthesis and interpretation of a capture. This page traces the closest precedents and shows where the evidence ends.

## A small result you can audit by hand

Take the [mailbox](../src/wirewitness/examples/mailbox.sv) with arbitrary entry state, no history and no delay. The event is `put && full && !take`. In both pairs below, `put = 1`, `ack = 0` and the data bits agree. The pairs come from the [recorded experiment](evidence/mailbox/report.json).

| Pair | Failure (`full`, `take`) | Clear (`full`, `take`) | Actions that distinguish these runs |
| --- | --- | --- | --- |
| 1 | (1, 0) | (0, 0) | Occupancy (1) or Admission (4) |
| 2 | (1, 0) | (1, 1) | Reader (1) or Admission (4) |

Every correct detector must separate both pairs. Charge one unit to each row. Occupancy and Reader each incur one unit. Admission incurs two against its price of four. No action incurs more than its price, so **every solution costs at least two**. Buying Occupancy and Reader meets the bound, and the expression above works for every legal input. The pairs alone establish only the lower bound.

The [native transcript](evidence/mailbox/closed.ww) contains two feasibility checks, both pairs, a joint detector and price proof and a separate check for disagreement between the detector and event. [Replay the six questions in AnTT](verification.md#concrete-antt-replay) or [inspect the generated monitor](evidence/mailbox/monitor.sv). If the decision can wait a clock, `ack[t+1] = put[t] && (!full[t] || take[t])` with reset inactive. The same event is now `put[t] && !ack[t+1]` and the original channels suffice.

## Where the algorithms come from

**Functional dependency.** Let each legal window be a row. The selected observations determine the event exactly when equal observation words imply equal event values. [Lee, Jiang, Huang and Mishchenko (ICCAD 2007)](https://scholars.lib.ntu.edu.tw/entities/publication/6eb17d06-87e1-47c7-93c2-5871f1d1a29b) check Boolean dependency using incremental SAT and extract a function by interpolation. WireWitness searches two copies of the unrolled circuit for a disagreement. Its [synthesizer](../src/wirewitness/synthesis.py) tries structural reuse, covers of either event polarity and affine functions over the observed bits. Exhausting those heuristics leaves the implementation question open.

**Delayed diagnosis.** [Rintanen and Grastien (IJCAI 2007)](https://ijcai.org/proceedings/2007/84) analyze pairs of executions with matching observations using SAT. [Bittner et al. (AAAI 2012, Definition 4 and Figure 3)](https://cdn.aaai.org/ojs/8225/8225-13-11752-1-2-20201228.pdf) explicitly consider delay, multiple diagnosis conditions and minimum-cost sensor configurations. Their twin plant shares input sequences. Here unobserved inputs may differ between copies. The bounded build workflow evaluates the event at one designated sample and the observer sees a finite window. An arbitrary-entry proof applies to every window satisfying the contract, including windows starting in unreachable states. A reset experiment covers only the first complete window. A finite delay sweep cannot rule out every longer delay.

**Minimum-cost selection.** For two opposing runs that agree on the existing probes, collect every offered action on which they differ. An exact plan must intersect each such set. The [search](../src/wirewitness/search.py) solves a weighted hitting set over the pairs found so far and seeks another pair that escapes the proposed plan. This is the counterexample refinement pattern in Bittner et al. The [December 2026 preprint by Zhang, Wang and Sheng](https://arxiv.org/abs/2612.24721v1) describes the same loop in [Appendix H.1, Algorithm 2](https://arxiv.org/pdf/2612.24721v1#page=68). Their main algorithm uses dynamic programming over boundary relations in a tree decomposition.

The bounded planner seeds the search with parallel bit perturbations on larger menus, shrinks conflicts and decomposes the remaining cover into independent components. The minimum refers to [additive prices on the offered actions](projects.md#prices-and-storage). Area, routing and critical-path delay can order the solutions differently.

## Observing continuously from reset

In the eight-entry SFIFO experiment, fill the queue in one run and leave it empty in another. Let both sit idle for as long as you like, then request a write with no read. The last several request samples agree. Only the full FIFO rejects the write. A monitor watching every read and write request from reset can keep the occupancy if it uses the FIFO’s acceptance rules at both endpoints. Nine counts suffice. Any two counts can be distinguished by writing until the larger one is full, then trying one more write.

This is **critical observability**. The question is whether the observations determine the current predicate at every legal sample. To express a transition event in the state-based formulation, label the successor with the event bit just produced. [Pola et al., Definitions 2.7–2.8](https://arxiv.org/pdf/1412.1784#page=5) give the observer construction over sets of possible states. [Masopust, Lemma 2](https://arxiv.org/pdf/1808.00261#page=2) gives the two-copy reachability test. WireWitness synchronizes on a probe word at **every** clock, including idle clocks. Hidden inputs may differ. Probe pricing uses the [critical-pair refinement of Bittner et al.](https://cdn.aaai.org/ojs/8225/8225-13-11752-1-2-20201228.pdf#page=4) for one minimum-price configuration.

Two uses of the paired graph make the distinction visible.

- **Entire history.** Start both runs at reset. Equal readings up to and including a conflicting event rule out every deterministic causal detector on those pins, regardless of memory.
- **Fixed suffix.** Start at any two independently reachable states. A cycle of matching readings followed by a path of matching readings to opposite event values defeats every fixed window. Only the suffix is available, with no timestamp or elapsed-cycle counter. Otherwise, the length of the longest conflicting suffix is the number of **previous** samples needed in addition to the current one. If there are no conflicts, the current sample suffices. This is a version of [definiteness](https://cris.huji.ac.il/en/publications/the-theory-of-definite-automata/) restricted to legal words. [Su](https://ijcai.org/proceedings/2016/0589.pdf) studies how windowing affects diagnosis.

Only legal runs constrain the Mealy machine. [MeMin](https://embedded.cs.uni-saarland.de/publications/iccad15.pdf) and [Renkin et al.](https://arxiv.org/abs/2206.10228) study exact minimization with potentially overlapping classes. A clique of pairwise distinguishable reachable states supplies a lower bound. [The three-level counter example](tracking.md#why-allow-overlapping-sets) demonstrates the need for overlapping sets and checks the answer against all 65,536 two-state tables. Matching it proves minimum state count **for these pins**. A gap leaves minimality open. [Logic cost is a separate objective](https://www.cs.columbia.edu/~rmf/optimist.pdf).

The practical contribution is the evidence connecting these questions on the same projected RTL model. Rattle checks move witnesses, coverage and the local induction obligations. For small tables the AnTT quotation can prove that the quoted monitor table is exact on all legal finite prefixes of the quoted plant. It can also exclude every fixed suffix using a cycle and conflicting exit, and embed the displayed clique into the memory of every exact Mealy observer. The quoted table, RTL translation and hardware export have [different trust boundaries](verification.md).

## What a partial observation can prove

**Four outcomes.** [Cimatti, Tian and Tonetta (RV 2019)](https://doi.org/10.1007/978-3-030-32079-9_10) use automata and assumptions to distinguish true, false, inconclusive and out-of-model observations. [Kallwies, Leucker and Sánchez](https://arxiv.org/abs/2207.05678) give a symbolic account of monitoring with uncertain readings. In WireWitness, each observed word has a set of compatible event values. It may contain one, both or neither. Empty means the evidence contradicts the model. A solver timeout supplies no such verdict.

**Constructive possibility.** The [guard](guards.md) compiles two predicates, one per event value. For each, a forward check covers all actual runs. An inverse check validates a circuit that fills in the hidden bits for *every* accepted word. These are Skolem functions for a factored Boolean relation, an approach studied by [John et al. (FMCAD 2015)](https://arxiv.org/abs/1508.05497). The recovered execution is one possible explanation. Other hidden values can be equally consistent.

**Evidence from a capture.** [Zhu et al. (HLDVT 2011)](https://www.georg.weissenbacher.science/papers/hldvt11.pdf) recover signals fixed across all solutions of a trace-constrained circuit, called the SAT backbone. A conclusive event is a fixed bit of this kind. [Diagnosis](../src/wirewitness/diagnosis.py) also tests which readings suffice to exclude the competing outcome. A deletion-minimal reason can be longer than the shortest reason. [Gamba, Bogaerts and Guns (IJCAI 2021)](https://arxiv.org/abs/2105.11763) discuss optimal explanations by implicit hitting sets.

## Acquiring extra evidence

The [complexity of static sensor selection](https://inl.elsevierpure.com/en/publications/np-completeness-of-sensor-selection-problems-arising-in-partially/) and [dynamic sensor activation for event diagnosis](https://www.sciencedirect.com/science/article/pii/S0005109810001615) are both established topics. [Cost-sensitive decision tree optimization](https://proceedings.mlr.press/v32/cicalese14.html) also predates this work. WireWitness's [read policy](readings.md) concerns a **fixed execution**, including earlier sample times. It can be used with a trace archive that supports selective reads. It cannot retroactively instrument an unrecorded run. The circuit oracle discovers only some compatible executions. Those executions can witness a minimax lower bound even without covering the entire model. A universal miter must still justify the final policy.

## Computing a shared observation

Suppose a distant trigger has pins Y, and the sender has pins X. A single message must let the receiver recover a vector of simultaneous event bits on every legal pair. This is a form of incompletely specified, multi-output functional decomposition. [Wan and Perkowski (Euro-DAC 1992)](https://web.cecs.pdx.edu/~mperkows/%3DPUBLICATIONS/PER/G1992/00246238.pdf#page=3) use graph coloring for that problem. [Lin, Jiang and Lee (ICCAD 2008)](https://alcom.ee.ntu.edu.tw/assets/publications/iccad08-ad.pdf#page=5) derive shared single-bit decompositions through SAT and interpolation. [Charpenay, Le Treust and Roumy (2024)](https://pmc.ncbi.nlm.nih.gov/articles/PMC11049120/) formulate zero-error computation with side information. A fixed-width interface for one sample counts wires, whereas asymptotic compression can exploit a probability distribution.

[WireWitness’s experiment](channels.md) extracts the legal relation from the observation contract. The host proposes a code, obtains a raw comparator, and supplies sampled arguments against narrower codes. A reset-reachable skid register needs a different message width than its arbitrary-entry version. A separate build takes a memory interface and [executes a program on the pinned processor](../integration/channel/README.md). The same rows drive the Rattle questions, [direct AnTT proof](evidence/channel/requests/antt.json), generated RTL and independent comparisons. The graph criterion itself is established prior work.

[Sawada, Suyama and Nagoya (ICCAD 1995)](https://www.cs.york.ac.uk/rts/docs/SIGDA-Compendium-1994-2004/papers/1995/iccad95/pdffiles/06a_2.pdf) already use support minimization in FPGA functional decomposition. Here a [second optimization](channels.md#what-the-extra-certificate-proves) can recolor an entire shared message while minimizing the union of its input pins. It records failed quotients as necessary support clauses. The [skid example](../integration/channel/CONTROL.md) has both a replayable obstruction and a direct inductive proof that every binary sender needs a pin the minimum raw subset omits.

## Where it fits in the FPGA workflow

| Engineering task | Relevant work | How to compare |
| --- | --- | --- |
| Choose which state or assertions to recover | [Farahmandi et al. (DATE 2017)](https://www.cise.ufl.edu/research/cad/Publications/date17.pdf) combine trace analysis and synthesized monitors. [Liu and Vemuri (ISQED 2019)](https://www.isqed.org/English/Archives/2019/Technical_Sessions/84.html) optimize assertion coverage using SAT restoration. | Measure coverage separately from whether a particular event is decidable for **every** legal window. |
| Compile a monitor | [RTLola on FPGAs](https://arxiv.org/abs/2003.12477) targets synthesizable VHDL from real-time stream specifications. | Hold the property, observable inputs and decision time fixed. Compare with a direct hand-written trigger as well. |
| Trigger and read a trace | [Signal Tap](https://docs.altera.com/r/docs/683819/25.3/quartus-prime-pro-edition-user-guide/state-based-triggering) supports state-based triggering. [WBScope](https://github.com/ZipCPU/wbscope) captures a circular buffer for Wishbone readback. | These tools acquire the data. The [WBScope experiment](../integration/wbscope/README.md) compares two trigger implementations in simulation. |
| Choose the next reading after seeing an answer | [Cicalese, Laber and Saettler (ICML 2014)](https://proceedings.mlr.press/v32/cicalese14.html) study adaptive tests with worst-case and expected costs. | A fixed probe set pays for every installed action. A decision tree pays along one path and needs access to further readings of the **same run**. A second run can have different hidden state. |

## What is independently checked?

Proof-producing equivalence checking through circuit simplifications has precedent in [Chatterjee et al. (DAC 2007)](https://people.eecs.berkeley.edu/~alanmi/publications/2007/dac07_res.pdf). [CakePB](https://gitlab.com/MIAOresearch/software/cakepb) provides a broader verified checker for pseudo-Boolean reasoning. WireWitness uses its own [Rattle procedures](../kernel/src/main.rt) and [AnTT specifications](../kernel/specs/Lib.antt) for Boolean split trees and integer charges. [Generic theorems](../theory/src/Lib.antt) give the observability argument. The [trusted boundary](verification.md) still includes RTL import, unrolling, question construction and correspondence to emitted hardware.

The [benchmark comparisons](../benchmarks/README.md) isolate different parts of this process. Subset enumeration can win on small menus. Local equalities can make a previously unclosed detector check tractable. Changing the cover optimizer while keeping the two-copy oracle fixed tests the optimizer, leaving common translation errors undetected. The papers and tools above establish context. Performance claims require matched experiments.

## Two experiments worth running next

- **Physical tradeoffs.** The [shared-channel study](channels.md) exposes a cost for computing predicates near the source. Compare routing the raw bus, sending a local code and moving the whole trigger. Constrain the locations, count local fan-in and vary the boundary between sender and receiver. A single-bit predicate may still have expensive fan-in.
- **Reusable sequential summaries.** Compare rebuilding a two-copy circuit at each delay with carrying forward which boundary state pairs can still agree. Use the same legal traces and tap ages in both methods. Measure table growth as well as runtime and ask when carrying finite control-state pairs forward is cheaper than re-unrolling the datapath for each delay.
