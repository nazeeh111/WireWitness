"""Independent bounded SAT audit. Run from the source root with Yosys on PATH."""

import re
from hashlib import sha256
from itertools import combinations
from pathlib import Path
from subprocess import check_output

if not __debug__:
    raise SystemExit("Run this SAT check without Python optimization flags")


def read(path, expected):
    data = Path(path).read_bytes()
    assert sha256(data).hexdigest() == expected
    return data.decode()


fixture = read(
    "benchmarks/explanations/line/fixture.py",
    "8963a87673ce20b1abe0902952d5084af56400c3c1bc0ecde203070da9ca334e",
)
src = ""
for name, digest in [
    ("draw_line_1d.sv", "716f734eedb952c61c253d40bf4803d9e2cec7b4350bee589da48433c8edd326"),
    ("line_source.sv", "bc3cb89cb7c75f5a3fab1ed1bc89e85bb53b511e4d8be634bc76794ad5ba7010"),
]:
    assert digest in fixture
    src += "read_verilog -sv <<RTL\n" + read("integration/line_trial/" + name, digest) + "\nRTL\n"
src += "prep -top line_source -flatten\n"
# Left-to-right samples immediately before active rising edges of fixture VCD.
observed = {
    "req": "10000001",
    "oe": "11101011",
    "drawing": "01101010",
    "busy": "01111110",
    "done": "00000001",
}
assert re.findall(r"tick\(([01]),([01])\)", fixture) == [
    ("0", "0"),
    *zip(observed["req"], observed["oe"], strict=True),
]


def facts(**signals):
    return {(s, t): int(v) for s, bits in signals.items() for t, v in enumerate(bits)}


recording = facts(**observed)
queries = {}


def add(name, args, reset=True):
    # Yosys step 1 is reset, step 2 is active cycle 0, step 7 is 5.
    cmd = "sat -seq 9 -show rst,req,oe,busy,drawing,done,x -set rst 0"
    if reset:
        cmd += " -set-at 1 rst 1"
    queries[name] = cmd + "".join(f" -set-at {t + 2} {s} {v}" for (s, t), v in args.items())


add("recorded", recording)
for label, cond in [("drawing", {("drawing", 5): 0}), ("oe", {("oe", 5): 0})]:
    cond[("done", 7)] = 1
    add((label, "idle"), {**cond, ("busy", 5): 0})
    if label == "drawing":
        add((label, "enabled"), {**cond, ("oe", 5): 1})
    for x in range(16):
        add((label, x), {**cond, ("x", 5): x})
    add((label, "missing reset"), {**cond, ("busy", 5): 0}, False)
partial = {("busy", 5): 1, ("oe", 5): 0}
for done in (None, 0, 1):
    for x in range(16):
        cond = {**partial, ("x", 5): x}
        if done is not None:
            cond[("done", 7)] = done
        add(("partial", done, x), cond)
# Compact witnesses to all non-forcing singletons and pairs.
for k in (1, 2, 4):
    for fifth in "01":
        oe = list(observed["oe"])
        oe[k], oe[5] = "0", fifth
        add(f"variant{k}{fifth}", facts(req=observed["req"], oe=oe))
add("variant_idle", facts(req="00000000", oe=observed["oe"]))
add("continued", facts(req=observed["req"], oe="11101001"))
add("early", facts(req=observed["req"], oe="11100011"))
print(check_output(["yosys", "-V"], text=True).strip(), flush=True)
out = check_output(
    ["yosys", "-Q", "-T", "-s", "-"], input=src + "\n".join(queries.values()) + "\n", text=True
)
parts = out.split("SAT solving finished - ")[1:]
assert len(parts) == len(queries)
models = {}
for label, result in zip(queries, parts, strict=True):
    if result.startswith("no model found."):
        models[label] = None
        continue
    assert result.startswith("model found:")
    rows = re.findall(r"^\s*(\d+)\s+\\(\w+)\s+(-?\d+)\s+", result, re.MULTILINE)
    m = {(s, int(i) - 2): int(d) % 16 for i, s, d in rows}
    assert len(m) == 63
    models[label] = m


def bits(m, s):
    return "".join(format(m[s, i], "x") for i in range(8))


def event(m):
    return (m["busy", 5], m["oe", 5], m["x", 5]) == (1, 0, 3)


def show(name):
    m = models[name]
    print(name, *(s + "=" + bits(m, s) for s in [*observed, "x"]), "target=" + str(event(m)))


show("recorded")
assert event(models["recorded"]) and all(models["recorded"][k] == v for k, v in recording.items())
for s in ("drawing", "oe"):
    print(s + "@5=0 with done@7=1, SAT x values", [x for x in range(16) if models[s, x]])
    assert [x for x in range(16) if models[s, x]] == [3]
    assert models[s, "idle"] is None and models["drawing", "enabled"] is None
    print("busy@5=0 excluded with reset, possible without reset")
    show((s, "missing reset"))
for done in (None, 0, 1):
    xs = [x for x in range(16) if models["partial", done, x]]
    print("Partial, done@7", done, "SAT x values", xs)
    assert xs == ([3] if done == 1 else [0, 1, 2, 3])
    for x in xs:
        show(("partial", done, x))
matches = []
for name, pixel in [("continued", 3), ("early", 2)]:
    show(name)
    m = models[name]
    assert (m["busy", 5], m["oe", 5], m["done", 7], m["x", 5]) == (1, 0, 0, pixel)
for name in queries:
    if isinstance(name, str) and name.startswith("variant"):
        show(name)
        m = models[name]
        assert not event(m)
        matches.append({k for k, v in recording.items() if m[k] == v})
for n in (1, 2):
    gaps = [r for r in combinations(recording, n) if not any(set(r) <= a for a in matches)]
    print("Observation count", n, "subsets without a negative witness:", gaps)
    expected = [] if n == 1 else [(("oe", 5), ("done", 7)), (("drawing", 5), ("done", 7))]
    assert gaps == expected
print("Checks passed for", len(models), "SAT queries.")
