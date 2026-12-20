"""Quote the four-state, four-bit AXI scan table into finite AnTT terms.

The only proof search here is calculation of intermediate masks and ranks.
Every intermediate value must satisfy a single-clock equation by reduction
in AnTT. No branch in the Python calculation decides a theorem.
"""

from __future__ import annotations


def expect(ok, reason):
    if not ok:
        raise ValueError(reason)


def bit(value):
    expect(type(value) is int and value in (0, 1), "Expected a bit")
    return "true" if value else "false"


def bits(value, width):
    expect(type(value) is int and 0 <= value < 1 << width, "Word out of range")
    return "(" + ", ".join(bit((value >> j) & 1) for j in range(width)) + ")"


def natural(value):
    expect(type(value) is int and 0 <= value <= 8, "Invalid local rank")
    return "(suc " * value + "zero" + ")" * value


def verdict(name, delay):
    if name in ("clear", "failure"):
        return "(certain " + bit(int(name == "failure")) + " " + natural(delay) + ")"
    return {"ambiguous": "ambiguous", "inconsistent": "contradiction"}[name]


def machine(moves, initial):
    expect(
        len(moves) == 16
        and all(
            isinstance(row, list)
            and len(row) == 5
            and all(type(x) is int for x in row)
            and (row[0], row[4]) == divmod(i, 4)
            for i, row in enumerate(moves)
        ),
        "Expected one edge for each AXI source and drive",
    )
    body = []
    for i, (s, w, b, d, _) in enumerate(moves):
        index = f"suc id-{i - 1}" if i else "zero"
        body.extend(
            [
                f"abbrev axi-{i} : Row Control Bus",
                f"axi-{i} = ({bits(s, 2)}, {bits(w, 4)}, {bit(b)}, {bits(d, 2)})",
                f"abbrev id-{i} : ℕ",
                f"id-{i} = {index}",
                "",
            ]
        )
    body.extend(["abbrev pub axi : Seq (Row Control Bus)", "axi ="])
    for i in range(16):
        body.append(f"    axi-{i} ∷")
    body.extend(
        [
            "    []",
            "",
            "abbrev pub start-axi : Mask Control",
            "start-axi = four " + " ".join(bit((initial >> j) & 1) for j in range(4)),
        ]
    )
    for i in range(16):
        proof = "(inl refl)"
        for _ in range(i):
            proof = f"(inr {proof})"
        body.extend(["", f"listed-{i} : Listed axi-{i} axi", f"listed-{i} = {proof}"])
    return "\n".join(body)


def vectors(moves, initial, samples):
    # Untrusted proposals. Transition t inspects the pre-edge word.
    matching = [
        [(s, b, d) for s, w, b, d, _ in moves if (w & mask) == value] for mask, value in samples
    ]
    n = len(samples)
    front = [[initial >> s & 1 for s in range(4)]]
    for rows in matching:
        image = [0] * 4
        for s, b, d in rows:
            image[d] |= front[-1][s]
        front.append(image)
    ranks = [None] * n + [[0] * 4]
    ends = [None] * n
    for i in reversed(range(n)):
        rank = ranks[i] = [0] * 4
        tail = ends[i] = [0] * 2
        for s, b, d in matching[i]:
            h = 1 + ranks[i + 1][d]
            rank[s] = max(rank[s], h)
            if front[i][s]:
                tail[b] = max(tail[b], h)
    return front, ranks, ends


def quote(name, moves, initial, samples, reports, conflict=None):
    expect(name in ("refill", "empty", "unresolved", "conflict"), "Unknown case")
    expect(type(initial) is int and 0 < initial < 16, "Invalid reset image")
    front, ranks, guesses = vectors(moves, initial, samples)
    n = len(samples)
    expect(len(reports) == n == 8, "Expected eight samples")
    out = []

    def define(key, typ, body, *, public=False):
        out.append(f"abbrev {'pub ' if public else ''}{name}-{key} : {typ}\n{name}-{key} = {body}")

    for i in range(n + 1):
        define(f"m{i}", "Mask Control", "four " + " ".join(map(bit, front[i])))
        define(
            f"k{i}",
            "Control → ℕ",
            "empty-rank" if i == n else "four " + " ".join(map(natural, ranks[i])),
        )
    for i, ((mask, value), row) in enumerate(zip(samples, reports, strict=True)):
        define(f"w{i}", "Sample", f"({bits(mask, 4)}, {bits(value, 4)})")
        now = verdict(row["online"], 0)
        final = verdict(row["verdict"], int(row["delay"]) if row["delay"] else None)
        # On incompatible captures the CSV leaves both ends empty. Propose
        # local ranks for these rows and require AnTT to check them as well.
        z, o = (
            guesses[i]
            if row["verdict"] == "inconsistent"
            else (int(row["clear_end"]) - i, int(row["failure_end"]) - i)
        )
        define(f"a{i}", "Answer", f"({now}, {final}, {natural(z)}, {natural(o)})")
    define(f"xs{n}", "Seq Sample", "[]")
    define(f"ys{n}", "Seq Answer", "[]")
    for i in reversed(range(n)):
        define(f"xs{i}", "Seq Sample", f"{name}-w{i} ∷ {name}-xs{i + 1}")
        define(f"ys{i}", "Seq Answer", f"{name}-a{i} ∷ {name}-ys{i + 1}")
    define("samples", "Seq Sample", name + "-xs0", public=True)
    define("answers", "Seq Answer", name + "-ys0", public=True)
    for i in reversed(range(n + 1)):
        key = f"{name}-link{i}"
        signature = f"{key} : Checked axi start-axi {name}-m{i} {name}-xs{i} {name}-k{i} {name}-ys{i}"
        if i == n:
            body = f"{key} = finish axi start-axi {name}-m{n}"
        else:
            body = f"""{key} = link axi start-axi {name}-m{i} {name}-m{i + 1}
    {name}-w{i} {name}-xs{i + 1} {name}-k{i} {name}-k{i + 1} {name}-a{i} {name}-ys{i + 1}
    (refl, refl, refl, refl) (refl, refl, refl, refl) refl refl refl refl {name}-link{i + 1}"""
        out.append(signature + "\n" + body)
    out.append(f"""pub {name}-timeline : Timeline axi start-axi {name}-samples {name}-answers
{name}-timeline = certify axi start-axi {name}-samples {name}-k0 {name}-answers {name}-link0""")
    target = reports[2]
    answer = verdict(target["verdict"], int(target["delay"]) if target["delay"] else None)
    out.append(f"""pub {name}-focus : Valid
    (possible axi masked start-axi ({name}-w1 ∷ {name}-w0 ∷ []) {name}-w2 {name}-xs3)
    (size {name}-xs3) {answer}
{name}-focus = {name}-timeline.0.1.1.0""")
    end = natural(n if conflict is None else conflict)
    out.append(f"""pub {name}-boundary : Boundary axi start-axi {name}-w0 {name}-xs1 {end}
{name}-boundary = boundary axi start-axi {name}-w0 {name}-xs1 {name}-a0 {name}-ys1
    {end} {name}-timeline refl""")
    return "\n\n".join(out)


