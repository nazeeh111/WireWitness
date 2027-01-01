PYTHON ?= python3
BAZEL ?= bazel
JOBS ?= 1
UI_TESTS = tests/studio.test.mjs tests/track.test.mjs tests/channel.test.mjs tests/scan.test.mjs tests/horizon.test.mjs tests/state.test.mjs tests/allocation.test.mjs tests/loss.test.mjs tests/trial.test.mjs tests/drive.test.mjs
WW = $(PYTHON) -B ./ww
RATTLE = build/rattle/rattle
KIT = build/community
export PYTHONDONTWRITEBYTECODE := 1
export PYTHONPATH := $(CURDIR)/src

.PHONY: help recovery-study trial-study line-study test-browser pipeline-proof erasure-proof allocation-study allocation-proof allocation-placed allocation-compare ram-study ram-proof serv-study serv-proof pulse-study pulse-proof pulse-compare access-proof access-study memory-study memory-proof wide-axi window-proof window-study horizon-study horizon-proof tape-proof recurrence filters filter-proof restart-proof scan-study scan-proof flag-proof scan-check source bootstrap kernel reprove reprove-release community community-deps replay-checker replay-test replay-proof replay-rejections conformance check-logic quote adaptive-proof tracking-proof channel-proof axis-proof cell-proof channels peripherals channel-map lut-proof check-tour doctor test test-all test-ui test-live test-portable stress-observer demo studio tour bench integrated scaling scope arbiter fifo wheel release

help:
	@printf '%s\n' \
	  'make doctor        Check EDA tools and the native verifier' \
	  'make source        Fetch pinned upstream sources into build/rattle' \
	  'make bootstrap     Bootstrap the upstream compiler from those sources' \
	  'make kernel        Build only the discovery kernel via upstream Bazel' \
	  'make reprove       Check both programs and dependencies with a local bootstrap' \
	  'make reprove-release  Reproduce the release pair with fresh dependency proofs' \
	  'make community     Build both checkers with the pinned Linux compiler and library caches' \
	  'make replay-checker  Build just the silent Rattle process with the same caches' \
	  'make replay-test   Exercise replay frames, read errors and the mailbox hardware' \
	  'make replay-proof  Check the pure replay spec and literal mailbox bytes with both kernels' \
	  'make replay-rejections  Require named proof failures for 26 changes to the checker' \
	  'make conformance    Run all 13824 two-gate monitors against Icarus' \
	  'make recovery-study Check two-phase prices, both real controllers and the adaptive controls' \
	  'make trial-study    Replay trigger tests, compare references and route both AXI adapters' \
	  'make line-study     Repeat both Project F alarms and check the independent predictions' \
	  'make test-browser   Exercise the offline lab in Chrome at five viewport widths' \
	  'make check-logic   Run both AnTT core checkers against the project theorems' \
	  'make quote         Re-check a concrete six-question transcript in AnTT' \
	  'make adaptive-proof Prove the router reading policy and its optimal cost in AnTT' \
	  'make tracking-proof Check the FIFO and the shortest sufficient pipeline history' \
	  'make channel-proof  Prove three widths and one hidden pair in AnTT' \
	  'make axis-proof     Prove one-bit AXI control on every active prefix after make channels' \
	  'make channels       Simulate the encoder with a CPU and an AXI register' \
	  'make peripherals   Replay four real control interfaces and compare two channel mappings' \
	  'make cell-proof     Compare the 12 imported cell types with AnTT and Icarus' \
	  'make lut-proof      Replay the memory interface LUT4 obstructions' \
	  'make channel-map    Simulate and route the registered channels and controls' \
	  'make test-all      Require native and EDA tools and run the Python and DOM tests' \
	  'make stress-observer  Check continuations and all three-state pair merges' \
	  'make test-live     Exercise a real local HTTP studio from inspection to replay evidence' \
	  'make tour          Rebuild all six recorded experiments for the offline studio' \
	  'make scan-proof    Recheck four whole AXI timelines and reading advice with both AnTT kernels' \
	  'make flag-proof    Check one lost launch and all 900 flag words against two VCDs' \
	  'make allocation-study  Rebuild, route and check the OpenTitan probe and memory curve' \
	  'make erasure-proof     Check sparse tables and prices with missing observations' \
	  'make pipeline-proof    Prove priced pipeline menus and an impossible deadline' \
	  'make allocation-proof  Prove five scheduled observers and reject nine altered claims' \
	  'make allocation-placed  Compare 78 routes and 26 mapped designs after allocation-study' \
	  'make allocation-compare Replay the 86 external state machines on the imported RTL' \
	  'make access-study  Compare legal alphabets, independent clears and monitored writes' \
	  'make access-proof  Prove the six-state AXI-Lite monitor and all-delay bounds after access-study' \
	  'make pulse-study   Compare delayed AXI writes through 128 clocks after access-study' \
	  'make ram-study     Prove and route circular storage after access-study' \
	  'make ram-proof     Prove when the bank and the RAM agree after pulse-study and ram-study' \
	  'make serv-study    Rebuild the SERV aligner experiments and compare with the first trial' \
	  'make serv-proof    Quote the installed SERV monitor and the fetched address cone after serv-study' \
	  'make pulse-proof   Recheck the physical 86-bit bank in AnTT after pulse-study' \
	  'make pulse-compare Compare installed logic and a hand RAM after the full pulse-study' \
	  'make memory-study  Check minimum data states on three CLI projects and eight decoders' \
	  'make memory-proof  Compare encoded and shift RTL in AnTT after make memory-study' \
	  'make wide-axi      Prove a 71-bit payload projection and diagnose five AXI recordings' \
	  'make window-proof  Prove the two OpenTitan prices and emitted filter monitors after window-study' \
	  'make window-study  Check minimum history, independent methods and four filter monitors' \
	  'make horizon-study Compare delay frontiers, AXI implementations and the 24-state chain' \
	  'make horizon-proof Replay ten downloads, then prove the AXI price curve and reading' \
	  'make tape-proof    Prove the 380-gate arithmetic update from its actual replay tree in AnTT' \
	  'make recurrence    Compare tables with recovered arithmetic through iCE40 mapping and routing' \
	  'make filters       Compare both OpenTitan filters and two monitor reset styles' \
	  'make filter-proof  Recheck memory and two capture results in AnTT after make filters' \
	  'make restart-proof Check emitted filter monitors and between-edge reset controls' \
	  'make scan-study    Check long FIFO captures against independent arithmetic' \
	  'make scan-check    Compare 74 captures against all 65,536 AXI control histories' \
	  'make check-tour    Replay every downloadable gallery bundle' \
	  'make bench         Benchmark the pinned RTL suite with synthesis and place and route' \
	  'make integrated    Compare total resources of the benchmark DUTs with and without instrumentation' \
	  'make scaling       Run structured scaling cases and the UART ablation' \
	  'make scope         Read back and diagnose the simulated WBScope via Wishbone' \
	  'make fifo          Check queue contents, alarms and original outputs through reset' \
	  'make arbiter       Check reset reachability against 2,048 upstream RTL transitions' \
	  'make wheel         Build the Python host wheel offline with uv' \
	  'make release       Assemble a local Linux distribution. No upload.'

