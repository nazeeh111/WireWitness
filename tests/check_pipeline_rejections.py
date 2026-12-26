"""Require direct type errors at altered usages of a replayed pipeline."""

import argparse
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import check_erasure_quote
import check_pipeline_quote
from check_access_quote import stage_libraries
from check_ring_rejections import elaborate
from deps import ROOT, check_source
from scan_terms import expect


def variants(text):
    # Project denied.json has a derived event, overlapping pins, three
    # storage widths, a nonzero reset and a price break at 32 codes.
    for name, before, after, goal in (
        ("event", "steer true = (false,", "steer true = (true,", "forced"),
        ("shift", "roots = (9, (2,", "roots = (9, (3,", "linked"),
        ("pin", "pin (inr (inr (inr (inl p)))) = 2", "pin (inr (inr (inr (inl p)))) = 3", "ordered"),
        (
            "owner",
            "owner (inr (inr (inl p))) = (some (inl tt))",
            "owner (inr (inr (inl p))) = none",
            "chosen-b3",
        ),
        ("price", "fee (inl p) = 7", "fee (inl p) = 8", "chosen-b3"),
        ("storage", "works buy u → capacity 2 ≤ u", "works buy u → capacity 3 ≤ u", "minimum"),
        ("boundary", "u < capacity 5 → 7 ≤", "u ≤ capacity 5 → 7 ≤", "price-b3"),
        (
            "phase",
            "let valid = R.full 3 7 q.0 in\n    let alarm = valid && lag 2",
            "let valid = R.full 3 6 q.0 in\n    let alarm = valid && lag 2",
            "step-b2",
        ),
        ("history", "push 3 q.1 probe", "push 3 q.1 false", "step-b3"),
        (
            "sticky",
            "push 5 q.1 probe, cond alarm true q.2",
            "push 5 q.1 probe, cond alarm true false",
            "step-b5",
        ),
    ):
        expect(text.count(before) == 1, f"Missing mutation site for {name}")
        yield name, text.replace(before, after), goal


def sparse_variants(text):
    # Denied, D=5 H=2 E=1. Losing the price-seven child would exclude a
    # legal path. The full interval starts with one free age, not zero.
    for name, before, after, goal in (
        (
            "lost-child",
            ", ((1, (false, (false, (false, (false, (false, (false, tt))))))), 7)",
            "",
            "accept-b3",
        ),
        ("root", "table-b4 = [ [((1,", "table-b4 = [ [((0,", "accept-b4"),
        ("endpoint", "pin (inl p) = 9", "pin (inl p) = 8", "ordered"),
        ("bill", "fee (inl p) = 7", "fee (inl p) = 6", "price-b3"),
        ("inclusive", "u < capacity 4 → can buy-b3", "u ≤ capacity 4 → can buy-b3", "optimal-b3"),
        (
            "miswired",
            "read-b3 w (suc (suc zero)) = w 0",
            "read-b3 w (suc (suc zero)) = w 1",
            "sound-b3",
        ),
        (
            "clear",
            "device-b3 q true w = ((false, false), q.2, R.empty 3 3)",
            "device-b3 q true w = ((false, false), q.2, q)",
            "step-b3",
        ),
        (
            "overwrite",
            "device-b4 q false w =\n    let bit-0 = cond (w 0).0 (w 0).1 false",
            "device-b4 q false w =\n    let bit-0 = cond (w 0).0 (w 1).1 false",
            "step-b4",
        ),
        ("expired", "let alarm = valid && bit-3", "let alarm = valid && bit-2", "step-b3"),
        (
            "latched",
            "(bit-3, tt)))), cond alarm true q.2",
            "(bit-3, tt)))), cond alarm true false",
            "step-b4",
        ),
    ):
        expect(text.count(before) == 1, f"Missing erasure mutation site for {name}")
        yield name, text.replace(before, after), goal


def run(project, bundle, upstream, folder, *, losses=False):
    check_source(upstream)
    verifier = check_erasure_quote if losses else check_pipeline_quote
    text, _, _ = verifier.source(project, bundle)
    staged, contents = stage_libraries(folder, upstream, text, verifier.LIBRARIES, extensions=("nat",))
    (folder / "cache").mkdir()
    src = staged / "src/Lib.antt"
    rc, report, item = elaborate(staged)
    expect(
        rc == 0
        and report["verdict"] == "accepted"
        and not report["trust"]["assumed"]
        and not report["trust"]["native_warnings"]
        and not report["trust"]["on_trust_by_module"]
        and report["trust"]["native_extensions"] == ["nat"]
        and item["kernel_checked"]
        and not item["counts"]["axioms"],
        "Unmodified pipeline quotation was rejected",
    )
    try:
        cases = sparse_variants if losses else variants
        for name, changed, goal in cases(text):
            src.write_text(changed)
            rc, report, item = elaborate(staged)
            direct = {
                d["name"]: {e["kind"] for e in d["errors"]}
                for d in item["declaration_reports"]
                if d["status"] == "rejected"
            }
            expect(
                rc == 1
                and report["verdict"] == "rejected:user"
                and direct.get(goal) == {"TypeMismatch"},
                f"Expected a type error at {goal} after changing {name}, got {direct}",
            )
            print(name, sorted(direct), flush=True)
    finally:
        src.write_text(text)
    expect(all(p.read_bytes() == body for p, body in contents.items()), "Changed AnTT stage")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("bundle", type=Path)
    cli.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    cli.add_argument(
        "--losses", action="store_true", help="mutate the redundant purchase and its table"
    )
    args = cli.parse_args()
    with tempfile.TemporaryDirectory(prefix="ww-bad-pipeline-") as folder:
        run(args.project, args.bundle, args.upstream.resolve(), Path(folder), losses=args.losses)
