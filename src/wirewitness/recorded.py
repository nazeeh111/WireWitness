"""Plan on visible data and a menu of known positions, then follow this recording.

The universal policy must work on every legal continuation of the initial
facts. Known extra values enter only the independent full diagnosis and the
walk through the policy. A missing value is never a purchasable bit.
"""

from __future__ import annotations

from .capture import sample, validate
from .common import Limit, canonical, digest
from .diagnosis import Diagnosis
from .engine import read_files, read_record, verify_artifacts
from .resolution import MAX_READS, Resolution
from .spec import require

FORMAT = "wirewitness.recorded/1"


def mapping(entries):
    require(isinstance(entries, list) and entries, "Provide --available NET=PATH")
    extra = {}
    for entry in entries:
        require(isinstance(entry, str), "Expected --available NET=PATH")
        name, sep, path = entry.partition("=")
        require(sep and name and path and name not in extra, "Provide each --available NET=PATH once")
        extra[name] = path
    return dict(sorted(extra.items()))


def identity(project, data, settings, extra):
    return {
        **project.binding,
        "capture": digest(data),
        "sampling": digest(canonical(settings)),
        "available": digest(canonical(extra)),
    }


class RecordedResolution(Resolution):
    def __init__(self, project, data, settings, available, *, timeout=120, evidence=None):
        validate(settings)
        settings = {**settings, "map": dict(sorted(settings["map"].items()))}
        self.extra = mapping(available)
        require(not settings["map"].keys() & self.extra.keys(), "An available pin is already observed")
        complete = {**settings, "map": dict(sorted((settings["map"] | self.extra).items()))}
        # A separate window prevents access to extra values through a shared
        # search graph. Read all channels together to catch identifier aliases.
        w = project.fresh().window
        recording = sample(w, data, complete, distinct=True)
        pins = {label for label, _ in w.circuit.expand(self.extra)}
        facts = [f for f in recording.facts if f.signal in pins]
        require(facts, "The available channels have no known samples in this window")
        if len(facts) > MAX_READS:
            raise Limit(
                f"{len(facts)} known extra samples. Select up to {MAX_READS} with fewer channels or --read."
            )
        offers = [f"{f.signal}@{f.cycle}=1" for f in facts]
        plan = proof = None
        if evidence is not None:
            plan, proof = evidence
            require(isinstance(plan, dict) and isinstance(proof, dict), "Missing recorded evidence")
        super().__init__(project, data, settings, offers, timeout=timeout, record=plan)
        self.binding = identity(project, data, settings, self.extra)
        self.whole = Diagnosis(project, data, complete, timeout=timeout, record=proof, distinct=True)
        # Both the planned queries and the full diagnosis may use checked
        # memory updates. Keep one native proof for each identical question.
        existing = {item["wire"]: item for item in self.writes.get("write_checks", [])}
        additions = {item["question"]: item for item in self.whole.writes.get("write_checks", [])}
        for index, question in enumerate(self.whole.problems):
            if index in additions:
                item = additions[index]
                prior = existing.get(item["wire"])
                if prior:
                    require(self.problems[prior["question"]] == question, "Conflicting write checks")
                    continue
                self.writes.setdefault("write_checks", []).append(
                    {**item, "question": len(self.problems)}
                )
            self.problems.append(question)
        self.word = "".join(str(int(f.value)) for f in facts)
        self._answers = ""
        if self.whole.status != "inconsistent" and self.worst is not None:
            while True:
                step = self.follow(self._answers)
                if step["status"] != "ask":
                    require(
                        step["status"] == self.whole.status, "Policy and complete capture disagree"
                    )
                    break
                self._answers += self.word[step["next"]]

    def report(self):
        out = super().report()
        out.update(
            format=FORMAT,
            available=dict(self.extra),
            all_readings_status=self.whole.status,
            omitted_unknown=self.whole.capture.unknown - self.capture.unknown,
        )
        if self.whole.status == "inconsistent":
            out.update(status="inconsistent", spent=None, path=[])
        else:
            out.update(self.follow(self._answers))
        out.pop("next", None)
        return out

    def files(self, *, legacy_vcd=False):
        data = super().files(legacy_vcd=legacy_vcd)
        data["recording.json"] = canonical(self.whole.record)
        return data

    @classmethod
    def replay(cls, project, data, settings, available, directory, timeout=120):
        files = read_files(directory, identity(project, data, settings, mapping(available)))
        pair = read_record(files, "resolution.json"), read_record(files, "recording.json")
        out = cls(project, data, settings, available, timeout=timeout, evidence=pair)
        verify_artifacts(out, files, timeout)
        return out