source:
	$(PYTHON) tools/deps.py

bootstrap: source
	cd $(RATTLE) && ./bootstrap.sh

kernel: source
	@test -x $(RATTLE)/build/rattle || { printf '%s\n' 'Build the upstream compiler with make bootstrap first.'; exit 1; }
	$(BAZEL) build --jobs=$(JOBS) --define checked=off //kernel:witness
	install -m 755 bazel-bin/kernel/witness build/wirewitness-kernel

reprove:
	$(PYTHON) -B tools/reprove.py --bazel "$(BAZEL)" --jobs $(JOBS)

reprove-release:
	$(PYTHON) -B tools/reprove.py --bazel "$(BAZEL)" --jobs $(JOBS) --accept-community-compiler --compare-release

community-deps: $(KIT)/READY
$(KIT)/READY:
	$(PYTHON) tools/deps.py --accept-community-sdk

community: community-deps
	$(PYTHON) tools/build_kernel.py --jobs $(JOBS) --output build/wirewitness-kernel
	$(MAKE) replay-checker

replay-checker: community-deps
	$(PYTHON) tools/build_kernel.py --replay --jobs $(JOBS) --output build/wirewitness-replay

replay-test:
	$(PYTHON) tests/frames/replay.py --binary build/wirewitness-replay
	$(PYTHON) tests/frames/stream.py --binary build/wirewitness-replay
	$(WW) replay docs/evidence/mailbox/closed.ww --json
	$(WW) build src/wirewitness/examples/mailbox.json --history 0 --full-model -o build/replay-mailbox
	$(WW) verify src/wirewitness/examples/mailbox.json build/replay-mailbox --history 0 --full-model
	$(PYTHON) tests/frames/mailbox.py --binary build/wirewitness-replay --rtl --bundle build/replay-mailbox

