"""Linux integration tests against byte-pinned 0.10.0 through 0.13.0 distributions."""

import argparse
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "tools")]

from wirewitness.common import canonical, digest, parse_json
from wirewitness.engine import read_files, write_files
from wirewitness.spec import require

RELEASES = {
    "c6b48dee6aff634435a175b070d01c0fcac26620782ea8d8df67521f0d5ab39e": "0.13.0",
    "f32a6b45519ed491c90f84ce01ffd8205669d56f81c73df3538cc686f866ad08": "0.10.0",
    "95c61a4a26cb06ee1a01d171609e3afc87d88d485ff176fe37729e69008535ab": "0.11.0",
    "126e7f500b836f26442de9cd00c8bd66d98a0298696244665148c0d06c07dc76": "0.12.0",
}
MAILBOX = ROOT / "src/wirewitness/examples/mailbox.json"


def run(root, *args, reject=None):
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    for program in ("kernel", "replay"):
        env["WIREWITNESS_" + program.upper()] = str(root / "build" / ("wirewitness-" + program))
    result = subprocess.run(
        [root / "ww", *args, "--json"],
        capture_output=True,
        check=False,
        env=env,
        timeout=300,
    )
    message = (result.stdout + result.stderr).decode(errors="replace")
    if reject:
        require(result.returncode == 2 and reject in message, message)
        return None
    require(result.returncode == 0, message)
    return parse_json(result.stdout.decode())


def tamper(work, project, source, page, name):
    """Recompute the untrusted manifest so only the renderer check can reject the page."""
    binding = parse_json((source / "manifest.json").read_text())["binding"]
    files = read_files(source, binding)
    files["report.html"] = page
    altered = work / name
    write_files(altered, binding, files)
    run(
        ROOT,
        "trial",
        project,
        "--replay",
        altered,
        "--no-eda",
        reject="Regenerated report.html does not match",
    )


def check_build(work, release, version):
    """The producer version may change on replay. The certified price may not."""
    original = work / "mailbox"
    old = run(release, "build", MAILBOX, "-o", original)
    require(old["version"] == version and old["cost"] == 2, f"Unexpected {version} mailbox report")
    files = read_files(original, old["binding"])
    require(files["report.json"] == canonical(old), "Saved mailbox report differs from CLI output")
    current = run(ROOT, "verify", MAILBOX, original)
    require(current["proof"] == "rattle" and current["cost"] == old["cost"], "Mailbox replay changed")
    require(files == read_files(original, old["binding"]), "Replay changed the original mailbox")

    # Omit the optional HTML as in a browser download. Only the claimed price
    # changes. Recompute the manifest so a stale digest cannot trigger rejection.
    del files["report.html"]
    files["report.json"] = canonical({**old, "cost": 0})
    forged = work / "forged-price"
    write_files(forged, old["binding"], files)
    run(ROOT, "verify", MAILBOX, forged, "--no-eda", reject="Regenerated report.json does not match")


def simulate(work, trial, top, bench, device):
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-s",
            top,
            "-o",
            "run.vvp",
            trial / "instrumented.sv",
            device,
            bench,
        ],
        cwd=work,
        check=True,
        timeout=60,
    )
    flags = ["+waves"] if top == "ww_trial" else []
    return subprocess.check_output(["vvp", "run.vvp", *flags], cwd=work, timeout=60)


