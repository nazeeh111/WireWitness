# What happened to the launch pulse?

A valid bit enters a JPEG inverse transform. Four clocks later it reaches the last arithmetic stage. An image boundary at that edge can erase it before it reaches the output. In the second design, a rotation tag travels 18 clocks when the pipeline runs continuously. A stalled first clock can discard the tag entirely.

These examples let you plan a tap, replay the exported monitor on the original RTL and diagnose two lost readings. The input is the launch signal at each isolated module boundary. No claim is made about image reconstruction or rotation accuracy.

[Read the 127-clock results and run the offline audit](results.md) · [Raw measurements](results.json)

## Reproduce the experiment

Run from the WireWitness root with Python 3.10+, Icarus Verilog (`iverilog` and `vvp`), Yosys and the [WireWitness toolchain](../../README.md). The package contains the harnesses, projects and a small clock-enable wrapper. Supply the upstream RTL locally with `--source-dir /path/to/checkout` or opt into a one-file download with `--fetch`. Both paths check the pinned SHA-256 before staging or compiling. Use trusted local inputs and keep the generated bundles private if they include upstream code.

```sh
work=$(mktemp -d)
case_name=jpeg
plan=b126
harness=integration/transport/holdout.py

python3 "$harness" "$case_name" --fetch --materialize "$work/input"
./ww allocate "$work/input/single.json" --pipeline --delay 127 --history 0 \
    --timeout 600 -o "$work/allocation"
python3 "$harness" "$case_name" --source-dir "$work/input" \
    --monitor "$work/allocation/$plan-monitor.sv" --vcd "$work/capture.vcd" \
    > "$work/simulation.json"
./ww scan "$work/input/single.json" "$work/capture.vcd" \
    --from-allocation "$work/allocation" --plan "$plan" --tap-bus top.tap \
    --clock top.clk --reset-net top.reset --skip 1 --anchor reset \
    --at 0 --timeout 600 -o "$work/report"
```

For the rotation case, use a fresh work directory with `case_name=cordic` and `plan=b118`. Materialization creates the entire priced menu in `jpeg.json` or `cordic.json` and a separate `single.json` with just the indicated tap. The two single-tap experiments use these settings.

| Case | Launch event | Selected raw tap | Age | Additional data bits at deadline 127 |
| --- | --- | --- | ---: | ---: |
| JPEG | `inport_valid_i` | `out_stg0_valid_q` | 1 | 126 |
| CORDIC | `i_aux` | `dut.ax[8]` | 9 | 118 |

Open `$work/report/report.html`. The VCD re-times pre-edge readings from one simulated episode onto a 10 ns grid. A measured reset comes first. The next eight launch samples read **10101101** in time order. The exporter replaces tap samples at age and age + 3 with X. These are deliberately missing measurements. The DUT and monitor saw the intact signal. Only `top.tap` goes to the decoder. Keep `top.truth` for checking the answers.

At sample 0 the launch could be either value. Change `--at` to 1 or 2 and choose fresh output directories to inspect a clear sample and a hit. Each becomes decidable when the corresponding tap arrives. Sample 3 remains ambiguous. So do the final sample in JPEG and the final nine samples in CORDIC, whose readings fall beyond the capture. The fixed hardware reporting deadline is independent of this earliest decision time.

## What the harness checks

The [testbench](bench.sv) drives the inputs at falling edges, checks the next pre-edge values and checks sticky state after the rising edge. It applies all 256 eight-bit launch words, then zeros for at least the deadline plus twelve clocks per word. It also cancels reports with a sampled reset just before and exactly on the first deadline and tests a fresh pulse after each reset. Two unmodified instances provide a same-input comparison of all original outputs while one feeds the monitor. This checks a simulation connection only. Verification of the exported netlist and native certificates belongs to the compiler workflow.

