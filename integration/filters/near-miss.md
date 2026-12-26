# One sample short

A signal has to stay high for five clocks to pass this OpenTitan input filter. Did a pulse stop after **exactly four**? At sample 4 the input drops. The recorder missed the raw input at sample 1. The filter and monitor saw it normally.

```text
Sample            0   1   2   3   4
Recorded input    1   ?   1   1   0
Input two ago     0   0   1   1   1
                              ↑
                  A second copy of sample 1
```

## Replay in a minute

Install [WireWitness](https://github.com/nazeeh111/WireWitness/blob/main/docs/install.md) with its checker and EDA tools. Run the commands in the extracted directory. If you use a source checkout or a Linux archive, substitute the absolute path to its `ww` launcher for `wirewitness`.

```sh
wirewitness doctor
wirewitness allocate project.json --replay evidence --data-bits 2
wirewitness allocate project.json --replay evidence --data-bits 3
```

The public pins are input, enable and output. Each extra history wire costs one. Two data bits fit the three-state design `s3`. It buys one wire, the input two samples ago. Three data bits fit `s5`, which needs no extra probe. Both also use three startup bits and one sticky bit. Cost does not predict the physical size of the connected design.

## Check the missing reading

```sh
wirewitness scan project.json near-miss-s5.vcd --from-allocation evidence --plan s5 \
  --tap-bus near_miss.captured --scope near_miss --skip 1 --anchor reset \
  --reset-net near_miss.rst_ni --at 4 -o public-only
wirewitness scan project.json near-miss-s3.vcd --from-allocation evidence --plan s3 \
  --tap-bus near_miss.captured --scope near_miss --skip 1 --anchor reset \
  --reset-net near_miss.rst_ni --at 4 -o two-ago
```

Open the two generated `report.html` files. Public pins alone leave the event ambiguous through sample 15. The extra wire recovers the missing bit at sample 3. At sample 4 the verdict becomes `failure`, which means the requested event is true. This is a demonstration on two simulated recordings. Other missing readings can defeat either plan.

## Compile your choice

Use a fresh output directory each time.

```sh
wirewitness allocate project.json --delay 0 --history 4 --route -o fresh
iverilog -g2012 -s ww_instrumented -o circuit \
  fresh/s3-instrumented.sv fresh/s3-monitor.sv
```

Compile one matching pair. Each flattened wrapper already contains the filter. The observer sees the settled values before every rising edge, including bypass cycles. Enable controls the output, and the internal history keeps updating. A reset must cover a sampled edge. An asynchronous reset pulse missed by the monitor is outside this contract.

The [integration study](https://github.com/nazeeh111/WireWitness/tree/main/integration/filters) contains the upstream revision, independent reference machines, testbench and replay scripts. The unmodified OpenTitan filter carries its upstream Apache 2.0 license and notice.
