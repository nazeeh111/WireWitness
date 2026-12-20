# What does the same probe budget buy?

Two ways to observe an event can have the same minimum installation price and use different amounts of FPGA logic. `ww variants` exports a checked monitor for each purchase it finds, then maps the standalone monitors with the same iCE40 flow. The original project fixes the observation window, assumptions, existing probes and full price menu for every plan.

## Compare the router

In the bundled [router](../src/wirewitness/examples/router.sv), a reply to a full lane is lost. The original menu lets a monitor remember the lane for two units and read the current full flags for four. For this experiment, also offer the loss flag itself for six units. Run from a checkout with the [toolchain](install.md) installed and use fresh output directories.

```sh
./ww init build/router-offers --example router
python3 - <<'PY'
import json
from pathlib import Path

folder = Path("build/router-offers")
cfg = json.loads((folder / "project.json").read_text())
cfg["candidates"].append(
    {"name": "Loss", "signals": ["lost"], "cost": 6, "max_age": 0}
)
with (folder / "offers.json").open("x") as f:
    json.dump(cfg, f)
PY
./ww variants build/router-offers/offers.json -o build/router-plans --limit 2
./ww verify build/router-offers/offers.json build/router-plans/plan-002
./ww variants build/router-offers/offers.json --replay build/router-plans --json
```

Both plans cost six. Action IDs `[2]` read the flag directly and `[0, 1]` reconstruct the loss from the route and flags. Each `plan-NNN` is an ordinary [build bundle](verification.md) with its own RTL, witnesses, detector and native price evidence. `plan-001` keeps the original placement choice. Later choices follow the search order. Distinct action IDs count separately even if their taps are equivalent.

## Compare history storage with another FIFO tap

For an independent comparison on a FIFO with storage pricing, run `python3 benchmarks/holdout.py normal_now`, then use the resulting project.

```sh
./ww variants build/holdout/normal_now/project.wwproj -o build/fifo-plans --route
./ww variants build/holdout/normal_now/project.wwproj --replay build/fifo-plans
```

Check the selections against the [exhaustive simulation](../benchmarks/fifo.md). Both exact purchases cost two. Here is one standalone HX8K run using the [FIFO project](../benchmarks/cases/sfifo.json).

| Purchase | Probe wires | LUT4s | Flip-flops | Placed logic cells |
| --- | ---: | ---: | ---: | ---: |
| Read now and one sample ago | 3 | 8 | 6 | 14 |
| Read and empty now | 4 | 7 | 3 | 10 |

The second monitor uses another input wire and saves three flip-flops. The benchmark also measures the whole FIFO with each monitor attached. The command here measures standalone monitors only.

## When the start state changes a tie

In the [four-slot scheduler](../src/wirewitness/examples/phase.sv), try observing only `request`. Offer `slot[3]` and the three-bit `early` bus as separate one-unit purchases. With `"start": "reachable"`, exactly one slot is high. Both purchases work because `early == 0` identifies the last slot. With `"start": "any"`, an arbitrary entry state can have all four slots low. Now only `slot[3]` suffices. Both modified projects report `over_budget` because they retain the [original zero budget](../src/wirewitness/examples/phase.json).

## What the coverage field means

| `index/report.json` | Meaning |
| --- | --- |
| `complete` | Every minimum-price selection is present. A zero-price result has the unique empty purchase because all offers cost at least one. A constant event also carries a warning to check the experiment. |
| `partial` | Every exported plan has certified minimum price. The limit stopped exploration with a remaining candidate. Whether more exact plans exist is unknown. |
| `hidden` | No selection can work. The `hidden` bundle contains a checked pair agreeing on all offers. There are no monitors to rank. |

The default limit is 8. Use `--limit N` from 1 through 64. At the limit, a closed coverage question can still certify completion if no candidate remains. Tool failures, timeouts and proof limits stop the comparison. The final `index/manifest.json` is the completion marker. `--timeout` sets seconds per analysis or external check, with 120 as the default.

The [search](../src/wirewitness/variants.py) starts with the ordinary minimum-price plan. Every pair of legal executions agreeing on the current probes and disagreeing on the event gives a necessary constraint. An exact purchase must include at least one action that separates this pair. The compiler searches for another selection satisfying those constraints within the same price. It checks that selection against two copies of the design. A new collision refines the shared constraints. A successful selection is excluded from later proposals by its exact purchase bits.

The index rechecks every pair and its full difference mask in Rattle. For a complete result it also checks that the following conjunction is impossible.

1. A purchase hits every witnessed difference mask.
2. Its price is at most the certified minimum.
3. Its action bits differ from every exported purchase.

Every exact observer must satisfy the first condition. Together with each bundle's own detector and minimum-price checks, the extra Boolean proof excludes an omitted optimum. The [trusted translation](verification.md#what-is-trusted) includes the action ordering, integer price threshold and selection comparisons. Replay reconstructs these questions from the project and the checked purchases without running Z3 or trying to rediscover the plans.

## Reading the area comparison

A star marks the measured area frontier among the exported monitors. Another monitor dominates a row if it uses no more LUT4s, flip-flops, carry cells or RAMs and strictly fewer of at least one. Equal rows and tradeoffs stay on the frontier. The wire count reports the actual monitor inputs. Timing and wire counts do not affect the frontier.

`--route` adds a nextpnr estimate on iCE40-HX8K-CT256 with unconstrained pins, seed 1 and a 48 MHz target. A reported frequency is a single placement estimate. These measurements establish neither timing closure on a board nor a globally smallest circuit. Detector synthesis can choose another implementation of the same purchase.

Replay uses the saved limit and routing mode, checks every bundle manifest and native proof, regenerates the HDL, repeats the EDA checks and mapping, and compares the measurements and frontier. Different tool builds can change the measurements and prevent exact reproduction. The manifests are unsigned. Use the original trusted project and review the [verification boundaries](verification.md) before opening third-party bundles.
