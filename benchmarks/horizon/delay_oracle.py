"""Independent observer-subset reference for all exact delays from reset.

Input states are small integers; visible words are masks over ordered live pins.
No WireWitness, EDA or SAT code is imported here.
"""

from collections import defaultdict, deque
from time import perf_counter

MAX_BELIEFS = 50000
MAX_PAIRED = 100000
TIME = 90


def bits(mask):
    while mask:
        low = mask & -mask
        yield low.bit_length() - 1
        mask -= low


def reverse_path(links, target):
    path = []
    while target in links:
        target, word = links[target]
        path.append(word)
    return target, path[::-1]


def cycle_of(graph, remaining):
    """After peeling every source, each residual vertex has a residual predecessor."""
    pred = {}
    for state in sorted(remaining):
        for word, nxt in graph[state].items():
            if nxt in remaining:
                pred.setdefault(nxt, (state, word))
    node = min(remaining)
    seen = {}
    reverse = []
    while node not in seen:
        seen[node] = len(reverse)
        node, label = pred[node]
        reverse.append(label)
    cycle = reverse[seen[node] :][::-1]
    assert cycle
    return node, cycle


def bound(moves, initial, visible):
    """Find the least D, or None with a nonempty cycle on recurring paired subsets.

    All possible states before the event must be reached by the same observed
    history. Restricting both histories to the same physical state is too strong.
    Starting them from arbitrary individually reachable states is too weak.
    """
    start = perf_counter()
    by_src = defaultdict(list)
    for s, word, event, dst in moves:
        by_src[s].append((word & visible, event, 1 << dst))
    if not initial:
        raise ValueError("No reset image")
    # Each observer edge remembers both event-specific images.
    beliefs = {}
    prefix = {}
    split = {}
    todo = deque([initial])
    while todo:
        if len(beliefs) >= MAX_BELIEFS or perf_counter() - start > TIME:
            raise TimeoutError("Unsplit belief budget exhausted")
        here = todo.popleft()
        colours = defaultdict(lambda: [0, 0])
        for q in bits(here):
            for letter, event, d in by_src[q]:
                colours[letter][event] |= d
        successors = {}
        for letter, (u, v) in sorted(colours.items()):
            if u and v:
                split.setdefault((u, v), (here, letter))
            after = u | v
            successors[letter] = after
            if after != initial and after not in prefix:
                prefix[after] = here, letter
                todo.append(after)
        beliefs[here] = successors

    all_images = dict(beliefs)

    def post(mask):
        if mask not in all_images:
            result = {}
            for q in bits(mask):
                for letter, _, d in by_src[q]:
                    result[letter] = result.get(letter, 0) | d
            all_images[mask] = result
        return all_images[mask]

    # Unlimited past is now summarized in the initial tagged states.
    graph = {}
    indeg = dict.fromkeys(split, 0)
    suffix = {}
    todo.extend(split)
    while todo:
        if len(graph) >= MAX_PAIRED or perf_counter() - start > TIME:
            raise TimeoutError("Tagged belief budget exhausted")
        here = todo.popleft()
        u, v = map(post, here)
        outgoing = {}
        for letter in sorted(u.keys() & v.keys()):
            pair = u[letter], v[letter]
            outgoing[letter] = pair
            if pair not in indeg:
                indeg[pair] = 0
                suffix[pair] = here, letter
                todo.append(pair)
            indeg[pair] += 1
        graph[here] = outgoing

    # Topological peeling is independent of the number of tested delays.
    topo = []
    todo.extend(s for s in graph if indeg[s] == 0)
    while todo:
        cur = todo.popleft()
        topo.append(cur)
        for nxt in graph[cur].values():
            indeg[nxt] -= 1
            if not indeg[nxt]:
                todo.append(nxt)
    summary = {
        "beliefs": len(beliefs),
        "split_pairs": len(split),
        "pairs": len(graph),
        "arcs": sum(map(len, graph.values())),
    }
    witness = None
    if not graph:
        wait = 0
    else:
        if len(topo) != len(graph):
            entry, loop = cycle_of(graph, {s for s, v in indeg.items() if v})
            pair, tail = reverse_path(suffix, entry)
            wait = None
        else:
            rank = {}
            for s in reversed(topo):
                rank[s] = 1 + max((rank[d] for d in graph[s].values()), default=0)
            assert all(rank[s] > rank[d] for s in graph for d in graph[s].values())
            pair = max(split, key=rank.__getitem__)
            wait = rank[pair]
            tail, loop, cursor = [], [], pair
            while graph[cursor]:
                letter, nxt = max(graph[cursor].items(), key=lambda kv: rank[kv[1]])
                tail.append(letter)
                cursor = nxt
            assert len(tail) == wait - 1
        before, reading = split[pair]
        root, past = reverse_path(prefix, before)
        assert root == initial
        witness = {"past": past, "at": reading, "tail": tail, "loop": loop}
    return {**summary, "first_delay": wait, "witness": witness}


def check_observation(moves, initial, visible, result):
    """Replay an ambiguity word against flat rows, using sets instead of mask caches."""
    w = result["witness"]
    if w is None:
        assert result["first_delay"] == 0
        return

    def advance(states, word, event=None):
        return {
            d
            for s, v, b, d in moves
            if s in states and v & visible == word and (event is None or event == b)
        }

    states = set(bits(initial))
    for word in w["past"]:
        states = advance(states, word)
    for event in (0, 1):
        reached = advance(states, w["at"], event)
        for word in w["tail"]:
            reached = advance(reached, word)
        assert reached
        if result["first_delay"] is None:
            assert w["loop"]
            after = reached
            for word in w["loop"]:
                after = advance(after, word)
            assert after == reached
        else:
            assert not w["loop"]
            assert len(w["tail"]) + 1 == result["first_delay"]


def plans(moves, initial, free, groups):
    """Enumerate all fixed group subsets. Keep dominated masks and all price ties."""
    rows = []
    for chosen in range(1 << len(groups)):
        taps, price = free, 0
        for j in bits(chosen):
            wires, cost = groups[j]
            taps |= wires
            price += cost
        row = bound(moves, initial, taps)
        check_observation(moves, initial, taps, row)
        rows.append({"groups": chosen, "taps": taps, "price": price, **row})
    last = max((r["first_delay"] or 0 for r in rows), default=0)
    every = []
    frontier = []
    for delay in range(last + 2):
        exact = [r for r in rows if r["first_delay"] is not None and r["first_delay"] <= delay]
        price = min((r["price"] for r in exact), default=None)
        ties = [r["groups"] for r in exact if r["price"] == price]
        every.append({"delay": delay, "price": price, "ties": ties})
        if not frontier or price != frontier[-1][1]:
            frontier.append([delay, price])
    return {"projections": rows, "every_delay": every, "frontier": frontier}
