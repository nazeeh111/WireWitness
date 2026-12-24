# WireWitness

[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](pyproject.toml)
[![Verify](https://github.com/nazeeh111/WireWitness/actions/workflows/verify.yml/badge.svg)](https://github.com/nazeeh111/WireWitness/actions/workflows/verify.yml)
[![Studio](https://img.shields.io/badge/studio-offline%20demo-78e4ca.svg)](https://nazeeh111.github.io/WireWitness/)

**Find the least expensive probes that can tell two executions apart.** WireWitness takes your RTL, a Boolean event and a priced menu of signals. It compiles a synthesizable SystemVerilog monitor or shows two legal executions with identical observations and opposite answers. After capture, it can tell you exactly when the waveform settled the question.

The solver proposes a design. A local [Rattle checker](kernel/src/main.rt) replays the evidence. [AnTT theorems](docs/verification.md) explain when those checks establish detection, an impossibility result or a minimum price. Both tools come from [Anthropic’s Rattle project](https://github.com/anthropics/rattle).

[**Explore delay and price**](https://nazeeh111.github.io/WireWitness/horizon.html) · [**Try the waveform**](https://nazeeh111.github.io/WireWitness/scan.html) · [**Get the Linux compiler**](docs/install.md#linux-download-with-native-checker) · [Bring your RTL](docs/projects.md) · [Check the proofs](docs/verification.md) · [Read the measurements](benchmarks/README.md)

[![An AXI stream loses input valid at sample 2. Output valid at 6 reveals that the skid buffer accepted a second beat.](docs/media/scan.svg)](https://nazeeh111.github.io/WireWitness/scan.html)

Using a tracker from 0.1.x or 0.2.0? [Check for a duplicate bus bit that could change its price](docs/projects.md#probe-pricing-correction-in-030).

## Find the missing beat

1. [Open the eight-clock recording](https://nazeeh111.github.io/WireWitness/scan.html). Select **Stop at 5**, then **Two histories**. Only one history puts a second beat in the buffer.
2. Return to **Capture** and select **See sample 6**. The receiver accepted the previous beat at sample 5. The output is still valid. That settles what happened four clocks earlier.
3. Choose **?** to hide that output bit. Five different readings can now settle the question. Pick one to see where the two histories disagree.

[`ww scan`](docs/scan.md) does this for a complete VCD. It gives the first decisive clock for every event, two opposing histories for the selected ambiguity and a list of decisive readings. The [AXI study](integration/axis_scan/README.md) checked 74 captures against all 65,536 eight-edge input histories in the original RTL simulation. [Both AnTT checkers](docs/evidence/axis_scan/antt.json) verified the four displayed timelines on the quoted transition table.

## Run the studio offline

```sh
python3 ww studio --offline studio.html
```

Open `studio.html` or [docs/demo.html](docs/demo.html) in a browser. The file contains six recorded experiments, their RTL, waveforms, generated monitors and downloadable evidence. You can explore these without installing any FPGA tools. New compilations run locally with the [toolchain](docs/install.md).

[**Studio**](https://nazeeh111.github.io/WireWitness/) · [First capture](https://nazeeh111.github.io/WireWitness/first-capture.html) · [CPU bus](https://nazeeh111.github.io/WireWitness/channel.html) · [FIFO memory](https://nazeeh111.github.io/WireWitness/memory.html)

## Compile a monitor

For new hardware, use Python 3.10+, Yosys, Z3, Icarus Verilog and the [native Rattle checker](docs/install.md#linux-download-with-native-checker). The host has no third-party Python runtime dependencies. The [Linux download](https://github.com/nazeeh111/WireWitness/releases/latest) includes the checker and its build receipt. A source build starts with `make source`, `make bootstrap` and `make kernel` on x86-64 Linux. There is also an [explicit community bootstrap option](docs/install.md#community-bootstrap).

```sh
./ww doctor
./ww init lab
./ww sweep lab/project.json --through 2
./ww build lab/project.json --delay 1 --full-model --synth -o result
./ww verify lab/project.json result --delay 1 --full-model
```

Open `result/report.html` or run `./ww studio lab/project.json` for a local compiler with signal inspection and capture analysis. To evaluate the search before building Rattle, use `./ww demo --explore -o build/explore`. The CLI and reports mark that output **unchecked**. Verification refuses it.

On a [UART receiver](benchmarks/uart.md), immediate detection costs **20** with a budget of six. Waiting one clock reduces extra cost to **zero**. This comparison holds the event fixed and changes the deadline. Compare the [immediate](benchmarks/cases/uart_now.json) and [delayed](benchmarks/cases/uart_rx.json) projects with the [measurements](benchmarks/results/placement.json).

## Can one extra clock save two probes?

[![Two consecutive write requests, one acknowledgement and an alarm at tag 42. The extra cycle avoids two probes.](docs/media/trigger.svg)](https://nazeeh111.github.io/WireWitness/first-capture.html)

The waveform comes from a [32-word Wishbone readback](integration/wbscope/readback.vcd) in simulation. At tag 41, `ack` describes the **previous** request. A reader might have made room for the next write. The existing probes can’t tell. One clock later, `ack = 0` rules out every execution in which that write succeeded.

| When the answer is needed | Signals used by the monitor | Minimum extra cost |
| --- | --- | ---: |
| Same cycle | `put`, `full`, `take` | 2 |
| One clock later | `put` one sample ago, `ack` now | 0 |

Those prices come from the [mailbox project](src/wirewitness/examples/mailbox.json). For checked results the compiler certifies the minimum over the offered choices. It reports synthesized LUTs and registers separately.

### Explore the recorded experiments

1. In **Traces**, move the cursor and switch pairs. White signals match. The two labeled traces separate where the executions differ.
2. In **Probes**, remove a selected tap. Find the pair it stops separating.
3. In **Capture**, switch from same-cycle to one-cycle detection. Both views use the same WBScope recording. See which two readings force the answer.
4. Open **RTL** for the pin map or **Proof** for the actual obligations. **Project** lets you edit the inputs and save a portable `.wwproj`.
5. [Investigate a lost reply](https://nazeeh111.github.io/WireWitness/demo.html#router/capture). Reading both route bits tells you which of four occupancy flags matters. The worst case drops from six fixed reads to three adaptive reads. [Replay the policy and its AnTT proof](docs/readings.md).

## Find the price of every deadline

Use WireWitness 0.3.0 or newer for `horizon`.

[Move the deadline](https://nazeeh111.github.io/WireWitness/horizon.html) from zero to four clocks. An offer is rejected in one execution and succeeds in another. The price of observing that event falls from **8 → 5 → 2 → 0**. One pair of histories explains all three positive prices. At four clocks, two consecutive status readings suffice.

```sh
./ww init dispatch --example dispatch
./ww horizon dispatch/project.json -o prices
./ww horizon dispatch/project.json --from-horizon prices --implement 4 --compact --synth -o delayed
./ww horizon dispatch/project.json --replay delayed
```

[Horizon](docs/horizon.md) prices a continuous monitor from reset, including the first decision and idle edges. It covers every finite delay. A repeatable pair can show why waiting will never help. The [benchmark](benchmarks/horizon/README.md) includes an AXI stream, an OpenTitan filter, a FIFO and a circuit that changes its answer after 276 clocks.

The [history selector](docs/horizon.md#decide-how-much-of-the-past-is-available) compares continuous tracking with a trace that starts late. On the OpenTitan filter, the immediate price is 4 from reset, 6 with a fixed window, and unattainable with only the target. One clock later all three need only the stored bit at cost 2. Use `--lookback finite` for the cheapest bus and the shortest previous history at that price.

In [a proof of the emitted filter hardware](docs/verification.md#an-implemented-opentitan-window-from-reset-to-sticky), both AnTT kernels check the two price optima and the valid, alarm and sticky outputs after sampled resets. The proof also gives a counterexample for a reset pulse between edges.

## How many bits must a monitor remember?

On an AXI-Lite write controller, two address and data slots can fill while the preceding response is stalled. Report that event four clocks later. Shifting the raw probe histories uses 11 data bits. Preserving the detector on all binary words takes four. On legal streams, **three bits are necessary and sufficient**, even if a competitor can observe all 78 offered signals.

[Inspect six actual executions](integration/axil_write/delay-family.md) · [Compile the monitor](docs/window-memory.md#what-if-the-rtl-forbids-some-readings) · [Check the concrete AnTT proof](docs/verification.md#the-decoded-four-clock-axi-lite-controller)

### A 64-sample qualifier

Suppose a trigger needs 64 consecutive good readings on a two-wire link. Shifting both pins stores 126 bits. WireWitness derives a six-bit saturating run length and provides evidence that fewer data bits cannot reproduce the same trigger on every binary input. Startup and sticky add seven registers.

[Compile the qualifier](docs/window-memory.md) · [Compare eight hardware pairs](benchmarks/residual/) · [Read the memory proof](theory/residual/Lib.antt)

The 64-sample monitor dropped from 183 to 32 placed iCE40 logic cells. The five-sample parity control **grew** from 17 to 19. These are standalone place-and-route estimates. Check the fit in your design.

## Keep the bus, find the missing bit

The [AXI-Lite write example](integration/axil_write/payload.md) logs 71 payload bits. Even with every one of those readings, the recording cannot answer a question about sample 128 when a single write-enable reading goes missing. WireWitness reconstructs both histories, preserves the payload in each, and finds three readings that would settle the event. Run `make wide-axi` to replay the example from RTL.

Only **208 control moves** are needed. [Checked input substitutions](docs/verification.md#independent-payloads) let each move stand for every joint choice of payload. On the measured Linux runner, planning, verification and mapping took 2.37 seconds. Explicit discovery on the same profile exhausted 90 seconds without reaching a verdict.

## Three events over two wires

[Step through a PicoRV32 simulation](https://nazeeh111.github.io/WireWitness/channel.html). Compare clocks 33 and 34. A byte store waits, then completes. The sender sees an address bit and four byte strobes. It transmits `10` on both clocks. The receiver knows when the bus is ready, so it can tell a stall from an accepted write.

Hide `code[0]` on each clock. On the first, a full store and a byte store would both raise the stall bit. On the second, only the byte store raises the partial-write bit. The lab shows the alternative answer and the fewest wires needed to settle the selected sample.

[Compile this channel](docs/channels.md) with `ww encode`. Across the full interface, every raw solution needs all five pins. The [generated circuit](docs/evidence/channel/requests/bundle/channel.sv) matches all 256 legal rows. With `--lut4` the compiler discovers a shared strobe test and matches the [hand implementation](integration/channel/README.md) at seven LUTs. The five-wire raw design used five. In [five held-out placements](integration/channel/MAPPING.md) the encoded bus used fewer crossing switches each time, but its median critical delay was higher.

On an [AXI skid buffer](integration/channel/CONTROL.md), `--min-inputs` finds a subtle cost of compression. Two raw pins suffice, yet every exact one-wire encoder needs three local pins. AnTT checks this for all active prefixes after reset.

## When another million samples won’t help

[Try the eight-entry FIFO](https://nazeeh111.github.io/WireWitness/memory.html). Set the repeat count to a million. The read and write requests still match in both executions. One queue rejects the final write. The other has room.

A monitor running from reset can keep track. WireWitness finds **nine memory states**, then gives a continuation separating every pair. With these two pins, fewer states cannot work. Buying the full flag instead costs more but needs no history. The [checked project](integration/stream_fifo/project.json), [unmodified upstream RTL](integration/stream_fifo/sfifo.v) and [evidence bundle](docs/evidence/stream_fifo/bundle) are included.

```sh
./ww track integration/stream_fifo/project.json --replay docs/evidence/stream_fifo/bundle
./ww track integration/stream_fifo/project.json --synth -o build/fifo
./ww track integration/stream_fifo/project.json --recurrence --synth -o build/counter
```

Open `build/fifo/report.html` to inspect each transition or download the generated hardware. The [arithmetic option](integration/recurrence/README.md) reconstructs a counter from the observer's transitions. On the complete FIFO, `--recurrence` reduced the added logic from **17 to 10 LUT4s** and used two carry cells. It matched the hand counter's LUT and flip-flop counts. The table still won on one timing seed and used fewer LUTs for a four-slot scheduler. A [pipeline with a two-clock response](docs/tracking.md#a-case-where-two-more-samples-suffice) shows when a fixed window does suffice.

Two [OpenTitan input filters](integration/filters/README.md) illustrate a different hazard. A reset pulse between rising edges can restart the DUT while a synchronous monitor keeps counting. Replay that failure, then try [`--async-clear`](docs/tracking.md#reset-between-rising-edges) on the same recording.

[How continuous observation works](docs/tracking.md) covers the reset and timing contract, the memory lower bound, the AnTT proofs and the limits of state-space search.

## From an incident to an instrument

| Engineering question | WireWitness workflow |
| --- | --- |
| Can several events share a narrow debug bus? | [`ww encode`](docs/channels.md) synthesizes an encoder and receiver, then rules out narrower stateless codes |
| Which nets survived elaboration? | `./ww inspect lab/project.json` |
| When did this waveform settle the answer? | [`ww scan`](docs/scan.md) finds the first conclusive sample for every target and flags a contradictory capture |
| Does this trace prove the write was lost? | [Read the actual capture](integration/wbscope/README.md) with `ww diagnose` |
| What if I can’t route another probe? | Compare delays with `ww sweep` or generate a [partial observer](docs/guards.md) with `ww guard` |
| Which missing sample should I fetch next? | Use [`ww resolve`](docs/readings.md) to find a minimum worst-case reading policy for the same execution |
| Can any depth of trace buffer suffice? | [`ww track`](docs/tracking.md) finds a shortest sufficient window or a cycle defeating every fixed lookback on the chosen pins |
| Is a counterexample reachable after reset? | Use [`start: "reachable"`](docs/reachability.md) for small controllers. On a [four-port arbiter](integration/arbiter/README.md), eight reachable states eliminate a probe. |
| Can two equally priced solutions use different resources? | [`ww variants`](docs/variants.md) enumerates tied optima and compares synthesized monitors |
| How do I connect the result? | Compile [`attached.sv`](docs/hardware.md) with the original sources for port taps, or use the flattened design for internal signals |
| Can I distrust the optimizer? | Regenerate the questions and replay the proof with `ww verify`. No placement search or Z3 is required for replay. |
| Can I inspect a concrete theorem? | [Quote a native transcript into AnTT](docs/verification.md#concrete-antt-replay) |

A partial observer has four outputs. It can start a capture on **any possible failure**, stop on **certainty**, flag **ambiguity**, or report that the readings contradict the model. Each accepted class comes with a circuit that reconstructs a matching hidden execution.

The [packed-bus walkthrough](integration/dispatch/README.md) runs a generated monitor in Icarus and reads the resulting VCD with `ww scan --tap-bus`. The [AXI-Lite write example](integration/axil_write/README.md) asks what a continuously running observer can know that a fixed suffix can never retain.

## What makes the result checkable

WireWitness asks a solver for two legal executions that look the same to the observer but disagree about the event. Each such pair forces every exact solution to buy at least one of its separating probes. A new pair rules out a whole family of plans.

A native [Rattle program](kernel/src/main.rt) checks Boolean obligations. After search, WireWitness replays the exact proof bytes it will export. With [`--full-model`](docs/verification.md#one-theorem-for-the-detector-and-its-price), one checked question ties a detector to its observations, proves the price paid, and excludes every cheaper exact classifier on the same network. An impossible case instead supplies a pair that matches on the entire menu. Its contracts use [AnTT proofs](kernel/specs/Lib.antt) of universal circuit evaluation and weighted lower bounds. The [observability theory](theory/src/Lib.antt) establishes why the conflicting pairs matter and when a finite detector exists.

For the recovered FIFO counter, [`make tape-proof`](docs/verification.md#check-the-recovered-fifos-actual-proof-tree) checks all 152 leaves of the exported 380-gate comparison in AnTT. It also checks the reindexed observer table and a separate [arithmetic model of the generated SystemVerilog](docs/evidence/fifo-arithmetic.json) on all 256 binary input and register combinations. For the OpenTitan filters, [`make restart-proof`](docs/tracking.md#check-the-exported-monitor-and-later-resets) connects the generated case items to alarm and sticky behavior on legal command streams.

The checker, studio and CLI run locally. The [installation guide](docs/install.md#build-from-source) pins the upstream revision. [How it works](docs/architecture.md) covers the compiler, certificate construction and failure modes. [Related work](docs/research.md) places the design alongside existing SAT techniques and on-chip scopes.

## Evidence and limits

- [Long FIFO captures](benchmarks/scan/README.md) show why evidence diversity matters. A missing write decision became conclusive 200,006 clocks later. Its 172,417-byte native transcript matched that of a 15-sample trace. An earlier seven-pin run exceeded the proof budget at 200,015 clocks. Shared products made it fit. Native replay and independent arithmetic now agree on all 1,310,004 timeline rows across 14 profiles.
- [All ten RTL contracts](benchmarks/model_proofs/report.md) produced a joint detector and price proof. On the AXI FIFO, the adaptive split search found a 6,557-leaf proof. Three fixed orders exhausted their 32,767-node budgets. Other orders may work.
- [Four peripheral controllers](integration/channel/peripherals/) expose a tradeoff in channel design. Factoring saved one receiver LUT on two cuts and tied on two. The raw decoder grew on both I²C examples. The [original UART prediction](integration/channel/peripherals/#why-the-uart-result-is-separate) failed 120 of 256 simulation rows despite a valid code for the stated formula.
- [Twelve recorded benchmark suites](benchmarks/README.md) include AXI, UART, Ibex and PicoRV32. Run `python3 benchmarks/audit` without the hardware tools to check the inventory and cross-references. Each measurement names the compiler revision and configuration it used.
- [An extra clock on a UART](benchmarks/uart.md) cuts the probe price from 20 to zero. A serial simulation shows why a hardware overrun flag can still coincide with two successful deliveries. [A FIFO with different admission rules](benchmarks/fifo.md) shows that waiting can also increase cost.
- [Boot PicoRV32](benchmarks/pico.md) and inspect three stalls that look identical on the original probes. A generated trigger singles out the monitored transfer. No upstream bug is implied.
- The compiled and hand-written delayed triggers returned the same 32 words in the [WBScope integration](integration/wbscope/README.md). Both complete designs mapped to 190 LUT4s and 206 flip-flops in the [recorded iCE40 run](benchmarks/results/wbscope.json).
- [AnTT receipts](docs/evidence/antt.json) record two core checkers, the statement hashes and the native arithmetic extension used by the executable model. [Compiler receipt](docs/evidence/rattle.json) records the pinned source and cached dependencies.

**Research preview.** [Check CI](https://github.com/nazeeh111/WireWitness/actions/workflows/verify.yml) for build and replay results. The model is synchronous, single-clock and two-state. `ww build` covers a stated window. `ww track` covers all legal finite histories from reset for a supported current event. A resource limit is inconclusive. The formal boundary includes a trusted RTL translation and host construction of questions. SAT, simulation and place-and-route checks complement the native proofs. No board measurements are claimed. Read [the exact scope](docs/verification.md) before relying on a result.

## Develop and contribute

[Install](docs/install.md) · [Project format](docs/projects.md) · [Engineering record](docs/decisions.md) · [Contribute](CONTRIBUTING.md) · [Security](SECURITY.md) · [Apache-2.0](LICENSE) · [Third-party notices](NOTICE)

Use `make test-all` for native, EDA and browser-logic tests. `make check-tour` replays every gallery download. `make quote`, `make adaptive-proof`, `make tracking-proof`, `make scan-proof` and `make channel-proof` recheck the concrete examples in AnTT. Use `make filters` followed by `make restart-proof` to connect generated case rows to post-reset behavior. Run `make channels` followed by `make axis-proof` for the AXI control proof. `make bench` reproduces the RTL suite. [Small reproductions](CONTRIBUTING.md) of slow proofs, missed optimizations and unsupported cells are especially useful.
