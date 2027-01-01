# WireWitness

[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](pyproject.toml)
[![Verify](https://github.com/nazeeh111/WireWitness/actions/workflows/verify.yml/badge.svg)](https://github.com/nazeeh111/WireWitness/actions/workflows/verify.yml)
[![Studio](https://img.shields.io/badge/studio-offline%20demo-78e4ca.svg)](https://nazeeh111.github.io/WireWitness/)

**WireWitness compiles FPGA debug monitors from RTL, a Boolean event and a probe budget.** Find signals that settle a question, trade probes for memory or delay, and export synthesizable SystemVerilog. If the observations are insufficient, inspect two legal executions that look identical and give opposite answers.

[**Try the waveform lab**](https://nazeeh111.github.io/WireWitness/phase.html) · [**Plan probes**](https://nazeeh111.github.io/WireWitness/allocation.html) · [**Download**](docs/install.md#linux-download-with-native-checker) · [Bring your RTL](docs/projects.md) · [Proof guide](docs/verification.md) · [Benchmarks](benchmarks/README.md)

[![At edge 13 the recovered trigger fires on 0111 while the reference stays low. At edge 16 both fire.](docs/media/readback.svg)](https://nazeeh111.github.io/WireWitness/phase.html)

## A passing trigger has a second pulse

A replacement alarm passes your only comparison. Sticky went high during a broadcast to two AXI Stream sinks. **49,152 different alarms fit that one bit.** What should you measure next?

1. [Open the recorded simulation](https://nazeeh111.github.io/WireWitness/phase.html). Choose **Capture only** and select `0111`. Two possible alarms disagree at edge 13 of the proposed test.
2. Choose **With readback**. The extra pulse identifies a fault. Select the word again to inspect the direct sample, then save the recovered SystemVerilog.
3. Open **Why at least 23 clocks?** to follow the score through the drive. Twelve direct readings and four sticky readings recover the whole table. With three more direct readings, the minimum falls to 19 clocks.

[Run it locally](docs/phase.md) with `trial-diagnose --tighten`. [Two native Rattle programs](replay/README.md) check the evidence. [Both AnTT kernels](docs/identification-proof.md#the-broadcaster-download) check the 23-clock minimum at the 12-direct limit, the matching drive and the literal command and reply rows. An [independent hardware check](integration/fanout/README.md#check-all-continuations) compares this controller and the recovered monitor after reset.

WireWitness is a research preview for binary, single-clock designs. The lab uses simulated hardware. [The measurements](benchmarks/trial/phase.md) include the first evaluation on a separate SPI task, where only five of 85 clock bounds met their drives, and the follow-up that closed all 85 after adjusting search limits.

[![At edge six both triggers fire. At edge seven a stalled input fools just one trigger. Both sticky bits stay high.](docs/media/drive.svg)](https://nazeeh111.github.io/WireWitness/drive.html)

## Can a faulty trigger pass your test?

An AXI Stream skid buffer accepts one last beat during an output stall. The correct trigger fires at edge 6. A trigger that ignores input ready fires again at edge 7. **Even reading sticky after every clock of every legal drive misses this fault.**

1. [Open the seven-clock test](https://nazeeh111.github.io/WireWitness/drive.html). The two traces agree at both selected readings.
2. Choose **Read alarm before edge 7**. The direct reading catches the second pulse. Only the reference behavior fits.
3. Take away any reading. Inspect the wrong trigger that gets through and save the edited test as `experiment.sv`. [Run it in Icarus](docs/drive.md#see-the-fault-in-a-minute) and [compare the VCD to the original test](docs/drive.md#check-the-saved-vcd-against-the-original-test).

WireWitness can [compile this experiment](docs/drive.md) for a combinational trigger on a design you provide. Choose the fault family carefully. A test that catches every wrong conjunction can miss a different truth table.

| AXI register test | Legal input words | Direct reads | Sticky reads | Clocks including resets |
| --- | ---: | ---: | ---: | ---: |
| Stable source, quiet after reset · conjunctions | 14 | 1 | 2 | 7 |
| Same source · all Boolean alarms | 14 | 4 | 3 | 17 |
| Free input pins · all Boolean alarms | 16 | 4 | 5 | 21 |

For the last row, [follow the 21 downloaded commands through both AnTT kernels](docs/trial-proof.md#from-downloaded-commands-to-a-minimum). Moving one read from edge 7 to edge 10 lets a second alarm pass at exactly the same cost.

[Read the traffic rules](integration/axis_scan/trial/README.md) and [check the bounds](docs/trial-proof.md). These tests assume settled binary inputs, a common reset and a working sticky register.

The event itself can change the price. A [Project F line drawer](integration/line_trial/README.md) takes 28 clocks to test either of two Boolean alarms on the same four pins. **One needs eight direct readings. The other needs none.** The first compiler attempt ran out of proof-search budget on every case. [Checking one output at a time](docs/trial-proof.md#checking-each-output) closed all four without increasing the limit.

[**Try the eleven-bank controller**](https://nazeeh111.github.io/WireWitness/drive.html?case=wide-boolean). Each reset gives you two setup slots. Can six readings catch every wrong alarm? Toggle a reading to see which errors it excludes. The [price proof](docs/drive.md#eleven-banks-in-eighteen-clocks) shows why even an arbitrarily long test needs seven. The [proof for the downloaded commands](docs/trial-proof.md#the-eleven-bank-download) shows that 18 clocks are also minimal. Move one sticky read a clock earlier and three alarm tables pass.

## What if the trigger itself is unknown?

[**Inspect a real simulation**](https://nazeeh111.github.io/WireWitness/recover.html). A replacement monitor passes the one comparison you can make. Choose **Capture only** and select `0000`. Two alarms agree with the recording but disagree on the proposed test. Choose **With readback** to see what the device actually did.

One measurement leaves **16,384 possible alarms**. Fourteen more readings over **28 clocks** recover the table. The [AnTT proof](docs/identification-proof.md#the-seven-lane-download) establishes the worst-case minimum and checks the command and reply rows and reproduces the emitted monitor bytes from a proved expression. [Run the example](docs/recovery.md) to generate SystemVerilog and find the input where the recovered monitor and the original disagree outside the legal domain.

[On an AXI Stream skid buffer](benchmarks/trial/entry.md), the default follow-up takes 20 clocks where version 0.12.0 took 24. A repeated word explains the twentieth clock. The [original broadcaster experiment](integration/fanout/README.md) left all 28 endpoint comparisons open. It motivated the optional [two-phase price](docs/identification-proof.md#two-phase-prices).

[Open the four-port arbiter](https://nazeeh111.github.io/WireWitness/drive.html?case=grant-boolean). The trigger should fire on an unacknowledged grant to port 0. Omit the sticky reading at edge 10. **A trigger that also fires on port 2 now passes.** So do 1,022 other behaviors.

[Recover the trigger from an Icarus capture](docs/identify.md). WireWitness finds the words the waveform settles, generates two monitors that disagree on a remaining word and compiles a follow-up test. On this arbiter, ten more readings are necessary in the worst case. Independent tests would take 28 clocks. Sharing one drive takes **12 clocks with eight direct samples** or **11 with nine**. Both lengths meet their bounds at those budgets.

The [argument for adaptive tests](docs/identification-proof.md) applies to an unknown memoryless Boolean alarm on fixed pins with a reliable reset and latch. The [independent evaluation](benchmarks/trial/identification.md) compares the planner against exhaustive search. The [two-phase comparison](benchmarks/trial/phase.md) includes a drive that needs eight clocks when the price can establish only six.

For a different challenge, [try 32 banks](https://nazeeh111.github.io/WireWitness/drive.html?case=burst-boolean). A controller can revisit a bank forever. [Counting distinct words](docs/trial-proof.md) proves that checking a proposed alarm still requires at least 12 readings and 44 clocks. One download tests all 2³³ possible tables without storing a list of them.

## Compile your first monitor

[Install](docs/install.md) Python 3.10+ and [OSS CAD Suite 2026-10-25](https://github.com/YosysHQ/oss-cad-suite-build/releases/tag/2026-10-25) for Yosys, Z3 and Icarus Verilog. The [Linux x86-64-v3 archive](https://github.com/nazeeh111/WireWitness/releases/latest) includes both native [Rattle](https://github.com/anthropics/rattle) programs. Start in the extracted archive or a built checkout. Use fresh output directories.

```sh
export WIREWITNESS_KERNEL="$PWD/build/wirewitness-kernel"
export WIREWITNESS_REPLAY="$PWD/build/wirewitness-replay"
./ww doctor
./ww init mailbox-demo
./ww sweep mailbox-demo/project.json --through 2
./ww build mailbox-demo/project.json --delay 1 --full-model --synth -o result
./ww verify mailbox-demo/project.json result --delay 1 --full-model
./ww replay result/closed.ww --json
```

The mailbox costs two extra probes at delay zero and none after one clock. Open `result/report.html` to compare histories and inspect the hardware. Run `./ww studio mailbox-demo/project.json` to change the design locally. The [offline studio](https://nazeeh111.github.io/WireWitness/) includes six recorded projects. Treat RTL and EDA inputs as trusted local code.

To test the monitor on an actual converter, run

```sh
./ww trial integration/width_trial/project.json --family boolean --keep-pins -o adapter
./ww trial integration/width_trial/project.json --replay adapter
```

Open `adapter/report.html`. Compare six readings over 14 clocks against 4,096 legal alarm tables. The [held-out experiment](integration/width_trial/README.md) preserves the ten initial import failures, the fixes, the independent simulations and the cost of installing the monitor.

## What did the trace prove?

[Recover a missing bit](https://nazeeh111.github.io/WireWitness/allocation.html) on an OpenTitan filter. The input must stay high for five clocks. A recording lost one input sample. Did the pulse get within one clock of passing?

[![A lost input at sample 1 allows either 1011 or 1111. An existing history register exposes that bit again at sample 3.](docs/media/allocation.svg)](https://nazeeh111.github.io/WireWitness/allocation.html)

Select **Recover the missing bit with Age 2**. The trace now settles the question. Give the monitor just one data bit to see why it needs two extra wires. [Follow the lesson](LEARN.md) or price the design locally.

```sh
./ww allocate integration/filters/marginal.json --history 4 --delay 0 --synth -o build/plans
./ww allocate integration/filters/marginal.json --replay build/plans --data-bits 2
```

The monitor here receives intact inputs. The recording loses a bit. If the monitor itself can miss inputs, try [flagged erasures](https://nazeeh111.github.io/WireWitness/loss.html) or [a qualified alarm](docs/qualify.md) that tells you when the answer is unknown.

## Does a cheaper plan fit in fewer cells?

A 128-clock delay on an AXI-Lite write controller needs at least **71 data bits**. Independent codebooks spanning at most three clocks raise the minimum to **86**. WireWitness can also use a shared RAM.

| iCE40 HX8K placement estimate | Logic cells | Embedded RAM blocks |
| --- | ---: | ---: |
| Original write controller | 83 | 0 |
| With a hand-written shift register | 225 | 0 |
| With [generated three-sample blocks](docs/pulse.md) | 183 | 0 |
| With a hand-written ring buffer | 109 | 1 |
| With a [generated ring buffer](docs/ram.md) | 108 | 1 |

These [place-and-route estimates](benchmarks/residual/hand.md) compare the same event, three monitor pins and 128-clock delay. The generated ring uses one fewer cell than the hand ring and has a lower median timing estimate. Joint synthesis can also remap unrelated logic. [A fixed-graph control](integration/width_trial/README.md#is-a-smaller-installed-design-evidence-of-a-free-trigger) shows the effect on one converter. Joint synthesis saved three cells overall. Holding the original mapped circuit fixed, adding the same monitor increased the total by five.

## Choose the question

| I want to… | Start here |
| --- | --- |
| Trade one more probe for fewer data states | [OpenTitan planner](https://nazeeh111.github.io/WireWitness/allocation.html) · [`ww allocate`](docs/allocation.md) |
| See why a missing beat became certain four clocks later | [Replay a VCD](https://nazeeh111.github.io/WireWitness/scan.html) · [`ww scan`](docs/scan.md) |
| Tolerate flagged losses and audit the recorded bus | [Pulse lab](https://nazeeh111.github.io/WireWitness/loss.html) · [`ww allocate --pipeline`](docs/pipeline.md) |
| Check a recorded trigger against its inputs | [Find the flipped Known bit](https://nazeeh111.github.io/WireWitness/scan.html#flags) · [Audit a VCD](docs/flag-audit.md) |
| Find out why a shorter readback cannot work | [23 clocks](https://nazeeh111.github.io/WireWitness/phase.html) · [`ww trial-diagnose --tighten`](docs/phase.md) |
| Identify an unknown alarm and plan the next drive | [Arbiter lab](https://nazeeh111.github.io/WireWitness/drive.html?case=grant-boolean) · [`ww trial-diagnose`](docs/identify.md) |
| Design a short test and find a fault each reading rules out | [Seven clocks](https://nazeeh111.github.io/WireWitness/drive.html) · [`ww trial`](docs/drive.md) |
| See why two reads cannot test three banks and denial | [Setup window](docs/drive.md#two-setup-slots-three-readings) · [Cost study](benchmarks/trial/prefix.md) |
| Reverse a width converter and compare the same twelve words | [Four direct reads or none](integration/width_trial/README.md) |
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

**Native Rattle** checks the generated proof questions. [The confined checker](replay/README.md) verifies the bytes it receives. `ww replay` checks a transcript in isolation. Project replay also reimports RTL and reconstructs the expected questions and hardware. [AnTT](docs/verification.md) checks the underlying mathematics and selected concrete artifacts, including [a five-clock mailbox test](docs/trial.md) and [the unrestricted AXI test](integration/axis_scan/trial/README.md#four-direct-reads-nine-in-total).

**Research preview.** The model is single-clock and two-state. `build` checks a stated window. `track` can cover every legal finite run from reset. A resource limit leaves the question open. RTL elaboration, capture readers, signal binding and host construction of proof questions remain trusted. Yosys SAT, ABC PDR, simulation and placement are separate evidence. There are no physical board measurements here.

## Reproduce and contribute

To check the distributed binaries without downloading the dependency proofs, [rebuild both native programs](docs/install.md#rebuild-without-downloaded-proof-archives) with `make reprove-release JOBS=2`. This still trusts the pinned Rattle compiler.

Run `make test-all` for native, EDA and interface tests, `make check-logic` for both AnTT kernels and `make trial-study` for independent trigger tests and the three mapping variants. [Compare the independent results](benchmarks/trial/README.md), [recheck external MeMin proposals](benchmarks/allocation/README.md) or [inspect failed experiments](docs/decisions.md). Small examples of slow proofs, unsupported cells and unexpected mappings are especially useful.

[Architecture](docs/architecture.md) · [Related work](docs/research.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [License](LICENSE) · [Third-party notices](NOTICE)

Built by [Nazeeh Abdul-Hadi](https://nazeeh111.github.io/).
