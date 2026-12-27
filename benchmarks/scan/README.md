# How long can one write stay ambiguous?

For a different question, [compare three ways to explain a mismatched trigger](flips.md) on a 900-edge OpenTitan recording.

At sample 8 a write arrives at an eight-entry FIFO. Two read requests are missing from the recording. One full flag can settle the question 200,006 clocks later.

Run from the repository root with [the native checker and EDA tools](../../docs/install.md). Choose a fresh output path each time.

```sh
python3 -B benchmarks/scan/run.py --cases late15 burst mixed --out build/scan-short.json
python3 -B benchmarks/scan/run.py --out build/scan-study.json
```

Add `--host-only` to skip Rattle. Successful results are then marked `unchecked`. The [driver](run.py) keeps measurements and digests, removing temporary waveforms and simulator files.

## Additional comparison after the seven-pin limit

The original [seven-pin holdout](compression.json) exposed a size limit. The current compiler reuses intermediate products across transition rows when building the compressed certificate. The same inputs now count as regression tests. The compiler may fall back to a smaller original graph. Both resource limits stay fixed.

Before testing the change on a fresh trace we specified `blockloss` in [the driver](run.py). Observe 240,000 active edges of the same RTL. Keep or mask each read request, write request and full flag for an entire block of eight clocks. Use independent blocks of thirteen for the four fill pins. The requests themselves still vary on every clock. The clocks share a common origin and block boundaries realign every 104 samples. Focus on index 120,011. We expect the masks to recur more often than in the independent-loss case, but carry less information in some intervals. This is a synthetic recording pattern. Require every CSV row to agree with occupancy arithmetic for a successful native run and retain any budget failure.

