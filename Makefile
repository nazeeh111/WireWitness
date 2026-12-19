PYTHON ?= python3
BAZEL ?= bazel
JOBS ?= 1
WW = $(PYTHON) -B ./ww
RATTLE = build/rattle/rattle
KIT = build/community
export PYTHONDONTWRITEBYTECODE := 1
export PYTHONPATH := $(CURDIR)/src

.PHONY: help source bootstrap kernel community community-deps check-logic quote doctor test test-all test-ui test-portable demo studio tour bench integrated scaling scope wheel release

help:
	@printf '%s\n' \
	  'make doctor        Check EDA tools and the native verifier' \
	  'make source        Fetch pinned upstream sources into build/rattle' \
	  'make bootstrap     Bootstrap the upstream compiler from those sources' \
	  'make kernel        Build and prove using the upstream Bazel rules' \
	  'make community     Explicitly trust the pinned Linux compiler and library proof caches' \
	  'make check-logic   Run both AnTT core checkers against the project theorems' \
	  'make quote         Re-check a concrete six-question transcript in AnTT' \
	  'make test-all      Require native and EDA tools and run the Python and DOM tests' \
	  'make tour          Rebuild the five historical interactive examples' \
	  'make bench         Benchmark the pinned RTL suite with synthesis and place and route' \
	  'make integrated    Compare total resources of the benchmark DUTs with and without instrumentation' \
	  'make scaling       Run structured scaling cases and the UART ablation' \
	  'make scope         Read back and diagnose the simulated WBScope via Wishbone' \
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

community-deps: $(KIT)/READY
$(KIT)/READY:
	$(PYTHON) tools/deps.py --accept-community-sdk

community: community-deps
	$(PYTHON) tools/build_kernel.py --jobs $(JOBS) --output build/wirewitness-kernel

check-logic:
	$(PYTHON) tools/check_antt.py

quote:
	$(PYTHON) tools/quote.py docs/evidence/mailbox/closed.ww 0 1 2 3 4 5 --out build/quotation
	$(PYTHON) tools/check_quote.py build/quotation

doctor:
	$(WW) doctor

test:
	$(PYTHON) -B -m unittest discover -s tests -v
	node --test tests/studio.test.mjs

test-ui:
	$(PYTHON) tools/dom_fixture.py
	node --test tests/studio.test.mjs

test-all: doctor
	$(PYTHON) -B -m unittest discover -s tests -v
	$(MAKE) test-ui

test-portable:
	$(PYTHON) -B -m unittest discover -s tests -p test_logic.py -v
	node --test tests/studio.test.mjs

demo:
	$(WW) demo mailbox --out build/example --synth

studio:
	$(WW) studio

tour:
	$(PYTHON) tools/tour.py --build
	$(PYTHON) tools/identity.py

bench:
	$(PYTHON) benchmarks/run.py --route --repeat 3 --timeout 600

integrated:
	$(PYTHON) benchmarks/integrated.py --route

scaling:
	$(PYTHON) benchmarks/scaling.py

scope:
	$(PYTHON) benchmarks/wbscope.py --route

wheel:
	uv build --wheel --offline

release:
	$(PYTHON) tools/release.py
