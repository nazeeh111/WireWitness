# Release checklist

Build from a reviewed, clean commit in a fresh checkout. Keep failed and successful candidates in separate directories.

1. Check the tag, project version, package metadata, CLI and archive name. Review tracked files, permissions, licenses, third-party notices, links, source pins and redistribution rights. Inspect the generated HTML and bundled example archives as well.
2. Run `make trial-study`, `make line-study`, `make test-browser` and `python3 -B tests/check_site_rejections.py`. Run `python3 -B tests/test_issued.py -v` and `python3 -B tests/check_issued_rejections.py` for both quoted downloads. Replay `benchmarks/trial/prefix.py` and `benchmarks/trial/capacity.py` with `--native`. Check the seven experiments in `drive.html`, both access budgets, declared holdout failures, wrong-circuit rejection and all three mapping variants. Run `make replay-test`, `make replay-proof`, `make replay-rejections` and `make conformance` with both native programs and the AnTT tools. Verify the exact mailbox bytes, all 26 named changes, both readings and the comparison ZIP, including the early-alarm control. Follow [Installation](docs/install.md). Record the upstream revision, dependency provenance, compiler digest and any compatibility layer. The full comparison uses `build/native/build.json` created by `make community`. With the AnTT tools on `PATH`, run `make check-logic`, `make quote`, `make adaptive-proof`, `make tracking-proof`, `make channel-proof`, `make cell-proof`, `python3 -B tests/check_support.py`, `make channels`, `make peripherals`, `make axis-proof`, `make lut-proof`, `make channel-map`, `python3 tools/check_evidence.py --compare build`, `make test-all`, `make test-live`, `make check-tour`, `make arbiter`, `make fifo` and the [benchmarks](benchmarks/README.md). Record skips, timeouts, hardware target and discrepancies.
3. Run `make pipeline-proof` and `make erasure-proof`. Compare the unchanged price matrices and different subject bindings across the two filter lengths. Reproduce both masked recordings and the [three deep installations](integration/erasures/deep/README.md). When changing an allocation report, exercise both the exact state limit and one fewer state on the long-delay planner. Retain archived viewers only with a recognized shell and matching regenerated data.
4. Check the installed CLI in a clean environment. Replay the sample evidence. Compare the rendered studio to the packaged HTML. Test both the local and public versions with a keyboard and at a narrow width.
5. With the pinned bootstrap kit and its notices in `build/community`, run the following in the clean checkout.

```sh
make wheel
make release
python3 tools/release.py --checker-only
python3 tools/check_release.py --checker-only dist/wirewitness-kernel-linux-x86_64.tar.gz
python3 tools/check_release.py "dist/wirewitness-$(./ww --version)-linux-x86_64.tar.gz"
```

The archive includes the source, evidence, license files and both Linux x86-64 Rattle executables. Python and EDA tools are external dependencies. The wheel contains the Python host and studio. The maintainer check verifies the member list against the clean checkout, both checker receipts and pinned notices, then tests a fresh extraction from a separate working directory. It requires the pinned Yosys with `synth_ice40`, Z3, Icarus, `vvp` and Python 3.10+. Inspect the inventory and check the archive a second time against an independent build where possible.

6. Run [the fresh dependency comparison](docs/install.md#rebuild-without-downloaded-proof-archives) in a separate checkout. Compare the two program theorems and both release binaries. Preserve any raw Bazel binary differences and explicitly state which build the distribution uses.
7. Check the public commit and required CI jobs, then create a tag at that commit. Publish release notes with build provenance, prerequisites, user-visible changes, evidence limits and hashes for the wheel, offline studio and Linux archive. Mark experimental candidates as prereleases. Keep the latest public download on the corrected release when shipping a compatibility or correctness fix.
8. Read back the public tag, release assets, checksums, installation links, demo and CI status. Download and exercise the actual public artifacts. Never replace published bytes silently. Issue a new version for substantive changes.
