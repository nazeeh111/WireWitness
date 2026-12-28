# Widening and narrowing need different tests

[The one-minute lab](https://nazeeh111.github.io/WireWitness/drive.html) · [Protocol](PROTOCOL.md) · [Frozen results](frozen.json) · [Updated results](measured.json) · [Routing measurements](routes.json)

The question is whether a trigger correctly detects **accepting input while output is stalled**. Use the same four connector pins in each configuration. In the 8→64 converter, even continuous sticky observation leaves some errors invisible. In the 64→8 converter, two sticky readings suffice to test an arbitrary Boolean trigger. It takes 32 clocks to reach both samples.

### Why direction matters

Write the input valid, input ready, output valid and output ready bits from left to right. The alarm fires only at `1110`. At `1010` the input is blocked. A faulty alarm might still fire there.

In the widener, reaching a full input slot requires an earlier acceptance during an output stall. That earlier alarm already set sticky. In the narrower converter the input can be blocked while a single wide transfer is being drained. A fault at the blocked word can surface while sticky is still low. The difference is in the **order** of reachable words. Both converters have the same 12 words.

| Widths | Family | Raw reads at edges | Sticky reads at edges | Total reads | Clocks | Native transcript, bytes |
| --- | --- | --- | --- | ---: | ---: | ---: |
| 8→8 | Cube | — | 5 | 1 | 5 | 19,093 |
| 8→8 | Boolean | — | 5 | 1 | 5 | 17,085 |
| 8→16 | Cube | 7 | 5, 6 | 3 | 7 | 165,539 |
| 8→16 | Boolean | 10, 11, 12, 14 | 8, 9 | 6 | 14 | 200,204 |
| 16→8 | Cube | — | 8, 9 | 2 | 9 | 115,028 |
| 16→8 | Boolean | — | 13, 14 | 2 | 14 | 133,976 |
| 8→64 | Cube | 7 | 5, 6 | 3 | 7 | 371,389 |
| 8→64 | Boolean | 10, 11, 12, 14 | 8, 9 | 6 | 14 | 445,437 |
| 64→8 | Cube | — | 20, 21 | 2 | 21 | 599,562 |
| 64→8 | Boolean | — | 31, 32 | 2 | 32 | 730,536 |

Each drive starts with reset at edge 1. Raw samples precede the active edge and sticky samples follow it. Clocks include all resets. In each row three independent bounds meet the constructed costs. They bound direct readings, clocks at that direct budget, and total readings across drives of any length. The [proof notes](../../docs/trial-proof.md) explain the model, checks and trusted steps. No search over connector choices or implementation area is implied.

A cube is an AND of signed pins or a constant. On the unequal widths there are 55 distinct cubes and 4,096 Boolean tables. Omitting the final raw reading from the 8→64 cube test admits one wrong cube. Even with all three readings, **64 Boolean tables pass**, including the reference. On 64→8, removing the sticky reading at edge 31 admits 4,094 wrong Boolean tables. Removing the reading at 32 admits only one.

The bypass ties the two valid positions together and the two ready positions together. The event is impossible there. Four words remain and a single final low reading rules out all 15 wrong tables. Keeping even the unused connector positions is essential to ask this question.

## How the holdout failed

[The dated protocol commit](https://github.com/nazeeh111/WireWitness/commit/1aa4f04df5ede0513f479b0b4514bfe6ae966b45) fixes the module, property, parameters and checks. The module comes from a familiar repository and the transfer is to a new module. The [vendor file](axis_adapter.v) matches [Alex Forencich's upstream source](https://github.com/alexforencich/verilog-axis/blob/48ff7a7e2ef782cf778d47910cf85835c64b1bce/rtl/axis_adapter.v), with its MIT license intact.

**The frozen compiler failed on all ten rows.** [That run](https://github.com/nazeeh111/WireWitness/actions/runs/52145654749) stopped at the parameter diagnostics under Yosys `-noopt`. Only the frozen result measures first-contact success. We used the failures to improve three parts of the compiler and [ran the same matrix again](https://github.com/nazeeh111/WireWitness/actions/runs/52162193064).

1. [Parameter diagnostics](../../src/wirewitness/parameters.py) support a narrow standalone `initial begin` idiom. Both the original elaboration and an explicit constant check must succeed. Active, unknown or dynamic guards can stop import. Only the validated diagnostic body is blanked. Keeping the enclosing item intact prevents a conditional generate from capturing the next statement. Hardware lowering still uses `-noopt`.
2. `--keep-pins` preserves four distinct physical positions, even under bypass. It disallows a purchase menu. The frozen CLI had no such option and was run without it.
3. [Dormant registers](../../src/wirewitness/trial_reset.py) may retain payload across reset. A validity flag can make the stale bits irrelevant. The compiler must establish that normalizing those bits preserves legality, observations, event and future behavior. This reduction applies only to the reasoning model.

| Widths | Lowered register bits | Live bits | Reachable representatives | Distinct moves |
| --- | ---: | ---: | ---: | ---: |
| 8→8 | 3 | 3 | 4 | 11 |
| 8→16 | 183 | 7 | 14 | 46 |
| 16→8 | 68 | 6 | 11 | 34 |
| 8→64 | 293 | 9 | 20 | 82 |
| 64→8 | 122 | 12 | 29 | 94 |

These counts describe the analysis before FPGA technology mapping. The [wrapper](adapter.sv) adds three source bookkeeping bits to each design. It keeps all bytes, disables optional metadata and allows final beats. Reset is synchronous. Keep valid low on the first ordinary edge and hold valid and last through an input stall. Search fixes payload to zero. These tests address the handshake predicate and a subset of the protocol.

## Independent controls

The [hardware bench](sim.sv) instantiates unmodified vendor RTL beside the flattened installation. [Its driver](verify.py) imports no WireWitness modules.

- Two Yosys SAT checks establish a candidate pin-domain invariant after reset and through one more step. Width conversion requires input ready or output valid. Bypass requires the two valid bits and the two ready bits to agree in pairs. Directed Icarus prefixes attain every word in those domains. The checks use the original design with initialization attributes removed for SAT.
- Icarus supplies the test words, alarm samples and sticky levels. Independent enumeration tries each Boolean table on that domain and each assignment of positive, negative or absent literals. Exactly one member of the requested family passes. Deleting each reading admits the advertised alternative. The counts in `wrong_if_omitted` include all newly passing members of that family.
- Each configuration also gets 8,192 cycles of varying payload, stalls, final flags and periodic reset. Xorshift32 starts at `c95ed218`, advances three times per clock and resets the **design** every 509 clocks. Payload, last and valid hold through stalls. Both families see the same stream. Ordinary stream data and control, connector taps, source bookkeeping, validity, alarm and latch are compared at their designated phases. A negative control inverts bit zero on accepted outputs at the comparator and must fail.

These are external checks. A finite simulation does not establish unrestricted preservation of arbitrary source RTL. The internal circuit evidence starts at the lowered two-state representation. The [proof boundary](../../docs/trial-proof.md) includes the front end, hardware export and sampling interface.

### Count readings without the compiler

[The independent oracle](oracle.py) transcribes the converter's handshake logic and the source rules by hand. It checks the three input hashes and derives its results **before** reading any compiler output. It imports no compiler code, solver or generated transition table.

A sticky reading after reset depends on which words have occurred. The order matters for reaching that set. It has no further effect on the OR. Starting empty, follow each control edge and add its word to the set. Stop when no new control state and word set pair can be reached. The wideners each have 1,227 nonempty word sets. The 64→8 converter has 1,047.

Enumerate every allowed truth table and record which wrong tables a reading exposes. To minimize direct access, grant **every attainable sticky reading** for free and cover the remaining rivals with alarm readings. To minimize total readings, cover all rivals using both kinds of reading at unit cost. These are exact finite set covers. Every chosen reading can be realized separately, then the experiments concatenated using reset. The two solutions in [oracle.json](oracle.json) need not use the same direct budget. For example, the unrestricted two-reading solution on 64→8 uses a direct read. The compiler reaches two with sticky alone.

For the clock bound, the oracle separately considers rivals differing on just one word. In all ten cases the blind single-word rivals already force the minimum direct cost. With no direct budget left for other words, the remaining single-word rivals must be caught while sticky is low or at the first rise. A breadth-first search through control states, latch levels and already covered words gives a lower bound including resets. The compiled test attains it and [the separate simulator](verify.py) checks **all** rivals. The largest search discovered 39,017 states before stopping.

This reference requires a small word domain. It can enumerate exponentially many prefix sets and truth tables. It also trusts the manual control transcription. The original-RTL checks above provide a separate comparison.

## Is a smaller installed design evidence of a free trigger?

No. [The paired experiment](route.py) maps three versions per design. The baseline includes the source bookkeeping outputs. Joint synthesis compiles the original wrapper and exported monitor together. For the fixed case we map the monitor separately and join it to the baseline primitive graph. The structural check compares primitive types, parameters, port connections and net renamings. Only clock, reset and the four connector bits may be shared. Placement remains free in **all** three versions.

| Converter | Build | LUT4 | Flip-flops | I/O | Logic cells | MHz at seeds 1 / 7 / 29 | Median MHz |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: |
| 8→64 | Baseline | 112 | 91 | 91 | 132 | 162.153 / 172.741 / 164.015 | 164.015 |
| 8→64 | Joint | 108 | 92 | 94 | 129 | 170.271 / 158.907 / 161.603 | 161.603 |
| 8→64 | Fixed graph | 116 | 92 | 94 | 137 | 163.452 / 175.716 / 170.882 | 170.882 |
| 64→8 | Baseline | 134 | 88 | 84 | 157 | 169.319 / 158.957 / 166.168 | 166.168 |
| 64→8 | Joint | 138 | 89 | 87 | 162 | 159.312 / 142.066 / 156.031 | 156.031 |
| 64→8 | Fixed graph | 138 | 89 | 87 | 162 | 190.585 / 181.785 / 166.168 | 181.785 |

The 8→64 joint build has **three fewer logic cells**. Count LUTs used exclusively to compute output data, tracing dependencies through register inputs. That count falls from 80 to 72 in the joint build and stays 80 in the fixed build. With the original mapped circuit held constant, both monitors add **four LUT4s, one flip-flop and three output pins**. Both installations occupy five additional logic cells in that comparison.

These are nextpnr estimates on iCE40 HX8K CT256 with a 48 MHz target, unconstrained I/O and timing failure permitted. All rows use two global buffers and zero RAM blocks. Three seeds expose variability. They do not support a timing advantage claim. No board was measured.

## Reproduce

The first two commands check the saved tables, input digests and independent cost oracle with Python alone. The remaining commands need [the native programs and EDA tools](../../docs/install.md). Use fresh directories. Reproduction of routed counts and timing requires the pinned Linux tools.

```sh
python3 -B integration/width_trial/audit.py
python3 -B integration/width_trial/oracle.py
python3 -B integration/width_trial/measure.py --out build/width
python3 -B integration/width_trial/route.py --study build/width --out build/placement
python3 -B integration/width_trial/audit.py --study build/width --placement build/placement
```

Open `build/width/8x64/cube/report.html` and compare `build/width/64x8/boolean/report.html`. [The study script](measure.py) records compilation wall time including CLI startup, native checks and default EDA validation. It excludes subsequent replay and the independent hardware comparison. The audit validates positive wall times without requiring equality. It checks each producer digest against the corresponding [build](../../docs/install.md#reproducing-the-release-binaries) and compares all remaining result fields, including transcript hashes. It reads the three mapped graphs, checks the input and script digests, recomputes the per-output LUT counts and checks each of 18 separate nextpnr reports. The graph digest covers ports, primitives, parameters and connections, excluding source locations and hierarchical display names. Ten negative controls per converter include a short between components and changes to a bus index. The audit checks consistency with the archived measurements. It cannot authenticate a report supplied by a third party.

To reproduce the original negative result, pass `--frozen /path/to/checkout` to `measure.py` with a new output directory. That checkout must have the exact [frozen revision](https://github.com/nazeeh111/WireWitness/commit/045c1fbfa614b3d3b162c450d1b9161b76a7307c). This option only expects the original diagnostic failures.