def check_axis(work, release):
    """Directly compare 0.12.0 and this checkout on the same external RTL, VCD and allowance."""
    from integration.axis_scan.trial.study import projects

    inputs = projects(work / "protocol")
    for case, edge, word, cap, cost in (
        ("quiet", 11, 3, 13, 15),
        ("free", 11, 3, 15, 19),
        ("free", 7, 10, 15, 20),
    ):
        out = work / f"{case}-{edge}"
        out.mkdir()
        trial, capture = out / "trial", out / "capture"
        project = inputs[case]
        old = run(release, "trial", project, "-o", trial)
        run(
            ROOT,
            "trial",
            project,
            "--replay",
            trial,
            "--experiment",
            capture,
            "--only",
            f"alarm@{edge}",
        )
        device = trial / "monitor.sv"
        log = simulate(out, trial, "ww_trial", capture / "experiment.sv", device)
        require(b"EXPERIMENT MATCH" in log, "Changed reference response")
        args = ("trial-diagnose", project, trial, out / "trial.vcd", "--raw-budget", str(cap))
        first = run(release, *args, "-o", out / "previous")
        require(
            first["recovery"]["clocks"] == cost + 4 and first["recovery"]["clock_lower"] == cap + 1,
            "Unexpected 0.12.0 result",
        )
        require(first == run(ROOT, *args, "--replay", out / "previous"), "Changed AXI diagnosis")
        second = run(ROOT, *args, "-o", out / "current")
        plan = second["recovery"]
        require(
            second["matching_tables"] == first["matching_tables"] == str(1 << cap)
            and second["observations"] == first["observations"]
            and len(second["observations"]) == 1
            and second["observations"][0]["value"] == 0
            and second["observations"][0]["words"] == [word]
            and plan["minimum_readings"] == cap
            and plan["clocks"] == plan["clock_lower"] == cost
            and plan["prior_clocks"] == cost + 4
            and plan["entry_states"] > 0
            and plan["direct_readings"] == plan["minimum_direct"] == 11,
            f"Changed AXI price or calibration on {case}",
        )
        if edge == 7:
            price = parse_json((out / "current/entry.json").read_text())["certificate"]
            require(price["carry_state"] == 3 and [14, 0] in price["prices"], "Missing repeat")
        for folder in ("previous", "current"):
            bench = out / folder / "readback.sv"
            answers = simulate(out, trial, "ww_readback", bench, device)
            path = out / (folder + ".txt")
            path.write_bytes(answers)
            saved = out / (folder + "-learned")
            know = run(ROOT, *args, "--readback", path, "-o", saved)
            require(
                know["alarm_words"] == old["alarm_words"]
                and know["reference_fits"]
                and know["recovery"]["clocks"]
                == (first if folder == "previous" else second)["recovery"]["clocks"]
                and simulate(out, trial, "ww_readback", bench, saved / "recovered.sv") == answers,
                "Recovered AXI alarm differs from the reference",
            )
        print(
            f"AXI {case} at edge {edge}, {1 << cap} tables. Both drives identify the same alarm in {cost + 4} and {cost} clocks."
        )


def check_diagnosis(work, release):
    """Replay an old longer route and accept answers saved before the planner changed."""
    project = ROOT / "examples/trial/branch_test/project.json"
    out, enabled = work / "original", work / "capture"
    old = run(release, "trial", project, "--keep-pins", "--drive-limit", "0", "-o", out)
    keep = ("alarm", 31)
    sites = [(q["signal"], q["edge"]) for q in old["readings"]]
    require(keep in sites, "Changed calibration site")
    omit = [
        arg
        for signal, edge in sites
        if (signal, edge) != keep
        for arg in ("--omit", f"{signal}@{edge}")
    ]
    run(release, "trial", project, "--replay", out, "--experiment", enabled, *omit)
    run(ROOT, "trial", project, "--replay", out, "--experiment", work / "new", "--only", "alarm@31")
    for file in ("experiment.sv", "fault.sv"):
        require(
            (enabled / file).read_bytes() == (work / "new" / file).read_bytes(),
            "Different enabled subset",
        )

    device = enabled / "fault.sv"
    log = simulate(work, out, "ww_trial", enabled / "experiment.sv", device)
    require(b"EXPERIMENT MATCH" in log, "Changed trial")
    args = ("trial-diagnose", project, out, work / "trial.vcd")
    prior = work / "first"
    reported = run(release, *args, "-o", prior)
    previous = {f.name: f.read_bytes() for f in prior.iterdir()}
    require(reported["recovery"]["clocks"] == 42, "Expected the earlier schedule")
    require(run(ROOT, *args, "--replay", prior) == reported, "Could not replay the earlier recovery")
    require(previous == {f.name: f.read_bytes() for f in prior.iterdir()}, "Modified the original")
    current = run(ROOT, *args, "-o", work / "second")
    require(
        current["recovery"]["clocks"] == 28 and current["recovery"]["clock_optimal"],
        "Missing improvement",
    )
    answer = work / "original.txt"
    answer.write_bytes(simulate(work, out, "ww_readback", prior / "readback.sv", device))
    args = (*args, "--readback", answer)
    learned = run(release, *args, "-o", work / "learned")
    require(learned == run(ROOT, *args), "Legacy response changed")
    require(learned == run(ROOT, *args, "--replay", work / "learned"), "Legacy response replay failed")
    require(learned["alarm_words"] == [0, 1, 2, 3, 4, 5, 14], "Changed alarm")
    print("Replayed original 42-clock result and answers. New plan needs 28 clocks.")


