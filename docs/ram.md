# Use a spare RAM for a late alarm

A one-bit alarm stream can be cheaper to delay in embedded RAM than in programmable logic. On the [AXI-Lite write controller](../integration/axil_write/), WireWitness discovers a predicate on the current probes and resolves the event using the next probe word. A synchronous ring buffer delivers that answer on the requested clock. No pulse spacing assumption is needed.

```sh
./ww horizon integration/axil_write/payload.json --lookback finite \
  --implement 128 --delay-ram --route --timeout 480 -o build/late-ram
./ww horizon integration/axil_write/payload.json --replay build/late-ram --timeout 480
python3 benchmarks/residual/mapped_ring.py --controls build/late-ram
```

The third command requires the pinned Yosys iCE40 models. It synthesizes a new standalone monitor, checks that map against the generated queue relation and requires counterexamples on two faulty physical maps. Run EDA commands only on your own trusted files.

## Reading the tradeoff

| Delay | Installation including controller | FF | LUT4 | Logic cells | Block RAM | Median MHz |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 64 | Three-sample blocks | 125 | 68 | 140 | 0 | 166.2 |
| 64 | Hand ring | 83 | 32 | 107 | 1 | 171.0 |
| 64 | Generated ring | 83 | 31 | 105 | 1 | 167.5 |
| 128 | Three-sample blocks | 169 | 111 | 183 | 0 | 200.1 |
| 128 | Hand ring | 84 | 35 | 109 | 1 | 192.3 |
| 128 | Generated ring | 84 | 34 | 108 | 1 | 160.8 |

These are HX8K CT256 estimates with unconstrained pins, a 48 MHz target and nextpnr seeds 1, 7 and 29. The [generated ring results](../benchmarks/residual/ram-results.json) and [Linux hand comparison](../benchmarks/residual/hand-linux.json) use the same DUT, event, latency, clear behavior and probes. Spare RAM can buy a substantial logic reduction. The small area differences between the two ring designs come with lower median frequency estimates on the generated installations. Neither result guarantees timing on a board.

At D128 the RTL declares eleven register bits including the RAM output. The mapped standalone circuit uses 10 FF, 21 LUT4 and one `SB_RAM40_4K`. Its registered memory output accounts for the difference. Only 128 bits of logical RAM are requested, but the whole physical block is occupied. Compare with [short blocks](pulse.md) before spending that RAM.

## The two-sample test

For every legal pair of consecutive moves, write x for the first observation, y for the next one, and e for the event on the first move. A single stored bit b is sufficient if a function of b and y always recovers e. Two different answers on the same x and y rule out this local form of recovery. A longer lookahead or different probes could still work.

For each intermediate controller state collect arriving words by event polarity. Outgoing words give the possible y values. Share their constraints across all arrivals. Two first words must get opposite bits when the same y could follow both and the required answers differ. A two-coloring of this graph provides the intermediate bit. The compiler first tries a simpler conjunction. On AXI-Lite it saves the ready pair and confirms it only when all three probes are low. On an XOR example the two bit values select different, complementary answers. The [independent tests](../tests/test_delay_ram.py) compare the algorithm to exhaustive partitioning on all 19,683 three-by-three partial Boolean functions.

### When the first reading needs more than a bit

If the graph has an odd cycle, WireWitness tries a wider code. Each first reading is a vertex. An edge joins two vertices when the same next reading forces opposite answers. Adjacent vertices must send different messages. This is the [one-way communication problem](channels.md) applied across a clock boundary.

