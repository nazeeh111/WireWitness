"""Price every reporting deadline, then optionally emit one clocked observer."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

from . import horizon_claims, horizon_graph, horizon_witness, proof, stream_traces
from .common import Budget, Limit, canonical, digest
from .engine import MAX_FILE_BYTES, Project, read_files, read_record, verify_artifacts, write_files
from .horizon_rtl import DelayedMonitor
from .plant import Plant, last_sample, reuse
from .spec import integer, load_project, require
from .validation import ice40

FORMAT = "wirewitness.horizon/1"
SYMBOLIC = "wirewitness.horizon/2"


def evidence(p, witnesses):
    traces, waves = [], {}
    total = 0
    for i, row in enumerate(witnesses):
        bad, clear = row["bad"], row["clear"]
        mark, loop = row["mark"], row["loop"]
        wave, detail = stream_traces.trace(
            p,
            bad,
            clear,
            len(bad),
            mark=mark,
            loop=loop,
            window="past_loop_end" in row,
            past_end=row.get("past_loop_end"),
        )
        name = f"pair-{i + 1}.vcd"
        waves[name] = wave.encode()
        total += len(waves[name])
        if total > MAX_FILE_BYTES:
            raise Limit("Waveforms exceed the evidence size limit")
        first = {}
        for t, (x, y) in enumerate(zip(bad, clear, strict=True)):
            diff = p.moves[x][1] ^ p.moves[y][1]
            for j, bits in enumerate(p.groups):
                if diff & bits:
                    first.setdefault(j, t)
        traces.append(
            {
                "vcd": name,
                "target": mark,
                "loop": loop,
                "last_delay": None if loop is not None else len(bad) - 1 - mark,
                **({"past_loop_end": row["past_loop_end"]} if "past_loop_end" in row else {}),
                "first_difference": [first.get(j) for j in range(len(p.groups))],
                "paths": detail["paths"],
            }
        )
    if len(waves) > 8:
        from .viewer import zip_files

        waves = {"pairs.zip": zip_files(waves)}
    return traces, waves


class Horizon:
    def __init__(
        self,
        project,
        record=None,
        *,
        timeout=240,
        track=None,
        source=None,
        implement=None,
        compact=False,
        min_data=False,
        counter=False,
        legal_data=False,
        pulse_block=None,
        delay_ram=False,
        lookback=None,
        independent=False,
    ):
        require(
            sum(v is not None for v in (record, track, source)) <= 1, "Choose a single input bundle"
        )
        require(type(delay_ram) is bool, "Invalid RAM implementation flag")
        if delay_ram:
            require(
                record is None
                and pulse_block is None
                and not (compact or min_data or counter or legal_data)
                and type(implement) is int
                and implement >= 3,
                "Delay RAM needs --implement D with D >= 3, no other encoding and a fresh output",
            )
        if pulse_block is not None:
            from .spacing import MAX_BLOCK

            integer(pulse_block, "pulse block limit", 1, MAX_BLOCK)
            require(
                implement is not None
                and record is None
                and not (compact or min_data or counter or legal_data),
                "Pulse blocks require --implement D alone, with a fresh output",
            )
            require(type(implement) is int and implement > 0, "A pulse report needs a positive delay")
        require(
            type(legal_data) is bool and not (counter and legal_data),
            "Choose one optimization, --counter or --legal-data",
        )
        require(
            type(compact) is bool
            and type(min_data) is bool
            and type(counter) is bool
            and (
                not (compact or min_data or counter or legal_data)
                or (implement is not None and record is None)
            ),
            "Compact synthesis requires --implement D and a fresh output",
        )
        require(
            type(independent) is bool
            and (not independent or all(x is None for x in (record, track, source))),
            "Choose symbolic inputs when creating a fresh transition model",
        )
        require(record is None or lookback is None, "Replay uses the saved lookback contract")
        self.project = project.fresh()
        self._origin = self.project.origin
        record = deepcopy(record)
        budget = Budget(timeout)
        previous = saved_window = saved_memory = None
        min_data = min_data or counter or legal_data
        compact = compact or min_data
        if record is not None:
            require(implement is None, "Replay uses the implementation in the bundle")
            require(
                isinstance(record, dict)
                and set(record) - {"compact", "lookback", "memory", "access", "pulse", "ram"}
                == {"format", "menu", "plant", "frontier", "implement"}
                and ("compact" not in record or isinstance(record["compact"], dict))
                and (
                    "memory" not in record
                    or ("compact" in record and isinstance(record["memory"], dict))
                )
                and (
                    "access" not in record
                    or ("memory" in record and isinstance(record["access"], dict))
                )
                and (
                    "pulse" not in record
                    or ("compact" not in record and isinstance(record["pulse"], dict))
                )
                and (
                    "ram" not in record
                    or (
                        "compact" not in record
                        and "pulse" not in record
                        and isinstance(record["ram"], dict)
                    )
                )
                and record["format"] in (FORMAT, SYMBOLIC)
                and isinstance(record["plant"], dict),
                "Invalid horizon certificate",
            )
            plant = Plant(self.project, record=record["plant"])
            frontier = record["frontier"]
            implement = record["implement"]
            compact = "compact" in record
            min_data = "memory" in record
            legal_data = "access" in record
            saved_window = record.get("compact")
            lookback = record.get("lookback")
        elif source is not None:
            plant, old, previous = reuse(self.project, source, "horizon")
            require(isinstance(old.get("frontier"), dict), "Missing prior frontier")
            if lookback is None:
                lookback = old.get("lookback")
            elif lookback == "reset":
                lookback = None
            frontier = old["frontier"] if lookback == old.get("lookback") else None
            if min_data and frontier is not None and old.get("implement") == implement:
                # Recheck the exact prior completion, including answers on
                # words the design cannot produce.
                saved_window = old.get("compact")
                if legal_data and saved_window is not None and "memory" in old:
                    require(isinstance(old["memory"], dict), "Incomplete prior state table")
                    # Keep the original total response, its state numbering
                    # and the two native proofs. Arithmetic lowering, if any,
                    # is superseded by the new representative table.
                    saved_memory = dict(old["memory"])
                    saved_memory.pop("counter", None)
        else:
            if track is not None:
                plant, _, previous = reuse(self.project, track, "track")
            else:
                plant = Plant(self.project, budget=budget, independent=independent, auto_project=True)
            frontier = None
        if lookback == "reset" and record is None:
            lookback = None
        if lookback is not None and lookback != "finite":
            integer(lookback, "lookback")
        self.max_sample = self.last = last_sample(plant)
        self.terminal = lookback == "finite" and self.max_sample is not None
        if self.last is not None and type(lookback) is int:
            self.last -= lookback
            require(self.last >= 0, "No legal run supplies that many samples before a target")
        self.lookback = lookback
        self.plant = plant
        fresh = record is None and frontier is None
        if fresh:
            frontier = horizon_graph.discover(plant, budget, lookback=lookback)
        self.frontier = frontier
        self.costs, claims = horizon_claims.verify(
            plant, frontier, budget, lookback=lookback, last=self.max_sample
        )
        self.problems = [*plant.problems, *claims]
        self.prefix = None
        if previous is not None:
            count = len(plant.problems) if fresh else len(self.problems)
            require(len(previous) >= count, "Missing prior proof trees")
            self.prefix = previous[:count]
        self.implement = implement
        self.monitor = None
        self.pulse = None
        self.ram = None
        self.tail = None
        self.band = None
        self.mapping = None
        self.eda = {}
        self._hardware = None
        self.trees = None

        if implement is not None:
            integer(implement, "implementation delay")
            bands = frontier["bands"]
            self.band = max(i for i, b in enumerate(bands) if b["start"] <= implement)
            selected = bands[self.band]["selected"]
            if selected is not None and (self.last is None or implement <= self.last):
                chosen, symbols = plant.project(plant.mask(selected))
                prior = 0
                pulsed = pulse_block is not None or (record is not None and "pulse" in record)
                ring = delay_ram or (record is not None and "ram" in record)
                if lookback is not None:
                    require(
                        record is None or compact or pulsed or ring,
                        "Missing window implementation certificate",
                    )
                    compact = True
                    prior = (
                        horizon_witness.history_depth(bands[self.band]["ranks"])
                        if lookback == "finite"
                        else lookback
                    )
                if ring:
                    from .delay_ram import DelayedRAM

                    self.ram = self.monitor = DelayedRAM(
                        plant,
                        chosen,
                        implement,
                        prior,
                        budget,
                        record=record["ram"] if record is not None else None,
                    )
                    self.problems.extend(self.ram.problems)
                elif pulsed:
                    from .spacing import Spaced

                    self.pulse = self.monitor = Spaced(
                        plant,
                        chosen,
                        implement,
                        prior,
                        budget,
                        cap=pulse_block,
                        record=record["pulse"] if record is not None else None,
                    )
                    self.problems.extend(self.monitor.problems)
                elif compact:
                    from .horizon_tail import Tail

                    self.tail = Tail(
                        self.project,
                        plant,
                        chosen,
                        implement,
                        budget,
                        saved_window,
                        prior=prior,
                    )
                    if min_data:
                        common = len(self.problems) + len(self.tail.problems)
                        self.tail.minimize(
                            budget,
                            record["memory"] if record is not None else saved_memory,
                            counter=counter,
                        )
                        if source is not None and saved_window is not None:
                            if saved_memory is not None:
                                common += len(self.tail.memory.problems)
                            require(len(previous) >= common, "Missing prior window proofs")
                            # Native replay independently checks every reused
                            # tree against our reconstructed questions.
                            self.prefix = previous[:common]
                        if legal_data:
                            self.tail.specialize(
                                plant, budget, record["access"] if record is not None else None
                            )
                    self.problems.extend(self.tail.problems)
                    require(
                        lookback is None or self.tail.result.detector is not None,
                        "Window synthesis contradicts its rank certificate. No verdict.",
                    )
                    if self.tail.result.detector:
                        self.monitor = self.tail
                if not self.monitor:
                    self.monitor = DelayedMonitor(plant, chosen, symbols, implement, budget=budget)
                    self.problems.extend(self.monitor.problems)
                plant.check_pins(selected, self.monitor.pins)
        self.record = {
            "format": SYMBOLIC if plant.independent else FORMAT,
            **({"compact": self.tail.record} if self.tail else {}),
            **({"pulse": self.pulse.record} if self.pulse else {}),
            **({"ram": self.ram.record} if self.ram else {}),
            **({"memory": self.tail.memory.record} if self.tail and self.tail.memory else {}),
            **({"access": self.tail.access.record} if self.tail and self.tail.access else {}),
            **({"lookback": lookback} if lookback is not None else {}),
            "menu": {
                "signals": [t.label for t in plant.w.all_taps],
                "free": plant.free,
                "groups": plant.groups,
                "prices": plant.costs,
            },
            "plant": plant.record,
            "frontier": frontier,
            "implement": implement,
        }
        if record is not None:
            require(
                canonical(record) == canonical(self.record), "Modified delay evidence or probe menu"
            )
        self.traces, self.waves = evidence(plant, frontier["witnesses"])
        self._subject = self._identity()
        budget.remaining()

    def _identity(self):
        pins = self.monitor.pins if self.monitor else None
        return digest(
            canonical(
                [
                    self.record,
                    self.costs,
                    self.band,
                    self.lookback,
                    self.implement,
                    pins,
                ]
            )
        )

    def _check_storage(self):
        for key, obj in (("pulse", self.pulse), ("ram", self.ram)):
            if obj is None and key not in self.record:
                continue
            require(
                obj is not None
                and obj is self.monitor
                and self.record.get(key) is obj.record
                and self.implement == self.record["implement"] == obj.delay,
                f"Changed {key} implementation or deadline",
            )
            obj.check_binding()
        require(
            self.frontier is self.record.get("frontier")
            and self.plant.record is self.record.get("plant")
            and self._subject == self._identity(),
            "Changed observation plan or proof subject",
        )
        self.project.check_origin(self._origin)

    def certify(self, trees=None, timeout=240):
        self._check_storage()
        self.trees = proof.check(
            self.problems, trees, timeout, prefix=self.prefix if trees is None else None
        )

    def hardware(self):
        self._check_storage()
        if self._hardware is None:
            self._hardware = self.monitor.files(self.project) if self.monitor else {}
        return dict(self._hardware)

    def validate(self, timeout):
        if self.monitor:
            self.eda = self.monitor.validate(self.project, self.hardware(), timeout)

    def intervals(self):
        p = self.plant
        bands = self.frontier["bands"]
        rows = self.frontier["witnesses"]
        for i, band in enumerate(bands):
            start = band["start"]
            if self.last is not None and start > self.last:
                break
            end = bands[i + 1]["start"] - 1 if i + 1 < len(bands) else None
            if self.terminal:
                end = start
            selected = band["selected"]
            names = None
            if selected is not None:
                chosen, _ = p.project(p.mask(selected))
                names = [p.w.all_taps[j].label for j in chosen]
            cost = self.costs[i]
            limit = p.w.spec.budget
            proof_pairs = band["pairs"]
            history = self.max_sample - start if self.terminal else self.lookback
            timing = {}
            if self.lookback is not None:
                depth = horizon_witness.history_depth(band["ranks"]) if cost is not None else None
                if self.lookback == "finite":
                    timing["minimum_history"] = depth
                    if depth:
                        short = band["shorter"]
                        timing["shorter"] = {
                            "history": depth - 1,
                            "hidden": short["hidden"],
                            "lower_bound": None if short["hidden"] else cost + 1,
                            "proof_pairs": short["pairs"],
                            "separators": [
                                horizon_witness.truncate(p, rows[j], end, history=depth - 1)[
                                    "different"
                                ]
                                for j in short["pairs"]
                            ],
                            "charges": short["charges"],
                        }
                else:
                    timing["sufficient_history"] = depth
                if isinstance(band["ranks"], dict):
                    timing["past_rank_rows"] = len(band["ranks"]["past"])
            yield {
                "start": start,
                "end": self.last if end is None else end,
                "cost": cost,
                "within_budget": cost is not None and (limit is None or cost <= limit),
                "selected": selected,
                "pins": names,
                "proof_pairs": proof_pairs,
                "separators": [
                    horizon_witness.truncate(p, rows[j], end, history=history)["different"]
                    for j in proof_pairs
                ],
                "charges": band["charges"],
                "induction": ("direct" if band["ranks"] == "direct" else "rank")
                if selected is not None
                else None,
                "rank_rows": len(band["ranks"])
                if isinstance(band["ranks"], list)
                else len(band["ranks"]["future"])
                if isinstance(band["ranks"], dict)
                else 0,
                **timing,
            }

    def report(self):
        self._check_storage()
        # A caller may annotate the returned witnesses or pin lists. They
        # must never mutate a subsequent proof, export or reported price.
        return deepcopy(self._report())

    def _report(self):
        p = self.plant
        spec = p.w.spec
        bands = list(self.intervals())
        return {
            "format": self.record["format"],
            "binding": self.project.binding,
            "top": spec.top,
            "event": spec.event,
            "observed": list(spec.observed),
            "actions": p.w.public_actions(),
            "assume": list(spec.assume),
            "clock": spec.clock,
            "reset": {"signal": spec.reset, "active": spec.active},
            "sampling_phase": "before_rising_edge",
            "semantics": "fixed_delay_from_reset" if self.lookback is None else "sliding_window",
            **({"lookback": self.lookback} if self.lookback is not None else {}),
            "budget": spec.budget,
            "last_possible_sample": self.max_sample,
            **({"last_eligible_delay": self.last} if self.lookback is not None else {}),
            "earliest_in_budget": next((b["start"] for b in bands if b["within_budget"]), None),
            "control": {
                "registers": [p.w.circuit.labels.get(q, f"wire {q}") for q in p.registers],
                "inputs": p.inputs,
                "signals": self.record["menu"]["signals"],
                **(p.payload_info() if p.independent else {}),
                "states": len(p.states),
                "reset_states": len(p.initial),
                "terminal_states": sum(not p.out[q] for q in range(len(p.states))),
                "moves": len(p.moves),
            },
            "bands": bands,
            "witnesses": self.traces,
            "compact": self.tail.report() if self.tail else None,
            "implement": self.implement,
            "monitor": None
            if not self.monitor
            else {**self.monitor.stats(), "band": self.band, "pins": self.monitor.pins},
            "eda": self.eda,
            "mapping": self.mapping,
            "questions": len(self.problems),
            "proof": "rattle" if self.trees else "unchecked",
        }

    def files(self):
        return {
            "horizon.json": canonical(self.record),
            "report.json": canonical(self.report()),
            **self.waves,
            **(
                {"support.json": canonical(self.monitor.certificate())}
                if isinstance(self.monitor, DelayedMonitor)
                else {}
            ),
            **{k: v.encode() for k, v in self.hardware().items()},
            **proof.artifacts(self.problems, self.trees),
        }

    def render(self, files):
        from .horizon_viewer import case, render

        return render([case(files)])

    def save(self, path):
        require(self.trees, "Horizon requires native verification")
        files = self.files()
        files["report.html"] = self.render(files)
        write_files(path, self.project.binding, files)

    @classmethod
    def replay(cls, project, path, *, timeout=240, eda=True):
        data = read_files(path, project.binding)
        out = cls(project, read_record(data, "horizon.json"), timeout=timeout)
        verify_artifacts(out, data, timeout, measurements=True, viewer=True)
        if eda:
            out.validate(timeout)
        return out


def _count(n, unit):
    return f"{n} {unit}" if n == 1 else f"{n} {unit}s"


def run(args):
    require(proof.executable(), "Horizon needs a native checker. Run ww doctor.")
    project = Project(*load_project(args.project), seconds=args.timeout)
    if args.replay:
        require(
            not (
                args.synth
                or args.route
                or args.from_track
                or args.from_horizon
                or args.compact
                or args.min_data
                or args.counter
                or args.legal_data
                or args.pulse_block is not None
                or args.delay_ram
                or args.independent
            )
            and args.implement is None
            and args.lookback is None,
            "Replay uses the saved delay certificate alone",
        )
        result = Horizon.replay(project, args.replay, timeout=args.timeout, eda=not args.no_eda)
    else:
        require(
            args.implement is not None or not (args.synth or args.route),
            "Choose --implement D to map a monitor",
        )
        result = Horizon(
            project,
            timeout=args.timeout,
            track=args.from_track,
            source=args.from_horizon,
            implement=args.implement,
            compact=args.compact,
            min_data=args.min_data,
            counter=args.counter,
            legal_data=args.legal_data,
            pulse_block=args.pulse_block,
            delay_ram=args.delay_ram,
            lookback=args.lookback,
            independent=args.independent,
        )
        result.certify(timeout=args.timeout)
        if not args.no_eda:
            result.validate(args.timeout)
        if result.monitor and (args.synth or args.route):
            result.mapping = ice40(
                result.hardware()["monitor.sv"], route=args.route, timeout=args.timeout
            )
        result.save(args.out)
        if args.counter:
            from .residual_counter import notice

            notice(result.tail.memory if result.tail else None)
    r = result.report()
    if args.json:
        print(json.dumps(r, sort_keys=True))
        return
    contract = "continuous from a sampled reset"
    if result.lookback is not None:
        contract = (
            "shortest fixed lookback at minimum cost"
            if result.lookback == "finite"
            else f"{result.lookback} previous samples"
        ) + " from any reachable state"
    print(f"{r['top']}  ·  {r['event']}  ·  {contract}")
    if result.lookback is not None:
        print(
            "  Witnesses start at independently reachable states. See entry_path for each reset prefix."
        )
    if r["assume"]:
        print("  Conditional on " + " and ".join(r["assume"]))
    if result.plant.independent:
        print(
            f"  Each transition represents all values of {result.plant.independent.bit_count()} independent input bits."
        )
        print("  Witness VCDs use zero on these bits. See report.json for the physical positions.")
    print("  Delay (clocks)   Cost     Additional probes")
    for b in r["bands"]:
        lo, hi = b["start"], b["end"]
        span = f"{lo}+" if hi is None else str(lo) if lo == hi else f"{lo}–{hi}"
        cost = "hidden" if b["cost"] is None else str(b["cost"])
        plan = (
            "even with all probes"
            if b["selected"] is None
            else ", ".join(r["actions"][i]["name"] for i in b["selected"]) or "none"
        )
        if b.get("minimum_history") is not None:
            plan += f"  ·  shortest lookback {b['minimum_history']} at this price"
        elif b.get("sufficient_history") is not None:
            count = b["sufficient_history"]
            plan += f"  ·  {count} earlier " + ("sample suffices" if count == 1 else "samples suffice")
        print(f"  {span:<16} {cost:<8} {plan}")
    if r["budget"] is not None:
        d = r["earliest_in_budget"]
        print(
            f"  Budget {r['budget']}  ·  "
            + ("unattainable" if d is None else f"first met after {_count(d, 'clock')}")
        )
    if result.last is not None:
        print(f"  No eligible targets after {result.last} clocks of delay under these assumptions")
    if result.monitor:
        m = r["monitor"]
        if result.ram:
            print(f"  Circular delay  ·  {m['ram_bits']} × 1 RAM  ·  {m['address_bits']} address bits")
            if code := m.get("pending_code"):
                print(
                    f"  Minimum information between adjacent readings on these pins  ·  "
                    f"{code['bits']} coded bits  ·  {code['raw_bits']} raw bits"
                )
                print("  The RAM stores one resolved event per clock. Valid indicates warm-up only.")
            else:
                print(
                    "  One stored bit and the next reading resolve the event. Valid indicates warm-up only."
                )
        elif result.pulse:
            print(f"  Minimum spacing of reportable events  ·  {_count(m['pulse_distance'], 'clock')}")
            print(
                f"  Minimum legal memory  ·  {m['minimum_states']} states  ·  {_count(m['minimum_bits'], 'bit')}"
            )
            print(
                f"  Implemented data  ·  {_count(m['data_bits'], 'bit')} in {_count(len(m['block_lengths']), 'block')}"
            )
            if m["data_bits"] > m["minimum_bits"]:
                print(
                    f"  This block layout uses {m['data_bits'] - m['minimum_bits']} extra data bits."
                )
        elif result.tail:
            if bounds := m.get("legal_data"):
                lo, hi = bounds["data_states_lower"], m["data_states"]
                scope = "all offered pins" if bounds["all_menu"] else "the implemented pins"
                interval = _count(lo, "state") if lo == hi else f"{lo} ≤ states ≤ {hi}"
                print(f"  Legal data  ·  {interval}  ·  lower bound with {scope}")
                if "sticky" in bounds:
                    flag = "set" if bounds["sticky"] else "clear"
                    print(
                        f"  Cut after {_count(bounds['cut'], 'sample')}  ·  sticky {flag}  ·  "
                        f"{lo} observed histories from {bounds['prefix_paths']} legal paths"
                    )
                print(
                    f"  Stored data  ·  {m['data_bits']} bits  ·  total window {m['total_detector']['data_bits']}  ·  direct shift {m['history_bits']}"
                )
                if lo == hi:
                    print("  Minimum legal state count and width with this warm-up and delay.")
                elif bounds["data_bits_lower"] == m["data_bits"]:
                    print("  Minimum legal data width. State count remains open.")
                else:
                    print("  A feasible encoding. Data width remains open.")
            elif result.tail.memory:
                print(
                    f"  Data memory  ·  {_count(m['data_states'], 'distinguishable state')}, "
                    f"{_count(m['data_bits'], 'bit')}  ·  direct shift uses {_count(m['history_bits'], 'bit')}"
                )
                print("  Minimum for this total window function. Valid measures warm-up only.")
                if "counter" in m:
                    print("  Saturating run-length counter")
            elif result.monitor is result.tail:
                print(
                    f"  Direct window  ·  minimum history {_count(m['history_bits'], 'bit')} on this plan  ·  valid indicates warm-up only"
                )
            else:
                print("  Target through report is insufficient. Tracking earlier history from reset.")
        registers = m.get("register_bits", m["state_bits"])
        print(
            f"  Hardware  ·  delay {m['delay']}  ·  {_count(registers, 'register bit')} including sticky"
        )
        print("  Pins  " + (", ".join(p["net"] for p in m["pins"]) or "none"))
        if result.lookback is not None:
            print(
                f"  First valid sample {result.monitor.fill} · lookback {result.monitor.prior} · delay {result.implement}"
            )
        print("  Hold reset across a rising edge for every restart. Sample every active clock.")
        if r["mapping"]:
            ram = r["mapping"]["ram"]
            extra = f", {_count(ram, 'RAM block')}" if ram else ""
            print(
                f"  Standalone iCE40  ·  {r['mapping']['lut4']} LUT4, {r['mapping']['ff']} FF{extra}"
            )
    elif result.implement is not None:
        print("  No monitor at the requested delay. See the intervals above.")
    print(f"  Rattle accepted {r['questions']} obligations  ·  {args.out or args.replay}")


def parse_history(value):
    if value in ("finite", "reset"):
        return value
    if not value.isascii() or not value.isdecimal():
        raise ValueError("Expected a nonnegative count, finite or reset")
    return int(value)


def add_parser(sub):
    p = sub.add_parser("horizon", help="price reporting delays from reset or with fixed history")
    p.set_defaults(run=run)
    p.add_argument("project", type=Path)
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("-o", "--out", type=Path, help="fresh delay evidence bundle")
    target.add_argument("--replay", type=Path, help="regenerate the evidence without search")
    p.add_argument(
        "--lookback",
        type=parse_history,
        metavar="N|finite|reset",
        help="use a sliding window with N prior samples, any fixed finite lookback, or history from reset (default)",
    )
    p.add_argument(
        "--independent",
        action="store_true",
        help="represent independent input buses symbolically in a fresh model",
    )
    source = p.add_mutually_exclusive_group()
    source.add_argument("--from-track", type=Path, help="recheck a saved transition model")
    source.add_argument("--from-horizon", type=Path, help="reuse and recheck a saved price curve")
    p.add_argument(
        "--implement",
        type=int,
        metavar="D",
        help="emit a monitor reporting exactly D active clocks later",
    )
    p.add_argument(
        "--compact",
        action="store_true",
        help="minimize history bits in a direct window on the chosen bus, assuming legal streams",
    )
    p.add_argument(
        "--min-data",
        action="store_true",
        help="minimize data bits for this direct detector on all binary probe streams (implies --compact)",
    )
    p.add_argument(
        "--counter",
        action="store_true",
        help="try a saturating run-length counter, keeping the table on no match (implies --min-data)",
    )
    p.add_argument(
        "--legal-data",
        action="store_true",
        help="bound and compress memory for legal DUT streams (implies --min-data)",
    )
    p.add_argument(
        "--pulse-block",
        type=int,
        metavar="N",
        help="infer a repeating pulse and encode its delay in blocks of at most N clocks (1–10)",
    )
    p.add_argument(
        "--delay-ram",
        action="store_true",
        help="resolve from adjacent probe words and delay in a synchronous RAM (3–128 clocks)",
    )
    p.add_argument("--no-eda", action="store_true", help="skip independent simulation and Yosys SAT")
    p.add_argument("--synth", action="store_true", help="map the standalone observer to iCE40")
    p.add_argument("--route", action="store_true", help="place and route the standalone observer")
    p.add_argument("--json", action="store_true", help="machine-readable report")
    p.add_argument("--timeout", type=float, default=240, help="seconds per analysis or external check")
