# How long can one write stay ambiguous?

At sample 8 a write arrives at an eight-entry FIFO. Two read requests are missing from the recording. One full flag can settle the question 200,006 clocks later.

Run from the repository root with [the native checker and EDA tools](../../docs/install.md). Choose a fresh output path each time.

```sh
python3 -B benchmarks/scan/run.py --cases late15 burst mixed --out build/scan-short.json
python3 -B benchmarks/scan/run.py --out build/scan-study.json
```

Add `--host-only` to skip Rattle. Successful results are then marked `unchecked`. The [driver](run.py) keeps measurements and digests, removing temporary waveforms and simulator files.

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

**A shorter trace can exceed the budget.** Two profiles share a 4,096-edge VCD. Mapping four additional masked occupancy bits hits the limit. WireWitness returns `unknown`. Independent arithmetic finds 163 ambiguous samples with all seven pins. With only the original three pins, WireWitness completes and 859 remain ambiguous. Reducing observations loses information.

## Method and limits

The arithmetic reference computes reachable occupancies from zero. Going backward, each occupancy gets the largest exclusive end reachable through a matching request, defaulting to the current index. Separate maxima for each event over reachable sources give both horizons. A second traversal through 1,000 samples propagates two tagged sets per target until one dies or the capture ends. Both use the same queue recurrence, independently of the parser and tracker table.

The driver checks all ten fields of every returned CSV row and both reported paths. A native run uses Rattle for the [transition table](../../docs/evidence/stream_fifo/bundle/track.json) and local Boolean queries. The wide profile changes the project and rediscovers the table with Z3. RTL import, sampling, traversal and arithmetic comparison remain outside the native guarantee.

The mixed and stress inputs use successive SHAKE256 bytes seeded with `stream-scan-v1`. Bits 0–4 select read, write and the visibility of read, write and full. The wide recording uses four low bits from `stream-fill-v1` for fill visibility. Only the Icarus date directive is removed. Reset is high at tick 1, then low for each retained edge at tick `3 + 2i`.

Each case runs once in a fresh process. Milliseconds separate simulation, Yosys import, scan construction, native checking, CSV export, bundle creation, replay and the references. Native replay reads the saved bundle without search, rebuilds the questions, checks them again and compares every file. CPU includes waited-for children. Host peak RSS through export includes the stimulus. Child peak RSS is separate. The references skip parsing, explanations and proof generation, so their timings cover less work. These are constructed simulation cases on a previously studied design.
