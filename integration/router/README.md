# Four-lane reply capture

The [testbench](router_tb.sv) checks a reply sent to an occupied lane and records extra channels to demonstrate same-run follow-up questions. See [the example and proof](../../docs/readings.md) for the exact sample order.

To simulate again from the repository root, use a fresh directory. Icarus may change the header date or version. Treat a regenerated VCD as new input when creating evidence.

```sh
mkdir -p build/router-sim
iverilog -g2012 -s router_tb -o build/router-sim/router.vvp \
  src/wirewitness/examples/router.sv integration/router/router_tb.sv
(cd build/router-sim && vvp router.vvp)
./ww diagnose src/wirewitness/examples/router.json build/router-sim/router.vcd \
  --scope router_tb --skip 1 --reset-net router_tb.rst
```

The diagnosis sees `issue` and `reply`. It must report ambiguity. The assertion in the testbench knows the outcome because it sees `lost` directly. This keeps the simulation reference separate from the measurements available to the debugger.
