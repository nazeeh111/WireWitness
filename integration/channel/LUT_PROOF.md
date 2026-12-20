# A native check on the memory LUT bounds

[The certificate](requests-lut4.json) stores a split tree and hashes of the saved table, native checker and checked transcript. With the [native checker](../../docs/install.md) available, run from the checkout root.

```sh
PYTHONPATH=src python3 -B integration/channel/lut_proof.py --replay integration/channel/requests-lut4.json
PYTHONPATH=src python3 -B integration/channel/test_lut_proof.py
```

To produce a fresh certificate, replace the replay option and its path with `--out build/requests-lut4.json`. The recorded checker hash identifies the producer. Replay runs the local checker and reports its own hash. [The translator](lut_proof.py) reconstructs one Boolean question from the complete 256-row table. Its 768 event bits are fixed inputs. Eight free bits assign two-bit labels to four response classes. Requiring distinct labels covers all 24 permutations.

A four-input LUT must agree on rows that match on its chosen pins. For each choice the translator proposes opposing row pairs. The circuit checks equality on the chosen pins and inequality of the targets. Missing a pair can weaken an obstruction. It cannot fabricate a clash.

Rattle checks that the table has exactly the proposed response classes, all three events differ as functions and every raw event depends on every input. It rules out both a sender bit computed by one LUT and an ordered pair of receiver events computed by two LUTs, even if the second uses the first.

The gate counts follow separately for acyclic circuits of single-output LUT4s and ordinary wires. Each receiver event depends on both the sender and receiver sides, so none can be a constant, an input wire or a copy of another event. Each code bit must be distinct because all four messages occur. A direct sender input could itself be computed by one LUT and is already excluded. With two sender LUTs, the first would already have to produce a code bit. With three receiver LUTs, the first two would already have to produce events. For raw decoding, two LUTs cover at most seven inputs for a first event. Two more distinct events need their own LUTs. Thus the lower bounds are 3, 4 and 5 respectively. The [generated networks](../../docs/evidence/channel/requests/bundle/report.json) and the hand controls [attain them](MAPPING.md). Run `python3 -B integration/channel/lut_bounds.py --mapped integration/channel/mapped.json` for the independent enumeration of all 24 label assignments. Translation, pin enumeration, this counting argument and the hardware mapping remain outside the native theorem.
