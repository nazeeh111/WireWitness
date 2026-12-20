"""Reject false rail identities and incorrect closure claims on the emitted transfer graphs."""

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from deps import check_source


def check(upstream, wd):
    check_source(upstream)
    std = upstream / "antt/lib"
    project = {
        "name": "transfer",
        "mounts": {"std": str(std), "native": str(std / "native")},
        "native-extensions": ["nat"],
    }
    source = (ROOT / "theory/transfer/Lib.antt").read_text()
    bad = Path(__file__).with_name("rejected_factors.antt.txt").read_text()
    expected = set(re.findall(r"^([a-z-]+) = refl$", bad, re.MULTILINE))
    if len(expected) != 12:
        raise SystemExit("Missing a false claim")
    (wd / "src").mkdir()
    (wd / "antt-project.json").write_text(json.dumps(project))
    shutil.copyfile(ROOT / "kernel/specs/Lib.antt", wd / "src/Nand.antt")
    admitted = None
    for case in ("original", "mutations"):
        (wd / "src/Lib.antt").write_text(source if case == "original" else source + "\n" + bad)
        p = subprocess.run(
            ["antt", "check", "--no-cache", "--arena-nodes", "4194304", "-j", "1", "src"],
            text=True,
            capture_output=True,
            cwd=wd,
            timeout=300,
            check=False,
        )
        log = p.stdout + p.stderr
        count = re.search(
            r"^src/Lib\.antt: (\d+) declaration\(s\) admitted, (\d+) rejected, 0 with holes$",
            log,
            re.MULTILINE,
        )
        if not count or not re.search(
            r"^src/Nand\.antt: \d+ declaration\(s\) admitted, 0 rejected, 0 with holes$",
            log,
            re.MULTILINE,
        ):
            raise SystemExit("Incomplete check\n" + log[-1500:])
        if case == "original":
            if p.returncode or int(count[2]) != 0:
                raise SystemExit("Original library failed\n" + log[-1500:])
            admitted = int(count[1])
        else:
            failed = set(re.findall(r"TypeMismatch: in `([a-z-]+)`", log))
            if (
                p.returncode != 1
                or int(count[1]) != admitted
                or int(count[2]) != len(expected)
                or failed != expected
            ):
                raise SystemExit("Unexpected rejection set\n" + log[-1500:])
            print(f"Original {admitted} declarations accepted. Rejected", *sorted(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    parser.add_argument(
        "--keep", type=Path, help="retain the temporary AnTT project in a fresh directory"
    )
    args = parser.parse_args()
    if args.keep:
        args.keep.mkdir(parents=True, exist_ok=False)
        check(args.upstream.resolve(), args.keep.resolve())
    else:
        with tempfile.TemporaryDirectory(prefix="ww-factors-") as temp:
            check(args.upstream.resolve(), Path(temp))
