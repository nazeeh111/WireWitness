"""Build and audit the self-contained lost-pulse experiment."""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import tempfile
from base64 import b64decode
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from wirewitness.allocation import Allocation
from wirewitness.capture import changes, header
from wirewitness.common import canonical, digest, execute, tool
from wirewitness.engine import Project, manifest
from wirewitness.qualified_rtl import QualifiedRTL
from wirewitness.qualify import Qualification
from wirewitness.scan import Scan
from wirewitness.spec import load_project, require
from wirewitness.viewer import STATIC, document, encoded, zip_files

HERE = ROOT / "integration/erasures"
EXAMPLE = ROOT / "src/wirewitness/examples"
PAGE = ROOT / "docs/loss.html"
RUNS = ("fixed", "switched")
BUNDLES = ("curve", *RUNS, "qualified")
REPORTER = QualifiedRTL((1, 2), 5, 2, 3)
STUDY = json.loads((HERE / "results.json").read_bytes())
COMMANDS = """wirewitness allocate input/project.json --replay curve --data-bits 4
for name in fixed switched
do
  wirewitness scan input/project.json "$name.vcd" \\
    --from-allocation curve --plan b4 --tap-bus top.tap \\
    --present-bus top.present --clock top.clk --reset-net top.reset \\
    --skip 1 --anchor reset --at 4 --replay "$name"
done
wirewitness qualify input/project.json --replay qualified"""
GUIDE = f"""# One missing pulse

Run from this directory with the matching WireWitness release, native
checker, Yosys, Z3 and Icarus Verilog. In a source checkout, replace
`wirewitness` with the full path to `ww`. The commands below replay
the archived evidence and HDL. Use a fresh output directory and `-o`
in place of `--replay` to generate a new interactive scan report.

```sh
{COMMANDS}
```

## Simulate the original and both instrumented designs again

```sh
iverilog -g2012 -s top -o sim input/denied.sv curve/b4-monitor.sv \\
  curve/b4-attached.sv curve/b4-instrumented.sv loss_tb.sv
vvp -n sim
vvp -n sim +switch
```

## Play the same captures through the seven-bit reporter

```sh
iverilog -g2012 -s trace_tb -o check qualified/monitor.sv trace_tb.sv
vvp -n check
```

`trace.mem` contains the two presence bits followed by the two tap
bits. An absent tap is X. Run 0 is fixed and run 1 is switched. The
simulation rewrites `flags.csv`. At sample 9 expect valid, known and
alarm to read 1,1,1 in run 0 and 1,0,0 in run 1. In the second run a
zero alarm is inconclusive. `qualified` includes a standalone monitor,
both wrapper options, its source allocation record and native evidence.

Each original simulation writes `capture.vcd` with its own timestamp. The bundled VCDs
omit only the date directive. Expect zero missed alarms, then one miss
at sample 9. A missing copy may hold arbitrary data. Sample both buses
just before each rising edge. Only the flagged readings feed diagnosis.
"""
COMMON = {"closed.ww", "proof.json", "report.json"}


def paths():
    names = {"input/project.json", "input/denied.sv", "fixed.vcd", "switched.vcd"}
    for key in BUNDLES:
        files = COMMON | ({"allocation.json"} if key == "curve" else {"timeline.csv", "scan.json"})
        if key == "qualified":
            files = (
                COMMON
                | set(REPORTER.files())
                | {"qualification.json", "attached.sv", "instrumented.sv"}
            )
        names.update(key + "/" + f for f in files)
    return names | set(STUDY["files"]) | {"flags.csv"}


def collect(folder, qualified):
    items = {}
    for name in paths() - {"flags.csv"}:
        root, _, leaf = name.partition("/")
        path = (qualified / leaf) if root == "qualified" else folder / name
        items[name] = path.read_bytes()
    return {**items, "flags.csv": playback(items)}


def bundle(items):
    files = {
        **items,
        "README.md": GUIDE.encode(),
        "loss_tb.sv": (HERE / "loss_tb.sv").read_bytes(),
        "trace_tb.sv": (HERE / "qualified/trace_tb.sv").read_bytes(),
        "trace.mem": memory(items),
        "LICENSE": (ROOT / "LICENSE").read_bytes(),
    }
    for k in BUNDLES:
        raw = {p.split("/", 1)[1]: b for p, b in items.items() if p.startswith(k + "/")}
        binding = json.loads(raw["report.json"])["binding"]
        files[k + "/manifest.json"] = canonical(manifest(binding, raw))
    return files


