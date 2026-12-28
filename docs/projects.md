# Bring your RTL

Start with one clock domain and one failure someone can describe precisely. A dropped request, an illegal state transition or a change while stalled all work. The property should describe the failure itself. It can mention internal signals the deployed observer is forbidden to read.

## First project

Run these commands from the repository root. The initializer copies the editable [mailbox module](../src/wirewitness/examples/mailbox.sv) and project to a new folder.

```sh
./ww init lab
./ww inspect lab/project.json
./ww build lab/project.json --delay 0 -o now
./ww build lab/project.json --delay 1 -o later
./ww verify lab/project.json later --delay 1
```

For your own design, put a UTF-8 JSON file beside the sources. This shortened mailbox project is ready to use with the same `mailbox.sv`.

```json
{
  "top": "mailbox",
  "sources": ["mailbox.sv"],
  "clock": "clk",
  "reset": {"signal": "rst", "active": 1},
  "start": "any",
  "event": "dropped",
  "history": 2,
  "delay": 0,
  "observed": ["put", "ack"],
  "candidates": [
    {"name": "Occupancy", "signals": ["full"], "cost": 1},
    {"name": "Reader", "signals": ["take"], "cost": 1},
    {"name": "Admission", "signals": ["space_now"], "cost": 4}
  ],
  "budget": 2
}
```

Change the top, clock and source list first. `ww inspect` only needs syntactically valid settings to inventory a retained signal. Replace `event` with `"0"` temporarily when exploring an unfamiliar module. Add real signals after inspection. `ww inspect PROJECT --actions` lists zero-based purchase options for a [guard](guards.md).

To read live pins continuously from reset, follow [the tracking guide](tracking.md). The `level` and `pulse` examples are also suitable for `ww track`. For a recorded run, [the reading guide](readings.md) explains the difference between an absolute capture cycle and a detector tap age.

For a continuous monitor with a memory budget, start with the [probe planner](allocation.md). Set `start` to `reachable`, declare a reset and use a current-sample event and live taps. Leave project history and delay at zero. Pass `--history` and `--delay` to `ww allocate`. A group price buys all of its signals for the full run. Remove per-age storage prices and age limits, which belong to the bounded planner.

## Time and domain

The clock has one rising edge per sample. Inputs and combinational signals are read immediately **before** that edge. A register still holds the result from the previous edge.

| Quantity | Meaning | Range |
| --- | --- | --- |
| `history` or H | Number of earlier samples. The event is evaluated at sample H. | 0–64 |
| `delay` or D | Extra samples the observer can wait after the event. | 0–64 |
| Window | Samples numbered 0 through H + D, inclusive. | 1–129 samples |
| Tap age | Distance back from the decision edge. `put@1` means the previous `put` at that edge. | 0–H + D |

Both integers default to zero. `past(x)` in the event refers to the sample before the **target**. The monitor reads that sample at age D + 1. A delay does not move the failure forward.

- `"start": "any"` is the default. All entry flip-flop values are free. Declared reset stays inactive, continuously for asynchronous resets. The alarm applies on every complete window. A collision can use a state the real design never reaches.
- `"start": "reset"` models one active reset edge just before sample zero. The reset must be declared. Inputs at that edge are free and reset stays inactive throughout the retained window. Only the **first complete window** after that reset is valid. State the reset does not clear can remain unknown. Simulation can expose this.
- `"start": "reachable"` permits any finite legal prefix after a declared reset edge. The alarm works on every complete window under this contract. The entire register vector must fit the current limits of 64 bits and 128 reachable states. Read [the reachability argument](reachability.md) before interpreting a rolling capture.
- `assume` is an array of single-cycle predicates, each enforced at every retained sample. Temporal references that need a negative time are rejected. For example, `["!sleep || !request"]` rules out a request during sleep. Changing these assumptions can make an impossible detector appear feasible. They are environment obligations, not extra input pins.
- `prefer` is an optional object mapping a one-bit input to a string such as `"01?11"`. The first character is sample zero and `?` leaves a position free. These preferences help select understandable examples. They never exclude a legal run.

If no legal window exists the build fails. A constant event is reported explicitly. Treat that as a reason to examine the window and assumptions before using the result.

