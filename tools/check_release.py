#!/usr/bin/env python3
"""Check the candidate against the versioned checkout before executing it."""

import argparse
import json
import os
import subprocess
import tarfile
import tempfile
from pathlib import Path

from release import PACKAGE, files


def check(path: Path, notices=None):
    expected = files(notices=notices)
    with tempfile.TemporaryDirectory(prefix="wirewitness release ") as temp:
        root = Path(temp)
        with tarfile.open(path, "r|gz") as archive:
            for item in archive:
                name = item.name.removeprefix(PACKAGE + "/")
                if not item.isfile() or name == item.name or name not in expected:
                    raise SystemExit(f"Unexpected archive member {item.name!r}")
                data, mode = expected.pop(name)
                if (
                    item.size != len(data)
                    or item.mode != mode
                    or archive.extractfile(item).read() != data
                ):
                    raise SystemExit(f"Changed archive member {name}")
                dest = root / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as f:
                    f.write(data)
                dest.chmod(mode)
        if expected:
            raise SystemExit("Missing files " + ", ".join(sorted(expected)[:5]))
        # Ensure the source tree and another installation cannot satisfy imports.
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "WIREWITNESS_KERNEL")}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PATH"] = str(root / "build") + os.pathsep + env["PATH"]

        def run(*args):
            return subprocess.run(
                [root / "ww", *args], env=env, cwd=root, check=True, text=True, stdout=subprocess.PIPE
            ).stdout

        print(run("doctor"), flush=True)
        run("init", "project")
        run("build", "project/project.json", "-o", "result", "--timeout", "300")
        result = json.loads(
            run("verify", "project/project.json", "result", "--json", "--timeout", "300")
        )
        if result["cost"] != 2 or result["proof"] != "rattle" or not result["eda"]["monitor_replay"]:
            raise SystemExit("Unexpected installed smoke test result")
        run("studio", "--offline", "tour.html")
        if (root / "tour.html").read_bytes() != (root / "docs/demo.html").read_bytes():
            raise SystemExit("The packaged demo differs from its sources")
        print(
            "Verified archive bytes, native checker, real mailbox build, independent replay and offline studio"
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive", type=Path)
    p.add_argument("--notices", type=Path)
    args = p.parse_args()
    check(args.archive, args.notices)
