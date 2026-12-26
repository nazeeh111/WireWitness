# How many probes can I leave out?

[Open the planner](https://nazeeh111.github.io/WireWitness/allocation.html) · [Offline copy](allocation.html) · [Design and captures](../integration/filters/) · [Independent comparison](../benchmarks/allocation/README.md)

Five consecutive highs set the filter’s stored value. The input trace shows `1 ? 1 1 0`. Did the input stay high for four clocks and fall just short of setting that value? The missing sample makes the difference between a near miss and an ordinary two-clock pulse.

1. Start with public pins. At sample 4 the recording admits both `1011` and `1111`. Stepping all the way to sample 15 still leaves both answers possible.
2. Choose **Recover the missing bit with Age 2**. The filter already saved the input. Reading the second stage at sample 3 recovers sample 1. The fall at sample 4 now establishes the event.
3. Set **Data bits** to 1. The compiler needs two additional wires. Under **Why this price?**, inspect which histories a cheaper purchase would have to remember. Selecting a row for inspection leaves the limits alone.

Two simulated recordings share the same input sequence. The recorder lost one reading. The detector itself saw every input. The compiler optimizes a monitor for intact pins. Redundancy in this recording is a separate benefit, with no general promise about erased samples.

For a long shift chain or a requirement to survive missing readings, see [the pipeline compiler](pipeline.md) and [the 128-stage experiment](https://nazeeh111.github.io/WireWitness/deep.html). That mode recognizes copies of one source in the RTL, prices overlapping groups by the distinct ages they expose, and reports the timing assumptions behind each purchase.

## Compile and change the budget

Run these commands from the root of an [installed archive or checkout](install.md). Use fresh output paths for the [filter project](../integration/filters/marginal.json).

```sh
cfg=integration/filters/marginal.json
./ww allocate "$cfg" --history 4 --delay 0 --route --timeout 480 -o build/plans
./ww allocate "$cfg" --replay build/plans --data-bits 2
./ww allocate "$cfg" --replay build/plans --budget 1 --bit-cost 2
```

Open `build/plans/report.html` to compare alternatives, SystemVerilog and witnesses. Replay leaves this report intact. Set **Data bits** to 2 to see its recommendation change. The online example also packages simulation data in `near-miss.zip`. Local allocation works without a recording. Omit `--route` if nextpnr is unavailable.

| Plan | Allowed data states | Binary data bits used | Additional wires | Minimum probe price | Total RTL bits |
| --- | ---: | ---: | --- | ---: | ---: |
| `s1` | 1 | 0 | Ages 1, 2, 3, 4 | 4 | 4 |
| `s2` | 2 | 1 | Ages 1, 3 | 2 | 5 |
| `s3` | 3–4 | 2 | Age 2 | 1 | 6 |
| `s5` | 5 or more | 3 | None | 0 | 7 |

An age counts rising edges since the input was sampled. The free pins are `filter_i`, `enable_i` and `filter_o`. At sample 2 bypass makes the output follow the high input. The history keeps advancing and the stored level stays low. The project asks for a fall after four highs with the filter enabled and its stored value still low. The [study](../integration/filters/marginal-results.json) includes each wire and nine lower-bound witnesses. All four monitors also use three startup bits and one sticky bit.

`--data-states 3` admits three codes. `--data-bits 2` admits four. The default objective is the lowest probe price. `--budget` caps that price alone. With `--bit-cost 2`, each binary data bit adds two units to the score. The last command rules out `s1` and `s2`, then chooses `s3` at 1 + 2 × 2 = 5 over `s5` at 6. Equal scores favor cheaper probes, then fewer states. Changing these limits on replay requires no new search. Changing the timing, menu or individual action prices requires a new allocation.

## Use the hardware and the captured bus

```sh
cfg=integration/filters/marginal.json
iverilog -g2012 -s ww_instrumented -o build/filter \
  build/plans/s3-instrumented.sv build/plans/s3-monitor.sv
./ww scan "$cfg" integration/filters/near-miss-s3.vcd \
  --from-allocation build/plans --plan s3 --tap-bus near_miss.captured \
  --scope near_miss --skip 1 --anchor reset --reset-net near_miss.rst_ni \
  --at 4 -o build/fall
```

Use one matching pair of files. The flattened wrapper contains the design and instantiates `ww_monitor`. When all taps are ports, an additional `*-attached.sv` can wrap the original source. Read the monitor header for the exact bit order. `--plan` selects that order when [scanning a packed bus](scan.md). The scanner reloads the project and checks the signal map. It cannot establish that the board was wired according to that map.

The capture skips one reset edge. Open `build/fall/report.html`. At sample 4, `failure` means the event is true. Substitute `s5` in both the VCD name and plan, and choose another output directory, to recover the ambiguous case. The scan asks about the event at the selected sample even when a hardware alarm arrives later.

## Apply it to another design

Use a [reachable project](projects.md) with a declared reset, current-cycle event, current observations and candidate actions. Set the project's history and delay to zero. The command specifies a separate timing contract. Each selected action costs its full price once and exposes all its signals every cycle. Overlapping actions can expose the same bit. One fixed purchase serves the whole run.

* Sample settled binary values just before the rising edge. A sampled clear starts a new epoch. The design may already be in any reachable state. Give the monitor at least one clear edge before use. The supplied wrappers tie clear to design reset. To rearm independently, drive the standalone monitor’s `clear` input and include every design reset. A reset entirely between samples can invalidate the relation to an asynchronously reset design.
* Number active samples from zero. For `--history H --delay D`, the first valid answer appears at H + D. At every valid sample t, the monitor reports the event at t − D. Clear cancels pending answers. The previous sticky flag records whether a valid alarm has already occurred in this epoch.
* Count data codes separately from elapsed phase and the prescribed sticky flag. A cyclic phase depends only on elapsed time. The lower bounds allow a different deterministic update at each clock, even if the hardware uses only a few phases. A phase that encodes a private input would have to count as data.
* `--synth` and `--route` measure each standalone monitor. The physical cost of adding one to a design depends on placement, logic sharing and which wires must be preserved. The [hardware comparisons](../benchmarks/README.md) report these effects separately.

## Read a limited result

`--json` separates coverage of the curve (`status`) from your query (`decision`). A complete curve gives the cheapest price at every capacity, including any proven infeasible range. A partial curve still certifies its displayed intervals. Below them there can be a gap between a proven lower bound and the smallest implementation found. A tariff across an incomplete curve can return `feasible`. `unknown` leaves the requested capacity open. `over_budget` gives the minimum probe price needed. `hidden` requires a collision even with the entire menu.

The default search tries at most 128 purchases. `--limit` can stop it earlier. The explicit control table allows up to 4,096 moves and 128 distinct menu bits. Independent input bits can be factored out with a checked substitution. The direct decoder allows 512 retained pin samples. The optional SAT search for scheduled tables tries up to eight data codes, eight pins and periods up to eight under additional size limits. Failure to find a table cannot prove a lower bound. If search reaches a limit before finding any implementation or a full-menu collision, it reports the limit. [See how each interval is checked](verification.md#pricing-probes-against-data-memory).
