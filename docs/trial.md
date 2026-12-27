# One pin, five clocks

[Open the live experiment](https://nazeeh111.github.io/WireWitness/trial.html) · [Testbench](../examples/trigger/trial.sv) · [Replay the bytes](../replay/README.md) · [AnTT statements](../theory/mailbox)

A one-slot mailbox should flag a write that arrives while the slot is full and the reader is idle. A sticky bit lets a slow debugger see a short alarm. It also hides **when** the alarm happened. A broken trigger that fires during a valid replacement can look right at the end of a test.

In this example you can check the trigger by reading one output twice. For the specified family of 13,824 programs, **five clocks are necessary and sufficient**. AnTT proves the reference behavior on arbitrary finite sampled histories. It also proves that any member of this family passing the two readings has that behavior.

## Try it

1. The experiment starts with one reading at edge 5. A total of 6,912 programs could produce that high bit. The comparison monitor ignores `take` and sets its output a cycle early.
2. Select **Read after edge 4**. A low level at 4 followed by a high at 5 leaves six programs. All six implement the required behavior. Swap the operands of an AND and even a perfect waveform will leave their written order unknown.
3. Select **Edit inputs**. Turn off `put` at edge 2. This time even all five readings can leave a bad trigger hidden. Ask for the closest complete test. The browser considers all four-command continuations after clear, minimizing changed command positions first.
4. Use **Lab ZIP** to download the original drive, DUT, two monitor sources and transcripts. To check a proposed edit, **Compare a local .sv** matches its bytes against the exact template. The browser never executes the file. Unsupported formatting or logic gives no file verdict.

The graph shows what a correct trigger would report. Selected circles describe readings **assumed to match the reference**. The count includes all files consistent with those readings. Different comparison programs help explain what the sampled test would miss. The viewer works offline and does no proof checking.

## The test

Drive `clear`, `put` and `take` before the rising edge. Read `sticky` after the register update has settled. The mailbox and monitor share a synchronous active-high clear. Initial occupancy, acknowledgement, data and sticky may be arbitrary binary values. No internal state needs to be set by the tester. Write payloads are arbitrary.

| Edge | Action | Clear | Put | Take | Full before | Alarm before | Sticky after | Read |
| ---: | --- | ---: | ---: | ---: | --- | ---: | ---: | --- |
| 1 | Clear | 1 | 0 | 0 | Either | 0 | 0 | |
| 2 | Fill | 0 | 1 | 0 | 0 | 0 | 0 | |
| 3 | Hold | 0 | 0 | 0 | 1 | 0 | 0 | |
| 4 | Replace | 0 | 1 | 1 | 1 | 0 | 0 | **0** |
| 5 | Block | 0 | 1 | 0 | 1 | 1 | 1 | **1** |

The DUT itself uses `rst`. The monitor uses `clear`. Probe bits 0, 1 and 2 carry `full`, `put` and `take`, respectively. The single output observed during the test is distinct from the cost of these input taps. For the one-edge detection problem, `put` and `ack` are free. Buying `full` and `take` costs two in total. The detector does not need `ack`.

Run the [Icarus commands](../examples/trigger/README.md) inside the ZIP. The unchanged reference prints `PASS sticky 01`. Substituting `early.sv` produces `observed 11` and a nonzero exit. In a full checkout the following command only needs Icarus.

```sh
iverilog -g2012 -s trial -o trial.vvp src/wirewitness/examples/mailbox.sv \
  docs/evidence/mailbox/monitor.sv examples/trigger/trial.sv
vvp trial.vvp
```

## Exactly which implementations?

[The grammar](../theory/mailbox/Syntax.antt) fixes the shell of the [693-byte monitor](evidence/mailbox/monitor.sv), including the pin comments and whitespace. It varies these eight positions.

| Position | Choices |
| --- | ---: |
| Enable after clear | 2 |
| First AND, left and right signed operands | 6 × 6 |
| Second AND, left signed operand | 6 |
| Second AND, right operand, a raw probe or the first gate | 4 |
| Gate selected for alarm | 2 |
| Value assigned on clear and value assigned on alarm | 2 × 2 |

A signed operand selects a pin, with or without inversion. When neither clear nor alarm is asserted the register holds. These choices give 13,824 byte strings and 108 distinct one-step behaviors over the 32 combinations of three probe values, clear and old sticky.

**The family assumption matters.** For example, a monitor with a hidden counter could pass once and fail on the next write. The test cannot exclude it. The proof fixes the two-state meaning of the named operations, settled samples, correct connections and a single synchronous register. It does not certify a general SystemVerilog parser, arbitrary edits, X/Z behavior, a board, or the integrity of a real capture. The host and simulator still bind the DUT source to the explicit mailbox equations.

## Why two readings suffice

[`mb-two-readings`](../theory/mailbox/Drive.antt) reasons backward from the rise. Edge 5 had to raise an enabled alarm and its set assignment had to write one. A low after 4 then rules out every earlier alarm and forces clear to write zero. The three negative cases are precisely the one-coordinate neighbors of the sole positive assignment `(full, put, take) = (1, 1, 0)`. A conjunction of signed literals that accepts this point and any second point must accept at least one of those neighbors. [`sv-cube` and `sv-five-step`](../theory/mailbox/Five.antt) formalize the argument.

Two matching readings therefore imply equality of the whole sampled behavior, including `valid`, `alarm` and sticky before and after every edge. [`sv-all-edges`](../theory/mailbox/Clock.antt) explicitly threads the prior sticky through any finite history, from either initial value.

## Why less cannot work

**One sticky reading.** After any prefix, take the target bit and make a wrong program write that bit on both clear and alarm. It agrees on this reading even with known initial state. [`mb-one-insufficient`](../theory/mailbox/Lower.antt) constructs the program and proves it fails the two-reading test. A device computing a transition from two samples has already observed two levels.

**Fewer than five edges.** Five [fault classes](../theory/mailbox/Minimal.antt) require disjoint categories of input. A complete test must encounter clear, a real drop, an empty-slot write, an edge without a write and a simultaneous take and write on a full slot. [`mb-five-necessary`](../theory/mailbox/Lower.antt) injects the five classes into distinct in-range positions of any complete drive, even with every response visible. The five-clock trial meets both lower bounds at once.

These claims concern worst-case conformance with the target in the stated family. They do not establish which physical defect caused a mismatch.

## What was checked

| Evidence | Result |
| --- | --- |
| [Native Rattle program](../replay/README.md) | Confined replay binds all 2,013 bytes of the mailbox transcript to its six questions and their verdicts. The opening number `771` is the format tag. |
| [Two AnTT kernels](https://github.com/nazeeh111/WireWitness/actions/runs/52077703008) | [44 selected statements](evidence/mailbox-stream.json), 461 declarations, native `nat` enabled, no reported axioms. These include [literal transcript acceptance](../theory/mailbox/Verify.antt), [unique minimum purchase](../theory/mailbox/Choice.antt), the exported monitor, equivalent operand order, seven wrong edits and both conformance lower bounds. |
| [Original DUT plus monitor](https://github.com/nazeeh111/WireWitness/actions/runs/52074701928) | Icarus simulated all 4,194,304 one-step assignments, including arbitrary prior register state, clear and all input payloads. The test saw 262,144 alarms and caught a wrong tap and a bad sticky clear. |
| [Family simulation](https://github.com/nazeeh111/WireWitness/actions/runs/52079333491) | [All 13,824 programs](evidence/conformance.json) matched a separate truth-table calculation across 442,368 isolated rows and 276,480 connected edges. The test renames modules to run 256 at once. Connected trials exercise four initial occupancy/sticky combinations and a fixed sequence of payloads. |
| [Independent enumeration](../tests/frames/conformance.py) | 256 complete five-row subsets among 32 isolated rows. Of 341 drives beginning with one clear and up to four commands, none of 1,593 single readings and two of 2,996 pairs are complete. The two successful drives exchange hold and replace. |

The counts of programs producing `00`, `01`, `10` and `11` at the two read positions are 6,906, 6, 6 and 6,906. Only `01` passes. The enumeration counts depend on this exact grammar. They are separate from the general lower-bound arguments within that grammar.

After [installation](install.md) in a fresh Linux checkout, run

```sh
make community JOBS=2
export PATH="$PWD/build/community:$PATH"
make replay-proof
make conformance
python3 tools/check_replay.py --mailbox --emit build/mailbox.antt
```

The last command gives you the exact AnTT input to inspect. [The quotation tool](../tools/mailbox_monitor.py) supplies literal file bytes and separately authored fixed terminals. It never infers operand choices from the monitor. `sv-binding` constructs a spelling of the actual bytes. `sv-unique` proves no other member of the grammar can have that spelling. The [counterexamples](../theory/mailbox/Controls.antt) exhibit alternative files and distinguish them at a stated edge. [Commuting the first AND](../theory/mailbox/Equivalent.antt) proves that a byte change can preserve every trace.

## Research context

[Checking sequences for finite state machines](https://dl.ifip.org/db/conf/pts/testcom2008/SimaoP08.pdf) and [minimizing reset transitions](https://bura.brunel.ac.uk/bitstream/2438/4074/1/Fulltext.pdf) are established testing problems. [Teaching dimension](https://www.sciencedirect.com/science/article/pii/S0022000085710033) studies how a small set of labeled examples can distinguish a target. This example combines a restricted implementation family, legal DUT commands, two sparse observations of a sticky output and a byte-level bridge to a certified instrumentation decision. The result is specific to this trigger. It makes no general optimality claim for FSM testing.
