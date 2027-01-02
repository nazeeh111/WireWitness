"""Read a bounded window from an IEEE-style digital Value Change Dump.

This is a deliberately small, strict reader. It resolves names once, retains
only requested signals, and samples values *before* any change at a positive
clock timestamp. Optional post samples are additional panel facts and never
replace the pre-edge data. No interpolation across a clock gap.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .common import Error
from .rtl import guarded_read
from .settled import PostPanel
from .spec import fields, integer, nets, require

MAX_BYTES = 32 * 1024 * 1024


@dataclass(frozen=True)
class Var:
    key: str
    width: int
    left: int
    right: int
    nonlevel: str | None = None


@dataclass(frozen=True)
class Fact:
    signal: str
    cycle: int
    value: bool
    ref: int
    post: bool = False

    def literal(self):
        return self.ref if self.value else -self.ref

    def report(self):
        return {
            "signal": self.signal,
            "cycle": self.cycle,
            "value": int(self.value),
            **({"phase": "post"} if self.post else {}),
        }


@dataclass
class Capture:
    settings: dict
    times: list[int]
    facts: list[Fact]
    unknown: int
    post: PostPanel | None = None

    def supplement(self):
        return self.post.summary() if self.post else {}


def read_bytes(file):
    require(
        file.is_file() and file.stat().st_size <= MAX_BYTES, "Expected a VCD file of at most 32 MiB"
    )
    return file.read_bytes()


def options(spec, scope="", clock=None, skip=0, mapping=None, reset=None):
    def path(name):
        return f"{scope}.{name}" if scope else name

    if not mapping:
        mapping = {k: path(k) for k in spec.observed}
    return {"clock": clock or path(spec.clock), "skip": skip, "map": mapping, "reset": reset}


def validate(settings):
    fields(settings, ("clock", "skip", "map", "reset", "present", "post", "hold"), "capture settings")
    require("post" in settings or "hold" not in settings, "--hold requires --post")
    require({"clock", "skip", "map", "reset"} <= set(settings), "Incomplete capture settings")
    integer(settings["skip"], "skip", 0, 10**8)
    mapping = settings["map"]
    require(
        isinstance(mapping, dict) and 1 <= len(mapping) <= 1024,
        "Choose 1 to 1,024 VCD channels with --probe NET=PATH",
    )
    nets(list(mapping), "VCD mapping", capture=True)
    flags = settings.get("present", {})
    require(
        "present" not in settings or (isinstance(flags, dict) and flags.keys() == mapping.keys()),
        "Supply one presence bit per data pin",
    )
    for name in [
        settings["clock"],
        *mapping.values(),
        *flags.values(),
        *([settings["reset"]] if settings["reset"] is not None else []),
    ]:
        require(
            isinstance(name, str)
            and 0 < len(name) <= 2048
            and name.isprintable()
            and not re.search(r"\s", name),
            "Expected a fully qualified VCD name",
        )


def directive(tokens):
    words = []
    for item in tokens:
        if item == "$end":
            return words
        words.append(item)
        require(len(words) <= 65536, "Oversized VCD directive")
    raise Error("Unterminated VCD directive")


def header(tokens):
    scope = []
    names = {}
    keys = {}
    for token in tokens:
        require(token.startswith("$"), "Expected VCD definitions")
        parts = directive(tokens)
        if token == "$enddefinitions":
            require(not scope and not parts, "Unbalanced VCD scopes")
            return names, keys
        if token == "$scope":
            require(len(parts) == 2 and len(scope) < 64, "Malformed or too deeply nested VCD scope")
            scope.append(parts[1].removeprefix("\\"))
        elif token == "$upscope":
            require(scope and not parts, "Unmatched VCD upscope")
            scope.pop()
        elif token == "$var":
            require(len(parts) >= 4 and parts[1].isdigit(), "Malformed VCD variable")
            kind, size, key, name, *suffix = parts
            width = integer(int(size), "VCD width", 1, 32768)
            name = name.removeprefix("\\")
            if suffix:
                suffix_text = "".join(suffix)
                m = re.fullmatch(r"\[(-?\d+)(?::(-?\d+))?\]", suffix_text)
                require(m, "Malformed VCD subscript")
                if m[2] is None:
                    name += suffix_text
                    left, right = width - 1, 0
                else:
                    left, right = int(m[1]), int(m[2])
                    require(abs(left - right) + 1 == width, "Inconsistent VCD range")
            else:
                left, right = width - 1, 0
            full = ".".join([*scope, name])
            require(len(names) < 100000 and len(full) <= 4096, "Oversized VCD dictionary")
            require(keys.setdefault(key, width) == width, "VCD aliases have different widths")
            nonlevel = kind if kind in {"event", "real", "realtime", "shortreal", "string"} else None
            ref = Var(key, width, left, right, nonlevel)
            require(names.setdefault(full, ref) == ref, f"Ambiguous VCD name {full}")
        elif token not in ("$comment", "$date", "$version", "$timescale"):
            raise Error(f"Unsupported VCD header token {token[:80]!r}")
    raise Error("VCD has no enddefinitions marker")


def resolve(names, name):
    # An escaped VCD declaration can spell exactly the same path as a
    # bit of another vector. Accept aliases only for the same stored bit.
    direct = None
    if name in names:
        entry = names[name]
        # Bits in a VCD vector value are written MSB first.
        direct = [(entry.key, i) for i in reversed(range(entry.width))]
    m = re.fullmatch(r"(.+)\[(-?\d+)\]", name)
    if m and m[1] in names:
        var = names[m[1]]
        index = int(m[2])
        if min(var.left, var.right) <= index <= max(var.left, var.right):
            bit = [(var.key, abs(index - var.left))]
            require(
                direct is None or direct == bit,
                f"Ambiguous VCD name {name!r} matches a declaration and a different bit. "
                "Map the whole vector or use a unique alias.",
            )
            return bit
    if direct is not None:
        return direct
    raise Error(f"No VCD signal {name!r}. Check --scope or supply --probe NET=PATH.")


def tap_bus(data, path, pins):
    """Expand a packed copy of the monitor input in HDL significance order."""
    require(pins, "This monitor has no data pins. Its placeholder wire supplies no readings.")
    require(0 < len(data) <= MAX_BYTES, "Use a nonempty VCD of at most 32 MiB")
    names, _ = header(m.group() for m in re.finditer(r"\S+", data.decode("utf-8")))
    require(path in names, f"Expected a complete VCD bus declaration at {path!r}")
    bus = names[path]
    require(
        bus.width == len(pins) and bus.nonlevel is None,
        f"Expected a {len(pins)}-bit logic bus at {path!r}",
    )
    # The vector's right bound is the LSB even for ascending and offset
    # ranges. A scalar declaration needs no artificial [0] suffix.
    step = 1 if bus.left > bus.right else -1
    whole = resolve(names, path)
    mapping = {}
    for i, pin in enumerate(pins):
        require(i == pin["index"] and pin["net"] not in mapping, "Invalid monitor pin order")
        part = path if bus.width == 1 else f"{path}[{bus.right + step * i}]"
        require(resolve(names, part) == [whole[i]], "Ambiguous monitor bus bit")
        mapping[pin["net"]] = part
    return mapping


def changes(tokens, widths, needed):
    """Yield each timestamp exactly once, even when the dump repeats #N."""
    time = 0
    pending = {}
    for token in tokens:
        if token.startswith("#"):
            require(token[1:].isdigit() and len(token) <= 32, "Malformed VCD timestamp")
            at = int(token[1:])
            require(at >= time, "VCD time moved backwards")
            if at != time:
                yield time, pending
                time = at
                pending = {}
            continue
        if token.startswith("$"):
            if token == "$comment":
                directive(tokens)
            elif token in ("$dumpon", "$dumpoff"):
                raise Error("VCD dump gaps may hide clock edges. Export a contiguous window.")
            else:
                require(token in ("$dumpvars", "$dumpall", "$end"), "Unsupported VCD command")
            continue
        if token[0] in "01zZxX":
            key = token[1:]
            word = token[0].lower()
            require(widths.get(key) == 1, "A scalar change must name a declared bit")
        elif token[0] in "bB":
            key = next(tokens, None)
            word = token[1:].lower()
            require(
                key in widths and len(word) <= widths[key] and re.fullmatch("[01xz]+", word),
                "Invalid VCD vector or identifier",
            )
            if key in needed:
                word = word.rjust(widths[key], word[0] if word[0] in "xz" else "0")
        elif token[0] in "rRsS":
            key = next(tokens, None)
            require(key in widths and key not in needed, "Real or string VCD signal selected")
            continue
        else:
            raise Error(f"Unsupported VCD change {token[:60]!r}")
        if key in needed:
            pending.setdefault(key, []).append(word)
    yield time, pending


