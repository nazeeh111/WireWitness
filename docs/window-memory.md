# Remember the decision, release the history

A link monitor should report the 64th consecutive valid sample with no error, then keep reporting on each further good sample. Two wires times 63 previous clocks would use 126 data flip-flops. **Six data bits suffice.** The monitor needs only the number of trailing good samples, saturated at 63.

## From a property to hardware

Use the [local compiler](install.md) on the bundled link receiver.

```sh
./ww init link --example qualifier
./ww build link/project.json --full-model --min-data --synth -o small
./ww verify link/project.json small --full-model
```

The event is `held(valid && !error, 64)` with `history` set to 63. A sampled clear starts a new interval. Number active samples from zero. Before edge 63 the validity output is low. At edge 63 the alarm is high exactly when all 64 samples are good. At edge 64 it tests samples 1 through 64, and so on. A single error clears the run length. Sticky records any delivered alarm since the last sampled clear.

Compile `monitor.sv` with `attached.sv` and your original RTL if the source wrapper is available, or use `instrumented.sv` for the flattened integration. The bundled `reference.sv` implements a shift bank for verification. It does not belong in the FPGA integration. In the [recorded mapping](../benchmarks/residual/) the optimized standalone monitor used 13 registers, six for data, six for startup and one for sticky. Synthesis can choose a different representation.

On [fixed-history plans](horizon.md), `--min-data` requests a direct window and minimizes its data memory. Here is an example on the AXI-Lite write controller.

```sh
project=integration/axil_write/payload.json
./ww horizon "$project" --lookback finite --implement 1 --synth -o shift
./ww horizon "$project" --from-horizon shift --implement 1 --min-data --synth -o encoded
./ww horizon "$project" --replay encoded
```

The second build checks the previous compact detector again, including its choice of answers on impossible bus words. Two previous ready bits become one saved conjunction. The raw pin identities stay fixed. A delay plan from reset whose event cannot be recovered in the target-to-report window still needs the continuous implementation. Omit `--min-data` on such a plan.

## From a state table to a counter

Add `--counter` to `build` or `horizon --implement D`. It implies `--min-data`. First the compiler finds the states. It then tests whether the response can be written as an up or down counter in the existing numbering. In each clock a predicate decides whether to advance toward saturation or restart. A separate predicate can fire when the current state is saturated, even on a sample that ends the run. The predicates are truth tables over at most four current probe bits. The search considers machines with at least three states.

```sh
./ww build link/project.json --full-model --counter --synth -o counted
./ww verify link/project.json counted --full-model
```

Inspect `memory.counter` for the direction and the masks. Bit i of each mask applies to probe word i, with `probe[0]` least significant. The additional Rattle question compares [arithmetic with the complete transition table](../src/wirewitness/residual_counter.py) on **all** state patterns and current readings. A spare pattern follows the outgoing edges of state zero. The independent Yosys relation checks the emitted register logic, including clear, against the history encoder. This arithmetic proof concerns the translated Boolean equations. It does not give AnTT a SystemVerilog parser.

If no pattern fits, the compiler keeps the minimum-state table and reports this on stderr. No fallback is attempted after a failed proof. A compact state encoding may use more LUTs than a plain shift register. [Compare all three versions with hand HDL](../integration/spi/).

## Which minimum?

1. The planner first chooses a minimum-price set of observations for the RTL event. If you use `--lookback finite` it also finds the shortest earlier history among the cheapest purchases.
2. The direct detector maps every binary window to a bit. Its correctness obligation for the event covers the legal executions allowed by the project. Several functions can agree on those and differ elsewhere.
3. For **this entire detector function**, the memory pass finds the smallest possible state set across deterministic machines after a common warm-up. Registers used solely for the common validity schedule and sticky are separate. A count of k states costs ⌈log₂ k⌉ binary data bits. An always-combinational function has a single state and costs zero data bits.

A different completion, probe set or hardware architecture can be cheaper. Look at its actual FF, LUT and routing estimates. In the [parity experiment](../benchmarks/residual/) no data bits can be removed and the encoded machine costs two additional logic cells. Keep the original shift option as a baseline.

