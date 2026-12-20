# When could this window have started?

A scope can trigger thousands of cycles after reset. Checking just the first window can miss the bug. Allowing every register pattern can invent failures the hardware will never reach. For small control blocks, `"start": "reachable"` lets a window begin after **any finite legal prefix following a reset edge**.

## A four-slot scheduler

[The scheduler](../src/wirewitness/examples/phase.sv) starts in slot 0. A high `advance` rotates a one-hot register. A low input holds it. You want to know whether a request arrived in slot 3. A debug bus already exposes slots 0, 1 and 2. Its value `000` means slot 3 if the register is one-hot. It could also mean a zeroed register if you do not know the prior state.

| Entry model | Question | Result with the same probes |
| --- | --- | --- |
| `any` | Can the monitor decide even for arbitrary entry bits? | No. Add the last slot bit at price 1. |
| `reset` | Can it decide for the sample immediately after reset? | Yes, but the answer is always clear. |
| `reachable` | Can it decide for every sample following that reset? | Yes. The four reachable states suffice to infer the missing bit at price 0. |

```sh
./ww init lab-phase --example phase
./ww build lab-phase/project.json --synth -o build/phase
./ww verify lab-phase/project.json build/phase
```

Inspect `build/phase/monitor.sv`. The alarm is `request && !early[0] && !early[1] && !early[2]` during a valid sample. The implementation can ignore the values of the function on illegal patterns. The [example report](evidence/phase/report.json) and [independent arbiter test](../integration/arbiter/README.md) give two different reasons to prefer this domain.

## What certifies the set

The [discovery algorithm](../src/wirewitness/reach.py) enumerates the reset image and then new successor states using incremental SAT. It blocks known **outputs** so many input assignments leading to the same state need only one witness. The evidence stores register order, concrete bit patterns, predecessors and input assignments. The proof has two independent directions.

| Required fact | Certificate | Why it matters |
| --- | --- | --- |
| Every legal entry is listed | One universal reset check and one universal successor check per listed state | Omitting a reachable state could hide a missed event. |
| Every listed state is reachable | One reset or predecessor witness per state. Every predecessor has a strictly earlier row. | Adding an unreachable state could create a false collision or price increase. |

Replay rebuilds all `2n + 1` obligations for `n` listed states and sends the corresponding NAND questions to the native checker. The closure queries compare with every table entry. An independent decision diagram restricts the window. The host checks row order and binds the state bits and all of these queries to the RTL. Waveform witnesses retain the path to their starting state in the report. The prefix can differ between the two runs.

The [recorded phase transcript](evidence/phase/closed.ww) contains twelve Boolean checks and one joint proof of the zero-cost detector. [The independent enumerator](../tools/check_phase.py) checks every possible combination of the four phase bits and the request, including the legal-domain test in the joint question.

The [general AnTT theorem](../theory/src/Lib.antt) `reachable-iff` proves equality from those two premises. `transfer-exact` uses the first inclusion. `transfer-collision` needs the second. [The concrete phase proof](../theory/phase/Lib.antt) instantiates the scheduler transition, event and valid-cycle alarm, proves exactness at all reachable states, exhibits a false ambiguity under arbitrary entry, and proves that removing `request` makes exact detection impossible even after reset. Run `make check-logic` with the pinned proof tools. [The comparison script](../tools/check_phase.py) separately checks the quoted NAND prefixes against [the native transcript](evidence/phase/closed.ww), all 32 hold or advance transitions and the concrete detector. This last comparison is a test. The theorem's inputs do not include a SystemVerilog parser.

## Limits and contract

- The unbounded part is the length of the **preceding prefix**. The event still lies inside a window with finite history and decision delay. The claim does not promise that the design eventually visits a state, that a given state is recurrent, or that every prefix can continue forever.
- One reset edge may leave state dependent on the prior register bits or other inputs. The reset image includes every such outcome. Declaration initializers do not narrow it. Ordinary edges have inactive reset, and the project assumptions apply throughout the prefix and retained window. No monitor guarantee applies after violating that contract.
- For asynchronous resets, enforce the reset contract between samples as well. With a mapped reset, the VCD reader also rejects recorded asynchronous reset pulses or unknown updates between retained edges. It cannot see an omitted pulse. A rolling capture can establish compatibility with **some** legal prefix. It does not by itself prove what happened before recording began.
- The current implementation considers the entire supported register vector, capped at 64 bits and 128 distinct states. A larger table, an unsupported transition cone or an exhausted proof budget produces no verdict. For a large datapath, isolate the relevant control block or use the conservative `any` model and examine its counterexamples.