replay-proof:
	$(PYTHON) tools/check_replay.py --out build/replay-logic.json
	$(PYTHON) tools/check_replay.py --mailbox --out build/mailbox-stream.json

replay-rejections:
	$(PYTHON) tests/frames/changes.py --out build/replay-changes.json
	cmp docs/evidence/replay-changes.json build/replay-changes.json

recovery-study:
	mkdir -p build
	$(PYTHON) -B tools/check_broadcaster.py
	$(PYTHON) -B tools/phase_lab.py --pdr
	$(PYTHON) -B tests/check_spi_phase.py
	$(PYTHON) -B benchmarks/trial/phase_control.py --native > build/phase-control.json
	cmp benchmarks/trial/phase/control.json build/phase-control.json
	$(PYTHON) -B benchmarks/trial/phase.py fanout --native > build/phase-fanout.json
	cmp benchmarks/trial/phase/fanout.json build/phase-fanout.json
	$(PYTHON) -B benchmarks/trial/phase.py admission --native > build/phase-spi.json
	cmp benchmarks/trial/phase/admission-final.json build/phase-spi.json

trial-study: recovery-study
	$(PYTHON) -B tools/drive_lab.py --build
	$(PYTHON) -B tools/drive_lab.py --replay
	$(PYTHON) -B tools/recovery_lab.py
	$(PYTHON) -B tests/check_guides.py
	$(WW) trial examples/trial/burst_window/project.json --keep-pins -o build/burst
	$(PYTHON) -B integration/burst_trial/oracle.py build/burst/report.json
	$(PYTHON) -B integration/arbiter/readout.py --native
	$(PYTHON) -B benchmarks/trial/controllers.py
	$(PYTHON) -B benchmarks/trial/identification.py > build/trial-identification.json
	cmp benchmarks/trial/identification.json build/trial-identification.json
	$(PYTHON) -B benchmarks/trial/clocks.py > build/trial-clocks.json
	cmp benchmarks/trial/clocks.json build/trial-clocks.json
	$(PYTHON) -B benchmarks/trial/recovery.py --native > build/trial-recovery.json
	cmp benchmarks/trial/recovery.json build/trial-recovery.json
	$(PYTHON) -B benchmarks/trial/entry.py --native > build/trial-entry.json
	cmp benchmarks/trial/entry.json build/trial-entry.json
	$(PYTHON) -B benchmarks/trial/adaptive.py > build/trial-adaptive.json
	cmp benchmarks/trial/adaptive.json build/trial-adaptive.json
	$(PYTHON) -B benchmarks/trial/retained.py --native > build/trial-retained.json
	cmp benchmarks/trial/retained.json build/trial-retained.json
	$(PYTHON) -B benchmarks/trial/retained.py --pairs --native > build/trial-pairs.json
	cmp benchmarks/trial/pairs.json build/trial-pairs.json
	$(PYTHON) -B integration/fanout/study.py --native > build/fanout.json
	cmp integration/fanout/measured.json build/fanout.json
	$(PYTHON) -B integration/fanout/verify.py > build/fanout-physical.json
	cmp integration/fanout/physical.json build/fanout-physical.json
	$(PYTHON) -B benchmarks/trial/frontier.py --compare > build/trial-frontier.json
	cmp benchmarks/trial/frontier.json build/trial-frontier.json
	$(PYTHON) -B benchmarks/trial/run.py --native --compare --receipts build/trial-native.json
	$(PYTHON) -B benchmarks/trial/audit.py --receipts build/trial-native.json
	$(PYTHON) -B integration/axis_scan/trial/study.py --out build/traffic-study
	$(PYTHON) -B integration/axis_scan/trial/quote.py --out build/axis-quote --study build/traffic-study
	$(PYTHON) -B integration/width_trial/oracle.py
	$(PYTHON) -B integration/width_trial/measure.py --out build/width
	$(PYTHON) -B integration/width_trial/route.py --study build/width --out build/placement
	$(PYTHON) -B integration/width_trial/audit.py --study build/width --placement build/placement

line-study:
	$(PYTHON) -B integration/line_trial/measure.py --out build/line
	$(PYTHON) -B integration/line_trial/verify.py build/line
	$(PYTHON) -B integration/line_trial/audit.py --compare build/line

