"""Identify a memoryless Boolean alarm from selected, possibly incomplete trials."""

from __future__ import annotations

import json
from pathlib import Path

from . import (
    capture,
    proof,
    recovery_viewer,
    trial_anchor,
    trial_cutoff,
    trial_entry,
    trial_packed,
    trial_rtl,
    trial_wave,
)
from . import trial_inference as infer
from .common import Error, Limit, canonical, digest
from .engine import Project, outside_evidence, read_files, read_record, verify_artifacts, write_files
from .spec import integer, load_project, require
from .trial import Trial
from .trial_claims import QuestionLimit
from .trial_inference_claims import claims, tradeoff

FORMAT = "wirewitness.trial-diagnosis/1"


def readback(data, identity, width, steps):
    """Accept exactly one result per request, in the generated order."""
    lines = data.decode("ascii").splitlines()
    expected = []
    for i, row in enumerate(steps, 1):
        if row and (row["raw"] or row["read"]):
            signal = "alarm" if row["raw"] else "sticky"
            word = format(row["word"], f"0{max(1, width)}b")
            expected.append((i, signal, f"WW_READ {i} {signal} {word} "))
    require(
        len(lines) == len(expected) + 2
        and lines[0] == f"WW_BEGIN {identity}"
        and lines[-1] == f"WW_END {identity}",
        "Wrong or incomplete readback for these captures",
    )
    answers = []
    for (edge, signal, prefix), line in zip(expected, lines[1:-1], strict=True):
        require(
            line in (prefix + "0", prefix + "1"), f"Missing, unknown or changed reading at edge {edge}"
        )
        answers.append((edge, signal, int(line[-1])))
    return answers


def _label(result):
    if result.conflict is not None:
        return "inconsistent"
    return "ambiguous" if result.free else "identified"


def _reference(c, rows):
    return all(any(c.table[w] for w in row.support) == row.value for row in rows)


def _schedule(c, result, minimum, plan, steps, total, low, limit):
    lower = infer.clock_bound(c, result, minimum, limit).lower
    require(lower <= len(steps), "Follow-up is shorter than its clock lower bound")
    order = []
    for i, step in enumerate(steps, 1):
        if step and (step["raw"] or step["read"]):
            q = plan[len(order)]
            order.append(
                {
                    "edge": i,
                    "signal": q.signal,
                    "word": q.word,
                    "moves": list(q.path),
                    "reset": q.reset,
                }
            )
    out = {
        "minimum_readings": len(plan),
        "minimum_direct": sum(q.raw for q in minimum),
        "direct_readings": sum(q.raw for q in plan),
        "clock_bound_at_direct": limit,
        "clocks": len(steps),
        "clock_lower": lower,
        "clock_optimal": lower == len(steps),
        "tests": order,
        "steps": steps,
    }
    if plan and total is not None:
        # Counts and the first-split ranking are host arithmetic.
        a = low[plan[0].word]
        out["first_split"] = {"if_low": str(a), "if_high": str(total - a)}
    return out


def _issued(answers, binding, steps):
    return answers is not None and answers.startswith(
        b"WW_BEGIN " + digest(canonical([binding, steps])).encode()
    )


def _route(c, result, minimum, plan, limit, low, binding, answers, legacy):
    """Leave previously solved cases alone. Strengthen unresolved prices and drives."""
    steps = infer.commands(c, plan)
    setup = infer.clock_bound(c, result, minimum, limit).lower
    if setup == len(steps):
        return plan, steps, None
    cut = trial_cutoff.refine(c, result, limit, len(steps))
    if cut:
        return plan, steps, ("clock.json", *cut)
    # A readback identifies the exact drive used by the previous compiler.
    # The parser below still checks every word, edge, signal and answer.
    if legacy or _issued(answers, binding, steps):
        return plan, steps, None
    best, checked = trial_entry.refine(c, result, low, plan, limit, setup)
    if checked is None and best == plan:
        return plan, steps, None
    claim, prices = checked if checked else (None, None)
    report = {"prior_clocks": len(steps), "certificate": prices}
    return best, infer.commands(c, best), ("entry.json", claim, report)


