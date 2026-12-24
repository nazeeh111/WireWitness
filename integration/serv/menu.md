# Is a second trace channel worth buying?

**For this SERV event, a second channel buys no reduction in data memory.** One channel gets an exact four-clock alarm in five data bits. With a four-bit limit, buy all three channels. This follow-up to the [registered study](README.md) enumerates every purchase for [Stray](stray.json), including those above the original one-channel budget.

The two address bit-2 taps are free. Each optional bit costs one. **C** is request cycle (`o_wb_ibus_cyc`), **A** is memory acknowledgement (`i_wb_ibus_ack`) and **H** is halfword offset (`i_ibus_adr[1]`). The alarm reports whether an acknowledged halfword advanced the phase while the cycle was low, exactly four clocks earlier.

| Purchase | Price | Earliest delay | Minimum data states at 4 | Data bits | Mapped FF / LUT4 | Native questions |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| none | 0 | hidden | — | — | — | 22 |
| **C** | **1** | **1** | **24** | **5** | **9 / 30** | 40 |
| A | 1 | hidden | — | — | — | 26 |
| CA | 2 | 1 | 24 | 5 | 9 / 30 | 48 |
| H | 1 | hidden | — | — | — | 26 |
| CH | 2 | 1 | 24 | 5 | 9 / 30 | 48 |
| AH | 2 | hidden | — | — | — | 30 |
| **CAH** | **3** | **0** | **16** | **4** | **8 / 11** | 57 |

Sample binary inputs before every rising edge, including idle cycles, after a sampled active-high reset. No assumption forbids stray acknowledgements. Reset cancels pending alarms. The first valid answer is on active sample 4, counting from zero. A hidden row has two executions with identical offered observations and opposite target answers. A repeatable loop extends their ambiguity indefinitely.

## Why the second channel cannot help

Write `q` for the XOR of the free taps. Adding four flips address bit 2, so `q` is the current phase. From the [original RTL](serv_aligner.v), the next phase is `q XOR (A AND H)`. The event is `!C AND (q XOR next_q)`. Without C, vary only the request cycle at an acknowledged halfword. The phase and both address readings stay identical forever.

With C and at most one qualifier, hold one qualifier high and vary an unseen one. For CA fix A, and for C or CH fix H. This still allows either next phase. At the cut between prefix and continuation, three pending answers are known. The fourth answer as a function of the next phase is zero, the phase, or its complement. That gives **8 × 3 = 24** distinguishable histories.

To realize any such history, start with one active-cycle sample. Set its phase advance to the parity of the three chosen answers XOR the phase wanted at the fourth target. Use three idle cycles with those three advances. On the fourth target, C high forces zero. C low with phase zero or one gives the other two functions. The unseen qualifier on that last edge can leave either phase without changing the observed prefix. For either choice, stop advancing and keep all other readings fixed for four samples. Every pair of history labels requires different replies on at least one of these common continuations. The setup sample leaves sticky clear. A reporter can store the three known bits and one of the three functions, resolving the function at the next reading.

With CAH the event is available immediately. All 16 four-answer strings can precede the same continuation. Use an active setup sample with advance equal to their parity, then four idle targets with those advances. Every prefix ends in phase zero. A four-bit queue suffices.

## Check the scope

The compiler connects only the free taps and C for C, CA and CH. All three produce byte-identical monitor and wrapper RTL. CAH connects C, A and H. A lower bound on connected pins alone could miss a better reporter using the other purchased wires.

[The driver](menu.py) fixes each bus as observed, sets the remaining budget to zero and prices the purchase separately. It rediscovers prefix witnesses against **all available wires** and retains the incumbent's invariant and code map. Horizon reconstructs each problem and derives `all_menu` from observation equality. The 24-state rows each use 40 legal paths for 24 observed prefixes and 276 pairwise distinctions. The 16-state row uses 120 pairs. A control changes one legal continuation on omitted wires while preserving its connected readings, event and successor. In CA, CH and CAH the native checker accepts that altered witness on the connected bus and rejects it on the full bus.

The [AnTT feedback theorem](../../theory/sticky/Lib.antt) bounds the data states of a deterministic exact reporter even with access to age and the specified sticky flag. It assumes legal histories and the observation model. Rattle checked 297 translated questions across the eight rows. RTL import, problem construction and price enumeration remain trusted. The state counts exclude the three startup bits and one sticky bit. Standalone iCE40 synthesis includes them and one carry cell per implementation. Area optimality, routing and silicon behavior remain open.

For each feasible purchase, the [independent harness](miter.sv) compared both the source attachment and the flattened installation with the original SERV outputs and a literal event queue. ABC PDR proved both binary comparisons under the harness reset contract. Icarus passed 1,251 edges per wrapper with 383 alarms and one cancelled event. These checks are separate from the Rattle certificates.

## Reproduce

Use the [pinned tools](../../docs/install.md) from the checkout root. The first command reads [recorded results](menu.json) only. The second builds, checks and replays all eight in a new directory. The third inspects one certificate with the standard CLI.

```sh
python3 -B integration/serv/menu.py --bits 4
python3 -B integration/serv/menu.py --out build/serv-menu --compare
./ww horizon build/serv-menu/CA/project.json --replay build/serv-menu/CA/bundle --timeout 480
```

The initial run used the [frozen host](https://github.com/nazeeh111/WireWitness/tree/ab0344da63268fcd820666e574e4b0f2ee6b0117), compatible v0.3.0 Rattle executable and OSS CAD Suite 20261025. The [second host](https://github.com/nazeeh111/WireWitness/tree/26c6a06a86a0489e3eac7c396f7e97947bfeffd2) reproduced the same receipts. [Linux replay](https://github.com/nazeeh111/WireWitness/actions/runs/51626456703) then reproduced the eight records with the prefix-capable checker. Comparison excludes only the checker executable digest. Each folder includes a portable project and a replay bundle. See `AH/bundle/pair-1.vcd` for a hidden case and `CAH/bundle/monitor.sv` for the four-bit reporter. A failed search or timeout stops the run without a frontier.
