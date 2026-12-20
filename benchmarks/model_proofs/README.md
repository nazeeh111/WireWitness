# Does the split order change which detector proofs close?

A direct question asks the native checker to establish two facts on one NAND model. The selected probes support an exact detector, and no cheaper selection can do so. The method for finding a Boolean split tree is untrusted. The checker re-evaluates the tree on the supplied model.

This study fixes the [ten RTL projects](../sources.json), their selected probes, the proposed detector and all the price evidence. It compares four ways of choosing the next input to split. A second comparison measures how much evidence the direct question adds to the compiler's other checks.

## Reproduce

Use a checkout supporting `wirewitness.experiment/3`, the native detector tag 513 and explicit `FUEL` diagnostics. Use the [measured EDA toolchain](../../docs/install.md) so each imported netlist matches its [placement record](../results/placement.json). The older compiler used for the placement measurements does not support this experiment.

```sh
python3 benchmarks/model_proofs/prepare.py
python3 benchmarks/model_proofs/measure.py
python3 benchmarks/model_proofs/report.py build/model-proof
```

Run from the repository root. Preparation uses Yosys and Z3, with a digest-checked source cache under `build/upstream`. It writes the exact inputs to a new `build/model-inputs` directory. Use `--cache` or `--out` to change either path. Measurement uses the native checker. It accepts `--inputs`, `--out`, `--repeat` and `--timeout`. Use fresh output directories. A new set of replay measurements can reuse prepared inputs.

The output includes `results.json` with raw timings, node counts, tool identities and frame digests. The `forced.ww` file contains only the direct questions and their proposed trees in alphabetical model order. On a supported Linux host, `build/wirewitness-kernel < build/model-proof/forced.ww` should exit 0 with a final `CLOSED` line. [The report reader](report.py) checks the data and prints tables without an RTL import or native execution. Checksums alone cannot establish a proof or validate source translation.

## Fixed questions

[Preparation](prepare.py) runs placement and detector synthesis once per contract. It checks source, configuration and netlist hashes, prices and selected actions against the original placement run. It then reconstructs both the forced direct path and the separate proof path from the same record, preserving assumptions, entry state rule, timing, opposing runs, detector, cuts and rewrites. The direct question replaces one model-bound price check when the repair has positive cost. At zero cost it adds one question. All other question headers must be identical.

Automatic selection happens before native execution. It can retain host advice, ask the checker to discover a tree itself on a small support, or omit the direct claim. A forced reconstruction checks that the full question can be built independently of that choice. The benchmark tries a dynamic proposal even for a small question normally sent straight to native discovery. It never converts a rejected tree into a successful separate proof.

## Four orders

The [native checker](../../kernel/src/main.rt) uses the first still-free input in a supplied fixed order. The other path accepts an explicit tree. All four methods use exactly the same direct question header, including the model, prices, witnesses, plan and detector. Only the order or tree suffix changes.

| Method | How the next split is chosen |
| --- | --- |
| Priority | A fixed order by minimum distance from event, alarm or legality. Inversions cost zero. |
| Frozen | Compute the initial fan-in votes once. Sort by decreasing score with priority as the tie-breaker. |
| Hindsight | Give a fixed order access to the entire dynamic proposal. Rank inputs by how often a uniformly random input would reach their splits. Break ties by earliest depth and then priority. |
| Dynamic | Recompute the active fan-in after every assignment using the compiler's [proposal function](../../src/wirewitness/proposal.py). Unresolved endpoints send weight through gates that still affect the outcome. |

Hindsight is a diagnostic control. It needs an already discovered tree. It cannot serve as an independent discovery algorithm. For a tree with the same split variable across each depth, the driver requires this fixed order to recover the identical tree. Even when it fails, other fixed permutations may work.

The standard limit is **32,767 visited nodes per question**. A full binary tree with `L` leaves has `2L − 1` nodes. The host proposal also has a work limit of `floor(8,000,000 / width)`, where width counts model inputs and gates, projected observations and detector gates. The smaller cap is recorded per row. A proposal receives no extra nodes. Equal node limits do not imply equal computation per node. An exhausted search gives no verdict.

## How to read the batches

| Batch | Contents |
| --- | --- |
| `separate` | All ten complete proof batches using separate price and detector checks. Each case must reproduce the archived native transcript digest. |
| `auto` | The same ten cases under automatic selection. The compiler still emits the independent detector comparison and other checks. |
| `forced` | One direct question per successful dynamic proposal, including the small cases. This isolates direct replay and omits the companion questions. |
| `priority`, `frozen`, `hindsight`, `dynamic` | Direct questions on exactly the models that closed under all four methods. These timings exclude models where any method failed. |
| `extra_static` | Remaining successful fixed-order trees, if any. They also undergo explicit replay. |

[Measurement](measure.py) discovers each distinct fixed order once per model. Shared orders reuse the same result. Native discovery includes checking the tree it found. Proposal CPU and wall times cover the Python function alone. Comparing those two timings directly would conflate different work. Replays use the saved trees with discovery disabled and must echo the original trees exactly.

Four rounds rotate the starting method within each matched comparison. The two standalone validation batches run once. A fresh [timing process](child.py) records wall time around one native invocation and reads CPU time and peak resident memory for its waited-for child, including any configured launcher. Process startup and I/O are included. Python preparation, RTL import, solver search, mapping and routing are outside replay. Shared-host timing and launcher memory can dominate small batches. These ten contracts and these specific orders give no estimate of the best possible split order or general FPGA performance.
