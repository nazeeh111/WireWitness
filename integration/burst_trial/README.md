# Independent check of the 32-bank burst

Run from the repository root with a fresh output directory. Generating a trial uses the [project toolchain](../../docs/install.md). Checking a saved report takes only Python 3.10 or newer.

```sh
./ww trial examples/trial/burst_window/project.json --family boolean --keep-pins -o build/burst
python3 -B integration/burst_trial/oracle.py build/burst/report.json
```

The checker accepts any complete Boolean trial that attains and reports **44 clocks, 12 sticky samples and zero direct reads** on these six pins. It recomputes each bank word, alarm and sticky level from the commands, verifies the bounds, and checks that each supplied rival fails at exactly its claimed sample. It uses a hand translation of [the controller](../../examples/trial/burst_window/burst_window.sv). RTL translation, hardware timing and proof replay remain separate checks.

## Why the minima hold

After reset any bank can come first. The second bank selects a pair. Later bank requests choose between those two banks using only bit 0. Denial blocks all banks until reset. The checker explores every request from every reachable combination of controller state and visited banks. It finds 32 singleton sets, 496 pairs and 480 triples. Repeating a state with the same set cannot add new continuations.

Every legal word must occur, or flipping its output would go undetected. Covering 32 banks takes at least 11 resets, plus 33 active clocks including denial. A low sticky sample covers at most three banks. A direct sample covers one word. A high sample cannot detect an extra bank alarm. Detecting a missed denial needs a separate high or direct sample. These lower bounds hold even with unlimited direct access.

## Reading the result

Each sampled low forces zero on every word since reset. The single sampled high requires at least one remaining word in its prefix to be one. Counting those assignments gives `passing`, which must equal one on the 33 legal words. The other 31 six-bit patterns are unreachable. `passing_if_omitted` repeats the count after dropping each one-based sample and includes the reference table. A count of 15 means 14 wrong tables would pass.