On [the first run](https://github.com/nazeeh111/WireWitness/actions/runs/50669880591) the new target failed a benchmark assertion. The first thirteen cases had passed. A check written for the earlier fixtures assumed that any nonzero target needed exactly one reading, the full flag. At 120,011 the only possible pre-edge occupancy was two, so the event was already ruled out. The assertion was wrong. We retained the generator, lengths, focus and limits. [The revised comparison](run.py) computes possible readings independently from queue occupancy. It checks both polarities at every position in the last ambiguous prefix and requires no opposing histories at an immediate verdict. [A separate audit](audit.py) compares it with explicit enumeration on 241 ambiguous targets, including 67 with no decisive reading and 17 with several.

## Three ways to explain the same write

The [testbench](fifo_scan_tb.sv) clocks the [pinned ZipCPU FIFO](../../integration/stream_fifo/sfifo.v) in its [tracking configuration](../../integration/stream_fifo/project.json). It checks fill, full and empty before every active rising edge. The DUT sees binary requests. Only the recording sees X.

All nine opening samples request writes. Reads are low except at samples 6 and 7, where both are high in the simulation and hidden in the recording. Nothing happens after sample 8.

| Hidden reads | Occupancy before sample 8 | Write | Full afterwards |
|---:|---:|---|---:|
| 0 | 8 | Rejected | 1 |
| 1 | 7 | Accepted | 1 |
| 2 | 6 | Accepted | 0 |

The [archived pair](../../docs/evidence/stream_fifo/bundle/collision.vcd) fits the opening samples. The driver checks both histories from reset. Both finish full, so neither survives a final low flag. A third history explains that recording. The write succeeded.

* **Late** — Reveal full only at the end. With 15, 1,000 or 200,015 samples the first conclusive index is respectively 14, 999 or 200,014. The driver requires an identical checked frame across lengths. Timelines and witness paths still grow.
* **Hidden** — Hide the final bit too. Only measuring full at sample 8 decides the event for either value.
* **Burst** — Keep writing with all reads and flags hidden. The first eight writes must succeed. The other 992 remain individually ambiguous.

## When the evidence fits

**Stress** varies requests and masks over 131,072 clocks. It ends with eight reads and the nine writes above. Changing the explanation target from the final clock to sample 0 must leave the timeline byte-identical.

Two opposing histories agree on the complete signal word at 131,069 clocks. Every bit there has a value shared by both outcomes. The scanner skips those clocks, then checks all histories at the three remaining clocks.

That takes 2,220 distinct capture transfers including six read queries. Examining every partially observed clock would need 5,390 distinct reads at 853 words each, plus 936,322 words for forward, reverse and overlap queries. The arithmetic reference computes this 5,533,992-word minimum for the unfiltered method using the current templates, even before testing which readings decide. The transfer budget is 5,000,000 words.

**A shorter trace can exceed the budget.** Two profiles share a 4,096-edge VCD. Adding four masked occupancy bits to the original three pins drove the direct method past both the transfer and word limits in the [baseline](baseline.json). Returning `unknown` loses the chance to explain a much better recording. Independent arithmetic finds 163 ambiguous samples with all seven pins and 859 with just the original three.

The baseline records [this source revision](https://github.com/nazeeh111/WireWitness/tree/d8dc4aa3b08f4bf53c8657c252676f76414b9b03) on a [Linux runner](https://github.com/nazeeh111/WireWitness/actions/runs/50659789969). It is a development commit after the 0.1.1 release. The embedded version still reads 0.1.1. Nine profiles were checked and replayed. All 669,285 rows returned across those runs matched the arithmetic comparison. The same stress recording appears twice with different targets. The old seven-pin profile received no verdict.

The extended study runs the same stimuli with **partially specified proof inputs**. On direct overflow, WireWitness tries covering many requests with a single universal question. For a positive state bit it pins a matching transition. For each negative bit it retains an absent source or a mismatched observation on every incoming transition. Other input bits may range freely. The proposed output mask remains fixed. The host tests membership against the stored question. Rattle has to establish that the output matches on **every completion**. The budget is unchanged.

The driver counts exact calls and their hypothetical encoded sizes separately in the small wide case. It never treats an unbuilt direct certificate as successful. `wide65536` and `wide131072` use longer recordings from the same stimulus family. We tuned the exclusions after seeing the 131,072-edge result. The new `holdout` case keeps the same RTL, with 200,015 edges and separate seeds `stream-scan-holdout` and `stream-fill-holdout` fixed before its first run. Only a transfer-limit result on that profile or on the new correlated-loss experiment can stand as `unknown`. Unexpected timeouts and checker failures fail the study.

## Checked measurements

The [Linux run](https://github.com/nazeeh111/WireWitness/actions/runs/50661532372) used [commit ca72958](https://github.com/nazeeh111/WireWitness/tree/ca729580ff1dc4567cac71577fad400308674591), a development snapshot after v0.1.1. The [raw data](compression.json) include tool versions, source digests, every stage time, per-process peak memory and the capture, timeline and transcript hashes. Of thirteen profiles, twelve completed native generation and replay. Every one of their 869,989 CSV rows agreed with the arithmetic reference. That total includes the identical stress and control timelines, and the same 4,096-edge VCD interpreted with two different pin sets.

| Recording | Clocks | Transfers | Ambiguous | Scan (s) | Native (s) | Replay (s) | Peak host MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `late15` | 15 | 65 | 0 | 0.014 | 0.015 | 0.058 | 25.4 |
| `late1000` | 1,000 | 65 | 0 | 0.028 | 0.017 | 0.081 | 25.6 |
| `late200015` | 200,015 | 65 | 0 | 2.906 | 0.015 | 3.411 | 132.2 |
| `hidden` | 200,015 | 44 | 1 | 2.652 | 0.013 | 3.114 | 131.1 |
| `burst` | 1,000 | 47 | 992 | 0.026 | 0.014 | 0.076 | 25.4 |
| `stress` | 131,072 | 2,220 | 26,323 | 1.870 | 0.250 | 2.910 | 104.2 |
| `wide` | 4,096 | 2,724 | 163 | 0.426 | 0.592 | 1.981 | 62.8 |
| `narrow` | 4,096 | 1,232 | 859 | 0.078 | 0.155 | 0.555 | 34.3 |
| `wide65536` | 65,536 | 5,276 | 2,201 | 3.405 | 1.155 | 6.692 | 113.6 |
| `wide131072` | 131,072 | 5,763 | 4,394 | 6.697 | 1.251 | 10.324 | 142.2 |
| `holdout` | 200,015 | — | — | 7.716 | — | — | 99.6 |

Scan includes parsing, construction of local questions and the selected explanation. Native includes forming and checking the batch. Replay rebuilds the scan, verifies the evidence again and compares the files. It excludes the initial RTL import. Peak host memory ends at CSV export. Report generation and replay have additional costs. These are individual wall-clock measurements on a shared runner, with no claim of a stable speedup.

**What repeated clocks cost.** All three late profiles use exactly the same 172,417-byte closed transcript. The 200,015-edge CSV has 11,012,085 bytes. The opposite histories, waveform and host scan time still grow. In `burst`, the arithmetic reference took 1.97 ms in the [earlier run](baseline.json) and separate propagation from each target took 118.31 ms. The short late profiles show little difference between these methods. Neither reference constructs native proof obligations.

**What extra pins cost.** With all seven pins on 4,096 edges the uncompressed sweep would need 11,883 distinct requests totalling 9,182,014 integer words. This is an uncapped count. The direct method stopped before emitting the certificate. Compression used **2,724** local questions and **2,289,782** words. The arithmetic reference confirmed that 163 samples stayed ambiguous, compared with 859 on the same recording restricted to three pins. The 65 plant obligations are separate.

**Where compression failed.** On the 200,015-edge seven-pin holdout the method returned no verdict. The arithmetic reference found 6,503 ambiguous samples. That count is a reference observation only. The length-matched idle case and the shorter, highly varied captures show why trace length alone is a poor guide to proof cost.

### Reuse products inside each question

The [next Linux run](https://github.com/nazeeh111/WireWitness/actions/runs/50679311731) used [commit 5ccbc94](https://github.com/nazeeh111/WireWitness/tree/5ccbc94c9dce673bb89c1cf285da8ff475bad70a). All **14** profiles completed native replay. The [new data](factored.json) cover 1,310,004 timeline rows, counting the paired runs above. All previously checked CSV files and every direct native transcript retained their exact hashes. The former seven-pin limit is now a regression pass. Of its 200,015 events, 6,503 remained ambiguous, exactly as the arithmetic reference predicted.

| Seven-pin profile | Prior words | Current words | Transfers | Scan s | Native s | Replay s | Host MiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| `wide` | 2,289,782 | 1,421,264 | 2,724 | 0.421 | 0.370 | 1.415 | 50.6 |
| `wide65536` | 4,440,036 | 2,754,786 | 5,276 | 3.441 | 0.749 | 5.582 | 89.3 |
| `wide131072` | 4,850,606 | 3,009,290 | 5,763 | 6.710 | 0.788 | 9.092 | 115.8 |
| `holdout` | limit | 3,217,752 | 6,157 | 10.051 | 0.865 | 12.775 | 142.5 |
| `blockloss` | — | 3,045,856 | 5,844 | 7.188 | 0.784 | 9.941 | 156.6 |

Keeping a pin or losing it for a block of clocks leaves long intervals with missing data. The 240,000-clock `blockloss` trace required fewer questions than `holdout`. It contained 1,418 later decisions and 9,483 unresolved events. Traffic, loss pattern and length all changed. The two traces do not isolate the causal effect of correlated loss.

Each matching row needs a conjunction of tap tests and an active state test. For a subset of those dimensions let `P(S)` count the distinct projected rows. The state is one categorical dimension, retaining its whole index. Choosing a common binary product tree costs zero for a singleton. Otherwise its cost is `P(S)` plus the smallest sum of the two child costs over nonempty splits. Each projected row needs one new product at this node. Disjoint children use different leaves. This minimizes distinct subproducts in **one shared tree**, before distribution.

For at most ten tap bits the [compiler](../../src/wirewitness/scan_transfer.py) tries the tree as-is and with either root factor distributed within each output group. It keeps a shorter live NAND graph only if it beats the original. There is no general optimum claim for the final NAND count. This optimization changes the checker input. The implemented FIFO is unchanged. [The verification guide](../../docs/verification.md#whole-capture-diagnosis) separates the factoring law, two concrete emitted graphs and the unverified search.

## Recheck the numbers

```sh
python3 benchmarks/scan/audit.py
python3 benchmarks/scan/check.py
make scan-study
```

The first command compares both references to 38,578 explicitly enumerated paths and tests corruption of each CSV field. The second cross-checks the recorded cases without EDA tools. The last builds the complete study with native replay and compares deterministic outputs. To reproduce the exact measured code, use the linked revision. Different runner images can change time and memory figures.

[The one-hot limit test](../../tests/check_scan_limit.py) uses fourteen possible winners. At every tick the recording rules out a subset of winners by observing zeros. Distinct excluded subsets yield distinct successor masks, regardless of the previous state. Since each question pins its complete output, 8,193 such requests cannot fit into 8,192 questions. WireWitness must stop with a resource limit, even though the signal alphabet is small.

## Method and limits

The arithmetic reference computes reachable occupancies from zero. Going backward, each occupancy gets the largest exclusive end reachable through a matching request, defaulting to the current index. Separate maxima for each event over reachable sources give both horizons. A second traversal through 1,000 samples propagates two tagged sets per target until one dies or the capture ends. Both use the same queue recurrence, independently of the parser and tracker table.

The driver checks all ten fields of every returned CSV row and both reported paths. A native run uses Rattle for the [transition table](../../docs/evidence/stream_fifo/bundle/track.json) and local Boolean queries. The wide profile changes the project and rediscovers the table with Z3. RTL import, sampling, traversal and arithmetic comparison remain outside the native guarantee.

The mixed and stress inputs use successive SHAKE256 bytes seeded with `stream-scan-v1`. Bits 0–4 select read, write and the visibility of read, write and full. The wide recording uses four low bits from `stream-fill-v1` for fill visibility. Only the Icarus date directive is removed. Reset is high at tick 1, then low for each retained edge at tick `3 + 2i`.

Each case runs once in a fresh process. Milliseconds separate simulation, Yosys import, scan construction, native checking, CSV export, bundle creation, replay and the references. Native replay reads the saved bundle without search, rebuilds the questions, checks them again and compares every file. CPU includes waited-for children. Host peak RSS through export includes the stimulus. Child peak RSS is separate. The references skip parsing, explanations and proof generation, so their timings cover less work. These are constructed simulation cases on a previously studied design.
