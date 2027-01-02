# Did the sink retire an end-of-frame descriptor?

The downstream unit is waiting for a frame boundary. The quick status view has only FIFO empty and full. Did the sink accept a descriptor marked as the end of a frame at the **fourth active rising edge**, or should the investigation stay upstream? A nonempty queue alone does not establish what the sink consumed.

This test uses [Dan Gisselquist's synchronous FIFO](https://github.com/ZipCPU/wb2axip/blob/2e8d3bc2d26ddc33d1881022a2a2b9d3f0c16b9b/rtl/sfifo.v), granted to the public domain in its header. `stage.py` verifies the existing `integration/stream_fifo/sfifo.v` against its SHA-256 and copies it unchanged. Its Git blob is `3886872c8a0dc6b9d7f0479b0ba2ba35eb1d138c`. The new wrapper stores one marker bit per descriptor in a two-slot queue. There is no fall-through on empty and no write on full, including simultaneous requests. The current head is meaningful only when the queue is nonempty. RAM contents before reset are unconstrained. The sampled reset clears occupancy and pointers.

## Frozen experiment

The bench clocks one synchronous active-high reset then four active cycles numbered 0 through 3. Use `--scope bench.scope --skip 1 --reset-net bench.scope.rst`. Reset is sampled at 5000 ps. The active rising edges are at 15000, 25000, 35000 and 45000 ps. Ask whether `pop && !empty && head` just before the final rise. Keep that event and all paid readings pre-edge throughout.

Compare the following panels on the same VCD.

1. The eight pre-edge bits of `empty` and `full`.
2. Those same eight bits plus the settled `empty` at the rising timestamp of edge 3. Charge that extra panel sample separately. This is an observation of the registered status after the last transfer. It requires no data-input hold. In the bench there are no gate delays, the outputs settle within the rising timestamp and the scoreboard checks those levels 1 ns later. This contract says nothing about sampling a physical pin in its transition aperture.

Offer the same twelve one-bit readings in both cases at unit cost using `--available push=bench.scope.push --available pop=bench.scope.pop --available mark=bench.scope.mark`. Request bits and the incoming marker are free to vary independently at every active cycle, even on rejected or idle transfers. The incident drive in chronological `push pop mark` triples is `100 111 000 010`. These are the testbench stimuli only. Do not constrain the search to those answers.

For each panel keep the first diagnostic and planning results, including errors or unresolved outcomes. Use a 120-second per-analysis limit with the default native search fuel. Report the minimum fixed count, worst adaptive count, and number read on this incident. Distinguish a policy chosen before seeing auxiliary values from one tailored to this capture.

## Competing method and replay

Use an engineer's queue reconstruction. The two flags give the occupancy before each edge. Determine whether a final read succeeded, first using the available flags to infer it if forced, then asking `pop` if necessary. For a successful read, trace the head back to its insertion. In this capture the pre-edge occupancy of the final descriptor is one. Scan preceding edges backwards for the most recent accepted push. A visible count change can force or exclude a push, and a flat nonempty count can hide a simultaneous replacement. When both remain possible, ask that edge's `push`. Inspect only the incoming `mark` at the supplying edge. Compare against also reading all twelve bits. Count cells both here and on the most expensive history matching each panel. Verify all claimed outcomes against the RTL sweep, including every reachable decision leaf. For ambiguity show opposite drives matching every stated reading. Preserve ties and any negative result.

Run from the repository root with the pinned OSS CAD Suite 2026-10-25. Set `fixture` to the directory containing this document and choose a fresh destination. The initial capture used Python 3.13.2 and Icarus 14.0 devel (s20260301-670-g2b8d42dc0-dirty). Only the date field is removed from the VCD.

```sh
(cd "$fixture" && shasum -a 256 -c SHA256SUMS)
python3 -B "$fixture/stage.py" . drain-run --sweep
cmp "$fixture/drain.vcd" drain-run/drain.vcd
```

The optional sweep produces 4096 `TRACE` rows ordered by ascending hexadecimal drive. Columns after the drive are pre-edge empty, pre-edge full, settled empty, settled full and accepted end-of-frame. Each is a hexadecimal nibble with the oldest edge in the high bit. Only the requested panel columns and the offered pre-edge pins are visible to the planner. The testbench checks occupancy, head contents on nonempty cycles and movement against a separate shift queue. Capture creation alone runs one directed drive.
