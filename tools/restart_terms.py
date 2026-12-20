"""Quote generated table or arithmetic monitor logic and shared reset behavior."""

from __future__ import annotations

import re
from collections import deque

import arithmetic_terms
from stream_terms import boolean, each, expect

# The streaming quotation admits at most 32 pins and 24 memory states.
CASE = re.compile(
    r"            ([0-9]{1,2})'d([0-9]{1,12}): \{decision, next_state\} = ([0-9]{1,2})'d([0-9]{1,2});"
)


def read_header(model, data, terms):
    """Accept the generated module ports and common probe metadata."""
    expect(model["plan"]["selected"] is not None, "The project has no monitor")
    expect(model.get("async_clear", True) is True, "Invalid reset metadata")
    pulse = "async_clear" in model
    expect(not pulse or len(terms.initial) == 1, "Expected one asynchronous reset image")
    menu = model["menu"]
    mask = menu["free"]
    for group in model["plan"]["selected"]:
        mask |= menu["groups"][group]
    names = [name for i, name in enumerate(menu["signals"]) if mask >> i & 1]
    expect(all(isinstance(n, str) and n.splitlines() == [n] for n in names), "Bad pin name")
    width = max(1, len(names))
    # Keep the emitter's LF boundaries, especially at line comments.
    expect(data.endswith(b"\n"), "Incomplete monitor")
    lines = data[:-1].decode("utf-8").split("\n")
    prefix = [
        "// Sample immediately before each rising edge. Assert clear with the DUT reset.",
        "// The observer needs every active clock from reset, including idle clocks.",
    ]
    if pulse:
        prefix.append("// Active-high asynchronous clear. Observe recovery and removal constraints.")
    prefix.extend(f"// probe[{i}] = {name}" for i, name in enumerate(names))
    prefix.extend(
        f"""module ww_monitor (
    input wire clk, clear,
    input wire [{width - 1}:0] probe,
    output wire valid, alarm,
    output reg sticky
);""".splitlines()
    )
    expect(lines[: len(prefix)] == prefix, "Unexpected monitor interface or pin order")
    return lines[len(prefix) :], len(names), pulse


def read_cases(lines, table, pins, pulse):
    """Decode the two concatenations in each generated case item."""
    width = max(1, pins)
    mem = max(1, (len(table) - 1).bit_length())
    probe = "probe" if pins else "1'b0"
    sense = " or posedge clear" if pulse else ""
    prefix = f"""    reg [{mem - 1}:0] ww_memory, next_state;
    reg decision;
    assign valid = !clear;
    assign alarm = valid && decision;
    always @* begin
        case ({{ww_memory, {probe}}})""".splitlines()
    suffix = f"""            default: {{decision, next_state}} = 0;
        endcase
    end
    always @(posedge clk{sense}) begin
        if (clear) begin
            ww_memory <= 0;
            sticky <= 0;
        end else begin
            ww_memory <= next_state;
            if (decision) sticky <= 1;
        end
    end
endmodule""".splitlines()
    expect(
        lines[: len(prefix)] == prefix and lines[-len(suffix) :] == suffix,
        "Unexpected monitor template, pin order or reset sensitivity",
    )
    cells = {}
    for item in lines[len(prefix) : -len(suffix)]:
        match = CASE.fullmatch(item)
        expect(match, "Unexpected streaming case item")
        a, address, b, packed = map(int, match.groups())
        expect(
            match.groups() == tuple(map(str, (a, address, b, packed))),
            "Noncanonical streaming case item",
        )
        code, word = divmod(address, 1 << width)
        bit, following = divmod(packed, 1 << mem)
        expect(
            (a, b) == (width + mem, 1 + mem)
            and code < len(table)
            and word < (1 << pins)
            and bit <= 1
            and following < len(table)
            and (code, word) not in cells,
            "Invalid streaming case width, address or result",
        )
        cells[code, word] = bit, following
    required = {(i, word) for i, row in enumerate(table) for word, _, _ in row}
    expect(set(cells) == required, "Missing or unexpected streaming rule")
    return cells


def quote_cases(terms, table, cells):
    terms.add("\nabbrev pub emitted-case : Code → Reading → Bool × Code")
    proofs = []
    for i in range(len(table)):
        for word in terms.letters:
            event, target = cells.get((i, word), (0, 0))
            terms.add(f"emitted-case m{i} r{word} = ({boolean(event)}, m{target})")
            proofs.append(f"case-agreement m{i} r{word} = refl")
    terms.add("""
pub case-agreement : (m : Code) (w : Reading) →
    emitted-case m w ≡ (report m w, advance-code m w)""")
    terms.source.extend(proofs)


