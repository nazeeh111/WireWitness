# Can a faulty trigger pass this test?

[Try the seven-clock experiment](https://nazeeh111.github.io/WireWitness/drive.html) · [AXI source and rules](../integration/axis_scan/trial/README.md) · [Inspect a measured alarm](recovery.md) · [Identify an unknown alarm](identify.md) · [Held-out width converters](../integration/width_trial/README.md) · [Measurements](../benchmarks/trial/README.md)

A sticky bit remembers that an event happened. Once it is high, a second event cannot change it. **A trigger can be wrong on exactly the cycles when nobody can see the error.**

[![At edge 6 both triggers fire. At edge 7 only the faulty one fires, yet sticky stays high for both.](media/drive.svg)](https://nazeeh111.github.io/WireWitness/drive.html)

The four pins are input valid, input ready, output valid and output ready, left to right. At `1110` the AXI Stream register accepts an input during an output stall. At `1010` it cannot accept another. A trigger missing the input-ready test keeps firing. Every route to that second word already went through a real hit.

## See the fault in a minute

1. Open [the lab](https://nazeeh111.github.io/WireWitness/drive.html). The two sticky readings agree. The example fault still fits.
2. Choose **Read alarm before edge 7**. Now only the reference fits. The diamond samples the combinational alarm just before the clock. The circles sample the settled sticky level just after it.
3. Omit any one of the three readings. The coral trace shows a wrong trigger that passes every remaining check. Use **Full test** to put all readings back.
4. Switch to **AXI · Boolean · 17 clocks**. Choose **Sticky only**. More behaviors survive when an implementation can have an arbitrary truth table.
5. Try both **Controller** experiments. One more direct reading cuts the test from nine clocks to five. Both need three readings in total.

The lab has nine experiments. The [arbiter](https://nazeeh111.github.io/WireWitness/drive.html?case=grant-boolean) shows what it costs to learn an unknown trigger. The [32-bank burst](#thirty-two-banks-and-no-time-limit) shows why a longer recording cannot always replace a reset.

**Inspect a trace with the keyboard.** Focus a numbered edge and use Left or Right to move one clock. Home and End jump to the first and last clocks. These keys change the inspected edge. To change which readings count, focus a marker and press Space. The price table and waveform always refer to the same selection.

For a local simulation, download **Lab ZIP** and **Save experiment.sv** from the same example. Put `experiment.sv` next to the extracted `project.json`. Use a fresh directory and run

```sh
iverilog -g2012 -s ww_trial -o experiment.vvp evidence/instrumented.sv experiment.sv
vvp experiment.vvp +waves
```

The browser file includes the selected **fault** and the edited test. With the catching site omitted, expect `EXPERIMENT MATCH`. Restore it, save again and expect a mismatch with the edge, pin and two values. Open `trial.vcd` in a waveform viewer. The testbench records the sample number, pin word, enables, expected values and actual outputs. The `+waves` option writes a local file. A match means this faulty implementation passed these checks.

The ZIP always preserves the original experiment. Keep its `evidence/` directory intact. With [the installed tools](install.md), run `wirewitness trial project.json --replay evidence` and `wirewitness replay evidence/closed.ww`. When using the Linux archive, substitute the absolute path to its `ww` executable. Project replay reimports RTL, rebuilds every proof question, checks the answers and reruns the hardware checks. Standalone replay needs only the completed transcript and the native reader. It checks the encoded questions without establishing what source they came from.

## Check the saved VCD against the original test

A passing edited experiment only checks the readings you left enabled. To compare its dump against the original schedule, run this in the extracted Lab ZIP with the Python host installed.

```sh
wirewitness trial-wave evidence/report.json trial.vcd
```

When the direct reading is disabled in the opening example, expect

```text
OMITTED edge=7 phase=pre tick=64000 pin=alarm expected=0 got=1
```

Re-enable that reading, download the updated experiment and repeat the Icarus commands. The simulated fault now stops the bench with a nonzero exit. The new VCD gives `MISMATCH` at the same position. The bench samples the direct alarm at 64 ns, before the rising edge at 65 ns. Waiting for that edge would miss the failing sample. Sticky readings occur one nanosecond after the rise.

Use `--json` for the observation and file digests. Exit 0 means the complete scheduled readings match. Exit 1 identifies a binary mismatch. Exit 2 indicates a skipped reading or invalid input. The reader stops on the first discrepancy, so a discrepancy makes no claim about later samples.

Use the generated `+waves` harness with its 1 ps timebase. Each 10 ns period starts with the command, samples the alarm at +4 ns, raises the clock at +5 ns and samples sticky at +6 ns. For another clock port, specify `--clock PORT`. Gaps, X or Z at required readings and changes to a measured response at its sample timestamp invalidate the comparison. A final value that looks right cannot resolve a same-tick race. The reader also checks that the pre-edge probe word, validity and alarm stay stable between the pre-edge sample and the rise.

`trial-wave` trusts the supplied schedule and needs no EDA tools or native programs. The result concerns this simulation alone. Replay the project separately to check the schedule against your RTL. If a **Boolean** alarm test is incomplete, [`trial-diagnose`](identify.md) can use just the enabled responses, including a mismatch that ends the dump at the failing sample, and plan further measurements.

## Compile the experiment

Run from a source checkout with [both native programs](install.md#community-bootstrap), Yosys, Z3 and Icarus Verilog. Each output directory must be new.

```sh
python3 -B integration/axis_scan/trial/study.py --projects-only --out build/traffic
./ww trial build/traffic/quiet.json --family cube -o build/pulse
./ww trial build/traffic/quiet.json --replay build/pulse
./ww replay build/pulse/closed.ww
```

Open `build/pulse/report.html`. A local report starts with all readings enabled. The public lab deliberately opens with one missing. Probe labels in the JSON are least significant bit first. Waveform words are displayed most significant bit first. Edges start at 1 and include resets. A reset has no required pre-edge probe word.

| Output | Purpose |
| --- | --- |
| `monitor.sv` | Synthesizable reference trigger with valid, alarm and sticky outputs |
| `instrumented.sv` | Flattened DUT with the chosen taps and an instance of the trigger |
| `attached.sv` | When the taps are accessible, a wrapper to compile with the original RTL and monitor |
| `trial.sv` | Clocked Icarus harness for the full test. Define `WW_REFERENCE` to inspect all ordinary samples as well as the chosen ones |
| `alternative.sv` | A concrete faulty replacement. When sticky is insufficient, this one agrees on every sticky-only drive |
| `report.json` | Drive commands, expected samples, lower bounds, physical pin order and the alternatives for each deletion |
| `trial.json`, `proof.json` and `closed.ww` | Monitor and control graph, search evidence, native proof trees and the exact completed byte stream |
| `manifest.json` | Source, netlist and file digests checked against the project on replay |

The HTML is included for tests of at most 8,192 clocks with up to 8 MiB of input artifacts. The viewer counts distinct passing truth tables on up to 16 legal words and 128 readings. For Boolean alarms it can count up to 256 legal words with at most 128 readings, provided at most 12 scheduled answers are high. It counts by inclusion and exclusion over high readings. Outside these ranges it can still show a lower bound from distinct passing deletion witnesses.

The pin map shows which outputs are forced to zero, forced to one or still open (`?`) **if the selected readings match the reference**. Pick an open word to see a drive from reset. These are individual routes. The [CLI](identify.md) can combine several measurements on one drive and reason from the actual VCD answers. The map requires the Boolean counting method with at most 12 high answers, 64 legal words, eight pins and 64 drive bits. Browser counts, edits and generated fault simulations are outside the native certificate.

## Bring a trigger

Start with a [project](projects.md) describing single-clock RTL and a Boolean event. Set `history` and `delay` to zero, declare a reset and use `start: "any"` or `"reachable"`. The monitor proof uses that start condition. The test always starts with a sampled common reset. The driver can reset again. Every ordinary command must satisfy the project assumptions. The output is conditional on the test actually delivering those commands and pin words.

- By default the compiler selects a reference monitor, then prices tests of that monitor's input bus. A smaller or larger monitor could have different test costs.
- `--keep-pins` retains all fixed observations, even if the implementation ignores some. There must be no probe purchase menu. Distinct top-level connector positions can alias in bypass mode. In that case they do not vary independently.
- `--from-build DIR` replays a checked zero-age build and keeps its detector. This option and `--keep-pins` are mutually exclusive.
- `--family boolean` tests against every combinational function on the legal pin words. `--family cube` tests constants and ANDs of positive or negated pins. It requires a reference expressible in this smaller class on the legal words.
- `--raw-budget N` permits up to N pre-edge alarm readings to shorten the test. If N is too small, `over_budget` reports the minimum needed and gives a test at that price.
- `--drive-limit N` bounds stored states in product search. A constructive drive can still succeed with `--drive-limit 0`. At the limit the planner can use independent prefixes from reset. Check the clock interval before calling this fallback shortest.
- `--experiment DIR` exports a separate simulation harness and example fault. Use `--omit sticky@10` to disable a scheduled sticky sample after edge 10, or `--omit alarm@7` for a direct sample before edge 7. The original evidence retains the full test. See the [arbiter walkthrough](identify.md).
- `--no-eda` omits the separate EDA validations for this invocation. Both native programs remain mandatory. The JSON printed by `--json` reports EDA status separately from the saved mathematical report.

Try the same trigger with two access budgets.

```sh
./ww trial examples/trial/reserve/project.json --family cube -o build/one
./ww trial examples/trial/reserve/project.json --family cube --raw-budget 2 -o build/two
```

| Case | Direct reads | Settled sticky reads | Clocks |
| --- | ---: | ---: | ---: |
| Minimum direct access | 1 | 2 | 9 |
| One additional direct read available | 2 | 1 | 5 |

## What an optimum means

The compiler first minimizes the number of direct alarm readings. It then seeks the shortest drive at the chosen allowance. A second bound counts **all** readings, including the sticky bits. A read before and after one edge costs two readings. Each lower bound answers a different question.

| Field | Scope |
| --- | --- |
| `minimum_raw` | Minimum number of direct alarm readings on any drive, even with unlimited sticky readings |
| `clock_lower` to `clocks` | Lower bound and constructed length with at most `clock_bound_at_raw` direct readings |
| `read_lower` to `len(readings)` | Bounds on the fewest total one-bit readings on any drive of any finite length |
| `read_lower_on_drive` to `len(readings)` | Bounds when commands and resets are fixed, allowing different reading positions |
| `clock_optimal`, `read_optimal` and `read_optimal_on_drive` | True only when the corresponding interval closes |

Deletion witnesses show that every chosen reading is essential **in this test**. A different arrangement can still be cheaper. For example, on an all-zero two-word target, either of two raw readings is necessary if those are the only sites offered. One low sticky reading after both words rules out both single-word faults.

The quick bound uses `separated_flips`, a list of wrong alarms such that no single reading can expose two of them. If that price falls short, WireWitness can check a [prefix cover](trial-proof.md#one-reading-can-expose-several-faults), [individual prices](trial-proof.md#charging-individual-faults) or a [distinct-word bound](trial-proof.md#distinct-words-on-cycles). The field `read_bound_method` names the extra certificate when it improves the bound. The search has finite work limits. If it returns no improvement, the original bound stands.

## Two setup slots, three readings

A [two-register controller](../examples/trial/boot_window/boot_window.sv) accepts bank codes `00`, `01` and `10` for the first two slots after reset. Requests for `11` and all requests after expiry report `11`, meaning denied. Test any replacement Boolean alarm on these same two pins.

```sh
./ww trial examples/trial/boot_window/project.json --keep-pins -o build/banks
./ww trial examples/trial/boot_window/project.json --replay build/banks
./ww replay build/banks/closed.ww
```

Open `build/banks/report.html` or open the [setup window](https://nazeeh111.github.io/WireWitness/drive.html?case=window-boolean). In the reading puzzle, choose two tiles. Two pairs test all three banks but miss denial. A pair and a denial leave one bank untested. The waveform shows how **three sticky readings, zero direct reads and six clocks** settle every case. A reset is needed before the first slot and another before the third distinct bank. A further ordinary edge must test denial. The puzzle is separate from the waveform controls.

The [prefix benchmark](../benchmarks/trial/prefix.md) preserves eight larger cases where enumerating possible groups ran out of room. The compiler can also use a short list of prices, one per wrong word, to bound how much a reading can reveal.

## Eleven banks in eighteen clocks

[Open the larger controller](https://nazeeh111.github.io/WireWitness/drive.html?case=wide-boolean). Each reset buys two slots for testing eleven banks. The code `1011` means denial. Start with six readings enabled. Turn on the last reading and switch off the one at edge 4. A trigger that misses every denial now passes.

A bank error is worth one point. A missed denial is worth two. Every reading on any drive is worth at most two, even a sticky reading after a long wait. Eleven banks plus denial cost thirteen points. **Six readings can cover at most twelve.** The panel counts each single-word error once. The waveform checks all 4,096 possible tables, including errors on several words.

```sh
./ww trial examples/trial/boot_window/wide.json --keep-pins --drive-limit 0 -o build/eleven
./ww trial examples/trial/boot_window/wide.json --replay build/eleven
./ww replay build/eleven/closed.ww
```

Here the compiler constructs a test without searching subsets of outstanding errors. It uses seven sticky readings and no direct ones. Its [clock proof](trial-proof.md#reusing-prices-for-clocks) shows that even unlimited direct access cannot improve the 18-clock length. The [proof for this download](trial-proof.md#the-eleven-bank-download) covers the original command bytes. Moving the low read after edge 3 to edge 2 lets a wrong trigger through at the same price. Only the control graph planner bypasses product search. RTL import and monitor generation still use their normal tools.

The `read_capacity` certificate uses per-word prices. Small reports show the points for up to 32 words, 24 readings and 12 pins. The checks still apply when the panel is omitted. The [measurements](../benchmarks/trial/capacity.md) include failures to reach a tight price.

## Thirty-two banks and no time limit

[Open the burst](https://nazeeh111.github.io/WireWitness/drive.html?case=burst-boolean). After reset, the [controller](../examples/trial/burst_window/burst_window.sv) accepts any first bank. The second bank locks a pair. For example, after 7 and 20, every further bank is either 20 or 21. Denial produces code 32 and closes the window until reset. Even an arbitrarily long burst sees at most three different banks.

With the sticky reading at edge 4 missing, **15 alarms** fit the other 11 readings. The high at edge 5 tells us that at least one of the first three banks or denial fired. Any nonempty subset of those four codes fits. Restore the low at edge 4. That forces all three banks low and leaves denial as the only possible alarm.

| What has to happen | Minimum |
| --- | ---: |
| Visit each bank and the denial code at least once | 33 ordinary clocks |
| Begin enough bursts to visit all 32 banks, at most three per burst | 11 reset clocks |
| Catch extra bank alarms and separately catch a missed denial | 12 readings |

The drive reaches all three bounds with **44 clocks and no direct readings**. Even unlimited direct access cannot reduce the clock count. The reference is determined on all 33 legal words. The other 31 six-bit codes never occur. The lab counts survivors among 8,589,934,592 possible Boolean tables on that legal domain.

```sh
./ww trial examples/trial/burst_window/project.json --keep-pins --drive-limit 0 -o build/burst
./ww trial examples/trial/burst_window/project.json --replay build/burst
./ww replay build/burst/closed.ww
python3 -B integration/burst_trial/oracle.py build/burst/report.json
```

Look for `read_bound_method` equal to `distinct_words` in `report.json`. Here `segment_capacity` is 3, `reset_lower` is 11 and `unrestricted_clock_lower` is 44. The [proof](trial-proof.md#distinct-words-on-cycles) covers arbitrary finite bursts. An [independent check](../integration/burst_trial/README.md) explores the controller with visited-bank sets. This is a constructed example. The same method gave no better reading bound in a [screen of five existing RTL projects](../benchmarks/trial/identification.md).

## Assumptions and limits

The candidate is a **memoryless combinational alarm** of the stated pins. The common reset, validity gating and sticky OR register are trusted. There is no monitor feedback into the DUT, and all levels are settled binary values at the specified phases. A stuck latch, hidden state, miswired pins, a missed reset, or inconsistent drive timing can invalidate this interpretation. A two-state check does not resolve X or Z in an actual acquisition. The test is not an assertion of AXI compliance.

The control model supports up to 64 live state bits, 128 reachable control representatives, 4,096 distinct moves and 256 legal alarm words. It requires a unique reset image in that model. It may prove that stale data behind a cleared valid bit can be erased when reasoning about behavior. The physical design is unchanged. Other reset uncertainty can prevent compilation. Additional size, solver and native-check budgets apply. A limit, unsupported input or failed proof gives no impossibility verdict.

[How the evidence works](trial-proof.md) · [Compare measured searches](../benchmarks/trial/README.md) · [Test a real width converter](../integration/width_trial/README.md) · [One-bit mailbox proof](trial.md)
