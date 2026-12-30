"""Compare the production follow-up planner with exact pair separation.

The physical enumerator in clocks.py is independent of WireWitness. It can
observe either or both signals on a single edge, and charges a reset for
each run. All costs are integral. The input here is the set of surviving
tables, so this study does not test the waveform decoder.
"""

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from clocks import Experiment, estimates, plants, require

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from wirewitness import proof, trial_cutoff
from wirewitness import trial_inference as infer
from wirewitness import trial_inference_claims as checks
from wirewitness.trial_model import Campaign


def observations(n, belief):
    tables = [t for t in range(1 << n) if belief >> t & 1]
    zero = {}
    one = {}
    free = set()
    low = {}
    for w in range(n):
        off = sum(not (t >> w & 1) for t in tables)
        if off == len(tables):
            zero[w] = 0
        elif off == 0:
            one[w] = 0
        else:
            low[w] = off
            free.add(w)
    # Only the partition and branch counts enter the planner. No
    # reading explanations or proof objects are supplied to it here.
    return tables, infer.Findings(zero, one, frozenset(free)), low


def responses(arcs, steps, tables):
    signatures = set()
    for table in tables:
        reply = []
        for step in steps:
            if step is None:
                state = sticky = 0
                continue
            s, w, state_next = arcs[step["drive"]]
            require((s, w) == (state, step["word"]), "Infeasible follow-up move")
            state = state_next
            alarm = table >> w & 1
            sticky |= alarm
            if step["raw"]:
                reply.append(alarm)
            if step["read"]:
                reply.append(sticky)
        signatures.add(tuple(reply))
    require(len(signatures) == len(tables), "Two surviving tables have identical answers")


class Receipts:
    """Batch fixed questions. The sweep supplies the free partition independently."""

    def __init__(self, native):
        self.native = native
        self.summary = Counter()
        self.stream = hashlib.sha256()
        self.pending = []
        self.gates = 0

    def add(self, question):
        require(2 not in question.seeds, "A fixed obligation must have no free wires")
        self.pending.append(question)
        self.gates += len(question.gates)
        if len(self.pending) >= 256 or self.gates >= 100000:
            self.flush()

    def flush(self):
        if not self.pending:
            return
        trees = [[0] for _ in self.pending]
        frame = proof.frame(self.pending, trees)
        if self.native:
            checked = proof.check(self.pending, trees)
            require(checked.replay_hash and checked == trees, "Missing native acceptance")
        self.stream.update(frame)
        self.summary.update(batches=1, questions=len(trees), gates=self.gates, bytes=len(frame))
        self.pending = []
        self.gates = 0

    def report(self):
        self.flush()
        if self.native:
            print(
                f"Both native programs checked {self.summary['questions']} questions", file=sys.stderr
            )
        return {**self.summary, "frames_sha256": self.stream.hexdigest()}


def audit(*, native=False):
    receipts = Receipts(native)
    rows = {2: Counter(), 3: Counter()}
    # Keep the previous ordering heuristic as a control on the same tasks.
    ordered = {2: Counter(), 3: Counter()}
    for states, n, arcs in plants():
        row = rows[states]
        row["controllers"] += 1
        e = Experiment(states, n, arcs)
        c = Campaign(
            (n - 1).bit_length(), [0], [(s, w, 0, t, i) for i, (s, w, t) in enumerate(arcs)], "boolean"
        )
        for belief in e.evidence():
            tables, f, low = observations(n, belief)
            if not f.free:
                continue
            row["ambiguous"] += 1
            k = len(f.free)
            zeros = sum(1 << j for j in f.zero)
            free = sum(1 << j for j in f.free)
            direct, base, _, _ = estimates(n, arcs, free, zeros)
            reachable, plan = infer.recovery(c, f, low)
            receipts.add(checks.isolates(c, f, reachable, plan))
            _, old_plan = infer.recovery(c, f, low, work=0)
            require(sum(q.raw for q in plan) == direct and len(plan) == k, "Bad reading budgets")
            _, separate = infer.recovery(c, f, low, separate=True)
            naive = len(infer.commands(c, separate))
            common = e.unresolved(belief)
            adversary = e.unresolved(belief, max(tables))
            previous = None
            for cap in range(direct, k + 1):
                candidate = infer.with_access(c, f, plan, cap)
                require(len(candidate) == k and sum(t.raw for t in candidate) <= cap, "Overspent")
                steps = infer.commands(c, candidate)
                prior = infer.with_access(c, f, old_plan, cap, work=0)
                before = infer.commands(c, prior)
                require(len(prior) == k and sum(t.raw for t in prior) <= cap, "Old plan overspent")
                responses(arcs, before, tables)
                responses(arcs, steps, tables)
                price = infer.clock_bound(c, f, plan, cap).lower
                for q in checks.tradeoff(c, f, reachable, plan, candidate, cap):
                    receipts.add(q)
                if price < len(steps):
                    cut = trial_cutoff.refine(c, f, cap, len(steps))
                    if cut:
                        q, doc = cut
                        receipts.add(q)
                        row["distance_certificates"] += 1
                        row["max_distance_rows"] = max(row["max_distance_rows"], len(doc["ranks"]))
                        row["distance_at_minimum_direct"] += int(cap == direct)
                    else:
                        row["unproved_clock_minima"] += 1
                best = e.optimum(common, cap, k)
                adaptive = e.optimum(adversary, cap)
                require(
                    price <= adaptive == best <= len(steps) <= naive,
                    (arcs, belief, cap, price, best, len(steps)),
                )
                control = ordered[states]
                control["shortest_proposed"] += int(best == len(before))
                control["certifiable"] += int(price == len(before))
                control["max_extra_clocks"] = max(control["max_extra_clocks"], len(before) - best)
                control["longer"] += int(len(before) > len(steps))
                control["shorter"] += int(len(before) < len(steps))
                if cap == direct:
                    require(base == price, "Prefix mismatch")
                    control["shortest_at_minimum_direct"] += int(best == len(before))
                    control["certifiable_at_minimum_direct"] += int(price == len(before))
                    control["shorter_than_separate"] += int(len(before) < naive)
                    control["fixed_clocks"] += len(before)
                    row["shorter_than_separate"] += int(len(steps) < naive)
                    row["separate_clocks"] += naive
                    row["fixed_clocks"] += len(steps)
                    row["optimal_clocks"] += best
                    row["certifiable_at_minimum_direct"] += int(price == len(steps))
                    row["shortest_at_minimum_direct"] += int(best == len(steps))
                elif cap == direct + 1:
                    row["extra_direct_can_help"] += int(best < previous)
                row["comparisons"] += 1
                row["certifiable"] += int(price == len(steps))
                row["tight_lower"] += int(price == best)
                row["shortest_proposed"] += int(best == len(steps))
                row["max_extra_clocks"] = max(row["max_extra_clocks"], len(steps) - best)
                previous = best
        e.close()
    return {"planner": rows, "ordered": ordered, "transcripts": receipts.report()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--native", action="store_true", help="check all frames in both native programs"
    )
    args = parser.parse_args()
    print(json.dumps(audit(native=args.native), sort_keys=True, indent=2))
