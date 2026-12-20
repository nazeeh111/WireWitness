# When does an internal X matter?

A synthesis tool can put an X on an unused multiplexer arm. Rejecting the entire fan-in rejects useful, fully specified outputs. Treating the X as a fixed Boolean value could invent an answer. WireWitness uses two pieces of information to distinguish those cases.

Consider the two expressions below.

```verilog
wire maybe = select ? 1'bx : data;
wire observed = !select && maybe;
```

For `select = 1` the AND gate forces `observed` low. For `select = 0` the mux passes `data`. The X can never affect `observed`. Sampling `maybe` directly is unsafe.

## Exactly what the proof says

Each node has a Boolean value `v` and a flag `d`. The value is the result with every X set to zero. A clear flag guarantees that **every** assignment to the unknowns gives that value. A set flag is inconclusive. For example, two uses of the same X cancel under XOR even though the local rule cannot see that they share a source.

[Lib.antt](Lib.antt) proves these rules by induction on an expression. Primary inputs have a fixed valuation. Unknown leaves can use different labels or share the same label. The expression constructors cover literals, input and unknown leaves, inversion, AND, OR, XOR and mux. The other supported Yosys cell types are compositions of these constructors. The named statements appear in the [library receipt](../../docs/evidence/antt.json).

| Statement | Conclusion |
| --- | --- |
| `nominal` | The representative value equals evaluation under the all-zero completion. |
| `rail-sound` | The represented set contains every concrete result. |
| `rail-value` | With a clear flag, that concrete result equals the representative. |
| `independent` | Clearing the flag on every ordinary input makes any two completions agree. |
| `reconvergence` | The converse fails for the XOR of one shared unknown with itself. |

## Connection to hardware

[The importer](../../src/wirewitness/definedness.py) invokes these rules only in `ww encode`, on the ordinary reader's unresolved X paths, with `start` set to `any`. It treats current register bits and primary inputs as arbitrary Booleans and fixes reset inactive if present. It collects a separate condition for every affected bit of the sender, receiver, event operands and assumptions.

The native question asks if a flag can become true. Rattle must exclude it before discovery can use the representative. The exclusion is unconditional over the pin and state bits, even if a project assumption would mask the problem. A failed proof does not give a channel verdict. Replay regenerates the questions and checks the recorded trees. `report.json` lists affected bits in `x_independent` when present.

[The cell checker](../../tools/check_cells.py) compares 52 Boolean combinations against Yosys's `simcells.v` in Icarus. It also evaluates the actual symbolic transfer on 264 combinations of values and flags and tests each against enumerated Boolean completions. It quotes the results as 24 separate [agreement statements](../../docs/evidence/cells/antt.json) in AnTT. The [binary sample rows](../../docs/evidence/cells/rows.txt) are the eight A, B, S assignments followed by the 12 output bits in the checker's `CELLS` order.

```sh
make cell-proof
```

This uses the pinned upstream sources, both AnTT tools, `yosys-config` and Icarus. Inspect `build/cells.antt` for the full generated terms.

## Boundary

See [unknowns during RTL import](../../docs/projects.md#unknowns-during-rtl-import) for a concrete selector that could disappear before checking. These results apply to the lowered Boolean network and the recorded one-cell tables. They trust the RTL front end, selection and ordering of endpoints, graph construction, simplification, translation to NAND questions, simulation, and generation of AnTT tables. They do not establish the source semantics of arbitrary Verilog X or Z, the actual power-up state, or analog behavior. Reachable and first-after-reset channels keep the ordinary reader. Unknown VCD data bits in [diagnosis](../../docs/projects.md) have a different meaning. They stand for missing observations.