def opposition(name, detail, focus):
    """Quote both actual row sequences as paths meeting the same prefix."""
    n = detail["end"]
    expect(
        type(n) is int and 3 <= n <= 8 and detail["target"] == 2 and focus["opposed_through"] == n - 1,
        "Malformed opposition prefix",
    )
    k = n - 3

    def path(ids):
        expect(
            isinstance(ids, list)
            and len(ids) == n
            and all(type(i) is int and 0 <= i < 16 for i in ids),
            "Invalid AXI move index",
        )

        def edge(i):
            return f"axi-{i}, (listed-{i}, refl), refl"

        before = f"({edge(ids[1])}, ({edge(ids[0])}, refl))"
        after = "tt"
        match = "tt"
        for i in reversed(ids[3:]):
            after = f"({edge(i)}, {after})"
            match = f"(refl, {match})"
        terms = "(" + "".join(f"id-{i} ∷ " for i in ids) + "[])"
        proof = f"(({edge(ids[2])}, {before}, {after}),\n     refl, refl, refl, {match})"
        return terms, proof

    left, clear = path(detail["clear"])
    right, failure = path(detail["failure"])
    bound = "(suc-le-suc " * k + "zero-le" + ")" * k
    if focus["verdict"] == "ambiguous":
        latest = "λ d later fits both. absurd (not-le_of_lt later fits)"
    else:
        event = bit(int(focus["verdict"] == "failure"))
        latest = f"""λ d later fits. clash
         (possible axi masked start-axi ({name}-w1 ∷ {name}-w0 ∷ []) {name}-w2 {name}-xs3)
         d {event} ({name}-focus.2 d later fits)"""
    return f"""pub {name}-opposition : Opposition axi start-axi
    {name}-w0 {name}-w1 {name}-w2 {name}-xs3 {natural(k)}
    {left}
    {right}
{name}-opposition =
    ({bound},
     {clear},
     {failure},
     {latest})"""


def advice(name, detail, focus, labels):
    """Quote the full recommendation list in each compatible AXI fixture."""
    final = focus["opposed_through"]
    count = focus["single_reads"]
    offers = focus["nearest"]
    expect(
        name in ("refill", "empty", "unresolved")
        and type(final) is int
        and 2 <= final < 8
        and type(count) is int
        and isinstance(offers, list)
        and count == len(offers) <= final + 1,
        "Expected the full list of AXI recommendations",
    )
    expect(
        type(detail["single_reads"]) is int and detail["single_reads"] == count,
        "Different number of AXI recommendations",
    )
    targets = []
    pins = ("m-ready", "m-valid", "s-ready", "s-valid")
    choices = ["complete"] * (final + 1)
    cells = ["refl"] * (final + 1)
    previous = -1
    for offer in offers:
        expect(
            isinstance(offer, dict) and set(offer) == {"sample", "signal", "failure_if"},
            "Malformed AXI recommendation",
        )
        i = offer["sample"]
        expect(type(i) is int and previous < i <= final, "Unexpected AXI reading order")
        j = labels.index(offer["signal"])
        targets.append({"pin": j, "sample": i, "failure_if": offer["failure_if"]})
        pin = pins[j]
        choices[i] = f"ask {natural(i)} {pin} {bit(offer['failure_if'])}"
        cells[i] = "(refl, refl, refl)"
        previous = i
    # Equality of integers alone would admit JSON true and false as 1 and 0.
    expect(
        isinstance(detail["nearest"], list)
        and detail["nearest"] == targets
        and all(type(v) is int for item in detail["nearest"] for v in item.values()),
        "AXI recommendations differ between the report and the scan",
    )
    steps = " ∷\n    ".join(choices)
    proof = "tt"
    for cell in reversed(cells):
        proof = f"({cell}, {proof})"
    return f"""abbrev {name}-marked : Seq (Slot Sample)
{name}-marked = marked ({name}-w1 ∷ {name}-w0 ∷ []) {name}-w2 (take {natural(final - 2)} {name}-xs3)

abbrev pub {name}-requests : Seq Selection
{name}-requests =
    {steps} ∷ []

pub {name}-advice :
    (requested {name}-requests ≡ {natural(count)}) ×
    Plan axi start-axi [] {name}-marked {name}-requests
{name}-advice =
    (refl, approve axi start-axi [] {name}-marked {name}-requests
        {proof})"""
