"""Observation products on a projected, Rattle-checked transition system.

Forward from reset gives conflicts against *all* causal observers.
Backward from immediate disagreements gives exact suffix requirements
and a lower bound on how many distinct monitor states must be retained.
"""

from __future__ import annotations

from collections import defaultdict, deque
from itertools import pairwise, product

from . import packing
from .common import Limit, canonical
from .obligations import indices, lower_bound
from .plant import MAX_HORIZON, check_projection
from .search import weighted_cover
from .spec import integer, require

MAX_PAIRS = 512
MAX_ARCS = 400000
MAX_BELIEFS = 128
MAX_RULES = 8192


def alternatives(p, path):
    changed = 0
    for left, right in path:
        changed |= p.moves[left][1] ^ p.moves[right][1]
    require(not changed & p.free, "Existing observations differ on the proposed collision")
    return [j for j, bits in enumerate(p.groups) if bits & changed]


def direct(p, symbols):
    """A one-state observer exists exactly when every present symbol fixes the event."""
    answers = {}
    for symbol, row in zip(symbols, p.moves, strict=True):
        if answers.setdefault(symbol, row[2]) != row[2]:
            return None
    return answers


def conflict(p, mask, budget):
    """Shortest opposed histories, comparing every symbol from reset."""
    budget.remaining()
    if direct(p, (row[1] & mask for row in p.moves)) is not None:
        return None
    parent = dict.fromkeys(product(p.initial, repeat=2))
    todo = deque(parent)
    while todo:
        pair = a, b = todo.popleft()
        budget.remaining()
        for x, y in product(p.out[a], p.out[b]):
            left, right = p.moves[x], p.moves[y]
            if (left[1] ^ right[1]) & mask:
                continue
            if left[2] != right[2]:
                path = [(x, y)]
                while parent[pair] is not None:
                    pair, edge = parent[pair]
                    path.append(edge)
                if len(path) > MAX_HORIZON:
                    raise Limit("Reset collision exceeds the supported transcript length")
                if not left[2]:
                    path = [(j, i) for i, j in path]
                return {
                    "bad": [i for i, j in reversed(path)],
                    "clear": [j for i, j in reversed(path)],
                    "different": alternatives(p, path),
                }
            target = left[3], right[3]
            if target not in parent:
                parent[target] = pair, (x, y)
                todo.append(target)
    return None


def discover(p, budget):
    pairs, edges, selected = [], [], []
    while True:
        witness = conflict(p, p.mask(selected), budget)
        if witness is None:
            break
        pairs.append(witness)
        if len(pairs) > MAX_PAIRS:
            raise Limit("Too many independent observation conflicts")
        edges.append(sum(1 << i for i in witness["different"]))
        selected = weighted_cover(edges, p.costs, budget)
        if selected is None:
            break
    payment = None
    if selected:
        cost = sum(p.costs[i] for i in selected)
        payment = packing.suggest(p.costs, [r["different"] for r in pairs], cost)
    return {"pairs": pairs, "selected": selected, "charges": payment}


def check_plan(p, record):
    """Check each pair without running product search or placement."""
    require(
        isinstance(record, dict) and set(record) == {"pairs", "selected", "charges"},
        "Invalid tracking plan",
    )
    pairs, selected, charges = record["pairs"], record["selected"], record["charges"]
    require(isinstance(pairs, list) and len(pairs) <= MAX_PAIRS, "Wrong number of collisions")
    for row in pairs:
        require(isinstance(row, dict) and set(row) == {"bad", "clear", "different"}, "Malformed pair")
        for label in ("bad", "clear"):
            path = row[label]
            require(isinstance(path, list) and 1 <= len(path) <= MAX_HORIZON, "Malformed reset path")
            for index in path:
                integer(index, "move index", 0, len(p.moves) - 1)
            require(p.moves[path[0]][0] in p.initial, "Path starts outside reset image")
            require(
                all(p.moves[a][3] == p.moves[b][0] for a, b in pairwise(path)),
                "Nonconsecutive moves in a reset execution",
            )
            require(p.moves[path[-1]][2] == (label == "bad"), "Wrong final event in collision")
        require(len(row["bad"]) == len(row["clear"]), "Colliding prefixes need equal length")
        hits = alternatives(p, zip(row["bad"], row["clear"], strict=True))
        require(canonical(hits) == canonical(row["different"]), "Incomplete probe difference set")
    if selected is None:
        require(
            pairs and not pairs[-1]["different"] and charges is None,
            "Hidden claim requires a collision on the full menu",
        )
        return None, [p.history_claim(pairs)]
    indices(selected, p.w)
    require(
        all(set(selected).intersection(r["different"]) for r in pairs),
        "Chosen probes do not separate an opposed pair",
    )
    cost = sum(p.costs[i] for i in selected)
    if not cost:
        require(not pairs and charges is None, "Unexpected payment")
        return 0, []
    require(bool(pairs), "Nonzero price needs witnesses")
    if charges is None:
        return cost, [lower_bound(p.w, pairs, cost)]
    ledger = packing.Payment.bind(p.w, pairs, cost, charges)
    return cost, [p.history_claim(pairs, ledger)]


