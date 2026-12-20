# Test the generated channels on upstream RTL

The [skid-buffer bench](axis_tb.sv) and [CPU bench](requests_tb.sv) connect the saved `ww_channel` and `ww_raw` circuits to the original designs. At each sample they compare both event vectors with the source condition and a hand-packed implementation. Only the declared sender pins X feed the encoder. The receiver has its own pins Y and no memory. All event bits describe the same sample, before a rising edge with reset inactive.

| Contract | Checked rows | Minimum raw bits | Hand-packed bits | Generated bits |
| --- | ---: | ---: | ---: | ---: |
| [Skid buffer from reset](axis.json) | 16 | 2 | 1 | 1 |
| [Skid buffer at arbitrary entry](any.json) | 32 | 3 | 2 | 2 |
| [Memory interface](../../src/wirewitness/examples/requests.json) | 256 | 5 | 2 | 2 |

The [registered experiment](MAPPING.md) compares the code against hand implementations and the default multiplexer path after place and route. The [LUT count study](LUT_PROOF.md) gives the scope of the hardware bounds.

## Run

With [the replay tools](../../docs/install.md) installed, run from the repository root.

```sh
python3 -B integration/channel/run.py --out build/channel-integration
```

Use a fresh output path for each run. The [runner](run.py) downloads missing sources to `build/upstream` and checks their [pinned SHA-256 values](../../benchmarks/sources.json). For offline use, pass `--cache DIR` containing `axis_register.v` and `picorv32.v`. It replays all three [evidence bundles](../../docs/evidence/channel) with `ww encode --replay` before simulating each one. The optional `--simulation-only` switch skips those CLI checks for trusted development bundles. It still checks source, configuration and file hashes. The summary records whether native replay ran.

Inspect [the saved results](results.json) and each `simulation.log`. A `ROW` gives X, Y, event vector and transmitted code in decimal. A `CPU` line adds the edge number first. The runner compares the rows with the saved tables and checks every raw subset. For the encoded lower bound it verifies that every pair in the listed clique has a common Y producing different event vectors. The hand-packed and generated circuits attain that bound. The widths measure a logical interface. They do not establish routing, area or timing savings.

## Skid insertion and refill

On the [32-bit skid register](https://github.com/alexforencich/verilog-axis/blob/48ff7a7e2ef782cf778d47910cf85835c64b1bce/rtl/axis_register.v#L128-L194), X contains input valid S, output valid V and temporary valid T. Y contains upstream ready R and downstream ready D. The events mark an actual valid input stored in the temporary slot and a valid temporary word moved to the output.

The bench checks synchronous active-high reset from all 32 control and input combinations. The arbitrary-entry run then deposits all eight control states. The reachable run drives prefixes of `SD = 00, 10, 10` after reset to visit `RVT = 000, 100, 110, 011`, including the first post-reset sample. It tries all four input pairs at each state, drains the buffer and checks payload order. The inputs need no cross-cycle protocol assumptions.

At arbitrary entry send `S && V` and `T` separately. From reset, R implies an empty temporary slot, and when R is low, V and T agree. One bit `C = T || (S && V)` now suffices. Decode insertion as `C && R && !D` and refill as `C && !R && D`.

Run `make axis-proof` after `make channels` to check the [reset and uniqueness proof](CONTROL.md). Every exact binary encoding agrees on reachable sender inputs up to a swap of the two labels. The [local-input optimizer](../../docs/channels.md#how-many-pins-must-the-encoder-read) uses a separate graph obstruction to reach the same three-pin bound. The reset bundle includes both the width and local-input checks.

## Memory stalls and byte writes

First the bench exercises every Boolean assignment on the [interface](../../src/wirewitness/examples/requests.sv). X carries address bit 31 and four byte enables. Y carries valid, instruction and ready. The receiver identifies a stalled high load, a stalled high store and an accepted high partial store, all on data requests. Pack low addresses, high reads, high partial writes and high full writes as four cases.

Then the [default PicoRV32 core](../../benchmarks/pico_bus.sv) runs with two active-low reset edges and one wait per data request. Its program stores 42, loads it, writes the four byte lanes, loads the assembled word and stores `0x2a2a2a2a` for inspection. The 18 data samples alone witness both lower bounds. Edges 15 and 21 isolate the region bit. Edge 27 versus each of 33, 39, 45 and 51 isolates one byte enable. Edges 33 and 34 share X but need different event vectors.

The first active cycle in this simulation has invalid data and unknown address, instruction and strobe values. A variable index into a constant LUT produced unknown events even though `mem_valid` was low. The exporter now emits conditional expressions so agreeing branches preserve a definite result. The [regression](../../tests/test_channel_lut.py) also checks that a genuinely unknown address remains unknown on a valid load. The formal model is two-state.

A second run forces the encoder's region input low. The runner requires the specific disagreement on the first high store and saves `requests/wrong_region.log`. The formal replay covers the memory interface. The processor execution demonstrates one reachable trace.
