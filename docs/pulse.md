# Give a late alarm less history to store

A trace trigger must fire exactly 128 clocks after an AXI-Lite write fills a second slot under backpressure. The pins reveal the write after one clock. Waiting longer means remembering every outstanding answer, even on idle clocks. Can that record fit in fewer than 128 bits?

On the [write controller](../integration/axil_write/payload.json), the exact information requirement is **71 data bits**. The following implementation uses **86 data bits** in short, independently updatable blocks. Eight startup bits and one sticky bit bring the RTL to 95 registers.

## Build and replay

Use the [native toolchain](install.md) from this checkout and choose fresh output paths.

```sh
./ww horizon integration/axil_write/payload.json --lookback finite \
  --implement 128 --pulse-block 3 --synth --timeout 480 -o build/late
./ww horizon integration/axil_write/payload.json --replay build/late --timeout 480
python3 integration/axil_write/check_spaced.py --controls build/late
```

The first command selects a minimum-price bus and a shortest lookback at that price, then builds one delay. At this deadline the prior history is zero. Open `build/late/report.html` for the price curve. The monitor in `monitor.sv` takes `reg_wr_en` on bit 0, `s_axil_awready` on bit 1 and `s_axil_wready` on bit 2. Use `attached.sv` with the original controller for a direct connection.

Sample **before every rising edge**, including idle cycles. Hold reset through a rising edge. Clear suppresses valid and alarm immediately in the sampled model, cancels pending reports and resets sticky on the edge. The sticky value read just before that edge is still the old value. The first valid sample here is 128 with the first active sample numbered zero. For lookback H, the first valid sample is H + D. At valid sample t the alarm describes t − D. Valid measures warm-up. The input must be a legal binary execution.

Compare the same physical observations and reporting schedule with a one-bit-per-clock delay line. This command rechecks the existing frontier and generates a new implementation.

```sh
./ww horizon integration/axil_write/payload.json --from-horizon build/late \
  --implement 128 --pulse-block 1 --synth --timeout 480 -o build/shift
```

## How a 128-clock proof stays small

1. **Resolve the event.** On every consecutive pair of legal moves, the event on the first move must equal a predicate X now AND a predicate Y next. Here X requires both ready bits. Y requires all three taps low. In packed words, X accepts 6 and 7, and Y accepts 0.
2. **Find the spacing.** The compiler labels controller states with guaranteed quiet ages. A candidate implies the preceding two events were quiet, as far back as the interval extends. A final firing move with no legal successor need never produce a delayed report. The bound concerns reportable events.
3. **Count what can still matter.** Store D − 1 past event bits and the most recent candidate. At each new sample resolve that candidate, emit the oldest answer if valid, shift and append the current candidate. Ones in the stored word have distance at least three. Splitting the words by the first bit gives N(0) = 1 and N(d) = N(d − 1) + N(max(0, d − 3)). At D = 128 there are exactly 2,329,656,394,758,689,636,371 words.
4. **Prove the count necessary.** An upper bound from spacing could be loose. A concrete quiet path from reset, quiet hold and three-clock return path ending in a pulse let the controller realize every counted history at the same age. Sticky is still clear. The same subsequent input sequence reveals each history through its delayed answers. Even a competing monitor given all offered observations must distinguish them. [See the construction and assumptions](../integration/axil_write/delay-family.md).
5. **Cut the delay into blocks.** A three-sample block needs just four words, 000, 001, 010 and 100. Two bits select the word. Each block sends one old bit to its neighbor on every update. Only the newest block can cancel a candidate. The transfer uses the previous state, so the path does not ripple across the row.

## Which minimum?

For this reporting contract the global data bound is the bit width of N(D) − 1. A segmented implementation can use more because it allocates every block separately. WireWitness minimizes the sum of local widths among partitions into allowed lengths. Every block must encode its complete local alphabet. It may try to reduce table size to break ties. Neither the tie-break nor final silicon area is certified optimal.

Replay checks a table of lower bounds V with V(0) = 0. For any admissible length k, V(t + k) ≤ V(t) + ceil(log₂ N(k)) wherever the endpoints fit. Chaining those inequalities along a competing layout proves its width is at least V(D). The submitted partition must attain V(D). In this example 42 three-sample blocks and two one-sample blocks use 86 bits. [The proof guide](verification.md#why-the-bound-holds-at-every-positive-delay) separates this restricted optimum from the global one.

[Compare all 17 implementations](../benchmarks/residual/#when-the-state-table-would-have-billions-of-rows) and the [installed shift and RAM baselines](../benchmarks/residual/hand.md). On the 128-clock example, three-sample blocks save 42 placed logic cells against the hand shift register in the controller. [Generate a ring buffer](ram.md) to use fewer logic cells if one embedded RAM is available.

## What replay establishes

- The Rattle checker replays the plant, price and history evidence. New NAND questions cover the resolver and quiet-age law, the reset path and cycle, finite counts with carry checks, every local physical transition including spare codes, and the partition lower bound. The count remains a decimal string in JSON to avoid lost digits.
- [AnTT](../theory/spacing/Lib.antt) proves the general counting and implementation argument. [The decoded AXI controller](../theory/access/WriteFamily.antt) has a family theorem for all positive delays. For [D128 at cap three](verification.md#a-decoded-128-clock-pulse-implementation), AnTT also checks the physical bank equations read from the entire generated module. Other layouts rely on the host to associate codebooks with mathematical ranks. The readers and the translation of questions remain trusted.
- Icarus exercises the emitted state and control. Yosys compares the RTL with a whole-tape step from arbitrary binary register values, checks reset and guards against exposing changed DUT outputs. These are separate EDA checks.
- The [additional AXI-Lite checker](../integration/axil_write/check_spaced.py) independently proves the three protocol constraints with ABC PDR and uses Yosys SAT to check that the emitted monitor refines a literal queue by induction. It reads a pinned project and source wrapper, with no compiler imports. Each control removes one premise and requires a counterexample for the weakened model. Such a counterexample is not a claim about a legal AXI execution.

Rebuild the decoded D128 proof with these commands from the project root.

```sh
make access-study
make pulse-study PULSE_FLAGS=--quick
make pulse-proof
```

## Limits

Use a positive delay of at most 128 and a prior history of at most 128. The search admits one to eight explicit bits, minimum distance up to 33, and block spans of one to ten clocks with at most 128 local words. A suitable plan must pass every check. A failed search leaves the question open. For a different event, try [a general legal-state bound](window-memory.md#what-if-the-rtl-forbids-some-readings) or [another reporting delay](horizon.md).

Use a synchronous digital model. An asynchronous reset pulse that occurs entirely between sampled edges can erase real hardware state without producing a sampled clear. Unknown values, metastability, clock crossings and physical timing need separate analysis.