## Failure expressions

The grammar is smaller than SystemVerilog. An expression must produce one bit. Group with parentheses and use sized literals for vectors. The reader rejects implicit widening.

| Syntax | Example | Meaning |
| --- | --- | --- |
| Signals | `channel[0].bad`, `state[3]` | A retained net or a bit with the original HDL index |
| Constants | `0`, `1`, `8'h80`, `4'd3`, `3'b101` | Unsized zero and one, or unsigned binary, decimal or hex |
| Unary | `!valid`, `~bus` | Logical or bitwise negation |
| Comparisons | `state == 3'd5`, `a != b` | Equal-width operands |
| Bitwise | `a & b`, `a ^ b`, `a \| b` | Equal-width vectors |
| Logical | `valid && !ready`, `a \|\| b` | Nonzero truth of each operand |
| Reductions | `any(bus)`, `all(mask)` | Any bit or all bits high |
| History | `past(valid)`, `past(word, 3)` | Prior value, distance 1–64 |
| Qualification | `held(valid && !error, 64)` | The one-bit test is true at each of 64 samples, including the current one |
| Transitions | `rose(start)`, `fell(ready)` | Scalar edge relative to the previous sample |
| Stability | `changed(word)`, `stable(word)` | Whole-word comparison with the previous sample |

Binary precedence from tightest to loosest is equality, bitwise AND, XOR, bitwise OR, logical AND and logical OR. For a data-dependent computation outside the grammar, express it as a named wire in your RTL and check it with `inspect`.

`held(test, N)` accepts 1 through 65 samples. Allow at least N−1 clocks of history plus the lookback inside `test`. For example, `past(held(ready, 3))` checks ages 1, 2 and 3. After temporal expansion a property may contain at most 16,384 expression nodes. For repeated windows, [compare the direct shift bank with a minimum-width encoding](window-memory.md).

The [stream project](../src/wirewitness/examples/stream.json) uses `past(stalled) && (!valid || changed(word))`. It catches a producer retracting valid or changing data after the receiver applied backpressure.

For `reachable`, constraints also apply to every ordinary edge before the retained window, starting with the first after reset. All three entry models leave the reset edge's inputs unrestricted.

For one or more simultaneous event bits, [`ww encode`](channels.md) gives `observed` to the receiver. `--send` specifies pins that only the sender can use when forming the code. Use zero history and delay. This mode minimizes crossing width independently of the purchase menu.

## Test a generated trigger

For a new experiment on supported single-clock RTL with a declared reset, set `history` and `delay` to zero and `start` to `"any"` or `"reachable"`. Use `./ww trial project.json --family boolean -o trial`. The event must be computable by an exact combinational monitor on the implemented pins. Each command after the initial reset must satisfy the assumptions.

To test an existing connector, list its positions in `observed`, omit the purchase menu and pass `--keep-pins`. Distinct top-level ports can carry equal values in a bypass mode. Repeating the same physical position still fails. Alternatively, `--from-build DIR` checks a compatible detector from a previous build. A drive is conditional on the chosen connector, command access and the stated reliability assumptions.

