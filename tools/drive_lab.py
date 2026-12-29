"""Build the trigger-test lab, check its exports, or replay them from source."""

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
from trial_receipts import compare_lab, lab_notices, producers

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
    "window-boolean": (
        "Setup window · Boolean · 6 clocks",
        "Two setup slots can reach any pair of banks. After that every request is denied. Try the reading puzzle below the waveform. Can two reads rule out every wrong alarm?",
        (6, 0, 3),
    ),
    "wide-boolean": (
        "Eleven banks · Boolean · 18 clocks",
        "Two setup slots, eleven banks and one denial code. Try catching every error with six readings. The point totals below the waveform show why one more is essential.",
        (18, 0, 7),
    ),
    "grant-boolean": (
        "Arbiter · Boolean · 11 clocks",
        "A grant stalls on port zero. The last sticky bit says the trigger fired, but 1,023 different alarms could have fired. Compare the two readings to see when direct access becomes essential.",
        (11, 0, 2),
    ),
    "burst-boolean": (
        "32 banks · Boolean · 44 clocks",
        "Start at any bank. The next request locks a pair until denial or reset. A burst can run forever and still visit only three banks. Turn the sticky reading at edge 4 back on to rule out 14 wrong alarms.",
        (44, 0, 12),
    ),
}


def project_files(slug):
    if slug.startswith("quiet-"):
        files = materials()
        files["project.json"] = files.pop("quiet.json")
        del files["hold.json"]
    else:
        folder = {
            "free-boolean": AXIS,
            "window-boolean": RESERVE.parent / "boot_window",
            "wide-boolean": RESERVE.parent / "boot_window",
            "burst-boolean": RESERVE.parent / "burst_window",
            "grant-boolean": ROOT / "integration/arbiter",
        }.get(slug, RESERVE)
        filename = {"wide-boolean": "wide.json", "grant-boolean": "trial.json"}.get(
            slug, "project.json"
        )
        project = (folder / filename).read_bytes()
        files = {k: (folder / k).read_bytes() for k in json.loads(project)["sources"]}
        files["project.json"] = project
    files.update(lab_notices())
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
        and r["minimum_raw"] == (1 if slug == "short" else costs[1])
        and r["assume"] == cfg.get("assume", []),
        f"Different result for {slug}",
    )
    return case(
        data, binding, project=project, title=title, intro=intro, slug=slug, clock=cfg["clock"]
    )


def run(args, folder):
    return subprocess.run(args, cwd=folder, check=True, timeout=480, capture_output=True).stdout


def fresh(slug, folder):
    family = "boolean" if slug.endswith("-boolean") else "cube"
    options = {
        "short": ["--raw-budget", "2"],
        "window-boolean": ["--keep-pins"],
        "wide-boolean": ["--keep-pins"],
        "burst-boolean": ["--keep-pins"],
        "grant-boolean": ["--keep-pins"],
    }.get(slug, [])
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


def simulate(item, folder, out):
    trials = json.loads(
        subprocess.check_output(
            ["node", ROOT / "tools/drive_samples.mjs"],
            input=canonical({"r": item["r"], "bench": item["bench"]}),
            timeout=60,
        )
    )
    from wirewitness import trial_wave

    report = json.loads((out / "report.json").read_bytes())
    for x, original, (edited, full) in zip(
        item["r"]["readings"], report["readings"], trials, strict=True
    ):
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
            wave = folder / "trial.vcd"
            require(not wave.exists(), "Expected a fresh waveform path")
            args = ["vvp", "drive.vvp", "+waves"]
            p = subprocess.run(args, cwd=folder, capture_output=True, timeout=60, check=False)
            message = f"TRIAL MISMATCH edge={edge} pin={pin} " if code else "EXPERIMENT MATCH "
            require(p.returncode == code and message.encode() in p.stdout, f"Bad fault {edge} {pin}")
            data = wave.read_bytes()
            wave.unlink()
            if not code:
                trial_wave.replay(report, data, audit_fault=original)
            try:
                trial_wave.replay(report, data)
            except trial_wave.Difference as found:
                kind = trial_wave.Mismatch if code else trial_wave.Omitted
                require(
                    type(found) is kind
                    and (found.fields["edge"], found.fields["signal"]) == (edge, pin),
                    "Fault appeared at an unexpected waveform site",
                )
            else:
                raise ValueError("The edited waveform passed the unedited schedule")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    origin = parser.add_mutually_exclusive_group()
    origin.add_argument("--build", action="store_true", help="regenerate all native trials")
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
