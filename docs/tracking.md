# When the whole history matters

[Explore the FIFO](https://nazeeh111.github.io/WireWitness/memory.html) · [Open the standalone report](memory.html) · [Read the source](../integration/stream_fifo/sfifo.v) · [Inspect the evidence](evidence/stream_fifo/bundle)

Suppose a scope records a FIFO's read and write requests. On the final clock, the writer tries to send one more item. Did the FIFO reject it?

A queue that was already full can sit idle for a million clocks. An empty one can sit idle for just as long. Make exactly the same write request to both. Their recent request traces match, but only the first queue rejects the write. Extending the recording by any fixed number of samples cannot settle this in general.

A monitor that saw **every request since reset** can keep a count. The distinction matters for a logic analyzer with limited capture depth. Leave the counter running while the trace buffer wraps.

## Run the experiment

[Install the checker and EDA tools](install.md). The [project](../integration/stream_fifo/project.json) and the unmodified, public-domain [ZipCPU synchronous FIFO](https://github.com/ZipCPU/wb2axip/blob/2e8d3bc2d26ddc33d1881022a2a2b9d3f0c16b9b/rtl/sfifo.v) are included. Run these commands from the repository root.

```sh
./ww track integration/stream_fifo/project.json --replay docs/evidence/stream_fifo/bundle
./ww track integration/stream_fifo/project.json --route -o build/fifo
./ww track integration/stream_fifo/project.json --replay build/fifo
```

Open `build/fifo/report.html`. In **Lookback**, change the repeat count. The first span can repeat without changing the pair of control states. In **Memory**, choose any two counts and step through a continuation that demands different answers. **Probe cost** shows why the original channel could not suffice. **Transitions** lets you drive the monitor. **Export** provides the SystemVerilog and the replay files. To replay a downloaded `evidence.zip`, unpack it into an empty directory and pass that directory to `--replay` with the same project.

The example uses eight entries and eight-bit data. The target is `i_wr && o_full` with `OPT_WRITE_ON_FULL=0`. When the queue is full, this setting rejects a write even if a read is requested on that edge. This is the specified behavior of that configuration.

| Pins read at each clock | Added price | Exact from reset? | Minimum memory states for these pins | Previous samples in a sufficient fixed window |
| --- | ---: | --- | ---: | --- |
| `i_wr` | 0 | No | No observer | None suffices |
| `i_wr`, `i_rd` | 1 | Yes | 9 | None suffices |
| `i_wr`, `o_full` | 3 | Yes | 1 | 0 |
| All three | 4 | Yes | 1 | 0 |

The [integrated comparison](../integration/stream_fifo/README.md) checks both control and queue data with Icarus and ABC and measures four complete designs over three route seeds.

The first plan cannot tell if a read made room. The next plan tracks occupancy. The last two can test fullness directly. **Minimum price and minimum circuit area are different objectives.** The selected monitor has four logical state bits plus a sticky flag. [The recorded standalone iCE40 run](evidence/stream_fifo/bundle/report.json) used 17 LUT4s and five flip-flops. It used one unconstrained HX8K placement seed. The mapping says nothing about a physical board or a routed design with other logic competing for space.

### Why nine?

Take counts `i < j`. Make `8 − j` writes and no reads, then try one more write. The higher count is full and the lower one has room. Identical future inputs give opposite answers. If a deterministic monitor had the same memory at the two counts it would give the same answer, so each count requires a different memory state. Nine counts are reachable. The generated table uses exactly nine. Changing the pins changes this argument.

## A case where two more samples suffice

The [pipeline](../src/wirewitness/examples/pipeline.sv) produces a response two clocks after each request. A response that arrives while the consumer cannot accept it is lost. The observed pins are `request` and `accept`. The response flag costs three.

| Previous samples | Cost of an exact decision | Reason |
| ---: | ---: | --- |
| 0 | 3 | Two histories can disagree about the outstanding request. |
| 1 | 3 | The request that matters is still out of view. |
| 2 | 0 | Use `request[t-2] && !accept[t]`. |

```sh
p=src/wirewitness/examples/pipeline.json
./ww track "$p" --replay docs/evidence/pipeline/bundle
./ww build "$p" --history 1 -o build/one-back
./ww build "$p" --history 2 -o build/two-back
```

A continuously running observer distinguishes four memory states. From reset it can answer even on the first two active clocks. The three-sample window instead promises an answer only once it is full. [The two-kernel receipt](evidence/pipeline/antt.json) includes both statements and rules out a shorter window on the same pins.

## Bring a controller

```sh
./ww init toggle --example pulse
./ww track toggle/project.json --synth -o build/toggle
./ww track toggle/project.json --replay build/toggle
```

One input pulse toggles a bit. Idle clocks preserve it. The event is the current bit **before** the edge, so a pulse affects the next sample. A one-bit monitor that begins in phase at reset is sufficient, and a fixed history of the pulse input never is. [The concrete AnTT example](../theory/pulse/Lib.antt) also proves that hiding the input defeats every causal detector.

Use the ordinary [project format](projects.md) with `"start": "reachable"`, a declared reset, and zero `history` and `delay`. Describe the current event and offer **live** signals without `storage` or `max_age`. Use `ww build` for priced tap histories or delayed decisions. The continuous monitor has no free elapsed-time channel. Every ordinary clock supplies a word including idle clocks. By default, clear the monitor and reset the DUT together across a rising edge, including on every restart. Keep reset inactive between restarts. A missed clock, an unobserved reset or an assumption violation invalidates the guarantee. Reinitialize before relying on another answer.

### Reset between rising edges

[Two OpenTitan filters](../integration/filters/README.md) clear as soon as reset goes low. A pulse can empty the filter while the default synchronous observer still remembers a previous high. Use a shared asynchronous clear if the reset can be asserted between rising edges.

```sh
./ww track integration/filters/vector.json --async-clear --synth -o build/filter-async
./ww track integration/filters/vector.json --replay build/filter-async
```

`--async-clear` changes the reset sensitivity of monitor memory and sticky alarm. Replay reads this choice from the bundle. Every live state bit must reset asynchronously on the declared line and the forced values must equal the unique projected reset state. A mixture of synchronous and asynchronous live registers is rejected. The emitted monitor starts at memory index zero even when a DUT bit resets to one.

The sampled proof starts again from the reset image. Route a common reset to both circuits with the correct polarity. Meet pulse-width, recovery and removal requirements for the actual part. Deassert reset safely before resuming clocks. This option does not model metastability or allow `ww scan` to join two runs across a measured reset.

The exported `monitor.sv` and optional `attached.sv` follow the [same wiring rules](hardware.md) as a fixed-window trigger. The decision is valid at the first active sample. The sticky output captures it on the edge. `collision.vcd` shows opposed histories from reset if search found one. `lookback.vcd` shows the matched suffix when a shorter window fails. A repeating witness contains two iterations of a repeatable path. Runs can have prefixes of different lengths. Leading X values align the final samples and indicate missing display columns.

## What the compiler checks

1. **Find the control state.** [Follow every dependency](../src/wirewitness/plant.py) of the event, assumptions, all offered samples and retained registers' next values to a fixed point. The example retains five of the 96 elaborated register bits. This reduction comes from the chosen question. A data-dependent event can bring the whole memory back into the model.
2. **Make an exact transition table.** SAT proposes distinct combinations of observations, event bit and successor for every reachable state. Rattle checks a concrete realization of every row, universal coverage of all allowed moves, the exact reset image and [reachability](reachability.md). This is what permits concatenating moves. In the FIFO, 36 distinct projected moves remain. The input names, witnesses and register order are in [track.json](evidence/stream_fifo/bundle/track.json).
3. **Price all histories together.** [Search two synchronized copies](../src/wirewitness/causal.py) breadth first from all pairs of reset outcomes. An opposing pair has the same length and identical free readings. Any solution must buy a group that differs somewhere along that pair. Reoptimize the weighted cover and repeat. The native model-bound certificate unrolls the actual opposing paths. Continuation flags expose the lengths, pad unused taps with zero and lift the terminal event without imposing extra steps. If integer charges do not close the price, separate Boolean questions rule out a cheaper cover.
4. **Synthesize memory.** For each observed history, the set of states consistent with it is a possible observer state. Merge states only if agreeing outputs and joint successors permit it. [An additional SAT search](../src/wirewitness/closed_cover.py) can recover smaller machines using overlapping sets. Replay checks that initial memory covers every reset result. For each related control and memory state it asks Rattle to rule out an incorrect output or an update outside the relation on any legal input. [The induction theorem](../theory/src/Lib.antt) then applies to arbitrary finite prefixes. There is no fixed bound on clocks since reset.
5. **Check the memory and window bounds.** Starting at arbitrary individually reachable states, follow pairs of moves with equal selected symbols. A path ending in opposite events distinguishes its two starting states. A set of pairwise distinguishable states gives a lower bound. If it meets the constructed size, `minimal_for_pins` is true. For a finite lookback bound, the host checks ranks that must decrease along every matched step leading toward a conflict. A matched path of the stated length witnesses necessity. A nonempty matched cycle followed by an opposing exit defeats every fixed suffix.
6. **Check the export.** [The hardware checks](../src/wirewitness/stream_rtl.py) simulate the defined rule table with Icarus. Yosys SAT checks the actual monitor outputs and the memory and sticky updates against a separate encoding. The integrated DUT and attachment undergo the preservation and wiring checks. No stored EDA result can substitute for a new check.

### Why allow overlapping sets?

The [three-level counter](../src/wirewitness/examples/level.json) accepts increment, decrement, hold and an endpoint query. Its contract permits a query only at level zero or two. A two-block partition cannot work. Putting zero and one together forces one and two together on increment. The reverse happens on decrement. But two overlapping sets `{0,1}` and `{1,2}` work. A query distinguishes the endpoints, which proves one state cannot work. Removing the assumption requires three states.

```sh
./ww track src/wirewitness/examples/level.json --synth -o build/level
```

[The test](../tests/test_closed_cover.py) independently tries every one- and two-state deterministic table with initial state zero. Exactly one of the 65,536 two-state tables works. The compiler returns it.

## Replay the mathematics separately

With [the proof tools](install.md) available, use `make check-logic` and `make tracking-proof`. For your own small machine, inspect the generated source in a fresh directory.

```sh
python3 tools/check_track.py build/fifo/track.json --keep build/fifo-terms
```

The [FIFO receipt](evidence/stream_fifo/antt.json) covers the projected table. `exact-monitor` proves the particular machine correct for every legal finite history. `memory-bound` embeds nine distinct cases into the memory of **any** exact Mealy observer on the selected pins. `no-finite-window` excludes every fixed suffix of those pins, even after warmup. `free-history-impossible` rules out the initial channel alone. Both core kernels passed without reported axioms or native extensions for these four statements.

This quotation uses local outgoing move numbers. Its inputs are the projected table and the indicated observer and witnesses. The AnTT statements do not check the imported HDL, concrete input vectors, weighted payment, finite rank certificate or hardware. The separate source replay remains essential. Its 75 native questions in this example include the explicit transition and circuit obligations. The host is responsible for binding them to the indexed table. See [the complete trust boundary](verification.md).

### Check the exported monitor and later resets

Use `--monitor` to include the generated table or [arithmetic wrapper](#check-the-arithmetic-in-antt) in a separate receipt. The original table-only receipts remain reproducible.

```sh
python3 tools/check_track.py docs/evidence/pipeline/bundle/track.json \
  --monitor docs/evidence/pipeline/bundle/monitor.sv --out build/pipeline-monitor.json
```

[The reader](../tools/restart_terms.py) accepts the generated table template, checks the declared reset sensitivity and decodes the packed case items. [The proof](../theory/restart/Suffix.antt) compares their decisions and memory updates to the observer for every quoted code and reading. The receipt binds both input files.

- `continuous-monitor` quantifies over legal infinite command streams from a shared reset edge. At each legal active clock, valid is high and the pre-edge alarm equals the plant event. A reset clock suppresses valid and alarm and clears the monitor. For asynchronous monitors, a shared reset pulse can also clear both machines between clocks.
- `sticky-latest` proves that sticky is set exactly when a unique most recent event exists after the last shared reset. It measures distance in active samples. An event on the current edge becomes visible in sticky after that edge.
- `sampled-rearm` and the asynchronous `pulse-rearm` restart the guarantee from an arbitrary prior history, even after an earlier illegal command or missed pulse. The model has no explicit transition for a missed active clock. On asynchronous projects the reader also searches for explicit failures if only the monitor loses its pulse sensitivity. The checker verifies each witness it finds.

Run `make restart-proof` after `make filters` for the pipeline and [both OpenTitan filters](../integration/filters/README.md). Send one high sample, pulse reset between clocks, then send four highs. The correct observer reports `0001` on the four new samples. A synchronous-only monitor retains the first high and reports `0010`. It raises the alarm early and misses the actual event.

These claims assume that shared resets produce the quoted initial states and every active clock is observed. The host still binds RTL and template bytes to the model. The checker models binary values, the quoted symbols and valid memory codes. Arbitrary SystemVerilog, electrical reset timing and behavior outside that domain are beyond this quotation. Run `ww track --replay` for source and implementation checks.

## Recover arithmetic from the observer

```sh
./ww track integration/stream_fifo/project.json --recurrence --synth -o build/ranked
./ww track integration/stream_fifo/project.json --replay build/ranked
```

`--recurrence` tries an alternative implementation of the chosen monitor. It looks only at the transition table. It tries to order the states along a line from reset or a power-of-two ring, allowing a command that always returns to zero. It infers increment and decrement masks from the endpoints and tests every interior transition. On the FIFO, simultaneous requests cancel in the interior. At empty only the write succeeds, and at full only the read succeeds. One wrong boundary rule gives a different monitor.

The [implementation](../src/wirewitness/recurrence.py) currently takes 1–4 binary probe bits, a complete table with 3–128 states and at most three nonzero event bands. The mask for each band names the probe words that raise an alarm within its rank interval. A failed search means the compiler found no supported expression. Omit the flag for the ordinary table. No hardware area optimum follows from a minimum-state proof. [The mapping comparison](../integration/recurrence/README.md) includes a scheduler whose table is smaller.

The compiler reorders both the state relation and every successor. Rattle checks the induction again and one additional universal NAND question. That question compares the arithmetic update to the table at **all binary encodings** of the selected probes, memory, clear and sticky bit. Unused memory codes have decision zero and return to zero. A command resetting the count does not erase a previously latched alarm. Physical clear does. Replay uses the recorded masks, bands and ranked table without rerunning discovery.

The SystemVerilog and NAND representations are separate translations. Yosys SAT checks the actual RTL against the table and Icarus simulates every defined rule. Active samples must have defined binary inputs under the project assumptions.

### Check the arithmetic in AnTT

```sh
python3 tools/check_track.py docs/evidence/recurrence/track.json \
  --monitor docs/evidence/recurrence/monitor.sv --out build/fifo-arithmetic.json
```

The [reader](../tools/arithmetic_terms.py) accepts the generated path and ring templates, checks their widths, masks, reset priority and guards, and constructs Boolean expressions. [AnTT](../theory/restart/Arithmetic.antt) computes the carry chain and compares the result to the ranked observer. The arithmetic proof uses the existing quotation limits, including at most 24 observer states and 24 projected plant states. It requires a complete alphabet of one to four probe bits.

For the [eight-entry FIFO](../integration/recurrence/README.md), nine occupancy levels fit in four memory bits. `all-codes` checks all 16 bit patterns, including the seven unused encodings. It covers both directions requested together at empty and full. `all-edges` includes both values of sticky, both values of clear and all four probe words, for 256 assignments. It compares valid, alarm, the new sticky bit and the next register. `continuous-monitor` connects the physical register bits in this model to the observer relation at each legal clock, including restarts.

The host still interprets the generated syntax, binds the inputs and selects the template. The proof checks the resulting model. It does not certify a SystemVerilog frontend or recheck the native NAND transcript. Use `ww track --replay` for the original source and the independent Rattle obligations.

## Where exact search stops

The present limits include 64 live register bits, 128 control states, 4,096 projected moves, 128 distinct observed or offered bits, 128 observer states, 8,192 table rules and 400,000 matched move pairs for suffix analysis. Additional solver, witness, proof and quotation limits apply. A small observer can exist even if the powerset exceeds the search cap. Optional closed-cover search is bounded to 32 control states, 512 moves and at most 12 proposed memory codes. A timeout there can leave a checked machine with a gap above the state lower bound. It never raises that lower bound.

A reported `hidden` result needs an actual opposing pair even with the full menu. A limit or unsupported design yields no such conclusion. The state count pertains to a particular selected pin set. It does not minimize state across all tied plans, logic cells, routing, or the number of bits required by the original DUT.
