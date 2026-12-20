# Connect a generated monitor

A successful exact build produces a synchronous SystemVerilog module and a pin map. The shortest path to a running example uses the [mailbox](../src/wirewitness/examples/mailbox.sv). Run these commands from the repository root after [installing the tools](install.md). Choose a new output directory for each build.

```sh
./ww build src/wirewitness/examples/mailbox.json --delay 1 --route -o build/trigger
./ww verify src/wirewitness/examples/mailbox.json build/trigger --delay 1
```

The request at time **t** fails exactly when `put[t]` is high and `ack[t+1]` is low. The registered acknowledgement at **t** describes the preceding request. Waiting one cycle lets this design avoid exposing the occupancy and read-enable signals.

## Connect the pins

Use `report.json` → `pins` from *your build*. Each entry gives a physical bit index, the net to drive it, and the greatest sample age the circuit needs. The compiler shares history internally and drops unused probes. If the list is empty, tie the single dummy input low.

For this mailbox, `probe[0]` is `ack` and `probe[1]` is `put`. Compile `monitor.sv` alongside your original design and instantiate the observer in the same clock domain.

```systemverilog
wire trigger_valid, trigger, remembered;
ww_monitor observe (
    .clk(clk), .clear(rst),
    .probe({put, ack}),
    .valid(trigger_valid), .alarm(trigger), .sticky(remembered)
);
```

Both signals are sampled directly. Adding a pipeline stage to just one probe changes the question. See [the WBScope bridge](../integration/wbscope/README.md) for a complete design that records the trigger and reads the buffer over Wishbone.

## Sample at the rising edge

Interpret the combinational outputs **just before** each rising edge. The observer shifts history and updates its registers on that edge. The following table uses the mailbox's 9 samples of history and 1 sample of delay. Sample 0 is the first rising edge after releasing clear.

| Pre-edge sample | `valid` | Meaning |
| --- | ---: | --- |
| Clear asserted | 0 | This edge clears the fill counter and sticky flag |
| 0 through 9 | 0 | History is filling |
| 10 | 1 | First answer, for the request at sample 9 |
| 11 | 1 | Next answer, for sample 10 in this sliding-window project |

- Assert the active-high `clear` input across at least one rising edge before use. Tie it to the DUT's reset with the correct polarity. If no reset is declared, drive it separately. The default clear is synchronous. A pulse between clocks can reset the DUT without clearing the observer. Re-arm both before relying on a new window. For continuous observers only, [`ww track --async-clear`](tracking.md#reset-between-rising-edges) can reset the monitor between edges if every live register has the same asynchronous reset. Check reset pulse width and release timing in your actual clock domain.
- For history **H** and delay **D**, the first valid decision is at sample **H + D**. With `start: "any"` or [`start: "reachable"`](reachability.md), every subsequent full window is valid until clear. With `start: "reset"`, only that first full window is valid. Rearm with another reset edge. The DUT must match the project's [reset and environment assumptions](projects.md).
- `alarm` is low while invalid. It can remain high across consecutive failing windows. `sticky` captures a high alarm **on the edge** and holds it until the next clearing edge. A pre-edge capture therefore sees the remembered alarm one sample later.
- A [guard](guards.md) replaces `alarm` and `sticky` with four classification signals. It shares the same pin order and timing conventions. Use `guard.sv` and instantiate `ww_guard` for that build.

## Attach to the original design

When every pin the observer actually reads is a top-level port, the bundle includes `attached.sv`. Compile the **original sources**, `monitor.sv` (or `guard.sv`) and `attached.sv` together with `ww_attached` as top. The wrapper passes the declared parameter values through and retains the original hierarchy. This can preserve memory inference and implementation choices that change in a flattened netlist.

```sh
./ww init bus
./ww build bus/project.json --delay 1 -o build/bus
iverilog -g2012 -s ww_attached -o build/bus.vvp \
  bus/mailbox.sv build/bus/monitor.sv build/bus/attached.sv
```

[Attachment validation](../src/wirewitness/attachment.py) elaborates that combination again and checks the effective parameter values, port shapes, original bit positions, signed buses, reset polarity, observation order and all connections. This structural check is separate from the SAT check on the flattened DUT and the observer itself. See [the arbiter integration](../integration/arbiter/README.md) for a side-by-side simulation with an independent reference.

## Use the flattened wrapper

If the probe is an internal signal, `instrumented.sv` offers a second integration path. Compile it together with `monitor.sv` or `guard.sv` and select `ww_instrumented` as top. It contains the elaborated DUT under the name `ww_exposed`. Parameters are already applied. Its wrapper retains the DUT's ports and adds `ww_valid`, `ww_alarm` and `ww_sticky` for an exact monitor, or the four prefixed guard outputs. It adds `ww_clear` when the project has no reset.