def edges(
    w,
    data: bytes,
    settings,
    *,
    after_reset=False,
    window=False,
    presence=None,
    audit=None,
    distinct=False,
    post=None,
):
    """Yield raw pre-edge data without unrolling a graph for every clock.

    A bounded caller stops at the last requested sample. A stream caller
    consumes the whole VCD and must account for every retained edge.
    """
    validate(settings)
    require(
        ("post" in settings) == (post is not None) and (not post or window),
        "Post samples require a bounded capture",
    )
    require(0 < len(data) <= MAX_BYTES, "Use a nonempty VCD of at most 32 MiB")
    tokens = (m.group() for m in re.finditer(r"\S+", data.decode("utf-8")))
    names, widths = header(tokens)

    def control(path):
        bits = resolve(names, path)
        require(
            len(bits) == 1 and widths[bits[0][0]] == 1,
            "Control signals must be scalar VCD declarations",
        )
        return bits[0][0]

    clk = control(settings["clock"])
    rst = control(settings["reset"]) if settings["reset"] else None
    require(
        rst is None or (w.spec.reset and clk != rst),
        "Reset mapping requires a distinct declared reset",
    )
    selected = []
    masks = {}
    if "present" in settings:
        require(
            not window and presence is not None and not presence, "Presence bits require a fresh scan"
        )
    seen = set()
    source_wires = {}
    positions = set()
    for signal, path in sorted(settings["map"].items()):
        src = resolve(names, path)
        dest = w.circuit.expand([signal])
        require(len(src) == len(dest), f"Width mismatch between {signal} and {path}")
        if "present" in settings:
            flag = resolve(names, settings["present"][signal])
            require(
                len(flag) == len(src) == 1
                and flag[0][0] not in (clk, rst)
                and flag[0] not in masks.values(),
                "Presence bits must be distinct single channels",
            )
            masks[dest[0][0]] = flag[0]
            presence[dest[0][0]] = bytearray()
        for (key, pos), (label, wire) in zip(src, dest):
            require(
                label not in seen
                and wire not in (w.circuit.clk, w.circuit.rst)
                and key not in (clk, rst),
                "A signal is repeated or aliases a control",
            )
            # The VCD identifier, not its path spelling, owns the data.
            # Aliased declarations may name one source bit more than once.
            # That cannot justify two electrically distinct DUT readings.
            if distinct:
                position = w.circuit.scalar_names.get(label, label)
                require(position not in positions, f"Duplicate mapped RTL position {position}")
                positions.add(position)
                require(
                    (key, pos) not in source_wires,
                    "A separate VCD bit is required for each mapped pin",
                )
            old_wire, old_label = source_wires.setdefault((key, pos), (wire, label))
            require(
                old_wire == wire,
                f"One VCD bit maps to distinct RTL wires {old_label} and {label}. Check --probe.",
            )
            seen.add(label)
            selected.append((label, wire, key, pos))
    if window:
        require(
            len(selected) * (w.spec.last + 1) + (sum(map(len, post.times.values())) if post else 0)
            <= 32768,
            "Select at most 32,768 sampled bits",
        )
    else:
        require(len(selected) <= 128, "A continuous capture supports at most 128 channels")
        require(not after_reset or rst, "Reset anchoring requires a measured reset signal")
    require(set(masks.values()).isdisjoint(source_wires), "A presence bit aliases probe data")
    needed = {clk, *[t[2] for t in selected], *[v[0] for v in masks.values()]}
    if rst:
        needed.add(rst)
    if audit is not None:
        require(
            after_reset and set(audit.ages) == set(masks),
            "Report audit needs all qualified pins after a measured reset",
        )
        ports = resolve(names, audit.bus)
        require(
            len(ports) == 4 and ports[0][0] not in needed,
            "Use a separate four-bit report bus ordered valid, known, alarm, sticky",
        )
        output = ports[0][0]
        needed.add(output)
    # Named events are occurrences. In particular, a repeated 1 in an
    # event dump gives no level to hold between timestamps. A second
    # declaration sharing its identifier cannot make it ordinary data.
    for entry in names.values():
        if entry.key in needed and entry.nonlevel:
            raise Error(f"Cannot sample VCD {entry.nonlevel} as a digital level")
    previous = {}
    started = False
    skipped = 0
    retained = 0
    last_reset = None
    # A short assertion can reset just the asynchronous part of a
    # controller. Even after many ordinary edges the resulting state
    # need not be reachable from a sampled reset.
    guard_entry = bool(rst and w.circuit.async_ff and w.spec.start != "any")
    unmatched = None
    for at, updates in changes(tokens, widths, needed):
        clocks = updates.get(clk, [])
        old = previous.get(clk)
        rising = old == "0" and clocks and clocks[-1] == "1"
        # Asynchronous reset between two otherwise quiet edges invalidates
        # the modeled transition. Reject even a pulse confined to one tick.
        if rst and w.circuit.async_ff and (started or (rising and skipped >= settings["skip"])):
            require(
                all(v == str(1 - w.spec.active) for v in updates.get(rst, ())),
                "Asynchronous reset asserted or unknown during the capture",
            )
        if clocks:
            require(len(set(clocks)) == 1, "Multiple clock values at one VCD timestamp")
            new = clocks[-1]
            require(new in "01", "Unknown VCD clock value")
            if old == "0" and new == "1":
                reset_value = previous.get(rst) if rst else None
                if skipped < settings["skip"]:
                    skipped += 1
                    if guard_entry:
                        if reset_value == str(w.spec.active):
                            unmatched = None
                        elif reset_value not in ("0", "1"):
                            unmatched = at
                else:
                    if rst:
                        if not started and after_reset:
                            require(
                                last_reset == str(w.spec.active),
                                "Select the first sample after a measured reset edge",
                            )
                        require(
                            reset_value == str(1 - w.spec.active),
                            "Reset is active or unknown inside the capture",
                        )
                    if not started and unmatched is not None:
                        raise Error(
                            f"Asynchronous reset asserted or unknown at VCD tick {unmatched} "
                            "before entry. Select a new interval after a measured reset edge."
                        )
                    started = True
                    readings = []
                    if audit is not None:
                        audit.start(previous.get(output, "xxxx"))
                    for label, wire, key, pos in selected:
                        value = previous[key][pos] if key in previous else "x"
                        if masks:
                            code, j = masks[label]
                            flag = previous[code][j] if code in previous else "x"
                            if audit is not None:
                                audit.lane(label, flag, value)
                            presence[label].append(int(flag) if flag in "01" else 2)
                            if flag != "1":
                                value = "x"
                        readings.append((label, wire, value))
                    if post:
                        post.observe(retained, at, selected, previous, updates, rst)
                        retained += 1
                    yield at, readings
                last_reset = reset_value
        if guard_entry and not started and rst in updates:
            # Apply *all* same-tick changes after the sampled edge, even
            # when a second #N block restores the inactive level. Repeating
            # the level of a reset already seen on an edge is harmless.
            level = previous.get(rst)
            for value in updates[rst]:
                if value in "xz" or (value != level and value == str(w.spec.active)):
                    unmatched = at
                level = value
        previous.update((key, words[-1]) for key, words in updates.items())


def sample(w, data: bytes, settings, *, distinct=False):
    times, facts = [], []
    missing = 0
    post = None
    if "post" in settings:
        validate(settings)
        post = PostPanel(w, settings)
    stream = edges(
        w,
        data,
        settings,
        after_reset=w.spec.start == "reset",
        window=True,
        distinct=distinct or bool(post),
        post=post,
    )
    for t, (at, row) in enumerate(stream):
        times.append(at)
        for label, wire, value in row:
            if value in "xz":
                missing += 1
            else:
                ref = guarded_read(w.circuit, wire, t)
                facts.append(Fact(label, t, value == "1", ref))
        if post and t in post.times:
            row = post.refs[t]
            missing += len(post.times[t]) - len(row)
            facts.extend(Fact(label, t, value, ref, post=True) for label, value, ref in row)
        if len(times) == w.spec.last + 1:
            return Capture(settings, times, facts, missing, post)
    raise Error(
        f"Found {len(times)} selected rising edges. Need {w.spec.last + 1} after skipping {settings['skip']}."
    )
