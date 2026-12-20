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

- Assert the active-high `clear` input across at least one rising edge before use. Tie it to the DUT's reset with the correct polarity. If no reset is declared, drive it separately. The observer's reset is synchronous even when the DUT uses asynchronous reset. A pulse between clock edges can reset the DUT without clearing the observer. Re-arm both before relying on a new window.
- For history **H** and delay **D**, the first valid decision is at sample **H + D**. With `start: "any"`, every subsequent full window is valid until clear. With `start: "reset"`, only that first full window is valid. Rearm with another reset edge. The DUT must match the project's [reset and environment assumptions](projects.md).
- `alarm` is low while invalid. It can remain high across consecutive failing windows. `sticky` captures a high alarm **on the edge** and holds it until the next clearing edge. A pre-edge capture therefore sees the remembered alarm one sample later.
- A [guard](guards.md) replaces `alarm` and `sticky` with four classification signals. It shares the same pin order and timing conventions. Use `guard.sv` and instantiate `ww_guard` for that build.

## Use the flattened wrapper

If the probe is an internal signal, `instrumented.sv` offers a second integration path. Compile it together with `monitor.sv` or `guard.sv` and select `ww_instrumented` as top. It contains the elaborated DUT under the name `ww_exposed`. Parameters are already applied. Its wrapper retains the DUT's ports and adds `ww_valid`, `ww_alarm` and `ww_sticky` for an exact monitor, or the four prefixed guard outputs. It adds `ww_clear` when the project has no reset.

The flattened design is useful for experiments. Review it before deployment. Original hierarchy, technology-specific attributes, memory inference and constraints can change. Recheck resource use, timing and resets in the target flow. Prefer the standalone monitor if preserving the original implementation structure is important.

## Inspect the checks

Run the generated tests directly on a local build you trust. For evidence received from someone else, use `ww verify` with your own trusted project. It regenerates the hardware before running tools.

```sh
cd build/trigger
iverilog -g2012 -s ww_replay -o ../trigger.vvp monitor.sv replay_tb.sv
vvp ../trigger.vvp
iverilog -g2012 -s ww_instrumented -t null monitor.sv instrumented.sv
yosys -s check.ys
```

The testbench should print `WIREWITNESS MONITOR PASS`. Every SAT job should report success. These commands cover different checks.

| Evidence | Scope |
| --- | --- |
| `replay_tb.sv` | Icarus checks the observer on concrete inputs, including the recorded witnesses. |
| `source_tb.sv` | Reset projects replay witnesses against original source. An exact monitor also compares the integrated DUT outputs and alarm on those samples. Arbitrary-entry projects lack a source reset sequence for the chosen initial state. |
| `check.sv`, `miter.json`, `check.ys` | Yosys SAT compares the observer against a separately emitted property on the lowered model over the specified window. Additional checks cover validity timing, quiet outputs, and the exact monitor's sticky update. A guard's SAT check covers forward implications and flag consistency. Native obligations also check the inverse witnesses. |
| `--synth`, `--route` | Standalone iCE40 mapping and optional nextpnr estimates on an HX8K-CT256 with unconstrained pins, seed 1 and a 48 MHz target. Timing failures are allowed for measurement. |

The [native proof boundary](verification.md) covers Boolean and price questions. HDL generation, external equivalence checks, simulation and routing each require their own trust assumptions. A successful run does not establish board timing, reset synchronization or operation on physical hardware.
