# WireWitness

[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](pyproject.toml)
[![Verify](https://github.com/nazeeh111/WireWitness/actions/workflows/verify.yml/badge.svg)](https://github.com/nazeeh111/WireWitness/actions/workflows/verify.yml)
[![Studio](https://img.shields.io/badge/studio-offline%20demo-78e4ca.svg)](https://nazeeh111.github.io/WireWitness/)

**WireWitness compiles FPGA debug monitors from RTL, a Boolean event and a budget.** Find the cheapest signals that settle the question, trade probes for memory or delay, and export synthesizable SystemVerilog. When the observations cannot decide, compare two legal executions that look identical but require opposite answers.

[**Try the probe planner**](https://nazeeh111.github.io/WireWitness/allocation.html) · [**Test a trigger with one pin**](https://nazeeh111.github.io/WireWitness/trial.html) · [**Get the Linux archive**](docs/install.md#linux-download-with-native-checker) · [Bring your RTL](docs/projects.md) · [Proof guide](docs/verification.md) · [Benchmarks](benchmarks/README.md)

[![A missing input at sample 1 allows either 1011 or 1111. A single wire reads that bit again at sample 3.](docs/media/allocation.svg)](https://nazeeh111.github.io/WireWitness/allocation.html)

Built by [Nazeeh Abdul-Hadi](https://nazeeh111.github.io/).

## Recover a missing sample in two minutes

An OpenTitan filter needs five consecutive highs. Your trace lost one input reading before a falling edge. Did the pulse get within one clock of passing?

1. [Open the two recordings](https://nazeeh111.github.io/WireWitness/allocation.html). With public pins alone, both a two-clock pulse and a four-clock pulse still fit at the end of the capture.
2. Select **Recover the missing bit with Age 2**. An existing history register exposes sample 1 again at sample 3. The bit was high. When the input falls at sample 4, the answer is certain.
3. Give the monitor **one data bit**. See why it now needs two extra wires. Inspect the histories a cheaper monitor would confuse, then download the RTL, both recordings and the evidence.

[Learn the workflow](LEARN.md) · [Latest release](https://github.com/nazeeh111/WireWitness/releases/latest) · [Check the proof bytes](replay/README.md) · [Install or build](docs/install.md)

The [probe planner](docs/allocation.md) finds four minimum-price choices. The monitor assumes intact inputs. The missing reading is in the recording. [Native Rattle](kernel/src/main.rt) checks the evidence for the reported price intervals. [AnTT proofs](docs/verification.md#pricing-probes-against-data-memory) establish the underlying arguments and check five small scheduled monitors down to their decoded case tables. Both tools come from [Anthropic's Rattle project](https://github.com/anthropics/rattle).

## Can two readings test the trigger?

[**Run the five-clock experiment**](https://nazeeh111.github.io/WireWitness/trial.html). A full mailbox should reject the final write. Its trigger ends high. An incorrect trigger that fires one cycle early gives you exactly the same bit.

Select **Read after edge 4**. A low followed by a high takes the count from 6,912 possible programs to **six**. All six behave correctly for every finite binary history. [AnTT proves](docs/trial.md) that one sticky reading can never suffice and five clocks are necessary, within the specified 13,824-program family. [Icarus checked every member](docs/evidence/conformance.json). Download the included testbench to try the two monitors yourself.

## How can one working probe every clock still miss the pulse?

[**Try the pulse lab**](https://nazeeh111.github.io/WireWitness/loss.html). A denied request at sample 4 leaves two copies, one at 5 and another at 6. Change which tap is missing at sample 6. The same recorder width can now hide the request completely. The lab shows two compatible histories, the missed alarm and four individual readings that would settle the question. Look at **Known** at sample 9. [Generate the monitor](docs/qualify.md) to distinguish a missing result from a clear one, even when both copies disappear.

The [pipeline compiler](docs/pipeline.md) finds existing copies in the RTL and prices groups of taps, including overlapping groups. With one flagged loss per event, the example needs a probe budget of **18 at 15 data states** or **7 at 16 states**. Try the [127-clock JPEG and CORDIC study](integration/transport/README.md) for larger designs.

[**Move the limit by one state**](https://nazeeh111.github.io/WireWitness/deep.html) on a 128-stage OpenTitan filter. With a 127-clock deadline and one missing copy per event, a later tap saves **31 flip-flops**. The [installed comparison](integration/erasures/deep/README.md) includes a reset that silently breaks delivery, three Yosys induction checks and unconstrained iCE40 estimates. Download the two installations and replay them locally. WireWitness also offers [a qualified monitor with one shared RAM](integration/erasures/qualified/word.md). It keeps three taps and cuts the full design from 490 to 270 logic cells in the iCE40 study.

## Can I trust this trigger?

[**Inspect report 141**](https://nazeeh111.github.io/WireWitness/scan.html#flags). A 900-edge OpenTitan capture says the input was known to be low. All three opportunities to observe it were marked missing. We deliberately flipped one flag. **Could a different bit explain the very same recording?**

Select each of the three explanations. Either of two presence marks could be wrong, as could Known. The direct mark cannot explain it alone. There was a 1 behind that mark, so accepting it would also require Alarm. Download `flag-lab.zip` under **Evidence** to [replay the two recordings](docs/flag-audit.md) or run `ww scan --single-flips` on a qualified capture. The search preserves the original recording and checks every proposed reversal against the full history.

## Compile your first monitor

For a browser-only tour, [open the studio](https://nazeeh111.github.io/WireWitness/) or run `python3 ww studio --offline studio.html`. The file contains six recorded projects, their RTL, waveforms and downloadable evidence. New compilations run locally.

For checked results, [install](docs/install.md) Python 3.10+, Yosys, Z3, Icarus Verilog and the native checker. Use the OSS CAD Suite release named in that guide, and put its `bin` directory on `PATH`. Ubuntu's Yosys 0.33 package can finish `./ww inspect lab/project.json` and still stop `./ww build lab/project.json --explore -o trial` with `Original module or effective parameters changed`. The [Linux x86-64 archive](https://github.com/nazeeh111/WireWitness/releases/latest) includes the checker. The Python host has no third-party runtime dependencies.

A source clone can already run `python3 ww studio --offline studio.html`. `./ww doctor` exits with status 1 while the native checker is missing. The commands below need that checker. After the EDA tools are on `PATH`, the same mailbox project can be built unchecked with `--explore`. Run these commands in the archive or checkout root with fresh output paths.

```sh
./ww doctor
./ww init lab
./ww sweep lab/project.json --through 2
./ww build lab/project.json --delay 1 --full-model --synth -o result
./ww verify lab/project.json result --delay 1 --full-model
```

The mailbox costs two extra probes at delay zero and none after one clock. Open `result/report.html` to inspect the histories, probe prices, HDL and proof. To edit the design locally, run `./ww studio lab/project.json`. [The project format](docs/projects.md) explains how to set a clock, reset, event, assumptions, observed signals and candidate prices. Treat RTL and EDA inputs as trusted local code.

To reproduce the filter experiment and change the budget without searching again, run

```sh
./ww allocate integration/filters/marginal.json --history 4 --delay 0 --synth -o build/plans
./ww allocate integration/filters/marginal.json --replay build/plans --data-bits 2
```

Open `build/plans/report.html` and set **Data bits** to 2. The three-state monitor buys one wire. [Scan the packed bus](docs/allocation.md#use-the-hardware-and-the-captured-bus) to see which reading resolved the pulse. The [installed comparison](integration/filters/installed.md) shows why a cheaper probe plan can still occupy the same number of logic cells.

## How much hardware will the trigger cost?

[Compare six simulated writes](https://nazeeh111.github.io/WireWitness/state.html). At sample 6 the controller offers the same 78 bits in every run. They stay identical through sample 9. Select **B** and **F**, then **Inspect write**. Only F queued another write at 5. The six future alarm strings are distinct, so any two-bit encoding fails. A [six-state implementation](integration/axil_write/delay-family.md) fits in three data bits plus startup and sticky.

On the [AXI-Lite write controller](integration/axil_write/payload.json), immediate detection costs five additional probes. Waiting one clock brings the price down to two. A scope that needs the alarm **exactly 128 clocks late** must remember outstanding writes. WireWitness infers that at least two quiet samples separate reportable writes and [packs the delay into short blocks](docs/pulse.md).

```sh
./ww horizon integration/axil_write/payload.json --lookback finite \
  --implement 128 --pulse-block 3 --synth --timeout 480 -o build/late
./ww horizon integration/axil_write/payload.json --replay build/late --timeout 480
```

The information minimum is **71 data bits**. Requiring independent codebooks spanning at most three clocks raises it to **86**, which this implementation achieves. A longer block can save bits while costing far more logic.

| Installed on an iCE40 HX8K | Logic cells | Embedded RAM |
| --- | ---: | ---: |
| Original write controller | 83 | 0 |
| With a hand-written shift register | 225 | 0 |
| With generated three-sample blocks | 183 | 0 |
| With a hand-written ring buffer | 109 | 1 |
| With a [generated ring buffer](docs/ram.md) | 108 | 1 |

These [place-and-route estimates](benchmarks/residual/hand.md) use the same event, three monitor pins and 128-cycle delay. To try the RAM design, replace `--pulse-block 3` with `--delay-ram` and use a fresh output directory. The generated ring uses one fewer cell than the hand ring but has a lower median timing estimate. The [raw comparisons](benchmarks/residual/) include LUT counts, simulations, timing estimates, search limits and examples where compression hurts.

## Choose the question

| I want to… | Start here |
| --- | --- |
| Trade one more probe for fewer data states | [OpenTitan planner](https://nazeeh111.github.io/WireWitness/allocation.html) · [`ww allocate`](docs/allocation.md) |
| See why a missing beat became certain four clocks later | [Replay a VCD](https://nazeeh111.github.io/WireWitness/scan.html) · [`ww scan`](docs/scan.md) |
| Tolerate flagged losses and audit the recorded bus | [Pulse lab](https://nazeeh111.github.io/WireWitness/loss.html) · [`ww allocate --pipeline`](docs/pipeline.md) |
| Check a recorded trigger against its inputs | [Find the flipped Known bit](https://nazeeh111.github.io/WireWitness/scan.html#flags) · [Audit a VCD](docs/flag-audit.md) |
| Test a mailbox trigger with two sticky readings | [Five clocks](https://nazeeh111.github.io/WireWitness/trial.html) · [Proof and scope](docs/trial.md) |
| Check a transcript without Yosys or Z3 | [`ww replay closed.ww`](replay/README.md) |
| Find the next reading to retrieve from this same run | [`ww diagnose` and `ww resolve`](docs/readings.md) |
| Decide what can still be reported with too few probes | [Possible and certain outputs](docs/guards.md) |
| Trade history and latency against probe cost | [Explore every deadline](https://nazeeh111.github.io/WireWitness/horizon.html) · [`ww horizon`](docs/horizon.md) |
| Prove a million more samples still won’t help | [FIFO experiment](https://nazeeh111.github.io/WireWitness/memory.html) · [`ww track`](docs/tracking.md) |
| Decide whether a second trace wire saves a register | [Eight SERV purchases](integration/serv/menu.md) · [Compare readings](https://nazeeh111.github.io/WireWitness/horizon.html#handoff) |
| Share a narrow observation bus across events | [PicoRV32 transfer](https://nazeeh111.github.io/WireWitness/channel.html) · [`ww encode`](docs/channels.md) |
| Install a trigger and read back the trace | [WBScope walkthrough](integration/wbscope/README.md) |
| Compare equally priced designs after synthesis | [`ww variants`](docs/variants.md) · [Worked examples](docs/examples.md) |

## What a check means

The paired Linux distribution includes a [confined Rattle checker](replay/README.md). A successful return is tied to the complete bytes it read, including every price, witness, observation list and detector in a joint claim. [Both AnTT kernels](docs/evidence/mailbox-stream.json) independently checked the archived mailbox transcript, the literal monitor under a small grammar and the five-edge test. Check just the bytes with `./ww replay result/closed.ww --json`. Use `./ww verify` to bind them to a project.

A collision forces every exact observer to distinguish that pair of legal executions. One pair can eliminate a whole family of proposed probe sets. With [`--full-model`](docs/verification.md#one-theorem-for-the-detector-and-its-price), a joint check can tie the circuit, detector, observations and minimum price to one problem. A claim about probe price alone says nothing about minimum mapped area.

**Research preview.** The model is single-clock and two-state. `build` checks a stated window. `track` can cover every legal finite run from reset. A search limit leaves the question open. RTL elaboration, capture readers, signal naming and the host construction of proof questions remain trusted. Yosys SAT, ABC PDR, simulation and placement are separate checks. No physical board results are claimed.

[Check a captured trigger in AnTT](docs/verification.md#checking-the-900-edge-opentitan-trace). One edited Known bit contradicts the taps. [Three different single-bit changes](docs/flag-audit.md#find-every-single-bit-explanation) could explain the resulting trace. A local proof excludes other positions without native extensions. A second proof uses native `nat` to construct histories for all three across 900 edges and 766 deadlines. Run `make flag-proof` to check both.

[Proof sources and assumptions](docs/verification.md) · [Architecture](docs/architecture.md) · [Related work](docs/research.md) · [Engineering record](docs/decisions.md) · [Earlier tracker pricing correction](docs/projects.md#probe-pricing-correction-in-030)

## Reproduce and contribute

Use `make test-all` for the native, EDA and interface tests, `make check-tour` for gallery downloads and `make check-logic` for both AnTT kernels. Use `make allocation-compare` to [recheck all 86 external MeMin proposals](benchmarks/allocation/README.md) against their RTL, and `make allocation-proof` for the five scheduled monitors. For delayed copies, `make pipeline-proof` and `make erasure-proof` check the [price and exported monitor equations](benchmarks/pipeline/README.md) in nine small examples. [Reproduce the benchmarks](benchmarks/README.md) or [run the concrete AXI proofs](docs/pulse.md). Small reproductions of slow proofs, unsupported cells or unexpected mappings are especially useful.

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Apache-2.0](LICENSE) · [Third-party notices](NOTICE)