test-browser:
	node tests/drive_browser.mjs
	node tests/recover_browser.mjs
	node tests/phase_browser.mjs

conformance:
	$(PYTHON) tests/frames/conformance.py --icarus --out build/conformance.json
	cmp docs/evidence/conformance.json build/conformance.json
	$(PYTHON) tools/trigger_lab.py --replay

check-logic:
	$(PYTHON) tools/check_phase.py
	$(PYTHON) tools/check_antt.py

quote:
	$(PYTHON) tools/quote.py docs/evidence/mailbox/closed.ww 0 1 2 3 4 5 --out build/quotation
	$(PYTHON) tools/check_quote.py build/quotation --transcript docs/evidence/mailbox/closed.ww --out build/quoted.json

adaptive-proof:
	$(PYTHON) tools/check_adaptive.py docs/evidence/router/bundle/adversary.json --out build/adaptive.json

tracking-proof:
	$(PYTHON) tools/check_track.py docs/evidence/stream_fifo/bundle/track.json --out build/tracking.json
	$(PYTHON) tools/check_track.py docs/evidence/pipeline/bundle/track.json --out build/pipeline.json

channel-proof:
	@set -e; for name in axis any requests hidden; do \
	  $(PYTHON) tools/check_channel.py docs/evidence/channel/$$name/bundle/channel.json --out build/channel-$$name.json; \
	done

cell-proof:
	$(PYTHON) tools/check_cells.py --source build/cells.antt --out build/cells.json

axis-proof:
	$(PYTHON) tools/check_axis.py --source build/axis-control.antt --out build/axis-control.json

channels:
	$(PYTHON) integration/channel/run.py

peripherals:
	$(PYTHON) integration/channel/peripherals/compare.py --out build/peripherals
	$(PYTHON) integration/channel/peripherals/audit.py build/peripherals/results.json

lut-proof:
	$(PYTHON) integration/channel/lut_proof.py --replay integration/channel/requests-lut4.json
	$(PYTHON) integration/channel/test_lut_proof.py
	$(PYTHON) integration/channel/lut_bounds.py --mapped integration/channel/mapped.json

channel-map:
	$(PYTHON) integration/channel/map.py --out build/channel-map.json --jobs $(JOBS)
	$(PYTHON) integration/channel/lut_bounds.py --mapped build/channel-map.json
	$(PYTHON) integration/channel/summarize.py --input build/channel-map.json

doctor:
	$(WW) doctor

test:
	$(PYTHON) -B -m unittest discover -s tests -v
	node --test $(UI_TESTS)

test-ui:
	$(PYTHON) tools/dom_fixture.py
	node --test $(UI_TESTS)

test-all: doctor
	$(PYTHON) -B -m unittest discover -s tests -v
	$(MAKE) test-ui

stress-observer:
	$(PYTHON) -B tests/check_continuations.py

test-live:
	$(PYTHON) tools/check_studio.py

test-portable:
	$(PYTHON) -B -m unittest discover -s tests -p test_logic.py -v
	node --test $(UI_TESTS)

demo:
	$(WW) demo mailbox --out build/example --synth

studio:
	$(WW) studio

tour:
	$(PYTHON) tools/tour.py --build
	$(PYTHON) tools/channel_lab.py --render
	$(PYTHON) tools/check_scan.py --render
	$(PYTHON) tools/allocation_lab.py --render
	$(PYTHON) tools/loss_lab.py --render
	$(PYTHON) tools/deep_lab.py --render
	$(PYTHON) tools/state_lab.py --render
	$(PYTHON) tools/trigger_lab.py --render
	$(PYTHON) -B tools/drive_lab.py --render
	$(PYTHON) tools/identity.py

check-tour:
	$(PYTHON) tools/check_tour.py
	$(PYTHON) tools/state_lab.py --replay
	$(PYTHON) tools/trigger_lab.py --replay
	$(PYTHON) tools/check_memory.py
	$(PYTHON) tools/allocation_lab.py --replay
	$(PYTHON) tools/loss_lab.py --replay
	$(PYTHON) tools/deep_lab.py --replay
	$(PYTHON) tools/check_scan.py
	$(PYTHON) tools/channel_lab.py --replay
	$(WW) track src/wirewitness/examples/pipeline.json --replay docs/evidence/pipeline/bundle --timeout 420

