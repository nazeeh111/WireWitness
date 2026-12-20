# WireWitness

[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](pyproject.toml)
[![Verify](https://github.com/nazeeh111/WireWitness/actions/workflows/verify.yml/badge.svg)](https://github.com/nazeeh111/WireWitness/actions/workflows/verify.yml)
[![Studio](https://img.shields.io/badge/studio-offline%20demo-78e4ca.svg)](https://nazeeh111.github.io/WireWitness/)

**Find the cheapest set of FPGA probes that can detect a failure.** Give WireWitness your Verilog, a failure condition and a list of signals you can afford to expose. It generates a synthesizable trigger, or two executions that prove why your probes cannot tell failure from success.

[**Find a missing beat**](https://nazeeh111.github.io/WireWitness/scan.html) · [**Download the Linux compiler**](docs/install.md#linux-download-with-native-checker) · [Open the interactive studio](https://nazeeh111.github.io/WireWitness/) · [Read the proof boundaries](docs/verification.md)

On the recorded UART receiver, the cheapest immediate detector costs **20**, above a budget of 6. Wait one clock and the existing status signals suffice at extra cost **0**. Both contracts ask about the same internal condition. Compare the [immediate](benchmarks/cases/uart_now.json) and [delayed](benchmarks/cases/uart_rx.json) contracts with the [recorded measurements](benchmarks/results/placement.json).

![Compiler flow from RTL and a failure event to a checked trigger or a hidden pair](docs/architecture.png)

## Offline demo in one command

```sh
python3 ww studio --offline studio.html
```

Open `studio.html` in a browser. The file is self-contained and needs no compiler build. You can also open [docs/demo.html](docs/demo.html) from a downloaded checkout, or use the [hosted studio](https://nazeeh111.github.io/WireWitness/).

## Did the buffer accept the beat?

[Try the eight-clock recording](https://nazeeh111.github.io/WireWitness/scan.html). At sample 2 the scope loses input valid. Choose **Stop at 5** and compare **Two histories**. Only one puts a beat into the skid buffer. Return to **Capture** and reveal sample 6. A single downstream bit settles what happened four clocks earlier. Hide it to see five different measurements that would each resolve the ambiguity.

[`ww scan`](docs/scan.md) does this for a complete VCD. It gives the first decisive clock for every event, two opposing histories for the selected ambiguity and a list of decisive readings. The [AXI study](integration/axis_scan/README.md) checked 74 captures against all 65,536 eight-edge input histories in the original RTL simulation. [Both AnTT checkers](docs/evidence/axis_scan/antt.json) verified the four displayed timelines on the quoted transition table.

## Why WireWitness vs ad-hoc ILA / manual probe selection

| Question | Manual probe selection | WireWitness |
| --- | --- | --- |
| Which extra nets should I buy? | Choose taps by inspection | Search a priced menu and certify the minimum extra cost. Mailbox same-cycle detection costs 2. |
| What if the current probes cannot separate failure from success? | Easy to miss in a waveform | Return two legal executions that match on every available observation and disagree on the event |
| Can waiting one clock avoid extra probes? | Add more signals or rewrite the trigger by hand | Compare delays with `ww sweep`. Mailbox extra cost drops from 2 to 0. UART extra cost drops from 20 to 0. |
| How do I know the trigger is exact? | Inspect a capture | Native Rattle checks the detector. With `--full-model`, one question also proves the price. |
| Can I recheck a bundle later? | Re-run the lab | `ww verify` reconstructs the questions without placement search or Z3 |
| Can I try this without EDA tools? | Typically needs a simulator or board flow | The offline studio ships recorded experiments, RTL, waveforms and downloadable evidence |

[**Launch the studio**](https://nazeeh111.github.io/WireWitness/) · [CPU bus lab](https://nazeeh111.github.io/WireWitness/channel.html) · [FIFO memory lab](https://nazeeh111.github.io/WireWitness/memory.html) · [First capture](https://nazeeh111.github.io/WireWitness/first-capture.html) · [Bring your RTL](docs/projects.md) · [Proof boundaries](docs/verification.md) · [Measurements](benchmarks/README.md)

[![Two consecutive write requests, one acknowledgement and an alarm at tag 42. The extra cycle avoids two probes.](docs/media/trigger.svg)](https://nazeeh111.github.io/WireWitness/first-capture.html)

The waveform comes from a [32-word Wishbone readback](integration/wbscope/readback.vcd) in simulation. At tag 41, `ack` describes the **previous** request. A reader might have made room for the next write. The existing probes can’t tell. One clock later, `ack = 0` rules out every execution in which that write succeeded.

| When the answer is needed | Signals used by the monitor | Minimum extra cost |
| --- | --- | ---: |
| Same cycle | `put`, `full`, `take` | 2 |
| One clock later | `put` one sample ago, `ack` now | 0 |

Those prices come from the [mailbox project](src/wirewitness/examples/mailbox.json). For checked results the compiler certifies the minimum over the offered choices. It reports synthesized LUTs and registers separately.

## Try it in two minutes

[Open the studio](https://nazeeh111.github.io/WireWitness/) or download this repository and open [docs/demo.html](docs/demo.html) from disk. Both versions run in the browser. They include six precomputed experiments, their RTL, waveforms, monitors where possible and downloadable evidence. Compiling new designs requires the local tools.

1. In **Traces**, move the cursor and switch pairs. White signals match. The two labeled traces separate where the executions differ.
2. In **Probes**, remove a selected tap. Find the pair it stops separating.
3. In **Capture**, switch from same-cycle to one-cycle detection. Both views use the same WBScope recording. See which two readings force the answer.
4. Open **RTL** for the pin map or **Proof** for the actual obligations. **Project** lets you edit the inputs and save a portable `.wwproj`.
5. [Investigate a lost reply](https://nazeeh111.github.io/WireWitness/demo.html#router/capture). Reading both route bits tells you which of four occupancy flags matters. The worst case drops from six fixed reads to three adaptive reads. [Replay the policy and its AnTT proof](docs/readings.md).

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

## Compile a monitor

For new hardware, use Python 3.10+, Yosys, Z3, Icarus Verilog and the [native Rattle checker](docs/install.md#linux-download-with-native-checker). The host has no third-party Python runtime dependencies. The [Linux download](https://github.com/nazeeh111/WireWitness/releases/tag/v0.1.1) includes the checker and its build receipt. A source build starts with `make source`, `make bootstrap` and `make kernel` on x86-64 Linux. There is also an [explicit community bootstrap option](docs/install.md#community-bootstrap).

```sh
./ww doctor
./ww init lab
./ww sweep lab/project.json --through 2
./ww build lab/project.json --delay 1 --synth -o result
./ww verify lab/project.json result --delay 1
```

Open `result/report.html` or run `./ww studio lab/project.json` for a local compiler with signal inspection and capture analysis. To evaluate the search before building Rattle, use `./ww demo --explore -o build/explore`. The CLI and reports mark that output **unchecked**. Verification refuses it.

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

## What makes the result checkable

WireWitness asks a solver for two legal executions that look the same to the observer but disagree about the event. Each such pair forces every exact solution to buy at least one of its separating probes. A new pair rules out a whole family of plans.

A native [Rattle](kernel/src/main.rt) program checks Boolean obligations. With [`--full-model`](docs/verification.md#one-theorem-for-the-detector-and-its-price), one checked question ties a detector to its observations, proves the price paid, and excludes every cheaper exact classifier on the same network. An impossible case instead supplies a pair that matches on the entire menu. Its contracts use [AnTT proofs](kernel/specs/Lib.antt) of universal circuit evaluation and weighted lower bounds. The [observability theory](theory/src/Lib.antt) establishes why the conflicting pairs matter and when a finite detector exists.

The checker, studio and CLI all run locally. [How it works](docs/architecture.md) covers the compiler, certificate construction and failure modes. [Related work](docs/research.md) places the design alongside existing SAT techniques and on-chip scopes.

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

Use `make test-all` for native, EDA and browser-logic tests. `make check-tour` replays every gallery download. `make quote`, `make adaptive-proof`, `make tracking-proof`, `make scan-proof` and `make channel-proof` recheck the concrete examples in AnTT. Run `make channels` followed by `make axis-proof` for the AXI control proof. `make bench` reproduces the RTL suite. [Small reproductions](CONTRIBUTING.md) of slow proofs, missed optimizations and unsupported cells are especially useful.
