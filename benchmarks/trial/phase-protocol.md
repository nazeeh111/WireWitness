# A second controller for the two-phase experiment

This protocol separates the development results from a new evaluation. The two-sink broadcaster exposed open intervals in version 0.13.0. It informed the design of both the search and the lower bound. Treat every further result on it as post hoc.

A separate agent selected one additional control design while the two-phase procedure was under development. The agents writing the new search and pricing code have not seen its sources or follow-up results. Eligibility was checked against version 0.13.0. It has 34 control states, 136 state and input combinations, 12 legal words and ten scheduled readings. These counts were visible during development.

The SHA-256 of the input manifest is `a12be650a2061f208459513f030c1c027947b57c9cf37b9288daca32c4585816`. The frozen input record has SHA-256 `0ea784abd9995d80998990cf1a7f6008b39670872a3028140fdea8ff4aea44fe`. These commitments identify the intended files. They provide no independent attestation of when a local experiment ran.

## Protocol

1. Use the specified initial trial. Retain each scheduled reading alone at its reference value. Keep repeated and already unambiguous results in the record.
2. For each ambiguous capture try every integer direct allowance from the feasible minimum to the number of free words. Compare the released 0.13.0 planner to the opt-in refinement in this commit. Keep the original planner and evidence as the default. Try the packed route search only in an open interval and only for a strict improvement. Use the greatest free word in numeric order as the single distinguished word. Attempt the two-phase price on any remaining gap within the implementation limits.
3. Simulate both drives over all surviving truth tables independently of the route search. Check any improved bound using both native checkers. Report clocks, direct readings, open intervals and declines, including cases with no improvement. A search cutoff or a solver giving up proves no lower bound.
4. Keep the selected design and report failures. Identify any repairs to the implementation or protocol after this commitment. Avoid generalizing frequencies from one circuit or from correlated budgets on the same capture.
