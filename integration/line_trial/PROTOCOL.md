# Prospective test on Project F's horizontal line drawer

## Question and prior exposure

Does an idle request require more direct alarm samples than a request during a pause, with the **same four wires**? The primary statistic is the minimum raw count for the first event minus that for the second, for unrestricted Boolean replacement alarms. Predict a positive difference. Report zero or a reversal on the same terms. Record the corresponding difference for signed conjunctions separately.

This protocol fixes one module, two properties and two fault families. The candidate was chosen from library documentation, license information and directory metadata. The module body, upstream tests and implementation examples have not been inspected for this study before registration. No target run has been made. The baseline contains no earlier Project F integration. This is a prospective case study of one design, with no population inference.

## Fixed inputs

- Use [Project F](https://github.com/projf/projf-explore/commit/dd212c2e5e0e0d8bdcf93ba077630dbfd49ae708) revision `dd212c2e5e0e0d8bdcf93ba077630dbfd49ae708`. The [graphics library](https://github.com/projf/projf-explore/blob/dd212c2e5e0e0d8bdcf93ba077630dbfd49ae708/lib/graphics/README.md) describes horizontal drawing, start, output enable, busy and completion.
- The expected `lib/graphics/draw_line_1d.sv` has 1,760 bytes and Git blob `925ddfec758e8456d00ca4cf96e9cd4602693ca6`. The expected [MIT license](https://github.com/projf/projf-explore/blob/dd212c2e5e0e0d8bdcf93ba077630dbfd49ae708/LICENSE) is blob `86e9f850b3f056aef81d1e1d70e24c8f03e6e0b1`. Confirm origin, Git object IDs, header and license, and record SHA-256 values. Retain original bytes and notices. Stop on conflicting terms.
- Freeze the WireWitness [compiler and tools](https://github.com/nazeeh111/WireWitness/commit/aba85edc68ab3f4bef84b5e15b67dd65c78b7278) at `aba85edc68ab3f4bef84b5e15b67dd65c78b7278` for first attempts. This includes prefix cover bounds. Use the repository's pinned Rattle and AnTT toolchain, both native checkers, and OSS CAD Suite 2026-10-25 on Linux. Record checker and study input digests.
- Use one wiring-only wrapper. Signed width `CORDW=4`, left endpoint 0, right endpoint 3, any vertical inputs zero. Adapt port spellings and record the mapping before the first run. Expose ordinary drawing outputs and status. Add no state, gating, forced internals, warm-up or RTL patches. A missing essential control or unsupported configuration counts as a failure.
- Map `req` to start and `oe` to output enable. Use active-high synchronous reset at edge 1 with both inputs low, repeatable at any step. Allow all four ordinary commands, including repeat requests. No traffic assumptions. The observations in order are `req`, `oe`, `busy` and `done`. Record actual pin order and normalize by name. Use `start=any` with zero delay and history, no candidates. A raw read sees the combinational alarm before the rising edge. Sticky is a trusted OR latch read after the update. Reset clears it. No monitor feedback.

## Four first attempts

Run in the order shown, left to right. Use fresh directories, do not disable EDA checks and allow 600 wall seconds per command. Store command outcomes and original logs. The ordinary objective minimizes direct reads then seeks the shortest drive under that allowance.

| Event | First | Second |
| --- | --- | --- |
| Idle request `req && !busy` | `cube` | `boolean` |
| Request during pause `req && busy && !oe` | `cube` | `boolean` |

```sh
./ww trial "$project" --family "$family" --keep-pins --drive-limit 100000 --timeout 300 --json -o "$out"
./ww trial "$project" --replay "$out" --timeout 300 --json
./ww replay "$out/closed.ww" --json
```

## Predictions and independent checks

The first idle request may already have set sticky on every path to busy or completion. An ordinary request with output enabled may instead reach those states without a pause event. If `(busy,done)` ranges over `00`, `10` and `01`, then there are twelve words. If low histories expose only the four `00` words for idle and all twelve for pause, the predictions below follow by enumerating 55 distinct signed conjunction behaviors and 4,096 Boolean tables. Check each premise and keep any discrepancy.

| Event | Raw minimum, cube | Raw minimum, Boolean | Wrong alarms invisible to sticky, cube / Boolean |
| --- | ---: | ---: | ---: |
| Idle | 2 | 8 | 3 / 255 |
| Pause | 0 | 0 | 0 / 0 |

Construct a separate control model from source before consulting any compiler results. Reach states by command prefixes from reset. In Icarus, exercise every ordinary command and reset from each representative, checking pin values and successor closure. Check the projection by a reset base case and a one-step inductive comparison on the original RTL. Document unresolved assumptions. Compare original and instrumented outputs over those prefixes and each issued drive, including coordinates during drawing. Require binary controls and valid data. Invert one expected busy sample and require failure.

Collect all reachable ordinary words. Traverse again from reset, recording every outgoing word but following only low-alarm transitions. Words present only in the first set are blind. For the Boolean family a fault flipping only a blind word requires a direct sample. For any other word, the sticky level before it can be held low, so a pair of successive sticky observations tests the word. Join these tests with resets and add one direct reading for each blind word. The exact Boolean minimum equals the blind count `h`, and `2^h − 1` wrong tables survive every sticky observation.

Enumerate all distinct legal-word tables in each family, including constants. Simulate the selected readings against independent traces. Require exactly the reference to survive and at least one rival to pass each single deletion. Check the global direct and total minima independently by enumerating reachable prefix word sets and solving a cover of the rival alarms each site excludes, following the [width oracle](../width_trial/oracle.py). Check clocks by [rival elimination](../../benchmarks/trial/oracle.py) up to 380,000 states. A relaxed lower bound needs full-family simulation of the proposed upper witness. Limit each independent stage to 600 seconds and retain open bounds.

## Report without reselection

Report all four attempts. Record measured control states, moves, live bits, legal and hit words, blind words, sticky-only survivors, direct minima, selected raw and sticky edges, clock intervals at that allowance including resets, total-reading intervals globally and on the selected drive, rivals, deletions, elapsed times, transcript size and digest. Require the project replay to reproduce its report and standalone replay to bind the digest. Count feasible schedules separately from proven optima. Compare the Boolean minima only when verified on the same graph.

Keep unsupported RTL, pin or interface differences, unknown values, model and resource limits, timeouts, open bounds, failed replays, constant events and oracle disagreements. Limits give unknown results. A mismatch invalidates the corresponding claim. Keep any subsequent harness repairs and compiler revisions separate from first attempts. Do not switch designs, endpoints, pins or properties in response to measurements.
