# Why the one-bit skid signal needs a third input

After a reset edge, **raw S and V suffice, but every exact one-bit sender must also read T**. This is a statement about deterministic combinational circuits. The receiver sees upstream and downstream ready, packed as RD. The sender sees input valid, output valid and temporary valid, packed as SVT.

The [AnTT proof](../../theory/axis/Lib.antt) starts with arbitrary control bits and inputs on a synchronous reset. It proves by induction that RVT can only be 000, 100, 110 or 011. Prefixes of SD = 00, 10, 10 reach all four, including the initial sample. Every current SD pair is allowed. The 16 [saved rows](../../docs/evidence/channel/axis/bundle/channel.json) therefore cover every finite prefix and each row has a concrete prefix.

Here are five comparisons between reachable samples. Each comparison holds RD fixed and changes the required answer.

| RD | SVT with neither event | SVT with an event | Event |
| --- | --- | --- | --- |
| 10 | 000, 010, 100 | 110 | Insertion |
| 01 | 000 | 011, 111 | Refill |

The receiver must get different messages on opposite sides of each comparison. This excludes a constant message. Comparing 010 and 100 separately with 110 forces every raw subset to include S and V. The [raw decoder](../../docs/evidence/channel/axis/bundle/raw.sv) attains that bound.

With only two messages, 000, 010 and 100 must share one value, and 110, 011 and 111 must share the other. Now 010 and 011 force dependence on T, even though their RD values cannot coincide. The [generated circuit](../../docs/evidence/channel/axis/bundle/channel.sv) is unique up to swapping the message labels on reachable inputs. All eight receiver cells are forced. The absent sender words 001 and 101 remain free.

## Replay

After [running the integration tests](README.md) with the default upstream cache, run this from the repository root with Icarus Verilog, AnTT and antt-core available.

```sh
python3 -B tools/check_axis.py --source build/axis-control.antt --out build/axis-control.json
```

The [bench](control_tb.sv) samples 32 active and 32 reset transitions of the pinned RTL. It also tests the sender, receiver, combined circuit and raw decoder over their full Boolean inputs. Both AnTT kernels check the equations against those finite tables. The proof trusts simulation, signal selection, the three-bit control abstraction and the [quotation](../../tools/check_axis.py). It covers the two events before an active rising edge. Payload behavior, unknown logic values and physical timing are outside this result.
