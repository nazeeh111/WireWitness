# When does the pulse code save hardware?

At a delay of 128 clocks, the [AXI-Lite controller](../../integration/axil_write/axil_reg_if_wr.v) and a hand shift register occupied **225** iCE40 logic cells together. A generated observer in three-sample blocks used **183** with the same controller. The [hand ring buffer](hand.sv) needed **109 cells and one embedded RAM**. Whether an engineer can spare that RAM changes the decision.

All four options use `{WREADY, AWREADY, reg_wr_en}`. They report the same [queued-write event](../../integration/axil_write/payload.json) at delay D. Clear suppresses valid and alarm immediately and cancels pending reports on the rising edge. Sticky still shows the previous value until that edge. Sample every active clock, including idle cycles.

## Measurements

The original uninstrumented controller alone used 74 FF, 13 LUT4 and 83 placed logic cells. The table includes **all** monitor registers, including startup and sticky. The installed counts include the original controller and the same direct attachment in every case.

| Delay | Observer | Standalone FF / LUT4 | Standalone cells | Installed FF / LUT4 | Installed cells | RAM blocks |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 64 | Hand shift | 72 / 13 | 79 | 146 / 26 | 160 | 0 |
| 64 | Generated one-sample blocks | 72 / 13 | 79 | 146 / 26 | 160 | 0 |
| 64 | Generated three-sample limit | 51 / 56 | 60 | 125 / 68 | 140 | 0 |
| 64 | Hand ring | 9 / 19 | 26 | 83 / 32 | 107 | 1 |
| 128 | Hand shift | 137 / 14 | 144 | 211 / 27 | 225 | 0 |
| 128 | Generated one-sample blocks | 137 / 14 | 144 | 211 / 27 | 225 | 0 |
| 128 | Generated three-sample limit | 95 / 98 | 102 | 169 / 111 | 183 | 0 |
| 128 | Hand ring | 10 / 22 | 28 | 84 / 35 | 109 | 1 |

**Fewer registers can cost more LUTs.** The D128 three-sample design saves 42 flip-flops and adds 84 LUT4s relative to the hand shift register. Many share a logic cell. Neither the registers nor the LUTs alone predict the placed area. The result changes again when an extra RAM is available. For example, the D128 ring saves 74 more installed logic cells by using one `SB_RAM40_4K`, an entire 4-kbit block even for a one-bit stream. [Lattice memory guide, section 4.5](https://www.latticesemi.com/-/media/LatticeSemi/Documents/ApplicationNotes/MP2/FPGA-TN-02002-1-7-Memory-Usage-Guide-for-iCE40-Devices.ashx?document_id=47775#page=21)

[Raw placements and simulations](hand-results.json) use Yosys `synth_ice40` and nextpnr-ice40 on HX8K CT256, with seeds 1, 7 and 29. Each seed gave the same area for a given design. The target was 48 MHz, with unconstrained pins and timing failure allowed. The records include estimated clock frequencies for all 51 placements. Placement and I/O choices can move those estimates considerably. The comparison uses the controller on which we developed the pulse observer. These are single-device estimates without a board test or a proof of area optimality.

[The Linux repeat](hand-linux.json) used a [fresh build and placements](https://github.com/nazeeh111/WireWitness/actions/runs/51612448129). The two platforms agreed on all 51 logic cell counts, primitives, proof results and simulation counters. Five of the 51 frequency estimates differed. For example, seed 1 for the installed D128 triple blocks gave 193.686 MHz on the Mac host and 159.337 MHz on Linux. This is a reason to measure an installation under its actual constraints. The additional sweep checked all 128 shift delays and 126 valid ring delays, binding the HDL and induction inputs to the aggregate SHA-256 `aeeebd5a95c0ad590552d0ec2661e0b3e9df5a313bbd26a5c676d08cde2b4e52`.

## The two hand baselines

- **Shift.** Both READY signals high make a candidate. The next reading confirms it when all three probes are low. Delay one uses that result directly. Longer delays shift the confirmed answer through D − 1 registers. A saturating counter masks stale data until the first valid answer. The history registers run through clear without reset.
- **Ring.** For D ≥ 3 the fill counter doubles as a circular write address and a separate bit latches when the line first becomes full. Each sample writes the last resolved event. A synchronous read starts D − 2 positions behind the write pointer, allowing one clock for resolution and one for the RAM output. The power-of-two address space is at least D, so live reads and writes always use different addresses. At sample t the RAM output came from a read at t − 1. The addressed slot was written at t − D + 1, when the resolver delivered the event from t − D.

## Checks

[ABC PDR on the controller](../../integration/axil_write/check_spaced.py) establishes the resolver equation after sampled reset, including independent re-arm. The [comparison driver](pulse_hand.py) uses just this equation for the hand reporters. Yosys SAT then checks the reset base and one-step induction against a literal event queue for arbitrary binary inputs satisfying that equation. Only live storage must agree. In the ring, a slot k writes back must contain the event from k + 1 clocks ago for each live k from 1 through D − 2. The RAM proof checks one arbitrary address and the read address on entry. It establishes the relation at the original arbitrary address on exit, which suffices for every slot by universal quantification.

The recorded study checks the shift at D = 1, 2, 3, 4, 10, 64 and 128 and the ring at all five of those delays above two. Each of the 12 checks rejects an inverted confirmation or a wrong RAM distance. At D1 and D4 the direct checks compare with the DUT again using ABC PDR for both the attached and independent-clear cases. The [separate native study](pulse-results.json) binds the four generated monitors by SHA-256.

For each of the four generated standalone monitors, the [translation checker](mapped.md) reads the same Yosys JSON supplied to nextpnr. It checks all register bits, including `ww_memory`, by induction after a sampled clear. The four maps pass eight Yosys SAT checks and reject 16 injected faults. This covers the mapped logic up to the iCE40 cell models. The hand designs and complete installations receive mapped simulation.

Icarus checks each mapped monitor against the running controller, both standalone with independent re-arm and installed with shared reset. The installed comparison checks all 74 original output bits. The [testbench](../../integration/axil_write/observer_tb.sv) gets an isolated long-delay pulse and a burst with a new event every three clocks, crossing multiple address wraps. The 16 mapped tests exercise 30,368 edges in total. These simulations include the Yosys iCE40 RAM model. Source induction and post-map simulation have different scopes.

## Reproduce

Use trusted local files and the [pinned tools](../../docs/install.md). After the complete `pulse.py` run has generated `build/pulse`, run the comparison into a new output file. The optional sweep proves the source induction for the shift at every D from 1 to 128 and for the ring from 3 to 128.

```sh
python3 benchmarks/residual/pulse_hand.py --root build/pulse --out build/pulse/hand.json
python3 benchmarks/residual/pulse_hand.py --sweep
```

Check the archived source bindings and outcomes with Python alone.

```sh
python3 benchmarks/residual/pulse_hand.py --audit benchmarks/residual/hand-results.json --pulse benchmarks/residual/pulse-results.json
```
