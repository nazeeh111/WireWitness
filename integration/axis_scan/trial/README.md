# A skid-buffer trigger that fires twice

A 32-bit AXI Stream register can accept a beat during an output stall by filling its temporary slot. [The original experiment](../README.md) asks whether that happened in a recorded trace. Here the engineer controls the traffic and wants to test the trigger itself.

Let `S R V D` mean input valid, input ready, output valid and output ready, from the most significant bit down. The insertion alarm is high at `1110` (14). A trigger missing the `R` condition also fires at `1010` (10). The buffer only reaches that second word **after** an insertion has set sticky. Even reading sticky at every edge misses the fault. Read the raw alarm at 10 to expose it.

## Try the stricter source

Run these commands from the checkout root with the native programs and [EDA tools](../../../docs/install.md). Use a new output directory.

```sh
python3 integration/axis_scan/trial/study.py --out build/traffic --projects-only
./ww trial build/traffic/quiet.json --family cube -o build/pulse
./ww trial build/traffic/quiet.json --replay build/pulse
```

Here is one shortest drive against all signed conjunctions on the four pins, including constants. Apply the inputs before each rising edge. Read the combinational alarm just **before** the edge and sticky **after** the register update settles. The table shows only the readings needed for this test.

| Edge | S | D | SRVD | Read |
| ---: | :-: | :-: | :---: | --- |
| 1 · clear | 0 | 0 | — | |
| 2 · idle | 0 | 0 | 0000 | |
| 3 · fill | 1 | 0 | 1100 | |
| 4 · replace | 1 | 1 | 1111 | |
| 5 · hold | 0 | 0 | 0110 | Sticky 0 |
| 6 · insert | 1 | 0 | 1110 | Sticky 1 |
| 7 · stall | 1 | 0 | 1010 | Raw alarm 0 |

If the run continues after edge 7, keep `S` asserted until acceptance or reset. Other shortest orders can work. Use the generated `trial.sv` to see the exact drive. `probe[0]` carries `D`, then `V`, `R` and `S` in ascending bit order. With `--family boolean` the test must distinguish every Boolean function on the legal words.

## Which traffic is allowed?

The [wrapper](axis_source.sv) instantiates the [pinned upstream module](../axis_register.v) unchanged with `DATA_WIDTH=32` and `REG_TYPE=2`. The event is `skid.genblk1.store_axis_input_to_temp && s_axis_tvalid`. Two bookkeeping bits let single-cycle assumptions refer to a previous stall and the first active edge. They never drive the buffer or the monitor. Each segment starts with a shared synchronous active-high reset that clears any pending hold.

- **Free** uses the [original project](../project.json). All input-valid and output-ready sequences are allowed.
- **Hold** adds `!held || s_axis_tvalid`. If a beat was offered while input ready was low, the next active edge must still offer it.
- **Quiet** also requires `!first || !s_axis_tvalid`. Source valid must be low at the first active edge after each reset.

These two rules follow the valid stability and reset checks in [AMD PG145, tables on pages 9–10](https://docs.amd.com/api/khub/documents/B18GeWPD8fFG6f4ogHK96g/content#page=9). The experiment models settled binary levels, fixed payload and sidebands in the wrapper, unrestricted sink readiness and a reliable sticky register. Full AXI compliance, faulty reset or storage, and hidden monitor state are outside its scope.

## Reproduce the comparison

```sh
python3 integration/axis_scan/trial/study.py --out build/traffic-study
```

The [study](study.py) checks the source hash before placing a single copy beside the constrained projects. It runs all six trials and replays them. Each entry below counts reachable control states and ordinary transitions. Costs minimize direct alarm samples first and clocks including every reset second. Sticky samples are free.

| Traffic | States | Moves | Legal words | Cube functions | Cube reads / clocks | Boolean functions | Boolean reads / clocks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Free | 4 | 16 | 16 | 82 | 1 / 7 | 65,536 | 4 / 21 |
| Hold | 7 | 22 | 16 | 82 | 1 / 7 | 65,536 | 4 / 21 |
| Quiet | 6 | 18 | 14 | 70 | 1 / 7 | 16,384 | 4 / 17 |

The [Icarus testbench](controls.sv) reaches each skid state by a clocked prefix, tests all four combinations of the two command bits and rejects an inverted stall condition. The study applies the traffic rules independently, checks every graph edge against the exported table up to state numbering, then enumerates alarm functions on the legal words. For each traffic model, two conjunctions and sixteen Boolean functions including the target survive **all** sticky observations. Only the target survives the selected readings. This finite reference check is independent of native certificate replay.

**Why the bounds change.** The four words 2, 3, 10 and 11 occur only with sticky already high. A Boolean rival can flip any one, forcing four raw reads. Every legal word must occur. Words 0, 1, 8 and 9 can occur only immediately after reset. Quiet removes 8 and 9, saving two commands and two resets. The two exits from a full skid slot, 3 and 11, each need a preceding entry at 14. That adds one repeated word, giving `16 + 4 + 1 = 21` or `14 + 2 + 1 = 17` clocks. For conjunctions the mandatory words are 14 and its four one-bit neighbors. None is a first word. Including a reset and a first command gives seven clocks.

## Four direct reads, nine in total

For unrestricted traffic and all Boolean alarms, [AnTT proves](../../../theory/readcount/Lib.antt) that every complete test needs at least four raw samples and nine readings overall. Consider the nine wrong alarms obtained by flipping one word among 2, 3, 10, 11, 0, 1, 8, 9 and 14. A single reading exposes at most one of these errors on any allowed drive. Only a raw read can expose any of the first four.

The [hand-written 21-clock drive](../../../theory/firsthit/Lib.antt) attains both minima. Sample sticky after edges 9, 10, 17, 19 and 21. Read the raw alarm before edges 11, 13, 14 and 15. Only the second sticky reading is high. Edges start at one and include shared clears.

The [lab ZIP](https://nazeeh111.github.io/WireWitness/drive.html) uses a different optimal order. Its raw edges are 7, 8, 9 and 11. Its sticky edges are 5, 6, 17, 19 and 21. The [proof of the issued commands](../../../docs/trial-proof.md#from-downloaded-commands-to-a-minimum) checks those exact positions. Substituting the hand-written positions into that ZIP lets 254 wrong truth tables pass.

After the comparison above, run the [quotation audit](quote.py) against the same unrestricted graph. Omit `--study build/traffic-study` to run just the audit using Python and Icarus.

```sh
python3 integration/axis_scan/trial/quote.py --out build/axis-quote --study build/traffic-study
```

The audit reconstructs the literal rows, drive and readings from Icarus, follows the nine rivals through every reachable control and latch state, and tests all 65,536 truth tables. The planner can choose a different order on this graph. This host check connects the sampled RTL to the quoted instance. Run `make check-logic` separately to verify the theorems.
