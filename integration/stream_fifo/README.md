# Detect rejected FIFO writes from two request pins

With simultaneous requests, this [eight-entry, eight-bit FIFO](sfifo.v) accepts only the read when full and only the write when empty. The [project](project.json) sets `OPT_WRITE_ON_FULL=0`.

**One extra tap suffices.** Nine consecutive write requests show why observing `i_wr` alone fails. A read on the eighth edge leaves room for the ninth write. Without the read, that write fails. The [monitor](../../docs/evidence/stream_fifo/bundle/monitor.sv) adds `i_rd` for one unit, exactly the budget. A direct `o_full` tap costs three.

Assert `i_reset` for a rising edge, then clock the [attachment](../../docs/evidence/stream_fifo/bundle/attached.sv) on every FIFO edge, including idle cycles. It maps `probe[0]` to `i_rd` and `probe[1]` to `i_wr`. Just before each active edge, `ww_valid` is high and `ww_alarm` equals `i_wr && o_full`. An alarm sets `ww_sticky` at the edge. Reset suppresses valid and alarm immediately and clears sticky on its edge.

## Why nine states?

From reset, leave one FIFO idle for eight clocks and fill another with eight writes. Give both any number of idle clocks, then one write. Only the full FIFO rejects it. Extending that idle interval defeats any fixed window of the request signals.

Tracking occupancy works indefinitely. For any two different occupancies, write until the larger FIFO rejects a write. The smaller FIFO still accepts it. This distinguishes all nine states for these pins. The [checked machine](../../docs/evidence/stream_fifo/bundle/track.json) uses four state bits and a separate sticky bit.

## Reproduce

From the checkout root with the [checker and EDA tools](../../docs/install.md), replay the 75 native obligations or rebuild the full comparison.

```sh
./ww track integration/stream_fifo/project.json --replay docs/evidence/stream_fifo/bundle --timeout 420
python3 -B integration/stream_fifo/run.py --pdr --route --timeout 1800
```

The [driver](run.py) checks the local copy of [ZipCPU’s public-domain source](https://github.com/ZipCPU/wb2axip/blob/2e8d3bc2d26ddc33d1881022a2a2b9d3f0c16b9b/rtl/sfifo.v) against its [SHA-256 pin](../../benchmarks/holdout.py). It builds and replays a fresh bundle under `build/stream-fifo/`. Choose a fresh `--out` directory for each run.

For CI, `python3 -B integration/stream_fifo/run.py --out build/fifo-ci` keeps native replay, simulation and synthesis. The flags `--route` and `--pdr` add nextpnr routing and ABC model checking.

With Icarus alone, run the [queue test](fifo_tb.sv) against the archived attachment.

```sh
mkdir -p build
out=$(mktemp -d build/fifo-check.XXXXXX)
fifo=integration/stream_fifo
bundle=docs/evidence/stream_fifo/bundle
iverilog -g2012 -s fifo_tb -o "$out/fifo.vvp" "$fifo/sfifo.v" \
    "$bundle/monitor.sv" "$bundle/attached.sv" "$fifo/fifo_tb.sv"
vvp "$out/fifo.vvp"
```

## Independent checks

The testbench compares both FIFOs with a byte queue around rising edges. It sweeps every occupancy, prior sticky value, request pair and incoming byte, then drains the queue. That covers 18,432 active cases plus 72 reset cases with fixed data. Further traffic includes pointer wrap and two histories with 4,097 identical final request samples.

Each monitor passed 286,547 edges including setup and reset. The queue saw 10,545 rejected writes and 1,367 rejected reads. The bench caught six separately compiled faults involving swapped pins, simultaneous transfers, sticky retention, reset validity, write-on-full mode and data corruption.

A separate [miter](miter.sv) compares the original FIFO and each attachment through their ports. ABC’s property-directed reachability check on the Yosys model proved matching flags, fill and nonempty head data, plus correct valid, alarm and sticky for all synchronous binary input histories after reset. ABC found a counterexample in frame 9 when the monitor held its state on every simultaneous request and in frame 2 when the wrapper inverted the data bus.

## Integrated resource counts

The [controls](baseline.sv) keep all FIFO outputs. The direct monitor reads `o_full`. The hand-written counter shares an adder between increment and decrement and uses the same pins as the generated monitor. All three provide valid, alarm and sticky.

| Design | LUT4 | FF | Carry | Packed cells | Estimated Fmax (MHz), seeds 1 / 2 / 3 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Bare FIFO | 76 | 75 | 6 | 148 | 196.6 / 174.9 / 192.9 |
| Direct full tap | 79 | 76 | 6 | 152 | 198.8 / 180.0 / 198.8 |
| Hand-written counter | 86 | 80 | 8 | 161 | 178.2 / 181.9 / 164.7 |
| Generated | 93 | 80 | 6 | 167 | 205.4 / 183.0 / 205.4 |

The generated attachment adds 17 LUT4s and 5 flip-flops to the bare FIFO. Relative to the counter it uses 7 more LUT4s and 2 fewer carry cells. Among the monitors, the direct tap uses the least logic and exceeds the probe budget.

A second development run reproduced the [original measurements](https://github.com/nazeeh111/WireWitness/tree/8fd87b7e8b0acc01e9256fc08b47e48ea0e1b3c4/integration/stream_fifo), including all twelve routes, the simulation and the ABC results. The kernel, proof receipt, platform revision and netlist binding changed. The move table, closed transcript, generated hardware and tool results agree. The second run records the host version string 0.1.0. Its executable digest matches the checker in the [0.1.1 release](https://github.com/nazeeh111/WireWitness/releases/tag/v0.1.1). See the [raw results](results.json) for standalone synthesis, primitive counts, tool versions and individual routes. Yosys `synth_ice40` mapped each complete design with no block RAM. nextpnr targeted 48 MHz on an iCE40-HX8K-CT256. I/O was unconstrained and timing failure was allowed. These estimates do not establish board timing.
