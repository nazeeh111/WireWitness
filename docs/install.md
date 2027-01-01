# Installation and first run

| Goal | What you need |
| --- | --- |
| Explore the examples or inspect an export | A current browser. Open [the 23-clock recovery](https://nazeeh111.github.io/WireWitness/phase.html), [the seven-lane recovery](https://nazeeh111.github.io/WireWitness/recover.html), [the trigger lab](https://nazeeh111.github.io/WireWitness/drive.html), [demo.html](https://nazeeh111.github.io/WireWitness/demo.html), [the pulse lab](https://nazeeh111.github.io/WireWitness/loss.html) or [the long-delay planner](https://nazeeh111.github.io/WireWitness/deep.html). For offline use open the corresponding HTML files under `docs/`. New compilations run locally. |
| Inspect a netlist | Python 3.10+ and Yosys |
| Explore a plan | Add Z3. Default validation also needs Icarus Verilog and `vvp`. |
| Check a saved `closed.ww` only | Use `wirewitness-replay` on Linux. The `ww replay` command also needs Python 3.10+. |
| Issue or replay a checked project | Add both native Rattle executables. Replay uses Yosys to reimport the trusted project. |
| Map or route a monitor | Yosys `synth_ice40` for mapping. Add `nextpnr-ice40` for routing. |
| Recheck proof sources | The pinned AnTT libraries, `antt` and `antt-core` on x86-64 Linux |

The measured EDA environment was [OSS CAD Suite 2026-10-25](https://github.com/YosysHQ/oss-cad-suite-build/releases/tag/2026-10-25). Use the release matching your OS and put its `bin` directory on `PATH`. An equivalent toolchain is fine for new builds. A bundle binds the exact imported netlist, including the Yosys producer version and commit. The importer removes the compiler banner and canonicalizes paths to Yosys's own technology files. Use the same EDA release to reproduce it.

Run `./ww` directly from this checkout. The host uses the Python standard library. A wheel or `python3 -m pip install .` gives the `wirewitness` command. The wheel contains the host, offline studio, fonts and examples. Install the native checker separately.

[Download the latest release](https://github.com/nazeeh111/WireWitness/releases/latest). These instructions target the 0.14.0 distribution. The Linux archive includes both native executables. The wheel and a plain source checkout require the [checker package](#wheel-and-standalone-checker) or a local build. For earlier releases use the instructions at the corresponding tag.

## Linux download with native checker

The [0.14.0 Linux release](https://github.com/nazeeh111/WireWitness/releases/tag/v0.14.0) includes a compact source archive with the two checked x86-64 Linux programs, redistribution notices and build receipts. Use an [x86-64-v3 Linux host](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/THREAT_MODEL.md) with Python 3.10+ and the EDA tools above. The archive omits the bootstrap kit and proof caches. The separate wheel contains the Python host only. GitHub's automatic source snapshots omit both executables.

Each release identifies its source commit. The [release checks](../RELEASING.md) exercise the extracted archive and a clean wheel installation. For a run starting with the previous published build, see the [0.13.0 installation check](https://github.com/nazeeh111/WireWitness/actions/runs/52953599132).

Start in an empty directory. This example verifies the download against the published checksum, selects both included executables explicitly and replays a generated mailbox trigger. It needs `curl`, `sha256sum` and `tar`.

```sh
set -eu
version=0.14.0
base=https://github.com/nazeeh111/WireWitness/releases/download/v$version
pkg=wirewitness-$version-linux-x86_64
curl -fLO "$base/$pkg.tar.gz"
curl -fLO "$base/SHA256SUMS"
awk -v file="$pkg.tar.gz" '$2 == file' SHA256SUMS | sha256sum --check -
tar -xzf "$pkg.tar.gz"
cd "$pkg"
export WIREWITNESS_KERNEL="$PWD/build/wirewitness-kernel"
export WIREWITNESS_REPLAY="$PWD/build/wirewitness-replay"
./ww replay docs/evidence/mailbox/closed.ww --json
./ww doctor
./ww init lab
./ww build lab/project.json --full-model --synth -o trigger
./ww verify lab/project.json trigger
```

Open `trigger/report.html`. The immediate alarm costs two units. Add `--delay 1` and a fresh output path to the build command, then use the same delay on replay. No paid service or FPGA board is required.

The checksum detects transfer errors. It cannot independently authenticate the release or the community compiler. `RELEASE.json` records the source commit, build inputs and individual file hashes. The [verification guide](verification.md) explains the remaining trust assumptions. To reproduce the native build yourself, follow the [community bootstrap](#community-bootstrap) or [upstream build](#build-from-source) below.

### Wheel and standalone checker

On the same Linux platform you can also install the Python host in an environment and extract just the checker, proof sources and licenses. This option uses the wheel from the release. The full archive above is the easier choice for the integration examples. Run these commands in a fresh directory with the EDA tools on `PATH`.

```sh
set -eu
version=0.14.0
base=https://github.com/nazeeh111/WireWitness/releases/download/v$version
wheel=wirewitness-$version-py3-none-any.whl
checker=wirewitness-kernel-linux-x86_64
curl -fLO "$base/SHA256SUMS"
for name in "$wheel" "$checker.tar.gz"; do
  curl -fLO "$base/$name"
  awk -v file="$name" '$2 == file' SHA256SUMS | sha256sum --check -
done
tar -xzf "$checker.tar.gz"
export WIREWITNESS_KERNEL="$PWD/$checker/wirewitness-kernel"
export WIREWITNESS_REPLAY="$PWD/$checker/wirewitness-replay"
python3 -m venv .venv
.venv/bin/python -m pip install --no-index --no-deps "$wheel"
. .venv/bin/activate
wirewitness doctor
```

Keep the environment activated when changing directories to a lab ZIP. Check that `doctor` prints **Confined replay passed**. A legacy kernel alone cannot issue a trial. The [trial-wave reader](drive.md#check-the-saved-vcd-against-the-original-test) can compare a browser simulation against a trusted report with only the Python host.

To try the installed wheel from a fresh project, use

```sh
wirewitness init lab
wirewitness trial lab/project.json --history 0 --family cube -o five
wirewitness trial lab/project.json --history 0 --replay five
```

Expect five clocks and two sticky readings. The history override selects a combinational trigger. Preserve it on replay.

### Upgrades

**From 0.13.0** · The two Rattle executables are unchanged. The default diagnosis preserves the earlier planner. Try [`--tighten`](phase.md) in a fresh output directory for a shorter drive or a stronger bound. [The upgrade test](../tests/check_trial_upgrade.py) checks the published report and its 25-clock readback, then rejects those replies under the new 23-clock identity.

**From 0.12.0** · The native programs are unchanged. Keep the original captures and answer files. The [upgrade test](../tests/check_trial_upgrade.py) replays a 42-clock diagnosis and the answers from that exact drive. A fresh diagnosis now takes 28 clocks on the same controller. Use a fresh directory and use the answers from the drive you actually ran. The [offline report](https://nazeeh111.github.io/WireWitness/recover.html) is optional on replay. If present, it must match regeneration.

**From 0.11.0** · The two native programs are unchanged. Keep your earlier evidence intact. The [upgrade checks](../tests/check_trial_upgrade.py) run the published 0.10.0 and 0.11.0 distributions, replay ordinary builds and trigger tests with 0.12.0, and reject modified reports. Use a new output directory for [trigger identification](identify.md). The partial test and VCD go outside the original evidence.

**From 0.10.0** · The native checker and replay programs are unchanged. Use a fresh directory for new builds. The [upgrade test](../tests/check_trial_upgrade.py) creates an ordinary mailbox result and a trigger test with the previous distribution. It replays both with 0.11.0 and checks that the previous files remain byte-identical. Rebuilding the setup-window test can improve its certified lower bound without changing its hardware. Use [the trigger lab](drive.md) for the new examples.

**From 0.9.0** · The native checker pair is unchanged. Keep both executables and your existing evidence directories. Replay a known result before issuing new evidence. The [trial compiler](drive.md) uses its own bundle and accepts a compatible exact, zero-history, zero-delay build through `--from-build DIR`. Use a fresh directory for its output.

**From 0.8.0** · Upgrade the host and keep both native executables together. The original kernel still handles discovery. A separate [confined program](../replay/README.md) checks each final transcript. A new `replay_sha256` in `proof.json` identifies this second executable. A bundle recording both checkers needs both on replay. The [0.8.0 installation check](https://github.com/nazeeh111/WireWitness/actions/runs/52060656681) remains available for the legacy distribution. Do not overwrite an earlier evidence directory.

**From 0.7.0** · The native checker is unchanged. Use `ww scan --single-flips` with `--report-bus` to [test a recorded trigger](flag-audit.md). Preserve the old export and omit `--single-flips` when replaying a 0.7.0 scan. The option is bound to the evidence, so use a fresh output path to add the search. The [0.7.0 clean-install run](https://github.com/nazeeh111/WireWitness/actions/runs/52026385628) records the earlier download and rebuild.

**From 0.6.0** · The 0.7.0 host adds [monitors that report missing results](qualify.md), [shared delay memory](../integration/erasures/qualified/word.md) and [VCD checks for recorded flags](flag-audit.md). The native checker is unchanged. Existing bounded-loss monitors still require delivery. To get the new Known output, keep the allocation, run `ww qualify` into a fresh directory and connect its presence pins and outputs. Replay older exports in place.

**From 0.5.0** · The 0.6.0 host adds [delayed-copy planning, flagged erasures and aligned VCD replay](pipeline.md). It reuses the 0.5.0 native checker. Keep the entire original evidence directory together. Older proof and viewer data are accepted only through the compatible replay paths. Use `ww doctor` after changing the host or checker.

**From 0.4.0** · Upgrade the host and checker together. `ww doctor` tests the [shared circuit format](frame.md#many-rows-on-a-single-circuit) used by scheduled monitors. Earlier executables cannot replay it. Previous evidence keeps its producer identity. Keep old exports and replay them in place. Use a fresh directory for new results. The standalone checker archive uses the same filename across releases, so verify it against the manifest for your host version.

**From 0.3.0** · The [0.4.0 frame](frame.md) checks a circuit prefix before splitting a joint detector and price proof. `ww doctor` exercises this path. Older checkers cannot consume the new frame. Keep old bundles intact and run the matching replay command with the new checker. For a 64-clock example, run the [SERV commands](ram.md#when-the-first-reading-needs-more-than-a-bit).

**Recheck probe prices from 0.1.0 through 0.2.0.** If a bus and one of its bits appear within the same list, `ww track` could expose an unpurchased wire when the bit is a constant. [Identify affected results and regenerate the monitor](projects.md#probe-pricing-correction-in-030).

**Upgrading from 0.2.0** · The new [proof reader](verification.md#exact-consumption-of-boolean-proof-words) checks proof-word consumption. Keep the original files and verify them with the new executable. A successful replay certifies the regenerated questions under the current checker. It does not change the original producer’s identity. The [archived test inputs](evidence/reader.json) include earlier transcripts. `horizon` and symbolic input substitution require 0.3.0. A symbolic certificate names version 2 of its format so older readers cannot mistake one representative for an exhaustive input listing.

**Upgrading to 0.2.0** · Replay existing bundles before using them on a new design. This release rejects ambiguous VCD aliases and selected event variables. For measured asynchronous reset it checks the skipped prefix for unclocked assertions before reachable entry. If an old capture fails that check, retain the original capture and restart at a full reset edge. Rebuild earlier HTML reports of counters with ascending or partial packed vectors to obtain corrected state labels. Saved checker and mapping identities describe their own run.

**Coming from v0.1.0**. Regenerate earlier results that involve unknown values, potentially out-of-range indexing or division. The old importer could discard an unknown selector before proof construction. See [the example and scope](projects.md#unknowns-during-rtl-import). The new verifier still checks the older producer's reports when their netlist, regenerated hardware and questions agree.

## Run a seven-clock hardware test

The [interactive lab](https://nazeeh111.github.io/WireWitness/drive.html) works offline. The archive and source tree also contain the original AXI register and test generator. From the project root, use

```sh
python3 -B integration/axis_scan/trial/study.py --projects-only --out build/traffic
./ww trial build/traffic/quiet.json --family cube -o build/pulse
./ww trial build/traffic/quiet.json --replay build/pulse
./ww replay build/pulse/closed.ww --json
```

Expect one direct alarm reading before edge 7 and sticky readings after edges 5 and 6. Open `build/pulse/report.html` to omit readings and save a faulty implementation. The [walkthrough](drive.md) covers the edited simulation, fault model and proof scope.

## Five-minute tour without a compiler build

```sh
python3 ww studio --offline studio.html
```

Open `studio.html` locally. To try your own trusted sources before building the checker, use the EDA tools above and run the following from the checkout root.

```sh
./ww init tour-lab
./ww inspect tour-lab/project.json
./ww build tour-lab/project.json --explore -o tour-result
```

The result is explicitly unchecked. The generated files include pending native questions. A checked bundle requires a fresh build with the checker.

## Check the published examples

Use fresh output directories in the release archive or source checkout. The first group needs the checker and EDA tools. The last column uses the pinned AnTT toolchain from the [community bootstrap](#community-bootstrap).

| Example | Try it or replay the evidence | Additional proof work |
| --- | --- | --- |
| Offline studio | `make check-tour` checks the project, diagnosis and policy downloads | [Replay the router policy](readings.md) |
| Reporting deadlines | `python3 tools/check_horizon.py` checks eleven bundles | `make horizon-proof` includes the AXI monitor |
| Probe budgets | `make allocation-study` then `make allocation-placed` | `make allocation-proof` checks five scheduled monitors |
| Lost copies | `python3 tools/loss_lab.py --replay` and `python3 tools/deep_lab.py --replay` | `make pipeline-proof` and `make erasure-proof` check the quoted circuits, prices and monitor equations |
| External machines | `python3 benchmarks/allocation/paired.py --audit benchmarks/allocation/paired.json` | `make allocation-compare` replays 86 proposals in Rattle |
| Six write histories | `python3 tools/state_lab.py --replay` | `make access-study` then `make access-proof` |
| Long delays | Run `make pulse-study` and `make ram-study` after the access study | `make ram-proof` checks the register bank and circular memory |
| SERV fetch aligner | `make serv-study` and the [eight purchases](../integration/serv/menu.md) | `make serv-proof` reads the controller and generated monitor |
| Shared channels | `make channels` exercises AXI and PicoRV32 in Icarus | `make channel-proof` and `make axis-proof` |
| FIFO | `make recurrence` compares three monitors with the bare design | `make tracking-proof` and `make tape-proof` |
| OpenTitan filters | `make filters` checks both resets and the original RTL | `make restart-proof` |
| Recorded triggers | `python3 -B tools/check_scan.py` replays two 900-edge traces and simulates four histories | `make flag-proof` checks [both AnTT statements](verification.md#checking-the-900-edge-opentitan-trace) and 17 negative controls |
| Cost of a readback | [Inspect all 23 clock scores](https://nazeeh111.github.io/WireWitness/phase.html) or run `python3 -B tools/phase_lab.py --pdr` | `make recovery-study` checks both controllers, hardware and small reference searches |
| Alarm recovery | [Inspect the trigger](https://nazeeh111.github.io/WireWitness/recover.html) or run `python3 -B tools/recovery_lab.py` | `make trial-study` checks drive prices, adaptive references and native replay |
| Waveform diagnosis | [Inspect the missing beat](scan.md) | `make scan-proof` or [quote a short capture](scan.md#prove-a-short-capture-in-antt) |

For the local web server, `make test-live` checks origin rejection, compiles RTL and exercises both capture operations. The [arbiter exercise](../integration/arbiter/README.md) compares original and wrapped third-party RTL.

## Build from source

[Anthropic’s Rattle instructions](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/README.md) are authoritative for platform requirements. At the pinned revision, target x86-64 Linux with AVX2. Bootstrap needs rustup, GCC, Bazelisk installed as `bazel`, network access and substantial resources. Upstream estimates 32 GiB of memory and four to six hours to build the compiler. Use a checkout path without spaces for Bazel.

```sh
set -eu
make source
make bootstrap
make reprove JOBS=2
export WIREWITNESS_KERNEL="$PWD/build/reproved/wirewitness-kernel"
export WIREWITNESS_REPLAY="$PWD/build/reproved/wirewitness-replay"
./ww doctor
```

`make source` fetches revision `3237c1496bb7566637d2bacf51c67d8c984d4e56` under `build/rattle`. Review that source and [the bootstrap trust assumptions](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/bootstrap/README.md) before running it. If needed, build the two proof tools from the same source using the upstream Rust toolchain.

```sh
set -eu
(cd build/rattle/antt && cargo build --release --locked --package antt --package antt-core)
export PATH="$PWD/build/rattle/antt/target/release:$PATH"
make check-logic
make quote
```

The upstream external-module recipe is in [MODULE.bazel](../MODULE.bazel) and [kernel/BUILD.bazel](../kernel/BUILD.bazel). `make reprove` uses the compiler from `build/rattle/rattle/build/rattle` and assembles a second proved target for replay. It leaves both tested programs and a receipt in a new `build/reproved` directory. Use `make kernel` only to build the discovery kernel. On its own it cannot pass `doctor` or issue a trial. The complete upstream compiler bootstrap has not been run for this release. The same two Bazel targets have been exercised with the pinned compiler below.

## Rebuild without downloaded proof archives

To check the published native binaries without accepting the community library proofs, start with a fresh source tree on x86-64-v3 Linux, Git, Bash, GCC, Make, curl, Python 3.10+, Bazelisk as `bazel` and the pinned EDA tools. Allow several GiB of temporary space. Keep the build outside paths containing spaces. The command explicitly trusts the [pinned compiler archive](../tools/deps.py). The upstream compiler remains an assumption.

```sh
set -eu
make reprove-release JOBS=2
export WIREWITNESS_KERNEL="$PWD/build/reproved/wirewitness-kernel"
export WIREWITNESS_REPLAY="$PWD/build/reproved/wirewitness-replay"
./ww doctor
./ww replay docs/evidence/mailbox/closed.ww
```

Require a successful build, the message `Reproduced the recorded release binaries` and a new `build/reproved/reprove.json` receipt. Then check for `Confined replay passed` from `doctor`. An older working pair cannot establish that this run succeeded.

The [driver](../tools/reprove.py) uses a temporary workspace and a fresh Bazel output base with [`checked=off`](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/bazel/checked.bzl). It rebuilds both logic layers and seven libraries, inspects the execution log and compares the two program theorems with the release records. It feeds those new dependencies to the ordinary build driver under the release memory limit. All interface, theorem and executable digests must match. See [the comparison and trust boundary](verification.md#fresh-dependency-proofs).

The source checkout and tool download remain in `build/`. Bazelisk and Bazel may keep their ordinary tool and repository downloads. The temporary proof tree is discarded. Neither route overwrites existing results. To repeat the comparison, give `python3 -B tools/reprove.py --accept-community-compiler --compare-release --jobs 2` a new `--out` directory and adjust both paths above.

## Community bootstrap

This is an explicit trust decision. [Community releases](https://github.com/suryarajendhran/rattle-builds/releases/tag/rattle-3237c1496) supply a Linux compiler and cached dependency proofs. SHA-256 checks pin those bytes. They do not authenticate the builder or establish source correspondence.

```sh
set -eu
make community
export PATH="$PWD/build/community:$PATH"
./ww doctor
make check-logic
make quote
make replay-proof
```

`make community` downloads the upstream sources plus about 620 MiB of archives, and needs several GiB of working space. It only writes under `build/`. [deps.py](../tools/deps.py) verifies the downloads before selecting regular files. [build_kernel.py](../tools/build_kernel.py) checks the locked x86 model, reproduces the logic source hashes, builds seven library interfaces and runs Rattle `theorem` and `verdict` for WireWitness. Both positive and negative test frames must behave as expected before installation.

The direct driver builds both checkers. For repeat builds, keep the installed pair available and use fresh paths.

```sh
set -eu
python3 tools/build_kernel.py --work build/second
python3 tools/build_kernel.py --replay --work build/second-replay
WIREWITNESS_KERNEL="$PWD/build/second/wirewitness-kernel" \
WIREWITNESS_REPLAY="$PWD/build/second-replay/wirewitness-replay" ./ww doctor
```

A failed step leaves its inputs and diagnostic files in place. Choose another fresh destination after fixing the cause. An interrupted dependency download fails the digest check. Inspect the affected archive and move it aside before retrying.

### Reproducing the release binaries

The compiler can emit different executable bytes depending on whether it has room for its optimization tables. The published Linux pair uses an 8 GiB address-space ceiling during compilation. To reproduce that mode, run this instead of the earlier `make community` in a fresh checkout under Bash on x86-64 Linux.

```sh
set -eu
(ulimit -v 8388608 && make community JOBS=2)
export PATH="$PWD/build/community:$PATH"
./ww doctor
```

For `make trial-study`, use an empty set of output paths and the [pinned EDA tools](#installation-and-first-run). The comparison checks both sets of identities, the archived ones against the release build records and the new ones against the installed pair. The lab checks the manifest of each ZIP separately, then requires identical project bindings, HDL, reports, proof trees and transcript bytes. No producer record is rewritten. An installation from a different build still has to replay the archived proofs.

## Run a checked project

```sh
./ww init example
./ww sweep example/project.json --through 2
./ww build example/project.json --delay 1 -o checked --route
./ww verify example/project.json checked --delay 1
./ww studio example/project.json
```

The studio prints a loopback URL and serves one browser session at a time for analysis. Use Ctrl+C to stop the server. No account, cloud service or API key is required. A browser can save a project with its RTL as a `.wwproj` file. Pass it anywhere a CLI command takes a project.

## Platforms and diagnostics

- `WIREWITNESS_KERNEL` selects a specific executable. Otherwise put `wirewitness-kernel` on `PATH` or use `build/wirewitness-kernel` in a checkout.
- `WIREWITNESS_REPLAY` selects a trusted replay executable. With no override, project checks pair the kernel with `wirewitness-replay` beside it. A missing sibling permits legacy checks on legacy projects. A broken sibling or explicit selection gives an error. Standalone `ww replay` can also use `PATH` or the checkout's build directory. It checks the [771 transcript](frame.md) without reimporting the project.
- `WIREWITNESS_RUNNER` is a path to a trusted local launcher. It receives the checker path as its only argument and must preserve stdin, stdout and exit status. The checker target remains Linux x86-64. See [the validation environment](verification.md#validation-environment).
- `./ww doctor` shows both paths and runs native self-tests. Look for `Confined replay passed`. A missing checker makes `doctor` exit with status 1.
- `--no-eda` skips simulation and the hardware SAT check. Import and wrapper generation still use Yosys. `--explore` skips proof discovery. The two switches are independent.
- The CLI uses exit 0 for a completed analysis, including a proved hidden or over-budget result. Use `--json` and inspect `status` and `proof`. Exit 2 signals a rejected input, missing tool or failed check. Exit 3 signals an explicit resource limit. Ctrl+C returns 130.

For a local release candidate, see [the release checklist](../RELEASING.md).
