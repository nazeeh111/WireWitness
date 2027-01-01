# How a failure becomes a trigger

The compiler asks whether the failure bit is a function of the samples a monitor can see. The post-capture tool asks which values that same bit can take after fixing readings from a file. Both questions use the same circuit, time axis and native checker.

```mermaid
flowchart TD
    A["RTL + experiment"] --> B["Yosys → clocked Boolean model"]
    B --> C["Legal windows and target event"]
    B --> R["Optional reset closure and prefix witnesses"]
    R --> C
    B --> S["Projected control transitions"]
    B --> T["Proved shift ages and legal binary drives"]
    T --> U["Timely copies across flagged losses"]
    U --> P1["Sparse price labels and reporter slots"]
    P1 --> J
    P1 --> L
    P1 -->|ordered age and presence buses| I
    S --> M1["Causal monitor and suffix witnesses"]
    S --> P["Equal-time prefixes and continuations"]
    P --> A1["Probe prices at each memory capacity"]
    A1 --> J
    A1 --> L
    A1 -->|selected pin order| I
    M1 --> J
    M1 --> L
    C --> D["Two runs with equal probes"]
    D -->|collision| E["Minimum-cost cover of known pairs"]
    E -->|test these probes| D
    D -->|no collision| F["Detector synthesis"]
    D -->|no separator| G["Indistinguishable traces"]
    C --> H["Possible / certain guard"]
    V["VCD readings"] --> I["Compatible runs and reasons"]
    C --> I
    F --> J["Regenerate NAND and cost questions"]
    G --> J
    H --> J
    I --> J
    I --> Q["Adaptive same-run queries"]
    Q --> J
    J --> K["Rattle discovery and replay"]
    K -->|closed.ww| B1["Confined replay on the exact bytes"]
    B1 -->|status 0| B2["Receipt with both executable hashes"]
    F --> L["SystemVerilog"]
    H --> L
    L --> M["Yosys SAT + Icarus replay"]
```

The diagram shows the paired Linux distribution. [Read the process guarantee](../replay/README.md) before using a receipt. A legacy kernel can still check older evidence. A [separate quotation](trial.md) checks the exact bytes of one exported monitor in a restricted grammar and proves what can be learned from its sticky bit.

A third question starts once the monitor exists. Does the available test access suffice to distinguish it from a wrong implementation? [The trial compiler](drive.md) keeps the detector's actual pins, closes their reachable control graph, and plans a drive with sampled resets. The same transition and proof infrastructure checks the drive and its cost. The alarm precedes the edge and the sticky reading follows the update.

## One circuit, two clocks to keep straight

In the [mailbox](../src/wirewitness/examples/mailbox.sv), a write fails if the slot is full and nobody takes its contents. The question concerns the sample at index H. The observer responds at H + D. For D = 1 the trigger needs the request from one sample ago and the current acknowledgement. It never uses the value that will be assigned by the current edge.

[RTL import](../src/wirewitness/rtl.py) elaborates trusted files, flattens the design and models supported cells as logic or state transitions. [Window construction](../src/wirewitness/window.py) shares common subexpressions and assigns each tap a wire and an age measured backwards from the response. At arbitrary entry, state bits are free. A reset experiment prepends one active edge. Read the [project contract](projects.md) before interpreting either mode as a claim about deployed hardware.

## Learn from each ambiguity

[Search](../src/wirewitness/search.py) first looks for a legal run of each class. An empty legal domain is an error. A single class needs a constant detector and an exclusion proof for the missing class.

For two classes, the solver seeks a failure and a clear run that match on every available sample. For example, if they differ only on actions 1 and 3, every exact plan must include 1 or 3. A pair with no differing option rules out the entire menu. For larger menus a bit-parallel pass tries changing one free input at a time to seed such pairs before asking the solver.

The weighted cover search discards redundant constraints, splits independent components, skips dominated choices and memoizes residual subproblems. A new pair excludes the plan just tested. A solver response alone cannot certify success. A completed exact plan needs both a lower bound and a working detector at that price. Price measures the declared menu. It can diverge sharply from routed area or timing.

## Find a small implementation

[Detector synthesis](../src/wirewitness/synthesis.py) exploits shared logic, parity and covers of just the reachable observation words. A detector can choose either answer on an impossible word. [Guard synthesis](guards.md) has a stronger obligation on these words. It must identify impossibility as well as ambiguity and provide a way to recover a hidden execution for each accepted outcome. Search and reduction can grow exponentially. Reaching a resource limit leaves the question open.

## Connect the detector and the price