class Diagnosis:
    """Recompute every question from a replayed trial and original captures."""

    def __init__(self, trial, waves, answers=None, *, raw_budget=None, legacy=False, tighten=False):
        if raw_budget is not None:
            integer(raw_budget, "raw budget", 0, 256)
        c = trial.c
        require(c.family == "boolean", "Use a --family boolean trial for diagnosis")
        require(bool(waves), "Supply at least one trial VCD")
        self.trial = trial
        steps = trial.steps
        expected = trial.report()
        captures = []
        metadata = []
        for data in waves:
            try:
                readings, tick = trial_wave.measurements(expected, data, trial.project.spec.clock)
            except (StopIteration, KeyError, TypeError, IndexError) as exc:
                raise Error("Incomplete trial waveform") from exc
            captures.append(readings)
            metadata.append(
                {"vcd_sha256": digest(data), "enabled": len(readings), "terminal_mismatch_ps": tick}
            )
        rows = infer.samples(steps, captures)
        words = set(c.table)
        before = result = infer.classify(words, rows)
        self.captured = tuple(captures)
        self.initial = {**before.reasons(rows), "reference_fits": _reference(c, rows)}
        total, low = infer.count(rows, result)
        self.binding = {
            "format": FORMAT,
            "project": trial.project.binding,
            "trial_sha256": digest(canonical(trial.record)),
            "requested_direct": raw_budget,
            "vcd_sha256": [item["vcd_sha256"] for item in metadata],
        }
        self.extra = {}
        self.problems = []
        self.pending_price = None
        summary = {
            "format": FORMAT,
            "pins_lsb": trial.pins,
            "legal_words": sorted(words),
            "captures": metadata,
            "initial_status": _label(before),
            "initial_tables": None if total is None else str(total),
        }
        plan = []
        if result.conflict is None:
            reach, minimum = infer.recovery(c, result, low)
            floor = sum(q.raw for q in minimum)
            limit = min(len(minimum), max(floor, raw_budget or 0))
            plan = infer.with_access(c, result, minimum, limit)
            plan, follow, evidence = _route(
                c, result, minimum, plan, limit, low, self.binding, answers, legacy
            )
            if evidence and evidence[0] == "entry.json":
                self.binding["routing"] = "entry/1"
            # Recover a previously issued route from its header before
            # changing the drive. The full readback is still checked below.
            if answers is not None:
                tighten = not _issued(answers, self.binding, follow)
            previous = len(follow)
            if tighten and plan and (not evidence or evidence[0] != "clock.json"):
                lower = infer.clock_bound(c, result, minimum, limit).lower
                if evidence and evidence[2]["certificate"]:
                    lower = evidence[2]["certificate"]["lower"]
                if lower < previous:
                    shorter = trial_packed.solve(c, result, limit, previous - 1)
                    if shorter:
                        plan = shorter
                        follow = infer.commands(c, plan)
                    self.binding["tightening"] = "packed/1"
                    self.pending_price = (result, limit, previous)
            if limit == floor:
                minimum = plan
            self.problems.extend(claims(c, steps, rows, result, reach, minimum))
            if limit > floor:
                self.problems.extend(tradeoff(c, result, reach, minimum, plan, limit))
            schedule = summary["recovery"] = _schedule(
                c, result, minimum, plan, follow, total, low, limit
            )
            schedule["within_budget"] = raw_budget is None or raw_budget >= floor
            if evidence:
                filename, problem, record = evidence
                self.extra[filename] = canonical(record)
                if problem:
                    self.problems.append(problem)
                if filename == "clock.json":
                    schedule.update(
                        setup_lower=schedule["clock_lower"],
                        clock_lower=len(follow),
                        clock_optimal=True,
                        distance_rows=len(record["ranks"]),
                    )
                else:
                    schedule["prior_clocks"] = record["prior_clocks"]
                    if price := record["certificate"]:
                        require(price["lower"] <= len(follow), "Entry prices exceed drive length")
                        schedule.update(
                            setup_lower=schedule["clock_lower"],
                            clock_lower=price["lower"],
                            clock_optimal=price["lower"] == len(follow),
                            entry_states=len(price["ranks"]),
                        )
        else:
            self.problems.extend(claims(c, steps, rows, result, (), ()))
        if plan:
            identity = digest(canonical([self.binding, follow]))
            summary["recovery"]["test_sha256"] = identity
            summary["recovery"]["reachable_through_zero"] = sorted(reach)
            self.extra["readback.sv"] = trial_rtl.readback(
                trial.project, trial.plant.inputs, trial.pins, follow, identity
            ).encode()
        if answers is not None:
            require(bool(plan), "No readback is needed for these observations")
            observed = readback(answers, identity, len(trial.pins), follow)
            self.binding["readback_sha256"] = digest(answers)
            combined = steps + follow
            captures.append([(len(steps) + i, pin, y) for i, pin, y in observed])
            rows = infer.samples(combined, captures)
            result = infer.classify(words, rows)
            require(not result.free, "Readback did not resolve every free word")
            self.problems.extend(claims(c, combined, rows, result, (), ()))
            total = int(result.conflict is None)
        summary.update(
            status=_label(result),
            matching_tables=None if total is None else str(total),
            reference_fits=_reference(c, rows),
            observations=[
                {
                    "source": r.capture if r.capture <= len(waves) else "readback",
                    "edge": r.edge if r.capture <= len(waves) else r.edge - len(steps),
                    "signal": r.signal,
                    "value": r.value,
                    "words": sorted(r.support),
                }
                for r in rows
            ],
            **result.reasons(rows),
        )
        if result.conflict is None:

            def monitor(ones):
                return trial_rtl.fault_monitor(len(trial.pins), (), ones).encode()

            positives = result.maximum
            if result.free:
                q = plan[0]
                summary["witnesses"] = {"maximal_ones": sorted(positives), "clear_word": q.word}
                self.extra["maximum.sv"] = monitor(positives)
                self.extra["without.sv"] = monitor(positives - {q.word})
            else:
                summary["alarm_words"] = sorted(positives)
                self.extra["recovered.sv"] = monitor(positives)
        self.summary = summary
        self.trees = None

    def price(self, timeout, *, replay=None):
        """Price the deterministic drive separately. Never run Z3 on replay."""
        if self.pending_price is None:
            return
        result, limit, previous = self.pending_price
        c = self.trial.c
        plan = self.summary["recovery"]
        before = plan["clock_lower"]
        eligible = before < plan["clocks"] and len(c.moves) <= trial_anchor.MAX_MOVES
        cert = None
        if replay is not None:
            cert = read_record(replay, "tighten.json").get("certificate")
            require(eligible or cert is None, "Unexpected two-phase price")
        elif eligible:
            cert = trial_anchor.improve(c, result, limit, before, timeout)
        if cert is not None:
            try:
                question = trial_anchor.question(c, result, limit, cert)
            except QuestionLimit:
                if replay is not None:
                    raise
                cert = None
            else:
                require(before < cert["lower"] <= plan["clocks"], "Invalid two-phase lower bound")
                self.problems.append(question)
                plan.pop("entry_states", None)
                plan.update(
                    anchor_word=cert["anchor"],
                    anchor_states=len(cert["levels"]),
                    clock_lower=cert["lower"],
                    clock_optimal=cert["lower"] == plan["clocks"],
                )
        plan.update(prior_clocks=previous, prior_lower=before)
        self.extra["tighten.json"] = canonical(
            {"prior_clocks": previous, "prior_lower": before, "certificate": cert}
        )
        self.pending_price = None

    def report(self):
        return {
            **self.summary,
            "proof": "rattle" if self.trees else "unchecked",
            "counting": "host",
            "binding": self.binding,
        }

    def certify(self, trees=None, timeout=120):
        if self.pending_price:
            require(trees is None, "Missing two-phase replay data")
            self.price(timeout)
        checked = proof.check(self.problems, trees, timeout=timeout)
        require(checked.replay_hash, "Diagnosis requires the confined replay checker")
        self.trees = checked

    def render(self, files):
        return recovery_viewer.render(self, files)

    def files(self):
        return {
            **self.extra,
            "report.json": canonical(self.report()),
            **proof.artifacts(self.problems, self.trees),
        }


