# A missing bit on a 71-bit AXI-Lite payload capture

A write reaches both ready channels at sample 128. Did it arrive while a previous response was still stalled? In the recording, the answer becomes clear one clock later. Hide just the register write enable on that clock and **both answers fit all 9,230 payload readings**.

Run the experiment in a checkout with the [native and EDA tools](../../docs/install.md). It uses the same [upstream RTL](axil_reg_if_wr.v) and [six candidate probes](project.json) as the [control study](README.md). The [wide project](payload.json) adds only the visible address, protection, data and byte strobes.

```sh
make wide-axi
```

This makes the following workflow available, including the actual VCD from Icarus. To repeat the full experiment choose a fresh `WIDE_ROOT`. To inspect the missing sample using the same plant, run

```sh
./ww scan integration/axil_write/payload.json build/wide-axi/capture/original/capture.vcd \
  --from-horizon build/wide-axi/observer --scope wide_axi_tb \
  --skip 1 --anchor reset --reset-net wide_axi_tb.rst --at 128 \
  --probe s_axil_awaddr=wide_axi_tb.s_axil_awaddr --probe s_axil_awprot=wide_axi_tb.s_axil_awprot \
  --probe s_axil_wdata=wide_axi_tb.s_axil_wdata --probe s_axil_wstrb=wide_axi_tb.s_axil_wstrb \
  --probe s_axil_awready=wide_axi_tb.s_axil_awready --probe s_axil_wready=wide_axi_tb.s_axil_wready \
  --probe reg_wr_en=wide_axi_tb.missing_en -o build/explain-128
```

Open `build/explain-128/report.html`. Switch `--from-horizon build/wide-axi/observer` to `--independent` for fresh discovery. To check a saved scan, replace the source of the model and the output option with `--replay build/explain-128` and keep the same sampling options.

| Read any one of these | Sample | Value confirming the stall |
| --- | ---: | ---: |
| `s_axil_bready` | 128 | 0 |
| `reg_wr_en` | 129 | 0 |
| `s_axil_bvalid` | 129 | 1 |

The opposite level excludes a stall. These are readings from the **same run**. The unaltered trace uses the second option.

## Why this fits

The design has 17 reachable control states and 208 distinct combinations of source, control word, event and successor. Including the payload would distinguish 208 × 2⁷¹ such combinations. That exceeds the 4,096-row explicit limit. It does not mean the design has that many registers or that WireWitness visited that many transitions.

The [projection proof](../../docs/verification.md#independent-payloads) groups all those choices without giving a discount on any probe group. **The data path is still real.** Data can affect the registered write outputs even when it never affects the control question. The [bench](wide_axi_tb.sv) drives both attached and flattened integrations alongside the original. It checks every output bit on the same traffic, repeats with all 71 bits complemented and tries the other reset images. It also checks the alarm against the original control wires and deliberately connects BVALID in place of the write enable.

The [driver](check_wide_axi.py) runs a second monitor of possible histories over a separately written occupancy model. The two implementations must agree on the entire timeline and every proposed decisive reading. The full and control-only recordings must give identical local transfer questions. For both possible outcomes it also reconstructs concrete input words and plays the histories through the original RTL. This checks the sampled histories by simulation. The [formal guarantees](../../docs/verification.md) concern the translated model.

## What ran on Linux

The [recorded job](https://github.com/nazeeh111/WireWitness/actions/runs/50707021238) ran on [the explicit opt-in revision](https://github.com/nazeeh111/WireWitness/tree/b8607e485f7508df6b324954b5eecca7627d81ab). It used GNU time `%e %U %S %M %x` on Ubuntu 24.04. The [raw measurements](payload-results.json) include tool versions, checker and artifact digests, CPU and wall times, peak RSS and results. These are single observations on one shared runner. The largest resident process is not a sum over concurrent processes. VCD headers can carry the simulation date, so replays bind their own captures.

| Operation | Wall time | Peak KiB | Result |
| --- | ---: | ---: | --- |
| Explicit wide discovery, no export | 90.49 s | 90,644 | Time limit, no verdict |
| Control profile, build and map | 2.20 s | 75,468 | 273 native obligations |
| Wide profile, build and map | 2.37 s | 84,468 | 344 native obligations |
| Replay the wide monitor | 1.27 s | 96,052 | Same 344 questions |
| Simulate, scan five times and replay | 4.74 s | 68,688 | All five agreed with the oracle |
| Masked scan from source | 0.94 s | 42,124 | Same 412 questions as model reuse |

The two profiles yielded **byte-identical** `monitor.sv` files with six LUT4s and four flip-flops in standalone iCE40 synthesis. The cheapest immediate plan costs five units and a one-clock deadline costs two. Both costs are extra probe prices on the given menu. Synthesis does not measure timing or the physical cost of routing 71 pre-existing taps.

All 71 payload bits changed across 34 writes. Both integrations preserved all 74 DUT outputs in the simulation and reported nine events. The miswired monitor disagreed on 24 clocks. The incomplete capture gave 121 clear, eight failure and one ambiguous event. All six reconstructed histories matched the original simulation model on the required readings across 778 samples and 55,236 known payload bits. A complete recording can have opposed histories through clock 128, before the decisive reading at 129.

To repeat the explicit timeout comparison, use the [recorded checkout](https://github.com/nazeeh111/WireWitness/tree/b8607e485f7508df6b324954b5eecca7627d81ab) and `./ww horizon integration/axil_write/payload.json --lookback finite --timeout 90 -o build/explicit`. New versions detect when the lower bound already exceeds the explicit capacity and automatically try the certified projection for fresh delay plans and scans. This comparison establishes feasibility at the stated limit. It does not estimate time to enumerate an unbounded table.
