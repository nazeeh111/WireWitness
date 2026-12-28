# When pairwise separation misses the price of a test

[Run the controller](../../docs/drive.md#two-setup-slots-three-readings) · [Proof](../../docs/trial-proof.md#one-reading-can-expose-several-faults) · [Recorded measurements](prefix.json) · [Rebuild the study](prefix.py)

A controller accepts requests to three banks for two clocks after reset. It then reports a denial. With a memoryless Boolean alarm on the two-bit bank code, each bank must be tested. A low sticky sample can cover two banks. Every pair is possible but no history covers all three. One more reading must check the denial. The old bound is two, while three readings are necessary and sufficient.

On the [actual controller](../../examples/trial/boot_window/boot_window.sv), the original test already used three readings in six clocks. The change closes a proof gap. The [upgrade check](https://github.com/nazeeh111/WireWitness/actions/runs/52267000998) reproduced the old result with the 0.10.0 archive, replayed it unchanged with the new tool and compared both generations of the monitor, instrumented design and testbench byte for byte.

## Exhaustive comparison

The [reference solver](prefix.py) keeps one sticky bit per possible alarm, including the reference. It explores the full product with the plant through both high and low histories. A second breadth-first search takes unions of the sets of eliminated rivals. It may take readings from independent runs because adding resets costs no readings. The result concerns **total one-bit readings without a clock or direct-access constraint**.

All cases have four legal pin words. The first family uses every reachable two-state, two-command transition function with every permutation of the four words across edges. The second uses two setup slots, one nonempty subset of words permitted in each, then word 3 forever. Keep all ordered subset pairs making the four words reachable. For each graph try every target among the 16 possible Boolean functions and the 10 distinct signed conjunctions including constants.

| Graphs | Alarm family | Cases | Nontrivial prefix certificates | Stronger than packing |
| --- | --- | ---: | ---: | ---: |
| Two-state | Boolean | 4,608 | 4,344 | 0 |
| Two-state | Conjunction | 2,880 | 2,616 | 0 |
| Two slots | Boolean | 1,664 | 1,664 | 104 |
| Two slots | Conjunction | 1,040 | 1,040 | 52 |

All 10,192 host bounds matched the reference minimum. We deliberately request prefix proofs even where packing is tight. Single-reading optima need only the trivial bound. In the compiler the new search runs only when packing leaves a gap. It adds nothing on the two-state corpus or on the previously measured [14 trigger cases](README.md) and [ten converter cases](../../integration/width_trial/README.md) where packing already reached the displayed price.

**An allowance matters.** Choose between paths `00,11,11,…` and `01,10,10,…` from reset. The target accepts only `11`. For conjunctions, one direct read on `11` and one sticky low after `01,10` suffice. With no direct access the exhaustive minimum is three. A high on the first path alone cannot tell whether `00` fired early.

## Growth and fallback

This table isolates the prefix algorithm. It preserves the eight cases that saw no improvement at the original limits. The [separate price study](capacity.md) revisits the same cases with a different certificate. The current compiler can use both methods.

Vary the number of banks and setup slots in an abstract graph. Each ordinary command chooses a bank or denial, with only denial after expiry. The exact answer is one for the denial plus the number of slots-long groups needed to contain every bank, rounding up. Partition the banks across reset segments to achieve it. Pairwise separation gives two on all 17 graphs. The prefix search closes nine. The rest retain two.

| Banks | Slots | Exact | Prefix result including fallback | Menu entries | NAND gates | Median ms | Peak KiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 3 | 2 | 3 | 3 | 4 | 466 | 0.61 | 70 |
| 7 | 2 | 5 | 5 | 22 | 5,994 | 6.60 | 1,085 |
| 9 | 2 | 6 | 6 | 37 | 26,130 | 27.45 | 4,753 |
| 11 | 2 | 7 | 2 | — | — | 1.53 | 64 |
| 9 | 3 | 4 | 4 | 85 | 32,250 | 38.72 | 6,178 |
| 8 | 4 | 3 | 3 | 71 | 36,838 | 42.78 | 6,333 |

These are selected rows from [all 17](prefix.json). A fast fallback is a weaker answer. The number of incomparable histories and residual sets can both grow exponentially. The implementation caps rival count at 32, moves at 2,048, connector width at 64 bits, each certificate table at 512 rows, and work products separately. The 32-bank case includes a 33rd code for denial. It is rejected by the size guard before search.

Times are medians of seven warm wall-clock runs on one Linux x86-64 hosted runner, Python 3.13.18. They cover additional host search, certificate reconstruction, NAND generation and a fixed-input evaluation in Python. Peak is a separate `tracemalloc` run in KiB. The measurements exclude graph construction, original packing, native verification, EDA, subprocess and interpreter memory. NAND gates measure checker work, not FPGA area.

## Reproduction

```sh
python3 -B benchmarks/trial/prefix.py
python3 -B benchmarks/trial/prefix.py --native
python3 -B benchmarks/trial/prefix.py --out build/prefix-local.json
```

The first command repeats deterministic checks and compares transcript hashes without a native toolchain. The second invokes both native checkers. The third records a fresh run, including native checking, in a new file. The [Linux run](https://github.com/nazeeh111/WireWitness/actions/runs/52267000998) closed a 2,052,900-byte transcript of 165 fixed questions, one per improvement across the two studies. These synthetic questions concern the graph and lower-bound certificates only. The [separate RTL test](https://github.com/nazeeh111/WireWitness/actions/runs/52261469769) includes plant reconstruction, hardware generation, simulation, native replay and rejected mutations.
