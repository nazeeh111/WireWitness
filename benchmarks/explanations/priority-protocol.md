# Transfer test for the retrospective planner

This test asks whether the incident-specific policy search transfers beyond the design that motivated it. An independent contributor selected a recorded engineering question on a different licensed RTL component. The SHA-256 of the six-entry checksum manifest is `562dd967d775dc01403912a092b25d25bb0ec532a0eded76bb57652c79cb585c`. The contributor reported no policy search, diagnosis or optimization before sealing it. This commit fixes the algorithm before the planner author reads those files. This is not external blinding.

## What to compare

Keep the supplied contract, signal mapping, window, stimulus, prices and primary question. Start with diagnosis on the visible channels only. Where a menu of extra channels is present, offer their known cells at unit price. Keep hidden signals, unknown values and omitted positions out of that menu. Only the primary bits and availability pattern restrict the ordinary planning problem. The retrospective comparison may inspect the full reading vector while choosing policies.

Record the initial answer before any retuning, including CLI errors and proof limits. Use the default 100,000-node native search limit and 120 seconds per analysis or external check. For a decisive policy, compare the controller's result to an independent analysis of the supplied RTL over every feasible binary history if tractable. Check each proposed policy on every matching history. Compare the cost here and the guaranteed maximum to direct enumeration or dynamic programming without a synthetic question. Retain a tie, a single policy, an ambiguous result or a failure. Replay checked bundles and recheck the original recording after any changes.

## Development case

The [CORE-V example](../../integration/event_queue/README.md) motivated this method. A policy minimizing worst-case cost uses four readings on this recording. The incident-specific two-reading shortcut may need seven elsewhere. The [native comparison](https://github.com/nazeeh111/WireWitness/actions/runs/53220681243) includes the initial policy and the alternative policies, the same ten real measurements and negative controls. The finite adversary is checked by the host. Rattle checks the real witnesses and policy equivalence. The transfer to a two-budget bound is a separate mathematical statement.
