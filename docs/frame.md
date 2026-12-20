# Rattle certificate framing

Each batch starts with `771` and a question count. [The parser](../kernel/src/main.rt) also accepts discovery requests. The [quotation tool](../tools/quote.py) accepts only replayable questions in canonical form. Preserve order when comparing the response with `proof.json`.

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