ALLOCATION_ROOT ?= build/allocation
allocation-study:
	$(WW) allocate integration/filters/marginal.json --delay 0 --history 4 --route --timeout 480 -o "$(ALLOCATION_ROOT)/curve"
	$(PYTHON) integration/filters/check_marginal.py "$(ALLOCATION_ROOT)/curve" --out "$(ALLOCATION_ROOT)/comparison" --compare

allocation-placed:
	$(PYTHON) integration/filters/installed.py "$(ALLOCATION_ROOT)/curve" "$(ALLOCATION_ROOT)/comparison" --out "$(ALLOCATION_ROOT)/placed"
	$(PYTHON) integration/filters/check_installed.py --compare "$(ALLOCATION_ROOT)/placed"

allocation-compare:
	$(PYTHON) benchmarks/allocation/paired.py --replay benchmarks/allocation/paired.json

erasure-proof:
	$(PYTHON) benchmarks/pipeline/quotes.py --out build/erasure-quotes --prove --losses
	$(PYTHON) tools/deep_lab.py --compare-short build/erasure-quotes/filter/curve

pipeline-proof:
	$(PYTHON) benchmarks/pipeline/quotes.py --out build/pipeline-quotes --prove

allocation-proof:
	$(PYTHON) benchmarks/allocation/schedules.py --out build/schedules --prove

ACCESS_ROOT ?= build/legal-data
access-study:
	$(PYTHON) benchmarks/residual/legal.py --out "$(ACCESS_ROOT)" $(ACCESS_SWEEP)
	$(PYTHON) integration/axil_write/check_observer.py "$(ACCESS_ROOT)/axil_d1-legal" --delay 1 --out "$(ACCESS_ROOT)/observer1"
	$(PYTHON) integration/axil_write/check_observer.py "$(ACCESS_ROOT)/axil_d4-legal" --delay 4 --out "$(ACCESS_ROOT)/observer4"
	cmp integration/axil_write/six.json "$(ACCESS_ROOT)/observer4/six.json"

access-proof:
	$(PYTHON) tools/check_access_quote.py "$(ACCESS_ROOT)/axil_d4-legal" --out "$(ACCESS_ROOT)/axi.json"
	$(PYTHON) tests/check_access_rejections.py "$(ACCESS_ROOT)/axil_d4-legal"

RAM_ROOT ?= build/ram
ram-study:
	$(PYTHON) benchmarks/residual/ram.py --base "$(ACCESS_ROOT)/axil_d4-legal" --out "$(RAM_ROOT)" $(RAM_FLAGS)

ram-proof:
	$(PYTHON) tools/check_access_quote.py "$(ACCESS_ROOT)/axil_d4-legal" --pulse "$(PULSE_ROOT)/d128cap3" --ram "$(RAM_ROOT)/d128" --out "$(RAM_ROOT)/axi-ram.json"
	$(PYTHON) tests/check_access_rejections.py "$(ACCESS_ROOT)/axil_d4-legal" --pulse "$(PULSE_ROOT)/d128cap3" --ram "$(RAM_ROOT)/d128"
	sed 's/^module ww_monitor (/module ww_bank (/' "$(PULSE_ROOT)/d128cap3/monitor.sv" > "$(RAM_ROOT)/bank.sv"
	iverilog -g2012 -s verify -o "$(RAM_ROOT)/raw.vvp" integration/axil_write/axil_reg_if_wr.v "$(RAM_ROOT)/d128/monitor.sv" "$(RAM_ROOT)/d128/attached.sv" "$(RAM_ROOT)/bank.sv" tests/axi_ram.sv
	vvp "$(RAM_ROOT)/raw.vvp"

SERV_ROOT ?= build/serv
serv-study:
	$(PYTHON) integration/serv/run.py --out "$(SERV_ROOT)" $(SERV_FLAGS)
	$(PYTHON) integration/serv/check.py "$(SERV_ROOT)"
	$(PYTHON) benchmarks/residual/mapped_ring.py --controls "$(SERV_ROOT)/stray-ram" > "$(SERV_ROOT)/stray-map.json"
	$(PYTHON) integration/serv/audit.py --compare "$(SERV_ROOT)" --current

serv-proof:
	$(PYTHON) tools/check_serv_quote.py "$(SERV_ROOT)/stray-ram" --out "$(SERV_ROOT)/quoted.json"
	$(PYTHON) tests/check_serv_rejections.py "$(SERV_ROOT)/stray-ram" --out "$(SERV_ROOT)/rejections"

