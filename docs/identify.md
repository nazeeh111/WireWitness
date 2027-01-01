# Learn a trigger from a partial capture

[See a completed recovery](recovery.md) · [Try the four-port arbiter](https://nazeeh111.github.io/WireWitness/drive.html?case=grant-boolean) · [Source and license](../integration/arbiter/README.md) · [Why the bounds hold](identification-proof.md) · [Measurements](../benchmarks/trial/identification.md)

You can read the sticky status of an unknown trigger. You know which signals feed it. Does it fire only when port 0 holds an unacknowledged grant?

The test below uses a real round-robin arbiter and an intentionally wrong monitor. The first capture looks perfect, even though the monitor fires on **two** ports. You will recover its behavior without giving the diagnosis tool the monitor source.

| What you have | What you can conclude |
| --- | --- |
| Both scheduled sticky readings, low at 10 and high at 11 | Only the intended alarm fits. |
| Only the high at 11 | 1,023 tables fit. Ten more readings are necessary in the worst case. |
| Only the low at 10 | Two tables fit. One more sticky reading over three clocks settles it. |

A **table** assigns one alarm bit to each legal connector word. Different gates or source text implementing the same table count once. The browser lets you remove observations from the reference response. The steps below use the actual values from Icarus.

## 1. Capture a passing fault

Use a [Linux distribution or built checkout](install.md#linux-download-with-native-checker) with both native programs and the pinned CAD tools. Start at its root with unused output paths. The example needs no board. Run the blocks in order in the same shell.

```sh
project=integration/arbiter/trial.json
./ww trial "$project" --keep-pins -o evidence --experiment capture --omit sticky@10
iverilog -g2012 -s ww_trial -o capture/run.vvp \
  evidence/instrumented.sv capture/experiment.sv capture/fault.sv
vvp capture/run.vvp +waves
```

Expect `EXPERIMENT MATCH steps=11 reads=1`. This means just the enabled comparison passed. The generated bench writes `trial.vcd` in the current directory. Preserve this file for replay. Keep experimental outputs beside the evidence directory. Even one extra file or subdirectory inside the bundle changes its inventory.

The original `evidence/trial.sv` still tests both readings. The two files in `capture/` are outside that bundle. Repeat `--omit` to disable more scheduled checks. To keep a short list instead, use `--only sticky@11` here. The options are mutually exclusive. WireWitness constructs a fault for the first omission, or the first scheduled reading if none were omitted. To test another implementation, replace only `capture/fault.sv` with a trusted `ww_monitor` that has the same ports, reset and sticky behavior. Use that same monitor for every follow-up.

## 2. Ask what the dump determines

```sh
./ww trial-diagnose "$project" evidence trial.vcd -o next
./ww trial-diagnose "$project" evidence trial.vcd --raw-budget 9 -o faster
```

The first report says **AMBIGUOUS**. `next/maximum.sv` and `next/without.sv` agree on the evidence and disagree on the first proposed test. The reference also fits. You may inspect the direct alarm in this simulation's VCD, but the diagnostic model uses only the enabled comparisons. It cannot assume a hidden signal was available on a real connector.

Read a pin word as `{grant_valid, grant_encoded[1:0], acknowledge[0]}`. The reset edge has no word. The next ten edges visit

```text
edge     2    3    4    5    6    7    8    9   10   11
word  0001 0000 1001 1011 1010 1111 1110 1101 1100 1000
```

Only those ten words are legal in the reset-reachable model. The sticky bit ORs the alarm values since reset. A high at edge 11 rules out exactly the all-zero table, leaving 2¹⁰ − 1 possibilities. A low at 10 would have excluded every earlier word, including `1100`. That missing sample matters even on a passing trace.

| Follow-up | Total readings | Direct alarm | Sticky | Clocks including reset |
| --- | ---: | ---: | ---: | ---: |
| Separate reset and shortest prefix per target | 10 | 8 | 2 | 28 |
| Default, minimize direct access | 10 | 8 | 2 | 12 |
| Permit one extra direct reading | 10 | 9 | 1 | 11 |

Every path to an active grant crosses an idle word. With all ten answers free, that earlier word could already raise sticky. All eight active words therefore need direct access in the worst case. The defaults use two resets to read the two idle words independently and then continue into active grants. Buying one extra direct reading saves the second reset. These two combined drives meet their clock bounds at the stated allowances.

## 3. Read the proposed sites and recover the alarm

```sh
iverilog -g2012 -s ww_readback -o capture/read.vvp \
  evidence/instrumented.sv capture/fault.sv next/readback.sv
vvp capture/read.vvp > answers.txt
./ww trial-diagnose "$project" evidence trial.vcd --readback answers.txt -o learned
./ww trial-diagnose "$project" evidence trial.vcd --readback answers.txt --replay learned
./ww replay learned/closed.ww --json
```

Expect **IDENTIFIED** and `[8, 12]`. Word 8 is the expected `1000`. Word 12 is `1100`, a grant to port **2** with port 0's acknowledgement low. The two monitors agree on the only enabled reading because the erroneous hit happens before the true hit.

`learned/recovered.sv` synthesizes the unique alarm table on legal inputs. Check it against the same follow-up.

```sh
iverilog -g2012 -s ww_readback -o capture/recovered.vvp \
  evidence/instrumented.sv learned/recovered.sv next/readback.sv
vvp capture/recovered.vvp > recovered.txt
cmp answers.txt recovered.txt
```

This comparison is a simulation. Project replay reconstructs the questions and outputs from the project, original trial and exact capture bytes. Standalone replay checks only the encoded questions in the transcript. [See the proof boundary](identification-proof.md).

## Price two missing AXI samples

On the [AXI Stream register](../integration/axis_scan/trial/README.md), omit the direct alarm before edge 7 and sticky after edge 19. The subshell below puts the second dump inside `partial/` to keep the earlier VCD intact.

```sh
axis=integration/axis_scan/project.json
./ww trial "$axis" -o axis-test --experiment partial --omit alarm@7 --omit sticky@19
iverilog -g2012 -s ww_trial -o partial/test.vvp \
  axis-test/instrumented.sv partial/experiment.sv partial/fault.sv
(cd partial && vvp test.vvp +waves)
./ww trial-diagnose "$axis" axis-test partial/trial.vcd -o axis-plan
./ww trial-diagnose "$axis" axis-test partial/trial.vcd --replay axis-plan
```

Four tables agree on the seven enabled readings. Words `0001` and `1010` are free. Read sticky at the first word after reset, then drive `1100`, `1110`, `1010` and read the last alarm directly. That costs five clocks including reset. A simple charge for isolated readings and setup gives only three. The [distance certificate](identification-proof.md) in `axis-plan/clock.json` uses nine rows to rule out every shorter drive with at most one direct reading.

## Use a different design

- Follow the [trial requirements](drive.md). Keep a fixed connector with `--keep-pins` or use a compatible exact `--from-build`. Use `--family boolean` (the default). The diagnosis concerns a time-invariant combinational function of those pins. The alarm cannot feed back into the plant. State inside the alarm, an unreliable latch, changed reset behavior or a changing device can invalidate the result.
- Reuse a checked trial with `./ww trial "$project" --replay evidence --experiment another --omit sticky@11`. Supply only scheduled `alarm@EDGE` or `sticky@EDGE` sites. Use fresh directories. The [browser download](drive.md#see-the-fault-in-a-minute) combines test and fault in one file. Compile it without a second monitor.
- Supply up to 16 matching VCDs in capture order, at most 32 MiB combined. Each must follow the generated 10 ns schedule and 1 ps timescale. Direct samples occur at 4 ns into a tick, the clock rises at 5 ns and sticky is read at 6 ns. An enable set to zero removes a reading. An enabled X or Z is invalid. A run may end at its first enabled mismatch. Use [`trial-wave`](drive.md#check-the-saved-vcd-against-the-original-test) for a strict comparison with the complete schedule. For an ordinary design waveform, start with [`scan`](scan.md).
- Reuse the **same VCD files, order, history override and direct budget** when returning answers or replaying. Even a timestamp in a VCD header changes its digest. Use `faster/readback.sv` with `--raw-budget 9` throughout for the faster test. The transcript binds the response format to the experiment. The user still establishes that the same physical device was measured.
- A budget below `minimum_direct` gives `within_budget: false` and shows the least sufficient access. The cap applies to the new drive. `clock_optimal` means the proposed length meets the checked lower bound at `clock_bound_at_direct`. A gap leaves optimality open. A bounded ordering search can return a longer valid drive.

## Spend more search on an open gap

If `clock_lower` is below `clocks`, try [`--tighten`](phase.md). It keeps the same inputs and direct allowance. It first looks for a strictly shorter drive. If a gap remains it can ask Z3 for a [two-phase price](identification-proof.md#two-phase-prices). The default uses the earlier planner. The option does not change the reference trial.

The [packed search](../src/wirewitness/trial_packed.py) groups all credited subsets at a controller state, quiet flag and remaining optional allowance into one integer. Each bit names one subset. A masked shift adds one newly earned word to many subsets at once. A non-quiet move that would spend an optional direct reading can also pass without spending it. The algorithm reserves all unavoidable direct readings before starting. It reconstructs a drive by following predecessor bits through breadth-first layers.

This is still exponential in the number of free words. It can decline above 16 free words, 1,024 controller moves, a search horizon of 256 clocks, a conservative 64 MiB layer estimate or 500,000 forward arc visits. Unwinding can inspect these frontiers again. The layer estimate is not a process memory limit. Search exhaustion alone establishes no minimum.

The separate [price search](../src/wirewitness/trial_anchor.py) uses the numerically greatest free word, up to 1,024 moves, and integer coefficients from 0 through 255. Missing Z3, a proposal timeout or a question too large for the optional checker leaves the old bound available. Malformed proposals and failed native checks are errors. If the interval stays open, the upper endpoint is a working drive and a faster one may exist.

When refinement runs, `tighten.json` records the prior interval and an optional new certificate. Each `levels` row lists the state, ordinary levels before and after the distinguished word earns credit, then the two quiet levels in the same order. A null certificate means the previous bound still applies. Replay rebuilds the deterministic drive, validates the saved integers and reconstructs the native tasks without Z3. Returning a readback automatically selects the corresponding drive, including earlier versions. Keep all original project options, VCD bytes and the requested direct allowance identical. The header identifies the experiment, and the reader checks each requested measurement.

## Read the evidence

Open `report.html` to inspect the pin table, compare two possible alarms and trace each forced word back to its measurements. A diagnosis with readback can switch between the original evidence and the combined result. The ZIP contains the diagnosis and its native proof. Preserve the original inputs separately. Replaying an export with a page checks the exact HTML bytes. Older exports and ZIPs without a page remain valid.

The page is omitted if the diagnosis files exceed 8 MiB, either schedule exceeds 8,192 clocks or the combined clocks times the total input and probe widths exceeds 8,388,608. Machine-readable results and hardware remain available. `entry.json` records a changed route or a stronger price. A null certificate in that file means only the route changed. `clock.json` holds a sparse distance proof.

Use `--json` or inspect `report.json`. Row numbers in explanations start at one. Repeated identical observations at the same site count once. For a sticky reading, `words` lists the distinct connector words since the last reset.

| Status | Meaning and evidence |
| --- | --- |
| `identified` | Every legal word is forced. `alarm_words` lists the highs. Behavior on unreachable inputs is unconstrained. |
| `ambiguous` | Each `free` word can be high or low across compatible tables. Those choices can be correlated. `recovery.tests` gives a complete follow-up. |
| `inconsistent` | A positive reading has all its possible causes excluded by negative readings. `conflict` points to the rows. Check the device assumptions and sampling before drawing a hardware conclusion. |

A low rules out every word in its set. A high with a single remaining candidate forces that word. These explanations survive a missing count. Counts and first-test splits are host arithmetic. If a connected group has more than 12 residual positive clauses, the count may be `null`. At most 4,096 distinct readings and a 1 MiB readback are accepted. Exit 0 covers valid ambiguous and identified results, 1 denotes inconsistent measurements, 2 denotes invalid input or a failed check and 3 denotes a resource limit.

The [formal argument](identification-proof.md) explains why, for this unrestricted Boolean family, even a deterministic strategy that changes its questions after each answer cannot reduce the worst-case reading minimum. That conclusion concerns exact identification. Different priors, restricted families and average cost can reward adaptation. The [independent comparisons](../benchmarks/trial/identification.md) include a counterexample.
