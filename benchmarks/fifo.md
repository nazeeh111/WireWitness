# When another sample costs more

One clock of delay cuts the minimum probe price from **2 to 0** in one FIFO mode and raises it from **2 to 3** in another. Try `python3 benchmarks/queue_reference.py` from the repository root to cross-check the recorded results with Python alone.

[ZipCPU’s synchronous FIFO](https://github.com/ZipCPU/wb2axip/blob/2e8d3bc2d26ddc33d1881022a2a2b9d3f0c16b9b/rtl/sfifo.v) was added after development of the initial ten-contract suite. It is a different module from a repository already represented in that suite. The [test configuration](cases/sfifo.json) uses two entries of one bit each. The size is deliberately small enough to run every input sequence in Icarus. The [source header](https://github.com/ZipCPU/wb2axip/blob/2e8d3bc2d26ddc33d1881022a2a2b9d3f0c16b9b/rtl/sfifo.v#L13-L20) grants this module to the public domain. The [runner](holdout.py) fetches that revision and checks its digest before use.

**Did the FIFO go from one item to two on the third edge after reset?** The compiler sees `i_wr && !i_rd && o_fill[0]` immediately before the edge. The independent [testbench](sfifo_tb.sv) looks at the change in the original design’s occupancy across the edge. The scope already has `i_wr` and `o_full`. A read probe costs one unit plus one per retained earlier sample. The other offers are instantaneous signals. Empty and input data cost one each, and the low fill bit costs two.

| Write on full | Delay | Feasible subsets | Minimum price | Clear | Certain | Ambiguous | Inconsistent |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Off | 0 | 54 / 64 | 2 | 7 | 0 | 3 | 54 |
| Off | 1 | 128 / 128 | **0** | 24 | 6 | 0 | 226 |
| On | 0 | 54 / 64 | 2 | 7 | 0 | 3 | 54 |
| On | 1 | 104 / 128 | **3** | 18 | 4 | 8 | 226 |

The last four columns count **distinct scope words before buying anything**, including every word incompatible with the model. They are not probabilities. A fifth run limits the first row’s menu to empty and input data. No subset of those two options works. The returned pair still agrees with all available readings.

## Why delay can cost more

When writes to a full FIFO are blocked, a rising `o_full` identifies exactly the transition of interest. With `OPT_WRITE_ON_FULL=1`, a simultaneous read masks the full indication. Here is the first pair from the [recorded experiment](results/fifo/experiment.json). Values are sampled before each edge.

| Signal | 0 | 1 | Target 2 | Decision 3 |
| --- | ---: | ---: | ---: | ---: |
| Both runs · `i_wr` | 1 | 0 | 1 | 0 |
| Both runs · `o_full` | 0 | 0 | 0 | 0 |
| Run A · `i_rd` | 0 | 0 | 0 | 1 |
| Run A · occupancy | 0 | 1 | 1 | **2** |
| Run B · `i_rd` | 0 | 1 | 0 | 1 |
| Run B · occupancy | 0 | 1 | 0 | **1** |

One reading of `o_fill[0]` at sample 3 separates this pair. It does not suffice for every input. The exact delayed monitor buys read history through age 2, at price 3. That exceeds the configured budget of two. The result is `over_budget`, and the exported monitor shows what the extra unit buys. With this pricing model, older samples become more expensive and current-only offers move with the decision edge. The experiment does not show that additional evidence by itself makes a decision harder.

## Why no two-unit plan works

The [experiment](results/fifo/experiment.json) contains a second pair with write requests `1110` and the same full readings `0000`. The read strings are `0101` for the hit and `0011` for the clear run. Both hold two items just before the decision edge. Only one *entered* that state on the target edge.

| Pair | Options separating its two runs | Charge |
| --- | --- | ---: |
| First | Read through age 2 or 3, or the current low fill bit | 2 |
| Second | Read through age 1, 2 or 3 | 1 |

An exact plan must cover both rows. No option receives more total charge than its price. The low fill bit receives 2. Read through age 1 receives 1, and through age 2 or 3 receives 3. The sum of the charges bounds every exact plan from below. The checked detector meets that bound with **one extra wire and two retained read samples**.

The [native questions](results/fifo/proof.json) and [closed transcript](results/fifo/closed.ww) are compact extracts from the delayed write-on-full bundle. On a supported Linux host with the checker built, run the following and require exit status zero and a final `CLOSED` line.

```sh
./build/wirewitness-kernel < benchmarks/results/fifo/closed.ww
```

This checks the supplied Boolean and price questions. Rebuild the experiment below to bind those questions to the pinned source and check the emitted SystemVerilog. See [what the checker trusts](../docs/verification.md#what-is-trusted).

To challenge the native checker directly, run `python3 benchmarks/reject.py build/wirewitness-kernel`. The [negative test](reject.py) submits both original questions, then makes the two runs identical or substitutes the event for a free reading. It also raises the price claim to four with unchanged charges. Both originals closed. All five modified cases returned exit status 1. The [raw exit codes and frame digests](results/refusals.json) can be reproduced with `--out build/refusals.json`. A timeout or crash fails this test.

## Independent AnTT checks

The price question embeds a 96-gate NAND network, eight free readings, seven options and both pairs of executions. In the restricted menu, a 37-gate network combines all eight available readings into one word. [Its witness](results/hidden/experiment.json) differs only on the final unobserved read request.

| Transcript | Zero-based questions in AnTT | What was checked | Receipt |
| --- | --- | --- | --- |
| [Delayed, write on full](results/fifo/closed.ww) | 0, 1, 4, 5 | Two feasible runs, a lower bound of three and the Boolean check for detector error | [Four statements](results/fifo/antt.json) |
| [Restricted menu](results/hidden/closed.ww) | 0–3, all questions | Two feasible runs, their collision check and impossibility of any exact classifier of the full available word | [Four statements](results/hidden/antt.json) |

Both the new and proved AnTT kernels accepted these statements with the native `nat` extension. The tools reported no axioms for them. Reproduce with [the pinned AnTT tools](../docs/verification.md#concrete-antt-replay).

```sh
python3 tools/quote.py benchmarks/results/fifo/closed.ww 0 1 4 5 --out build/fifo-price
python3 tools/check_quote.py build/fifo-price \
  --transcript benchmarks/results/fifo/closed.ww --questions 0 1 4 5
python3 tools/quote.py benchmarks/results/hidden/closed.ww 0 1 2 3 --out build/fifo-hidden
python3 tools/check_quote.py build/fifo-hidden \
  --transcript benchmarks/results/hidden/closed.ww
```

The two omitted collision questions in the delayed run each have 305 gates, above the pinned quotation tool's 256-gate limit. The native checker accepted **all six** questions. The lower bound in question 4 evaluates its own two pairs. The source import, mapping of wires to observations, translation of the detector check and emitted HDL remain separate obligations.

## Two cheapest plans, two hardware costs

At zero delay the oracle finds **two** minimum-price plans under either FIFO setting. The [comparison script](ties.py) synthesizes both using the same event, source, collision set and unmodified menu. Each monitor has its own native evidence and must pass all 4,096 input sequences again. Both exposures are mapped into the same flattened FIFO. The script checks that leaving either set of taps unconnected gives the same baseline area.

| Write on full | Extra observations | Total probe wires | Total LUT4 / FF | Placed logic cells | Median MHz |
| --- | --- | ---: | ---: | ---: | ---: |
| Off | Read now and one sample ago | 3 | 22 / 13 | 30 | 206.9 |
| Off | Read and empty now | 4 | **21 / 10** | **26** | 238.7 |
| On | Read now and one sample ago | 3 | 23 / 13 | 31 | 198.5 |
| On | Read and empty now | 4 | **22 / 10** | **27** | 238.3 |

The default selection uses fewer wires. At the same price, exposing the empty flag removes three history flip-flops and one LUT4 in these runs. In both settings it saves four placed logic cells. The two bare designs use 14 and 15 LUT4s respectively, with seven flip-flops each. The figures count the whole design, including the monitor where present.

```sh
python3 benchmarks/ties.py
./ww variants build/ties/write-1.wwproj --replay build/ties/write-1 --timeout 1800
```

The [variants command](../docs/variants.md) certifies both plans and checks a separate exclusion of any other plan at or below their price. The experiment also compares that list to all subsets of the simulation table. The two current readings win on mapped area both in isolation and inside the FIFO.

[Raw results](results/ties.json) include all 18 iCE40-HX8K-CT256 routes with unconstrained pins, a 48 MHz target and seeds 1, 2 and 3. Frequencies are nextpnr estimates. In the first row alone they span 187.3–238.7 MHz. The area comparison orders these generated candidates by LUT4, flip-flop, carry and RAM counts. It does not prove a smallest possible circuit or timing advantage on a board.

## Which archived bit should I retrieve next?

The [hand-written readback fixture](sfifo_head.vcd) describes two writes followed by an idle write interface. The FIFO never reports full. The three `i_wr` readings are `110` and the three `o_full` readings are `000`. The question is different now. Is the head item marked at sample 2? A mark simply means the one-bit payload is high.

Suppose another archive of **this same execution** can provide the read request at sample 1 and the payload at either write. Each retrieval costs one. These prices are for individual archived readings, separate from the installation menu. The objective is the maximum retrieval cost across compatible executions, one of the objectives studied in [cost-sensitive diagnosis trees](https://proceedings.mlr.press/v32/cicalese14.html).

| Write on full | Matching input sequences | Least fixed cost | Least worst-case adaptive cost |
| --- | ---: | ---: | ---: |
| Off | 256 | 1 | 1 |
| On | 384 | 3 | **2** |

With write on full off, `o_full=0` at sample 2 forces a read at sample 1. The second item must be at the head. With the option on, a read at sample 2 can conceal a full queue. Every combination of the three offered bits is possible. Ask for `i_rd@1` first. If it was 0, retrieve `i_data@0`. If it was 1, retrieve `i_data@1`. No fixed pair of readings works for both branches.

```sh
python3 benchmarks/reads.py --out build/fifo-reads
./ww resolve build/fifo-reads/write-1.wwproj benchmarks/sfifo_head.vcd \
  --scope shelf --skip 1 --reset-net shelf.i_reset \
  --read i_rd@1=1 --read i_data@0=1 --read i_data@1=1 \
  --replay build/fifo-reads/write-1 --answers 0 --timeout 1800
```

The replay requests `i_data` at sample 0, immediately before the edge at VCD time 15. Change `--answers 0` to `--answers 1` to follow the other branch.

### Which claim did the proof establish?

The [compiler event](reads.py) computes the **expected** marker from accepted reads and writes and the earlier payloads. On both measured configurations, importing `!o_empty && o_data` directly reached an unknown constant in the selected logic. The [record](results/reads.json) preserves both refusals. No direct proof about the RAM data port was obtained.

The experiment checks that distinction in three ways.

1. Icarus runs 4,096 original RTL input sequences per mode. On every sequence matching the six recorded bits, the actual RAM output agrees with the expected marker. An independent search tries every fixed subset and every branching order on the simulated truth table.
2. With write on full enabled, native replay closes 14 circuit and cost questions. The host checks seven adversary nodes. The projected [44-gate NAND model](results/reads/adversary.json) retains seven independent bits. Twelve of its 128 assignments satisfy the evidence. Restoring the five irrelevant bits gives 384 matching input sequences. The script also checks that the readings and outcomes in the projected table match Icarus.
3. Separately, **both AnTT kernels** checked exactness of this policy on the NAND model, its two-unit upper bound and the impossibility of a cheaper exact policy. The [five-statement receipt](results/reads/antt.json) records both kernels, the native `nat` extension and no reported axioms. This proof concerns the supplied model. Its agreement with the RAM port is an experimental result for this capture.

```sh
python3 tools/check_adaptive.py benchmarks/results/reads/adversary.json
```

## Three ways to check the occupancy answer

1. The [compiler experiment](holdout.py) runs native proof discovery and replay for the four exact results, one impossibility result and four guards. It checks the generated hardware separately with Yosys and Icarus.
2. For each configuration the testbench exhausts all `8^(4+D)` input sequences, including the three free input bits at the reset edge. There are 4,096 sequences at zero delay and 32,768 at delay one. It checks the integrated monitor’s alarm, validity, sticky bit, FIFO controls and valid payload against the original RTL. The RAM output while empty is unspecified. The impossibility run has no monitor. A separate projection of the simulated rows checks every probe subset and every reported collision. Icarus exercises all 640 guard words across the four configurations.
3. The [portable queue model](queue_reference.py) uses integer occupancy and independent control enumeration. Payloads cannot affect occupancy, so it varies only the final offered payload and restores the multiplicity of earlier inputs when counting hits. It checks the published masks, ties, prices and guard classifications without any compiler imports. This is an empirical reference check, separate from proof replay.

```sh
python3 benchmarks/queue_reference.py
python3 benchmarks/holdout.py --route
python3 benchmarks/queue_reference.py build/holdout/results.json
```

In the [raw records](results/holdout.json), bit `j` of a feasible mask selects action `j` in the expanded menu. Guard words concatenate `{o_full, i_wr}` from oldest sample to newest. The outcome mask is 0 for impossible evidence, 1 for clear only, 2 for a certain hit and 3 for both outcomes. The output directory also contains replayable exact and guard bundles. The restricted menu shares its base guard with the first row.

[All measurements](README.md) · [Installation](../docs/install.md) · [Probe pricing](../docs/projects.md#prices-and-storage)
