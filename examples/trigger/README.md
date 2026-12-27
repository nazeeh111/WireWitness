# One pin, five clocks

A full slot should drop a write unless the reader takes the old item on the same edge. A high sticky bit at the end could come from an earlier false alarm. Try the [interactive test](https://nazeeh111.github.io/WireWitness/trial.html).

In the downloaded lab directory, use Icarus Verilog to drive the real mailbox through clear, fill, hold, replacement and a blocked write.

```sh
iverilog -g2012 -s trial -o trial.vvp mailbox.sv monitor.sv trial.sv
vvp trial.vvp
```

The testbench looks only at sticky after edges four and five. The expected readings are **0 then 1**. Try the supplied alternative, which raises an alarm during the replacement.

```sh
iverilog -g2012 -s trial -o early.vvp mailbox.sv early.sv trial.sv
vvp early.vvp
```

The second command should report `observed 11` and exit with an error. Both circuits produce the same final high level.

## What passing means

The [AnTT argument](https://github.com/nazeeh111/WireWitness/tree/main/theory/mailbox) applies to a closed family of 13,824 two-gate programs under binary, synchronous, correctly wired operation. In this family every program passing the two readings has the required behavior on every finite trace. Six different texts implement that behavior. A pass on unrestricted RTL has no such guarantee. The DUT equations, HDL semantics, drive, wiring and sampling assumptions are described in the [experiment notes](https://github.com/nazeeh111/WireWitness/blob/main/docs/trial.md).

This is a fixed example. The observed pin belongs to the monitor. Its inputs still include the two purchased wires `full` and `take` and the free `put` signal.

## Regenerate the reference

With [WireWitness](https://github.com/nazeeh111/WireWitness/blob/main/docs/install.md) 0.9 or newer on Linux, the first command checks all 2,013 bytes of the archived transcript. Its first two numbers give the format tag (`771`) and question count (`6`). The next commands reconstruct the hardware and its evidence from the bundled project.

```sh
wirewitness replay closed.ww --json
wirewitness build project.json --full-model -o rebuilt
wirewitness verify project.json rebuilt --full-model
cmp monitor.sv rebuilt/monitor.sv
cmp closed.ww rebuilt/closed.ww
```

The original archive uses zero history, zero delay and arbitrary entry states. Signal naming, sample order and export spelling matter. The two JSON evidence records describe separate AnTT and simulation runs. They are for inspection. Rerun `make replay-proof` and `make conformance` from the full checkout to regenerate them. See the [proof guide](https://github.com/nazeeh111/WireWitness/blob/main/replay/README.md).
