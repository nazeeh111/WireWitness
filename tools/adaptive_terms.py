"""Render a finite adversary as a proof about every adaptive NAND policy.

All external numbers are checked before being written as syntax. The generator
only lays out terms. AnTT checks input legality, every event and query result,
opposition, child restrictions, and the arithmetic of each reply.
"""

from __future__ import annotations

from collections.abc import Sequence

_IMPORTS = """from std.Bool use cond
from std.Logic use inl, inr, ◌⊎◌
from std.Path use subst
"""


def _nat(n, size=None):
    if type(n) is not int or n < 0 or (size is not None and n >= size):
        raise ValueError("Natural number or index is out of range")
    return n


def _bit(b):
    if type(b) not in (int, bool) or b not in (0, 1):
        raise ValueError("Expected a bit")
    return "true" if b else "false"


def _seq(entries):
    return "(" + " ∷ ".join([*entries, "[]"]) + ")"


def _each(entries):
    return "".join(f"({entry}, " for entry in entries) + "tt" + ")" * len(entries)


def _member(offset):
    return "(inr " * offset + "(inl refl)" + ")" * offset


def adaptive_document(kernel_source: str, theory_source: str, **kwargs) -> str:
    """Assemble one source module using the model-bound NAND specification."""
    return _IMPORTS + kernel_source + "\n" + theory_source + "\n" + adaptive_terms(**kwargs)


def adaptive_terms(
    *,
    ninputs: int,
    gates: Sequence[tuple[int, int]],
    legal: int,
    event: int,
    queries: Sequence[tuple[int, int]],
    rows: Sequence[tuple[Sequence[int], int, Sequence[int]]],
    nodes: Sequence[dict],
    claim: int,
    tree=None,
) -> str:
    """Quote the menu, checked rows, postorder DAG and universal cost theorem.

    Each query is (wire, price). Rows are (inputs, event, answers). Inputs
    include the fixed false and true wires. Legal must include the VCD facts.
    DAG nodes contain increasing row indices, a positive bound and triples
    (query index, adversarial bit, earlier child index) for affordable splits.
    Supply no rows or nodes for the unconditional zero lower bound.
    A supplied tree adds a direct exhaustive exactness and optimality proof.
    """
    if _nat(ninputs) < 2:
        raise ValueError("Missing fixed input pins")
    gates_text = _seq(
        f"({_nat(a, ninputs + i)}, {_nat(b, ninputs + i)})" for i, (a, b) in enumerate(gates)
    )
    width = ninputs + len(gates)
    _nat(legal, width)
    _nat(event, width)
    _nat(claim)
    if any(not _nat(p) for _, p in queries):
        raise ValueError("Query prices must be positive")
    menu = _seq(f"({_nat(w, width)}, {p})" for w, p in queries)
    circuit = f"{ninputs} adaptive-gates {legal} {event} adaptive-menu"
    out = [
        f"""
abbrev pub adaptive-gates : List Gate
adaptive-gates = {gates_text}

abbrev pub adaptive-menu : Menu
adaptive-menu = {menu}
"""
    ]
    if not claim and (rows or nodes):
        raise ValueError("Zero lower bound requires no evidence")
    if claim and not nodes:
        raise ValueError("Positive lower bound requires an adversary")

    for i, (inputs, label, answers) in enumerate(rows):
        if len(inputs) != ninputs or len(answers) != len(queries):
            raise ValueError("Wrong number of inputs or observations")
        out.append(
            f"""
abbrev sample{i} : Sample
sample{i} = ({_bit(label)}, {_seq(map(_bit, answers))})

realized{i} : Realized {circuit} sample{i}
realized{i} = ({_seq(map(_bit, inputs))}, (refl, refl, refl), refl, refl)
"""
        )

    for i, node in enumerate(nodes):
        c = _nat(node["bound"])
        indices = [_nat(r, len(rows)) for r in node["rows"]]
        if not c or sorted(set(indices)) != indices:
            raise ValueError("Invalid adversary bound or row order")
        positions = {r: j for j, r in enumerate(indices)}
        bad = next((r for r in indices if rows[r][1]), None)
        clear = next((r for r in indices if not rows[r][1]), None)
        if bad is None or clear is None:
            raise ValueError("Adversary needs two opposite events")
        answers = {}
        for q, b, child in node["answers"]:
            if _nat(q, len(queries)) in answers:
                raise ValueError("Duplicate adversary answer")
            answers[q] = (_bit(b), _nat(child, i))
        replies = []
        for q, (_, p) in enumerate(queries):
            bits = {rows[r][2][q] for r in indices}
            if c <= p:
                replies.append("(inl omega)")
            elif len(bits) == 1:
                checks = _each(["refl"] * len(indices))
                replies.append(f"(inr ({_bit(bits.pop())}, inl {checks}))")
            else:
                if q not in answers:
                    raise ValueError("Missing affordable split")
                b, j = answers.pop(q)
                child = nodes[j]
                if any(r not in positions for r in child["rows"]):
                    raise ValueError("Child contains a row outside its parent")
                checks = _each([f"({_member(positions[r])}, refl)" for r in child["rows"]])
                replies.append(
                    f"(inr ({b}, inr (rows{j}, {child['bound']}, omega, {checks}, bound{j})))"
                )
        if answers:
            raise ValueError("Unexpected adversary answer")
        out.append(
            f"""
abbrev rows{i} : List Sample
rows{i} = {_seq(f"sample{r}" for r in indices)}

replies{i} : Responses adaptive-menu rows{i} {c}
replies{i} = {_each(replies)}

bound{i} : SampleBound adaptive-menu rows{i} {c}
bound{i} = sample-bound adaptive-menu rows{i} {c}
    (sample{bad}, sample{clear}, {_member(positions[bad])}, {_member(positions[clear])}, refl, refl)
    replies{i}
"""
        )
    if claim:
        root = len(nodes) - 1
        if nodes[root]["bound"] != claim:
            raise ValueError("Root lower bound differs from the claim")
        checks = _each([f"realized{r}" for r in nodes[root]["rows"]])
        out.append(
            f"""
pub adaptive-witness : (t : Policy (Query adaptive-menu)) →
    AdaptiveExact {circuit} t → AdaptiveWitness {circuit} t {claim}
adaptive-witness = adaptive-sound {circuit} rows{root} {claim}
    {checks} bound{root}
"""
        )
        proof = f"witness-limit {circuit} t {claim} k (adaptive-witness t exact) limit"
    else:
        proof = "omega"
    out.append(
        f"""
pub adaptive-lower-bound : (t : Policy (Query adaptive-menu)) (k : ℕ) →
    AdaptiveExact {circuit} t → AdaptiveLimit {circuit} t k → {claim} ≤ k
adaptive-lower-bound t k exact limit = {proof}
"""
    )
    if tree is not None:
        out.append(_upper_terms(tree, ninputs, legal, event, queries, claim))
    return "".join(out)


