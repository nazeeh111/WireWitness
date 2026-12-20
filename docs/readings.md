# Which reading should I fetch next?

[Try the lost reply in the browser](https://nazeeh111.github.io/WireWitness/demo.html#router/capture) · [Small RTL design](../src/wirewitness/examples/router.sv) · [Raw recording](../integration/router/router.vcd) · [Downloadable evidence](evidence/router/bundle)

A request went to one of four lanes. The router remembered the lane and issued a reply on the next cycle. A reply to a full lane is lost. The capture shows the request and the reply. Both successful delivery and a loss fit those two signals.

You can recover a few more individual samples from the **same execution**. With one fixed request for data, you need both lane bits and all four occupancy bits. Any omitted occupancy bit might be the one that matters. With follow-up requests, first find the lane, then read only its occupancy. The worst case drops from **six readings to three**.

| Step | Read just before the rising edge | VCD time | Recorded answer | What it tells you |
| --- | --- | ---: | ---: | --- |
| 1 | `lane[0]` at cycle 0 | 15000 | 0 | Lane 0 or 2 |
| 2 | `lane[1]` at cycle 0 | 15000 | 1 | Lane 2 |
| 3 | `full[2]` at cycle 1 | 25000 | 1 | The reply was lost |

The demo includes the other channels so you can try the policy. The solver sees only the explicit mapping. The example retrieves answers from the extra channels **after** producing the policy. Switch to a hypothetical answer to see why the next question changes. A new run may have a different history. No amount of reasoning makes a discarded sample available.

## Reproduce it locally

Run these commands from the project root with the [native checker and EDA tools](install.md). The shell array below works in Bash and Zsh.

```bash
case_args=(
  src/wirewitness/examples/router.json integration/router/router.vcd
  --scope router_tb --skip 1 --reset-net router_tb.rst
)
reads=(
  --read 'lane[0]@0=1' --read 'lane[1]@0=1'
  --read 'full[0]@1=1' --read 'full[1]@1=1'
  --read 'full[2]@1=1' --read 'full[3]@1=1'
)
./ww diagnose "${case_args[@]}"
./ww resolve "${case_args[@]}" "${reads[@]}" -o build/reads
./ww resolve "${case_args[@]}" "${reads[@]}" --replay build/reads --answers 01
./ww resolve "${case_args[@]}" "${reads[@]}" --replay docs/evidence/router/bundle --answers 011
```

The first command reports ambiguity. The second computes and certifies both strategies. The third asks for `full[2]`. The last replays the published bundle and reports failure. Substitute `010` for a hypothetical clear outcome. `--answers` consumes one bit per **question in policy order**. Replay needs the original RTL, project, file bytes, mapping, reading sequence and prices. The answer prefix can change without rerunning search.

For another design, start with `ww diagnose` on a [compatible capture](projects.md). Each `--read 'BIT@CYCLE=PRICE'` offers one possible additional measurement. Use the zero-based position in the **retained** window, after `--skip`. This differs from a monitor's tap age. Prices are positive integers and may differ. X and Z in the mapped capture remain unknown. If a sample is unavailable, omit it from the menu. Project probe costs and budget refer to instrumentation. This separate optimization prices access to existing data.

When every offered reading still leaves a collision, the outcome is `hidden`. If no run matches the file, use `diagnose` to inspect the conflicting facts. A policy with no questions can be a valid result when the mapped facts already decide the event.

## Proof and algorithm

1. [Condition the circuit](../src/wirewitness/resolution.py) on every known bit in the VCD mapping. Solve the fixed-price observation problem on that restricted domain.
2. [Learn a decision tree](../src/wirewitness/adaptive.py) on a growing table of legal executions. For each nonconstant reading, score its price plus the larger of the optimal costs of the two children. A subset with only one possible outcome costs zero. Memoize by the surviving rows. Test the entire candidate against the circuit and add a counterexample until none remains.
3. Rebuild and check the witness rows and the circuit disagreement query with Rattle. Require a concrete example for every outcome leaf. An upper bound is the maximum sum of prices on a path. There is no assumed probability distribution.
4. To justify a lower bound `b` on a subset, exhibit both outcomes and, for each splitting question cheaper than `b`, one possible answer leaving a subset with lower bound at least `b − price`. A constant question wastes money. Expensive questions already meet the bound. The adversary can discard rows but cannot change a retained execution or its answers.

The ordinary replay checks the adversary graph in the host. The router's [report](evidence/router/bundle/report.json) has 12 witness rows, 35 adversary nodes and 23 native circuit obligations. The two proofs below are different ways of inspecting the result.

- `ww resolve --replay` reconstructs the problem from trusted inputs and runs the native checker on the supplied trees. The host checks the graph, tree shape, costs and their correspondence to those circuits.
- `make adaptive-proof` elaborates a fresh [AnTT proof](../theory/adaptive/Adaptive.antt) from the [actual NAND model and policy](evidence/router/bundle/adversary.json). It asks **both** AnTT core kernels to check the lower bound for every exact deterministic policy, including repeated questions, and the actual tree's exactness and upper bound on every legal input. [The receipt](evidence/router/antt.json) records the combined `adaptive-optimal` statement. The quotation treats the network, event, legal wire and menu as given. It does not prove RTL import or VCD sampling. The fixed-set optimum has its own native evidence.

The search admits at most 32 offered readings, 512 witness rows, 100,000 memoized subproblems and 8,192 lower-bound nodes. Its cost can grow exponentially. Exhaustive AnTT upper-bound quotation is limited to ten free input bits. Use `python3 tools/check_adaptive.py MODEL --lower-only` for a lower-bound proof without that enumeration. A resource limit is inconclusive.

This is a hardware application of [cost-sensitive decision trees](https://proceedings.mlr.press/v32/cicalese14.html). The distinctive part here is the combination of a trace-conditioned circuit, incremental witness discovery, an independently checkable lower bound and an executable path through a recording.
