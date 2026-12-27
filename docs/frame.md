# Rattle certificate framing

Each batch starts with `771` and a question count. [The parser](../kernel/src/main.rt) also accepts discovery requests. The [quotation tool](../tools/quote.py) accepts only replayable questions in canonical form. Preserve order when comparing the response with `proof.json`.

Output descriptions below refer to `wirewitness-kernel`. The [silent companion](../replay/README.md) takes the same **closed** frames only. Its unsigned decimal numbers each need exactly one trailing space or LF. Leading zeroes are allowed. A zero process status accepts the observed input, one rejects it and two indicates a read error. Use `ww replay file.ww` for the standalone check and `ww verify` for project binding.

## Model-bound price frame

This extends the 771 batch. Existing Boolean frames and nonzero-width
integer-dual frames keep their original grammar. The first two zero words
are a previously rejected prefix. All words are unsigned decimal x86-64
usize. Canonical transcripts use one space between words, one question per
line and a final newline. Success emits a single zero for this question.
Check the final CLOSED and exit status zero for the entire batch.

    0 0 width count claim n ng
    (a b)                         repeated ng times
    legal event
    taps                          free observations
    taps                          repeated width times in action order
    row                           remaining prices after all debits
    (amount row bad clear)        repeated count times, last debit first

- width and count are each 1 to 512. n includes the two fixed seeds at
  offsets 0 and 1. n >= 2. ng may be zero. Gate j (zero-based) adds wire
  n+j = NAND(a,b) and operands must be less than n+j. Every legal, event
  and observation index must be less than n+ng.
- taps is a length from 0 to 32768 followed by that many wire indices.
  Action groups appear in natural action order. The order of ports within
  each group must be consistent across both runs, which share the graph.
- row is width pairs of (price, marked) in REVERSE action order. The last
  row first carries terminal prices and zero marks. Each row following an
  amount carries the prices BEFORE this debit and the marks of the current
  collision. Marks are bits. The debit is charged to every marked action.
- bad and clear have exactly n bits each with no length prefix. Both must
  begin with 0 1, witness legal and have true and false events respectively.
  Free observations and each unmarked group must match. A marked group can
  agree without invalidating the lower bound. Giving an exact difference mask
  remains a requirement of full host replay via a separate Boolean question.
- The mathematical claim covers all plans and all deterministic alarms
  reading exactly the selected groups plus free observations. It depends
  on the given NAND graph, legal and event endpoints, input arity, candidate
  groups and initial prices. The front end and parser bind those to the
  engineering question. It says nothing about upper bounds or hardware.

A one-variable example with legal wire 1, event wire 2, no free taps, one
group exposing wire 2 at price 7, and one supporting pair is

    771 1
    0 0 1 1 7 3 0 1 2 0 1 2 0 0 7 7 1 0 1 1 0 1 0

## Model-bound hidden frame

A second extension to 771 uses a zero width to distinguish impossibility
from pricing. No rows and no claim are involved. Include the entire available
word, including the union of all offered probes, in taps.

    0 0 0 n ng
    (a b)                         repeated ng times
    legal event taps bad clear

Taps, bad and clear use the same grammar as above, including exact arity,
fixed constants, the 32768 port limit and shared wire indices. Success
prints one zero. An example hides wire 2 behind constant wire 0.

    771 1
    0 0 0 3 0 1 2 1 0 0 1 1 0 1 0

## Single-model optimum

