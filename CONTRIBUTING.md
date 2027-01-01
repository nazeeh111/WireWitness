# Contributing to WireWitness

For a small end-to-end contribution, add a controller where [follow-up cost](benchmarks/trial/phase.md) stays open or an altered price that should be rejected. Include the shortest valid drive you found, its direct allowance and the reset and sampling rules. Run `make recovery-study` and keep post hoc results separate from frozen experiments.

Start with a question you can reproduce. A tiny circuit where two executions ought to be distinguishable is as useful as a large design that times out.

## Report a case

1. Include the smallest redistributable RTL and project file you can produce, the command, and the output of `./ww doctor`. Explain the expected result and which clock edge you mean.
2. State reset polarity, start mode, assumptions, history and delay. For captures include the mapping and a short digital VCD with enough surrounding samples to identify the edge.
3. Explain which stage failed, for example import, search, native replay, hardware simulation or routing. Include a previous working revision if available.

Keep private designs, local paths and proprietary traces out of public issues. Bundles and reports can expose internal signals, preferences and example executions. Use the [security policy](SECURITY.md) for sensitive reports.

## Change a component

Use a topic branch and a fresh output directory for each experiment. See the [installation guide](docs/install.md) and [compiler map](docs/architecture.md).

| If you change | Include in the pull request |
| --- | --- |
| RTL import or sampling | An accepted example, a rejected neighbor and independent Icarus observations at the intended edge |
| Placement or monitor synthesis | A small exhaustive comparison and replay of a serialized result with search disabled |
| A proof obligation | A failing mutation, the exact mathematical assertion and any new trust assumption |
| The native checker | Fresh Rattle theorem and verdict steps, `make check-logic`, `make quote` and a malformed or false transcript |
| Studio | Keyboard and narrow-screen checks, `make test-ui` and updated HTML via `python3 tools/tour.py --render` |
| Benchmark | Pinned source, redistribution terms, expected outcome, raw observations and an account of failures |

Run `make test-portable` with Python 3.10+ and Node 24 for a quick loop. Some tests need optional tools. Run `make test-all` with a working checker and the EDA suite before relying on native results. To regenerate observations after a compiler change, run `make tour` in a clean build directory. The renderer alone retains the old experiments.

Review your diff and keep generated build directories out of Git. Describe any change to the accepted RTL subset, output semantics, existing bundle compatibility or measured resource limits. Submit only work you may distribute under the project's [license](LICENSE).
