# What makes a purchase expensive to prove?

[Price algorithm](README.md#from-state-capacity-to-price) · [Raw measurements](prices.json) · [Generator](prices.py) · [Pinned Linux job](https://github.com/nazeeh111/WireWitness/actions/runs/51947072594)

**Overlap across the current purchase boundary matters more here than the number of groups.** When two offers share an age, considering them consecutively can let the planner forget that age almost immediately. The verifier still has to check both decisions of every retained state.

## Controlled comparison

These synthetic problems isolate a single eligible age interval. Each asks for at least `need` distinct ages at minimum total fee. There are no free pins. Each reference minimum follows from the construction below. The [900 smaller tests](oracle.py) separately compare the full curve with an explicit adversary.

| Case | Groups | Need | Optimum | Greedy cost | Largest live set, input → chosen | Price labels, input → chosen |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Two holes | 3 | 6 | 2 | 3 | 4 → 4 | 6 → 6 |
| One age per offer | 96 | 3 | 6 | 6 | 0 → 0 | 101 → 101 |
| Pairs 8 | 16 | 8 | 4 | 4 | 8 → 1 | 580 → 106 |
| Pairs 12 | 24 | 12 | 6 | 6 | 12 → 1 | 10,068 → 275 |
| Pairs 16 | 32 | 16 | 8 | 8 | 16 → 1 | limit → 522 |
| Pairs 24 | 48 | 24 | 12 | 12 | 24 → 1 | limit → 1,250 |
| Dense | 24 | 200 | 12 | 12 | 155 → 155 | limit → limit |

* **Two holes.** Each group costs one. The largest covers 0–3. That leaves 4 and 5 in distinct groups. Picking {0,1,4} and {2,3,5} first covers everything at cost two. Greedy maximizes new ages per unit price, with ties going to the earliest action. It overpays here.
* **One age per offer.** Prices descend from 96 to 1. The three cheapest suffice.
* **Pairs n.** Group i covers ages `i mod n` and `n+i` for i from 0 to 2n−1. Each costs one. Buying n/2 disjoint pairs attains the obvious lower bound. In input order all n shared ages stay live at the midpoint. Pairing each repeated age with its next occurrence needs just one live column.
* **Dense.** Each of 24 unit-cost actions covers all edges incident to one vertex of a complete graph. Of 276 possible ages, buying k actions leaves exactly `(24−k)(23−k)/2` uncovered. Eleven actions cover 198 edges and twelve cover 210. The exact planner reaches its 65,536-state work cap even after reordering. This is an **unknown** result. Greedy happens to find an optimum.

Width counts the union of the incoming and outgoing sets on a transition. A label counts one retained nonterminal state below the claimed minimum. Some states explored during search are pruned before replay. The limits apply to search work independently of the eventual proof size.

## Timing and memory

| Case | Input order, ms | Chosen order, ms | Of which native, ms | Direct Z3, ms | Chosen matrix bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Two holes | 2.24 | 2.28 | 1.56 | 19.53 | 2,615 |
| One age per offer | 6.25 | 6.24 | 2.38 | 31.94 | 20,471 |
| Pairs 8 | 26.78 | 5.57 | 2.25 | 24.47 | 14,469 |
| Pairs 12 | 458.75 | 11.04 | 3.33 | 1,279.83 | 38,272 |
| Pairs 16 | limit | 21.82 | 5.03 | timeout | 77,300 |
| Pairs 24 | limit | 46.17 | 9.71 | timeout | 197,354 |
| Dense | limit | limit | — | timeout | — |

The direct comparison gives Z3 one Boolean per purchase and one disjunction per age, an at-least constraint on those disjunctions and [weighted soft constraints](https://microsoft.github.io/z3guide/docs/optimization/softconstraints/) penalizing each purchased group. Every returned model is rescored against the original groups. The five-second process timeout means no comparison result from this formulation. Symmetry breaking, other encodings and other optimizers could change the outcome. On these menus greedy took less than a millisecond in every case, without producing a price certificate.

The chosen order shrank the Pairs 12 NAND payload from 3,110,179 to 38,272 bytes. Python peak RSS went from 35.61 to 22.31 MiB, with respective child peaks of 32.61 and 22.31 MiB. The dense failure reached 57.16 MiB of Python RSS. The native child can inherit the parent's high-water mark around launch. The two figures should not be added.

These are single measurements in fresh Python workers on a GitHub-hosted Linux x86-64 runner. Host and child peak RSS come from `getrusage`. Time starts after importing and constructing the menu, then covers method-specific setup and execution including matrix construction, measurement of its encoded bytes and native submission, or starting and reading the Z3 process. It excludes generating other intervals, RTL, synthesis and disk packaging. The byte count sums the whitespace-encoded Matrix payloads before outer framing. This is a study of these constructions, with no general speed ranking implied.

## Reproduce

Install the [pinned tools and checker](../../docs/install.md). From the repository root, run

```sh
python3 -B benchmarks/pipeline/prices.py --native --compare --out build/prices.json
```

Use a fresh output path. The comparison requires the same deterministic case, purchase, size, order, status and matrix hashes for the planner and the same greedy choices. Times, memory and solver tie breaking may change. The [record](prices.json) wraps the worker data with the source revision, tool versions and checker SHA-256 from the job.
