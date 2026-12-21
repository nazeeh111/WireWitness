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
