# A third row in the fetch trace

[Registered questions](README.md) · [Public protocol before trials](https://github.com/nazeeh111/WireWitness/tree/ac4aec45739766159ead0577038302a14e25588e/integration/serv) · [First results](results.json) · [Original SERV source](https://github.com/olofk/serv/blob/f200eb2ed7b69ac1c6b8eddd47654522aeee5ce8/rtl/serv_aligner.v)

[**Compare two readings in the explorer**](https://nazeeh111.github.io/WireWitness/horizon.html#handoff) · [Current Linux replication](linux.json) · [Hardware proof](../../docs/evidence/serv-ram.json)

A response outside an instruction cycle can still advance the alignment phase. Two address bits and the cycle line reveal this integration fault after one clock. On this bus the original one-bit RAM input could not encode it. The four-clock general observer worked. A failed implementation search and a hidden event have different consequences.

## Registered outcomes

| Event | Extra price now / D ≥ 1 | D4 native lower / upper data states | D4 FF / LUT4 | D64 RAM | D64 blocks |
| --- | --- | --- | --- | --- | --- |
| Advance | 2 / 0 | 8 / 16 | 8 / 10 | Replayed | Cap 3 unresolved |
| Complete | 2 / 0 | 8 / 8 | 7 / 13 | Replayed | Caps 3 and 4 replayed |
| Stray | 3 / 1 | 16 / 24 | 9 / 30 | Unresolved | Outside protocol |

Each price band needs zero prior samples. All three frontiers covered two projected control states and 32 moves. Ten of 12 trials completed, including the three price-only runs. Their 493 native obligations were replayed. Both remaining trials returned a limit without a verdict. The chosen 64-clock bus for Stray has three distinct responses to distinguish. Advance needs the XOR of successive phases, which the single-conjunction block path could not represent.

| D64 standalone | FF | LUT4 | RAM blocks | Placed cells | Median MHz |
| --- | ---: | ---: | ---: | ---: | ---: |
| Advance, ring | 9 | 18 | 1 | 24 | 181.3 |
| Complete, ring | 9 | 18 | 1 | 24 | 181.3 |
| Complete, cap 3 | 72 | 13 | 0 | 79 | 242.3 |
| Complete, cap 4 | 56 | 76 | 0 | 80 | 241.1 |

**Saving 16 registers cost one extra logic cell.** Complete has 27,777,890,035,288 possible pending states at D64, requiring 45 data bits. Cap 3 selected 64 singles. Cap 4 used 16 four-clock blocks with three bits each. Both include another eight registers for fill and sticky. Each RAM implementation uses a whole 4-kbit block to store 64 logical bits. The figures are separate nextpnr estimates for HX8K CT256 with unconstrained pins, 48 MHz requested, timing failure permitted and seeds 1, 7, 29. All three seeds agreed on area per design. No physical board test was performed.

The [original controller miter](miter.sv) passed ABC PDR for the three phase identities. Each D4 export also passed direct PDR for the source attachment, the flattened design and the separately cleared observer. The [Icarus test](sim.sv) compared all 66 original output bits on the attached and flat paths and checked an independent re-arm path. These runs totaled 28,431 edges plus 5,724 edges of standalone mapped simulation on the four D64 observers. Inverting the DUT address or aliasing the tap pair failed in Icarus on all seven designs. ABC PDR also returned counterexamples for all six D4 mutations. These are external tool checks. D64 did not receive direct full-design PDR in this experiment.

## Extra experiment after the first results

[An Icarus construction](cuts.sv) asks which distinctions a competing D4 reporter must remember at the cut just before sample 6. All histories have the same age and startup phase. Each comparison has the same sticky value. No extra side storage, hidden observations, asynchronous clear or missed samples are allowed. The four future alarms reproduce the events at samples 2 through 5. The table above retains the compiler's original native bounds.

- **Advance.** Deliver one early event to set sticky in every history. Choose the next advance to reach the parity of the desired four-bit event string, then perform exactly those advances. All 16 histories reach phase zero. One common four-sample continuation exposes all 16 different replies, even with the full menu.
- **Complete.** Choose the phase at each target to match a requested reply with no adjacent ones, and phase zero at the cut. Drive phase changes with acknowledged halfword requests. All eight replies are distinct on one common continuation. Sticky is clear.
- **Stray.** On the three selected pins there are eight possibilities for the first three pending answers. At the last target, three classes remain. An active cycle forces zero. An idle cycle in phase zero reports the next phase. An idle cycle in phase one reports its complement. Vary only the unseen ACK on that last edge to select either next phase. The observed prefix and stored code must stay the same for both choices. For each choice all 24 histories then see a common four-sample suffix. The pairs of reply strings are distinct, giving 24 required codes on this bus. A reporter with the full menu could instead compute the event immediately and shift four answers.

These distinctions are constructive simulation evidence with an argument about deterministic reporters. They add no new native proof claim. The raw `cuts` rows contain label, continuation index, packed prefix, code at 6, sticky at 6, packed suffix and four-bit reply. Each sample takes five bits in descending bit order, request address bit 2, issued address bit 2, cycle, offset bit 1, ACK. The final two slots are padded with zeros for Stray. The earliest sample occupies the low bits in each packed value.

### Why the same construction extends to a delay D ≥ 1

This is a counting argument beyond the registered trials. It assumes exact reporting on every active clock, a fixed delay, the specified bus and deterministic data memory. Startup phase and sticky are available to the observer. All other information carried from the past counts as data.

Replace the four target clocks with D. Use two setup clocks, then make the cut before sample D + 2. For Advance use a first advance, choose the second to reach the parity of the pending D answers, and end those D steps at phase zero. All histories have already set sticky. The same quiet future distinguishes every answer string. A shift of the D prior phases suffices, since successive phase differences give all D answers. Thus the exact count is 2^D.

For Complete choose each of the D target phases to match the required answer bit, with phase zero at the cut. A one must be followed by zero. Conversely a queue of the D − 1 resolved pulses and the latest unresolved phase also has no adjacent ones. It shifts on each new phase, resolving its last candidate before the shift. This gives the Fibonacci count N(0) = 1, N(1) = 2, N(D) = N(D − 1) + N(D − 2).

For Stray choose any D − 1 earlier pending answers using idle cycles. Pick the phase after setup by XORing their parity with the desired final target phase. Both setup cycles are active so all histories are still quiet before the target interval. The three final classes above work for every such prefix. A matching observer stores those D − 1 resolved answers and the class of the newest reading. The count on this particular bus is 3 × 2^(D − 1). The hidden final ACK can differ between continuations, but the observer sees the same prefix for each. This detail prevents carrying the 24-state bound over to observers with the entire menu.

## Native follow-up on the same D4 hardware

[Compare all eight purchases](menu.md). Cycle alone suffices at five data bits. Adding either ACK or offset still needs five. Only buying all three permits four. Each lower bound in that separate experiment covers the whole purchase even if the implementation drops an unused wire.

The [observed-prefix certificates](observed.json) close both original gaps. These runs used the earlier compatible Rattle executable and the same stimulus contract. The compiler retained the monitor, reference, attachment, flattened RTL and representative relation byte for byte. Only the lower-bound question changed in each native transcript. Complete already had matching bounds and its export is unchanged.

| Event | Minimum data states / bits | Cut | Sticky | Observed prefixes | Concrete paths | Pair checks | Scope of lower bound |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Advance | 16 / 4 | 6 | Set | 16 | 16 | 120 | All five offered pins |
| Stray | 24 / 5 | 5 | Clear | 24 | 40 | 276 | Two address taps and cycle |

For Stray, 16 of the 24 prefixes have two hidden realizations. Rattle re-evaluates the RTL model for both paths and checks all three observed bits at every sample. Offering the hidden ACK and offset too would invalidate this argument. The earlier full-menu lower bound of 16 states is tight for that wider offer. A second build with all five pins available for free selected just the ACK, offset and cycle, using 16 data states and four bits. To reproduce that control, copy `stray.json` beside the source, append each candidate signal to `observed`, empty `candidates` and rerun `ww horizon` with `--lookback finite --implement 4 --legal-data`.

These are fixed-delay results on the translated binary plant. The [AnTT feedback argument](../../theory/sticky/Lib.antt) covers the general inference from legal paths to a bound. It assumes the correspondence between the certificate and those paths.

## Revisiting the RAM limit

The [follow-up](coded.json) used the [temporal encoder](../../docs/ram.md#when-the-first-reading-needs-more-than-a-bit). The first phase and cycle bit determine one of three response functions. Retaining the function takes two bits. Retaining the raw probes takes three. This resolves the original Stray limit while keeping one bit per stored alarm. Advance still needs more than the conjunction supported by `--pulse-block`.

[Linux replay](https://github.com/nazeeh111/WireWitness/actions/runs/51620968299) accepted 49 native questions. Icarus checked 1,431 edges each on the source attachment, flattened installation, independently cleared observer and mapped observer. The standalone implementation used 10 FF, 18 LUT4, 26 placed cells and one RAM block. The median of the three unconstrained frequency estimates was 194.363 MHz. A mapped induction passed and changed read-address and write-data logic each gave a counterexample.

The [AnTT model](../../theory/serv/Lib.antt) proves the two-bit width requirement for this bus, the specific encoder and decoder and their 64-clock schedule, including arbitrary stale contents and later sampled clears. It describes the control equations by hand. The [separate tests](../../tests/test_delay_ram.py) match all 32 exported transitions and all 512 adjacent pairs. ABC PDR checks the control identities against the original Verilog. These links have different trust assumptions.

## Checking the installed monitor

[The full Linux replication](https://github.com/nazeeh111/WireWitness/actions/runs/51623510032) completed 11 of 12 trials with 542 accepted native questions, 32,724 controller simulation edges and 7,155 mapped observer edges. The remaining limit is Advance with a three-sample block cap. The frozen results above predate both the new encoder and the stronger state bounds.

[Both AnTT kernels](../../docs/evidence/serv-ram.json) checked 17 statements in 54 declarations on the actual D64 Stray hardware. The [reader](../../tools/serv_hardware.py) decodes the control and tap logic from `instrumented.sv`, the wrapper connections and all of `monitor.sv`. The [result](../../theory/serv/Quote.antt) covers the pin order, every controller row, candidate and reply, circular addressing, alarm time and sticky. The last theorem covers arbitrary subsequent sampled clears, including on a deadline. The initial state may be arbitrary before the first sampled clear. The decoder, lowering to two-state gates and correspondence to Verilog remain trusted. The payload path and mapped device have separate external checks.

## Reproduce

The first run used the [frozen host](https://github.com/nazeeh111/WireWitness/tree/7cc008a29c5f7b2022291c2e3b155a0bd0ff2d58) and the compatible v0.3.0 native executable on the recorded paths. The [integrated host](https://github.com/nazeeh111/WireWitness/tree/f4cd85f10baec45f31543e860798c08955314c58) has identical `ww` and `src/wirewitness` sources. Use the [pinned tools](../../docs/install.md). Run from the checkout root with fresh output directories.

```sh
python3 integration/serv/audit.py
python3 integration/serv/run.py --out build/serv
python3 integration/serv/check.py build/serv
python3 integration/serv/audit.py --compare build/serv
```

To test a frozen checkout, add `--ww /path/to/frozen/ww` to the build command. To revisit only the RAM limit, add `--stray-only` and use a fresh output directory in all three commands. A later success for an earlier limit gets its own checks. The original results remain intact. The comparison excludes process times, native executable identity and estimated frequencies. Use `make serv-study` on the current checkout to also require the new Stray result, four closing questions and matching physical-map checks. Then run `make serv-proof` to quote the exported files and check the negative controls.
