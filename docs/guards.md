# What can two probes tell you?

An exact alarm may be unaffordable. Two useful policies remain. An engineer trying to catch a rare failure may want to capture **every possible occurrence**. An engineer stopping a machine may want to act **only when the evidence is conclusive**. A guard computes both policies from the same probes.

## Try the stream protocol

```sh
./ww init producer --example stream
./ww inspect producer/project.json --actions
./ww guard producer/project.json -o cautious --route
./ww guard producer/project.json --replay cautious
```

In this [ready/valid example](../src/wirewitness/examples/stream.sv), the producer must hold its word and keep `valid` high after a stall. The header already exports `valid` and `ready`. There is no payload channel on it.

| Previous transfer | Current valid | Possibilities | Safe conclusion |
| --- | ---: | --- | --- |
| No stall | Either | Clear | No violation of this rule |
| Stalled | 0 | Failure | The sender retracted valid |
| Stalled | 1 | Failure and clear | The hidden word might have changed |

The last row is a limit on **information**. More logic on these same samples cannot turn it into a certain answer. Purchasing the two-unit change flag in the [project](../src/wirewitness/examples/stream.json) lets `ww build` produce an exact trigger.

## Interface

`guard.sv` contains `ww_guard`. It uses the same sampling contract as the [exact monitor](hardware.md). The four data outputs are low when `valid` is low. During valid samples the two underlying predicates are `B`, meaning some legal failing execution fits the readings, and `C`, meaning some legal clear execution fits them.

| B | C | possible | certain | ambiguous | inconsistent |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 0 | 0 | 0 | 0 | 1 |
| 0 | 1 | 0 | 0 | 0 | 0 |
| 1 | 0 | 1 | 1 | 0 | 0 |
| 1 | 1 | 1 | 0 | 1 | 0 |

`inconsistent` means the probe word is outside the selected model. Review alignment, assumptions, state and tap wiring. A failure to meet an environment assumption can still look like a legal word from another run, so a low `inconsistent` signal does not establish that the assumptions hold.

Read `report.json` for the pin map. The compiler omits physical inputs that cannot affect any output. The observer uses current channels by default. Add `--action ID` repeatedly to buy specific options from `inspect --actions`. They must fit the budget. The result is exact **for that observation alphabet**. The guard workflow does not optimize the choice of an inexact subset or assume a probability distribution over runs.

## How can a circuit prove possibility?

For each class the compiler builds a predicate over the observed word, together with functions that fill in the hidden input and state bits. The code uses a graph of ANDs and free inversions. It substitutes direct taps first, gathers the factors that mention one remaining hidden variable, then computes their two cofactors. Their disjunction removes the variable. Recording a choice of satisfying branch and substituting in reverse order gives a circuit for each hidden bit. See [the projection code](../src/wirewitness/projection.py).

Two separately constructed questions then go to Rattle.

1. Can a legal run of this class produce an observation the classifier rejects?
2. Can an accepted observation produce an illegal reconstructed run, the wrong event value, or even a single wrong observed bit?

Both answers must be no. The second proof supplies a witness for every accepted word without enumerating all words. [AnTT’s `tight` theorem](../theory/src/Lib.antt) shows that every other predicate covering all executions of that class must cover the same accepted words. `ambiguity` rules out an exact detector where the classes overlap.

This computation can still explode on wide reconvergent logic. It caps hidden inputs at 512 and limits intermediate graph size. A small physical header can hide a very large cone. Shorten history, isolate a block, expose a boundary bit, or run [capture diagnosis](projects.md#diagnosing-a-failure) on the readings you actually have. An incomplete synthesis or unclosed proof yields no checked guard.
