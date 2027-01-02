"""Average the number of reads over distinct feasible answer vectors.

Existence of a resolving policy lets us project legality alone. The policy
already labels each feasible word. One inverse witness circuit suffices,
even when computing the event depends on many hidden data bits.
"""

from copy import copy, deepcopy

from . import aggregate, cuts, images
from .adaptive import detector
from .common import Budget, Limit, canonical
from .diagnosis import guide
from .engine import read_files, read_record, verify_artifacts
from .logic import TRUE
from .obligations import Network, equivalence, select_cut
from .priority import follow
from .projection import Image, tile
from .recorded import RecordedResolution, identity, mapping
from .spec import require

FORMAT = "wirewitness.uniform/2"


def column(image, keys, ones):
    """Evaluate all answer words in parallel in the discovery pass only."""
    full = (1 << (1 << len(ones))) - 1
    columns = dict(zip(keys, ones, strict=True))
    values = {1: full}

    def read(lit):
        return values[lit] if lit > 0 else full ^ values[-lit]

    g = image.graph
    order = g.cone([image.root])
    if len(order) > 32768:
        raise Limit("Uniform image exceeds 32,768 gates")
    for i in order:
        gate = g.nodes[i]
        if isinstance(gate, str):
            values[i] = columns[gate]
        else:
            values[i] = read(gate[0]) & read(gate[1])
    return read(image.root)


def outcomes(tree, population, ones):
    if type(tree) is bool:
        return population if tree else 0
    q, low, high = tree
    return outcomes(low, population & ~ones[q], ones) | outcomes(high, population & ones[q], ones)


def correspondence(image, keys, table, prior, yes):
    """Decode both priced bitsets into a native question over all candidate words."""
    net = Network(dict.fromkeys(keys, 2))

    def mux(q, start, which):
        if q < 0:
            return (which >> start) & 1
        a, b = mux(q - 1, start, which), mux(q - 1, start | (1 << q), which)
        if a == b:
            return a
        s = net.wire[keys[q]]
        return net.nand(net.nand(net.inv(s), a), net.nand(s, b))

    def lower(g, root):
        (ref,) = net.lower(g, [root], {i: net.wire[k] for i, k in g.names.items()})
        return ref

    valid = mux(len(keys) - 1, 0, table)
    events = mux(len(keys) - 1, 0, yes)
    same = net.inv(net.xor(valid, lower(image.graph, image.root)))
    labels = net.land(valid, lower(prior.graph, prior.root))
    wrong = net.inv(net.land(same, net.inv(net.xor(events, labels))))
    return net.problem("Uniform tables agree with projection and resolving policy", wrong)


def domain(w):
    # Both projection obligations quantify over the full legal relation.
    # The event must not restrict the inverse witnesses to a single class.
    view = copy(w)
    view.event = TRUE
    return view


def discover(w, cap, original, budget):
    ones = aggregate.columns(len(w.actions))
    taps = [a.taps[0] for a in w.actions]
    keys = [t.key for t in taps]
    view = domain(w)
    image = tile(view, taps, True, budget)
    depth = images.choose_depth(view, image, taps, "bad", budget)
    mask = column(image, keys, ones)
    require(mask, "Empty answer projection")
    relation = {
        "image": image.serialize(),
        "cut": depth,
        "table": format(mask, "x"),
        "forward": images.suggest(images.forward(view, image, taps, "bad", depth)),
        "inverse": images.suggest(images.inverse(view, image, taps, "bad")),
    }
    yes = outcomes(original, mask, ones)
    tree, nodes = aggregate.learn(mask, yes, ones, cap, budget)
    policy, _ = detector(w, tree)
    depth = select_cut(w, policy, budget)
    return {
        "format": FORMAT,
        "relation": relation,
        "tree": tree,
        "bounds": nodes,
        "cut": depth,
        "rewrites": images.suggest(equivalence(w, policy, depth)),
    }


