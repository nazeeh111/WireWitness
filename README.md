# WireWitness

[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](pyproject.toml)
[![Verify](https://github.com/nazeeh111/WireWitness/actions/workflows/verify.yml/badge.svg)](https://github.com/nazeeh111/WireWitness/actions/workflows/verify.yml)
[![Studio](https://img.shields.io/badge/studio-offline%20demo-78e4ca.svg)](https://nazeeh111.github.io/WireWitness/)

**Did the controller accept another write while its last response was stalled?** Give WireWitness your RTL, a Boolean event and a menu of probes with costs. It can find a minimum-price observation plan, emit a synthesizable SystemVerilog monitor, or show two executions that look identical and require opposite answers. After capture, it can tell you when a VCD became conclusive and which missing reading would settle an ambiguity.

[**Try the six traces**](https://nazeeh111.github.io/WireWitness/state.html) · [**Get the Linux compiler**](docs/install.md#linux-download-with-native-checker) · [Bring your RTL](docs/projects.md) · [Proof guide](docs/verification.md) · [Benchmarks](benchmarks/README.md)

[![Two AXI-Lite simulations. Both alarms rise at sample 6. Only run F queued another write at 5 and must alarm at 9.](docs/media/state.svg)](https://nazeeh111.github.io/WireWitness/state.html)

## A two-minute experiment

1. [Open the AXI-Lite traces](https://nazeeh111.github.io/WireWitness/state.html). At sample 6 the controller offers the same 78 bits in all six runs. They stay identical through sample 9. Inspect **B** and **F**. Dropping the top memory bit leaves both with `01`.
2. Select **Inspect write**. Only F queued another write at sample 5. The three probe bits settled that question at sample 6. The alarm must deliver the answer at 9.
3. Switch to **3 bits**. Every run now has a distinct code. All six future alarm strings differ, so *any* two-bit encoding would fail. Download the project to replay the evidence or open the VCD in a waveform viewer.

The compiler found a six-state implementation. Three data bits are necessary and sufficient under [this reporting contract](integration/axil_write/delay-family.md). The monitor also needs a startup counter and a sticky flag. The [native Rattle checker](kernel/src/main.rt) replays the Boolean evidence. [AnTT proofs](docs/verification.md#the-decoded-four-clock-axi-lite-controller) connect the decoded controller and monitor equations to the result. Both tools come from [Anthropic’s Rattle project](https://github.com/anthropics/rattle).

## Compile your first monitor

For a browser-only tour, [open the studio](https://nazeeh111.github.io/WireWitness/) or run `python3 ww studio --offline studio.html`. The file contains six recorded projects, their RTL, waveforms and downloadable evidence. New compilations run locally.

For checked results, [install](docs/install.md) Python 3.10+, Yosys, Z3, Icarus Verilog and the native checker. The [Linux x86-64 archive](https://github.com/nazeeh111/WireWitness/releases/latest) includes the checker. The Python host has no third-party runtime dependencies. Run these commands in the archive or checkout root with fresh output paths.

```sh
./ww doctor
./ww init lab
./ww sweep lab/project.json --through 2
./ww build lab/project.json --delay 1 --full-model --synth -o result
./ww verify lab/project.json result --delay 1 --full-model
```

The mailbox costs two extra probes at delay zero and none after one clock. Open `result/report.html` to inspect the histories, probe prices, HDL and proof. To edit the design locally, run `./ww studio lab/project.json`. [The project format](docs/projects.md) explains how to set a clock, reset, event, assumptions, observed signals and candidate prices. Treat RTL and EDA inputs as trusted local code.

## How much hardware will the trigger cost?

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
| See why a missing beat became certain four clocks later | [Replay a VCD](https://nazeeh111.github.io/WireWitness/scan.html) · [`ww scan`](docs/scan.md) |
| Find the next reading to retrieve from this same run | [`ww diagnose` and `ww resolve`](docs/readings.md) |
| Decide what can still be reported with too few probes | [Possible and certain outputs](docs/guards.md) |
| Trade history and latency against probe cost | [Explore every deadline](https://nazeeh111.github.io/WireWitness/horizon.html) · [`ww horizon`](docs/horizon.md) |
| Prove a million more samples still won’t help | [FIFO experiment](https://nazeeh111.github.io/WireWitness/memory.html) · [`ww track`](docs/tracking.md) |
| Decide whether a second trace wire saves a register | [Eight SERV purchases](integration/serv/menu.md) · [Compare readings](https://nazeeh111.github.io/WireWitness/horizon.html#handoff) |
| Share a narrow observation bus across events | [PicoRV32 transfer](https://nazeeh111.github.io/WireWitness/channel.html) · [`ww encode`](docs/channels.md) |
| Install a trigger and read back the trace | [WBScope walkthrough](integration/wbscope/README.md) |
| Compare equally priced designs after synthesis | [`ww variants`](docs/variants.md) · [Worked examples](docs/examples.md) |

## What a check means

A collision forces every exact observer to distinguish that pair of legal executions. One pair can eliminate a whole family of proposed probe sets. With [`--full-model`](docs/verification.md#one-theorem-for-the-detector-and-its-price), a joint check can tie the circuit, detector, observations and minimum price to one problem. A claim about probe price alone says nothing about minimum mapped area.

**Research preview.** The model is single-clock and two-state. `build` checks a stated window. `track` can cover every legal finite run from reset. A search limit leaves the question open. RTL elaboration, readers and the host construction of proof questions remain trusted. Yosys SAT, ABC PDR, simulation and placement are separate checks. No physical board results are claimed.

[Proof sources and assumptions](docs/verification.md) · [Architecture](docs/architecture.md) · [Related work](docs/research.md) · [Engineering record](docs/decisions.md) · [Earlier tracker pricing correction](docs/projects.md#probe-pricing-correction-in-030)

## Reproduce and contribute

Use `make test-all` for the native, EDA and interface tests, `make check-tour` for gallery downloads and `make check-logic` for both AnTT kernels. [Reproduce the benchmarks](benchmarks/README.md) or [run the concrete AXI proofs](docs/pulse.md). Small reproductions of slow proofs, unsupported cells or unexpected mappings are especially useful.

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Apache-2.0](LICENSE) · [Third-party notices](NOTICE)