PULSE_ROOT ?= build/pulse
pulse-study:
	$(PYTHON) benchmarks/residual/pulse.py --base "$(ACCESS_ROOT)/axil_d4-legal" --out "$(PULSE_ROOT)" $(PULSE_FLAGS)

pulse-proof:
	$(PYTHON) tools/check_access_quote.py "$(ACCESS_ROOT)/axil_d4-legal" --pulse "$(PULSE_ROOT)/d128cap3" --out "$(PULSE_ROOT)/bank.json"
	$(PYTHON) tests/check_access_rejections.py "$(ACCESS_ROOT)/axil_d4-legal" --pulse "$(PULSE_ROOT)/d128cap3"

pulse-compare:
	$(PYTHON) benchmarks/residual/pulse_hand.py --root "$(PULSE_ROOT)" --out "$(PULSE_ROOT)/hand.json"

MEMORY_ROOT ?= build/window-memory
memory-study:
	$(PYTHON) benchmarks/residual/profiles.py --out "$(MEMORY_ROOT)"
	$(PYTHON) benchmarks/residual/anchors.py --axil "$(MEMORY_ROOT)/axil_d1"
	$(PYTHON) -m unittest discover -s benchmarks/residual -p test_oracle.py -v
	$(PYTHON) benchmarks/residual/study.py --out "$(MEMORY_ROOT)/comparison" $(MEMORY_ROUTE)

memory-proof:
	$(PYTHON) tools/check_residual_quote.py "$(MEMORY_ROOT)/axil_d1" --out "$(MEMORY_ROOT)/axil-proof.json"
	$(PYTHON) tools/check_residual_quote.py "$(MEMORY_ROOT)/filter_rise" --out "$(MEMORY_ROOT)/filter-proof.json"
	$(PYTHON) tests/check_residual_rejections.py "$(MEMORY_ROOT)/axil_d1"
	$(PYTHON) tests/check_residual_rejections.py "$(MEMORY_ROOT)/filter_rise"

WIDE_ROOT ?= build/wide-axi
WIDE_PROJECT = integration/axil_write/payload.json
wide-axi:
	$(WW) horizon $(WIDE_PROJECT) --lookback finite --independent --implement 1 --synth --timeout 600 -o "$(WIDE_ROOT)/observer"
	$(WW) horizon $(WIDE_PROJECT) --replay "$(WIDE_ROOT)/observer" --timeout 600
	$(PYTHON) integration/axil_write/check_wide_axi.py "$(WIDE_ROOT)/observer" --out "$(WIDE_ROOT)/capture" --native

WINDOW_ROOT ?= build/windows
window-study:
	$(PYTHON) benchmarks/horizon/window_study.py --out "$(WINDOW_ROOT)"
	$(PYTHON) benchmarks/horizon/check_filter_window.py "$(WINDOW_ROOT)" --out "$(WINDOW_ROOT)/simulation"

window-proof:
	$(PYTHON) tools/check_filter_quote.py "$(WINDOW_ROOT)" --out "$(WINDOW_ROOT)-proof.json"
	$(PYTHON) tests/check_filter_rejections.py "$(WINDOW_ROOT)"

HORIZON_ROOT ?= build/horizon
HORIZON_PROOF ?= build/horizon-proof
horizon-study:
	$(PYTHON) benchmarks/horizon/compare.py --root . --out "$(HORIZON_ROOT)"
	$(PYTHON) benchmarks/horizon/run.py "$(HORIZON_ROOT)"
	$(PYTHON) tests/check_delayed_axis.py --keep "$(HORIZON_ROOT)/axis-delay"
	$(PYTHON) benchmarks/horizon/chain/check.py --ww ./ww --out "$(HORIZON_ROOT)/chain24"

horizon-proof:
	$(PYTHON) tools/check_horizon.py --extract "$(HORIZON_PROOF)"
	$(PYTHON) tools/check_horizon_quote.py "$(HORIZON_PROOF)/skid" --rtl --out "$(HORIZON_PROOF)/axi.json"
	$(PYTHON) tests/check_horizon_rejections.py "$(HORIZON_PROOF)/skid"
	$(PYTHON) tests/check_horizon_rejections.py "$(HORIZON_PROOF)/skid" --rtl

