# Diagnose the bus you actually built

A dispatch block accepts offers whenever it is ready. A failed offer is visible on the receipt one clock later. The compact one-clock monitor uses a two-bit bus. The active pins are `offer` at index 0 and `sent` at index 1. Both the monitor and the capture consume the packed word.

From the checkout root run `python3 integration/dispatch/check.py --out build/receipt` with [the local tools](../../docs/install.md). Open `build/receipt/dut.ww_taps/report.html` and compare it with `build/receipt/obscured/report.html`.

## Walk through the capture

```sh
./ww init build/offers --example dispatch
./ww horizon build/offers/project.json --implement 1 --compact -o build/offers/monitor
(
    cd build/offers
    iverilog -g2012 -s tb -o run dispatch.sv monitor/monitor.sv monitor/instrumented.sv \
        ../../integration/dispatch/capture_tb.sv
    vvp run
)
./ww scan build/offers/project.json build/offers/dispatch.vcd \
    --from-horizon build/offers/monitor --tap-bus tb.dut.ww_taps \
    --scope tb --reset-net tb.rst --skip 1 --anchor reset --at 0 -o build/offers/capture
```

Try `tb.obscured` instead of `tb.dut.ww_taps` and use a fresh output directory. The [testbench](capture_tb.sv) records both buses simultaneously. Just one copy has an unknown most-significant bit at sample 1. In the complete recording, three targets fail and five clear. The first failure becomes certain at sample 1. In the other recording the first offer remains ambiguous. Twelve individual readings could settle it. The missing receipt at sample 1 is one of them.

The harness compares every DUT output with the uninstrumented source, checks alarm timing and sticky at each active sample, and compares the decoded timeline against the actual offers. A second exercise connects the same packed bus to `[0:1]` and `[6:5]` aliases. Both must yield the exact original CSV. The example uses binary logic for the actual hardware and introduces X only in the copy for offline diagnosis.

In the [recorded run](results.json), all three complete recordings established failure after one clock. The obscured recording remained ambiguous. [CI](https://github.com/nazeeh111/WireWitness/actions/runs/50694381971) replayed the native questions for each mapping.

## Mapping rules

Pass the absolute name of the VCD vector with `--tap-bus`. The source bundle must be specified by `--from-horizon` or `--from-track` and include hardware. The scanner replays the native certificate and regenerates the monitor before reading the physical pin order. It checks the width and maps pin zero to the vector’s rightmost bit. This is how a packed assignment works even if the destination range is ascending or offset. Do not use this shortcut for a reordered, cropped or concatenated capture. Use explicit `--probe NET=PATH` entries for those recordings.

For replay repeat the same command with `--replay build/offers/capture` in place of `-o build/offers/capture`. The saved scan’s `settings.map` also records the exact individual paths. You can pass that mapping explicitly to replay without the monitor directory. The binding identifies the capture bytes and bit mapping. It cannot establish that a physical cable or trace export preserved the assumed wiring.
