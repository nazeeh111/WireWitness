"""Build the trigger-test lab, check the five exports, or replay them from source."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from base64 import b64decode
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile

from deps import ROOT
from trial_receipts import compare_lab, producers

sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from integration.axis_scan.trial.study import AXIS, materials
from wirewitness.common import canonical, digest
from wirewitness.engine import manifest, read_files
from wirewitness.spec import require
from wirewitness.trial_viewer import case, render

PAGE = ROOT / "docs/drive.html"
RESERVE = ROOT / "examples/trial/reserve"
FILES = (
    "alternative.sv",
    "attached.sv",
    "closed.ww",
    "instrumented.sv",
    "monitor.sv",
    "proof.json",
    "report.json",
    "trial.json",
    "trial.sv",
)
# Reading counts are optima on the displayed drive. The unrestricted AXI
# graph also has a separate AnTT theorem covering every drive length.
CASES = {
    "quiet-cube": (
        "AXI · Conjunction · 7 clocks",
        "The skid buffer takes a beat at edge 6. A trigger that ignores input ready fires again at edge 7. Can you catch it once sticky is already high?",
        (7, 1, 3),
    ),
    "quiet-boolean": (
        "AXI · Boolean · 17 clocks",
        "Allow any combinational error on the four pins. Hold valid through a stall and keep it low just after reset. Four input words occur only after a hit.",
        (17, 4, 7),
    ),
    "free-boolean": (
        "AXI · Free inputs · 21 clocks",
        "Drop the two traffic rules. Two more pin words become possible, each requiring its own reset. This is a pin test outside normal AXI traffic.",
        (21, 4, 9),
    ),
    "long": (
        "Controller · 1 raw · 9 clocks",
        "One direct alarm reading can rule out two kinds of error at once. Waiting for that input word takes nine clocks. Try the two-read experiment to finish sooner.",
        (9, 1, 3),
    ),
    "short": (
        "Controller · 2 raw · 5 clocks",
        "With two direct alarm readings the same controller needs just five clocks. The longer drive trades four clocks for one less direct reading.",
        (5, 2, 3),
    ),
}


def project_files(slug):
    if slug.startswith("quiet-"):
        files = materials()
        files["project.json"] = files.pop("quiet.json")
        del files["hold.json"]
    else:
        folder = AXIS if slug == "free-boolean" else RESERVE
        project = (folder / "project.json").read_bytes()
        files = {k: (folder / k).read_bytes() for k in json.loads(project)["sources"]}
        files["project.json"] = project
    for k in ("LICENSE", "NOTICE"):
        files[k] = (ROOT / k).read_bytes()
    files["README.md"] = (
        "# "
        + CASES[slug][0]
        + "\n\n"
        + CASES[slug][1]
        + "\n\nUse WireWitness from https://github.com/nazeeh111/WireWitness with both "
        "native programs and the pinned EDA tools. Run from this directory. When using a source checkout, replace wirewitness with the path to its ww executable.\n\n"
        "    wirewitness trial project.json --replay evidence\n"
        "    wirewitness replay evidence/closed.ww\n\n"
        "Run the reference and the wrong implementation separately in evidence/.\n\n"
        "    cd evidence\n"
        "    iverilog -g2012 -s ww_trial -o ../good.vvp instrumented.sv monitor.sv trial.sv\n"
        "    vvp ../good.vvp\n"
        "    iverilog -g2012 -s ww_trial -o ../bad.vvp instrumented.sv alternative.sv trial.sv\n"
        "    vvp ../bad.vvp\n\n"
        "Expect the reference to pass and the alternative to fail. The ZIP always "
        "holds the original test. A separately downloaded fault.sv is for the selected "
        "reading and can replace alternative.sv on the compile command. Leave evidence "
        "unchanged for replay.\n\n"
        "To run a browser edit, return to the project directory. Save experiment.sv "
        "next to project.json and use a fresh working directory for trial.vcd.\n\n"
        "    iverilog -g2012 -s ww_trial -o experiment.vvp evidence/instrumented.sv experiment.sv\n"
        "    vvp experiment.vvp +waves\n\n"
        "The edited experiment is outside the certificate. A match means this "
        "particular fault survived the selected readings.\n"
    ).encode()
    return files


def decode(blob, project):
    """Treat the embedded archive as data. Never run a script or unpack paths."""
    raw = b64decode(blob, validate=True)
    with ZipFile(BytesIO(raw)) as z:
        expected = set(project) | {"evidence/" + k for k in (*FILES, "manifest.json")}
        require(
            len(z.infolist()) == len(expected)
            and set(z.namelist()) == expected
            and all(x.compress_type == ZIP_STORED and x.file_size < 1 << 20 for x in z.infolist()),
            "Unexpected lab contents",
        )
        for k, source in project.items():
            require(z.read(k) == source, f"Changed lab source {k}")
        return {k: z.read("evidence/" + k) for k in (*FILES, "manifest.json")}


def inspect(slug, data, project):
    title, intro, costs = CASES[slug]
    r = json.loads(data["report.json"])
    doc = json.loads(data["manifest.json"])
    binding = doc["binding"]
    cfg = json.loads(project["project.json"])
    require(
        binding["project"] == digest(canonical(cfg))
        and binding["sources"] == {k: digest(project[k]) for k in cfg["sources"]}
        and data["manifest.json"] == canonical(manifest(binding, {k: data[k] for k in FILES})),
        "Trial binding or archive member changed",
    )
    require(
        r["clock_optimal"]
        and r["read_optimal_on_drive"]
        and r["read_optimal"]
        and r["status"] == "complete"
        and (r["clocks"], len(r["raw_edges"]), len(r["readings"])) == costs
        and r["alarm_family"] == ("boolean" if slug.endswith("-boolean") else "cube")
        and r["minimum_raw"] == (4 if slug.endswith("-boolean") else 1)
        and r["assume"] == cfg.get("assume", []),
        f"Different result for {slug}",
    )
    return case(data, binding, project=project, title=title, intro=intro, slug=slug)


def run(args, folder):
    return subprocess.run(args, cwd=folder, check=True, timeout=480, capture_output=True).stdout


def fresh(slug, folder):
    family = "boolean" if slug.endswith("-boolean") else "cube"
    options = ["--raw-budget", "2"] if slug == "short" else []
    run(
        [
            ROOT / "ww",
            "trial",
            "project.json",
            "--family",
            family,
            *options,
            "--timeout",
            "300",
            "-o",
            "evidence",
        ],
        folder,
    )
    return load(folder / "evidence")


def load(folder):
    # The CLI includes its own offline page. Check the entire original
    # directory before exporting an archive that omits its enclosing view.
    binding = json.loads((folder / "manifest.json").read_bytes())["binding"]
    files = read_files(folder, binding)
    page = files.pop("report.html", None)
    require(set(files) == set(FILES), "Unexpected trial files")
    if page is not None:
        require(page == render([case(files, binding)]), "Changed offline trial view")
    return {**files, "manifest.json": canonical(manifest(binding, files))}


def replay(item, folder, data):
    """Native replay before simulation. Each fault must fail at its own site only."""
    out = folder / "evidence"
    if not out.exists():
        out.mkdir()
        for k, content in data.items():
            (out / k).write_bytes(content)
    run([ROOT / "ww", "trial", "project.json", "--replay", out, "--timeout", "300"], folder)
    run([ROOT / "ww", "replay", out / "closed.ww"], folder)
    simulate(item, folder, out)


def waveform(path, report, omitted):
    """Read Icarus samples before and after each active edge of a passing fault."""
    from wirewitness.capture import changes, header

    tokens = iter(path.read_text().split())
    signals, widths = header(tokens)
    keys = {k.removeprefix("ww_trial."): v.key for k, v in signals.items()}
    frames = iter(changes(tokens, widths, set(keys.values())))
    values = {}
    t, updates = next(frames)

    def until(limit):
        nonlocal t, updates
        while t <= limit:
            values.update({k: vs[-1] for k, vs in updates.items()})
            t, updates = next(frames, (limit + 1000000, {}))

    def value(name):
        return int(values[keys[name]], 2)

    sticky = 0
    for i, row in enumerate(report["steps"]):
        # trial.sv declares 1 ns / 1 ps and advances every 10 ns.
        until(10000 * i + 4000)
        expect = row["alarm"] if row else 0
        observed = expect ^ int(bool(row and row["word"] in omitted["flips"]))
        require(
            value("ww_sample_number") == i + 1 and value("ww_expected_alarm") == expect,
            "Wrong reference marker in exported waveform",
        )
        require(value("ww_alarm") == observed, "Wrong pre-edge alarm in exported waveform")
        if row:
            require(value("ww_probe_word") == int(row["word"] or "0", 2), "Unexpected probe word")
        for field, signal in (("raw", "alarm"), ("read", "sticky")):
            enabled = bool(row and row[field]) and (i + 1, signal) != (
                omitted["edge"],
                omitted["signal"],
            )
            require(value("ww_sample_" + signal) == enabled, "Changed reading mask")
        until(10000 * i + 6000)
        sticky = sticky | observed if row else 0
        require(
            value("ww_sticky") == sticky
            and value("ww_expected_sticky") == (row["sticky"] if row else 0),
            "Wrong post-edge sticky level in exported waveform",
        )


def simulate(item, folder, out):
    trials = json.loads(
        subprocess.check_output(
            ["node", ROOT / "tools/drive_samples.mjs"],
            input=canonical({"r": item["r"], "bench": item["bench"]}),
            timeout=60,
        )
    )
    for x, (edited, full) in zip(item["r"]["readings"], trials, strict=True):
        edge, pin = x["edge"], x["signal"]
        for code, text in enumerate((edited, full)):
            require(text.endswith(x["monitor"]), "Browser exported a different fault")
            (folder / "experiment.sv").write_text(text)
            run(
                [
                    "iverilog",
                    "-g2012",
                    "-s",
                    "ww_trial",
                    "-o",
                    "drive.vvp",
                    out / "instrumented.sv",
                    "experiment.sv",
                ],
                folder,
            )
            args = ["vvp", "drive.vvp"] + ([] if code else ["+waves"])
            p = subprocess.run(args, cwd=folder, capture_output=True, timeout=60, check=False)
            message = f"TRIAL MISMATCH edge={edge} pin={pin} " if code else "EXPERIMENT MATCH "
            require(p.returncode == code and message.encode() in p.stdout, f"Bad fault {edge} {pin}")
            if not code:
                waveform(folder / "trial.vcd", item["r"], x)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    origin = parser.add_mutually_exclusive_group()
    origin.add_argument("--build", action="store_true", help="regenerate all five native trials")
    origin.add_argument("--from-trials", type=Path, help="flat directories named by experiment")
    parser.add_argument("--render", action="store_true", help="update the page")
    parser.add_argument(
        "--replay", action="store_true", help="replay evidence and simulate every fault"
    )
    args = parser.parse_args()
    compare = args.build and not args.render
    if compare:
        identities = producers()
    if compare or not (args.build or args.from_trials):
        blob = PAGE.read_bytes().split(b'id="experiment">', 1)[1].split(b"</script>", 1)[0]
        archived = json.loads(blob)["items"]
        require([x["slug"] for x in archived] == list(CASES), "Changed experiment menu")
    items = []
    for i, slug in enumerate(CASES):
        project = project_files(slug)
        if args.build or args.replay:
            with TemporaryDirectory(prefix="ww lab ") as tmp:
                folder = Path(tmp)
                for name, source in project.items():
                    (folder / name).write_bytes(source)
                if args.build:
                    data = fresh(slug, folder)
                elif args.from_trials:
                    data = load(args.from_trials / slug)
                else:
                    data = decode(archived[i]["bundle"], project)
                item = inspect(slug, data, project)
                replay(item, folder, data)
                if compare:
                    saved = decode(archived[i]["bundle"], project)
                    published = inspect(slug, saved, project)
                    compare_lab(saved, data, identities)
                    print(slug, "fresh ZIP", digest(b64decode(item["bundle"])))
                    # Re-render the published view from the checked archive.
                    item = published
        else:
            data = (
                load(args.from_trials / slug)
                if args.from_trials
                else decode(archived[i]["bundle"], project)
            )
            item = inspect(slug, data, project)
        items.append(item)
        print(slug, len(item["r"]["readings"]), "faults", digest(b64decode(item["bundle"])))
    result = render(items, lab=True)
    if args.render:
        PAGE.write_bytes(result)
    require(PAGE.read_bytes() == result, "Changed drive lab. Regenerate with --render.")


if __name__ == "__main__":
    main()