tape-proof:
	$(PYTHON) tools/check_tape.py docs/evidence/recurrence/closed.ww 75 --out build/tape.json
	$(PYTHON) tools/check_track.py docs/evidence/recurrence/track.json --out build/ranked-table.json
	$(PYTHON) tools/check_track.py docs/evidence/recurrence/track.json \
	  --monitor docs/evidence/recurrence/monitor.sv --out build/fifo-arithmetic.json

recurrence:
	$(PYTHON) integration/recurrence/compare.py --ibex --route --pdr --out build/recurrence.json
	$(PYTHON) integration/recurrence/audit.py --compare build/recurrence.json

FILTER_ROOT ?= build/filter-study
filters:
	$(PYTHON) integration/filters/check.py --pdr --out "$(FILTER_ROOT)"

filter-proof:
	$(PYTHON) tools/check_track.py "$(FILTER_ROOT)/vector/track/track.json" --out build/filter-vector.json
	$(PYTHON) tools/check_track.py "$(FILTER_ROOT)/counter/track/track.json" --out build/filter-counter.json
	$(PYTHON) tools/check_scan_quote.py "$(FILTER_ROOT)/vector/accepted" --out build/filter-late.json
	$(PYTHON) tools/check_scan_quote.py "$(FILTER_ROOT)/counter/extra_io" --out build/filter-missing.json

restart-proof:
	$(PYTHON) tools/check_track.py docs/evidence/pipeline/bundle/track.json \
	  --monitor docs/evidence/pipeline/bundle/monitor.sv --out build/restart-pipeline.json
	$(PYTHON) tools/check_track.py "$(FILTER_ROOT)/vector/async-track/track.json" \
	  --monitor "$(FILTER_ROOT)/vector/async-track/monitor.sv" --out build/restart-vector.json
	$(PYTHON) tools/check_track.py "$(FILTER_ROOT)/counter/async-track/track.json" \
	  --monitor "$(FILTER_ROOT)/counter/async-track/monitor.sv" --out build/restart-counter.json

SCAN_ROOT ?= build/axis-scan
SCAN_SRC = integration/axis_scan
scan-proof:
	$(PYTHON) tools/check_scan_quote.py --out build/axis-scan.json
	$(PYTHON) tools/check_scan_quote.py docs/evidence/axis_scan/refill --out build/scan-export.json

flag-proof:
	$(PYTHON) tools/check_flag_quote.py --out build/flag-local.json
	$(PYTHON) tools/check_flag_quote.py --all-edges --out build/flag-all.json
	$(PYTHON) tests/check_flag_rejections.py

scan-study:
	$(PYTHON) benchmarks/scan/audit.py
	$(PYTHON) benchmarks/scan/run.py --out build/scan-study.json
	$(PYTHON) benchmarks/scan/check.py --compare build/scan-study.json
	$(PYTHON) tests/check_scan_limit.py

scan-check:
	$(PYTHON) $(SCAN_SRC)/axis_scan.py generate --challenge --rtl $(SCAN_SRC)/axis_register.v --out "$(SCAN_ROOT)/oracle"
	cmp $(SCAN_SRC)/expected.csv "$(SCAN_ROOT)/oracle/expected.csv"
	$(PYTHON) $(SCAN_SRC)/single_reads.py "$(SCAN_ROOT)/oracle" --out "$(SCAN_ROOT)/readings.json"
	cmp $(SCAN_SRC)/single_reads.json "$(SCAN_ROOT)/readings.json"
	$(WW) track $(SCAN_SRC)/project.json --timeout 600 -o "$(SCAN_ROOT)/track"
	$(PYTHON) $(SCAN_SRC)/check.py --oracle "$(SCAN_ROOT)/oracle" --track "$(SCAN_ROOT)/track" --out "$(SCAN_ROOT)/scans"
	cmp $(SCAN_SRC)/measured.json "$(SCAN_ROOT)/scans/measured.json"

bench:
	$(PYTHON) benchmarks/run.py --route --repeat 3 --timeout 600

integrated:
	$(PYTHON) benchmarks/integrated.py --route

scaling:
	$(PYTHON) benchmarks/scaling.py

scope:
	$(PYTHON) benchmarks/wbscope.py --route

arbiter:
	$(PYTHON) integration/arbiter/run.py

fifo:
	$(PYTHON) integration/stream_fifo/run.py --pdr --route --timeout 1800

wheel:
	uv build --wheel --offline --cache-dir build/uv-cache

release:
	$(PYTHON) tools/release.py