The reserved marker 513 is larger than the maximum width in a price frame. This question checks an actual selected detector and the price lower bound on the same model. Read [the theorem](../kernel/specs/Lib.antt) and [what it guarantees](verification.md#one-theorem-for-the-detector-and-its-price) before interpreting a transcript.

    0 0 513 width count claim
    n ng (a b)*ng legal event
    free_taps group_taps*width
    terminal_row (amount before_row bad_bits clear_bits)*count
    selected_bit*width
    detector_ng (a b)*detector_ng detector_root
    mode payload

Line breaks are for readability. Each real question occupies one line. The model, observations, terminal row and debits use the [price format](#model-bound-price-frame). Both the number of actions and the number of debits can range from zero to 512. The input count `n` includes the two fixed constants, and ranges from 2 to 65,536. A price of zero takes zero debits and still requires the terminal row, which supplies all offered prices. Only a width of zero makes that row empty. A positive claim requires at least one action and one debit.

The selection bits occur in **natural action order**. The detector gets a new address space. Slots 0 and 1 are false and true. The free taps follow, then every occurrence of each selected group's ports in order, including duplicates. Every detector gate may read only earlier slots. The detector root can be a port, a constant or a gate. Even a numerically identical slot in the original circuit gives the detector no direct access to it.

- Mode 0 carries a replay tree. A zero encodes a leaf. A one followed by an input index and two subtrees encodes a split on a source input, low branch first. Depth is at most 512.
- Mode 1 carries `fuel order_length index*order_length`. Up to 512 priorities can name source inputs from 2 through `n−1`. Discovery skips already fixed inputs. Fuel counts visited nodes, including leaves. A missing useful index or a finite budget can prevent a proof.

For example the single price-seven group from the price frame buys the event wire itself. The detector reads the first purchased bit in its own slot 2. The tree branches on source slot 2.

    771 1
    0 0 513 1 1 7 3 0 1 2 0 1 2 0 0 7 7 1 0 1 1 0 1 0 1 0 2 0 1 2 0 0

The kernel emits the accepted tree, followed at the end of the batch by `CLOSED`. Both that marker and successful exit are required. A discovery request that exhausts fuel emits `FUEL` and fails. Discard partial output.

## Joint proof with a shared gate prefix

Replace `0 0 513` by `0 0 514 cut` to evaluate the first `cut` source gates
before the first split. The rest of the frame uses the same grammar.
The cut must include at least one gate and may consume the entire graph.
Replay splits may name wires from 0 through `n + cut − 1`. Discovery priorities
start at 2 and have the same upper bound.

For example, let wire 2 be x, wire 3 be !x, and wire 4 be !(!x). Buy wire 3
at cost one and invert it to detect wire 4. The proof splits on wire 3.
The detector reads the purchase in its own slot 2.

    771 1
    0 0 514 1 1 1 1 3 2 2 2 3 3 1 4 0 1 3 0 0 1 1 1 0 1 1 0 1 0 1 1 2 2 3 0 1 3 0 0

The two price witnesses still give three primary bits each. The checker
runs the **complete** graph on them. For the detector, it computes the prefix
rails itself and checks the suffix under every branch. A split creates no
new signal in the purchase. [`prefix-optimal-sound`](../kernel/specs/Lib.antt)
proves the same full-graph optimum as marker 513. Dropping correlations
between prefix wires can prevent the checker from closing a true claim.

## Many rows on a single circuit

Tag 515 checks concrete inputs against one shared NAND graph. The output must be false on **every supplied row**. Missing rows say nothing about the circuit.

    0 0 515 n ng (a b)*ng root k (bit*n)*k

Each operand addresses a preceding wire. There are 2–65,536 starting wires and at most 16,777,214 gates. The root must lie in the graph. There are 1–16,384 rows, each starting with `0 1` and containing exactly n binary words. The product k × (n + ng) must be at most 16,777,216. Success prints a single zero.

In this example the two gates implement AND of inputs 2 and 3. The rows supply 00, 01 and 10. Replacing the final zero with one makes the last row fail.

    771 1
    0 0 515 4 2 2 3 4 4 5 3 0 1 0 0 0 1 0 1 0 1 1 0

The Rattle contracts for `input_bits`, `matrix_rows` and `matrix` specify the consumed natural-number words and the result of graph evaluation. [`singleton-matrix`](../kernel/specs/Lib.antt) links the successful batch and question contracts for one uniformly sized matrix, including an empty remaining stack. Selection of the tag in the unconfined dispatcher is an explicit premise. The theorem does not verify byte parsing, process output or coverage of the rows selected by the caller. [Scheduled monitors](verification.md#scheduled-observers-and-their-actual-roms) give one application. Use the scheduled quotation tool for those examples. The ordinary Boolean quotation tool does not decode tag 515.

## Boolean questions

    n seed*n ng (a b)*ng root mode payload

Here `n` is positive. Seeds 0, 1 and 2 denote false, true and unknown. Each gate appends a NAND with two earlier operands. A closed tree establishes that the root is false for every admitted seed vector. Mode 0 uses the same tree grammar as the joint question. Mode 1 takes just the fuel and uses the first unfixed seed at each split, with at most 512 free seeds.

## Proof structure

`Inputs` checks the vector length and both fixed constants. `run` extends
the exact Boolean vector in topological order. `reads` selects complete
ordered words, including all samples in a retained probe history.
`observe` prefixes the freely available word to a list of the purchased
words. Duplicated samples are allowed.

`distinguished` proves by structural recursion on groups and the plan that
different purchased observations require at least one selected mark.
`collision-hit` derives that difference for every alarm returning the
specified event value on every legal input. `witnessed-hits` iterates over
the actual debit list. `bound-sound` applies `dual-sound` to this proof,
eliminating its previous external assumption that the classifier must hit
every row. The native `bound-returns` proof extracts both premises from the
same branch of the Rattle function.

For a hidden question, `hidden-sound` specializes `collision-hit` to no
paid groups. Splitting the empty row is false, so no alarm on the complete
available word is exact. This theorem does not require a price argument.
