"""Self-contained allocation report with legal witness pairs and replayable evidence."""

from __future__ import annotations

from .allocation_cuts import memory
from .common import canonical, digest, parse_json
from .engine import manifest
from .spec import require
from .viewer import STATIC, archive, document, encoded, zip_files
from .viewer import earlier_view as matches_view

MAX_DOWNLOAD = 4 * 1024 * 1024


def earlier_view(saved, rebuilt):
    # Only the exact earlier shell with identical regenerated data.
    return matches_view(
        saved,
        rebuilt,
        {
            "499faaef160dec1222977aecfc5cf3e369d82e52c20e290b0439b862033d8ba8",  # 0.5.0
            "3917f99e0700cb0f0ee6b71b7787c9b1a09de966ddc171999c8221a5ca28a8ab",  # 773cf16
            "4cbe01741b40eea9fa1fdac2b22bdd46478cd4427ded4d4cf569851be9a3c2a9",  # eceea95
            "b9e658fd8dfbe7e0e76347d10c60f7bb4a79c82c4001fd1224eb2ee5321db9b5",  # e590941
        },
    )


def _collision(row, time, side):
    """Unroll just enough of the two optional loops to show one complete deadline."""
    path = row[side]
    mark = row["mark"]
    before = path[max(0, mark - time.prior) : mark]
    missing = time.prior - len(before)
    if missing:
        before = [path[i % row["past_loop_end"]] for i in range(-missing, 0)] + before
    after = path[mark : mark + time.delay + 1]
    if len(after) <= time.delay:
        loop = path[row["loop"] :]
        after += [loop[i % len(loop)] for i in range(time.delay + 1 - len(after))]
    return before + after


def _witness(obj, item):
    if "collision" in item:
        return {"paths": [_collision(item["collision"], obj.time, s) for s in ("bad", "clear")]}
    row = item["packing"]
    _, prefixes, pairs = memory(obj.plant, obj.time, row)
    return {
        "prefixes": prefixes,
        "pairs": pairs,
        "sticky": int(row.get("sticky", False)),
        "entry": "reachable" if "reachable" in row else "reset",
    }


def _download(data):
    return {"data": encoded(data), "bytes": len(data), "sha256": digest(data)}


def render(obj, files, *, project=None, captures=None):
    """An external project zip is only supplied by the public example builder."""
    r = parse_json(files["report.json"].decode())
    require(r["proof"] == "rattle" and obj.trees, "Expected a checked allocation")
    p = obj.plant
    signals = [t.label for t in p.w.all_taps]

    def columns(mask):
        return [i for i in range(len(signals)) if mask >> i & 1]

    pipeline = r["control"].get("kind") == "pipeline"
    if pipeline:
        from .pipeline import menu

        free, groups = menu(p.w)
    else:
        free, groups = columns(p.free), [columns(mask) for mask in p.groups]
    # Each reading is a string to preserve every bit on wide buses.
    moves = [
        str(event) + "".join(str(word >> i & 1) for i in range(len(signals)))
        for _, word, event, _, _ in (() if pipeline else p.moves)
    ]
    data = {k: v for k, v in files.items() if k not in ("manifest.json", "report.html")}
    downloads = {}
    if sum(map(len, data.values())) <= MAX_DOWNLOAD:
        if project is None:
            downloads["evidence.zip"] = _download(archive(data))
        else:
            bundle = {**data, "manifest.json": canonical(manifest(r["binding"], data))}
            items = {**project, **{"evidence/" + k: v for k, v in bundle.items()}}
            name = "delayed-input.zip" if pipeline else "near-miss.zip"
            downloads[name] = _download(zip_files(items))
    for point in obj.points:
        name = point.name + "-monitor.sv"
        if len(files[name]) <= 256 * 1024:
            downloads[name] = _download(files[name])
    payload = {
        "report": r,
        "state_limit": str(n) if (n := r.get("initial", {}).get("states")) is not None else None,
        "signals": signals,
        "moves": moves,
        "free": free,
        "groups": groups,
        "witnesses": [] if pipeline else [_witness(obj, c) for c in obj.record["cuts"]],
        "transcript": digest(files["closed.ww"]),
        "downloads": downloads,
        "captures": captures,
    }
    return page(payload)


def page(payload):
    return document(
        "allocation.html",
        (STATIC / "allocation.css").read_text(),
        (STATIC / "allocation.js").read_text(),
        payload,
    )
