# What did the probes cost after installation?

[Try the curve](https://nazeeh111.github.io/WireWitness/allocation.html) · [What is being optimized?](../../docs/allocation.md) · [Raw results](installed-results.json) · [Linux run](https://github.com/nazeeh111/WireWitness/actions/runs/51907693975)

For a pulse one clock short of qualifying, three different probe budgets produced **32 logic cells** after integration. A simpler question, how many bits must cross the RTL interface, has a different answer at each budget. No measurements here come from a physical FPGA.

| HX8K CT256, flat synthesis | Extra wires | Data bits | FF | LUT4 | Placed LC | Hand LC | Median MHz |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original filter and harness | — | — | 12 | 6 | 19 | — | 162.4 |
| `s1` | 4 | 0 | 16 | 13 | 27 | 26 | 146.0 |
| `s2` | 2 | 1 | 17 | 15 | 32 | 29 | 155.7 |
| `s3` | 1 | 2 | 18 | 19 | 32 | 31 | 150.1 |
| `s5` | 0 | 3 | 19 | 19 | 32 | 35 | 162.8 |

All generated designs have another three startup bits and a sticky flag. FF, LUT4, LC and frequency include the filter, monitor and harness. Hand LC uses [independent recurrences](installed_hand.sv) in the very same generated wrappers. The compiler used fewer cells than hand logic in one of the four flat comparisons. Each design was mapped once and routed at seeds 1, 7 and 29. MHz is the median internal clock estimate from nextpnr at a 48 MHz target. A few routes on an otherwise empty device cannot predict timing in a congested design.

## A shift register that disappeared

A second control used four bits of input history, exposed only the three public pins and cleared its data synchronously. Changing only the data clear to match the filter's asynchronous reset gave synthesis an opportunity to share the history. Valid and sticky retained their sampled clears.

| Mapping | Sync shift LC | Async shift LC | Shared history registers, sync / async |
| --- | ---: | ---: | --- |
| Flat | 33 | 26 | Names can disappear |
| Keep taps and history names | 33 | 26 | 0 / 4 |
| Map separately, flatten afterwards | 36 | 36 | 0 / 0 |

The kept async history and the filter had the **same four mapped Q nets**. Keeping a name does not guarantee a physically independent probe boundary. Mapping separately removed these aliases and also changed combinational optimization. The experiment does not assign the entire area difference to those four flops. Use the [recorded keep and split variants](installed-results.json) to evaluate the placement sensitivity of each plan.

## Controls and scope

* [Eight I/O pads](installed.pcf) and [seven endpoint flops](installed_sites.py) occupy the same sites across all designs, with launch and capture 20 columns apart. The [original harness](installed.sv) echoes its three launched input bits on its spare outputs. A null monitor in the generated wrapper cost 19 LC flat, identical to the baseline. Mapping separately cost 20 LC for that null wrapper and 19 for the original.
* The [comparison circuit](installed_miter.sv) checks the registered filter output against both the original source and an independent run counter. It also checks the valid, alarm and sticky outputs. The first launch forces reset. Subsequent sampled inputs are unconstrained. Checks skip uninitialized pipeline contents and the first old sticky capture.
* ABC PDR accepted all 26 mapped cell models after `async2sync`. Forcing a capture register's D input to zero was detected at frame 2 on the four original or null controls and frame 7 on all 22 detectors. This tests sampled reset and the Yosys cell models. It does not verify between-edge pulses, the routed bitstream or the board. Separate tests of the [unmapped designs](check_marginal.py) cover independent monitor rearm.

## Reproduce

Use the [pinned EDA suite](../../docs/install.md) with Python-enabled nextpnr. The audit checks recorded sources, counts, seeds and medians. The two make targets rebuild the exports and all 78 routes and compare the details against the archive. Use a fresh directory for each run.

```sh
python3 -B integration/filters/check_installed.py
make allocation-study
make allocation-placed
```

For a smaller replication after `make allocation-study`, select any named implementation and one seed.

```sh
python3 -B integration/filters/installed.py build/allocation/curve build/allocation/comparison \
  --only keep-async --only split-async --seed 1 --out build/two-controls
```
