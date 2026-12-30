# Decode a missing grant on an upstream round-robin arbiter

[Alex Forencich's arbiter](https://github.com/alexforencich/verilog-axis/blob/48ff7a7e2ef782cf778d47910cf85835c64b1bce/rtl/arbiter.v) and [priority encoder](https://github.com/alexforencich/verilog-axis/blob/48ff7a7e2ef782cf778d47910cf85835c64b1bce/rtl/priority_encoder.v) are included unchanged at one pinned revision with both MIT notices. The [project](project.json) selects four ports, round-robin arbitration, low-index priority and blocking until acknowledgement.

Suppose you need a trigger whenever port zero has a grant but has not acknowledged it. You already observe the encoded index, valid bit and acknowledgement for port zero. Must you also tap the direct one-hot grant line?

```sh
make arbiter
```

The [driver](run.py) verifies the digests of [arbiter.v](arbiter.v) and [priority_encoder.v](priority_encoder.v), runs three native builds, replays each and simulates the resulting source attachment. The default path works offline once the tools are installed. Add `--cache build/verilog-axis` to the Python command to fetch or verify the same revision independently. Use `python3 integration/arbiter/run.py --out build/another-run` for a fresh run. The [recorded results](results.json) separate observation prices from standalone iCE40 synthesis counts.

| Entry | Additional price | What happens |
| --- | ---: | --- |
| Arbitrary bits | 1 | The one-hot and encoded registers can disagree. |
| First post-reset sample | 0 | The event is always false. |
| Any reset-reachable sample | 0 | The index and valid bit identify the active grant. The event genuinely takes both values. |

There are 11 state bits, 2,048 unrestricted patterns and **eight reachable states**. Four active grants determine their own rotation masks. Four idle states retain one of the masks `0000`, `1000`, `1100` or `1110`. A reset yields idle with the all-zero mask. The price-zero detector uses four observed bits. It maps to four LUT4s and one FF in this run. Paying one for the direct grant line makes a smaller standalone monitor, three LUT4s and one FF. Probe price and logic area answer different questions.

The [Icarus testbench](checker_tb.sv) builds all eight states with actual input sequences. For each it drives all 256 request and acknowledgement words. It compares a separate one-hot arbitration model, the original DUT and the attached DUT, including their masks and next state. It checks the alarm before each rising edge and the sticky bit after it. There were 128 alarms over 2,048 transitions. A deliberately miswired `acknowledge[1]` tap fails. These are exhaustive checks of this small transition table in simulation. They do not measure physical hardware.

## A lowering corner case

For this configuration, Yosys emits X-valued data on contradictory paths of nested multiplexers. For example, a path might require the exact same selector to be both zero and one at one time. [The importer](../../src/wirewitness/rtl.py) follows a repeated selector's already chosen branch within the same mux tree. It never fills an unknown with a guessed value. The restriction stops at state boundaries and does not enter the unconditional cache. [Regression tests](../../tests/test_mux_paths.py) require acceptance of the guarded path and rejection of a real X or Z, including a selector from another sample.

## Recover the alarm itself

The [fixed connector](trial.json) keeps valid, the two encoded grant bits and port 0's acknowledgement. The [lab](https://nazeeh111.github.io/WireWitness/drive.html?case=grant-boolean) and [CLI walkthrough](../../docs/identify.md) use the same RTL. A low sticky sample at edge 10 rules out nine possible firing words. Losing it leaves 1,023 tables, including a fault that also fires on port 2.

Run `python3 -B integration/arbiter/readout.py --native` from the repository root with Node, Icarus, Yosys, Z3 and both native programs. The [driver](readout.py) checks the third-party bytes, simulates both omitted sites on the reference and the corresponding faulty monitors, enumerates compatible tables and checks the answer signatures of the generated drives. [Recorded results](readback.json) include the recovered tables in both cases. This is a simulation and formal check on a reset-reachable, single-clock model.
