# What does this trigger really detect?

[Open the recorded capture](https://nazeeh111.github.io/WireWitness/recover.html) · [Controller and replacement](../examples/trial/branch_test) · [Proof](identification-proof.md#the-seven-lane-download) · [Results](../benchmarks/trial/entry.md)

Each reset lets a controller start one of seven lanes. Four pins show the lane number, then a calibration code, then a terminal code that persists until reset. The alarm should report `busy`. A replacement passes your only comparison, a high on the calibration code `1110`. What does it do during the rest of the run?

An [independently written monitor](../examples/trial/branch_test/device.sv) stands in for the device in Icarus. Its source goes to simulation and a final hardware comparison. WireWitness receives the controller, connector and enabled measurements.

## Read the report in a minute

For offline use, open `docs/recover.html` from the distribution.

1. Choose **Capture only**. One direct alarm reading at edge 31 leaves 14 of 15 legal words open. Here they can vary independently, so 16,384 alarm tables fit.
2. Select `0000` in the alarm table. Both hypothetical alarms pass the calibration test. Only one fires at `0000`. The proposed drive clears sticky on edge 1 and reads it after edge 2. That reading distinguishes the two.
3. Choose **With readback**. The recorded zero on edge 2 excludes the reference. Select `0111`. Both predicted sticky traces are already high by edge 4. Only the direct alarm reading on that edge exposes the unexpected hit.
4. Select any legal word to see which readings force its value. Eight of the fifteen words differ from the reference. `1111` is unreachable. Save `recovered.sv` for the implementation or **Save ZIP** for the evidence.

The cursor moves through the trace. The stage selector changes which measurements determine the table. Lines show predictions. Dashes on the sample rows mean no reading. If a comparison fails before a rising edge, the run ends without a sticky update on that edge.

## Measure the device

Start at the root of the [Linux distribution or a built checkout](install.md#linux-download-with-native-checker). Use fresh output paths, the pinned EDA tools and one shell. To replay the browser ZIP, start with the first block and skip to [verify the download](#verify-the-download).

```sh
p=examples/trial/branch_test
mkdir seven
./ww trial "$p/project.json" --keep-pins --drive-limit 0 -o seven/trial \
  --experiment seven/run --only alarm@31
```

Repeat `--only` to keep several scheduled readings, or use `--omit` to name the ones to drop. The drive search limit applies to the original reference test. Its length has no optimality claim here. Compile the replacement in place of `seven/run/fault.sv`.

```sh
iverilog -g2012 -s ww_trial -o seven/run/trial.vvp \
  seven/trial/instrumented.sv "$p/device.sv" seven/run/experiment.sv
(cd seven/run && vvp trial.vvp +waves)
./ww trial-diagnose "$p/project.json" seven/trial seven/run/trial.vcd -o seven/next
```

Expect `AMBIGUOUS`. Open `seven/next/report.html`. The follow-up in `seven/next/readback.sv` takes 14 readings, seven direct, over 28 clocks. Each segment tests one lane.

| Clock | Pin word | Action |
| ---: | --- | --- |
| 1 | Reset | Clear sticky and return to lane selection |
| 2 | Lane number, 0 through 6 | Read sticky after the edge |
| 3 | Calibration, 14 | No reading. This word is known high |
| 4 | Lane number plus 7 | Read alarm before the edge |

Every path to a terminal word first passes calibration, so sticky cannot distinguish terminal alarms. Testing each lane number and terminal word in separate reset segments would take 42 clocks. The 28-clock drive meets the [proved minimum](identification-proof.md#the-seven-lane-download) even if you can read the direct alarm more often.

```sh
iverilog -g2012 -s ww_readback -o seven/run/read.vvp \
  seven/trial/instrumented.sv "$p/device.sv" seven/next/readback.sv
vvp seven/run/read.vvp > seven/run/answers.txt
./ww trial-diagnose "$p/project.json" seven/trial seven/run/trial.vcd \
  --readback seven/run/answers.txt -o seven/learned
./ww trial-diagnose "$p/project.json" seven/trial seven/run/trial.vcd \
  --readback seven/run/answers.txt --replay seven/learned
```

Expect `IDENTIFIED`. The recovered monitor fires at 1, 3, 5, 7, 9, 11, 13 and 14. Open `seven/learned/report.html` to compare both stages.

## Check the hardware independently

```sh
sed 's/module ww_monitor /module learned_monitor /' seven/learned/recovered.sv > seven/run/learned.sv
cp "$p/device.sv" "$p/branch_test.sv" "$p/compare.sv" "$p/check.ys" seven/run/
(cd seven/run && yosys -s check.ys)
```

Look for four successful SAT checks. The [comparison circuit](../examples/trial/branch_test/compare.sv) checks the latches after a common reset and preservation of equal outputs on legal steps. The alarms deliberately **disagree** at `1111` with clear inactive. The last check uses the original controller to exclude that word even across arbitrary defined register assignments. Reusing a monitor with another controller can change this domain.

Yosys supplies separate hardware evidence for binary inputs. No physical board was measured. The diagnosis assumes a common sampled reset, the same fixed Boolean alarm, a reliable sticky latch, a known drive and no feedback.

## Verify the download

Extract the browser ZIP beside `seven/trial`. Substitute the actual path to the download.

```sh
unzip diagnosis.zip -d seven/diagnosis
./ww trial-diagnose "$p/project.json" seven/trial "$p/capture.vcd" \
  --readback "$p/readings.txt" --replay seven/diagnosis
./ww replay seven/diagnosis/closed.ww --json
```

The archived experiment removes the volatile Icarus `$date` block before diagnosis. The [capture](../examples/trial/branch_test/capture.vcd) and [bound replies](../examples/trial/branch_test/readings.txt) are checked in. The newly simulated VCD normally has a different digest. Keep each run's VCD and replies together.

Run `python3 -B tools/recovery_lab.py` to verify the original download, repeat the simulation, compare both devices and run the SAT checks and two deliberately wrong variants. The [literal check](../tools/check_lanes.py) compares the command rows, reply rows and entire recovered monitor source against the AnTT input. `make check-logic` runs both kernels with the [community toolchain](install.md#community-bootstrap).

For another controller or several VCDs see [partial captures](identify.md). For a waveform without WireWitness's experiment signals start with [scan](scan.md).
