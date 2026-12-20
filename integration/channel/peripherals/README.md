# Does LUT4 factoring help on peripheral control logic?

**Factoring saved one receiver LUT on the I²C slave and the stream tap. The other two encoded pairs tied.** Sender counts stayed the same. The raw decoder grew on both I²C cuts. On the slave, for example, the encoded pair dropped from 12 LUTs to 11 while the raw decoder rose from seven to eight.

The [direct run](results.json) and the [ordered-dispatch control](ordered.json) agree on all 896 binary input pairs, output widths, emitted channels and mapped LUT counts. Add the standalone iCE40 sender and receiver `SB_LUT4` counts for the primary metric. The raw columns measure a separate decoder fed by the minimum set of raw wires.

| Cut | Rows | Response classes | Raw → encoded bits | Mux sender + receiver | Factored sender + receiver | Mux raw | Factored raw |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| I²C master | 256 | 4 | 5 → 2 | 3 + 4 | 3 + 4 | 7 | 10 |
| I²C slave | 256 | 20 | 6 → 5 | 3 + 9 | 3 + 8 | 7 | 8 |
| Stream tap | 128 | 9 | 5 → 4 | 5 + 8 | 5 + 7 | 9 | 9 |
| UART TX, corrected after simulation | 256 | 4 | 5 → 2 | 3 + 3 | 3 + 3 | 5 | 5 |

The direct run replayed **1,886 native obligations** across the eight implementations. This includes 30 checks on 15 distinct endpoint bits, repeated once per implementation. Each implementation passed four Yosys SAT checks and a simulation of the mapped blocks. These counts include repeated questions.

These cuts come from three related projects by Alex Forencich. This small sample measures standalone logic on one toolchain. Routing, timing, power and global LUT optimality are outside its scope.

## Check the limits offline

```sh
python3 integration/channel/peripherals/audit.py
```

The [recorded Icarus rows](rows) are triples of sender word, receiver word and answer. The first listed bit in each group is the most significant. With only the Python standard library, the audit verifies the full input rectangles, recomputes the two minimum widths, checks the paired results and reproduces the incorrect ready predictions from the archived tables. It does not run the checker or hardware tools.

## Reproduce from the checkout root

Use [the native Rattle checker and EDA toolchain](../../../docs/install.md), including Z3, Yosys, `yosys-config`, Icarus and `vvp`. The recorded runs used OSS CAD Suite 2026-10-25. The [runner](compare.py) needs a fresh output directory. It checks SHA-256 for each source in `build/upstream` or `--cache DIR` and uses curl to fetch missing files at the pinned revisions.

```sh
make peripherals
python3 -B integration/channel/peripherals/compare.py --ordered --out build/peripheral-ordered
```

The default keeps the original `case (state_reg)` dispatch. The I²C slave import explicitly declares the six implicit one-bit wires for SCL and SDA edges, start and stop. With `--ordered`, the runner also replaces the two I²C state dispatches and the tap dispatch with ordered equality tests. For each changed import, Yosys checks equivalence to the original with `equiv_make`, `equiv_simple -seq 1` and `equiv_status -assert`. Both commands use the corrected UART prediction.

Use `--only` with `i2c_master`, `i2c_slave`, `axis_tap` or `uart_tx` for one cut. The runner writes `results.json` after each cut. For a full run, require a successful exit and all four cuts marked `checked`. Compare `upstream_rows_sha256`, widths, generated RTL hashes and mapped counts across runs. Different internal nets and proof questions can change `table_sha256` and proof digests.

## What the bench observes

[The frozen protocol](cuts.json) records each MIT-licensed source, commit, hash, ordered sender pins, receiver inputs, assumptions and events. [The Icarus bench](cut_tb.sv) loads selected registers in the unmodified upstream RTL. It enumerates every binary sender word `x` and receiver word `y` with reset inactive, including combinations that may be unreachable in a running device.

| Source | Sample and events |
| --- | --- |
| [I²C master](https://github.com/alexforencich/verilog-i2c/blob/a65be4045e898a52e791c6ee71f8f79a7cd2e129/rtl/i2c_master.v#L361-L407) | During an active write with both addresses at `0x2a`, observe repeated start, stop and readiness for another byte. |
| [I²C slave](https://github.com/alexforencich/verilog-i2c/blob/a65be4045e898a52e791c6ee71f8f79a7cd2e129/rtl/i2c_slave.v#L264-L355) | In `STATE_WRITE_1` with SDA held high, observe next SCL low, entry to bit sampling, pending byte and output valid. |
| [Stream tap](https://github.com/alexforencich/verilog-axis/blob/48ff7a7e2ef782cf778d47910cf85835c64b1bce/rtl/axis_tap.v#L116-L212) | Across all four states, observe saving the last word, forwarded valid and last flags, and whether the next state is wait. |
| [UART TX](https://github.com/alexforencich/verilog-uart/blob/1b867e53af738e4a8bc7c839ca2f1c07f40382dc/rtl/uart_tx.v#L78-L111) | With the prescale counter at zero, predict TXD, ready and zero bit count for all 16 counts. Clock the original transmitter once to check those predictions. |

For each `x`, concatenate the event words over all `y`. Each distinct response needs a distinct message because some receiver word distinguishes it. One message per response suffices. For example, the slave's 20 responses need five bits. Flipping one sender bit while holding everything else fixed identifies a necessary raw wire whenever the answer changes.

## What the checks establish

1. **Unknown values.** The [first attempt](initial.json) stopped on unknown mux arms in both I²C designs and the tap. For these arbitrary-entry samples the [current reader](../../../src/wirewitness/definedness.py) can track a representative Boolean value and a flag for possible variation caused by an internal Verilog `X`. Rattle must prove the flag false at each affected selected wire before planning. The proof covers all defined inputs and register bits with reset inactive, independently of the cut assumptions. For example, the master's direct run lists `phy_start_bit`, `phy_stop_bit` and `s_axis_data_tready_next` in `x_independent`. If the proof fails, the cut remains uncertified. This check concerns the lowered gates. It cannot recover source behavior lost during lowering.
2. **Same coding problem.** Each mode runs `ww encode --synth` with the same pin order and events, without `--min-inputs`. Only the factored mode adds `--lut4`. Removing its proposed network must leave equal channel records, including code labels, witnesses and every row. The runner checks the decoder against the upstream rows and checks both widths independently.
3. **Proof and hardware.** The current runner reimports each project and replays each native Rattle bundle. The report must match apart from mapping, which replay skips. The historical `ordered.json` predates this replay check. Icarus and four Yosys SAT checks cover the sender, receiver, combined channel and raw decoder. The runner maps all three blocks again, flattens after synthesis, recounts primitives excluding `$scopeinfo` metadata, reconnects the blocks and simulates the mapped Verilog.

## Why the UART result is separate

The original expression predicted ready low at a prescale tick whenever the bit count was nonzero. The transmitter holds its previous ready bit there. The original channel passed checks against its own table but disagreed with the transmitter on 120 of 256 rows. For instance, `x=2` gives bit count one and payload bit zero. With `y=1` the current ready bit is high, and the original RTL holds it there. The [first expression](rows/uart_original.json) predicts the three-bit result `101` instead of [the simulated `111`](rows/uart_tx.json). There are 15 nonzero counts, two choices of payload bit and four receiver words with ready high. Their product is 120.

[The amendment](amendment.json) corrects only that event and keeps every input pair. This negative control should exit unsuccessfully and report the mismatch count.

```sh
python3 -B integration/channel/peripherals/compare.py --only uart_tx --original-uart --out build/peripheral-uart-original
```
