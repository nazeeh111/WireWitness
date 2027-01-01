# Which reading justifies the next clock?

[Explore the recorded run](https://nazeeh111.github.io/WireWitness/phase.html) · [Compare budgets](../benchmarks/trial/phase.md) · [Check the proof](#why-23-clocks) · [Use another design](identify.md#use-a-different-design)

A broadcaster sends an AXI Stream beat to two sinks. You want an alarm when sink 0 accepts while sink 1 has data but stalls. A replacement trigger passes the only comparison in your recording. How soon can you know everything it does on its four pins?

## Read the traces

For offline use, open `docs/phase.html` from your distribution in a browser.

1. Open the [interactive report](https://nazeeh111.github.io/WireWitness/phase.html) and choose **Capture only**. At edge 39 sticky was high. Since reset the probe words were `0000`, `0000` and `1101`. At least one of the two distinct words fires. Neither is individually certain. Each of three possible assignments to this pair leaves 14 other bits free, giving **49,152 possible alarms**.
2. Select `0111` in the alarm table. It takes you to **edge 13 of the proposed test**. The example waveforms disagree there. A question mark denotes a requested reading.
3. Choose **With readback** and select `0111` again. The direct reading is high. Both sinks were ready, only sink 0 had data and the specified alarm was low. The trigger fires on `0111` as well as `1101`. Select `1101` to find the other high at edge 16.
4. Open **Why at least 23 clocks?** and select **Phase change**. At edge 22 the test has earned 44 units, used 11 direct samples at two units each and has no reserve left. The score is 22. **Last edge** shows 47 earned, 24 spent and a score of 23.

The displayed word reads `valid1 valid0 ready1 ready0` from left to right. Each direct reading samples alarm just before a rising edge. Sticky includes that edge and is read after it. The score is a calculation on the test, independent of the readback values. Only enabled readings constrain the alarm.

## Reproduce the experiment

Use a fresh [Linux archive or built checkout](install.md#linux-download-with-native-checker) and the pinned OSS CAD Suite. Run these blocks in order from its root, in one Bash shell. Keep every run's files together. The [test source](../integration/fanout/README.md) uses the original ZipCPU broadcaster, two short FIFOs and a constant payload.

```sh
set -eo pipefail
python3 -B integration/fanout/study.py --stage broadcast/src
project=broadcast/src/project.json
./ww trial "$project" --keep-pins --drive-limit 0 --only sticky@39 \
  --experiment broadcast/capture -o broadcast/trial
```

The original reference test takes 54 clocks. Only its sticky comparison at 39 is enabled for this capture. No optimality claim attaches to those 54 clocks. Substitute the generated faulty monitor in Icarus.

```sh
iverilog -g2012 -s ww_trial -o broadcast/capture/trial.vvp \
  broadcast/trial/instrumented.sv broadcast/capture/fault.sv broadcast/capture/experiment.sv
(cd broadcast/capture && vvp trial.vvp +waves)
./ww trial-diagnose "$project" broadcast/trial broadcast/capture/trial.vcd \
  --tighten -o broadcast/plan
```

Expect `AMBIGUOUS`. Open `broadcast/plan/report.html`. The follow-up needs 16 readings in 23 clocks. The previous drive took 25 clocks and the previous lower bound was 20. Use the issued test with **the same device**.

```sh
iverilog -g2012 -s ww_readback -o broadcast/read.vvp \
  broadcast/trial/instrumented.sv broadcast/capture/fault.sv broadcast/plan/readback.sv
vvp broadcast/read.vvp > broadcast/answers.txt
./ww trial-diagnose "$project" broadcast/trial broadcast/capture/trial.vcd \
  --readback broadcast/answers.txt -o broadcast/learned
./ww trial-diagnose "$project" broadcast/trial broadcast/capture/trial.vcd \
  --readback broadcast/answers.txt --replay broadcast/learned
```

Expect `IDENTIFIED` with highs at decimal 7 and 13. `broadcast/learned/recovered.sv` implements this table. The original drive and answers are bound to the capture bytes, project, requested allowance and exact test. The response header selects the issued schedule. The reader still checks every edge number, channel, word and binary answer.

### Can three more direct readings help?

```sh
./ww trial-diagnose "$project" broadcast/trial broadcast/capture/trial.vcd \
  --tighten --raw-budget 15 -o broadcast/faster
```

| Direct allowance | Direct used | Sticky used | Minimum clocks, including reset |
| ---: | ---: | ---: | ---: |
| 12 | 12 | 4 | 23 |
| 13 | 13 | 3 | 21 |
| 14 | 14 | 2 | 20 |
| 15 | 15 | 1 | 19 |
| 16 | 15 | 1 | 19 |

These five rows use the same recorded bit and [controller](../integration/fanout/graph.json). The extra three direct readings save four clocks. A sixteenth saves nothing. Reuse the same `--raw-budget` when returning answers. Each schedule needs its own readback. [The complete comparison](../benchmarks/trial/phase.md) includes all retained sites and their budgets.

## Replay the downloaded ZIP

Choose **Save ZIP** in the [published report](https://nazeeh111.github.io/WireWitness/phase.html). After the first block, put this download at `broadcast/diagnosis.zip`. The archived [waveform](../integration/fanout/capture.vcd) omits the volatile Icarus timestamp. It therefore has a different digest from most fresh simulations. Use its [matching responses](../integration/fanout/readings.txt).

```sh
unzip -q broadcast/diagnosis.zip -d broadcast/download
./ww trial-diagnose "$project" broadcast/trial integration/fanout/capture.vcd \
  --readback integration/fanout/readings.txt --replay broadcast/download
./ww replay broadcast/download/closed.ww --json
```

The first check reimports the design and reconstructs the proof obligations and files. The second checks just the transcript. Neither requires rerunning the Z3 price search. The [lab test](../tools/phase_lab.py) installs a failing Z3 stub on replay and rejects a rehashed fee change. Preserve the original evidence and use a fresh output path for each new test.

## Why 23 clocks?

The unknown object is a fixed Boolean table. The all-high table and every table with just one bit cleared still fit the high sticky measurement. Follow any exact adaptive test on the all-high table. For each word there must be a reading distinguishing that table from the one with just that word cleared. One reading cannot distinguish two such deletions. This forces **16 readings on one possible run**, which gives a lower bound on the worst case.

A sticky reading can isolate a word here only if that word appears on the first active edge after a reset. A different earlier word would already have set the latch on both tables. Only `0000` through `0011` are possible first words. The other 12 require a direct sample. The issued test attains both minima. Its four reset segments have 1, 1, 1 and 16 active edges.

For the clock bound, give each free word a price. Keep a reserve based on controller state and whether the current segment has seen only forced zeros. Change the reserve rule once, when the word `1111` earns credit. A later reset clears the latch and starts a quiet segment while retaining the credit. A skipped occurrence on a dirty segment earns nothing.

The price checks enforce two facts. The score rises by at most one per clock, starting from zero before reset. Every successful test on the all-high branch must earn the sum of the prices, 47. Even spending the entire budget of 12 direct reads at two units each leaves **47 − 24 = 23**. Searching for a drive and establishing the lower bound are separate calculations. [The general argument](identification-proof.md#two-phase-prices) explains the inequalities.

## How far does the evidence reach?

| Layer | What to check |
| --- | --- |
| Native Rattle | [The finite questions](../src/wirewitness/trial_anchor.py) check ordinary and quiet moves, each price and the total. Both programs check the evidence. The Python host binds the questions to the imported design. |
| Native AnTT | [The lower bound](../theory/broadcaster/Lib.antt) covers the 188 labeled transitions and the positive sticky observation. [The matching decoder](../theory/instrument/Lib.antt) checks connectivity, cost, exact recovery and the serialized command and response rows. [Both kernels](https://github.com/nazeeh111/WireWitness/actions/runs/53042200071) checked the selected statements. |
| Linking the files | [The comparison](../tools/check_broadcaster.py) matches 30 rows of levels, 16 prices, the selected drives and the ZIP's 1,279 command bytes and 384 bytes of replies. The outer framing is pinned by hash. Icarus separately regenerates the capture and checks the recovered implementation. |
| Original RTL | [ABC PDR](../integration/fanout/refine.py) checks every binary continuation of the constant-payload wrapper after an initial sampled reset. It checks all 240 state and input choices, visible user outputs, the four probe pins, valid, alarm and the pre-edge sticky state. The [Linux run](https://github.com/nazeeh111/WireWitness/actions/runs/53064377155) also rejects one wrong transition and removal of the extra hit. |

Run `python3 -B tools/phase_lab.py --pdr` for the hardware and ZIP checks or `make recovery-study` for both controllers and the independent searches. `make check-logic` runs both AnTT kernels with the [pinned tools](install.md#community-bootstrap).

The proofs assume reliable sampling, a shared reset, an unchanged device and no feedback from the monitor. AnTT reasons over an explicit graph and a decoded prior. The RTL importer, VCD reader, HDL semantics, EDA tools, device identity and physical timing remain external. The result concerns the fixed wrapper and control pins. It does not cover arbitrary payload wiring, an independent monitor clock or a board.
