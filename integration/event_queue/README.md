# Did the warning mean an event was lost?

Two peripheral event queues share one receiver. The receiver stalls and then takes a pending event on the very clock when the aggregate full-queue warning rises. Did the warning accompany an uncounted arrival, or did a simultaneous retirement leave the count correct? The distinction matters when deciding whether a software rescan is necessary.

## Scope of the incident

The [CORE-V MCU queue](https://github.com/openhwgroup/core-v-mcu/blob/8a6d6812ee38e3b603311f9ee21ebc7010afb383/rtl/core-v-mcu/soc/soc_event_generator/rtl/soc_event_queue.sv) stores a two-bit count. It asserts an error for an arrival at count three. If it also receives an acknowledgement the count stays put. If it does not get an acknowledgement the count also stays put. An error plus a steady count is insufficient to distinguish the two cases.

The [arbiter](https://github.com/openhwgroup/core-v-mcu/blob/8a6d6812ee38e3b603311f9ee21ebc7010afb383/rtl/core-v-mcu/soc/soc_event_generator/rtl/soc_event_arbiter.sv) serves two queues here. The local [wrapper](dispatch.sv) uses one common receiver. Both queues are enabled, and only the granted queue is acknowledged on a ready cycle. This preserves the request, grant, aggregate error and acknowledgement conventions in [the upstream generator](https://github.com/openhwgroup/core-v-mcu/blob/8a6d6812ee38e3b603311f9ee21ebc7010afb383/rtl/core-v-mcu/soc/soc_event_generator/rtl/soc_event_generator.sv#L143-L195). The wrapper omits the other recipients, masks, bus and interrupt logic. The result concerns anonymous event counts. It cannot establish the identity of an event or incorrect behavior by the original design.

The target is sample 4 of five active cycles. Define a **deficit** as the count after the edge falling below the count before it plus both arriving pulses minus the number of receiver transfers. The [bench](bench.sv) checks this accounting condition directly against `(err0 && !ack0) || (err1 && !ack1)` on each edge. The count registers and the four internal flags are never recorded on the scope.

One active-low reset edge precedes the window. Reset remains inactive afterward. All 15 input bits in the five triples `pulse0 pulse1 ready` are unconstrained in the model. An asserted pulse contributes one arrival on that clock, including consecutive high clocks. The fixed Icarus drive is `110 010 010 000 111`. Never pass this drive as an assumption or include the testbench in the analyzed DUT.

## Recorded channels and controls

The [scope trace](dispatch.vcd) has only the eight scalar wires in `bench.scope`. Sample immediately before each rising edge. Ignore updates on that same timestamp. Skip reset at 5000 ps, then use 15000, 25000, 35000, 45000 and 55000 ps, numbered 0 through 4. Use `--scope bench.scope --skip 1 --reset-net bench.scope.rst_n`.

- The initial view contains `ready`, `valid`, `tag` and `warning`. Tag is the high grant bit. A transfer requires both ready and valid. The four-bit words in that order are 0, 4, 4, 4 and 13 in decimal.
- The secondary recording contains `pulse0` and `pulse1` at those same five times. Each additional cell costs one. Offer all ten choices, in time order and lane 0 before lane 1 at every time. There are no internal probes or new runs. Consult an answer only after choosing a question.
- For full-capture explanations use all six data channels. Explicit `--probe NET=bench.scope.NET` flags replace the observed mapping. With those flags include the four front-panel signals too. Clock and reset are always trusted. Losing one row removes data at that time while retaining the clock position. Losing a wire removes every retained cell on that pin. Losing a cell removes just that reading.

## Run the independent check

From this directory use the pinned OSS CAD Suite and Python 3.10+.

```sh
shasum -a 256 -c SHA256SUMS
python3 -B fixture.py
python3 -B baseline.py
```

The bench simulates the original RTL at all 32,768 binary five-cycle drives from reset. Each output line contains the packed input, the four panel bits at all five clocks and five deficit bits, oldest sample first and all fields in hexadecimal. The baseline reads the VCD independently and filters Icarus trajectories. It reports both outcome counts and a drive for each surviving outcome. No query to WireWitness supplies the baseline.

Compare three practical ways to inspect the same recording.

1. With only the panel, inspect the warning and the transfer strobes. Retain both feasible outcomes if the simulation allows them.
2. Follow the unserved lane. There is no earlier transfer, the terminal transfer is on lane 0, and there is no earlier warning. Count all five lane 1 arrivals. The fourth indicates a deficit on that lane. This hand check uses a fixed five-cell request for all runs matching this panel.
3. Rule out the other cause first. Inspect lane 0 at samples 1 and 2. If both slots are quiet, at most two arrivals reached lane 0 in the four prior cycles. Its count cannot be three. The warning has to come from the unserved lane. This shortcut is conditional on the readings. The baseline also reports the full ten-cell replay.

The two-question shortcut was selected using knowledge of the test stimulus. Treat it as an expert incident-specific deduction. Compare it with the number of readings used on this particular path. Compare the fixed five-cell request with the guaranteed cost over every compatible path. Distinguish either access cost from the minimum explanation, where every retained cell including panel cells is charged.

## First response and compatibility

WireWitness 0.14.0 is [60a695c](https://github.com/nazeeh111/WireWitness/tree/v0.14.0). Its first import of [project.json](project.json) stopped at `Unsupported cell $pow at input1.sv:68.15-68.27`. Replacing just the last level's three powers of two by 1 and setting the default parameter to 2 then failed on `input1.sv:70: Warning: Range [-1:-1] select out of bounds`. That index is in a discarded arm of the loop. No verdict followed either response.

The supplied [adapted.json](adapted.json) selects a [two-input specialization](soc_event_arbiter_2.sv). The two assignments in the final prefix level spell out the two possible values of the loop index and use the wrapped neighboring lane. `fixture.py` reconstructs the changes from the exact upstream bytes. It checks the panel and deficit histories for every five-cycle input sequence on both versions. The comparison is bounded. The original queue and both upstream files remain unmodified. Keep the failed import and label the specialized run separately even if a future importer accepts both.

## Frozen comparison

Attempt the unmodified import first. Record the exact producer version, flags, outcome or exception, solver and native time limits and every skipped check before trying the specialization. Try diagnosis on the panel and record both traces if ambiguous. Request the cheapest fixed set and an adaptive policy on the ten offered cells. Follow the policy with VCD answers, and compare each prefix with the surviving Icarus histories. Replay the answer with project binding and both native programs. An inconclusive resource limit leaves the question open.

With all six channels mapped, compare ordinary deletion with a minimum explanation and a smallest explanation under each single-loss policy. For any returned set, test its surviving projections against the independent Icarus paths. If even the full menu fails under one loss, exhibit the actual competing path and lost cell, row or pin. Use fresh output directories for every attempt. This is an internal held-out case. The fixture builder knew the stimulus and checked its bench and import before freezing it. No WireWitness optimizer, classifier, policy, or native verdict was run during case selection.