def suffix(p, symbols, budget):
    """Label product states by the length of their longest opposed suffix.

    Only pairs that can reach a disagreement matter. Peel sinks in that
    subgraph. Remaining pairs have a cycle and a finite path to disagreement.
    Retain concrete move numbers for both the pump and the exit.
    """
    budget.remaining()
    if direct(p, symbols) is not None:
        return {"history": 0, "repeat": [], "exit": [], "clique": [0], "distinguishable": []}
    groups = defaultdict(list)
    for i, v in enumerate(symbols):
        groups[v].append(i)
    if sum(len(group) ** 2 for group in groups.values()) > MAX_ARCS:
        raise Limit("Too many matching transition pairs for the lookback analysis")

    # Deduplicate equal successor pairs. One witness is enough per arc.
    def source(e):
        return (p.moves[e[0]][0], p.moves[e[1]][0])

    def target(e):
        return (p.moves[e[0]][3], p.moves[e[1]][3])

    rev, adj = defaultdict(dict), defaultdict(dict)
    final = {}
    for group in groups.values():
        budget.remaining()
        for x, y in product(group, repeat=2):
            edge = (x, y)
            a, b = source(edge), target(edge)
            rev[b][a] = edge
            adj[a][b] = edge
            if p.moves[x][2] != p.moves[y][2]:
                final[a] = edge

    # A shortest concrete escape from each productive pair.
    path = dict(final)
    todo = deque(path)
    while todo:
        end = todo.popleft()
        for start, edge in rev[end].items():
            if start not in path:
                path[start] = edge
                todo.append(start)

    def walk(start, choices, length=None):
        result = []
        while length is None or len(result) < length:
            edge = choices[start]
            result.append(list(edge))
            if length is None and start in final:
                break
            start = target(edge)
        return result

    # Pairwise incompatible DUT states cannot share a monitor state.
    # This greedy clique is a lower bound, even when far from maximum.
    all_states = range(len(p.states))
    neighbors = {i: set() for i in all_states}
    for i, j in path:
        require(i != j, "A reachable state still admits indistinguishable continuations")
        neighbors[i].add(j)
    remaining = set(all_states)
    clique = []
    while remaining:
        choice = max(remaining, key=lambda i: (len(remaining & neighbors[i]), -i))
        clique.append(choice)
        remaining.intersection_update(neighbors[choice])

    # Positive rank k means k matched symbols, including the final disagreement.
    # A decision seeing k previous samples plus the current sample is then safe.
    degree = {v: sum(w in path for w in adj[v]) for v in path}
    order = deque(v for v in path if not degree[v])
    length = {v: 1 for v in final}
    longest = dict(final)
    while order:
        v = order.popleft()
        for u, step in rev[v].items():
            if length.get(u, 0) < length[v] + 1:
                length[u], longest[u] = length[v] + 1, step
            degree[u] -= 1
            if not degree[u]:
                order.append(u)
    cyclic = {pair for pair, n in degree.items() if n}
    if cyclic:
        v = min(cyclic)
        visit, cycle = {}, []
        while v not in visit:
            visit[v] = len(cycle)
            w = next(w for w in adj[v] if w in cyclic)
            cycle.append(list(adj[v][w]))
            v = w
        result = {"history": None, "repeat": cycle[visit[v] :], "exit": walk(v, path)}
    elif length:
        start = max(length, key=length.get)
        history = length[start]
        result = {"history": history, "repeat": [], "exit": walk(start, longest, history)}
    else:
        result = {"history": 0, "repeat": [], "exit": []}
    # Each pair cites the first transition in a shortest distinguishing
    # continuation. A finite suffix bound also records a decreasing rank.
    result["distinguishable"] = [
        [i, j, *path[i, j], length.get((i, j)) if not cyclic else None] for i, j in sorted(path)
    ]
    result["clique"] = clique
    return result


def beliefs(p, symbols, budget):
    """Observer construction. Keep only words with a legal preimage."""
    members = [frozenset(p.initial)]
    names = {members[0]: 0}
    rules = []
    count = 0
    for states in members:
        budget.remaining()
        outputs = {}
        nexts = defaultdict(set)
        for q in sorted(states):
            for edge in p.out[q]:
                _, _, alarm, after, _ = p.moves[edge]
                word = symbols[edge]
                require(
                    outputs.setdefault(word, alarm) == alarm, "History does not determine the event"
                )
                nexts[word].add(after)
        row = {}
        for word in sorted(outputs):
            following = frozenset(nexts[word])
            if following not in names:
                if len(names) >= MAX_BELIEFS:
                    raise Limit("Observer powerset exceeds its state limit")
                names[following] = len(names)
                members.append(following)
            row[word] = (outputs[word], names[following])
        count += len(row)
        if count > MAX_RULES:
            raise Limit("Observer has too many transition rules")
        rules.append(row)
    return members, rules


