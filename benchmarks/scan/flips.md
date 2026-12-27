# Single-bit explanations for a mismatched trigger

The [altered trace](https://nazeeh111.github.io/WireWitness/scan.html#flags) has 8,317 recorded binary positions. Three independent algorithms find the same three single-bit explanations. Repeated rescanning is expensive on the filter, but it can win when two early contradictions quickly exclude every candidate.

Run in a checkout on Linux or macOS with Python 3.10 or newer. Use a fresh output path.

```sh
python3 -B benchmarks/scan/flips.py --audit benchmarks/scan/flips.json
python3 -B benchmarks/scan/flips.py --repeat 5 --out flips.json
```

The audit regenerates the inputs and expected answers, verifies their hashes and checks the recorded methods and measurement fields. It cannot validate past timings. Use `--quick --repeat 1` to compare the two fast methods on the altered OpenTitan recording and check every applicable method on 16-edge synthetic traces.

Each candidate reverses **one recorded binary reading at one acquisition**. X and Z are unavailable measurements, excluded as edit sites. Multiple samples of a held value count separately. Neither the clock nor reset can change. A high presence bit requires a reliable copy of the corresponding launch. A low presence bit ignores the recorded payload. If a changed mark would make that reading reliable, its payload constrains the result. A candidate must fit the full recording, including sticky from strictly earlier alarms.

| Trace | Construction | Expected complete set |
| --- | --- | --- |
| `filter` | 900 altered samples from `flag-lab.zip`. Physical lane ages 0, 127, 31. Seven launches skipped, 127 clocks of delay. | Presence lane 2 at 45, presence lane 1 at 141, or Known at 141. Exactly three of 8,317 binary acquisitions. |
| `late` | All input data zero and present. Every output reads 1100 except the last, 1101. | Only the final sticky bit. Every earlier alarm is observed low. |
| `hidden` | As above, but 11XX on every earlier report. | Every earlier input bit or the final sticky bit, giving n candidate positions. An earlier one could raise sticky without contradicting a recorded alarm. |
| `two` | All inputs zero and present. Initial and final Valid low on two distinct edges at which a report is due. | Empty. Changing one observation cannot make both reports valid. |

The synthetic subjects have one direct lane, zero skipped launches and zero delay. Sizes are 64, 256, 1,024, 4,096 and 16,384. Capture rows use physical lane order starting at bit zero. Flag strings are Valid, Known, Alarm and prior Sticky. A result triple is a zero-based acquisition, field and bit position counted from the least significant bit. Each run compares the exact returned set to the corresponding expectation above before retaining a measurement. The input hash binds the rows, ages, delay and history. The output hash binds the sorted set of triples.

- `host` runs the WireWitness audit through `tests/test_single_flips.actual`. Timing includes ingesting decoded rows, preparing native proof matrices, packing and unpacking masks, and checking the short preview. The fixture wrapper supplies a stub qualification and assumes the original taps are consistent.
- `parallel` simulates every possible single reversal in one Python integer per signal value, with one bit per hypothesis. It needs binary marks and report words, so `hidden` is excluded. Columns grow with the number of possible edits, so this comparison stops at 4,096 edges.
- `rescan` tries every binary position separately, starting again at sample zero. A contradiction ends a trial early. A surviving hypothesis must also satisfy every out-of-window launch. This independent baseline supports unknown alarm and sticky bits with binary marks, Valid and Known. Run it on the realistic trace and through 256 synthetic samples. In `two` an early contradiction usually makes a full traversal unnecessary.

All methods start from the same decoded rows. Each measurement has a fresh Python process. The order rotates between repeats. Wall and process CPU times are nanoseconds for a single host call returning a set. File reads, process launch, imports, fixture preparation, post-call set comparison and hashing are outside the timed interval. Both peak-memory figures are absolute process high-water marks in bytes, first before the call and then immediately after. They include imports and input preparation. Do not subtract them as a measure of allocated bytes. Retain the per-run samples and compare medians on a single machine. Small times can be dominated by interpreter and scheduling noise.

These are bounded host measurements. They exclude RTL import, VCD parsing, native checker execution, proof replay, hardware synthesis and any FPGA timing. The two reference methods return sets only. A relative timing is conditional on the subject, implemented checks and supported inputs.

## Measured results

[Raw data](flips.json) · [Run on Linux](https://github.com/nazeeh111/WireWitness/actions/runs/52040428014) · [Source at measurement](https://github.com/nazeeh111/WireWitness/tree/6e9a60d6f6eb91f69c02326070c7d2f17fc22c6e)

Here are median elapsed milliseconds over five fresh processes per cell on a GitHub-hosted x86-64 Linux runner with CPython 3.13.18. Inputs are already sampled. All methods returned exactly the same set wherever compared. A dash denotes an omitted measurement under the limits above.

| Input | Edges | Eligible bits | Fits | WireWitness | Parallel | Rescan |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| OpenTitan | 900 | 8,317 | 3 | 8.15 | 11.90 | 1,022.83 |
| Late sticky | 64 | 384 | 1 | 2.92 | 0.37 | 16.79 |
| Late sticky | 4,096 | 24,576 | 1 | 15.47 | 91.41 | — |
| Hidden alarm | 256 | 1,026 | 256 | 6.47 | — | 157.35 |
| Hidden alarm | 16,384 | 65,538 | 16,384 | 248.82 | — | — |
| Two contradictions | 64 | 384 | 0 | 2.70 | 0.35 | 0.38 |
| Two contradictions | 16,384 | 98,304 | 0 | 32.76 | — | — |

On the filter the parallel method is close to the host. All three processes peaked near 31 MiB, including the Python interpreter, imports and decoded input. With 4,096 late-sticky samples, median peak RSS was 26.4 MiB for WireWitness and 48.1 MiB for the parallel reference. Packing a bit for every alternative makes the reference fast on small inputs. Its integers get wider with the trace. Even the simple rescan wins on the 64-edge two-contradiction control because most trials fail on the first observation.

One 16,384-edge trace takes almost eight times as long as another at the same length. The hidden-alarm case keeps earlier alternatives alive to the end. The two-contradiction case quickly excludes them. These are synthetic stress cases. The comparison includes only one installed input and one runner, with warm file caches possible. There is no claim of a device-independent crossover or an end-to-end CLI speedup.
