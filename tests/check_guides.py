"""Run the shipped getting-started shell blocks in order in a fresh working directory."""

import json
import re
import subprocess
import sys
from base64 import b64decode
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from recovery_lab import PAGE, archived_files

from wirewitness.spec import require


def blocks(name):
    return re.findall(r"```sh\n(.*?)```", (ROOT / name).read_text(), re.DOTALL)


def run(folder):
    # Use only the shipped tools and examples. Leave the user's evidence
    # alone. Output names across guides must coexist in this one directory.
    for name in ("ww", "docs", "integration", "examples"):
        (folder / name).symlink_to(ROOT / name)
    build = folder / "build"
    build.mkdir()
    for name in ("wirewitness-kernel", "wirewitness-replay"):
        (build / name).symlink_to((ROOT / "build" / name).resolve(strict=True))

    page = PAGE.read_bytes()
    archived_files(page)
    data = json.loads(page.split(b'id="experiment">', 1)[1].split(b"</script>", 1)[0])
    (folder / "diagnosis.zip").write_bytes(b64decode(data["bundle"], validate=True))
    install = blocks("docs/install.md")
    first = install[0].split('cd "$pkg"\n')[1]
    identify = blocks("docs/identify.md")
    recovery = blocks("docs/recovery.md")
    phase = blocks("docs/phase.md")
    priced = (ROOT / "docs/phase.html").read_bytes()
    archived_files(priced, prices="tighten.json")
    other = json.loads(priced.split(b'id="experiment">', 1)[1].split(b"</script>", 1)[0])
    # In the browser both downloads have the same suggested name. Keep
    # the broadcaster ZIP with its own capture and commands.
    (folder / "broadcast").mkdir()
    (folder / "broadcast/diagnosis.zip").write_bytes(b64decode(other["bundle"], validate=True))
    require(len(identify) == len(recovery) == len(phase) == 5, "Changed tutorial sequence")
    commands = [first, *blocks("README.md")[:2], *install[3:6], *identify, *recovery, *phase]
    subprocess.run(
        ["bash", "-euo", "pipefail", "-c", "\n".join(commands)], cwd=folder, check=True, timeout=900
    )
    for name in (
        "trigger",
        "result",
        "adapter",
        "build/pulse",
        "learned",
        "seven/next",
        "seven/learned",
        "broadcast/plan",
        "broadcast/learned",
        "broadcast/faster",
    ):
        require((folder / name / "report.html").is_file(), f"Missing {name} report")
    for name, words in (
        ("learned", [8, 12]),
        ("broadcast/learned", [7, 13]),
        ("broadcast/download", [7, 13]),
        ("seven/learned", [1, 3, 5, 7, 9, 11, 13, 14]),
        ("seven/diagnosis", [1, 3, 5, 7, 9, 11, 13, 14]),
    ):
        report = json.loads((folder / name / "report.json").read_bytes())
        require(report["proof"] == "rattle" and report["alarm_words"] == words, "Changed trigger")
    for name, clocks, reads in (("plan", 23, 12), ("faster", 19, 15)):
        row = json.loads((folder / "broadcast" / name / "report.json").read_bytes())["recovery"]
        require(
            row["clocks"] == row["clock_lower"] == clocks and row["direct_readings"] == reads,
            "Changed optimal cost for the broadcaster",
        )
    print(f"Ran {len(commands)} shell blocks including the post-extraction installation steps.")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="wirewitness first visit ") as tmp:
        run(Path(tmp))