def merge(rows, a, b):
    """Close a proposed merge under every commonly defined input.

    Keeping each class's transition dictionary during union avoids a
    nontransitive compatibility mistake on partially defined machines.
    """
    owner = list(range(len(rows)))
    blocks = [r.copy() for r in rows]
    work = [(a, b)]
    while work:
        x, y = work.pop()
        i, j = sorted((owner[x], owner[y]))
        if i == j:
            continue
        owner = [i if k == j else k for k in owner]
        for word, (out, after) in blocks[j].items():
            desired, target = blocks[i].setdefault(word, (out, after))
            if desired != out:
                return None
            if owner[target] != owner[after]:
                work.append((target, after))
    return owner, blocks


def synthesize(p, symbols, lower, budget):
    from .closed_cover import improve

    budget.remaining()
    if lower == 1 and (decisions := direct(p, symbols)) is not None:
        return {
            "support": [list(range(len(p.states)))],
            "table": [[[word, v, 0] for word, v in sorted(decisions.items())]],
        }
    try:
        members, rules = beliefs(p, symbols, budget)
    except Limit:
        # A small closed cover can exist even when the explicit powerset
        # grows past its cap. Failure to find one leaves the limit intact.
        smaller = improve(p, symbols, lower, MAX_BELIEFS + 1, budget)
        if smaller is not None:
            return smaller
        raise
    while len(rules) > lower:
        match = None
        for b in range(1, len(rules)):
            budget.remaining()
            for a in range(b):
                match = merge(rules, a, b)
                if match:
                    break
            if match:
                break
        if match is None:
            break
        owner, blocks = match
        reps = sorted(set(owner))
        index = {r: i for i, r in enumerate(reps)}
        members = [
            frozenset().union(*(members[k] for k, j in enumerate(owner) if j == r)) for r in reps
        ]
        rules = [{x: (y, index[owner[z]]) for x, (y, z) in blocks[r].items()} for r in reps]
    smaller = improve(p, symbols, lower, len(rules), budget)
    if smaller is not None:
        return smaller
    return {
        "support": [sorted(x) for x in members],
        "table": [[[k, *r[k]] for k in sorted(r)] for r in rules],
    }


def induction(p, chosen, symbols, machine, lower):
    """Build one universal event and next-relation check per supported pair."""
    from .reach import Transition

    check_projection(p, chosen, symbols)
    require(
        isinstance(machine, dict) and set(machine) == {"support", "table"},
        "Invalid observer record",
    )
    support, table = machine["support"], machine["table"]
    require(
        isinstance(table, list)
        and isinstance(support, list)
        and lower <= len(table) == len(support) <= MAX_BELIEFS,
        "Invalid observer dimensions",
    )
    count = 0
    for members, row in zip(support, table, strict=True):
        require(
            isinstance(members, list) and 1 <= len(members) <= len(p.states),
            "Invalid simulation relation",
        )
        for state in members:
            integer(state, "control state", 0, len(p.states) - 1)
        require(members == sorted(set(members)), "Unordered simulation relation")
        require(isinstance(row, list), "Invalid observer row")
        count += len(row)
        require(count <= MAX_RULES, "Excessive observer table")
        last = -1
        for rule in row:
            require(isinstance(rule, list) and len(rule) == 3, "Invalid transition rule")
            word, alarm, target = rule
            integer(word, "input word", last + 1, (1 << len(chosen)) - 1)
            integer(alarm, "alarm value", 0, 1)
            integer(target, "observer state", 0, len(table) - 1)
            last = word
    require(set(p.initial) <= set(support[0]), "Observer misses a reset outcome")
    proofs = []
    for m, row in enumerate(table):
        indexed = {x: (y, z) for x, y, z in row}
        # Missing or inconsistent rules also fail here before native replay.
        seen = set()
        for i in support[m]:
            for edge in p.out[i]:
                word = symbols[edge]
                seen.add(word)
                require(word in indexed, "A legal observation has no transition")
                alarm, dest = indexed[word]
                require(
                    alarm == p.moves[edge][2] and p.moves[edge][3] in support[dest],
                    "Observer disagrees with a concrete transition",
                )
            n, legal, refs = p.circuit(i)
            event = refs[0]
            ports = [refs[k + 1] for k in chosen]
            successor = refs[1 + len(p.ports) :]
            contained = {}
            missed = []
            for word, alarm, dest in row:
                if dest not in contained:
                    outside = n.all(
                        n.inv(Transition.matches(n, successor, p.states[k])) for k in support[dest]
                    )
                    contained[dest] = n.inv(outside)
                applies = Transition.matches(n, ports, word)
                correct = event if alarm else n.inv(event)
                missed.append(n.inv(n.all([applies, correct, contained[dest]])))
            root = n.land(legal, n.all(missed))
            proofs.append(n.problem(f"Observer {m} over control state {i}", root))
        require(seen == set(indexed), "Rule has no legal input under its claimed support")
    return proofs


