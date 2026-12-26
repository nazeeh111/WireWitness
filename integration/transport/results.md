# Following a launch through real pipelines

[Reproduce one recording](README.md) · [Raw measurements](results.json) · [Linux run](https://github.com/nazeeh111/WireWitness/actions/runs/51921815103) · [Measured source](https://github.com/nazeeh111/WireWitness/tree/839c4268139f6806e5bfc888df2cecc7ba0a2e55/integration/transport)

**Where should the monitor listen?** Consider a launch at sample 0 and a report due at sample 127. In the JPEG block, a new image at sample 4 prevents the launch from reaching output valid. The internal valid bits still carry it. In the CORDIC block, a launch while the pipeline is stalled can leave no trace in the tag registers. The CORDIC experiment therefore holds enable high throughout the measured stream.

Each project offers single-bit copies of a freely chosen launch at an isolated module boundary. The prices are assigned costs for exposing a tap. One later copy shortens the delay line by exactly its age. These curves apply to the supplied menus, continuous sampling and a shared sampled reset. Neither arithmetic correctness nor legal source traffic in a larger system follows from them.

## Which tap fits?

| Design | Tap ages, latest first | Remaining data bits | Minimum tap price in the same order |
| --- | --- | --- | --- |
| JPEG IDCT | 4, 3, 2, 1 | 123, 124, 125, 126 | 7, 4, 2, 1 |
| CORDIC | 18, 17, 9, 5, 1 | 109, 110, 118, 122, 126 | 9, 7, 4, 2, 1 |

For instance, 118 bits suffice for the age-9 CORDIC tap at price 4. With one fewer data **code** than `2^118`, the cheapest available choice jumps to 7. Each exported monitor also stores seven bits of startup phase and one sticky bit.

The compiler replayed both allocations with the native Rattle checker. The [finite JPEG comparison](README.md#independent-check-of-all-48-jpeg-cases) used the 32 measured transitions of four valid bits to test all 16 tap subsets at deadlines 0, 2 and 4. It found 21 collisions and matched lower and upper bounds for 27 cases. This independent enumeration concerns that 16-state projection. The 127-clock result uses the [structural pipeline model](../../benchmarks/pipeline/README.md).

## What the hardware checks found

Icarus exercised the age-1 JPEG and age-9 CORDIC monitors on the original RTL. A handwritten FIFO at each matching tap gave the same counts. Both implementations were checked against the input launch sequence on each active sample. Each count below is for one implementation.

| Design | Active samples | Sampled resets | Valid reports | Alarms | Same-input output comparisons |
| --- | ---: | ---: | ---: | ---: | ---: |
| JPEG | 75,958 | 517 | 10,300 | 2,051 | 75,811 |
| CORDIC | 38,326 | 261 | 5,180 | 1,027 | 38,179 |

The other 147 active samples per design exercise a deliberate difference between two launches. The JPEG comparison checks output **valid** after a flush. Without the flush, a lone launch reaches output valid at sample 11. The CORDIC comparison checks all tags with enable low at the first sample. The continuously enabled path carries the pulse to the output at sample 18. The negative controls rule out relying on those outputs without the stated assumptions.

All nine generated plans also recorded two Yosys binary step checks each and a separate comparison of the instrumented design with its imported logic. The latter covered 39 output bits and 1,405 live state bits for JPEG, 27 and 889 for CORDIC. RTL import, native certificate replay, Yosys checks and simulation have [different trust boundaries](../../docs/verification.md).

### Standalone iCE40 estimates

| Design | Direct launch, hand | Chosen tap, hand | Chosen tap, generated |
| --- | ---: | ---: | ---: |
| JPEG, age 1 | 135 FF / 150 LC | 134 FF / 149 LC | 134 FF / 143 LC |
| CORDIC, age 9 | 135 FF / 150 LC | 126 FF / 141 LC | 126 FF / 135 LC |

At the same tap both implementations use the same number of flip-flops. The six-cell difference also includes how the counters are coded and packed. Both handwritten designs use 11 carry cells and 11 LUT4s. Each generated design uses five carry cells and 13 LUT4s. A direct launch assumes access to the event itself, outside the menu.

These are single-seed nextpnr estimates for the standalone monitor on an iCE40-HX8K-CT256 with a 48 MHz target and unconstrained pins. The nine generated routes report clock estimates from 188.076 to 208.986 MHz. Their measurements exclude the host design, tap routing and board constraints. They cannot establish installed overhead, a timing advantage or physical FPGA behavior.

## What can the recording establish?

In each captured episode the recorder masks two tap samples while hardware sees intact data. With only that tap, the scan eventually settles **ten launches** in each case, four asserted and six clear. The launches at 0 and 3 stay ambiguous. A further one JPEG launch or nine CORDIC launches lack a reading before the trace ends. A new reading of `out_stg1_valid_q` at sample 2 or `dut.ax[4]` at sample 5 would decide launch 0 in the respective designs. The recording’s truth signal is excluded from diagnosis.

## Replay and scope

A [fresh replay](https://github.com/nazeeh111/WireWitness/actions/runs/51947755421) reproduced the logical checks, staged input hashes, native transcripts, chosen monitors, captures and timelines against a later compiler checkout. It permits different placement and timings.

The [archived job](https://github.com/nazeeh111/WireWitness/actions/runs/51921815103) used Linux x86-64, Python 3.13.18 and OSS CAD Suite 2026-10-25. Its single study run took 133.651 s including input preparation, simulation, replay and mapping. Peak child RSS was 606,511,104 bytes, the maximum reported for a child process. This excludes the parent and does not sum concurrent memory. The allocation commands including routing took 55.33 s for JPEG and 18.44 s for CORDIC. Allocation replay without the external EDA checks took 11.03 and 3.60 s.

Run this offline from the repository root with Python 3.10+.

```sh
python3 -B integration/transport/audit.py
```

The audit checks the archive digest and input identities, derives the schedule counts and price curves, rebuilds the masked capture and timeline hashes, and replays the small JPEG comparison. It uses the recorded upstream digests and transition table. To check the actual upstream bytes and repeat the tool runs, install the [toolchain](../../docs/install.md), build the native checker and choose a fresh output directory.

```sh
python3 -B integration/transport/study.py --fetch --out build/transport
python3 -B integration/transport/audit.py --compare build/transport
```

Replace `--fetch` with `--source-dir DIR` for local copies of the [pinned inputs](README.md#upstream-inputs). The comparison requires matching logical results and byte digests including the chosen monitors, native transcripts, captures and timelines. It checks storage accounting separately and allows timing and placement estimates to vary. Full reproduction may depend on the pinned tools and source revision. Keep the generated trees local since they contain upstream RTL.
