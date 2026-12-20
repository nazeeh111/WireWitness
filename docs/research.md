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

The [native transcript](evidence/mailbox/closed.ww) contains two feasibility checks, both pairs, the price bound and a check for disagreement between the detector and event. [Replay the six questions in AnTT](verification.md#concrete-antt-replay) or [inspect the generated monitor](evidence/mailbox/monitor.sv). If the decision can wait a clock, `ack[t+1] = put[t] && (!full[t] || take[t])` with reset inactive. The same event is now `put[t] && !ack[t+1]` and the original channels suffice.

## Where the algorithms come from

**Functional dependency.** Let each legal window be a row. The selected observations determine the event exactly when equal observation words imply equal event values. [Lee, Jiang, Huang and Mishchenko (ICCAD 2007)](https://scholars.lib.ntu.edu.tw/entities/publication/6eb17d06-87e1-47c7-93c2-5871f1d1a29b) check Boolean dependency using incremental SAT and extract a function by interpolation. WireWitness searches two copies of the unrolled circuit for a disagreement. Its [synthesizer](../src/wirewitness/synthesis.py) tries structural reuse, covers of either event polarity and affine functions over the observed bits. Exhausting those heuristics leaves the implementation question open.

**Delayed diagnosis.** [Rintanen and Grastien (IJCAI 2007)](https://ijcai.org/proceedings/2007/84) analyze pairs of executions with matching observations using SAT. [Bittner et al. (AAAI 2012, Definition 4 and Figure 3)](https://cdn.aaai.org/ojs/8225/8225-13-11752-1-2-20201228.pdf) explicitly consider delay, multiple diagnosis conditions and minimum-cost sensor configurations. Their twin plant shares input sequences. Here unobserved inputs may differ between copies. The event is evaluated at one designated sample and the observer sees a finite window. An arbitrary-entry proof applies to every window satisfying the contract, including windows starting in unreachable states. A reset experiment covers only the first complete window. A finite delay sweep cannot rule out every longer delay.

**Minimum-cost selection.** For two opposing runs that agree on the existing probes, collect every offered action on which they differ. An exact plan must intersect each such set. The [search](../src/wirewitness/search.py) solves a weighted hitting set over the pairs found so far and seeks another pair that escapes the proposed plan. This is the counterexample refinement pattern in Bittner et al. The [December 2026 preprint by Zhang, Wang and Sheng](https://arxiv.org/abs/2612.24721v1) describes the same loop in [Appendix H.1, Algorithm 2](https://arxiv.org/pdf/2612.24721v1#page=68). Their main algorithm uses dynamic programming over boundary relations in a tree decomposition.

WireWitness seeds the search with parallel bit perturbations on larger menus, shrinks conflicts and decomposes the remaining cover into independent components. The minimum refers to [additive prices on the offered actions](projects.md#prices-and-storage). Area, routing and critical-path delay can order the solutions differently.

## What a partial observation can prove

**Four outcomes.** [Cimatti, Tian and Tonetta (RV 2019)](https://doi.org/10.1007/978-3-030-32079-9_10) use automata and assumptions to distinguish true, false, inconclusive and out-of-model observations. [Kallwies, Leucker and Sánchez](https://arxiv.org/abs/2207.05678) give a symbolic account of monitoring with uncertain readings. In WireWitness, each observed word has a set of compatible event values. It may contain one, both or neither. Empty means the evidence contradicts the model. A solver timeout supplies no such verdict.

**Constructive possibility.** The [guard](guards.md) compiles two predicates, one per event value. For each, a forward check covers all actual runs. An inverse check validates a circuit that fills in the hidden bits for *every* accepted word. These are Skolem functions for a factored Boolean relation, an approach studied by [John et al. (FMCAD 2015)](https://arxiv.org/abs/1508.05497). The recovered execution is one possible explanation. Other hidden values can be equally consistent.

**Evidence from a capture.** [Zhu et al. (HLDVT 2011)](https://www.georg.weissenbacher.science/papers/hldvt11.pdf) recover signals fixed across all solutions of a trace-constrained circuit, called the SAT backbone. A conclusive event is a fixed bit of this kind. [Diagnosis](../src/wirewitness/diagnosis.py) also tests which readings suffice to exclude the competing outcome. A deletion-minimal reason can be longer than the shortest reason. [Gamba, Bogaerts and Guns (IJCAI 2021)](https://arxiv.org/abs/2105.11763) discuss optimal explanations by implicit hitting sets.

## Acquiring extra evidence

The [complexity of static sensor selection](https://inl.elsevierpure.com/en/publications/np-completeness-of-sensor-selection-problems-arising-in-partially/) and [dynamic sensor activation for event diagnosis](https://www.sciencedirect.com/science/article/pii/S0005109810001615) are both established topics. [Cost-sensitive decision tree optimization](https://proceedings.mlr.press/v32/cicalese14.html) also predates this work. WireWitness's [read policy](readings.md) concerns a **fixed execution**, including earlier sample times. It can be used with a trace archive that supports selective reads. It cannot retroactively instrument an unrecorded run. The circuit oracle discovers only some compatible executions. Those executions can witness a minimax lower bound even without covering the entire model. A universal miter must still justify the final policy.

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

- **Derived observations.** On a bus with a local source and distant trigger, propose small predicates of nearby wires that separate many witnessed pairs. [Simulation-guided resubstitution](https://arxiv.org/abs/2007.02579) suggests a way to filter proposals before checking them. Include the cost of local logic, compare against sending the entire bus and computing the event at the source, and measure the integrated routes. A single-bit predicate may still have expensive fan-in.
- **Reusable sequential summaries.** Compare rebuilding a two-copy circuit at each delay with carrying forward which boundary state pairs can still agree. Use the same legal traces and tap ages in both methods. Measure table growth as well as runtime and ask whether a small inductive invariant can exclude the arbitrary-entry collisions that reset can never reach.