- [JPEG](jpeg.vh) repeats every word with an image-start pulse at sample 4. Compare a lone launch with no launch. The stage-3 valid bits differ at sample 4 while the output valid histories agree. Without the flush the pulse reaches output valid at sample 11. The four stage taps have ages 1–4. The input RAM in the parent decoder can restrict the possible launch patterns.
- [CORDIC](cordic.vh) checks all 17 internal tag registers and the output register with [enable tied high](cordic_stream.v). The menu uses ages 1, 5, 9, 17 and 18. Two extra instances use the original enable interface. The same lone pulse launched with enable low at sample 0 leaves every tag identical to a run without the pulse.

For a different plan, pass its matching `--age` and `--delay` along with `--monitor`. The harness accepts a standalone `ww_monitor` with inputs `clk`, `clear`, `probe[0:0]` and outputs `valid`, `alarm`, `sticky`. Omitting `--monitor` runs a [handwritten FIFO](baseline.sv). The JSON identifies the adapter, source and monitor digests, simulation times, pulse calibration and checked sample counts.

## Independent check of all 48 JPEG cases

[reference.py](reference.py) works from the 32 measured transitions of the four valid bits and one binary launch. Stage 0 occupies the low bit. For state q and launch x, table entry 2q + x gives the next state. The bench requires every row to be visited and consistent. The finite reference assumes this projection suffices. Simulation alone cannot establish that for every hidden state of the original RTL.

For each of 16 tap subsets and three deadlines, the reference examines all 1,024 ten-sample histories of that model. It saves colliding prefixes when opposite reports are required on identical observations. For each remaining case, a graph connects pending words that must already occupy different data states immediately before the first report. Under the same zero continuation, those words require unequal outputs before a distinguishing tap becomes visible. A clique gives a lower bound at the same phase and with sticky still clear. Exhaustive traversal of the finite model paired with candidate FIFOs supplies matching upper bounds.

The JSON contains the collisions, cliques, selected FIFO inputs and curves under `reference`. The 21 collisions and 27 matched bounds give the following results with synthetic stage prices 1, 2, 4, 7. Use `./ww allocate "$work/input/jpeg.json" --pipeline --history 0 --delay 4 -o "$work/menu"` for the corresponding compiler comparison.

| Deadline | Infeasible subsets | (Data states, minimum price) |
| ---: | ---: | --- |
| 0 | 16 | No feasible subset |
| 2 | 4 | (1, 2), (2, 1) |
| 4 | 1 | (1, 7), (2, 4), (4, 2), (8, 1) |

Data states exclude startup and sticky. The finite enumeration covers only these small JPEG deadlines. The 127-cycle simulation tests timing and cancellation.

## Upstream inputs

- [JPEG horizontal IDCT](https://github.com/ultraembedded/core_jpeg/blob/bb03cce45d0b7459d395486e9e1db3de1b416bd2/src_v/jpeg_idct_x.v) © 2020 Ultra-Embedded.com, [Apache-2.0](https://github.com/ultraembedded/core_jpeg/blob/bb03cce45d0b7459d395486e9e1db3de1b416bd2/LICENSE). Commit `bb03cce45d0b7459d395486e9e1db3de1b416bd2`, SHA-256 `61644de7c6b5718b05b381b1f268889a59e2a075041af86ff2f629f6912058af`.
- [CORDIC vector rotator](https://github.com/ZipCPU/cordic/blob/8ede08a1865d87a357a3a2c188206e843dd9bde6/rtl/cordic.v) © 2017–2024 Gisselquist Technology, LLC, [LGPL-3.0-or-later](https://github.com/ZipCPU/cordic/blob/8ede08a1865d87a357a3a2c188206e843dd9bde6/rtl/cordic.v#L22-L42). Commit `8ede08a1865d87a357a3a2c188206e843dd9bde6`, SHA-256 `b6f31f02ccb26f9e1e1456897ed1c352cd4f238a6cd6abaed3dd12e741549d0d`.
