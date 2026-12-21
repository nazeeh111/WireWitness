# What does a later verdict cost?

[Try the interactive comparison](https://nazeeh111.github.io/WireWitness/horizon.html) or [read the contract](../../docs/horizon.md).

For a capture that starts late, see the [fixed-window follow-up](windows.md). It compares continuous observation with a priced window of earlier and later readings, including four generated OpenTitan monitors and two independent reference algorithms.

This study prices a fixed set of live probe groups for **every** finite detection delay. A monitor sees every clock from a common reset. A price of zero allows existing observations and arbitrary state. A hidden interval means the full menu is insufficient. One clock of delay can make a cheaper tap useful. It can also do nothing.

| Design | Minimum price as the deadline moves | What changes |
| --- | --- | --- |
| Dispatch | 8 now, 5 at 1, 2 at 2, free at 4 | Read the ready pin, then the receipt, then a local toggle, then a published status bit. |
| Dispatch without offers of new probes | Hidden through 3, free at 4 | The status pin alone eventually distinguishes every rejection. |
| [AXI register](../../integration/axis_scan/) | 4 now, 2 at 1 and later | A falling input-ready bit reveals a spill. A downstream stall can hide the beat indefinitely from the output side alone. |
| AXI downstream only | Hidden at every delay | Both executions can keep stalling. |
| [OpenTitan filter](../../integration/filters/) | 4 now, 2 at 1 and later | Bypass can hide a stored-value transition. |
| Filter always enabled | 4 now, free at 1 | This result requires enable high at every active sample. |
| [ZipCPU FIFO](../../integration/stream_fifo/) | 1 at every delay | Recording both request bits lets a stateful observer reconstruct occupancy. A direct window starting at the target can fail. |
| Job engine, 4, 6, 8 and 10 active steps | 1 at every delay | Requests can arrive during a job. A missing allocation decision can leave an exponential family of state sets. |

These 11 profiles include variations of the same designs. They are not 11 unrelated IP blocks. The [protocol](protocol.json) fixes reset, input order, prices, parameters, assumptions and predictions. The [input hashes](sources.txt) identify the unmodified upstream files. Dispatch and the job engine are original test designs. The control models and price predictions were written separately from the compiler. This is an internal differential experiment without external peer review.

## Reproduce

Use a Linux checkout, the [pinned Rattle and EDA tools](../../docs/install.md) and Python 3.11 or later. The default directory must be fresh.

```sh
make horizon-study
```

[The first stage](compare.py) imports no WireWitness code. It implements each design's control recurrence by hand. Icarus reproduces each pre-edge and post-edge observation on the upstream RTL using a reset prefix reaching the requested state. There are 484 such rows. The simulator holds the data plane fixed according to the protocol. The native transition checks use the relevant cone of the imported RTL. These two checks have different trust assumptions.

[The reference search](delay_oracle.py) tries every subset, including ties. It enumerates reachable sets of possible states. At a disputed edge it partitions the next set by event bit, advances both sets under the same observation, and keeps only nonempty pairs. A cycle preserves ambiguity for every delay. Otherwise the last surviving depth gives the exact threshold. This method is complete for the finite projection within its resource limits. It can run out of space even for a small controller.

[The second stage](run.py) asks WireWitness to start from the original RTL. No reference transitions, correct purchases or solver answers are supplied. It compares the minimum delay on all **50** offered subsets and the selected plans against every minimum-price tie. It then builds both hardware modes at each feasible price change, including the inactive compact case that falls back to stateful hardware. Each export goes through Rattle, Icarus, Yosys, separate replay of its saved evidence and standalone iCE40 synthesis. Neither a passed simulation nor a SAT result is treated as an AnTT proof.

## How strong is the comparison?

The [explicit path check](audit.py) enumerates 244,038 short prefixes across the RTL projections. A disagreement falsifies a proposed sufficient delay. A finite sweep cannot show that a general RTL observer works forever. Separately, 8,214 two-state systems cover every relation with up to two transitions per state, binary letters and binary events, all nonempty reset sets and both visibility masks. For these small systems the depth-eight enumeration is complete by the ordered-pair bound in the checker. Both algorithms are compared to all 3,644,192 path prefixes. The [weighted regression tests](../../tests/test_horizon_oracle.py) add overlapping choices, an integral packing gap and terminal paths.

A fresh process handles each profile. For the search comparison both methods get the same projected transitions. Six calls alternate order. The figures are raw process CPU and elapsed nanoseconds, with separate Python allocation peaks measured by `tracemalloc`. This comparison includes each method’s own evidence construction. It excludes RTL import, native checking and hardware generation. It does **not** compare a paid selection problem to checking a single mask. Process and child high-water marks are recorded separately in bytes. A child peak on Linux is the maximum of individual child peaks. Adding those values does not give simultaneous whole-system usage.

The driver records wall times for import, constructing and checking the plan, building each implementation, independent hardware validation, synthesis and replay. Replay timings omit a second invocation of the EDA suite. Selected designs also have a single seed-1 route for an iCE40-HX8K CT256, targeting 48 MHz, pins unconstrained and timing failure allowed. A reported clock is an estimate for the standalone monitor. This comparison does not measure the timing of the whole instrumented system, nor has it exercised a board.

## A result that can go either way

The [initial Linux run](https://github.com/nazeeh111/WireWitness/actions/runs/50690919941) at [7b229ac](https://github.com/nazeeh111/WireWitness/commit/7b229ac849260093608f66c250e935ee4bb22782) produced [these raw results](initial.json). There are 896 native obligations for the 11 independent price certificates, before building hardware. All 32 export attempts succeeded. Several compact attempts instead established that their direct suffix was insufficient, then retained stateful hardware.

| Search only | Reference median CPU | Rank and cut median CPU | Reference Python peak | Rank and cut Python peak |
| --- | ---: | ---: | ---: | ---: |
| Dispatch | 1.417 ms | 2.572 ms | 69,528 B | 346,296 B |
| AXI | 0.121 ms | 0.175 ms | 11,048 B | 21,456 B |
| Job engine, 10 steps | 17.426 ms | 0.409 ms | 3,916,816 B | 99,936 B |

The reference was faster on several small designs. For the job engine it carried 1,024 distinct state sets and 6,144 paired sets on the request-only projection. The product search starts with 11 plant states and at most 121 ordered pairs. The largest apparent gain is on this deliberately adverse **synthetic** case. Every one of these 11 price curves used just one retained pair. The suite alone gives little evidence about difficult minimum-cover instances.

The initial run exposed a one-clock fill counter that cost an extra LUT against the hand AXI decoder. The updated compact template stores the inverse of clear in a single register. This leaves the older window templates unchanged for replay. The original run is retained as a control.

[The 24-state chain](chain/README.md) is an additional post hoc stress test. Long matched suffixes and long repeatable loops exercise a different cost from a large number of possible observation histories. The full run also checks [both AXI observers](../../tests/check_delayed_axis.py) against hand-written monitors and negative controls. Keep the run directory for raw Verilog, Icarus transcripts, AIGs, PDR logs, proof trees, native frames and generated HTML.

## Hardware and long matched runs

The [second Linux run](https://github.com/nazeeh111/WireWitness/actions/runs/50692740988) at [1745bbf](https://github.com/nazeeh111/WireWitness/commit/1745bbf663d484c21b12a56f03e922d661c0dc2e) reproduced all 50 reference results and all 32 exports with the one-clock change. [Raw results](results.json) include both controller implementations, the oracle and the long cases. The next table concerns a **separate ready-only AXI configuration**. Its only free input is `s_axis_tready`. The earlier priced study instead starts with two downstream observations.

| Required behavior at delay 1 | Implementation | LUT4 | FF |
| --- | --- | ---: | ---: |
| Suppress impossible histories | Generated support tracker | 9 | 7 |
| Suppress impossible histories | Hand state machine, default mapping | 9 | 6 |
| Suppress impossible histories | Hand state machine, binary encoding | 10 | 4 |
| Legal streams | Generated direct decoder | 4 | 3 |
| Legal streams | Hand falling-edge detector | 4 | 3 |

Icarus drove 65,536 eight-clock control histories and a final clock to flush the answer. Both generated variants detected all 49,152 spills across 524,288 targets. Original outputs and both wrappers were compared. ABC PDR separately proved the synchronous wrapper properties under arbitrary binary drives, checked the hand falling-edge implementation, and compared the strict observer to [an independent controller](../../tests/ready_reference.sv) on arbitrary ready words, including impossible prefixes. All 11 faulty variants gave counterexamples.

The [arithmetic pair chain](chain/README.md) has 24 states. The finite chain is hidden at D0, needs one more pin at D1 through D275 and is free at D276. The reversing chain stays at price one forever after D0. Its 553-sample witness exceeded an early 512-sample construction guard. A marked run is evaluated on fixed concrete vectors, so it does not require one Boolean split per clock. Bounding real vector, gate and port counts let Rattle replay both full certificates, with 630 and 631 obligations respectively. Each mode had 49,152 independent Icarus drive checks. These deliberate stress cases say little about typical delays.

The separate [AXI-Lite write holdout](../../integration/axil_write/README.md) tests the weakness of single-pair examples. Several simultaneous price constraints are necessary there.