def _pairs(xs):
    """Balanced product of 2^k proofs in lexicographic assignment order."""
    while len(xs) > 1:
        xs = [f"({x}, {y})" for x, y in zip(xs[::2], xs[1::2], strict=True)]
    return xs[0]


def _upper_terms(tree, ninputs, legal, event, queries, claim):
    # Guarded is checked by normalizing the original NAND circuit once
    # for each input. Limit only this optional exhaustive proof.
    if ninputs - 2 > 10:
        raise ValueError("Direct policy exactness is limited to 1,024 input assignments")
    nodes = 0

    def policy(node, depth=0):
        nonlocal nodes
        nodes += 1
        if nodes > 1023 or depth > 32:
            raise ValueError("Policy is too large for direct proof replay")
        if type(node) is bool:
            return f"(report {_bit(node)})", "tt"
        if type(node) not in (tuple, list) or len(node) != 3:
            raise ValueError("A policy node needs a query index and two children")
        q = _nat(node[0], len(queries))
        # The host stores low first. Policy.ask takes the true branch first.
        low, lo_check = policy(node[1], depth + 1)
        high, hi_check = policy(node[2], depth + 1)
        query = f"(({q}, {queries[q][1]}), {_member(q)})"
        return f"(ask {query} {high} {low})", f"(omega, {hi_check}, {lo_check})"

    body, fees = policy(tree)
    m = ninputs - 2
    circuit = f"adaptive-gates {legal} {event} adaptive-menu"
    args = f"{m} {circuit} adaptive-policy"
    full = f"{ninputs} {circuit}"
    text = [
        f"""
abbrev pub adaptive-policy : Policy (Query adaptive-menu)
adaptive-policy = {body}

pub adaptive-upper-bound : AdaptiveLimit {full} adaptive-policy {claim}
adaptive-upper-bound = guarded-limit {args} {claim}
    {fees}
"""
    ]
    # Small opaque lemmas bound the kernel work per declaration.
    suffix = min(m, 3)
    prefixes = []
    for idx in range(1 << (m - suffix)):
        prefix = [0, 1, *((idx >> k) & 1 for k in reversed(range(m - suffix)))]
        bits = " ∷ ".join([*map(_bit, prefix), "xs"])
        name = f"prefix{idx}"
        prefixes.append(name)
        text.append(
            f"""
{name} : AllSuffixes {suffix} (λ xs. Guarded {args} ({bits}))
{name} = {_pairs(["refl"] * (1 << suffix))}
"""
        )
    text.append(
        f"""
pub adaptive-exact : AdaptiveExact {full} adaptive-policy
adaptive-exact = guarded-exact {args}
    {_pairs(prefixes)}

pub adaptive-optimal :
    AdaptiveExact {full} adaptive-policy ×
    AdaptiveLimit {full} adaptive-policy {claim} ×
    ((t : Policy (Query adaptive-menu)) (k : ℕ) →
        AdaptiveExact {full} t → AdaptiveLimit {full} t k → {claim} ≤ k)
adaptive-optimal = (adaptive-exact, adaptive-upper-bound, adaptive-lower-bound)
"""
    )
    return "".join(text)