def describe(r):
    state = r["status"]
    print(f"{state.upper()}  ·  {len(r['observations'])} distinct recorded readings")
    count = r["matching_tables"]
    if count is not None:
        print(f"  Compatible Boolean tables on legal pin words  {count}")
    else:
        print("  Count unavailable. More than 12 connected residual positive clauses.")
    if state == "inconsistent":
        reasons = r["conflict"]
        print(
            f"  Positive reading {reasons['positive']} conflicts with negative readings {reasons['negative']}."
        )
        return
    print("  Reference " + ("fits" if r["reference_fits"] else "excluded"))
    print(
        f"  Known zero {len(r['forced_zero'])}  ·  known one {len(r['forced_one'])}  ·  free {len(r['free'])}"
    )
    if state == "identified":
        print("  Alarm high on " + (str(r["alarm_words"]) if r["alarm_words"] else "no legal words"))
        return
    p = r["recovery"]
    if not p["within_budget"]:
        print("  Direct access is insufficient. Showing the least additional access needed.")
    print(f"  Worst-case minima  {p['minimum_readings']} total, {p['minimum_direct']} direct")
    print(f"  Direct readings used  {p['direct_readings']}")
    reason = "minimum" if p["clock_optimal"] else f"lower bound {p['clock_lower']}"
    print(
        f"  Follow-up length  {p['clocks']} clocks including resets ({reason} at up to {p['clock_bound_at_direct']} direct)"
    )
    if "distance_rows" in p:
        print(
            f"  Distance certificate  {p['distance_rows']} rows, "
            f"improving the setup bound of {p['setup_lower']} clocks"
        )
    if "entry_states" in p:
        print(
            f"  Entry prices  {p['entry_states']} controller states, "
            f"improving the setup bound of {p['setup_lower']} clocks"
        )
    if "prior_lower" in p:
        print(f"  Previous interval  {p['prior_lower']} to {p['prior_clocks']} clocks")
        if "anchor_states" in p:
            word = format(p["anchor_word"], f"0{max(1, len(r['pins_lsb']))}b")
            print(f"  Two-phase prices  {p['anchor_states']} states, switching on credit for {word}")
    first = p["tests"][0]
    print(
        f"  Next test  {first['signal']} at edge {first['edge']} on word {first['word']} after reset"
    )
    if "first_split" in p:
        split = p["first_split"]
        print(f"  Remaining tables if low {split['if_low']}, if high {split['if_high']} (host count)")