def recording(data):
    """Read the actual pre-edge testbench levels. This is not the decoder."""
    tokens = iter(data.decode("ascii").split())
    names, widths = header(tokens)
    ids = {
        k: names["top." + k].key
        for k in ("clk", "reset", "event_in", "tap", "present", "valid", "alarm", "sticky")
    }
    previous = {}
    rows = []
    for tick, group in changes(tokens, widths, set(ids.values())):
        if group.get(ids["clk"]) == ["1"] and previous.get(ids["reset"]) == "0":
            rows.append(
                {
                    "tick": tick,
                    **{k: int(previous[v], 2) for k, v in ids.items() if k not in ("clk", "reset")},
                }
            )
        previous.update({k: v[-1] for k, v in group.items()})
    return rows


def memory(items):
    words = []
    for name in RUNS:
        for row in recording(items[name + ".vcd"]):
            flags = row["present"]
            taps = "".join(str((row["tap"] >> i) & 1) if flags & (1 << i) else "x" for i in (1, 0))
            words.append(f"{flags:02b}{taps}\n")
    require(len(words) == 32, "Expected two sixteen-clock captures")
    return "".join(words).encode()


def playback(items):
    # Never run the downloaded HDL. Bind the archived text to fresh
    # emission and replay the two recordings through the latter.
    monitor = REPORTER.rtl().encode()
    require(monitor == items["qualified/monitor.sv"], "Changed qualifier")
    with tempfile.TemporaryDirectory(prefix="ww-trace-") as wd:
        p = Path(wd)
        (p / "monitor.sv").write_bytes(monitor)
        (p / "trace.mem").write_bytes(memory(items))
        execute(
            [
                tool("iverilog"),
                "-g2012",
                "-s",
                "trace_tb",
                "-o",
                "sim",
                "monitor.sv",
                HERE / "qualified/trace_tb.sv",
            ],
            cwd=p,
        )
        execute([tool("vvp"), "-n", "sim"], cwd=p)
        return (p / "flags.csv").read_bytes()


def check(items):
    require(set(items) == paths(), "Unexpected experiment files")
    require(
        items["input/denied.sv"] == (EXAMPLE / "denied.sv").read_bytes()
        and json.loads(items["input/project.json"])
        == json.loads((EXAMPLE / "denied.json").read_bytes()),
        "Changed launch detector",
    )
    require(
        all(digest(items[k]) == v for k, v in STUDY["files"].items()),
        "Changed hardware or native proof",
    )
    curve = json.loads(items["curve/report.json"])
    require(
        curve == {k: v for k, v in STUDY["curve"].items() if k != "decision"},
        "Changed cost or hardware result",
    )
    for name in BUNDLES:
        stamp = json.loads(items[name + "/proof.json"])
        require(
            stamp["transcript_sha256"] == digest(items[name + "/closed.ww"]),
            "Different native transcript",
        )
    extra = json.loads(items["qualified/report.json"])
    require(
        json.loads(items["qualified/qualification.json"])
        == {
            "format": "wirewitness.qualified/1",
            "allocation": json.loads(items["curve/allocation.json"]),
            "plan": "b4",
            "block": 3,
        }
        and extra["binding"] == curve["binding"]
        and extra["plan"] == "b4"
        and extra["monitor"]
        == {**REPORTER.stats(), "trits": 4, "block": 3, "data_codes": 81, "data_bit_floor": 7}
        and all(items["qualified/" + k] == v.encode() for k, v in REPORTER.files().items()),
        "Changed qualifier subject or packing",
    )
    flags = list(csv.reader(items["flags.csv"].decode().splitlines()))
    require(
        len(flags) == 33 and flags[0] == ["run", "sample", "valid", "known", "alarm", "sticky"],
        "Unexpected recorded flag count",
    )
    cases = {}
    for case, name in enumerate(RUNS):
        ref = STUDY["cases"][name]
        data = items[name + ".vcd"]
        timeline = items[name + "/timeline.csv"]
        require(
            data == (HERE / (name + ".vcd")).read_bytes()
            and digest(data) == ref["vcd"]
            and digest(timeline) == ref["timeline"],
            "Changed capture or timeline",
        )
        report = json.loads(items[name + "/report.json"])
        require(
            all(report[k] == ref[k] for k in ("focus", "counts", "delivery", "questions"))
            and report["binding"]["capture"] == ref["vcd"],
            "Changed diagnosis",
        )
        rows = recording(data)
        diagnoses = list(csv.DictReader(timeline.decode().splitlines()))
        require(len(rows) == len(diagnoses) == 16, "Wrong recording size")
        for i, (row, dx) in enumerate(zip(rows, diagnoses, strict=True)):
            require(
                row["tick"] == int(dx["time"]) == 15 + 10 * i
                and row["event_in"] == int(i in (4, 7))
                and row["present"] == (1 if name == "switched" and i == 6 else 2)
                and row["valid"] == int(i >= 7)
                and row["alarm"] == int(i == 12 or name == "fixed" and i == 9)
                and int(dx["known_mask"], 16) == row["present"] << 1
                and int(dx["observed_word"], 16) == (row["tap"] & row["present"]) << 1,
                "Testbench and decoded samples differ",
            )
            # A sample's scan row describes its own launch. At the
            # monitor outputs we must instead consult the launch five clocks earlier.
            verdict = diagnoses[i - 5]["verdict"] if i >= 7 else "ambiguous"
            known = int(verdict != "ambiguous")
            require(
                list(map(int, flags[1 + 16 * case + i]))
                == [case, i, row["valid"], known, row["alarm"], row["sticky"]]
                and (verdict == "failure") == bool(row["alarm"]),
                "Icarus qualifier, original alarm and delayed diagnosis disagree",
            )
            row.update(
                known=known,
                verdict=dx["verdict"],
                delivery=dx["delivery"],
                decided=int(dx["decided_at"]) if dx["decided_at"] else None,
            )
        detail = json.loads(items[name + "/scan.json"])["detail"]
        require(
            detail["target"] == 4 and detail["end"] == (6 if name == "fixed" else 16),
            "Unexpected witness",
        )
        cases[name] = {"rows": rows, "detail": detail, "summary": ref}
    return curve, cases


