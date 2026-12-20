"""Time exactly one checker invocation per fresh Python process."""

import json
import resource
import subprocess
import sys
import time


def main():
    raw = sys.stdin.buffer.read()
    start = time.monotonic_ns()
    result = subprocess.run(
        sys.argv[2:], input=raw, capture_output=True, check=False, timeout=int(sys.argv[1])
    )
    wall = time.monotonic_ns() - start
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    metrics = {
        "exit": result.returncode,
        "wall_ms": round(wall / 1e6, 3),
        "cpu_ms": round(1000 * (usage.ru_utime + usage.ru_stime), 3),
    }
    if sys.platform in ("linux", "darwin"):
        metrics["maxrss_bytes"] = usage.ru_maxrss * (1024 if sys.platform == "linux" else 1)
    sys.stdout.buffer.write(json.dumps(metrics).encode() + b"\n" + result.stdout)
    if result.returncode:
        sys.stderr.buffer.write(result.stderr)


if __name__ == "__main__":
    main()