def run(args):
    if args.out:
        outside_evidence(args.out)
    if len(args.vcd) > 16 or sum(f.stat().st_size for f in args.vcd) > capture.MAX_BYTES:
        raise Limit("Use at most 16 VCDs totaling 32 MiB")
    if args.readback and args.readback.stat().st_size > 1 << 20:
        raise Limit("Use a readback of at most 1 MiB")
    cfg, sources = load_project(args.project)
    if args.history is not None:
        cfg["history"] = args.history
    project = Project(cfg, sources, seconds=args.timeout, port_aliases=True)
    origin = Trial.replay(project, args.trial, args.timeout)
    diagnosis = Diagnosis(
        origin,
        [capture.read_bytes(p) for p in args.vcd],
        args.readback.read_bytes() if args.readback else None,
        raw_budget=args.raw_budget,
        # Only choose the historic route, never take a price from the bundle.
        # Binding, report, proof and exported files must all match regeneration.
        legacy=args.replay is not None and not (args.replay / "entry.json").is_file(),
        tighten=args.tighten if args.replay is None else (args.replay / "tighten.json").is_file(),
    )
    if args.replay:
        files = read_files(args.replay, diagnosis.binding)
        require(
            "replay_sha256" in read_record(files, "proof.json"), "Missing diagnosis replay checker"
        )
        diagnosis.price(args.timeout, replay=files)
        verify_artifacts(diagnosis, files, args.timeout, viewer=True)
    else:
        diagnosis.certify(timeout=args.timeout)
    if args.out:
        files = diagnosis.files()
        if recovery_viewer.printable(origin, diagnosis.summary, files):
            files["report.html"] = diagnosis.render(files)
        write_files(args.out, diagnosis.binding, files)
    r = diagnosis.report()
    if args.json:
        print(json.dumps(r, sort_keys=True))
    else:
        describe(r)
        if args.out and "report.html" in files:
            print(f"  Inspect the readings in {args.out / 'report.html'}")
        if r["status"] == "ambiguous":
            print(
                f"  Run {args.out / 'readback.sv'} with the same monitor."
                if args.out
                else "  Use -o to export the follow-up test."
            )
    return int(r["status"] == "inconsistent")


def add_parser(sub):
    p = sub.add_parser("trial-diagnose", help="identify a Boolean alarm from partial trial VCDs")
    p.set_defaults(run=run)
    p.add_argument("project", type=Path)
    p.add_argument("trial", type=Path, help="original trial evidence directory")
    p.add_argument("vcd", nargs="+", type=Path, help="trial +waves captures of the same fixed monitor")
    p.add_argument(
        "--history", type=int, choices=(0,), help="same history override used for the trial"
    )
    p.add_argument(
        "--raw-budget", type=int, help="permit additional direct readings for a shorter test"
    )
    p.add_argument(
        "--tighten",
        action="store_true",
        help="try a shorter drive and two-phase prices on open clock gaps (Z3 for discovery)",
    )
    p.add_argument("--readback", type=Path, help="output of ww_readback on the same monitor")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("-o", "--out", type=Path, help="fresh evidence and hardware directory")
    mode.add_argument("--replay", type=Path, help="rebuild and check a diagnosis from the same inputs")
    p.add_argument("--timeout", type=int, default=120, help="seconds per native check or tool")
    p.add_argument("--json", action="store_true", help="print the full report")
