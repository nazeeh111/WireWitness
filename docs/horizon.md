# How much does one more clock buy?

An input handshake fails on a particular rising edge. The ready wire is expensive to route, but the design already publishes a status bit. Can that bit tell us **which** offers failed, including back-to-back failures?

[Explore the price curve and two aligned histories](https://nazeeh111.github.io/WireWitness/horizon.html) or run the example with the [local tools](install.md).

```sh
./ww init dispatch --example dispatch
./ww horizon dispatch/project.json -o plan
./ww horizon dispatch/project.json --from-horizon plan --implement 4 --compact --synth -o observer
./ww horizon dispatch/project.json --replay observer
```

Open `plan/report.html`. Move the slider from zero to four clocks. The two runs start at reset and disagree on a rejected offer at sample zero. The table prices live connections in units supplied by the project. Each row gives one minimum-price choice.

| Delay after the target | New connection | Price | How a legal run reveals the answer |
| --- | --- | ---: | --- |
| 0 | `ready` | 8 | Test `offer && !ready` now. |
| 1 | `sent` | 5 | Compare the previous offer to its receipt. |
| 2–3 | `toggle` | 2 | At delay two, a change in consecutive toggle readings identifies a rejection. At three, read that change one clock further back. |
| 4 or more | None | 0 | The status register publishes the same change two clocks after the toggle. |

A bundle containing both `ready` and `sent` also costs 8 and ties for first place at delay zero. The compiler returns a single plan per price. One opposed pair is enough to justify all three positive prices in this example. Over the first four samples the two runs agree on both existing wires. Extra readings first differ on `ready` at 0, `sent` at 1 and `toggle` at 2. The viewer extends the pair by one legal move on each side to show the status change. That extra sample is separate from the counterexample in `pair-1.vcd`.

## Define the experiment

Use a [project](projects.md) with `start: reachable`, a declared reset, `history` and `delay` zero, and a current-edge Boolean event. Only live probe groups with positive integer prices are supported here. The command chooses a fixed menu for each deadline. Groups may overlap. The same bought wires are read on every clock. The optional project budget identifies the first affordable delay and leaves the entire frontier visible.

A report at delay D must classify the event from exactly D active clocks ago. Number post-reset samples 0, 1, … and sample settled binary values **immediately before** each rising edge, including idle edges. At sample t + D the decoder has the entire observed prefix through that sample. There is no oracle that tells it a fault occurred or identifies one capture to explain.

Hold reset across a rising edge before starting and on every restart. Do not assert and release an asynchronous DUT reset between sampled edges. A reset cancels outstanding reports and clears sticky state. There is no report for the last D targets of a run cut short by reset or by the end of legal operation. The result covers every legal finite prefix long enough for the decision. A dead end can still supply the last required sample. If the assumptions bound the length of every execution, `last_possible_sample` limits the published intervals. No price is displayed for a deadline that can never occur.

- **Hidden** means even the entire menu permits two legal runs that disagree on the target. A closed loop after the target can rule out every finite delay.
- **Free** means the existing wires suffice. It says nothing about the registers or LUTs needed to interpret them.
- **Inconclusive** includes unsupported designs, timeouts and proof limits. No evidence bundle is issued from an unfinished check.

## Pick hardware for one deadline

```sh
./ww horizon dispatch/project.json --from-horizon plan --implement 4 --synth -o strict
./ww horizon dispatch/project.json --from-horizon plan --implement 4 --compact --synth -o compact
```

Both observers expose `clk`, active-high `clear`, `probe`, `valid`, `alarm` and `sticky`. An integration wrapper connects the declared reset polarity.

| Output | Meaning |
| --- | --- |
| `valid` | At least D earlier active samples exist. The default observer additionally requires that the entire observed prefix be possible. |
| `alarm` | When valid, the event was true D clocks earlier. Otherwise zero. |
| `sticky` | The stored OR of previously delivered alarms. A rising edge with a new alarm sets it. A rising edge with clear asserted resets it. |

**Default support tracker.** Keep all compatible controller states after each sample. Also keep states reached by histories with a positive event one clock ago, two clocks ago, through D clocks ago. A matching move from the oldest set can assert alarm because the rank proof rules out an opposite history. Unreachable and irrelevant members are trimmed. Members with equal future behavior can share an OR, and classes with equal input equations and reset values can share a register. Once every history is eliminated, `valid` stays low until reset. Only the chosen bus is checked for consistency.

**Compact legal-stream decoder.** Add `--compact` when the design and assumptions can be trusted. The compiler asks whether a suffix from the target through the reporting edge suffices, starting at any reachable control state. This preserves the first decision after reset. Within that suffix and the already selected set of wires, it minimizes delay cells used by independent bit shift registers, then the number of input bits. A pin stored through age a costs `1 + (bus_width + 1) * a` in this second optimization. This weighting makes even one saved history bit more important than any change in input count. It excludes the warm-up counter and sticky bit. It gives no global state-encoding or LUT optimum and does not compare other equally priced buses.

If an exact window exists, `valid` indicates warm-up and does not check the observed sequence. If a checked pair rules out the window, the compiler keeps the full support tracker. The FIFO demonstrates this fallback. A timeout or failed proof never authorizes a fallback verdict. Use `report.json` to inspect `compact.possible`, the physical pin order and the hardware choice.

On the dispatch example at delay four, the compact monitor reads `status` and delays it by one bit. It uses 7 LUT4s and 5 flip-flops against 30 LUT4s and 22 flip-flops for the default implementation. The two designs agree on legal runs. Their guarantees differ on impossible inputs. See the [full comparison](../benchmarks/horizon/README.md) for cases with no reduction and for the measurement conditions.

## Reuse evidence

- `--from-track DIR` reuses the reset and one-step transition records in a tracking result. Native replay checks the corresponding trees on the current project.
- `--from-horizon DIR` reuses the transition proofs and the price curve. It can build hardware at another delay without repeating the price search. Selecting a new compact decoder still requires discovery.
- `ww scan ... --from-horizon DIR` uses the same transition model to interpret a capture. The VCD may have missing readings. A global fixed-delay guarantee assumes the selected readings are all present. A particular event may resolve sooner or stay unknown on a partial capture.
- `--replay DIR` checks the saved frontier and exact exported implementation from the bound sources. No Z3 search, shortest-path search or price optimization runs. Deterministic translation and independent hardware checks still run. Use `--no-eda` to skip external hardware checks. Rattle replay is mandatory.

The [packed-bus example](../integration/dispatch/README.md) compiles an observer and passes its actual VCD vector to `ww scan --tap-bus`. One unknown receipt changes just one decision.

The bundle contains the original evidence in `horizon.json`, readable results in `report.json` and `report.html`, and the native proof inputs in `closed.ww`. A pair's VCD starts with post-reset sample zero. `target` marks the opposing event and `loop_start` marks the first step of a repeatable suffix. For more than eight pairs open `pairs.zip`. Look in `report.json` for the reset witnesses, control bit order and packed input names. Treat the bundle like source code when sharing. It can include signal names, counterexamples and a generated version of your design.

## Why two endpoint proofs cover infinitely many delays

Consider a particular purchase. Run two copies of the finite control graph from possibly different states in the same reset image, keeping only moves with equal purchased and existing observations. An edge with unequal event bits marks a target that cannot yet be classified. Its successor pair can still be extended by as many future samples as the two copies can match. The later event bits need not agree.

**Upper bound at the first delay.** Keep a pre-target relation containing all reset pairs and closed under every matched move. Every marked successor must have a positive rank at most D. Each matched continuation from a positive rank must stay positive and strictly decrease. D more matches are impossible. This proves that every legal prefix with D future samples fixes the event at its target. Any later deadline can use the same decision by ignoring extra readings. A zero-delay direct observation may instead certify that every group of equally observed moves agrees on the event.

Discovery computes the longest continuation by removing sinks. Give a sink rank 1 and a predecessor one plus its largest successor rank. If a marked successor survives, following another survivor eventually produces a cycle. Otherwise the largest marked rank is the least sufficient delay. With no disagreements the answer is zero. Replay checks the submitted local conditions. It does not rerun sink removal.

**Lower bound at the last delay.** A pair of reset histories agrees on every free reading but has opposite events at sample t. For each additional probe group j let s(j) be the first sample where that group differs. To decide with delay d one must buy a group satisfying s(j) ≤ t + d. This one necessary condition changes only when a new group first separates the histories or the witness runs out. A repeatable post-target loop makes the condition permanent. All differences on a loop appear within one lap.

The solver chooses a cheapest set hitting the active conditions, adds a new pair if that choice fails, and jumps to the next breakpoint where the relaxed price could fall. It retains the cuts across deadlines. A band needs only the lower bound from its **last** delay, since earlier prefixes offer fewer ways to separate the same runs. An unbounded band uses repeatable witnesses alone. These arguments apply to a fixed, nonadaptive menu. A price is not a count of readings to request from a particular previously recorded waveform.

**Independent checking.** Rattle checks the realized transitions and coverage, then a NAND question encoding the sorted projection classes and local rank conditions. For the lower bound it executes the original reset and step logic with explicit target, continuation and loop markers. A loop must restore each execution’s live state. A joint debit check certifies the price when the integer charges fit. Otherwise each pair is checked separately and a Boolean query excludes all cheaper purchases. An interval marked hidden needs an all-menu collision. [AnTT proofs](verification.md#fixed-delay-observation) develop the general rank and monitor results and distinguish them from the obligations generated for any one project.

## Inspect a concrete proof

[Follow the AXI price proof](verification.md#a-price-proof-on-the-actual-axi-download) from the two rank tables and a repeating pair through the generated `monitor.sv`. The independent reader targets that specific module template. The general libraries do not assume that any emitted RTL implements the supplied table.

## Practical limits

The controller must fit the [tracking model](tracking.md). The implementation limits include 64 live state bits, 128 projected states, 4,096 moves, 128 signal bits, 512 learned obstructions and 400,000 matched move pairs per product. Native marked-history evidence has separate vector, port and gate budgets. The default hardware supports delays through 512 when the live layers, transition terms and test vectors fit. The direct-window optimization handles through 64 clocks and at most 512 pin-depth choices. If hardware generation hits a resource limit, save the price curve first without `--implement`. These are engineering limits. No claim follows from exhausting one.
