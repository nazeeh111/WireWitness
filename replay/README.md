# From stdin to an exact detector

The silent Rattle program checks a complete [771 transcript](../docs/frame.md). Give it the bytes you intend to keep. A successful run commits to every question in the stream, including repeated wires, debits, witnesses, detector gates, split trees and the last delimiter.

Run these commands from the root of the **full Linux archive**. The [2,013-byte mailbox transcript](../docs/evidence/mailbox/closed.ww) is included. Neither command needs an RTL front end or a solver.

```sh
./ww replay docs/evidence/mailbox/closed.ww --json
build/wirewitness-replay < docs/evidence/mailbox/closed.ww
echo "$?"
```

In the **checker-only archive** the executables are at the top level. Use `./wirewitness-replay < /path/to/closed.ww` with your own transcript. To add the CLI, follow the [wheel instructions](https://github.com/nazeeh111/WireWitness/blob/v0.9.0/docs/install.md#wheel-and-standalone-checker).

The CLI prints an input digest and the checker digest. The direct invocation runs the Rattle program by itself. It has no text protocol. Only the following normal process returns have a meaning.

| Status | Meaning |
| --- | --- |
| 0 | Accepted the whole observed input after a successful zero-count read. |
| 1 | Read to the end and rejected the transcript. This gives no conclusion about the hardware. |
| 2 | A read failed. Even a complete valid prefix gives no verdict. |

Use a regular file or a fresh pipe. A timeout, resource failure, signal or unexpected output gives no usable result. The CLI uses exit 2 for errors and 3 for limits. Use `ww verify` or the original command's `--replay` option to reconstruct a project and its questions from RTL.

## What a zero means

[`main`](src/main.rt) has a postcondition on the modeled process history. Under the [upstream assumptions](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/THREAT_MODEL.md), an exit with status zero gives both of these facts.

1. [`Report.ok`](specs/Process.antt) yields `ByteAccepted` of `bytes_in 0 calls`. There exists a decimal reading and a nonempty list of well-shaped questions with all their verdicts. No word or byte may remain.
2. [`Report.named`](specs/Process.antt) applies to **any independently specified well-shaped reading of the same bytes**. It gives all the verdicts for that exact reading. The premises include widths, bounds and wiring conditions for the relevant question kinds. The first fact supplies one such reading.

The proofs close these links in order.

| Stage | Obligation |
| --- | --- |
| [Completed reads](proofs/Channels.antt) | Descriptor 0, a positive buffer size and only the returned prefix of each buffer. A final zero-byte result ends the input. A negative result takes the error path. |
| [Decimal](specs/Decimal.antt) | Each unsigned decimal numeral ends with **one** space or LF, including the last. Leading zeroes are permitted. The executable checks arithmetic overflow. Tabs, CRLF, signs and adjacent separators fail. |
| [Ports](specs/Ports.antt), [accounts](specs/Account.antt) and [detectors](specs/Detector.antt) | Ordered occurrences, including duplicates and empty groups. Each payment and trial uses the same ledger. Source splits and detector operands address their respective spaces. |
| [Circuit](specs/Basis.antt) and [typed claims](specs/Subject.antt) | Exact consumption through each tag. A priced model includes the charged collisions. A joint claim adds a checked coverage tree, a real detector, its price and a lower bound against every exact deterministic classifier of the given observations. |
| [Batch](specs/Batch.antt) | Ordinary Boolean proofs, stand-alone payments, hidden events, model bounds, joint detectors, prefixed detectors and concrete matrices can be mixed. `items-unique` fixes the questions and unread suffix. `stream-sound` transports acceptance to a named interpretation. |

A payment without a model only bounds plans hitting the supplied rows. Matrix results apply to the stated rows. Every circuit result is relative to the two-state NAND graph, legality and probe menu that were encoded. A submitted price can be a lower bound alone. A monitor satisfying the same bound is required to conclude optimality.

## Follow one proof

The [mailbox](../theory/mailbox/Mailbox.antt) names all six questions by hand. The [quotation tool](../tools/check_replay.py) inserts the original bytes as numbers. AnTT checks [the decoding](../theory/mailbox/DecimalCheck.antt), [constructs all six verdicts](../theory/mailbox/Verify.antt) and [proves](../theory/mailbox/Choice.antt) that `full` and `take` are the only exact purchase within cost two. The source model and detector both compute `put && full && !take`. This experiment uses zero history, zero delay and arbitrary entry state.

[Three alterations](../theory/mailbox/Rejections.antt) still have valid syntax. AnTT proves that `ByteAccepted` of each edited stream implies a contradiction. Try them on copies of the file, counting from byte zero.

| Offset | Edit | What breaks |
| --- | --- | --- |
| 1629 | `2` to `1` | The two selected groups cost two. |
| 1850 | `0` to `1` | A clear execution becomes identical to its failing mate. |
| 1902 | `1` to `0` | Detector root `10` becomes `00`. The false constant misses every dropped write. |

[The original run](https://github.com/nazeeh111/WireWitness/actions/runs/52074701928) proved 14 literal statements with both AnTT kernels and exercised the same four inputs in the executable. [The expanded run](https://github.com/nazeeh111/WireWitness/actions/runs/52077703008) retains all 14 and adds 30 statements tying the actual monitor to a [five-clock conformance test](../docs/trial.md). [Independent enumeration](../tests/frames/mailbox.py) found ten exact plans among sixteen and 512 detector errors among 4,096 assignments for the changed root. [Icarus](../tests/frames/mailbox.sv) checked 4,194,304 one-step combinations of DUT state, old sticky, clear, data and control inputs. The testbench seeds registers directly to cover arbitrary entry.

## Reproduce and inspect

Use the [pinned setup](../docs/install.md). Build into fresh paths. `make community` builds both programs. `make replay-checker` builds only the silent one. The [assembler](../tools/replay_sources.py) shares the established [circuit semantics](../kernel/specs/Lib.antt) and checked readers. It excludes search, printing and legacy dispatch. Inspect `build/stream/units`, the exact input to Rattle, and [compare all hashes](../docs/evidence/replay.json). The build uses the pinned community compiler and prechecked dependency theorems.

```sh
export PATH="$PWD/build/community:$PATH"
make replay-test
make replay-proof
make replay-rejections
python3 tools/check_replay.py --mailbox --emit build/inspect-mailbox.antt
```

- [Executable tests](https://github.com/nazeeh111/WireWitness/actions/runs/52071318847) include [598 submissions](../tests/frames/replay.py), 593 distinct inputs, plus [12 packet streams and two read errors](../tests/frames/stream.py). The 19 archived batches contain 848 questions. Three OpenTitan recordings add 33.
- [Both AnTT kernels](https://github.com/nazeeh111/WireWitness/actions/runs/52072658320) checked [51 pure statements](../docs/evidence/replay-logic.json) with native `nat` and no reported axioms. Rattle checks the separate process-specific claims through `theorem` and `verdict`.
- [Proof controls](https://github.com/nazeeh111/WireWitness/actions/runs/52073550691) reprove the unmodified program before testing [26 changed implementations](../tests/frames/changes.py). The [receipt](../docs/evidence/replay-changes.json) requires the intended named proof failure for each change.

## Where trust remains

[The discovery kernel](../kernel/src/main.rt) emits candidates and echoes their replay. The host also requires the confined checker to accept the final bytes when installed. Its sibling executable or `WIREWITNESS_REPLAY` selects it. A legacy standalone kernel provides the previous checks only. A receipt naming a replay checker requires one for reverification. Producer hashes identify the files used and have no authority over the local run.

The process theorem is about the completed modeled calls and a normal return. It cannot ensure progress, syscall completion, memory availability, that the sender delivered the intended file, or that the trusted executable was launched. It assumes Rattle's MIR lowering, contracts, semantics, compiler driver, toolchain caches and Linux/x86 model. The [trust diagram](../docs/verification.md#what-is-trusted) also covers RTL lowering, labeling, integration and hardware. Separate software and EDA checks address those layers.

Verified proof checking has a long history, including [cake_lpr](https://cakeml.org/tacas21.pdf). Here the checked object is a mixed instrumentation transcript. The useful link is from the observed bytes to an explicit observation model, the cost witnesses and the detector on that same model.
