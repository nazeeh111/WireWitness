# Four simultaneous delays in one memory

[Raw results](word.json) · [Three-tap waveform](marked.vcd) · [Linux reproduction](https://github.com/nazeeh111/WireWitness/actions/runs/51988236571) · [Monitor interface](../../../docs/qualify.md)

The [register study](README.md) found that tighter codes could make a design larger. A spare memory block offers another trade. For three taps on the same OpenTitan filter, holding the reporter in one embedded RAM reduced the complete installation from **490 to 270 logic cells**. A handwritten implementation with one memory per gap used 278 cells and two RAMs. The three monitors produced identical waveforms.

## Run the three-tap example

From the repository root, use the pinned [native and FPGA tools](../../../docs/install.md). The project [checks the original RTL](../../filters/protocol.json) at `Cycles=128` with the synchronizer disabled. The event is the input `filter_i` at every active edge.

```sh
mkdir word-lab
cp integration/filters/prim_filter.sv integration/erasures/deep/project.json word-lab/
./ww allocate word-lab/project.json --pipeline --delay 127 --history 7 --erasures 2 -o word-lab/curve
./ww qualify word-lab/project.json --from-allocation word-lab/curve --plan b127 \
    --delay-ram --route -o word-lab/report
./ww qualify word-lab/project.json --replay word-lab/report
```

The original `--erasures 2` plan buys three chances to read each input. `qualify` retains the same paid taps and returns `known=0` if even the last chance is missed. Physical lanes 0, 1 and 2 have ages 0, 127 and 31. Never wire the bus by sorting the ages.

[Check the four pre-edge outputs](../../../docs/flag-audit.md) against the [actual VCD](marked.vcd) or [inspect the altered trace](https://nazeeh111.github.io/WireWitness/scan.html#flags). The downloadable archive contains the original installation, both recordings and their replay evidence.

## Where the word goes

The time between consecutive taps is 31 clocks, then 96. The compiler cuts the second gap into three more 31-clock sections and three single-clock registers. A trit encodes missing, known clear or known high.

| RAM column | Age entering this column | Source at the input | Age leaving |
| --- | ---: | --- | ---: |
| 0 | 0 | Current launch when marked, otherwise missing | 31 |
| 1 | 31 | Age-31 tap when marked, otherwise column 0 | 62 |
| 2 | 62 | Column 1 | 93 |
| 3 | 93 | Column 2 | 124 |

Three more registers move the fourth output to age 127. A marked final reading can still settle the event on the deadline. All four columns write one eight-bit word on each edge. The pointer wraps after 31 addresses. Read the next address on the current edge, so the registered output arrives after exactly 31 clocks. Until then the observer masks the stale RAM word. The memory and read port require no initialization. Clear must still span a rising edge at startup and every design reset.

The [layout search](../../../src/wirewitness/word_delay.py) considers every integer depth L ≥ 2 that fits between observations. At fixed L, each full chunk removes 2L register bits and adds two registered read bits. The compiler uses as many disjoint chunks as fit in one port, limited to eight columns through depth 256 and four through 512. Remaining slots take two registers each. The score also counts `ceil(log2 L)` cursor bits, breaking ties by narrower word. This minimizes the declared register count in this layout family. The mapper can absorb the read port. Rattle checks the proposed circuit equations. The layout search and its cost model run in the host. There is no certified global minimum in logic cells.

## What was measured

Every row below includes the original filter. The recording contract allows arbitrary marked omissions and truthful binary readings. Presence generation and routing to the recorder are outside the designs. Pins are unconstrained. These are Yosys and nextpnr iCE40 HX8K CT256 estimates with a 48 MHz target and seeds 1, 7 and 23. Cell counts were constant across seeds. The last column shows the median clock estimate and range.

| Installation | FF | LUT4 | Logic cells | 4 Kbit RAM | Estimated MHz |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original filter | 128 | 88 | 218 | 0 | 133.8 (128.9–154.3) |
| Two taps, registers | 329 | 105 | 428 | 0 | 123.0 (122.1–140.4) |
| Two taps, one 96 × 2 delay | 144 | 116 | 256 | 1 | 133.7 (126.3–135.9) |
| Three taps, registers | 391 | 107 | 490 | 0 | 127.1 (127.1–130.9) |
| Three taps, [separate 31 and 96 delays](separate.sv) | 149 | 123 | 278 | 2 | 120.6 (118.5–124.6) |
| Three taps, shared 31 × 8 delay | 148 | 119 | 270 | 1 | 130.6 (124.2–133.4) |

Both shared-memory examples declare 256 RAM bits including address padding. On this target each occupies a whole physical 4 Kbit block. Trading a block for 172 or 220 logic cells can be a poor choice in a RAM-limited design. The estimates do not establish physical timing or packing on another part.

## What was checked

* [Native Rattle](../../../src/wirewitness/qualified_checks.py) replays the source and allocation questions, read addresses, cursor updates, masking, per-lane insertion, controls and output interpretations from the generated hierarchy. The importer checks that the memory has one unconditional write and the read data are registered on the common clock. The memory primitive semantics and the translation to questions remain trusted.
* Both kernels checked the [general word delay](../../../theory/qdelay/Lib.antt) and [composition with direct registers](../../../theory/cascade/Lib.antt). The latter assumes a faithful lane encoding and a view with no taps inside the long chunks. See the [proof boundary](../../../docs/verification.md#sharing-a-synchronous-word-delay).
* A [separate SAT check](../../../src/wirewitness/word_step.py) checks one transition for arbitrary old data, a write or hold at any address, the registered read, timing, sticky and masks. The [installed invariant](word_invariant.sv) relates real original and instrumented RTL to input and receipt histories. The first obligation establishes that sampled clear needs no condition on old state. For the inductive step, assume the old row relation at an arbitrary address and the required read address. Prove the relation at that same arbitrary address and the next output. Both installations passed. Reversing the mask pins gave a reachable counterexample on each.
* The [mapped-store check](mapped_queue.py) resynthesizes the isolated word store and expands the actual `SB_RAM40_4K` from Yosys's `cells_sim.v`. It checks distinct logical addresses, registered read, cursor and all writes and holds using an arbitrary row. Both physical read-address aliasing and exchanged write lanes failed SAT verification on both geometries. Different narrow words can share a physical row under the cell model. This check does not validate the full placed image, the silicon or the timing of the RAM. See the [device guide](https://www.latticesemi.com/-/media/LatticeSemi/Documents/ApplicationNotes/MP2/FPGA-TN-02002-1-7-Memory-Usage-Guide-for-iCE40-Devices.ashx?document_id=47775).
* [Icarus](word_tb.sv) tested eight sampled resets and 6,434 active samples for each three-lane implementation. Among 5,362 deadlines there were 2,111 reported highs and 1,089 unknowns, 542 of which hid high inputs. The final 900 clocks plus the reset are in [marked.vcd](marked.vcd). The flag order is `{valid, known, alarm, sticky}`. Missing payloads alternate between arbitrary wrong bits and X. The two-tap test uses the [original 4,614-sample scoreboard](bench.sv).

## Reproduce

```sh
python3 -B integration/erasures/qualified/word.py --out build/word --compare
```

The [measured revision](https://github.com/nazeeh111/WireWitness/tree/2f0485a30eb7446c80ff65f27b40e6665c09d9b2) used Linux, CPython 3.13.18, OSS CAD Suite 2026-10-25, Yosys 0.70+219 and Icarus 14.0. The complete study took 69.03 s with 441,180 KiB peak child RSS. A separate 512 × 2 case passed a fresh synthesis and full mapped memory transfer check after a 300-second local timeout on a heavily loaded Mac. It tests the storage and standalone reporter without an installed project. See the JSON for times, identities, control failures and all three placements. `--compare` requires matching logical and mapped-store evidence. It records fresh resource measurements and prints both checker identities.
