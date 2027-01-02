# Which word did the instruction bus deliver?

The debugger shows one completed fetch after a long pause. Did it deliver the signature `0x0000006f`? The core is fetching at address 2 and needs pieces of two memory responses. A completion strobe alone does not identify which memory beat supplied the earlier piece. The data bus, internal state and addresses were too expensive to record. The input to this study is a real simulation of the [unmodified SERV aligner](https://github.com/olofk/serv/blob/f200eb2ed7b69ac1c6b8eddd47654522aeee5ce8/rtl/serv_aligner.v) in a new wrapper.

There is one synchronous active-high reset, then four active edges numbered 0 to 3. The question is whether `complete && (word == 32'h0000006f)` just **before edge 3**. Use `--scope bench.scope --skip 1 --reset-net bench.scope.rst`. Keep all four cycles. The VCD has a 1 ps timescale. Reset is sampled at 5000 ps, then active clock samples are 15000, 25000, 35000 and 45000 ps. Updates on the rising timestamp belong to the next sample.

The primary observation is only `complete`. The auxiliary data are three one-bit channels in the very same recording. Offer all twelve pre-edge samples at unit cost, one per question. Use `--available beat=bench.scope.beat --available upper2=bench.scope.upper2 --available low6=bench.scope.low6`. For explicit readings use time-major order with these three in that order at each time. The cost counts individual cells, so two bits of one word cost two. All twelve data bits are unknown to the planner before asking. A policy guaranteed on all histories must work for both possible answers to each question whenever feasible. Label any policy tuned for this specific incident as retrospective.

- `beat` is the memory acknowledgement.
- `upper2` is bit 2 of the high halfword of a memory response, or data bit 18. It selects between `0x0013` and `0x006f`.
- `low6` is bit 6 of the low halfword, or data bit 6. It selects between `0x0000` and `0x0040`.

Use only the specified data alphabet. A continuously requesting test master holds the core address constant and may fetch that same address again after a completion. The memory is a response generator. Its three bits are independent on each cycle, including bubbles. No memory stability assumption applies to repeated addresses. Reset clears the pending-half control. Although the saved data register does not reset, each complete split transfer must have a prior acknowledged piece. The scope does not report the PC, data bus, returned instruction or internal saved halfword.

## Practical checks

Run the RTL sweep and use the panel to filter the outcomes. Baseline one is a protocol-aware engineer's reconstruction. At the one reported completion, inspect the current low halfword selector first. If compatible with the signature, scan backwards for the nearest earlier accepted beat and inspect only its high selector. When exactly one earlier beat is logically forced by the panel and the already inspected answers, infer its position rather than spending a reading to reconfirm it. Ignore data from idle cycles. A second straightforward baseline requests every auxiliary cell. Compare charged cells on the incident and maximum charged cells over all panel-compatible drives separately. Verify that the surviving outcomes agree with the final decision at every leaf. For any alleged insufficiency, exhibit two full drives consistent with the identical measured cells and opposite outcomes.

The testbench's incident drive has chronological triples `001 110 011 100`. These generate the VCD only. Do not constrain any of them in the counterfactual analysis. Every binary drive over the four cycles is legal. The RTL oracle tests all 4096 drives in ascending twelve-bit order. `TRACE` lines give the hexadecimal drive, the four completion bits and the four signature bits, oldest first. The supplied bench checks the response ordering, address and delivered data against a separate scoreboard before logging. Do not use its answers as input to the policy planner.

## Reproduce the fixture

The input pins in `stage.py` cover the unmodified `integration/serv/serv_aligner.v` by Olof Kindgren, copyright 2022, ISC, and its accompanying `integration/serv/LICENSE`. The source Git blob is `27aefa4146b9c9847c0df673e40aac4755eca8fd`. The new wrapper and bench are WireWitness test material. The first compatibility run used WireWitness v0.14.0 (`60a695ca6c9fcf0a0dc7133792cc37ac5f4671a1`), Python 3.13.2 and OSS CAD Suite 2026-10-25 with Icarus 14.0 devel and Yosys 0.70+219. Yosys imported the design and the host sampler agreed on all 16 raw cells of this one testbench execution. This checks the fixture boundary. It gives no classifier verdict or optimality guarantee.

Let `fixture` name the directory containing this document. From the repository root, choose a fresh output directory.

```sh
(cd "$fixture" && shasum -a 256 -c SHA256SUMS)
python3 -B "$fixture/stage.py" . fetch-run
cmp "$fixture/fetch.vcd" fetch-run/fetch.vcd
shasum -a 256 fetch-run/sweep.txt
```

The normalized VCD removes only the date. Two runs matched byte for byte. The expected SHA-256 of the exhaustive `sweep.txt` is `63f36c186f393ea9d9565747a8906e2b7a640c150335bcd90d3e3161bb3253f2`. The alignment output can transition in the same timestamp as the rising edge. Never report a same-timestamp transient as another completed fetch. The claims are about the sampled binary fixture and its specified response alphabet.
