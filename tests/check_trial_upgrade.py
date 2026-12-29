"""Linux integration tests against byte-pinned 0.10.0 and 0.11.0 distributions."""

import argparse
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness.common import canonical, digest, parse_json
from wirewitness.engine import read_files, write_files
from wirewitness.spec import require

RELEASES = {
    "f32a6b45519ed491c90f84ce01ffd8205669d56f81c73df3538cc686f866ad08": "0.10.0",
    "95c61a4a26cb06ee1a01d171609e3afc87d88d485ff176fe37729e69008535ab": "0.11.0",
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


def check(body, work):
    version = RELEASES.get(digest(body))
    require(version, "Expected a pinned 0.10.0 or 0.11.0 Linux archive")
    release = work / f"wirewitness-{version}-linux-x86_64"
    project = (
        ROOT / "examples/trial/boot_window" / ("project.json" if version == "0.10.0" else "wide.json")
    )
    subprocess.run(["tar", "-xzf", "-", "-C", work], input=body, check=True, timeout=120)
    check_build(work, release, version)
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
    # Previously released scripts cannot describe the new pin map.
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
