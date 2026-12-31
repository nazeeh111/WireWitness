"""Check calls, replies and the entire monitor source without decoding command fields."""

import json
from hashlib import sha256

from recovery_lab import EXAMPLE, PAGE, ROOT, archived_files

# Prefix byte count, suffix byte count, prefix digest, suffix digest, row count.
FRAMING = {
    "commands": (
        1675,
        131,
        "3c28bb8a0f6bc58d1c8cb7fb1bfe6c52bbb3de7082a07fa31aabab420559a5f1",
        "91a2b4bee156caee12cef4e0f8227f7b3e95f07fd9b26278e6e80c35ef1bd55b",
        28,
    ),
    "responses": (
        74,
        72,
        "7908fc6c6b0f88d35063f65e9b2a64470a93a1be58e9db4d30853e2cc25fb697",
        "394a08da5aea316c83bcfef40be17342ac0a0f75d99537fc2712970a3ae212c0",
        14,
    ),
}


def digest(data):
    return sha256(data).hexdigest()


def block(name, data):
    begin, end, header, trailer, count = FRAMING[name]
    if digest(data[:begin]) != header or digest(data[-end:]) != trailer:
        raise ValueError(f"Unexpected {name} framing")
    rows = data[begin:-end]
    if not rows.endswith(b"\n") or rows.count(b"\n") != count:
        raise ValueError(f"Expected {count} LF-terminated {name} rows")
    return rows


def literal(name, rows):
    if not rows.endswith(b"\n"):
        raise ValueError(f"Missing final LF in {name}")
    values = ",\n    ".join(
        "[ " + ",".join(map(str, line + b"\n")) + " ]" for line in rows[:-1].split(b"\n")
    )
    return f"\nabbrev pub {name} : List (List ℕ)\n{name} = [\n    {values} ]\n"


def compare(commands, responses, monitor, quoted):
    expected = (
        "-- tools/check_lanes.py compares each row including the final LF.\n"
        "from std.List use List, [], ◌∷◌\n"
        "from std.Nat use ℕ\n"
    )
    receipt = {}
    for name, data in (("commands", commands), ("responses", responses)):
        body = block(name, data)
        expected += literal(name, body)
        receipt[name] = {
            "file_sha256": digest(data),
            "block_sha256": digest(body),
            "block_bytes": len(body),
        }
    expected += literal("recovered", monitor)
    if expected.encode() != quoted:
        raise ValueError("AnTT quotations differ from literal bytes")
    return receipt


def verify(quote=None):
    """Bind the fixture and published readback to the concrete AnTT literals."""
    if quote is None:
        quote = ROOT / "theory/lanes/Bytes.antt"
    files = archived_files(PAGE.read_bytes())
    answers = (EXAMPLE / "readings.txt").read_bytes()
    result = compare(files["readback.sv"], answers, files["recovered.sv"], quote.read_bytes())
    report = json.loads(files["report.json"])
    binding = report["binding"]
    if (
        binding["readback_sha256"] != digest(answers)
        or binding["vcd_sha256"] != [digest((EXAMPLE / "capture.vcd").read_bytes())]
        or report["alarm_words"] != [1, 3, 5, 7, 9, 11, 13, 14]
        or report["observations"][0]
        != {"source": 1, "edge": 31, "signal": "alarm", "words": [14], "value": 1}
    ):
        raise ValueError("Published seven-lane measurement changed")
    return {
        **result,
        "capture_sha256": binding["vcd_sha256"][0],
        "entry_sha256": digest(files["entry.json"]),
        "recovered_sha256": digest(files["recovered.sv"]),
        "recovered_bytes": len(files["recovered.sv"]),
        "controller_sha256": digest((EXAMPLE / "branch_test.sv").read_bytes()),
        "device_sha256": digest((EXAMPLE / "device.sv").read_bytes()),
    }


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2, sort_keys=True))
    print("Bytes match. Run make check-logic to check the theorems in both kernels.")
