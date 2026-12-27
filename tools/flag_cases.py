"""Rebuild the two OpenTitan cases and their shared offline replay archive."""

from pathlib import Path
from tempfile import TemporaryDirectory

from allocation_lab import ROOT, materialize, unpack
from deep_lab import sources as filter_sources

from wirewitness.allocation_viewer import _download
from wirewitness.capture import tap_bus
from wirewitness.common import canonical, digest, execute, parse_json
from wirewitness.engine import Project, manifest, read_files
from wirewitness.qualify import Qualification
from wirewitness.scan import Scan
from wirewitness.scan_viewer import case
from wirewitness.spec import load_project, require
from wirewitness.viewer import zip_files

HERE = ROOT / "integration/erasures/qualified"
NAME = "flag-lab.zip"
CASES = {"marked": "Filter · recorded", "changed": "Filter · Known flipped"}
CORE = {"closed.ww", "proof.json", "report.json"}
MONITOR = CORE | {
    "qualification.json",
    "instrumented.sv",
    "monitor.sv",
    "replay_tb.sv",
    "step.sv",
    "step.ys",
}
SCAN = CORE | {"scan.json", "timeline.csv", "manifest.json"}


def sources():
    data = (HERE / "marked.vcd").read_bytes()
    before, after = b"#17049\nb1001 %\n", b"#17049\nb1101 %\n"
    require(data.count(before) == 1, "Unexpected recorded Known bit")
    return {
        **filter_sources(),
        "README.md": (HERE / "replay.md").read_bytes(),
        "marked.vcd": data,
        "changed.vcd": data.replace(before, after),
    }


def add(items, name, binding, files):
    full = {**files, "manifest.json": canonical(manifest(binding, files))}
    items.update({f"{name}/{k}": body for k, body in full.items()})


def recordings(page, qualification=None):
    """Only a fresh rendering takes an external bundle. Checks replay the embedded ZIP."""
    items = sources()
    if qualification is None:
        _, items = unpack(page, NAME, items, MONITOR, extra={f"{k}/{f}" for k in CASES for f in SCAN})
    with TemporaryDirectory() as temp:
        base = Path(temp)
        materialize(base, items)
        project = Project(*load_project(base / "project.json"), seconds=420)
        folder = qualification or base / "evidence"
        q = Qualification.replay(project, folder, eda=True, timeout=600)
        files = read_files(folder, project.binding)
        study = parse_json((HERE / "word.json").read_text())["results"]["e2-word"]
        require(
            files.keys() == MONITOR
            and digest(files["monitor.sv"]) == study["store"]["monitor_sha256"]
            and digest(items["marked.vcd"]) == study["simulation"]["vcd_sha256"]
            and [p["age"] for p in q.pins] == [0, 127, 31],
            "Different filter installation",
        )
        add(items, "evidence", project.binding, files)
        records = []
        for key, label in CASES.items():
            capture = items[key + ".vcd"]
            settings = {
                "map": tap_bus(capture, "capture.probe", q.pins),
                "present": tap_bus(capture, "capture.present", q.pins),
                "clock": "capture.clk",
                "reset": "capture.rst_n",
                "skip": 1,
            }
            options = {
                "qualification": q,
                "report_bus": "capture.flags",
                "single_flips": True,
                "target": 14,
                "anchor": "reset",
                "timeout": 600,
            }
            args = (project, capture, settings)
            if qualification is None:
                scan = Scan.replay(*args, base / key, **options)
                files = read_files(base / key, scan.binding)
            else:
                scan = Scan(*args, **options)
                scan.certify(timeout=600)
                files = scan.files()
                add(items, key, scan.binding, files)
            item = case(scan, files, label=label, capture=capture)
            del item["downloads"]["evidence.zip"]  # Both scans share the complete archive.
            records.append(item)
        check(records)
        simulate_pair(base, q.files(), records)
        return records, {NAME: _download(zip_files(items))}


def recording_edges(data):
    """Independent reader for this fixed Icarus dump, including the sampled reset."""
    header, body = data.decode("ascii").split("$enddefinitions $end")
    layout = [v for v in header.splitlines() if v.startswith("$var")]
    require(
        layout
        == [
            "$var reg 1 ! clk $end",
            '$var reg 1 " rst_n $end',
            "$var wire 3 # probe [2:0] $end",
            "$var reg 3 $ present [2:0] $end",
            "$var wire 4 % flags [3:0] $end",
        ],
        "Different OpenTitan fixture declaration",
    )
    state = {}
    widths = {"#": 3, "$": 3, "%": 4}
    clock = -1
    for tick in body.split("\n#")[1:]:
        time, *lines = tick.splitlines()
        require(time.isdecimal() and int(time) > clock, "Unordered fixture timestamp")
        clock = int(time)
        before = state.copy()
        for line in lines:
            if line.startswith("b"):
                raw, key = line[1:].split()
                require(0 < len(raw) <= widths[key] and set(raw) <= set("01xz"), "Bad fixture vector")
                state[key] = raw.rjust(widths[key], raw[0] if raw[0] in "xz" else "0")
            elif line and line[0] in "01xz":
                require(line[1:] in ("!", '"') and line[0] in "01", "Bad fixture clock or reset")
                state[line[1:]] = line[0]
            else:
                require(line in ("", "$dumpvars", "$end"), "Unsupported fixture directive")
        if before.get("!") == "0" and state["!"] == "1":
            yield time, before['"'], before["$"], before["#"], before["%"]


