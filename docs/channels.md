# How many wires have to cross the FPGA?

Suppose five signals are easy to reach next to a CPU but expensive to route across the device. Your trace trigger already knows whether the bus is ready. Can it recognize three events using two wires?

**Yes, on the [memory interface](../src/wirewitness/examples/requests.sv) below.** WireWitness found a two-bit message that preserves every required answer. Any choice of four raw bits loses information. The sender computes a function of only the five nearby signals. The distant trigger uses the message and its own three inputs.

[Open the CPU bus lab](https://nazeeh111.github.io/WireWitness/channel.html) or open [the complete page](channel.html) from disk. Compare clocks 33 and 34. Hide `code[0]`, then try the same comparison with **Raw pins**. **Minimum width** lets you choose a pair of sender words and see a receiver input that distinguishes them. **Evidence & RTL** includes the circuit, the table and the replay files.

## Try a real interface

[Install the tools](install.md), then run from the repository root. The first event is part of [the project](../src/wirewitness/examples/requests.json). The other two share its observation channel.

```sh
./ww init bus --example requests
./ww encode bus/project.json --send high mem_wstrb \
  --also 'mem_valid && !mem_instr && !mem_ready && high && write' \
  --also 'mem_valid && !mem_instr && mem_ready && high && partial' \
  --lut4 --synth -o build/bus

./ww encode bus/project.json --send high mem_wstrb \
  --also 'mem_valid && !mem_instr && !mem_ready && high && write' \
  --also 'mem_valid && !mem_instr && mem_ready && high && partial' \
  --lut4 --replay build/bus
```

Open `build/bus/report.html` for the interactive signal path on your own result. The timeline in the published lab comes from a separate CPU simulation. Local reports expose the legal rows directly. When a wire is hidden, the display compares the visible pins against **all** legal rows. A suggested repair restores the smallest number of hidden positions that determines this particular sample, with the existing code fixed. This is an interactive calculation outside the proof. It does not change the certified design.

The sender sees `high` (address bit 31) and the four write strobes. The receiver sees `mem_valid`, `mem_instr` and `mem_ready`. The events describe data transfers in the high address region. Bit 2 flags a stalled load, bit 1 a stalled store, and bit 0 an accepted partial store. A partial store writes some but not all byte lanes.

| Sender class | Code | Data request waiting | Data request accepted |
| --- | --- | --- | --- |
| Low address | `00` | — | — |
| High address, no byte strobes | `01` | Stalled load | — |
| High address, one to three strobes | `10` | Stalled store | Partial store |
| High address, four strobes | `11` | Stalled store | — |

The receiver suppresses all three bits on instruction fetches and invalid cycles. Compare two successive samples of the same high byte write. The sender sees identical inputs and sends `10` both times. The receiver reports a stall before the bus is ready and a partial write on acceptance. **The sender alone cannot send the finished answer** because it never sees `mem_ready`.

### Why two?

Take one sender word from each class. For every pair there is a common receiver input that needs two distinct answers. A waiting bus separates a load from any store. A ready bus separates partial from full writes. A low address never triggers, so a waiting bus also separates it from every high request. There must be at least four distinct messages. Two wires carry four.

A raw design cannot drop the address bit. It also cannot drop any one strobe. On a stalled high transfer, compare a load with a one-byte store using precisely the omitted strobe. Thus every raw solution needs all five wires. You can see each of those pairs in [18 actual data samples](../integration/channel/results.json) from a [PicoRV32 simulation](../integration/channel/README.md#memory-stalls-and-byte-writes).

### What if one pin is unavailable?

Remove `high` from `--send` and choose a new output path. A low and a high load can have identical sender and receiver pins while only one triggers. The compiler returns two concrete inputs, a checked `hidden` result and no channel RTL. No deterministic stateless code of any width can repair that pair. The compiler can find such a pair before it constructs a full table, even with a 16-bit sender bus. In the lab, choose **Missing address bit** to see the two assignments. The [recorded conflict](evidence/channel/hidden/bundle/channel.json) changes only `high`. [Both AnTT kernels](evidence/channel/hidden/antt.json) check that no deterministic one-way channel can work on these rows.

## Compare three checked contracts

| Example | Minimum raw wires | Minimum encoded wires | Local encoder LUT4 | Receiver LUT4 | Raw receiver LUT4 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [AXI stream register, from reset](evidence/channel/axis/bundle/report.json) | 2 | 1 | 1 | 2 | 2 |
| [Same register, arbitrary entry](evidence/channel/any/bundle/report.json) | 3 | 2 | 1 | 2 | 2 |
| [Memory requests](evidence/channel/requests/bundle/report.json) | 5 | 2 | 3 | 4 | 5 |

The logic counts come from three separate Yosys `synth_ice40` runs per contract. The generated solutions match the widths of hand-packed codes. Factoring shared predicates in the memory design costs three LUTs at the sender and saves one at the receiver, for a net cost of two. The [placement study](../integration/channel/MAPPING.md) pairs registered endpoints across the FPGA and measures the routes. A synthesis tool can merge logic across a flattened boundary. Place and preserve the two blocks separately if their physical location matters.

For the [skid register](../integration/channel/README.md#skid-insertion-and-refill) the receiver knows two ready bits. One event reports a valid input placed in the temporary register. The other reports a valid word moved out of it. Constraining the control state to the reset-reachable set saves one wire. The minimum encoded width depends on the reset contract.

```sh
make channels
make channel-proof
```

The first command downloads the pinned upstream RTL when absent. It replays all three bundles and compares the original logic, hand design and generated circuits in simulation. The second uses both AnTT kernels on [the exact sample tables](evidence/channel). Use `python3 integration/channel/run.py --cache DIR --out NEW_DIR` with a local source cache for an offline repeat.

## How the compiler finds shared logic

`--lut4` uses the same information problem again **inside** each block. Suppose a predicate can read four pins, and downstream logic keeps only some of the available inputs. Can one bit from that predicate replace the discarded pins for every output? The [factoring pass](../src/wirewitness/channel_lut.py) joins predicate words that need different answers with the same retained inputs. Two-coloring this graph finds a bit that works. Some retained inputs may also feed the predicate.

For the memory sender, the compiler discovers a test for **uniform byte strobes**. Its first truth mask, `0x8001`, is true on only `0000` and `1111`. Keeping one strobe then distinguishes a load from a full store. The outputs also use the region bit. This costs one shared LUT and two output LUTs. The remote receiver shares a different test, `mem_valid && !mem_instr`.

Omit `--lut4` for the default multiplexer implementation, or repeat the flag on both compilation and replay. The search greedily favors replacing more pins, then less overlap. It can fall back to conditional splits on individual outputs. It currently accepts at most eight available input bits in each block, including receiver inputs in the raw control. The `--min-inputs` option can reduce the local set before factoring.

The report lists a proposed size and depth with zero cost for wires and constants. `--synth` separately counts mapped cells. For this particular memory table, [a native obstruction check and a gate-count argument](../integration/channel/LUT_PROOF.md) give matching lower bounds for the three circuits over single-output four-input LUTs. **The compiler makes no general LUT optimality claim.** Check the actual toolchain before using the result. The exported predicates use ordinary Verilog and the [Yosys hierarchy attribute](https://yosyshq.readthedocs.io/projects/yosys/en/v0.53/cmd/flatten.html). A different mapper may restructure them.

## Test the event against the original RTL

A proof can close on the wrong specification. In the [UART TX control experiment](../integration/channel/peripherals/#why-the-uart-result-is-separate), the first event formula predicted that ready would fall whenever the bit count was nonzero. The original transmitter held it instead. Both channel implementations replayed, yet 120 of 256 rows disagreed with the unmodified RTL. Correcting that formula required no change to the source circuit.

`make peripherals` runs this corrected case, two I²C controllers and a stream tap. It compares each channel against the original source and simulates the mapped iCE40 primitives. The [offline audit](../integration/channel/peripherals/#check-the-limits-offline) recomputes the raw and encoded minimum widths from the recorded answers with Python alone.

## How many pins must the encoder read?

A cheap raw bus can be a poor starting point for a narrow encoder. With `--min-inputs` the compiler first minimizes the number of crossing wires. It then minimizes the number of sender inputs read at that width. Every local bit costs one, even when several message bits depend on it. The compiler can change the code assignment in the second optimization.

On the AXI register, transmitting S and V directly needs only two of the three available pins. **Every one-bit encoder must read all three**, including the temporary-valid bit T. The [control proof](../integration/channel/CONTROL.md) shows why. The [downloadable certificate](evidence/channel/axis/bundle/channel.json) contains the obstruction that made the optimizer add T.

After `make channels`, use the project and upstream RTL it placed together.

```sh
./ww encode build/channel-integration/axis/axis.json \
  --send s_axis_tvalid m_axis_tvalid genblk1.temp_m_axis_tvalid_reg \
  --also 'genblk1.store_axis_temp_to_output && genblk1.temp_m_axis_tvalid_reg' \
  --min-inputs --replay docs/evidence/channel/axis/bundle
```

Replace `--replay docs/evidence/channel/axis/bundle` with `-o build/skid` to discover a solution. The option is part of the replay contract. The physical `x` port keeps its original numbering. Unselected positions have no effect, including on unspecified sender words. The Yosys miter checks that clearing those positions preserves the code.

### What the extra certificate proves

Every candidate set of local inputs partitions the sender words by their selected bits. A pair in conflict must differ on a selected bit. Even when all such pairs are separated, merging equal projections can create a graph that no longer admits a code at the required width.

For example, omitting T merges `010` and `011`. The merged vertex conflicts with both `000` and `110`, which also conflict with each other. Those three vertices need three distinct codes. A one-bit channel has only two. The solver records [groups of original words](../src/wirewitness/channel_support.py) for this obstruction. Any viable support must separate at least one group. The host constructs one clause from the union of the varying positions within the groups. Each failed coloring excludes at least the input set just tried.

Replay rebuilds the group conflicts, checks the uncolorability problems in Rattle, and excludes all smaller covers of the resulting clauses. It never reruns the support search. The host translates groups and masks into Boolean questions. [AnTT proves the general necessary-clause argument](../theory/support/README.md) and checks a concrete obstruction and minimum for the 16 skid samples. The independent [prefix proof](../theory/axis/Lib.antt) recovers the same three required dependences. Translation of the general Python reductions remains trusted. The [reference tests](../tests/test_channel_support.py) enumerate message assignments on every simple graph with five labeled sender words.

## Connect your own design

- For arbitrary-entry channels, `ww encode` can [certify harmless X branches](../theory/rails/README.md) on the sample. It checks the affected input and event operands even outside the project assumptions. Look for `x_independent` in the report. A relevant unknown leaves no verdict. This does not assume unknown hardware powers up at zero.
- Use an ordinary [project](projects.md) with zero `history` and `delay`. All values refer to the same sample immediately before the rising edge. `start`, reset and assumptions retain their usual meanings. The channel is combinational. It has no validity register, resynchronization, history, free timer, feedback or shared state. Qualify its outputs with the same reset and validity contract.
- `observed` supplies the receiver pins. `--send` lists the only pins the encoder may read. Repeat it to append groups in command order. Within an expanded bus, the most significant position comes first, respecting the declared range. The first listed sender bit maps to the highest used bit of `x`. The same convention applies to `y` and `events`, starting with the project event and continuing with each `--also` expression.
- The optimization counts **one bit per crossing wire**. The `candidates` and `budget` fields describe the ordinary `build` problem and play no part here. Raw width means a subset of the sender inputs. The encoded alternative can depend on more local signals. The default objective minimizes crossing width. Only `--min-inputs` also minimizes the encoder's distinct input pins. Both leave the number of used messages, LUTs, total wire length and clock rate outside the objective.
- [`channel.sv`](evidence/channel/requests/bundle/channel.sv) contains `ww_sender(x, code)`, `ww_receiver(code, y, events)` and their composition `ww_channel(x, y, code, events)`. Connect only `code` between blocks. [`raw.sv`](evidence/channel/requests/bundle/raw.sv) uses the selected subset in reported order. A logical zero-width port has one ignored or zero-driven dummy bit. A zero-width message costs no wire. Off-contract inputs have no guaranteed meaning.

## Evidence

Write each legal sample as `(x, y, e)`. For each receiver word `y`, connect any two sender words that need different event vectors. An edge means the endpoints must have different codes. A self-loop proves impossibility. Conversely a proper coloring supplies a decoder, since every received pair `(code, y)` now has at most one required answer. A nonempty graph with chromatic number χ therefore needs ⌈log₂ χ⌉ bits. The [bounded coloring search](../src/wirewitness/channel_graph.py) tries capacities that are powers of two. It can stop before finding the fewest colors.

1. **From the circuit to the rows.** [The relation builder](../src/wirewitness/channel_table.py) proposes concrete inputs. A positive result includes Rattle checks realizing every row and excluding an unlisted legal row. Reachable mode follows the closed control cone and checks the corresponding origin and closure evidence. A hidden result needs only the two realization checks and a shared-network conflict on one differing event bit, plus reachability when applicable.
2. **From the rows to a code.** [`channel.json`](evidence/channel/axis/bundle/channel.json) contains the word order, control domain, rows, witnesses, encoder, decoder, raw selection and a set of pairwise conflicting words. [`conflicts.json`](evidence/channel/axis/bundle/conflicts.json) gives each edge as `[x, other_x, row_index, other_index]`. Rattle checks a direct detector question for each event with the proposed message and receiver pins as free inputs. This establishes correctness for the proposed code on the supplied circuit. Its empty price menu supplies no width bound.
3. **Rule out cheaper interfaces.** For raw transmission a cheaper subset would have to hit each conflicting pair's bit differences. For encoded transmission a narrower code would give a coloring with one fewer bit. Permuting message names lets us fix distinct colors on a witnessed clique. The host constructs these reductions. Rattle rules out both resulting Boolean problems. On a five-cycle, the largest clique has only two members but one bit fails. An [independent test](../tests/test_channel.py) tries every graph on five sender words, including that case.
4. **Inspect a separate theorem.** [AnTT](../theory/channel/Lib.antt) checks the concrete code, the injection from the clique into any valid message type and the finite cardinality bound. [The quotation](../tools/check_channel.py) requires a sufficiently large clique to establish a positive minimum. On the five-cycle that particular proof route is unavailable. It proves statements over the quoted rows, with no HDL, SAT or raw-wire optimality claim.
5. **Check the actual files.** Source replay reconstructs the questions and hardware. Icarus runs the cared rows. Yosys SAT checks encoder, receiver, composition and raw outputs. [The integration run](../integration/channel/results.json) additionally connects the generated logic to upstream RTL. It covers the processor memory interface and a specific program execution. It does not establish arbitrary processor behavior.

The implementation currently supports at most 16 sender bits, 16 receiver bits, eight event bits, 512 independent circuit inputs, 256 distinct sender words and 1,024 projected rows for synthesis. The local-input mode permits up to 256 recorded obstructions and 100,000 edge bits of coloring checks, with at most 512 free input bits per problem. Additional work, proof, solver and [reachability](reachability.md) limits apply. A proof or search limit yields no verdict. Direct AnTT quotation accepts at most 512 rows, 64 words per column and four message bits. See [the trust boundary](verification.md).
