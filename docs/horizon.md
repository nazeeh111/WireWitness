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

A report at delay D must classify the event from exactly D active clocks ago. Number post-reset samples 0, 1, … and sample settled binary values **immediately before** each rising edge, including idle edges. By default, at sample t + D the decoder has the entire observed prefix through that sample. There is no oracle that tells it a fault occurred or identifies one capture to explain.

Hold reset across a rising edge before starting and on every restart. Do not assert and release an asynchronous DUT reset between sampled edges. A reset cancels outstanding reports and clears sticky state. There is no report for the last D targets of a run cut short by reset or by the end of legal operation. The result covers every legal finite prefix long enough for the decision. A dead end can still supply the last required sample. If the assumptions bound the length of every execution, `last_possible_sample` limits the published intervals. No price is displayed for a deadline that can never occur.

- **Hidden** means even the entire menu permits two legal runs that disagree on the target. A closed loop after the target can rule out every finite delay.
- **Free** means the existing wires suffice. It says nothing about the registers or LUTs needed to interpret them.
- **Inconclusive** includes unsupported designs, timeouts and proof limits. No evidence bundle is issued from an unfinished check.

## Decide how much of the past is available

A trace buffer that began recording long after reset may have missed the one request that changed a flag. A continuously running monitor can remember it. A fixed window can use only what still fits in that window.

| Option | Readings available for a target t | Guarantee |
| --- | --- | --- |
| `--lookback reset` (default) | Sample 0 through t + D | Every t starting at 0 with a complete report |
| `--lookback 0` | t through t + D | No earlier samples or time since reset |
| `--lookback H` | t − H through t + D | Every t ≥ H with a complete window |
| `--lookback finite` | Same, with H chosen separately at each price and deadline | Minimize cost first, then H **over all plans at that cost** |

In a fixed window, both starting states may be reached independently, after different numbers of clocks. The decoder must work without the prefixes. One probe is read once per clock. A window spans **H + 1 + D samples**. Shortening H reduces the time before a target qualifies. It may still take D clocks to report it. A window monitor warms up for H + D active samples. At that point its first decision is about sample H. Only complete, legal windows carry a guarantee. In particular, allowing a larger H can remove early targets from the workload.

Try the one-tap example. The debugger can see `pending` between two pipeline stages. It needs to compare the current request to the current response.

```sh
./ww init alignment --example alignment
./ww horizon alignment/project.json --lookback 0 -o no-past
./ww horizon alignment/project.json --from-horizon no-past --lookback finite --implement 1 --synth -o both-sides
./ww horizon alignment/project.json --replay both-sides
```

No future delay can recover a missing past response. No amount of past history can reveal a fresh request immediately. Together, **one earlier and one later reading suffice**. `pending[t−1]` gives the response and `pending[t+1]` gives the request. XOR those two bits. The middle reading can be ignored. This takes one live pin, two stored data bits and two clocks of warm-up. The compiler certifies both the need for one earlier sample and the minimum number of shift-register bits on this plan. Those are different objectives.

### Try three views of the same OpenTitan filter