[Try the interactive table](https://nazeeh111.github.io/WireWitness/horizon.html#handoff). On the [SERV fetch aligner](../integration/serv/results.md), two address bits reveal the alignment phase. Add the instruction cycle signal to detect a phase advance outside a request.

| First reading | Saved code | When to report a stray advance |
| --- | --- | --- |
| Idle, address bits equal | `00` | Next address bits differ |
| Idle, address bits differ | `01` | Next address bits match |
| Request active | `10` | Never |

Every row admits both next phases. No two rows can share a code. Two saved bits suffice, while copying a subset of the original wires requires all three. This minimum holds for a message computed from the first reading alone, with just the next reading on these pins as side information. The RAM stores one event bit per word. The width result does not bound total FF count in a different implementation.

```sh
./ww horizon integration/serv/stray.json --lookback finite \
  --implement 64 --delay-ram --synth --timeout 480 -o build/stray
./ww horizon integration/serv/stray.json --replay build/stray --timeout 480
```

The fallback admits up to 256 first words and 1,024 distinct triples of first word, next word and event, subject to search and proof limits. The host checks every move's projection and builds the complete join. Rattle checks adjacent witnesses and decoded answers, excludes narrower colorings after a renaming of clique labels and rules out a smaller raw subset. The tests include a five-cycle with no triangles where a clique alone would miss the second bit.

## What is checked

- **Event.** For a one-bit code, Rattle checks the saved predicate and second-word responses on every legal adjacency in the certified plant. No coloring search is run at replay. A resource limit leaves the case unresolved.
- **Timing.** D must be 3 through 128 and prior history H at most 128. Let F = D + H. The write address increments modulo the least power of two at least F. Every write must be read for the first time D − 2 edges later, allowing one edge to resolve the event and one for the registered read. Rattle checks all starting addresses, lack of an earlier alias and the first warm-up threshold at F − 1.
- **Reset.** Sample clear on a rising edge, then sample every active rising edge. Valid and alarm are suppressed on clear. Sticky has its previous value until the clearing edge. The pointer resets. Old RAM contents can survive, and even the write on clear can contain irrelevant data. Valid first rises at sample F, when the oldest required entry is fresh.
- **Theory.** [Both AnTT kernels](https://github.com/nazeeh111/WireWitness/actions/runs/51620968299) checked the [register and memory model](../theory/ring/Lib.antt). `circular-trace` connects any legal resolver to its fixed-delay event across later sampled clears. `raw-trace` characterizes arbitrary inputs at the probe level. `depth-iff` and `cursor-width` apply when the write address by itself controls the first warm transition. A separate startup counter changes that bound.
- **Translation.** Yosys SAT checks the emitted monitor against a literal queue by induction. A universally chosen address tests each live word. The proof also checks the required read slot. Reset establishes the invariant from arbitrary initial bits. The [map checker](../benchmarks/residual/mapped_ring.py) decodes the actual write-address permutation, expands the iCE40 memory model, removes initialization constraints and checks the same relation on the mapped hardware. These are external checks. The host constructs the questions and interprets the decoded circuit.

## Where the AXI implementations disagree

Feed `6, 0, 6` then zeros to the three probe inputs after a sampled clear. At age 128 the ring alarms and the [packed bank](pulse.md) stays quiet. The controller cannot produce that prefix. Both monitors are exact for this controller. Substituting one for the other on an arbitrary probe stream would change the result.

The [combined AnTT check](evidence/axi-ram.json) compares the decoded register equations of the actual 128-clock bank and RAM on the same AXI control logic. They agree on legal prefixes after a sampled reset, including later clears. Preserving the RAM's two-reading rule on arbitrary binary probe streams costs **at least 90 data bits**, with a matching mathematical construction. The legal controller requires 71. The 86 data bits in the generated bank suffice under the controller constraint. These bounds count remembered input information, with elapsed time and the specified sticky output available separately. The stronger result follows from [counting histories with no adjacent hits](../theory/access/RawCost.antt). The [reader](../tools/ram_terms.py) and its interpretation of the Verilog operators are trusted.

Run `make pulse-study` and `make ram-proof` after the two study commands below. The last step checks the proofs and altered terms, then runs [the counterexample in Icarus](../tests/axi_ram.sv) alongside the original controller. The simulation exercises sampled clear at every write address.

## Reproduce the comparison

[The Linux run](https://github.com/nazeeh111/WireWitness/actions/runs/51620968299) includes five generated observers, D3, D4, D10, D64 and D128. Each has a 339-question Rattle transcript. The [driver](../benchmarks/residual/ram.py) checks three source configurations on 21,966 simulation edges and asks ABC PDR about all three at D3 and D4. It checks all five standalone maps by induction, including ten rejected read-address or write-data faults. Another 7,592 simulated edges compare the installed and standalone long-delay maps with the original controller. PDR and SAT evidence applies to binary models. Neither is an AnTT proof about physical RAM.

```sh
make access-study
make ram-study
python3 benchmarks/residual/ram.py --compare build/ram
```

Use `python3 benchmarks/residual/ram.py --audit` to inspect the record without EDA tools. The comparison requires the same hardware and proof subjects. It excludes time, process memory, checker executable identity and frequency estimates.
