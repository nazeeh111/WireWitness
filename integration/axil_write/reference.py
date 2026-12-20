"""Independent occupancy model and all-menu observer for the write controller."""

from collections import Counter, defaultdict, deque
from functools import reduce
from operator import or_

# The six low bits have project candidate order. AWREADY is always recorded.
WR, EN, BV, AV, WV, BR, FREE = (1 << i for i in range(7))
RESET = frozenset(range(4))


def step(s, u):
    # Slot occupancies A and W, pending response B, register enable R, timer.
    a, w, b, r = (s >> i & 1 for i in (5, 4, 3, 2))
    t = s & 3
    assert r == (a & w & (1 - b))
    av, wv, br, wait, ack = (u >> i & 1 for i in range(5))
    fresh = (1 - a) & av & (1 - w) & wv
    hit = fresh & b & (1 - br)
    pins = ((1 - a) << 6) | (br << 5) | (wv << 4) | (av << 3) | (b << 2) | (r << 1) | (1 - w)
    done = r & (ack or t == 0)
    next_a = (a | av) & (1 - done)
    next_w = (w | wv) & (1 - done)
    pending = done | (b & (1 - br))
    enabled = next_a & next_w & (1 - pending)
    timer = 3 if not a else max(0, t - (r & (1 - wait)))
    after = (next_a << 5) | (next_w << 4) | (pending << 3) | (enabled << 2) | timer
    return s, u, pins, hit, after


def run(state, inputs):
    trace = []
    for u in inputs:
        row = step(state, u)
        trace.append(row)
        state = row[-1]
    return trace


def paths():
    """Return each reachable state and drive with a shortest reset prefix."""
    prefix = {t: (t, []) for t in sorted(RESET)}
    todo = deque(prefix)
    rows = []
    traces = []
    while todo:
        s = todo.popleft()
        image, pre = prefix[s]
        for u in range(32):
            row = step(s, u)
            rows.append(row)
            stim = (image, [*pre, u])
            traces.append(stim)
            if row[-1] not in prefix:
                prefix[row[-1]] = stim
                todo.append(row[-1])
    return rows, traces


def supports(d, traces):
    """Validate three immediate singleton witnesses and two disjoint loops."""

    def trial(target, tail):
        stim = (d["timer_after_reset"], [*d["prefix_drives"], target, *([tail] * 6)])
        traces.append(stim)
        return run(*stim)

    t = len(d["prefix_drives"])
    bad = trial(d["target_bad"], d["tail_drive"])
    assert bad[t][3] == 1
    loops = []
    for i, target in enumerate(d["target_clear"]):
        other = trial(target, d["tail_drive"])
        assert other[t][3] == 0
        diff = [x[2] ^ y[2] for x, y in zip(bad, other, strict=True)]
        assert reduce(or_, diff[: t + 1]) == sum(1 << k for k in d["separators_at_zero"][i])
        if target in d["tail_opponents"]:
            for side in (bad, other):
                assert side[t + 1][0] == side[t + 1][-1]  # actual self-loop on both sides
            loops.append(reduce(or_, diff))
    assert loops == [sum(1 << k for k in ids) for ids in d["separators_after_one"]]
    wrong = trial(d["tail_opponents"][-1], 0)
    diverges = next(j for j, (x, y) in enumerate(zip(bad, wrong, strict=True)) if (x[2] ^ y[2]) & FREE)
    return loops, diverges - t


def delay(rows, mask, loops):
    """Check all histories at D=0,1. A common self-loop settles all longer D."""
    out = defaultdict(set)
    for s, _, pins, bit, t in rows:
        out[s].add((pins & (mask | FREE), bit, t))
    letters = {s: {w for w, _, _ in edges} for s, edges in out.items()}
    seen = {RESET}
    todo = [RESET]
    answer = 0
    while todo:
        images = defaultdict(lambda: [set(), set()])
        for s in todo.pop():
            for word, event, t in out[s]:
                images[word][event].add(t)
        for clear, bad in images.values():
            nxt = frozenset(clear | bad)
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
            if clear and bad:
                answer = 1
                if any(letters[x] & letters[y] for x in clear for y in bad):
                    assert any((mask & diff) == 0 for diff in loops), "Unexplained D1 collision"
                    return None
    return answer


