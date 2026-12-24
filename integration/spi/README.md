# When is an SPI byte overdue?

The [unmodified SPI master](https://github.com/nandland/spi-master/blob/1ab581969f8ea2f794072a144b55cd74e5a54f34/Verilog/source/SPI_Master.v#L83-L139)
from Nandland uses two fabric clocks per half bit in mode 0. Its [MIT notice](LICENSE)
accompanies the source. We chose this controller after reading it and
[published the protocol](https://github.com/nazeeh111/WireWitness/blob/be2935636c0f92723df1a1ba8bed83a86a25ea7d/integration/spi/protocol.json)
before running WireWitness on it. The findings apply to one controller and
three deliberately selected questions.

## Run the comparison

Use a fresh output directory for each command. The second command requires
joint proofs on all three profiles. The driver keeps each search limit in
`results.json`, tries the remaining cases, then exits 3 if any hit a limit.

```sh
python3 integration/spi/run.py --out build/spi
python3 integration/spi/run.py --full-model --counters --out build/spi-joint
```

The `--counters` follow-up was added after the first measurements. It asks for a [saturating counter](../../docs/window-memory.md#from-a-state-table-to-a-counter) wherever possible. It requires all the native questions and trees from the table implementation to remain unchanged. A matched counter adds one arithmetic check. The last-pair control must fall back to the identical table. On Linux with GNU time the report records wall time in nanoseconds and maximum resident set size in KiB for each full CLI call. Peak memory is the maximum accounted process size, not the sum of concurrent processes.

## Timing and tests

Read each pin immediately before the rising edge of `i_Clk`. Assert the
active-low reset across an edge before capture. The observer has a synchronous
clear and the controller resets asynchronously. A pulse confined between
edges can leave old observer data in place.

For a normal request at edge *s*, ready is low from *s*+1 to *s*+33.
The [receive logic](https://github.com/nandland/spi-master/blob/1ab581969f8ea2f794072a144b55cd74e5a54f34/Verilog/source/SPI_Master.v#L193-L224)
samples MISO at offsets 3, 7, 11, 15, 19, 23, 27 and 31. The receive strobe
is visible at offset 32. This gives three triggers.

* **Overdue** fires on the 34th consecutive low ready sample and every
  further low. Holding transmit valid for an extra clock restarts the edge
  count and produces the first late cycle.
* **Idle high** asks at completion whether all 29 preceding MISO samples
  were high. A disconnected responder with a pull-up and a genuine
  all-ones reply can look identical. A single low between capture edges
  suppresses this alarm even if the received byte is still `FF`.
* **Last pair** compares MISO at ages 1 and 5 at completion. This asks
  whether the final two received bits differed. It uses the same two probes
  as idle high. No receive data bus is available to the monitor.

The compiler allows arbitrary entry state, every binary input and zero
delay. The interpretations above assume a normally timed byte. For malformed
traffic, the literal sampled predicates in [the protocol](protocol.json)
still define the triggers.

The [testbench](spi_tb.sv) exercises all 256 replies, 29 one-clock low
positions in an otherwise high reply, two transmit-valid overruns and a
mid-transfer reset followed by a new byte. Of the 29 positions, eight
change the received byte and 21 leave it at `FF`. The testbench compares a
separate copy of the controller with the source attachment before and after
every rising edge and checks validity, alarm and sticky timing against a
history buffer. Delaying only the MISO probe by a cycle must fail.

The [free-pin test](probes.sv) uses one common continuation per profile.
Low ready separates all 34 possible saturating busy counts by time to
alarm. Asserting both reply probes separates the 30 possible high-run
counts. Holding the strobe high and MISO low recovers all 32 five-bit
histories from their future answers. Consecutive strobes can be physically
impossible. These lower bounds concern the total Boolean detector, with
validity and sticky held separately.

## Follow-up on the same inputs

[Results](results.json) · [Linux reproduction](https://github.com/nazeeh111/WireWitness/actions/runs/51595957321) · [Exact source revision](https://github.com/nazeeh111/WireWitness/tree/81983c5459786742846b9a815faa4152ba689249)

All nine builds passed full-model Rattle replay, Icarus and independent Yosys checks. The columns show FF / LUT4 / carry cells for the standalone iCE40 monitors.

| Trigger | Shift | State table | Counter request | Hand RTL |
| --- | ---: | ---: | ---: | ---: |
| Overdue | 40 / 22 / 9 | 13 / 47 / 9 | **13 / 21 / 12** | 13 / 23 / 18 |
| Idle high | 35 / 19 / 7 | 11 / 48 / 7 | **11 / 18 / 14** | 11 / 20 / 14 |
| Last pair | 9 / 9 / 1 | 9 / 10 / 1 | 9 / 10 / 1, table | 9 / 10 / 1 |

The counters save two LUTs each against these hand implementations. Against tables, carry use increases. Last pair fits neither count direction, and the compiler emits exactly the same table as `--min-data`. The shift register is slightly smaller here. Measured build times including synthesis were 1.4–4.1 s on one Linux runner, with maximum process RSS below 114 MiB. These are individual runs, with no inference about expected build time on a workstation.

**Why the proofs now fit.** For overdue, the original model uses both ready and its inverse. Moving both sides of the inversion before the first split lost their correlation, leaving 67 independently considered rails. Moving only the source of each inversion leaves 34. The [joint prefix checker](../../docs/frame.md#joint-proof-with-a-shared-gate-prefix) runs 3,774 gates before checking the remaining cone with 35 leaves. For idle high the joint proof runs 4,197 prefix gates and uses 31 leaves. Separately the encoder identity keeps all 60 tape inputs but chooses only active split positions, closing with 62 leaves. The last-pair proof uses the earlier full-model checker and 960 leaves. The source NAND graph and detector together contain 6,343, 6,998 and 878 gates respectively.

```sh
python3 integration/spi/audit.py --compare build/spi-joint
```

The comparison rechecks the protocol, RTL, proof transcripts, control counts, mapping and independent implementation outcomes. It allows fresh process measurements and a rebuilt checker identity. To reproduce the earlier limits, use the first compiler revision in a separate checkout and invoke the driver **without** `--counters`, passing `--root` and that checkout’s `WIREWITNESS_KERNEL`. Use separate output folders for the ordinary and joint runs.

## First candidate

The [original run](initial-results.json) used
[`c9ea416`](https://github.com/nazeeh111/WireWitness/tree/c9ea4162636b15d7440315de9cb5b8856129e920).
Each simulation covers 9,820 edges and 288 completed bytes. The table
shows standalone iCE40 synthesis counts including validity and sticky.
The [hand implementations](hand.sv) use saturating counters for the first
two cases and a shift register for the third.

| Trigger | Alarms | Data bits, shift → minimum | Shift FF / LUT4 | Minimum FF / LUT4 | Hand FF / LUT4 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Overdue | 9 | 33 → 6 | 40 / 22 | 13 / 47 | 13 / 23 |
| Idle high | 3 | 29 → 5 | 35 / 19 | 11 / 48¹ | 11 / 20 |
| Last pair | 131 | 5 → 5 | 9 / 9 | 9 / 10 | 9 / 10 |

¹ The idle-high minimum uses an exploratory export on this first revision.
It passed the simulation and Yosys checks. Native search exhausted the
100,000-node budget, so that export has no native certificate. The ordinary
idle-high monitor and both overdue monitors passed native replay with the
standard proof path. Both implementations of last pair passed the joint
proof and replay. Requiring joint proofs on the two longer windows
exhausted the budget in all four attempts.

The two smaller state encodings cut register use at the cost of more
lookup tables. The hand counters reach the same register counts with fewer
lookup tables. These counts give no placement, timing or board measurement.

## Do fewer registers and LUTs make the placed monitor smaller?

This follow-up uses the [same three questions](protocol.json). The [11 standalone maps and 33 routes](routes.json) use an iCE40 HX8K, CT256, unconstrained pins, a 48 MHz target and nextpnr seeds 1, 7 and 29. Each entry gives median packed logic cells and estimated register-path MHz.

| Trigger | Shift | Minimum-state table | Counter | Hand |
| --- | ---: | ---: | ---: | ---: |
| Overdue | 65 / 181.4 | 56 / 144.7 | **32** / 180.0 | 39 / 209.3 |
| Idle high | 57 / 161.1 | 56 / 153.4 | 35 / 190.6 | **34** / 209.3 |
| Last pair | **18** / 198.0 | 19 / 237.5 | Same table | 20 / 238.7 |

The overdue counter saves seven cells against hand logic with a lower median timing estimate. Idle high illustrates the cost of relying on a LUT count. The generated counter uses 18 LUTs to the hand design's 20 and still occupies one more cell. For last pair, the shift register remains the smallest of these implementations.

The [driver](route.py) checks each map against its source [by induction](../../benchmarks/residual/mapped.md) and passes that same JSON file to all three placements. It puts a pin adapter around the original hand design **after** synthesis. Each primitive and connection must survive under one consistent wire renaming. Unused ports must have no fanout. Every overdue route has six IO pins and every other route has seven. The hand comparison uses a separate Yosys elaboration of the same adapter and RTL.

These are placement estimates on small standalone monitors. They do not establish the timing of the controller, the correctness of placement or performance on a board.

After the full-model SPI run with counters, use a fresh output file.

```sh
python3 integration/spi/route.py build/spi-joint --out build/spi-routes.json
python3 integration/spi/check_routes.py --compare build/spi-routes.json
```

The comparison requires the same checked maps, outcomes, route seeds, packed cell counts and IO counts. It reports fresh clock estimates separately across hosts.