## What if the RTL forbids some readings?

`horizon --legal-data` computes a lower bound and tries to shrink the machine on legal controller streams. It implies `--min-data` and retains the total detector as a reference. The new implementation may respond differently to impossible words.

```sh
P=integration/axil_write/payload.json
./ww horizon "$P" --lookback finite --implement 4 --min-data --synth -o total
./ww horizon "$P" --from-horizon total --implement 4 --legal-data --synth -o legal
./ww horizon "$P" --replay legal
```

The four-clock detector above has **10 states**. Seven occur on legal streams. One can reuse the response of another on every word it can receive. The result has **six states**, three data bits, three startup bits and one sticky bit. The [separate retiming study](../benchmarks/residual/#a-stronger-baseline-for-delayed-writes) fixes an earlier response on all words and has eight states. Both detectors implement the same event on the original RTL.

[Six measured histories](../integration/axil_write/delay-family.md) explain the lower bound. Each reaches the same age with sticky low. On a common continuation even the entire offered menu agrees, yet every sequence of four required alarms differs. Two bits force at least two histories to collide. The compiler also permits a different continuation for each pair. Each observed prefix stays fixed across all its comparisons.

When the bounds still differ, the compiler also tries cuts with sticky already set and groups hidden executions by their observed prefix. A competitor that sees the same samples must store the same data, even if the hidden circuit can reach different states. A pair may choose any one of those executions on each side to obtain matching future readings and different answers. Every comparison uses the same elapsed time and the same sticky value. The [SERV examples](../integration/serv/) exercise both improvements.

In this second form, `legal_data.sticky` is the common bit and `prefix_paths` counts concrete executions, potentially more than the number of histories. In `horizon.json`, each `access.prefixes` entry groups paths with identical observed words. Each side of a pair contains a zero-based path index within that group and the continuation move indices. Records without `access.sticky` keep their earlier flat paths, clear register and proof questions.

Read `monitor.legal_data` in `report.json`. Equal state bounds prove a minimum. Equal bit bounds alone prove the width. Otherwise the implementation has a verified upper bound. If `all_menu` is true, the lower bound holds for any subset of the offered signals. Otherwise it applies to the implemented pins. Competitors get the same clock schedule, validity and sticky OR. Count any other retained information as data state.

The [three additional native checks](verification.md#legal-stream-memory) follow the exact original proof prefix when refining the same table. The observer may restart at any reachable control state, with renewed warm-up after each sampled clear. Use ordinary `--min-data` to guarantee the original answer even on impossible inputs.

Limits include 64 initial codes, 512 candidate history endpoints per cut, cuts through clock 256 and 16,384 path steps. The optional grouping pass counts each endpoint in each group toward the frontier limit and stops at 400,000 expanded moves per cut. The search may miss a smaller machine. A limit conveys no impossibility verdict. Choose one of `--counter` and `--legal-data` because they lower the same table in different ways.

## Why the machine is minimal

Call the largest age of any used probe bit h. Imagine two tapes of h previous input words. They can share a data state exactly when **all future continuations give identical answers**. The past disappears after h further inputs, so differences can only appear at the next h decisions. No randomized sampling is needed.

The [search](../src/wirewitness/residual_search.py) builds one ordered binary decision diagram per future output. It branches on history before future inputs, taking the most recent sample first. At the boundary the remaining functions form a signature. Equal signatures share a code. Shifting a fresh word into one representative of each class determines its transition. A shared decision tree separates the proposed codes, with a fresh copy of the starting tape for each experiment.

For the link, consider counts i < j. Supply 64 − j good samples. The higher count triggers at the last sample, while the lower one still has not reached 64. Every count is reachable by the time validity starts. Together these conditions require at least 64 data states.

## What the proofs cover

[Two AnTT kernels](https://github.com/nazeeh111/WireWitness/actions/runs/50708442629) checked [52 general statements](evidence/antt.json) in the [residual library](../theory/residual/Lib.antt). `width-iff` proves sufficiency by constructing a binary encoding, and necessity by embedding the tested codes in the state of any correct competitor. `train` constructs a tree of at most k − 1 experiments. `lag-optimum` shows why exactly delaying an unconstrained bit by h clocks can never beat an h-bit shift register. `every-clock` covers renewed warm-up after sampled resets.

For each run the [translator](../src/wirewitness/residual.py) reconstructs two questions for Rattle from the detector, pin order and the `memory` record in `experiment.json` or `horizon.json`.

- On **all** tapes and all next words, output agrees with the detector and the computed successor equals the encoding of the shifted tape.
- The all-zero tape encodes reset. Each claimed code has a representative that encodes to it. The detector produces the answers that route every representative to its own leaf in the separating tree.

### Projecting the encoder check

One input can affect both reads of a window encoder. Compare the diagrams for the present tape and its one-clock shift in the same absolute column order. When both read a column, advance both with the same bit. At the two leaves, compare the stored state's alarm with the detector and its successor with the shifted code. This builds a predicate for a *bad* transition.

Keep the new probe word and every position the detector reads. For any other position, combine the two possible bad-transition results by OR. This removes the position but preserves the existence of a counterexample. Rattle must still close the resulting question over every remaining assignment. OR would be wrong on a good-transition predicate.

The compiler tries this on windows with at least 20 input positions and at most 12 retained ones. A limit of 32,768 diagram pairs bounds the traversal. `memory.identity = "paired"` records the choice. Old records retain their original proof question. The [AnTT argument](../theory/paired/Lib.antt) proves soundness and the transfer to the residual observer under the diagram interpretation. The column labels, conversion to NAND gates, and correspondence of both diagrams with their raw tapes remain host obligations. [Three longer AXI results](../benchmarks/residual/projection.json) exercise this path.

### From memory checks to RTL

The host checks the shape of the tree, constructs the NAND questions and links them to the general argument. Native replay consumes the submitted proof words and does not run minimization. A trusted SystemVerilog reader is needed to extend the proof to source text. In two specific cases the [reader](../tools/check_residual_quote.py) checks the entire monitor and its shift reference. Both AnTT kernels check the resulting equations. The [two receipts](../benchmarks/residual/results.json) include the detector, signed gates, new code, old shifts, physical register counts and the resulting outputs over arbitrary binary histories after sampled restart. These quotations do not parse the original RTL, verify Yosys or prove that the author chose the intended event.

```sh
make memory-study
make memory-proof
python3 benchmarks/residual/audit.py --compare build/window-memory
```

For another small sliding `horizon` export, use `python3 tools/check_residual_quote.py encoded --out encoded-proof.json` with the pinned proof tools. This optional reader accepts two to eight codes, up to six combined history and current bits, up to six code and current bits, a fill through eight and at most 40 nodes per diagram. Check the original project with `ww horizon --replay` first.

By default the generated `check.ys` also uses Yosys SAT to compare the reference with the event over a complete window. A separate miter compares the reference with the recorded Boolean detector on arbitrary binary probe words. The generated `relation.sv` then checks the real encoded monitor against its encoder relation, including base on clear, validity and sticky update. This final step is inductive and does not enumerate all tapes. Simulation and SAT results are independent of the AnTT and Rattle proofs. The assumption is binary operation at ideal edges. A reset that never reaches a sampling edge can break the contract.

## Limits and fallbacks

The symbolic search can still grow exponentially. This version admits through 256 codes, 4,096 nodes per emitted decision graph, 65,536 Boolean nodes in discovery, at most 512 combined pin positions and a maximum age of 128. There are also product, work, native proof and time limits. A limit produces no minimality verdict. Keep the original window implementation by omitting `--min-data` or investigate a shorter window. A project with `start: reset` specifies just the first complete window, outside the repeated-window problem. The default source and probe limits still apply.

[Background and prior methods](research.md#how-much-data-must-the-monitor-remember) · [Reproducible comparisons](../benchmarks/residual/)