Choose **OpenTitan · input filter** in the [explorer](https://nazeeh111.github.io/WireWitness/horizon.html). At the first deadline, change the history mode. The design stores a new bit after four equal inputs. Bypass can hide that update from the visible output.

| History mode | Immediate decision | With one clock of delay |
| --- | --- | --- |
| From reset | 4 for the raw input, plus continuous state | 2 for the stored bit |
| Best fixed window | 6 for the raw input and stored bit, with three earlier readings | 2 for the stored bit, no earlier readings |
| Target onward | Hidden even with both probes | 2 for the stored bit |

Select **Why is this history necessary?** to see a pair with two earlier readings that defeats the full menu. In the one-clock implementation, consecutive values of the stored bit reveal a rise. A sampled reset between the two readings cancels the answer. The event still occurred. If you must capture the very last update, choose a design that reports it before reset.

Prices count the whole additional probe groups. The minimum shift-register implementation is conditional on the selected bus, depth and delay. WireWitness does not minimize FPGA area across tied plans. In the fixed-window modes hardware export automatically uses direct decoding. `valid` signals warm-up only, including if a trace violates assumptions.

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

### Already recording an entire data bus?

Use `--independent` on a new `ww horizon` or `ww scan` analysis. WireWitness can keep a different input word on **every clock** while sharing a single transition among all its payload values. A [71-bit AXI-Lite example](../integration/axil_write/payload.md) retains the real bus words in both explanations. A saved horizon carries its projection into `scan --from-horizon`. Replays use the saved representation.

On a fresh horizon or scan the compiler also selects this representation automatically when the table is certain to exceed the move cap. Each reachable state outside the reset image needs an incoming move, and any nonempty table needs at least one. Multiply that lower bound by two for every independent bit. This test is sufficient, so a smaller bound can still leave an oversized model. Use `--independent` to request the reduction even then. `ww track` still requires an explicit table.

A bit qualifies only when its tap is a unique, direct primary input outside the support of the event, assumptions, retained observations and control updates. Each retained move must still be possible for **every joint choice** of the dropped inputs. The checker verifies these obligations and tap identities. A bus whose bits must agree, for example, cannot be discarded by looking at each bit separately. Bits in a paid group keep their original group price. The [verification guide](verification.md#independent-payloads) gives the exact premises.

For a sliding window, add `--min-data` to `--implement D` to [minimize the detector’s stored data](window-memory.md). This selects a compact window implementation. The probe price, delay and validity contract stay fixed. The data bit count excludes startup and sticky. A minimum for the complete binary response may exceed what the legal RTL streams require.

To bound the memory of competing reporters on legal streams, try [`--legal-data`](window-memory.md#what-if-the-rtl-forbids-some-readings). A four-clock reporter on the AXI-Lite example needs six states, even when offered all 78 menu bits.

### Can a long reporting delay fit in a small monitor?

For a repeating event that resolves one sample later, try [pulse blocks](pulse.md). WireWitness searches the selected bus for a candidate and confirmation, then checks a spacing bound and a matching family of actual executions. This can cover a long delay without building a machine with one row per possible history. `--pulse-block 3` permits independent blocks of one, two or three samples. Use `--pulse-block 1` as a shift-register comparison.

If an embedded RAM is available, try [`--delay-ram`](ram.md) on delays of 3 to 128 clocks. The event must be recoverable from two consecutive bus readings on the selected plan. This option can work without any minimum spacing between events. [Compare two first readings from the SERV CPU](https://nazeeh111.github.io/WireWitness/horizon.html#handoff). A shared next reading with different answers proves that the first readings cannot share a code. A dash marks an unreachable pair. The hardware size refers to the exported deadline, even if the price slider points elsewhere.

## Reuse evidence

- `--from-track DIR` reuses the reset and one-step transition records in a tracking result. Native replay checks the corresponding trees on the current project.
- `--from-horizon DIR` reuses the transition proofs and the price curve. With no explicit `--lookback` the prior contract carries over. Changing the history mode retains the plant and rechecks its transition proofs, then runs a fresh price search. With the same contract it can build hardware at another delay without repeating the price search. Selecting a new compact decoder still requires discovery.
- `ww scan ... --from-horizon DIR` uses the same transition model to interpret a capture. The VCD may have missing readings. A global fixed-delay guarantee assumes the selected readings are all present. A particular event may resolve sooner or stay unknown on a partial capture.
- `--replay DIR` checks the saved frontier and exact exported implementation from the bound sources. No Z3 search, shortest-path search or price optimization runs. Deterministic translation and independent hardware checks still run. Use `--no-eda` to skip external hardware checks. Rattle replay is mandatory.

The [packed-bus example](../integration/dispatch/README.md) compiles an observer and passes its actual VCD vector to `ww scan --tap-bus`. One unknown receipt changes just one decision.

The bundle contains the original evidence in `horizon.json`, readable results in `report.json` and `report.html`, and the native proof inputs in `closed.ww`. In reset mode a pair's VCD starts with post-reset sample zero. In a sliding window sample zero is the start of the aligned witness. Each `entry_path` lists state indices from an admissible reset image to its first state. A high `past_loop_end` identifies a return to that state before taking the marked step or an earlier step. `target` marks the opposing event and `loop_start` marks the first step of a repeatable suffix. For more than eight pairs open `pairs.zip`. Look in `report.json` for the reset witnesses, control bit order and packed input names. Treat the bundle like source code when sharing. It can include signal names, counterexamples and a generated version of your design.

## Why two endpoint proofs cover infinitely many delays

Consider a particular purchase. Run two copies of the finite control graph from possibly different states in the same reset image, keeping only moves with equal purchased and existing observations. An edge with unequal event bits marks a target that cannot yet be classified. Its successor pair can still be extended by as many future samples as the two copies can match. The later event bits need not agree.

**Upper bound at the first delay.** Keep a pre-target relation containing all reset pairs and closed under every matched move. Every marked successor must have a positive rank at most D. Each matched continuation from a positive rank must stay positive and strictly decrease. D more matches are impossible. This proves that every legal prefix with D future samples fixes the event at its target. Any later deadline can use the same decision by ignoring extra readings. A zero-delay direct observation may instead certify that every group of equally observed moves agrees on the event.

Discovery computes the longest continuation by removing sinks. Give a sink rank 1 and a predecessor one plus its largest successor rank. If a marked successor survives, following another survivor eventually produces a cycle. Otherwise the largest marked rank is the least sufficient delay. With no disagreements the answer is zero. Replay checks the submitted local conditions. It does not rerun sink removal.

**Lower bound at the last delay.** A pair of reset histories agrees on every free reading but has opposite events at sample t. For each additional probe group j let s(j) be the first sample where that group differs. To decide with delay d one must buy a group satisfying s(j) ≤ t + d. This one necessary condition changes only when a new group first separates the histories or the witness runs out. A repeatable post-target loop makes the condition permanent. All differences on a loop appear within one lap.

The solver chooses a cheapest set hitting the active conditions, adds a new pair if that choice fails, and jumps to the next breakpoint where the relaxed price could fall. It retains the cuts across deadlines. A band needs only the lower bound from its **last** delay, since earlier prefixes offer fewer ways to separate the same runs. An unbounded band uses repeatable witnesses alone. These arguments apply to a fixed, nonadaptive menu. A price is not a count of readings to request from a particular previously recorded waveform.

**Independent checking.** Rattle checks the realized transitions and coverage, then a NAND question encoding the sorted projection classes and local rank conditions. For the lower bound it executes the original reset and step logic with explicit target, continuation and loop markers. A loop must restore each execution’s live state. A joint debit check certifies the price when the integer charges fit. Otherwise each pair is checked separately and a Boolean query excludes all cheaper purchases. An interval marked hidden needs an all-menu collision. [AnTT proofs](verification.md#fixed-delay-observation) develop the general rank and monitor results and distinguish them from the obligations generated for any one project.

## How a fixed window earns both optima

For any proposed purchase form all pairs of individually reachable states. Draw an arrow for each pair of steps that agrees on the readings. Color an arrow red when its two event values differ. There is an ambiguity exactly when a red arrow has both H incoming matched steps and D outgoing matched steps. The two walks can be chosen independently because they meet at that same arrow.

The upper certificate splits the state pairs into a forward region and its complement. Inside, use closure and the future ranks above. Outside, use positive labels at most H that strictly decrease along **backwards** steps. No length-H matching history can finish outside the region. At H = 0 every pair must be inside. Replay checks the partition, both directions, and all matching transitions, including edges on which the event agrees.

A lower witness can have a repeatable **leading** segment as well as a trailing loop. Both components of the pair must return to the same respective states. Repeating a leading segment supplies arbitrarily much history. A loop after the target supplies arbitrarily much delay. A single witness with both loops and no separating taps rules out every finite window.

At each deadline the search uses the same pairs twice.

1. Exclude cheaper plans even with arbitrary finite history. Only witnesses with a repeatable past can serve that purpose on an indefinitely running design.
2. If the winning H is positive, exclude every plan at **this price or less** with H − 1 previous samples. Drop earlier differences, clip the future to the end of the interval, and charge only the probes that still separate the runs. These cuts may differ from the price cuts. An upper certificate at the first deadline and both lower certificates at the last one cover the whole interval.

One exception is essential. If the longest legal run has M samples, then D ≥ M has no eligible target. At smaller D the longest eligible history is M − 1 − D. Any plan that works at a shorter H still works there by ignoring the extra past, so this one cell gives the best price for that deadline. A longer delay can remove useful history and **raise the price**. Each deadline is certified separately. See the [two-step regression](../tests/test_history.py) and [duration proof](../theory/terminal/Lib.antt).

In `report.json`, `minimum_history` gives the optimized H. A `shorter` record gives the failure or price bound one sample earlier. For an explicitly requested H, `sufficient_history` gives an upper bound for the selected plan. It need not be minimal. `last_eligible_delay` accounts for the specified history, while `last_possible_sample` describes the entire design. Both use zero-based indexing and null for no finite limit.

## Inspect a concrete proof

[Follow the AXI price proof](verification.md#a-price-proof-on-the-actual-axi-download) from the two rank tables and a repeating pair through the generated `monitor.sv`. The independent reader targets that specific module template. The general libraries do not assume that any emitted RTL implements the supplied table.

## Practical limits

The controller must fit the [tracking model](tracking.md). The implementation limits include 64 live state bits, 128 projected states, 4,096 moves, 128 signal bits, 512 learned obstructions and 400,000 matched move pairs per product. Native marked-history evidence has separate vector, port and gate budgets. The default hardware supports delays through 512 when the live layers, transition terms and test vectors fit. The direct-window optimization handles through 64 clocks and at most 512 pin-depth choices. If hardware generation hits a resource limit, save the price curve first without `--implement`. These are engineering limits. No claim follows from exhausting one.
