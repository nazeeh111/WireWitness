"""Require specific false variants of both public capture theorems to fail."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from check_access_quote import stage_libraries
from check_flag_quote import IMPORTS, packed, sample, source
from deps import check_source

# Reuse the actual proof constructors but deliberately choose the wrong
# observations or claims. Every bad lemma must fail independently.
LOCAL = """
accept-flipped : Fit rows flipped true
accept-flipped = admit-row rows flipped refl

reject-original : Blocked rows recorded
reject-original = block-row rows recorded refl refl

wrong-tap : Fit ((z.1.1,z.2.1) ∷ (m.1.1,m.2.1) ∷ (a.1.2,a.2.2) ∷ []) recorded true
wrong-tap = admit-row ((z.1.1,z.2.1) ∷ (m.1.1,m.2.1) ∷ (a.1.2,a.2.2) ∷ []) recorded refl

allow-direct : Fit (collect (soften a) m z) flipped true
allow-direct = admit-row (collect (soften a) m z) flipped refl

block-late : Blocked (collect a m (soften z)) flipped
block-late = block-row (collect a m (soften z)) flipped refl refl

wrong-age : m.0 ≡ a.0 + n127
wrong-age = refl

force-original : Forcing a m z recorded
force-original = forced
"""


def changed(rows, at, field, bit, value):
    # Bit zero is on the right, independent of the display signal order.
    data = list(rows)
    r = list(data[at + 1])
    s = list(r[field])
    old = s[-1 - bit]
    if old == value:
        raise ValueError("Mutation had no effect")
    s[-1 - bit] = value
    r[field] = "".join(s)
    data[at + 1] = tuple(r)
    return data


def recording(text):
    good, bad, _ = sample()
    # Mutate every occurrence of the source column, including the type.
    # Changing only a proof argument could reject an otherwise valid claim.
    mutations = {
        "bad-reset": (changed(good, -1, 1, 0, "1"), bad),
        "bad-padding": (changed(good, 0, 3, 1, "1"), bad),
        "bad-mark": (changed(good, 45, 2, 2, "1"), bad),
        "wrong-valid": (changed(good, 133, 4, 3, "1"), changed(bad, 133, 4, 3, "1")),
        "wrong-high": (changed(good, 141, 4, 1, "1"), changed(bad, 141, 4, 1, "1")),
        "early-sticky": (changed(good, 136, 4, 0, "1"), changed(bad, 136, 4, 0, "1")),
        "no-difference": (good, good),
        "extra-difference": (good, changed(bad, 141, 4, 0, "0")),
    }
    original = packed(good, bad)
    literal = text[text.index("pub literal :") : text.index("-- Three single-observation repairs")]
    checks = []
    for name, (left, right) in mutations.items():
        altered = literal
        for key, value in packed(left, right).items():
            if value != original[key]:
                if altered.count(original[key]) != 2:
                    raise ValueError("Changed argument does not occur twice")
                altered = altered.replace(original[key], value)
        if altered == literal:
            raise ValueError("Unchanged capture")
        checks.append(altered.replace("literal", name))
    # A binary one hidden behind a low mark still admits the original
    # comparison, but cannot become a delivered zero by changing only the mark.
    # Require both modified Capture claims to pass before accepting rejection
    # of the corresponding Repairs claims.
    repair = text[text.index("pub repairs :") :]
    for name, at, bit in (("middle", 45, 2), ("late", 141, 1)):
        lanes = packed(changed(good, at, 3, bit, "1"), bad)["LANES"]
        base = "possible-" + name
        checks.append(literal.replace(original["LANES"], lanes).replace("literal", base))
        checks.append(
            repair.replace(original["LANES"], lanes)
            .replace("literal", base)
            .replace("repairs", "forbid-" + name)
        )
    return "\n".join(checks)


def check(upstream, folder, whole):
    text, _, _ = source(whole=whole)
    negative = recording(text) if whole else LOCAL
    claims = set(re.findall(r"^(?:pub )?([a-z-]+) :", negative, re.MULTILINE))
    claims -= {"possible-middle", "possible-late"}
    project, _ = stage_libraries(
        folder,
        upstream,
        text + "\n" + negative,
        {} if whole else IMPORTS,
        extensions=("nat",) if whole else (),
    )
    p = subprocess.run(
        [
            "antt",
            "check",
            "--no-cache",
            "--arena-nodes",
            "4194304",
            "--memory-limit",
            "512MiB",
            "-j",
            "1",
            "src",
        ],
        cwd=project,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    log = p.stderr + p.stdout
    failed = set(re.findall(r"TypeMismatch: in `([a-z-]+)`", log))
    if (
        not claims
        or p.returncode != 1
        or claims != failed
        or f"declaration(s) admitted, {len(claims)} rejected, 0 with holes" not in log
    ):
        raise SystemExit("Unexpected AnTT rejection set " + repr(sorted(failed)) + "\n" + log[-2000:])
    print("Rejected", len(claims), "false capture claims", *sorted(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    tree = parser.parse_args().upstream.resolve()
    check_source(tree)
    with tempfile.TemporaryDirectory(prefix="ww-bad-flags-") as tmp:
        check(tree, Path(tmp) / "local", False)
        check(tree, Path(tmp) / "recording", True)