def verify(w, cap, original, record, budget=None):
    require(
        isinstance(record, dict)
        and set(record) == {"format", "relation", "tree", "bounds", "cut", "rewrites"}
        and record["format"] == FORMAT
        and all(a.cost == 1 for a in w.actions),
        "Malformed uniform proof",
    )
    ones = aggregate.columns(len(w.actions))
    taps = [a.taps[0] for a in w.actions]
    keys = [t.key for t in taps]
    item = record["relation"]
    require(
        isinstance(item, dict) and set(item) == {"image", "table", "cut", "forward", "inverse"},
        "Missing uniform projection",
    )
    h = item["table"]
    require(
        isinstance(h, str)
        and 0 < len(h) <= ((1 << len(keys)) + 3) // 4
        and set(h) <= set("0123456789abcdef"),
        "Invalid answer table",
    )
    root = int(h, 16)
    require(
        0 < root.bit_length() <= 1 << len(keys) and h == format(root, "x"),
        "Noncanonical or empty answer table",
    )
    image = Image.restore(item["image"], set(keys), w.graph.names.values())
    view = domain(w)
    forward = images.forward(view, image, taps, "bad", item["cut"])
    inverse = images.inverse(view, image, taps, "bad")
    forward.label = "Every legal execution maps to an accepted answer word"
    inverse.label = "Every accepted answer word has a legal execution"
    problems = cuts.expand(forward, item["forward"], Network)
    problems.extend(cuts.expand(inverse, item["inverse"], Network))
    prior, old_worst = detector(w, original)
    require(old_worst == cap, "Original policy has a different depth")
    yes = outcomes(original, root, ones)
    problems.append(correspondence(image, keys, root, prior, yes))
    tree = record["tree"]
    policy, worst = detector(w, tree)
    require(worst == cap, "Uniform tree changed the guaranteed cap")
    total = aggregate.measure(tree, root, yes, ones)
    aggregate.verify(root, yes, ones, cap, record["bounds"], total)
    before = aggregate.measure(original, root, yes, ones)
    require(total <= before, "Uniform policy increases the total")
    goal = equivalence(w, policy, record["cut"])
    goal.label = "Uniform policy agrees on every compatible execution"
    problems.extend(cuts.expand(goal, record["rewrites"], Network))
    if budget is not None:
        guide(problems, budget)
    stats = {
        "tree": deepcopy(tree),
        "worst": cap,
        "total": total,
        "vectors": root.bit_count(),
        "event_vectors": yes.bit_count(),
        "original_total": before,
        "bounds": len(record["bounds"]),
    }
    return stats, problems


class UniformResolution(RecordedResolution):
    """Keep the original policy and compare the least total at the same cap."""

    def __init__(self, project, data, settings, available, *, timeout=120, evidence=None):
        previous = None
        if evidence is not None:
            previous, record = evidence
            require(
                isinstance(previous, tuple) and len(previous) == 2 and isinstance(record, dict),
                "Missing uniform evidence",
            )
        super().__init__(project, data, settings, available, timeout=timeout, evidence=previous)
        require(
            self.whole.status != "inconsistent" and self.worst is not None,
            "Uniform averaging needs compatible readings and a resolving menu. Omit --uniform.",
        )
        self.binding["distribution"] = FORMAT
        budget = None
        if evidence is None:
            budget = Budget(timeout)
            record = discover(self.w, self.worst, self._record["adaptive"]["tree"], budget)
        self.uniform = deepcopy(record)
        self.stats, checks = verify(
            self.w, self.worst, self._record["adaptive"]["tree"], self.uniform, budget
        )
        self.problems.extend(checks)
        path, answer = follow(self.stats["tree"], self.word)
        require(answer is (self.whole.status == "failure"), "Uniform policy contradicts recording")
        self.stats.update(path=path, spent=len(path))

    def report(self):
        return {**super().report(), "uniform": deepcopy(self.stats)}

    def files(self, *, legacy_vcd=False):
        return {**super().files(legacy_vcd=legacy_vcd), "uniform.json": canonical(self.uniform)}

    @classmethod
    def replay(cls, project, data, settings, available, directory, timeout=120):
        binding = identity(project, data, settings, mapping(available))
        files = read_files(directory, {**binding, "distribution": FORMAT})
        pair = read_record(files, "resolution.json"), read_record(files, "recording.json")
        out = cls(
            project,
            data,
            settings,
            available,
            timeout=timeout,
            evidence=(pair, read_record(files, "uniform.json")),
        )
        verify_artifacts(out, files, timeout)
        return out