def score(plan):
    pred = plan["predictions"]
    rows, traces = paths()
    loops, distance = supports(plan["directed"], traces)
    ages = [delay(rows, m, loops) for m in range(64)]
    now = AV | WV | BR
    assert ages == [
        0 if m & now == now else 1 if m & (WR | WV) and m & (EN | BV | BR) else None for m in range(64)
    ]
    counts = Counter("never" if a is None else str(a) for a in ages)
    assert dict(counts) == pred["first_delay_counts"]
    steps = []
    for d, key in enumerate(("optimal_masks_now", "optimal_masks_later")):
        options = [m for m, wait in enumerate(ages) if wait is not None and wait <= d]
        price = min(m.bit_count() for m in options)
        assert [d, price] == pred["minimum_price_steps"][d]
        winners = [m for m in options if m.bit_count() == price]
        assert winners == pred[key]
        steps.append({"start": d, "cost": price, "optimal_masks": winners})
    moves = {(s, w, e, t) for s, _, w, e, t in rows}
    actual = {
        "reset_images": len(RESET),
        "states": len({s for s, *_ in rows}),
        "legal_state_drives": len(rows),
        "moves": len(moves),
    }
    for key, value in actual.items():
        assert value == pred[key], (key, value, pred[key])
    return (
        rows,
        traces,
        dict(
            actual,
            first_delay=ages,
            first_delay_counts=dict(counts),
            bands=steps,
            loop_separators=loops,
            negative_control_first_awready_difference=distance,
        ),
    )


def history_test(rows, config, traces):
    """Follow-up after the frozen experiment. Prove two extra singleton gaps."""
    examples = []
    for prefix in config["prefixes"]:
        drive = (
            prefix
            + [config["idle_drive"]] * config["idle_repetitions_in_simulation"]
            + [config["target_drive"]]
        )
        stim = (config["initial_timer"], drive)
        traces.append(stim)
        idle, *_, target = run(*stim)[len(prefix) :]
        assert idle[0] == idle[-1] == target[0]
        examples.append((idle[2], target[2], target[3]))
    base = examples[0]
    for other, pin in zip(examples[1:], config["omitted_pins"], strict=True):
        assert base[2] == 1 and other[2] == 0
        assert base[0] ^ other[0] == base[1] ^ other[1] == 1 << pin
    out = defaultdict(list)
    for s, _, pins, _, _ in rows:
        out[s].append(pins)
    adjacent = 0
    for _, _, x, event, dst in rows:
        for y in out[dst]:
            # AWR and WR both fall, and reg_wr_en stays low.
            ready = FREE | WR
            assert int(x & ready == ready and y & (ready | EN) == 0) == event
            adjacent += 1
    return {"extra_singletons": config["omitted_pins"], "adjacent_drive_pairs": adjacent}


def induction(rows):
    """Check both possible memory values against every transition."""

    def valid(s, armed):
        # A=1 means AWREADY is low. Otherwise check B=1 and W=0.
        return bool(s & 32) or armed == int(s & (16 | 8) == 8)

    assert all(valid(s, 0) for s in RESET)
    count = 0
    for s, _, word, event, dst in rows:
        ar, av, wv, br = (int(bool(word & k)) for k in (FREE, AV, WV, BR))
        for armed in (0, 1):
            if valid(s, armed):
                assert armed & ar & av & wv & (1 - br) == event
                after = (1 - ar) | (armed & (1 - wv) & (1 - br))
                assert valid(dst, after)
                count += 1
    return count
