# A missing beat on an AXI skid register

At sample 2, the scope loses input valid while the output is stalled. Did a new beat enter the temporary slot? In [refill](refill.vcd) and [empty](empty.vcd), all pre-edge readings agree through sample 5. At sample 6, **one output-valid bit distinguishes them**. Erase only that bit in [unresolved](unresolved.vcd) and the entire eight-clock capture admits both answers.

The target is `genblk1.store_axis_input_to_temp && s_axis_tvalid` on the [unmodified AXI Stream register](https://github.com/alexforencich/verilog-axis/blob/48ff7a7e2ef782cf778d47910cf85835c64b1bce/rtl/axis_register.v). Insertion is a normal event. The verdict name `failure` means that the target occurred. The [project](project.json) selects a 32-bit datapath and skid-buffer mode. Control symbols are upstream valid and ready (`S` and `R`), then downstream valid and ready (`V` and `D`).

| Capture | Observations omitted | Target at sample 2 | First decisive sample |
| --- | --- | --- | ---: |
| `complete` | None | Insertion | 2 |
| `ready` | S2 | Insertion | 3 |
| `late_ready` | S2, R3, R4 | Insertion | 5 |
| `refill` | S2, R3, R4, R5 | Insertion | 6 |
| `empty` | Same omissions, with no offered beat at 2 | Clear | 6 |
| `unresolved` | S2, R3, R4, R5, V6 | Ambiguous | — |

Samples are zero-based after reset. In `refill` the sink accepts the original output at sample 5. If a beat arrived during the earlier stall, it refills the output and `V6` remains high. In `empty` the output instead becomes invalid. The two full input histories in `unresolved` differ at S2. The paths also expose the missing beat through the complements of R3, R4 and R5. Any one of those five readings from **this execution** would suffice.

**Watch the clock edge.** At VCD timestamp 22000 in `refill.vcd`, Icarus writes the output-valid change `0#` before the rising clock `1!`. Both records belong to one timestamp. The sampled output-valid value is still one because the target uses the state before that edge. Reading that single bit after the update would make this observation indistinguishable from the clear case.

## Independent oracle

The [protocol](protocol.json) fixes the circuit hash, reset and sample phase, ten directed cases, predictions for key targets, and a deterministic recipe for 64 more input and dropout patterns. These were fixed before the measurements. The traces are held out for this exercise. The design itself is also used by other WireWitness experiments.

[The Icarus bench](axis_tb.sv) drives a synchronous reset and eight active edges for every one of the 65,536 possible sequences of the two binary input controls S and D. It samples the four pins and the internal event before each edge, yielding 524,288 comparisons against the handshake condition. It never writes the register state. The scope alone sees X or Z in place of lost readings.

[The reference program](axis_scan.py) assigns one bit to each complete simulated trajectory. For each observed prefix it intersects sets of matching paths, keeping both values for a missing bit. For each target it finds the first prefix with only one event value remaining. Every partial input sequence in this experiment can be extended to eight samples because there are no input assumptions. The program reads the VCD independently and checks it against the pre-edge samples, including timestamp groups in which the DUT updates before the clock change appears in the dump. It imports no WireWitness code, Yosys netlist, or extracted transition table.

| Oracle set | Compatible captures | Immediate | Delayed | Still ambiguous | Contradictory captures |
| --- | ---: | ---: | ---: | ---: | ---: |
| Ten directed cases | 8 | 56 | 6 | 2 | 2 |
| Deterministic challenge | 64 | 379 | 66 | 67 | 0 |

The three outcome columns count targets on compatible captures. Both corrupted captures must be rejected as a whole. `bad_ready` first contradicts the design at 5 and `bad_refill` at 6. Earlier online verdicts remain useful for debugging the alignment. The [recorded timelines](expected.csv) include all 592 samples and [the receipt](results.json) identifies the bench and complete path sweep.

The optional [single-reading check](single_reads.py) considers every missing bit in the last ambiguous prefix for each target. For delayed decisions it excludes the decisive sample and everything later. For persistent ambiguity it uses the whole capture. It partitions the remaining trajectories by each possible reading and requires opposite conclusive answers. [One reading sufficed](single_reads.json) on 68 of 141 targets that were ambiguous at the target edge. This additional analysis was run after the primary experiment.

## Cross-checks

[Measured results](measured.json) give the input hash, timeline hash, closed transcript hash, question count and bytes for one primary explanation per capture. The 74 primary scans use 5,027 native questions including 2,807 distinct local transfers counted separately within each run. Their closed transcripts total 3,626,107 bytes. Each primary scan is replayed. Extra focus points for the reading comparison use their own checks and are excluded from these totals.

- The [four interactive cases](../../docs/scan.html) include two opposite verdicts, persistent ambiguity and a contradiction. [AnTT](../../docs/evidence/axis_scan/antt.json) checks all four timelines over a quoted 16-edge relation, the earliest decisive or conflicting samples, the three pairs of paths and all 13 recommended readings. Use `make scan-proof` with the pinned Linux AnTT tools.
- [Exhaustive differential tests](../../tests/check_scans.py) cover 203,877 combinations of a two-state graph with at most four edges, a nonempty initial set and three partial samples. Finite paths may end in dead ends.
- [Independent bit-parallel tests](../../tests/check_scan_transfers.py) evaluate the five AXI NAND networks on every input and proposed answer, including incorrect answers. Across the five networks that gives 337,657,856 assignments with both constant seeds fixed. The reading reference enumerates all four possible Boolean decoders. These are finite software tests. The native checker also [rejects a flipped answer](../../tests/test_scan.py) in each of the five operations.

## Reproduction

From the repository root, `make scan-check` runs the entire comparison, including the native transition checks and fresh replay for every capture. It uses the [bundled MIT-licensed RTL](axis_register.v) and needs no network. To repeat the experiment with a fresh destination set `SCAN_ROOT=build/another-scan` on the make command line.

To regenerate only the independent answers, run these commands from this directory with Python 3.10+, `iverilog` and `vvp`. Use a fresh output directory.

```sh
python3 axis_scan.py generate --rtl axis_register.v --out /tmp/axis-oracle --challenge
cmp expected.csv /tmp/axis-oracle/expected.csv
python3 single_reads.py /tmp/axis-oracle --out /tmp/axis-readings.json
cmp single_reads.json /tmp/axis-readings.json
```

The generated directory contains the project, source, and VCDs such as `refill.vcd`. Use the scope `axis_bench.probe`, the measured reset `axis_bench.probe.rst` and one skipped reset edge. Anchor the first selected edge immediately after this reset. Keep all eight active samples.

Store each scan bundle under its case name, for example `/tmp/scans/refill/timeline.csv` and `/tmp/scans/refill/report.json`. Compare selected cases with the command below, or omit `--only` to score every generated case.

```sh
python3 axis_scan.py compare --oracle /tmp/axis-oracle --scans /tmp/scans \
  --only refill empty unresolved bad_ready bad_refill
```

A comparison checks the sample number and timestamp, online and final verdicts, first decision and delay, exclusive end of each surviving event branch on compatible captures, and the first conflict on contradictory captures. Native certificate replay remains a separate check.

## Limits

The exhaustive simulation covers binary controls for eight active samples with fixed payload and sidebands. It includes arbitrary input controls, including sequences a compliant AXI producer would avoid. The event and visible pins are independent of payload in this module. The simulation supplies finite test evidence for one configuration. It provides no guarantee for other clocks, payload behavior, arbitrary-length traces, or physical hardware.