def original_edges(data):
    rows = list(recording_edges(data))
    require(
        len(rows) == 901 and rows[0][1] == "0" and all(r[1] == "1" for r in rows[1:]),
        "Expected one reset and 900 active edges",
    )
    return [(time, marks, pins, flags) for time, _, marks, pins, flags in rows[1:]]


def reverse(word, edit):
    """Apply one asserted reversal to a private simulation vector."""
    k = len(word) - 1 - edit["bit"]
    require(
        0 <= k < len(word) and word[k] == str(edit["before"]) and edit["before"] + edit["after"] == 1,
        "Proposed site disagrees with the sampled word",
    )
    return word[:k] + str(edit["after"]) + word[k + 1 :]


def simulate_pair(base, hardware, records):
    """Test four binary histories, preserving all unmodified recorded bits."""
    item, altered = records
    original = original_edges((base / "marked.vcd").read_bytes())
    changed = original_edges((base / "changed.vcd").read_bytes())
    pair = item["pair"]
    require(pair["target"] == 14 and pair["end"] == len(original) == 900, "Wrong witness range")
    require(item["signals"][0] == "filter_i", "Expected source on the first displayed row")
    # The two restored-Known witnesses differ at 14. A changed mark must
    # agree with the recorded clear, so both mark trials use the low word.
    candidates = altered["report"]["flag_audit"]["single_flips"]["examples"]
    middle, known, late = candidates
    paths = [("clear", known), ("failure", known), ("clear", middle), ("clear", late)]
    with (base / "witness.txt").open("x") as out:
        for side, edit in paths:
            for i, (time, present, probes, flags) in enumerate(changed):
                row = altered["rows"][i]
                value = pair[side][i][0]
                require(
                    row["time"] == time
                    and row["flags"] == flags
                    and set(value + present + flags) <= set("01"),
                    "Display disagrees with the pre-edge recording",
                )
                if i == edit["sample"]:
                    if edit["field"] == "report":
                        flags = reverse(flags, edit)
                    else:
                        require(
                            edit["field"] == "present" and probes[-1 - edit["bit"]] == "x",
                            "Expected an unrecorded payload for the proposed mark",
                        )
                        present = reverse(present, edit)
                if edit["field"] == "report":
                    require(
                        (time, present, probes, flags) == original[i],
                        "Restoring Known changed other data",
                    )
                # A wildcard may be completed to zero. Never replace a captured binary bit.
                out.write(f"{value} {present} {probes.replace('x', '0')} {flags}\n")
    # Only compile regenerated HDL and the checked-in original and testbench.
    for name in ("instrumented.sv", "monitor.sv"):
        (base / name).write_bytes(hardware[name])
    execute(
        [
            "iverilog",
            "-g2012",
            "-s",
            "flag_pair",
            "-o",
            "sim",
            HERE / "flag_pair.sv",
            "prim_filter.sv",
            "monitor.sv",
            "instrumented.sv",
        ],
        cwd=base,
    )
    output = execute(["vvp", "-n", "sim"], cwd=base, timeout=600)
    require("Matched all four histories at 900 edges each" in output, "Incomplete pair simulation")
    print(output.splitlines()[0])


def check(records):
    a, b = records
    ok, bad = (item["report"]["flag_audit"] for item in records)
    require(
        a["report"]["focus"] == b["report"]["focus"]
        and a["report"]["focus"]["verdict"] == "ambiguous"
        and a["lanes"] == b["lanes"]
        and [p["marks"][14 + p["age"]] for p in a["lanes"]] == ["0"] * 3
        and a["pair"] == b["pair"]
        and ok["status"] == "match"
        and ok["exact"] == len(a["rows"]) == 900
        and ok["single_flips"] == {"status": "not_needed", "count": None}
        and bad["status"] == "mismatch"
        and bad["single_flips"]["count"] == 3
        and [
            (x["sample"], x["field"], x["bit"], x["before"], x["after"])
            for x in bad["single_flips"]["examples"]
        ]
        == [(45, "present", 2, 0, 1), (141, "report", 2, 1, 0), (141, "present", 1, 0, 1)]
        and bad["first_mismatch"]
        == {
            "sample": 141,
            "time": "17050",
            "source": 14,
            "observed": "1101",
            "expected": ["1001"],
            "reports": {"start": 141, "needs_reset": False},
        }
        and b["rows"] == [{**r, "flags": "1101"} if i == 141 else r for i, r in enumerate(a["rows"])],
        "The single altered flag must preserve every event verdict and both witness histories",
    )
