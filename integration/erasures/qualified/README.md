# What does it cost to know that a sample was lost?

[Try the pulse lab](https://nazeeh111.github.io/WireWitness/loss.html) · [Build a monitor](../../../docs/qualify.md) · [Raw measurements](results.json) · [Reproduction run](https://github.com/nazeeh111/WireWitness/actions/runs/51972317633)

Keep the same two physical taps on the [128-stage OpenTitan filter](../deep/). Report each input exactly 127 clocks later. Can the monitor still tell a clear result from a missing reading when every copy can disappear?

**Yes.** In one test the recorder delivered exactly one lane per clock, yet 256 of 506 due events lost both copies. The monitor reported unknown for each one. Across the entire test, 514 of the 1,034 unknowns hid high input bits. A high input is the chosen trigger in this experiment. It does not imply a bug in the filter.

With a spare RAM, [share a word between gaps](word.md). This reduces the two-tap installation from 428 to 256 logic cells. A separate three-tap case compares one shared memory with a conventional memory per gap.

## What to build

Use the default `--block 1` when logic is tight. On this design, packing five ternary digits per block saved 38 flip-flops but cost 627 extra placed logic cells. Each block needs arithmetic to evict the oldest digit and insert another. A two-digit block needs the same four data bits as two single-digit cells and still pays for arithmetic.

| Filter plus monitor | Data bits | FF | LUT4 | Logic cells | Estimated MHz, median (range) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original filter | — | 128 | 88 | 218 | 133.8 (128.9–154.3) |
| One copy guaranteed | 96 | 233 | 103 | 331 | 127.4 (124.2–127.9) |
| [Handwritten seen and value queues](reference.sv) | 192 | 329 | 104 | 434 | 134.8 (132.8–140.9) |
| One digit | 192 | 329 | 105 | 428 | 123.0 (122.1–140.4) |
| Two digits | 192 | 329 | 830 | 1,010 | 138.1 (130.8–139.6) |
| Three digits | 160 | 297 | 744 | 1,131 | 129.5 (125.6–132.3) |
| Four digits | 168 | 305 | 848 | 1,147 | 122.1 (116.0–122.5) |
| Five digits | 154 | 291 | 789 | 1,055 | 116.7 (107.7–122.0) |

The first two rows give context. Neither produces a `known` signal. The remaining six have the same deadline and output contract. The one-digit design used six fewer cells than the handwritten implementation and had a lower median frequency estimate. The differences are specific to this device, RTL and mapping. There is no general area or frequency ranking.

The [project](../deep/project.json) uses `Cycles=128` and `AsyncOn=0` with the original lowRISC [RTL and license record](../../filters/protocol.json). Plan `b96` costs five project units. Its internal signals arrive at ages 127 and 31 in physical bus order. There are 96 pending launches. At arbitrary marked losses, the [data bound](../../../theory/ternary/Lib.antt) requires exactly 3⁹⁶ distinguishable codes, or at least 153 binary digits. Nineteen five-digit blocks and a one-digit tail take 154. Each monitor also pays for eight startup bits and a sticky flag. The bound excludes those control bits and says nothing about area after mapping.

## Reproduce the comparison

From the repository root, use the [pinned Linux tools](../../../docs/install.md) and a fresh output directory.

```sh
python3 -B integration/erasures/qualified/run.py --out build/qualified --compare
```

The [driver](run.py) copies verified upstream bytes, constructs the curve, replays it before each qualification, and replays each resulting certificate without its original curve directory as an input. `--compare` checks the logical results, input digests, closed frames and generated hardware. It reports the local and recorded checker identities separately. Runtime, memory, placement and timing are measurements. The command records fresh measurements without requiring them to match a different machine.

* **Native proof.** Rattle checks the allocation, shift and Boolean endpoint questions and six or seven distinct local NAND tables for each reporter. The five-digit variant checks 1,169 local rows across seven tables. The [AnTT results](../../../docs/verification.md#when-every-marked-copy-can-be-absent) cover the data alphabet, sampled reset and propagation through the packed blocks. The host constructs the questions and connects the mathematical model to the exported netlist.
* **Installation.** The [Yosys invariant](invariant.sv) compares the actual installed circuit to the original filter and independent input and receipt queues. It checks DUT outputs, phase, encoded history, prior sticky and the deadline flags. [One-step induction](induct.ys) closed on all five variants for arbitrary binary inputs, enable, flags and further sampled resets. The initial step applies reset. Swapping the flag pins produced a counterexample. The proof uses `async2sync` and excludes between-edge reset pulses. See the [negative example](../deep/README.md).
* **Simulation.** The [Icarus bench](bench.sv) compares each installation, a freestanding monitor with absent payloads set to X or deliberately wrong values, a handwritten reporter, the original DUT and an independent scoreboard. All five runs used identical stimuli. Each contained eight sampled resets, 4,614 active samples and 3,542 deadlines, with 2,508 known results including 1,286 highs. The handwritten logic combines truthful readings with OR. A conflicting pair of marked readings violates the contract and may produce a different result.
* **Mapping.** Yosys and nextpnr targeted an iCE40 HX8K CT256 at 48 MHz with unconstrained pins. For each installed design, the table uses seeds 1, 7 and 23. Logic-cell counts were stable across the seeds. The JSON also records standalone results for seed 1. These are place-and-route estimates. No board, acquisition hardware or physical timing was tested.

The [recorded run](https://github.com/nazeeh111/WireWitness/actions/runs/51972317633) used [revision 88da7dc](https://github.com/nazeeh111/WireWitness/tree/88da7dcd5b235a3e546bc197c72cb7fc749e3014), CPython 3.13.18, Yosys 0.70+219 and Icarus 14.0 from OSS CAD Suite 2026-10-25. The study took 83.76 seconds for all configurations and routes. Linux reported 351,320 KiB as maximum child RSS. Single qualification builds took 0.99–1.83 s including installation checks. Replay with `--no-eda` took 0.42–0.44 s, including Yosys import and Rattle. These are single-run times on a hosted runner.