def extend(terms, model, monitor):
    lines, pins, pulse = read_header(model, monitor, terms)
    table = model["machine"]["table"]
    mode = boolean(int(pulse))
    arithmetic = "recurrence" in model
    if arithmetic:
        arithmetic_terms.quote(terms, model, lines, pins, pulse)
        # Only the witness search uses this map. Each path is proved on the
        # register implementation, including the missing-clear mutation.
        cells = {(i, w): (b, q) for i, row in enumerate(table) for w, b, q in row}
    else:
        cells = read_cases(lines, table, pins, pulse)
        quote_cases(terms, table, cells)
    moves = sum(map(len, model["machine"]["support"]))
    checks = each([f"move{i}" for i in range(moves)])
    sim = f"(simulation-table boot tick admit visible flag machine rows initial-row {checks})"
    if arithmetic:
        memory = "Rank"
        observer = "encoded-machine represented"
        wrapper = "arithmetic-wrapper (encode m0) register"
        step = "arithmetic-step (encode m0) register " + mode + " (λ q w i. (all-codes q w true i).1)"
        interface = "encoded-machine"
        base = "boot tick admit visible flag machine related encode"
        terms.add(f"""
abbrev represented : Control × Rank → Type 0
represented = Represented {base}""")
        sim = f"(encoded-simulation {base} encoded-machine {sim} refl case-agreement)"
    else:
        memory = "Code"
        observer = "machine related"
        wrapper = "wrapper m0 emitted-case"
        step = f"table-step machine emitted-case {mode} case-agreement"
        interface = "machine"
    args = f"boot tick admit visible exported flag {observer} {mode}"
    terms.add(f"""
abbrev pub exported : Interface ({memory} × Bool) {memory} Reading
exported = {wrapper} {mode}

pub monitor-step : StepCheck {interface} exported {mode}
monitor-step = {step}

pub monitor-restarts : RestartExact {args}
monitor-restarts = restart-sound {args}
    {sim}
    monitor-step

pub sampled-rearm : (p : Schedule Control Drive ({memory} × Bool)) (u : Drive) →
    Reports {args} (reset-clock p u)
sampled-rearm p u = monitor-restarts (reset-clock p u) (tt, tt)""")
    terms.add(f"""
pub sticky-latest : (p : Schedule Control Drive ({memory} × Bool)) →
    Armed boot tick admit {mode} p →
    (exported.sticky (hardware boot tick admit visible exported p) ≡ true) ↔
    ((n : ℕ) × Latest boot tick admit flag p n ×
        ((j : ℕ) → Latest boot tick admit flag p j → n ≡ j))
sticky-latest p ok =
    let rule = (monitor-restarts p ok).0.2 in
    (λ h. let x = rule.0 h in (x.0, x.1,
            λ j. latest-unique boot tick admit flag p x.0 j x.1),
     λ x. rule.1 (x.0, x.1))

pub continuous-monitor : EveryInstant boot tick admit {mode} visible exported flag {observer}
continuous-monitor = indefinite boot tick admit {mode} visible exported flag {observer}
    monitor-step monitor-restarts""")
    terms.claims.extend(
        [
            "case-agreement",
            "monitor-step",
            "monitor-restarts",
            "sampled-rearm",
            "sticky-latest",
            "continuous-monitor",
        ]
    )
    if pulse:
        terms.add(f"""
pub pulse-rearm : (p : Schedule Control Drive ({memory} × Bool)) (u : Drive) →
    Reports {args} (reset-pulse p u)
pulse-rearm p u = monitor-restarts (reset-pulse p u) (refl, tt)""")
        terms.claims.append("pulse-rearm")

        pulse_controls(terms, cells, arithmetic)


def pulse_controls(terms, cells, arithmetic):
    """Find concrete contrasting pulses. The kernel checks every reported path."""
    start = terms.initial[0]
    queue = deque([(start, 0, (), None)])
    seen = {(start, 0, False)}
    found = set()

    def push(state, code, path, cut):
        key = state, code, cut is not None
        if key not in seen:
            seen.add(key)
            queue.append((state, code, path, cut))

    while queue and len(found) < 2:
        state, code, path, cut = queue.popleft()
        # Model the mutation that drops the pulse from the monitor only.
        if cut is None:
            push(start, code, path, len(path))
        for e in terms.out[state]:
            _, _, event, dest, _ = terms.edges[e]
            alarm, after = cells.get((code, terms.signals[e]), (0, 0))
            drive = terms.drives[e]
            if cut is not None and alarm != event and event not in found:
                found.add(event)
                quote_control(terms, path[:cut], path[cut:], drive, event, arithmetic)
            push(dest, after, (*path, drive), cut)


def quote_control(terms, first, second, drive, event, arithmetic):
    """Quote the pre-pulse path, the shared reset and the active suffix."""
    name = "missed-event" if event else "spurious-alarm"

    def clocks(origin, steps):
        enabled = "tt"
        for d in steps:
            origin = f"run-clock ({origin}) u{d}"
            enabled = f"({enabled}, refl)"
        return origin, enabled

    memory = "Rank" if arithmetic else "Code"
    stale_wrapper = (
        "arithmetic-wrapper (encode m0) register" if arithmetic else "wrapper m0 emitted-case"
    )
    start = "encode m0" if arithmetic else "m0"
    launch, prior = clocks(f"startup s0 ({start}, false) u0", first)
    run, enabled = clocks(f"reset-pulse {name}-before u0", second)
    q = f"{name}-after"
    plant = f"(present-state boot tick admit {q}) u{drive}"
    edge = "sample-edge boot tick admit visible"
    stale = f"{edge} ({stale_wrapper} false) {q} u{drive}"
    value = boolean(event)
    terms.add(f"""
abbrev {name}-before : Schedule Control Drive ({memory} × Bool)
{name}-before = {launch}

abbrev {q} : Schedule Control Drive ({memory} × Bool)
{q} = {run}

pub {name} :
    Armed boot tick admit true {name}-before ×
    Armed boot tick admit true {q} ×
    (admit {plant} ≡ true) × (flag {plant} ≡ {value}) ×
    (({edge} exported {q} u{drive}).1 ≡ {value}) ×
    (({stale}).0 ≡ true) × (({stale}).1 ≡ {boolean(1 - event)})
{name} =
    let ready : Armed boot tick admit true {q} = (refl, {enabled}) in
    ((tt, {prior}), ready, refl, refl,
     ((monitor-restarts {q} ready).1 u{drive} refl).1, refl, refl)""")
    terms.claims.append(name)
