# Minimum sender inputs at a fixed message width

[Lib.antt](Lib.antt) proves the rule used by [sender support replay](../../src/wirewitness/channel_support.py). A legal row supplies the sender's Boolean pins, the receiver's side information and the required event vector. Choose a finite list of pins. The sender can be any deterministic function of those values. The receiver can be any deterministic function of the message and its side information. Both operate on the same sample. Fix the message alphabet throughout the comparison.

## Why a cut gives one clause

Two rows with equal receiver information and different events must send different messages. `raw-clause` requires a selected pin where their sender words differ.

Group sender words into vertices. Each edge carries two actual conflicting rows, one at each endpoint. Pick one representative row per vertex. For every endpoint, compare its sender bits with its representative's bits. Take the **union** of all differences across all the edges.

If a selection misses that union, every endpoint has the same selected values as its representative. Color each vertex by the message sent on its representative row. Because the endpoints conflict, adjacent vertices have different colors. This is `quotient-coloring`. If no coloring exists in the message alphabet, `support-clause` proves that every exact implementation hits the union.

One hit suffices for this clause. With conflicts 0–1, 0–2 and 5–10, the quotient groups [0], [1,5], [2,10] form a triangle. The union is 1100 in binary. At one message bit, 0111 and 1011 both work. Requiring hits in both nonsingleton groups would exclude both [optimal choices](../../tests/test_support_theory.py).

`widen-clause` allows extra differences from other words in a group. A wider mask is a weaker requirement. `minimum-support` needs both an exact implementation and a bound proving that any pin list hitting all retained clauses is at least as long. Hitting the clauses alone does not guarantee an encoder exists.

## Finite cross-check

Run `python3 tests/check_support.py` from the checkout root. The [reference](../../tests/check_support.py) enumerates partitions of two sender alphabets, up to a permutation of color labels. Across all 33,792 simple graphs it compares the proposed width and number of local pins with the minimum over all partitions and pin masks. It also checks noncolorability without fixed labels for every lifted quotient and tests each necessary clause against all feasible masks. The [recorded counts](exhaustive.json) include 2,026 quotient cuts. In 835 cuts multiple groups vary. These are finite host checks, distinct from the AnTT proof.

## AXIS

The [16 saved rows](../../docs/evidence/channel/axis/bundle/channel.json) supply a concrete proof with Boolean messages. The quotient [0], [2,3], [6] has three edges witnessed by row pairs (1,7), (4,12) and (2,12), indexed from zero. The middle group uses word 3 on one edge and word 2 on another. Their only differing bit is T. The triangle cannot be colored with two messages, so T is required. Raw conflicts on (4,12) and (10,12) require S and V. The proof checks all shorter lists, including repetitions, and checks a working three-input encoder and decoder on every row.

For this instance AnTT proves the graph obstruction and cover bound directly. The [test](../../tests/test_support_theory.py) checks the transcription against the saved rows. General replay must separately establish that quotient edges have real witnesses, the graph has no coloring even before choosing fixed clique labels, and the cover bound applies. Python projection, integer masks, color normalization, Boolean translation, native SAT certificates and RTL extraction are outside this library.
