# Does the captured report fit the taps?

[Open the 900-edge recording](https://nazeeh111.github.io/WireWitness/scan.html#flags) · [Build the monitor](qualify.md) · [Proof boundary](verification.md#checking-a-partially-recorded-reporter)

The event is a high `filter_i` input on a 128-stage OpenTitan filter. The recorder saw no reliable copy of sample **14**. The monitor should say that the answer is missing at sample **141**. Instead, the displayed trace says the input was clear.

## Find the bad flag

1. Start with **Filter · Known flipped**. The top panel checks the whole capture. The gold sample in the waveform selects the event you are asking about.
2. Follow the three lane buttons. The input could have been read directly at 14, in stage 30 at 45 or in stage 126 at 141. All three marks are low. The buttons move the view and keep the launch selected. The physical lanes are 0, 2, 1 in time order.
3. Select **Flags · 141** or **Report 141**. Both keep 14 selected as the launch. The word is `1101`. A high Known bit claims there was a reading. The low Alarm bit then claims the input was clear. Prior sticky is high because an earlier event was reported.
4. Inspect the **three one-bit explanations**. Each button jumps to the relevant sample and leaves the VCD unchanged. Notice which of the three presence marks is missing from the list.
5. Select **Restore Known**. The [original recording](../integration/erasures/qualified/marked.vcd) reads `1001`. All 900 sampled flag words now match. **Two histories** still shows opposite values of the input at 14. Neither flag word is a source of evidence for the launch.

The first trace is a negative control. We changed just the Known bit for one sampled interval in a copy of an Icarus VCD. Both scans use the same [installed design](../integration/erasures/qualified/word.md). A mismatch in a new capture could also indicate a wiring, reset or sampling error.

## Which measurement would decide the event?

The waveform offers **four decisive readings** for launch 14. These ask what extra reliable information would distinguish the two possible source histories. The one-bit explanations above ask which existing readings could have been recorded incorrectly. They answer different questions.

Three readings use the installed lanes. The fourth, `stored_vector_q[127]` at 142, would require an **extra probe** and arrives one clock after report 141. You could use it for a later diagnosis if you recorded it. It cannot supply a result at the original deadline. Select that reading to compare the two possible histories at 142.

## Why the three marks tell different stories

The hypothesis here is that a single mark was misrecorded. Keep every recorded payload unchanged. The words in the table are in VCD order, bit 2 first. Each row uses a different physical lane.

| Sample | Presence | Payload | Lane for launch 14 | If this mark could be high |
| ---: | :---: | :---: | ---: | --- |
| 14 | `110` | `001` | 0 | A high mark would deliver 1. That could explain Known but would also require Alarm. |
| 45 | `010` | `x0x` | 2 | The unobserved payload can be 0. This permits a known clear. |
| 141 | `100` | `1xx` | 1 | A 0 at the final opportunity also permits a known clear. |

The low mark at 14 normally makes that payload irrelevant. If you instead hypothesize that the mark was high, the stored 1 must be respected. Only the two later marks can explain the full altered flag word in this local test. Rechecking the flags alone cannot determine which mark, if any, was recorded incorrectly.

[Read the two concrete AnTT checks](verification.md#checking-the-900-edge-opentitan-trace). The first proof rules out every other single coordinate without a native extension. The second constructs full histories for all three alternatives and checks reset, warmup, alignment and all four flags using the native `nat` extension. Use WireWitness 0.8.0 or later. Confirm that `ww scan --help` lists `--single-flips`. To replay a [0.7.0 gallery](https://github.com/nazeeh111/WireWitness/releases/tag/v0.7.0) archive with its original evidence, omit `--single-flips`.

## Replay both captures

Download **flag-lab.zip** under **Evidence**. It contains both VCDs, the original RTL and notices, the monitor, and the scan evidence. Use [WireWitness with the pinned EDA suite](install.md). Run the following inside the unpacked directory. For a wheel installation, replace `ww` with `wirewitness`. For a checkout or the Linux archive, use the full path to its `ww` launcher.

```sh
ww qualify project.json --replay evidence
for capture in marked changed
do
  ww scan project.json "$capture.vcd" --from-qualification evidence \
    --tap-bus capture.probe --present-bus capture.present --report-bus capture.flags --single-flips \
    --clock capture.clk --reset-net capture.rst_n --skip 1 --anchor reset \
    --at 14 --replay "$capture"
done
```

Use `-o "view-$capture"` in place of `--replay "$capture"` for new HTML reports. From a checkout use `python3 -B tools/check_scan.py` to check the embedded files, replay both experiments and reproduce the entire page including its four AXI scans.

The [simulation](../integration/erasures/qualified/flag_pair.sv) drives four histories through both filters. Two reproduce the original recording with opposite values at launch 14. Two more reproduce the altered report by raising just one presence bit each, completing the corresponding X payload to zero. It compares every marked tap and all four flags at 900 edges per history. The DUT outputs must agree before and after each edge within each run. Enable was unrecorded, so the test sets it low every fourth clock. It never drives the intentionally altered flag into the monitor.

| What is being counted? | Result on the original 900 samples |
| --- | --- |
| Event verdicts using the entire input recording | 394 clear, 364 high, 142 ambiguous |
| Delivery by launch | 673 received, 100 lost, 127 still in flight |
| Flag words by reporting edge | 134 warmup, 348 clear, 319 high, 99 missing |

These counts answer different questions. A late launch can already be known from a direct reading. Delivery counts only launches whose final tap is inside the recording. One fully lost launch fell before the first owed event. The first deadline is 134 because the monitor skips seven launches and reports each subsequent event 127 clocks late.

## Check your own installation

Use a [qualified pipeline monitor](qualify.md). Record the probe and presence vectors in physical lane order and a separate four-bit bus. In a testbench with the installed wrapper, declare

```systemverilog
wire [3:0] flags = {ww_valid, ww_known, ww_alarm, ww_sticky};
```

Sample immediately **before** each rising edge. A high mark must guarantee a truthful binary value. Mark a dropped copy low. The plant and monitor must share the sampled reset. Select a single uninterrupted epoch with `--skip N --anchor reset`, where the last skipped rising edge had reset asserted. The next edge is sample 0. An asynchronous pulse missed by the capture can invalidate the model.

Use the scan command above with your own paths and a fresh output directory. `--from-qualification` replays the saved pin mapping, schedule, monitor bytes and native evidence. The report bus is optional. Omitting `--report-bus` still diagnoses events and delivery. `--at` is a launch index. The flag check always covers the full recording even when the viewer limits the event evidence to a shorter prefix. Selecting a lane or flag word marked **After cutoff** extends that prefix to the selected edge.

## Interpret a machine-readable result

Use `--json` and inspect `flag_audit.status`. The command can succeed when it has reproduced a mismatch. The outer `status` concerns the taps alone.

| Flag status | Meaning |
| --- | --- |
| `match` | Every recorded flag word was complete and uniquely predicted from the inputs and preceding reports. This includes warmup. |
| `compatible` | At least one history fits. A report was partial or some prediction admitted multiple words. |
| `mismatch` | No history fits through `first_mismatch.sample`. Compare `observed` with `expected` and inspect `source` when the report was due. |
| `inconsistent_inputs` | The taps conflict with one another or their reset values. There is no prediction for the original recording. Single-bit trials still have to fit the flags. |

X and Z in the recording are unavailable observations of two-state levels. The event verdict uses only definitely present binary readings. The report check tries both possibilities for an unknown presence mark. If delivery is chosen, a recorded payload still constrains the value. A high mark with a missing payload can therefore require Known without determining Alarm. Unknown flag bits are wildcards.

`timeline.csv` shows `reported_flags` and the words possible **before** looking at the current flag word. An empty prediction field after the first conflict means that comparisons stopped. Sticky records earlier alarms, excluding the current edge. A partial word can leave both entering sticky values possible. Each new report can narrow that set.

For a failure, read `first_mismatch.reports.start` through `first_mismatch.sample`. If `needs_reset` is false, this is the shortest contiguous suffix of reports at that failure that rules out both entering sticky values, holding all tap evidence fixed. It need not be a smallest set of individual bits. If `needs_reset` is true, an entering sticky of one could explain the prefix. The observed reset excludes that explanation.

## Find every single-bit explanation

Add `--single-flips` to the report check. Each alternative reverses one recorded zero or one at one acquisition. Reversing a low mark to high makes its recorded data binding. The clock, reset, wiring, pin ages and schedule stay fixed. X and Z may be completed but never count as changes. Two samples of a held signal are two acquisitions. A persistent hardware fault may affect many of them.

Inspect `flag_audit.single_flips`. A `checked` result gives the complete `count` for this model, totals by field and up to 12 examples in sample order. Zero means no single allowed reversal can explain the whole trace. `not_needed` leaves the count null when the original capture fits. No VCD or event verdict changes. Each alternative is a separate hypothetical acquisition.

In `timeline.csv` the hexadecimal masks `flip_report`, `flip_present` and `flip_probe` locate **all** alternatives. Bit zero is the least significant bit. For example, sample 45 has `flip_present=0x4`, identifying physical lane 2. Sample 141 has `flip_report=0x4` for Known and `flip_present=0x2` for physical lane 1. Each set bit would work on its own. Empty fields mean no search ran.

### When the taps themselves disagree

A single bad acquisition can break several pairwise comparisons of the **same** launch. Group the readings by launch before counting conflicts. If two different launches contradict their taps, no one acquisition can repair both. When there is just one conflicting launch, test its probe and presence bits against all the remaining readings, including the flags.

In a [test using the recorded VCD](../tests/test_flag_audit.py), reversing probe lane 0 at sample 7 first conflicts with a later copy at 38. Report 134 leaves two one-bit explanations, both at sample 7. Either the payload or its presence bit could be wrong. If the same kind of disagreement occurs between samples 776 and 807, report 903 falls outside the capture. Either site could be wrong, giving four explanations. The [native run](https://github.com/nazeeh111/WireWitness/actions/runs/52047301280) also tests readings from reset and launches skipped during warmup.

In a probe or presence example `source` is null for reset padding. `report` is null when the launch has no deadline inside the trace. In a flag example `report` always identifies the recorded word, including during warmup. `source` is null for a warmup flag.

[Compare the three algorithms](../benchmarks/scan/flips.md) or [inspect the two-pass proof](verification.md#explaining-the-discrepancy-with-one-recorded-bit).

[Native Rattle checks](../src/wirewitness/flag_audit.py) cover the distinct reading and flag transitions submitted by the host. [AnTT](verification.md#checking-a-partially-recorded-reporter) establishes the abstract completion and prefix rules. Wire names, timestamps, grouping into launches, traversal and the connection to installed hardware still need independent scrutiny. A matching capture establishes agreement on these samples only.
