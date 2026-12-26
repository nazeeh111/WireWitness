# Can a later tap save 31 registers?

[Try the two capacity thresholds](https://nazeeh111.github.io/WireWitness/deep.html) · [Open the offline report](../../../docs/deep.html) · [Replay its download](replay.md)

Report the raw input of an [OpenTitan filter](../../filters/prim_filter.sv) exactly 127 clocks after launch. Keep reporting even if a recorder loses one copy of each input. A free launch sample and one paid tap cost **one unit and 127 data bits**. Paying four more units brings in a later tap and reduces storage to **96 data bits**. The design needs no memory for presence flags.

This experiment sets `Cycles=128` and `AsyncOn=0` on the unmodified lowRISC RTL. The [source manifest](../../filters/protocol.json) pins the revision, RTL, license and notice. The [project](project.json) observes `filter_i`, regardless of the output bypass setting. The separate [short-filter study](../../filters/README.md) asks about changes to the stored value.

## Run it

From a checkout with the [native checker and FPGA tools](../../../docs/install.md), choose a fresh output directory.

```sh
python3 -B integration/erasures/deep/run.py --out build/deep
./ww allocate build/deep/project.json --replay build/deep/e1 --data-bits 96
```

Open `build/deep/e1/report.html` to query the tradeoff. The script materializes the project beside the checked source, runs and replays the CLI for all four loss budgets, and leaves every installation, simulation, induction script and transcript available for inspection. Run `yosys -s invariant-0.ys` inside `build/deep` to repeat the 96-bit installation proof. The `--compare` option requires the archived `results.json` beside the script. It compares logical results, simulations, native transcript digests and HDL hashes, excluding mapping and resource measurements. It checks the published checker identity against the archived build and every fresh curve against the local executable. Rattle can generate different executable bytes under different memory limits. Both checker identities are printed on comparison.

## What the extra taps buy

Ages 0 and 128 are free. The menu sells age 31 for one unit, ages 31 and 128 for two, and ages 0, 127 and 128 together for four. Repeated signals have one loss domain. Age 128 arrives one clock late. All three observations that can meet the deadline are therefore 0, 31 and 127.

| Missing copies per launch | Data bits | Minimum price | Used ages in physical bit order, LSB first |
| ---: | ---: | ---: | --- |
| 0 | 0–95 | 4 | 127 |
| 0 | 96–126 | 1 | 31 |
| 0 | 127+ | 0 | 0 |
| 1 | 96–126 | 5 | 127, 31 |
| 1 | 127+ | 1 | 0, 31 |
| 2 | 127+ | 5 | 0, 127, 31 |
| 3 | Any | Impossible | Every timely age can be lost |

For an arbitrary budget of `U` data codes, use `floor(log2 U)` in the table. With one missing copy, every capacity below `2^96` fails because erasing age 127 leaves 96 clocks to remember the input from age 31. With two missing copies the floor is `2^127`. The [general lower bound](../../../benchmarks/pipeline/README.md) assumes the source can take either value independently every clock. Phase and sticky state are accounted separately. The emitted reporters use eight phase bits and one sticky bit. Each replay queries **one code below** `2^127` to exercise exact integer handling.

## Check the installation

The native Rattle checker replays the pipeline and price questions reconstructed by the host. A separate [Yosys invariant](invariant.sv) checks the three redundant installations, each combining the exported monitor and flattened instrumented design. Yosys also reads the original source, exposes actual register nets after flattening and runs binary temporal induction. The first edge resets both designs. Input, enable, presence and further sampled resets are arbitrary.

The reference shifts input history and accumulates a separate delivery flag for each launch. At every age stored by the reporter, its bit must equal the original event AND that event's accumulated flag. This equality is inductive even though the reporter stores only the data bit. The proof checks the live filter state and output, phase, valid, alarm and sticky. It includes total loss, where the reporter yields zero while valid can still be high. Inverting the installed presence bus produces a three-step counterexample to the register invariant.

Correct detection requires at least one truthful delivery for each owed launch `u`, at the chosen lane's own time `u + age`. The first owed event is at 7 and the first valid report at 134. The induction covers arbitrarily many sampled edges in the Yosys model with `async2sync`. It is an external solver result for these installations. RTL elaboration, evidence reconstruction and HDL generation still lie outside the AnTT proof.

The [Icarus bench](bench.sv) compares each installation against the original design and an independent input window for 9,300 active edges over 18 reset episodes. It also drives a standalone copy with noise or X on absent lanes. Masks include persistent outages, rotating survivors, 53-launch bursts, random sole survivors and all copies present.

**A missed reset can erase a pulse.** A separate control launches a one at 7 and sees it at 38 on age 31. An asynchronous reset wholly between edges 40 and 41 clears the filter but misses the reporter. The age-127 reading at 134 then overwrites the correct bit with zero. Suppressing that lane retains the one. Stretching reset across edge 41 instead cancels the epoch. Every plant reset must reach a sampled clear.

## Interpreting hardware costs

[Raw Linux record](results.json) · [Pinned run](https://github.com/nazeeh111/WireWitness/actions/runs/51948468242) · [Measured source](https://github.com/nazeeh111/WireWitness/tree/7b5a9ed99602673557ee65c6a4acb8cf45a9b01a/integration/erasures/deep)

| Installed design | FF | LUT4 | Placed logic cells | Cells above baseline | Estimated MHz |
| --- | ---: | ---: | ---: | ---: | ---: |
| Filter alone | 128 | 88 | 218 | 0 | 128.866 |
| One missing, price 1 | 264 | 104 | 363 | 145 | 128.403 |
| One missing, price 5 | 233 | 103 | 331 | 113 | 127.926 |
| Two missing, price 5 | 264 | 104 | 363 | 145 | 121.418 |

At one erasure, increasing the tap budget from one to five saved **31 flip-flops and 32 placed cells**. With two erasures, the third copy restored tolerance at the same cell count as the cheaper one-erasure design. Similar area does not guarantee similar timing. Across three installations, Icarus counted 6,990 valid reports and 2,950 alarms **per design**. All three induction runs closed at length one. The four price curves used 25 native questions in total. The recorded study took 18.891 seconds with a peak child RSS of 104,304,640 bytes.

The study maps all six standalone monitors and independently routes the original filter and all three redundant installations. Yosys and nextpnr target an iCE40 HX8K CT256 at 48 MHz with seed 1 and unconstrained pins. Compare the installed top against the same parameterized original. The installed netlist includes the monitor and excludes external acquisition of the presence flags. Timing is a placement estimate from one seed. No physical FPGA measurement is implied. The resource record gives elapsed time and the largest child-process RSS reported by the operating system.