def payload(items):
    curve, cases = check(items)
    web = bundle(items)
    files = {
        k: web[k]
        for k in (
            "switched.vcd",
            "fixed.vcd",
            "curve/b3-monitor.sv",
            "curve/b4-monitor.sv",
            "qualified/monitor.sv",
        )
    }
    files["denied-lab.zip"] = zip_files(web)
    return {
        "curve": curve,
        "qualified": json.loads(items["qualified/report.json"]),
        "runs": cases,
        "commands": COMMANDS,
        "downloads": {
            k: {"data": encoded(b), "bytes": len(b), "sha256": digest(b)} for k, b in files.items()
        },
    }


def render(items):
    return document(
        "loss.html",
        (STATIC / "loss.css").read_text(),
        (STATIC / "loss.js").read_text(),
        payload(items),
    )


def saved():
    record = json.loads(PAGE.read_bytes().split(b'id="experiment">')[1].split(b"</script>")[0])
    raw = b64decode(record["downloads"]["denied-lab.zip"]["data"], validate=True)
    with ZipFile(io.BytesIO(raw)) as z:
        require(
            len(z.namelist()) < 48 and sum(x.file_size for x in z.infolist()) < 2_000_000,
            "Oversized exercise",
        )
        return {k: z.read(k) for k in paths()}


def replay(items):
    with tempfile.TemporaryDirectory(prefix="ww-loss-") as td:
        root = Path(td)
        for key, data in bundle(items).items():
            dst = root / key
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
        p = Project(*load_project(root / "input/project.json"), seconds=420)
        Allocation.replay(p, root / "curve", timeout=420)
        for name in RUNS:
            r = json.loads(items[name + "/report.json"])
            scan = Scan.replay(
                p,
                items[name + ".vcd"],
                r["settings"],
                root / name,
                anchor="reset",
                target=4,
                timeout=420,
            )
            require(scan.report() == r, "Changed captured evidence")
        Qualification.replay(p, root / "qualified", timeout=420)
        require(playback(items) == items["flags.csv"], "Changed known flag simulation")
        print("Replayed both price points, both recordings and the seven-bit reporter")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--from-study", type=Path, help="result of integration/erasures/run.py")
    p.add_argument("--qualification", type=Path, help="b4 --block 3 qualification of the study curve")
    p.add_argument(
        "--render", action="store_true", help="rebuild the page using the validated downloads"
    )
    p.add_argument("--replay", action="store_true", help="replay with native and hardware tools")
    args = p.parse_args()
    items = (
        collect(args.from_study, args.qualification or args.from_study / "qualified")
        if args.from_study
        else saved()
    )
    html = render(items)
    if args.render:
        PAGE.write_bytes(html)
    require(PAGE.read_bytes() == html and saved() == items, "The public loss experiment is stale")
    if args.replay:
        replay(items)
    print(PAGE.name, len(bundle(items)), "files", digest(zip_files(bundle(items))))


if __name__ == "__main__":
    main()