The flattened design is useful for experiments. Review it before deployment. Original hierarchy, technology-specific attributes, memory inference and constraints can change. Recheck resource use, timing and resets in the target flow. Prefer the standalone monitor if preserving the original implementation structure is important.

## Check that the DUT stays intact

By default, `ww build`, `ww guard` and their replay paths [read the exported SystemVerilog back into Yosys](../src/wirewitness/validation.py). This check works across all three entry models. It asks whether adding instrumentation can change a DUT output or give the observer a different probe value.

1. Check the wrapper's port shapes, DUT connections, observer clock, clear polarity, probe order and output connections.
2. Follow logic backwards from every DUT output and probe, crossing registers until all dependencies are included. Match the live register bits one to one by shared net aliases. Compare clock edges, asynchronous reset assignments and known power-up bits. Unmatched state stops validation.
3. Cut the registers on both sides. Supply the same arbitrary Boolean inputs and current state. Ask Yosys SAT to find **any** difference in a DUT output, tap bit or next-state bit. The check applies no project assumptions and no reachability restrictions.

For a successful run, `report.json` contains `eda.dut_preservation` with the counts of live state bits, original DUT output bits and tap bus bits. The tap width includes the dummy bit for a constant observer. Registers with no path to an output or tap need no state match.

Equal starting state and equal inputs therefore preserve the matching state and outputs one edge at a time in the checked model. This relies on Yosys, the alias mapping and construction of the comparison. It starts at the imported netlist. Errors in lowering the original RTL or mistakes in the requested probe map can still affect both sides. It also leaves the observation window and reset assumptions of the **detector** unchanged. The separate check below evaluates the detector itself.

## Check the observer on every probe word

What if a guard accidentally reports a physically impossible capture as clear? A test that only feeds the guard legal DUT traces cannot expose that bug.

A second Yosys SAT comparison drives the exported observer with **free probe bits at every sample**. It checks validity and the alarm or all four guard outputs at the decision edge. The reference reads the serialized predicate in `experiment.json` or the two original class predicates in `guard.json`, before hardware synthesis combines them. It derives the expected pin order from the predicate inputs and builds one scalar register per retained age, independently of the packed shift registers in the exported RTL.

The [regression test](../tests/test_rtl_preservation.py) illustrates the distinction. It excludes just one ten-bit word, all zeros, and deliberately disables the guard's `inconsistent` output. The legal-run check and the fixed simulation vectors both pass. The free-probe check rejects the faulty guard. Reproduce the fault injection and other wiring tests from the checkout root.

```sh
python3 -B -m unittest discover -s tests -p test_rtl_preservation.py -v
```

`eda.observer_equivalence` records the number of physical probe bits, the number of samples and their product. For the delayed mailbox it checks a 22-bit word, including readings the DUT could never produce. For an exact monitor, only legal words carry the event guarantee. The additional check establishes agreement with the chosen implementation on the remaining words. These are external SAT results. Rattle checks the underlying Boolean questions separately.

## Inspect the checks

Run the generated tests directly on a local build you trust. For evidence received from someone else, use `ww verify` with your own trusted project. It regenerates the hardware before running tools.

```sh
cd build/trigger
iverilog -g2012 -s ww_replay -o ../trigger.vvp monitor.sv replay_tb.sv
vvp ../trigger.vvp
iverilog -g2012 -s ww_instrumented -t null monitor.sv instrumented.sv
yosys -s check.ys
```

The testbench should print `WIREWITNESS MONITOR PASS`. Every SAT job should report success. The report's `eda.yosys_sat_checks` counts the jobs in `check.ys`. Use the full CLI replay to regenerate both additional comparisons above. `--no-eda` skips the independent hardware checks.

| Evidence | Scope |
| --- | --- |
| `replay_tb.sv` | Icarus checks the observer on concrete inputs, including the recorded witnesses. |
| `source_tb.sv` | Reset projects replay witnesses against original source. An exact monitor also compares the integrated DUT outputs and alarm on those samples. Arbitrary-entry projects lack a source reset sequence for the chosen initial state. |
| `check.sv`, `miter.json`, `check.ys` | Yosys SAT compares the observer against a separately emitted property on the lowered model over the specified window. Additional checks cover validity timing, quiet outputs, and the exact monitor's sticky update. A guard's SAT check covers forward implications and flag consistency. Native obligations also check the inverse witnesses. |
| `--synth`, `--route` | Standalone iCE40 mapping and optional nextpnr estimates on an HX8K-CT256 with unconstrained pins, seed 1 and a 48 MHz target. Timing failures are allowed for measurement. |

The [native proof boundary](verification.md) covers Boolean and price questions. HDL generation, external equivalence checks, simulation and routing each require their own trust assumptions. A successful run does not establish board timing, reset synchronization or operation on physical hardware.