def check_legacy_drive(work, release):
    """An existing 25-clock answer must keep its meaning after a new search is available."""
    from integration.fanout.study import stage

    stage(work / "fanout")
    project = work / "fanout/project.json"
    trial, capture = work / "broadcast", work / "commands"
    run(
        release,
        "trial",
        project,
        "--keep-pins",
        "--drive-limit",
        "0",
        "--experiment",
        capture,
        "--only",
        "sticky@39",
        "-o",
        trial,
    )
    device = capture / "fault.sv"
    log = simulate(work, trial, "ww_trial", capture / "experiment.sv", device)
    require(b"EXPERIMENT MATCH steps=54 reads=1" in log, "Changed original trigger capture")
    args = ("trial-diagnose", project, trial, work / "trial.vcd")
    previous = work / "old-plan"
    first = run(release, *args, "-o", previous)
    require(first["recovery"]["clocks"] == 25, "Expected the earlier 25-clock drive")
    require(first == run(ROOT, *args, "--replay", previous), "Earlier plan did not replay")
    current = run(ROOT, *args, "--tighten", "-o", work / "new-plan")
    p = current["recovery"]
    require(
        p["clocks"] == p["clock_lower"] == 23 and p["direct_readings"] == 12,
        "Expected the improved 23-clock drive",
    )
    old = work / "old.txt"
    old.write_bytes(simulate(work, trial, "ww_readback", previous / "readback.sv", device))
    actual = (*args, "--readback", old)
    saved = work / "old-answers"
    before = run(release, *actual, "-o", saved)
    snapshots = {f.name: f.read_bytes() for f in saved.iterdir()}
    require(
        "report.html" in snapshots
        and before["alarm_words"] == [7, 13]
        and before == run(ROOT, *actual, "--replay", saved)
        and before == run(ROOT, *actual, "--tighten")
        and snapshots == {f.name: f.read_bytes() for f in saved.iterdir()},
        "The old answers, page or evidence changed",
    )
    # Keep the old rows but give them the new identity. The physical schedule
    # must still be checked in full, even if the user has repaired both hashes.
    forged = work / "forged.txt"
    forged.write_bytes(
        old.read_bytes().replace(first["recovery"]["test_sha256"].encode(), p["test_sha256"].encode())
    )
    run(ROOT, *args, "--readback", forged, reject="changed reading at edge")
    print("Replayed the 0.13.0 broadcaster report and its 25-clock answer. Rejected relabeled rows.")


def check(body, work):
    version = RELEASES.get(digest(body))
    require(version, "Expected a pinned Linux release from 0.10.0 through 0.13.0")
    release = work / f"wirewitness-{version}-linux-x86_64"
    project = (
        ROOT / "examples/trial/boot_window" / ("project.json" if version == "0.10.0" else "wide.json")
    )
    subprocess.run(["tar", "-xzf", "-", "-C", work], input=body, check=True, timeout=120)
    check_build(work, release, version)
    if version == "0.13.0":
        check_legacy_drive(work, release)
        return
    before, after = work / "previous", work / "current"
    old = run(release, "trial", project, "--keep-pins", "-o", before)
    saved = {f.name: f.read_bytes() for f in before.iterdir()}
    require(old == run(ROOT, "trial", project, "--replay", before), "Historical test result changed")
    require(saved == {f.name: f.read_bytes() for f in before.iterdir()}, "Replay changed old files")
    new = run(ROOT, "trial", project, "--keep-pins", "-o", after)
    require(new == run(ROOT, "trial", project, "--replay", after), "New test result changed")
    if version == "0.10.0":
        require(old["read_lower"] == 2 and not old["read_optimal"], "Expected a packing gap")
        require(new["read_lower"] == 3 and new["read_optimal"], "Expected a tight prefix bound")
    else:
        require(
            old["read_lower"] == new["read_lower"] == 7
            and old["clock_lower"] == new["clock_lower"] == 18
            and old["read_optimal"]
            and new["read_optimal"],
            "Changed eleven-bank result",
        )
        require(
            saved["closed.ww"] == (after / "closed.ww").read_bytes(), "Changed eleven-bank obligations"
        )
    for name in ("trial.sv", "monitor.sv", "instrumented.sv"):
        require(saved[name] == (after / name).read_bytes(), f"Changed {name}")
    shell = saved["report.html"]
    tamper(work, project, before, shell + b"\n", "altered")
    if version == "0.12.0":
        from drive_lab import load
        from trial_receipts import compare_lab, producers

        # An unconstrained build can produce different checker bytes. Check
        # each rendered page against its own ZIP before comparing all content
        # except the two independently validated producer identities.
        identities = producers()
        require((after / "report.html").is_file(), "Missing viewer")
        compare_lab(load(before), load(after), identities)
        if identities[0] == identities[1]:
            require(shell == (after / "report.html").read_bytes(), "Changed the 0.12.0 viewer")
        check_diagnosis(work, release)
        check_axis(work, release)
        return
    # Earlier scripts cannot describe the pin map.
    # Grafting one onto a new data payload must fail even with fresh hashes.
    marker = b'id="experiment">'
    start, tail = shell.split(marker)
    _, end = tail.split(b"</script>", 1)
    payload = (after / "report.html").read_bytes().split(marker)[1].split(b"</script>", 1)[0]
    tamper(work, project, after, start + marker + payload + b"</script>" + end, "obsolete")
    print(
        f"Replayed {version} mailbox and trial. Same trial hardware and drive. "
        "Rejected the rehashed mailbox price and both altered trial pages."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    with TemporaryDirectory(prefix="ww-previous-") as folder:
        check(parser.parse_args().archive.read_bytes(), Path(folder))
