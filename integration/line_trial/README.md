# Same wires, eight fewer direct readings

[Protocol](PROTOCOL.md) · [First attempts](first-contact.json) · [Successful runs](contact.json) · [Cross-checks](checked.json) · [Independent answers](oracle.json)

A display controller draws a four-pixel line. You can sample a one-bit alarm just before a rising edge or the sticky OR of all alarms since reset just after the edge. **Changing the question changes which readings are indispensable.** With the same four wires and the same minimum time, one alarm needs eight direct samples. The other needs none.

| Event | Allowed replacement alarms | Wrong alarms invisible to sticky | Direct | Sticky | Total | Clocks |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Request when idle | Conjunction | 3 | 2 | 2 | 4 | 8 |
| Request when idle | Any Boolean | 255 | 8 | 3 | 11 | 28 |
| Request during a pause | Conjunction | 0 | 0 | 2 | 2 | 5 |
| Request during a pause | Any Boolean | 0 | 0 | 2 | 2 | 28 |

Counts are for conformance of a deterministic combinational replacement on legal pin words. Each row attains the minimum direct count, the shortest drive at that allowance, and the minimum total read count across all finite drives. The sticky column describes the selected test. There is no separate minimum-sticky objective. Requests during busy are ordinary test inputs. Whether a request is accepted is a different question.

## Try the harder case

From the repository root with both [native programs and the pinned EDA tools](../../docs/install.md), use a fresh output directory.

```sh
./ww trial integration/line_trial/idle.json --family boolean --keep-pins -o build/idle-line
./ww trial integration/line_trial/idle.json --replay build/idle-line
./ww replay build/idle-line/closed.ww
```

Open `build/idle-line/report.html`. Disable one direct read and inspect the alternative that now passes. Try `pause.json` with a new output directory. The four pins are `req`, `oe`, `busy` and `done`. Both tests use `--keep-pins` so the monitor's physical input domain stays fixed even when the event depends on fewer bits.

**Why eight?** The predicate `req && !busy` includes a request on the completion tick. A request outside busy is the only route to busy, and completion follows busy. The idle alarm has therefore already set sticky before either status can occur. Four combinations of request and enable at each status give eight words that can never change the sticky answer. Flipping the alarm on any subset leaves sticky unchanged. There are 255 nonempty subsets. Each of the eight single-word alternatives forces its own direct sample.

**Why two sticky reads suffice for pause.** One can start, advance, hold and restart the line without making a request while paused. In the Boolean test, read sticky low after edge 27 and high after 28. The low prefix visits all eleven words that should give zero. Only the remaining word can produce that final rise. The shortest walk still takes 28 clocks.

## The first compiler failed all four attempts

