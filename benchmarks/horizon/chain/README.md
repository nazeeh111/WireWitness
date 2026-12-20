# One state pin or 276 clocks

Can a scope recover a hidden choice from the sequence of commands alone? These two small circuits differ only at the last command. In one, the existing pins settle every past choice after a bounded wait. In the other, a pair of legal executions can agree on those pins forever.

## Run the comparison

With WireWitness, the native Rattle checker, Icarus and Yosys installed, run from this directory. Each invocation creates a fresh directory. For a source checkout, append `--ww /path/to/WireWitness/ww` with the path to the executable.

```sh
python3 check.py --n 4 --out small
python3 check.py --out n24
```

The driver builds both projects and checks the price bands. It replays each bundle in another CLI process, compares the full model with the reference transitions and follows both witnesses. Try `--rtl-only` to run the RTL tests and iCE40 synthesis separately. That mode leaves each `project.json` ready to inspect and performs no native proof.

The expected minimum additional cost for **N = 24** is

| Reporting delay | Finite chain | Reversing loop |
| --- | --- | --- |
| D = 0 | Hidden even with the extra pin | Hidden even with the extra pin |
| D = 1 through 275 | 1 | 1 |
| D ≥ 276 | 0 | 1 |

The one-unit purchase records `q[0]` at every clock. Compare `finite/proof/pair-1.vcd` with `loop/proof/pair-1.vcd` under the output directory. The free command fields agree on both sides. The extra pin separates the runs one clock after the target.

## Why the deadline is exact

Sample immediately before every rising edge following the common reset edge. Hold reset inactive and require `legal` at every sample. The two unsigned fields `lo` and `hi` form one public letter each clock. Starting at state zero, the special letter (0, 0) copies the unobserved `hidden` bit into `hit` and the next state. No other legal letter raises `hit`. After that choice, the next sample of `q[0]` always reveals the event.

For an ordinary letter, `lo < hi < N` and the state must equal one of these endpoints. The next state is the corresponding endpoint of the next pair in lexicographic order. Two runs that disagree at the target now occupy states 0 and 1. Their only common next letter is (0, 1). This forces the subsequent sequence through all **m = N(N−1)/2** pairs.

- The finite circuit disables the last pair as a command. Agreement survives exactly m−1 clocks after the event. Each endpoint still has legal continuations, so the deadline at m is meaningful.
- The loop sends the last pair back to (1, 0). After one lap the two states have traded places. After two laps each run returns to its own starting state. The witness occupies 1 + 2m samples including the target, or 553 samples at N = 24.

The construction adapts the compatible-pair argument for inverse delay in [R. R. Olson, 1970, Chapter VIII](https://ntrs.nasa.gov/api/citations/19700032914/downloads/19700032914.pdf#page=92). Here the question concerns one transition event and a priced additional pin.

## Independent checks

[The Icarus bench](check_tb.sv) reaches every state through real reset paths. At N = 24 it tests 49,152 binary state and input combinations per mode. [The driver](check.py) compares legal rows against a list from Python's `itertools.combinations`. It checks 1,102 legal drives in finite mode and 1,106 in loop mode. Hidden values have identical effects on ordinary letters, yielding 552 and 554 distinct projected moves. A deliberately incorrect return orientation must change exactly four rows.

[The RTL](pair_chain.sv) holds its state on illegal commands. Those clocks lie outside the declared observation contract. The reported iCE40 cells describe synthesis of the example circuit. This experiment does not generate a delayed monitor, measure routed timing or validate a physical FPGA.