[Specify the family and direct-read allowance](drive.md#bring-a-trigger) · [See a parameterized width converter](../integration/width_trial/project.json) · [Replay the proof](trial-proof.md)

## Repeated samples in a pipeline

For a Boolean event that the design already shifts through registers, try [`allocate --pipeline`](pipeline.md). Name each observed or candidate bit at its RTL source. The compiler determines its age. A group can expose several taps and a tap can belong to several groups. If a reading can disappear, `--erasures E` prices redundant copies of each event. This model needs trustworthy flags and a single clock. Stalls and unsampled clears can invalidate the age relationship. [JPEG and CORDIC recordings](../integration/transport/results.md) show the effect of flush and stall controls.

## Prices and storage

`observed` lists free existing channels. Each is available at every sample in the window. An offered action is a named group of signals, offered together for a positive cost. You choose the accounting unit. Examples include available debug wires, reserved bus bits, or an engineering estimate of routing pressure. Cost is additive across chosen options. A budget is a reporting threshold for `build` and a hard upper bound on explicit choices for `guard`.

A group may specify `max_age` and `storage`. With a nonzero storage price the compiler offers one choice for each possible depth from zero through the cap. Buying depth `k` provides **all** bits at ages 0 through `k`. The price is `cost + storage × bit_count × k`. With zero storage price the deepest permitted option subsumes the others. Taps from different groups may overlap. The monitor shares history of the same bit and drops unused inputs.

For a four-bit payload costing four units plus one per stored bit, the options at depths 0, 1 and 2 cost 4, 8 and 12. A separate `moved` flag can be less expensive. The [compiler](architecture.md) proves the minimum **stated purchase price**. It heuristically optimizes circuit size among implementations it finds. Use `--synth` or `--route` to obtain design-specific estimates.

## Probe pricing correction in 0.3.0

**Check earlier `ww track` projects that list both a bus and a bit of that bus in the same observation list or purchase.** Affected inputs can produce a wrong minimum price and a monitor that reads an unpurchased signal. This also affects pre-release delay plans built with the old menu code.

The [regression](../tests/test_probe_pricing.py) models a two-bit `flags` bus tied to zero. The event is an independent `write` input costing 7. Observing both `flags` and `flags[1]` lists the second bit twice. The previous host added the bit masks 1, 2 and 2 and got 5. Bit 2 of that number selects `write`, which should have stayed unavailable. The resulting monitor really could detect the event, so its native circuit evidence and EDA checks passed on the wrong menu.

We reproduced cost 0 on `v0.1.0`, `v0.1.1` and `v0.2.0`. A second example on `v0.2.0` put the duplicate inside a group costing 1 and obtained a false minimum of 1. Both projects cost 7 after removing the duplicate. Distinct bits tied to identical constants and legitimate overlaps across different purchases remain supported.

1. Keep your old evidence. Use the current `ww track PROJECT --replay OLD_DIR`. The corrected reader rejects the repeated bit even on replay or model reuse.
2. If you see `duplicates a probe bit in the same bundle`, remove the redundant scalar spelling. If the group was meant to buy only one bit, remove the full vector instead.
3. Compile into a fresh directory. Recheck the selected groups, prices and hardware pin map before using the generated wiring.

The new host takes a set union, checks each resulting mask against the expanded signal names and checks every installed monitor pin against its purchases. These translation checks complement the Rattle proofs. The names and prices an engineer meant to specify still have to be reviewed.

## Source requirements

- Use ordered, self-contained `.v`, `.sv`, `.vh` or `.svh` files inside the project. Relative paths only. Provide preprocessed sources for include-heavy designs. The importer rejects common external file operations. Compile only trusted RTL.
- `parameters` maps simple top-level names to nonnegative integers up to 2,147,483,647. For example, `{"DATA_WIDTH": 32}`. Values are applied during elaboration.
- Use simple identifiers for top and ports. Reserve the `ww_` prefix. The clock and optional reset are distinct scalar input ports.
- Copy the exact retained name from `ww inspect`. Each dot-separated identifier may have one nonnegative decimal index. In `channel[0].data[3]`, the first index picks the generate scope and the second selects HDL bit 3. Quote names with brackets in shell commands. For escaped identifiers, slices or multiple indices on one identifier, expose a simple named alias in your RTL.
- The supported subset lowers to Boolean combinational cells and positive-edge, single-clock registers. An asynchronous reset must match the declared line and polarity. Mixed or gated clocks, latches, unresolved black boxes, inouts and unsupported cells stop import. Memories are mapped to logic and can grow quickly.
- The ordinary reader rejects X or Z values reaching the selected cone **after lowering**. See [how the importer preserves unknowns](#unknowns-during-rtl-import). An unreachable branch behind a repeated mux selector can be removed. For `ww encode` with arbitrary entry, [additional native checks](../theory/rails/README.md) can exclude X dependence on one sample. This is two-state reasoning on the lowered circuit. Four-state simulation, unknown power-up behavior and actual reset sequencing require separate review.
- Project files have unique keys. The portable form is a JSON object with `"format": "wirewitness.project/1"`, the same project under `config` and all source strings under `sources` keyed by filename. A portable project can contain proprietary RTL.

### Unknowns during RTL import

Consider an uninitialized mux selector.

```verilog
wire select_bit = 1'bx;
assign observed = select_bit ? d : s;
```

When `d` and `s` differ, either Boolean completion of the selector is possible. If a synthesizer chooses the `s` arm early, a checker can give a perfectly valid proof for the wrong observation. This occurred with the pinned Yosys even with `opt -keepdc`.

[The importer](../src/wirewitness/rtl.py) inspects the process-lowered design before expression optimization. During lowering it protects X literals on wires and non-memory cell connections with temporary symbolic drivers. It converts those drivers back to X before constructing the Boolean model. A potentially out-of-range indexed vector read gets an explicit invalid branch. If a part-select crosses the end of the vector, the **whole selection** is conservatively unknown. This can reject a use of an otherwise valid bit. Division and remainder cells must have a literal one somewhere in the divisor, independent of assumptions. Dynamic exponentiation and user-supplied formal value generators are unsupported.

[Regression tests](../tests/test_import.py) compare both an exposed and a partially masked selector to Icarus and check range boundaries, negative offsets, shifts and division. These tests cover specific examples. The Verilog front end, elaboration, generation of muxes, memory mapping and optimizations remain trusted. Keep memory accesses within their declared range. Do not rely on X-sensitive control flow, tri-state logic, unspecified RAM collisions or simulation-only initialization. A Boolean completion model can disagree with four-state simulation even when every completion gives the same result, as with `x ^ x` for a single shared unknown.

A changed netlist fingerprint invalidates replay. Regenerate from the original project before relying on an earlier result. A successful replay under an older compiler reproduces that version’s interpretation, including any early simplification. The [FIFO](../integration/stream_fifo/) and [AXI](../integration/channel/) examples have been regenerated. Their native transcripts and generated hardware are unchanged.

## Diagnosing a failure

For an entire contiguous VCD, [`ww scan`](scan.md) asks about the current event on every clock and identifies the earliest sample that resolved each answer. Use `ww diagnose` for a single bounded window with a fixed target, history and delay.

The [WBScope walkthrough](../integration/wbscope/README.md) includes a real simulated capture. For your own VCD, specify an absolute clock path and a scope for the current channels.

```sh
./ww diagnose lab/project.json simulation.vcd --scope bench.dut --clock bench.clk \
  --delay 1 --skip 5 -o diagnosis
```

`--probe put=bench.command --probe ack=bench.answer` replaces the observed list with explicit bindings. `--reset-net bench.rst` checks reset at measured edges. For a design with asynchronous reset the reader also rejects active or unknown reset pulses inside the selected window. Without this argument the project’s reset conditions are assumptions. Only the selected input channels are evidence. An alarm or hidden internal state present elsewhere in the file is ignored.

If a VCD declaration named `data[2]` and bit 2 of `data` have different identifiers, requesting `data[2]` is ambiguous. Map the whole vector or choose a unique VCD alias. Repeated declarations of the same stored bit are allowed. A VCD bit may not supply two electrically distinct DUT wires. Selected named events are rejected even if the same identifier also has a wire alias. WireWitness exports a complete vector once when a trace includes both a bus and a selected bit. Older evidence bundles with redundant bit declarations still replay if their generated files match exactly. When using such a VCD as a new capture, select the whole bus or regenerate the trace.

The reader uses the values before all updates sharing a rising-edge timestamp. X and Z data bits are wildcards. Unknown clocks, dump gaps and conflicting clock values at one timestamp cause an error. One contiguous window is analyzed. Reports contain example completions, possibly with arbitrary choices for unknowns. The evidence for an inconsistent capture may identify misaligned samples, a bad mapping or a violated design assumption.

## Resource controls

Use `--timeout` in seconds per analysis or external check. `--calls` limits SAT queries during an exact build and `--fuel` limits native tree search per obligation. The default build has 8,000 calls and 100,000 search nodes per problem. There are caps of 256 candidate groups, 512 purchase options, 32,768 distinct bit samples, and 512 free boundary bits per native search. A smaller cone or shorter window can be much more useful than a higher time limit.

The studio accepts up to 2 MiB per JSON request including sources. The CLI reads VCD inputs up to 32 MiB. Bundle verification caps individual artifacts at 128 MiB and total artifact data at 256 MiB.
