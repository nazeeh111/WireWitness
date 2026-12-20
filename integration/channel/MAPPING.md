# What does a narrower bus cost after routing?

The generated memory channel sends **two bits instead of five**. Across five new placements, its median crossing used 33 routing switches versus 50 on the raw bus. The complete register path used 17 logic cells instead of 15, and its median critical delay rose from 4.529 to 5.495 ns.

There is a second choice even after fixing the two-wire code. Using the same message table, the new [shared-predicate implementation](../../docs/channels.md#how-the-compiler-finds-shared-logic) reduced logic from nine LUT4s to seven and lowered the median critical path from 6.314 to 5.495 ns. It matched the LUT count of the hand design. The original mux implementation still had a smaller median count of crossing switches.

## Held-out placements

For each of the three contracts and five held-out seeds, compare the compiled code with the corresponding generated raw control. The 15 paired comparisons give the following counts.

| Metric | Code lower | Equal | Code higher |
| --- | ---: | ---: | ---: |
| bus PIPs | 14 | 1 | 0 |
| data PIPs | 5 | 2 | 8 |
| packed logic cells | 0 | 0 | 15 |
| critical delay | 0 | 0 | 15 |

The tie in crossing count occurred on the skid register from reset at seed 43. None of the narrower designs improved delay in these comparisons. A reduction in long nets does not establish lower total routing demand.

The next table shows medians across the five held-out placements. The last column gives one control run with free placement. Times are register-to-register critical paths in nanoseconds. A programmable interconnect point (PIP) denotes one routing edge reported by nextpnr. Bus PIPs cover message nets including branches. Data PIPs include the bus and all local data routing between registers. These counts do not measure physical length, congestion or energy.

| Contract | Implementation | Bits | TX / RX LUT4 | Logic cells | Bus PIPs | Data PIPs | Split ns | Free ns |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Skid from reset | raw | 2 | 0 / 2 | 9 | 17 | 29 | 3.416 | 1.596 |
| Skid from reset | hand code | 1 | 1 / 2 | 10 | 12 | 33 | 4.349 | 2.450 |
| Skid from reset | compiled code | 1 | 1 / 2 | 10 | 12 | 33 | 4.349 | 2.450 |
| Skid at any entry | raw | 3 | 0 / 2 | 9 | 24 | 35 | 3.416 | 1.596 |
| Skid at any entry | hand code | 2 | 1 / 2 | 10 | 17 | 34 | 4.328 | 2.429 |
| Skid at any entry | compiled code | 2 | 1 / 2 | 10 | 17 | 34 | 4.328 | 2.429 |
| Memory requests | raw | 5 | 0 / 5 | 15 | 50 | 83 | 4.529 | 2.583 |
| Memory requests | hand raw | 5 | 0 / 5 | 15 | 48 | 80 | 4.531 | 2.632 |
| Memory requests | hand code | 2 | 3 / 4 | 17 | 35 | 86 | 5.516 | 3.570 |
| Memory requests | compiled code | 2 | 3 / 4 | 17 | 33 | 84 | 5.495 | 3.549 |
| Memory requests | mux raw | 5 | 0 / 7 | 17 | 65 | 101 | 4.627 | 2.562 |
| Memory requests | mux code | 2 | 4 / 5 | 19 | 29 | 97 | 6.314 | 4.368 |

**Raw** and **compiled code** are the outputs of each published bundle. Only the memory project uses `--lut4`. Its two **mux** controls regenerate the same table with the default compiler, keeping the code assignment and payload fixed. **Hand raw** and **hand code** are independently written comparison circuits. All 12 circuits have one free and eight separated routes each, giving 108 implementations in [the raw record](mapped.json).

## Reproduce

From the root, with [the EDA tools](../../docs/install.md) on `PATH`, run `make channel-map`. This requires `yosys-config` for the iCE40 simulation library and a Python-enabled `nextpnr-ice40`. The following commands let you select a fresh output path and run two circuits in parallel.

```sh
python3 -B integration/channel/map.py --out build/routes.json --jobs 2
python3 -B integration/channel/lut_bounds.py --mapped build/routes.json
python3 -B integration/channel/summarize.py --input build/routes.json
```

Use `python3 integration/channel/summarize.py --check` to check the published tables and input digests without EDA tools. Use [the lower-bound replay](LUT_PROOF.md) to inspect the native evidence independently.

The [runner](map.py) checks the saved RTL and row hashes against the [upstream simulation record](results.json). Run [the original benches](README.md) to recheck the upstream designs and native proofs. [The registered shell](registered.sv) drives all 16 reset-reachable skid rows, 32 arbitrary-entry skid rows and 256 memory-interface rows through Icarus, once at RTL and again with Yosys's mapped primitives. The shell launches X and Y together on edge n. It checks the message immediately after that edge and the event vector on edge n+1. It perturbs both input buses between edges and drains the last response. The shell has no reset. Only the listed Boolean rows carry a contract.

## Placement and accounting

Yosys maps the modules separately with `synth_ice40 -noflatten`, then flattens the mapped netlist for routing. The runner checks every launch and capture flip-flop. The skid circuits retain all seven registers, including the unused T register in the two-bit raw control. The memory circuits have eleven. Logic cell counts include the packer's two constant cells. Receiver LUTs can share a cell with the output flip-flop.

[The placement hooks](place_bus.py) assign logic to two 2×2 blocks at columns 6–7 and 26–27, rows 15–16. The hooks shuffle legal sites by seed, placing register endpoints first in external bit order. Matching input and event bits get identical sites across variants. The post-route check verifies every assigned logic site and requires exactly the declared message nets to cross between partitions. Every separated message spans at least 19 columns. Fixed sites model distant endpoints. They can make local routes worse. We examined seeds 1, 17 and 61 while developing the implementation. With the code, shell and placement policy fixed, we then tested seeds 23, 43, 89, 113 and 167. The free control uses seed 1 without site assignments. The five new seeds test placement sensitivity. They reuse the same three event contracts.

See [all routes](mapped.json) for the per-seed values and tools. `min_dx` is the smallest signed column difference across the message sinks. `max_bus_ns` is the largest routed message delay to any sink. `critical_bus_ns` is the message delay on the worst register path and can be zero if that path starts at Y. `critical_ns` includes clock-to-Q, logic, routing and setup. The target is an iCE40-HX8K-CT256 at 48 MHz with automatic I/O placement and timing failure allowed. These are small standalone implementation estimates. They exclude board I/O timing, the surrounding CPU or buffer, and contention from other circuits.

## Hand controls

The skid hand codes use the [same equations as the upstream benches](README.md). For memory requests, the hand designs share one LUT testing whether all four byte enables agree. For a uniform mask, bit zero distinguishes an empty mask from a full one. The two-bit hand sender uses exactly the saved code labels. It checks strobe zero, whereas the compiler retains strobe three. Both agree when the strobes are uniform. The direct hand receiver gets the five raw pins.

[The small bound check](lut_bounds.py) covers the complete memory table and acyclic networks of single-output four-input LUTs with ordinary wires. Four different response vectors over Y force any two-bit sender to assign four distinct labels. The check tries all 24 permutations. Neither code bit fits in the first LUT, so the sender needs at least three. The three distinct events each need a LUT. If the receiver had only three, the first two LUTs would each have to produce an event. The check tries every order and every selection of up to four inputs, including the earlier event when computing the second. None works, so at least four LUTs are needed. For raw decoding every event depends on all eight pins. Two LUTs can cover at most seven pins for the first output, leaving a minimum of five LUTs for all three. Both the hand mappings and the factored outputs attain these bounds. The bounds concern LUT count only for this contract. They exclude dedicated primitives and timing.