def check_suffix(p, symbols, record):
    """Small certificate verifier independent of the graph algorithms.

    Each claimed incompatible pair cites a finite path to disagreement.
    Finite rank must decrease on *all* matched steps toward an incompatible
    pair. The lower bound uses a single concrete path or a repeatable cycle.
    """
    require(
        isinstance(record, dict)
        and set(record) == {"history", "repeat", "exit", "clique", "distinguishable"},
        "Malformed lookback certificate",
    )
    n = len(p.states)
    length = record["history"]
    if length is not None:
        integer(length, "history", 0, n * n)

    def step(edge):
        require(isinstance(edge, list) and len(edge) == 2, "Expected two move indices")
        a, b = (integer(x, "move", 0, len(p.moves) - 1) for x in edge)
        require(symbols[a] == symbols[b], "Lookback witness has unequal readings")
        s, t = p.moves[a], p.moves[b]
        return (s[0], t[0]), (s[3], t[3]), s[2] != t[2]

    def walk(edges):
        require(isinstance(edges, list) and 1 <= len(edges) <= n * n, "Invalid matched path")
        start = None
        current = None
        for edge in edges:
            pair, after, opposed = step(edge)
            if start is None:
                start = pair
            else:
                require(pair == current, "Disconnected matched path")
            current = after
        return start, current, opposed

    repeat, exit_path = record["repeat"], record["exit"]
    if length is None:
        a, b, _ = walk(repeat)
        start, _, opposed = walk(exit_path)
        require(a == b == start and opposed, "Expected closed cycle and conflicting exit")
    else:
        require(
            repeat == [] and isinstance(exit_path, list) and len(exit_path) == length,
            "Wrong finite lookback evidence",
        )
        if length:
            require(walk(exit_path)[2], "Suffix ends in agreement")
    claims = record["distinguishable"]
    require(isinstance(claims, list) and len(claims) <= n * n, "Excessive incompatibility claims")
    continuation, rank = {}, {}
    for entry in claims:
        require(isinstance(entry, list) and len(entry) == 5, "Invalid continuation")
        i, j, x, y, d = entry
        pair = (integer(i, "state", 0, n - 1), integer(j, "state", 0, n - 1))
        head, after, opposed = step([x, y])
        require(pair == head and i != j and pair not in rank, "Incorrect incompatibility origin")
        continuation[pair] = None if opposed else after
        if length is None:
            require(d is None, "Unexpected finite rank")
        else:
            integer(d, "incompatibility rank", 1, length)
        rank[pair] = d
    proved = set()
    for pair in rank:
        todo = set()
        while pair is not None and pair not in proved:
            require(pair in rank and pair not in todo, "Circular or missing separating continuation")
            todo.add(pair)
            pair = continuation[pair]
        proved.update(todo)
    clique = record["clique"]
    require(isinstance(clique, list) and 1 <= len(clique) <= n, "Invalid memory lower bound")
    for i in clique:
        integer(i, "state", 0, n - 1)
    require(
        len(set(clique)) == len(clique)
        and all((i, j) in proved for i in clique for j in clique if i != j),
        "Two claimed states lack a distinguishing continuation",
    )
    if length == 0:
        # No incompatibility can carry a positive rank. Check immediate
        # agreement by disjointness, independently of the proposed table.
        zero = {symbol for symbol, move in zip(symbols, p.moves, strict=True) if not move[2]}
        one = {symbol for symbol, move in zip(symbols, p.moves, strict=True) if move[2]}
        require(
            zero.isdisjoint(one),
            "Ranks fail to cover all indistinguishable suffixes. This event needs more than the current sample.",
        )
        return
    if length is not None:
        groups = defaultdict(list)
        for edge, symbol in enumerate(symbols):
            groups[symbol].append(edge)
        if sum(len(group) ** 2 for group in groups.values()) > MAX_ARCS:
            raise Limit("Finite rank verification exceeds the matched pair limit")
        for group in groups.values():
            for x, y in product(group, repeat=2):
                pair, after, opposed = step([x, y])
                if opposed or after in rank:
                    require(
                        rank.get(pair, 0) > rank.get(after, 0),
                        "Ranks fail to cover all indistinguishable suffixes",
                    )