[The direct path](verification.md#one-theorem-for-the-detector-and-its-price) uses one source circuit, a list of observation groups and a separate detector address space. Each input to that detector is a constant or a selected observation. The Rattle contract checks correctness and a matching price lower bound together.

The [split heuristic](../src/wirewitness/proposal.py) recomputes ternary values on each branch. Unresolved event, detector and legality outputs each send a fixed weight backward. A gate with one unresolved operand passes it the entire weight. Two unresolved operands split the weight. Votes accumulate at shared inputs. This can bypass whole subtrees behind a multiplexer. It can also take exponentially many splits when the signal to prove depends on many independent variables.

The heuristic spends at most 32,767 nodes and a width-scaled budget of eight million input, gate and tap positions. These are work estimates. A small problem can go directly to native discovery, and forced direct mode can try native discovery with the requested fuel after the heuristic finds no proposal. Larger automatic searches can choose a separate bound before submitting any proof. All proposed trees go through the native checker. Replay consumes only the recorded tree.

## Ask a smaller proof question

[Obligation construction](../src/wirewitness/obligations.py) reduces disagreement to a Boolean root. If an upstream cone is expensive, replace its boundary wires with independent variables, preserving shared occurrences. Every real execution induces a valuation there. A proof over that larger space is sufficient. A counterexample to the relaxation can be spurious.

[Local rewriting](../src/wirewitness/cuts.py) proposes equalities, then emits separate universal questions for each substitution. The [native checker](../kernel/src/main.rt) evaluates sets of possible bits on NAND gates and splits uncertain inputs until each branch has a definitely false root. A separate arithmetic checker handles weighted charges. See [theorems, assumptions and replay](verification.md) for the exact division of responsibility.

## Trade time and extra measurements

[Reachable windows](reachability.md) separate the possibly long execution before a capture from the finite history needed for the event. An inductive state table and concrete paths let the compiler rule out impossible starting states in both positive and negative answers. [Minimum-price alternatives](variants.md) can have very different area after synthesis. The compiler can report several without changing the price model.

For a particular capture, the missing data may exist elsewhere in the same run. [Adaptive readback](readings.md) first asks for the cheapest fixed set and then finds a policy whose next bit can depend on earlier answers. The adversary uses real compatible executions to rule out cheaper policies.

If the trigger table itself is unknown, [trial diagnosis](identify.md) reconstructs the possible tables from enabled readings. It can [search many follow-up drives at once](../src/wirewitness/trial_packed.py). [Local price inequalities](../src/wirewitness/trial_anchor.py) give a separately checked clock bound. The browser can display the score along the chosen drive, while replay checks each move in the controller graph.

## Recognize existing copies

For a free binary signal on an unconditional shift chain, the [line extractor](../src/wirewitness/pipeline.py) works directly on the graph of register updates. Each observation carries an age relative to the source. [Plan purchases](../src/wirewitness/erasures.py) over the ages that can arrive in time. A compact dynamic program retires a shared age as soon as no later purchase can use it. The [proof matrix](../src/wirewitness/coverage_matrix.py) checks lower bounds on the two moves out of each retained row.

[Export a reporter](../src/wirewitness/pipeline_rtl.py) with a data shift and a multiplexer per chosen age. Read the same pin order back from a [recorded bus](pipeline.md#diagnose-a-recording). This path can price a long delay independently of the size of its history alphabet. Conditional movement, arbitrary encodings and state-dependent events call for the general methods.

## Track every clock from reset

The [continuous path](tracking.md) projects away registers outside the transitive dependency cone. Instead of a window length it needs a finite transition table. Concrete realizations and universal coverage connect that table to the clocked model. An opposing pair from reset rules out causal observation. Starting at **independently** reachable states instead answers a different question about the length of a sufficient trace suffix. A repeatable pair of paths can refute every fixed suffix even when a small causal observer exists.

A state of the synthesized observer can represent several possible control states. Those sets may overlap. Discovery first tries merging compatible states of a powerset machine. Where that leaves a gap, a small SAT problem searches for sets closed under the same observations. A universal step check requires one output and one next memory code that work for the entire set on that symbol.

## Reuse the evidence

- [Hardware](hardware.md) includes the trigger, wrapper, pin map and simulation harnesses. The EDA checks are distinct from the native mathematical results.
- [Capture diagnosis](../src/wirewitness/diagnosis.py) intersects legal windows with known VCD bits. Both outcomes need two examples. A forced answer needs an example plus an exclusion. Dropping any reading from the reported reason must admit a counterexample. Other reasons can be smaller.
- [Bundle replay](../src/wirewitness/engine.py) imports the trusted project afresh and reconstructs questions from the proposed experiment. It can run without the search solver. A changed program, front end or render template can invalidate exact reproduction. Keep the producer revision with the evidence.

For a concrete example, follow the [Wishbone readback](../integration/wbscope/README.md) from captured samples to an explanation and a compiled trigger.
