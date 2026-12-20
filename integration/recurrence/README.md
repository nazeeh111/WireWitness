# When does arithmetic save logic?

The [eight-entry ZipCPU FIFO](../stream_fifo/README.md) needs nine distinguishable monitor states to detect rejected writes from read and write requests. The same nine states can drive a transition table or an arithmetic update. This experiment holds the probes, state relation and event fixed while changing the implementation.

## Reproduce

Run from a source checkout with the [Linux checker and pinned EDA tools](../../docs/install.md). Use a fresh output path for each run.

```sh
make recurrence
```

The Make target includes the optional Ibex run and the [audit](audit.py). To run without downloading Ibex, use `python3 integration/recurrence/compare.py --route --pdr --out build/recurrence.json`. The [driver](compare.py) writes one JSON report. It uses temporary directories for bundles, netlists and layouts. Omit `--route` and `--pdr` for a shorter run with native replay, source checks, mapped simulation, step equivalence and queue tests. Inspect a single hardware bundle with these commands.

```sh
./ww track integration/stream_fifo/project.json --recurrence --synth -o build/fifo-arithmetic
./ww track integration/stream_fifo/project.json --replay build/fifo-arithmetic
```

## What to compare

The standalone iCE40 synthesis comparison used the pinned toolchain. In the JSON, compare `cases.fifo8.table` and `cases.fifo8.recurrence`, then repeat for the other profiles.

| Profile | Table LUT4 | Arithmetic LUT4 | Added carry cells | FF in either |
|---|---:|---:|---:|---:|
| Four-entry FIFO | 12 | 9 | 1 | 4 |
| Eight-entry FIFO | 17 | 10 | 2 | 5 |
| Sixteen-entry FIFO | 24 | 13 | 3 | 6 |
| Four-slot scheduler | 5 | 6 | 0 | 3 |
| Optional four-bit Ibex | 8 | 7 | 4 | 5 |

The [scheduler](../../src/wirewitness/examples/phase.sv) observes advance and request. Its small table uses one fewer LUT4. Ibex saves one LUT4 at the cost of four carry cells.

For the whole design, `cases.fifo8.fifo.designs` contains the bare FIFO, a [hand counter](../stream_fifo/baseline.sv), the table and the recovered update. Subtract bare counts for instrumentation overhead. Routing reuses each netlist across seeds 1–3 on an iCE40-HX8K-CT256 at a 48 MHz target. Pins are unconstrained and timing failure is allowed. Packed area and estimated frequency can favor different designs. These are tool estimates only.

## What happened inside the complete FIFO?

[The Linux run](https://github.com/nazeeh111/WireWitness/actions/runs/50680238720) used [commit a62b3b6](https://github.com/nazeeh111/WireWitness/tree/a62b3b6d3fee003d0fcf6003a56de981ae72db8d). [The full record](results.json) includes all five observer pairs, design hashes, the checker identity, exact closed transcript digests, implementation checks and the measured times. These development measurements precede the version bump. The cases were selected during development. The parameter variations and the scheduler regression are engineering comparisons, with no claim of a representative distribution.

| Complete design | LUT4 | FF | Carry | Packed logic cells | Estimated clock MHz, seeds 1 / 2 / 3 |
|---|---:|---:|---:|---:|---|
| Bare | 76 | 75 | 6 | 148 | 198.807 / 207.771 / 195.008 |
| Hand counter | 86 | 80 | 8 | 161 | 192.901 / 158.806 / 167.364 |
| Generated table | 93 | 80 | 6 | 167 | 170.358 / 168.549 / 183.251 |
| Generated counter | 86 | 80 | 8 | 160 | 195.810 / 189.825 / 173.671 |

Relative to the bare FIFO the generated counter added 12 packed cells. Its table added 19. The table beat the counter's estimated frequency on seed 3. Each timing is a single unconstrained estimate. The [independent reference](../stream_fifo/baseline.sv) uses knowledge of the FIFO's acceptance rules. The recovery pass reads the observer transitions.

### Inspect the actual 380-gate question

```sh
./ww track integration/stream_fifo/project.json --replay docs/evidence/recurrence
build/wirewitness-kernel < docs/evidence/recurrence/closed.ww
```

[The arithmetic bundle](../../docs/evidence/recurrence) contains the same SystemVerilog and closed transcript as the Linux study. Question 75 (zero-based) compares all eight free binary inputs, including sticky, reset and four state bits. This spans 256 assignments. A 152-leaf native tree closes that comparison. An experimental direct AnTT reduction of this question exceeded a 1 GiB per-task limit. [A packed reduction](../../docs/verification.md#check-the-recovered-fifos-actual-proof-tree) now proves the original tree closes. Run `make tape-proof` for the independent [two-kernel receipt](../../docs/evidence/tape.json).

The `wall_ms` fields separate construction, native proof, source-level EDA checks, export and replay without a second EDA run. They exclude project import. [The comparison guard](audit.py) checks the pinned bytes, then requires the same source and mapped logic hashes, proof frames, simulation outcomes, packed counts and fault frames on replay. It permits timing and tool metadata to vary.

### Check the arithmetic monitor in AnTT

```sh
python3 tools/check_track.py docs/evidence/recurrence/track.json \
  --monitor docs/evidence/recurrence/monitor.sv --out build/fifo-arithmetic.json
```

This [quotation](../../docs/tracking.md#check-the-arithmetic-in-antt) compares the arithmetic step to the ranked table on all 256 binary input assignments and lifts the result to legal streams after reset. The reader accepts the generated syntax only. AnTT computes the Boolean full-adder stages, including the guards and the special low-bit update at the FIFO endpoints. The 380-gate NAND question remains a separate check.

## How failures are exposed

Every pair must agree on the indexed transition table, simulation relation, cost and pin order. The driver certifies both with Rattle, saves and replays their evidence, and checks that the arithmetic version adds a proof obligation. These native checks depend on the supplied Boolean model and the host’s translation.

Icarus replays the table’s legal transitions on both mapped monitors. Yosys SAT separately compares outputs and the next state against the table. The driver removes flip-flop initialization constraints and checks that unused code 9 is possible in the eight-entry miter.

The [queue test](../stream_fifo/fifo_tb.sv) compares each monitored source design with the original and a byte queue over 286,547 edges. A deliberate fault suppresses the decrement on simultaneous requests at full occupancy. The test must detect the bad alarm. With `--pdr`, ABC checks each **mapped** attachment against the [original FIFO miter](../stream_fifo/miter.sv) after synchronous reset and must find a counterexample on the mapped mutant. The miter compares fill, flags, meaningful head data, valid, alarm and sticky for binary inputs. This is separate external model checking.

## Optional assumption check

Add `--ibex` to include the [pinned lowRISC counter](../../benchmarks/sources.json). The driver fetches its source into temporary storage or reuses an explicitly selected `--cache`. It verifies the SHA-256 pin. The [testbench](ibex_live.sv) uses `CounterWidth=4`, assumes no software writes and holds reset across clock edges. After the legal runs it loads 15 without an observed increment. The next increment wraps while the observer still predicts no alarm. The driver requires that discrepancy to show why the no-write assumption matters.