[Registration](https://github.com/nazeeh111/WireWitness/commit/f03926061b5bb221204eba3e606639bbbe8edafa) preceded inspecting the target RTL. The [port mapping and input hashes](inputs.json) were [committed separately](https://github.com/nazeeh111/WireWitness/commit/8a41f7382456eba1a7259f9c4fa95b9317d06509). The [first run](https://github.com/nazeeh111/WireWitness/actions/runs/52274787609) checked the registered source tree IDs and native checker digests, independently rebuilt the predictions, then recorded the four attempts in order. A green workflow there means the outcomes were captured. **All four exited 3 without a verdict.** The 100,000-node search budget ran out. No replay was possible on that version.

The original [Project F source](https://github.com/projf/projf-explore/blob/dd212c2e5e0e0d8bdcf93ba077630dbfd49ae708/lib/graphics/draw_line_1d.sv) leaves the coordinate register uninitialized on reset. Control starts idle. The first accepted request overwrites the coordinate. WireWitness must justify forgetting stale coordinates even on states outside the reachable table. The 32-bit state enum contributes many bits that can retain their old values. One large equality question forced the checker to branch across unrelated bits.

The [revised compiler](../../src/wirewitness/trial_reset.py) checks legality once and compares each non-identical output over its own full input cone. It carries the known inactive guard into the split heuristic. The test inputs, RTL, search budget and Rattle programs are unchanged. [The rerun](https://github.com/nazeeh111/WireWitness/actions/runs/52286413385) also rechecked the original combined question in isolation. It still hit the same limit. The separate questions closed in 177 nodes overall with no tree larger than five nodes. Replacing a necessary branch by a leaf failed on each trial.

| Reset projection check | Questions | Free inputs per question | NAND gates across questions | Result |
| --- | ---: | ---: | ---: | --- |
| Original idle / pause | 1 | 39 | 1,455 / 1,456 | Search limit |
| Per output | 39 | 39 | 5,036 | Accepted and replayed |

The split trades a larger description for much smaller proof trees. The NAND counts measure the proof network. No gates were added to the controller by this change. This heuristic can duplicate shared logic and can still fail on individual hard outputs.

## Independent checks and limits

- [The source model](model.py) uses six phases. Idle and completion can start the next line. Positions 0 through 3 hold on pause or advance on enable. [Yosys SAT](induction.py) checks the reset base, induction step and visible outputs of the [relation](line_relation.sv) against the unmodified source. The relation permits any idle coordinate. A witness from undefined initial values visits every phase. A wrong busy prediction must fail.
- [Icarus](simulate.py) exercises the four possible commands and a reset at each of six representatives. Each trace includes a following sample to check the successor. [The original checks](source.json) cover 165 clocks. Each of the four instrumented runs also includes its compiled drive. Status must agree, and coordinates must agree while busy, including pauses, and at completion. The four comparisons total 729 clocks including repeated prefixes and resets. These are simulations.
- [The independent solver](model.py) enumerates 2,147 attainable nonempty prefix word sets per case. It solves covers over all wrong tables for direct and total counts. A [separate search](../../benchmarks/trial/oracle.py) minimizes direct readings then clocks. For the Boolean family it searches against the twelve single flips for a lower bound and simulates the resulting walk against all 4,095 wrong tables. The cube search uses all 54 wrong tables. The comparison checks every reported word, alarm and latched response and counts survivors of each single deletion.
- The [compiler pin order](checked.json), least significant first, is `busy, done, oe, req`. The independent reference uses `req, oe, busy, done`. [Comparison](verify.py) converts by name. Raw logs and the reference table therefore use different word numbers. Each trial has six control states and 24 moves.
- The [AnTT component proof](../../theory/components/Lib.antt) connects the Rattle checker specification to conditional projection laws. It assumes the host correspondence described in [the proof guide](../../docs/trial-proof.md#checking-each-output). It does not certify the Yosys front end or the Python wiring. No physical FPGA was exercised. One prospective design does not predict how often the approach will work elsewhere.

## Repeat and inspect

```sh
python3 -B integration/line_trial/model.py
python3 -B integration/line_trial/audit.py
make line-study
```

The first two commands use Python alone. The first rebuilds the independent predictions. The second checks archived sites, recorded report and transcript hashes, and summary counts. Reconstructing the gate and split-tree counts requires the fresh Linux run. `make line-study` runs the current compiler from scratch with external tools, repeats the negative controls and checks the results against the archive. Use a fresh `build/line`. The archived times are individual end-to-end command durations in nanoseconds on a hosted Linux runner. They are not comparative timing estimates.

To repeat the original failed attempts, use a fresh directory and a Git checkout containing the [frozen commit](https://github.com/nazeeh111/WireWitness/commit/aba85edc68ab3f4bef84b5e15b67dd65c78b7278). The following exports the frozen compiler only. The current harness supplies the registered input files and both installed native executables.

```sh
mkdir build/frozen-line
git archive aba85edc68ab3f4bef84b5e15b67dd65c78b7278 | tar -x -C build/frozen-line
python3 -B integration/line_trial/measure.py --compiler build/frozen-line --out build/first-line
```

[Project F](https://projectf.io/) by Will Green is distributed under the [MIT license](LICENSE). The source header, license and Git blob identity are retained.
