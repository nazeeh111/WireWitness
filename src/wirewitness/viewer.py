"""Self-contained report. No external scripts, telemetry, fonts or rendering service."""

from __future__ import annotations

import io
import json
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from .common import canonical, digest
from .spec import require

STATIC = Path(__file__).with_name("static")


def encoded(data):
    return b64encode(data).decode("ascii")


def archive(files):
    from .engine import manifest

    binding = json.loads(files["report.json"])["binding"]
    items = {k: v for k, v in files.items() if k not in ("manifest.json", "report.html")}
    items["manifest.json"] = canonical(manifest(binding, items))
    return zip_files(items)


def zip_files(items):
    out = io.BytesIO()
    with ZipFile(out, "w") as z:
        for k, v in sorted(items.items()):
            entry = ZipInfo(k)
            entry.compress_type = ZIP_STORED
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            z.writestr(entry, v)
    return out.getvalue()


def case(files):
    """A historical export carries its own evidence and pin map."""
    return {
        "report": json.loads(files["report.json"]),
        "monitor": files.get("monitor.sv", b"").decode(),
        "attachment": files.get("attached.sv", b"").decode(),
        "vcd": files["witnesses.vcd"].decode(),
        "plan": json.loads(files["experiment.json"])["detector"],
        "bundle": encoded(archive(files)),
    }


def capture_case(diagnosis, data):
    expected = digest(data)
    if expected != diagnosis.binding["capture"]:
        raise ValueError("The requested VCD differs from the diagnosis")
    files = diagnosis.files()
    return {
        "report": diagnosis.report(),
        "input": data.decode("utf-8"),
        "signals": diagnosis.traces["signals"],
        "output": files.get("compatible.vcd", b"").decode(),
        "bundle": encoded(archive(files)),
    }


def reading_case(resolution):
    """Offer the same-run strategy independently of the original diagnosis."""
    return {"report": resolution.report(), "bundle": encoded(archive(resolution.files()))}


def entry(cfg, profiles, sources=None, inventory=None):
    return {"config": cfg, "sources": sources, "profiles": profiles, "nets": inventory or []}


def render(items, *, key=None, native=False):
    js = "\n".join(
        (STATIC / f).read_text(encoding="utf-8")
        for f in ("wave.js", "editor.js", "readings.js", "capture.js", "app.js")
    )
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    return document(
        "index.html", css, js, {"key": key, "native": native, "designs": items}, live=bool(key)
    )


def document(name, css, js, config, *, live=False, channel=False):
    for font in ("public-sans", "plex-mono"):
        css = css.replace("@" + font + "@", encoded((STATIC / (font + ".woff2")).read_bytes()))
    license_text = "\n".join(
        (STATIC / (x + "-license.txt")).read_text(encoding="utf-8")
        for x in ("public-sans", "plex-mono")
    )
    payload = (
        canonical(config)
        .decode()
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    template = (STATIC / name).read_text(encoding="utf-8")
    if name == "index.html":
        links = ""
        if len(config["designs"]) > 1:
            links = (
                '\n  <footer class="small muted" style="margin-top:24px">More experiments · '
                '<a href="https://nazeeh111.github.io/WireWitness/phase.html" rel="noreferrer">'
                "Prove the cost of a readback ↗</a> · "
                '<a href="https://nazeeh111.github.io/WireWitness/recover.html" rel="noreferrer">'
                "Recover an unknown alarm ↗</a> · "
                '<a href="https://nazeeh111.github.io/WireWitness/drive.html" rel="noreferrer">'
                "Find the hidden trigger fault ↗</a> · "
                '<a href="https://nazeeh111.github.io/WireWitness/trial.html" rel="noreferrer">'
                "Test a trigger with one pin ↗</a> · "
                '<a href="https://nazeeh111.github.io/WireWitness/loss.html" rel="noreferrer">'
                "Follow a missing pulse ↗</a> · "
                '<a href="https://nazeeh111.github.io/WireWitness/allocation.html" rel="noreferrer">'
                "Recover a missing pulse ↗</a> · "
                '<a href="https://nazeeh111.github.io/WireWitness/scan.html" rel="noreferrer">'
                "Find a missing beat ↗</a> · "
                '<a href="https://nazeeh111.github.io/WireWitness/channel.html" rel="noreferrer">'
                "Watch a CPU transfer ↗</a> · "
                '<a href="https://nazeeh111.github.io/WireWitness/memory.html" rel="noreferrer">'
                "Explore FIFO history ↗</a> · "
                '<a href="https://nazeeh111.github.io/WireWitness/state.html" rel="noreferrer">'
                "Why three bits? ↗</a></footer>"
            )
        template = template.replace("@labs@", links)
    if name == "track.html":
        # The two inspector pages share the header, keyboard skip target,
        # font licenses and script policy. These substitutions are static.
        title, guide, subject, description = (
            (
                "Shared observation bus",
                "channels",
                "channel",
                "See how a sender transmits several event bits over a narrower debug bus.",
            )
            if channel
            else (
                "Continuous observation",
                "tracking",
                "transitions",
                "Compare two executions sample by sample. See when a continuous FPGA monitor can decide what a fixed window cannot.",
            )
        )
        template = (
            template.replace("@activity@", title)
            .replace("@guide@", guide)
            .replace("@contents@", subject)
            .replace("@description@", description)
        )
    csp = "default-src 'none'; font-src data:; style-src 'unsafe-inline'; "
    csp += f"script-src 'sha256-{encoded(sha256(js.encode()).digest())}'; "
    csp += (
        "connect-src 'self'; " if live else ""
    ) + "img-src data:; base-uri 'none'; form-action 'none'"
    head = template.replace("@policy@", csp).replace("@css@", css).replace("@app@", js)
    head = head.replace("@licenses@", license_text.replace("--", "- -"))
    return head.replace("@payload@", payload).encode("utf-8")


# Single-project offline page from 0.3.0. Never accept a changed script,
# stylesheet, or policy just because the JSON data and manifest still match.
EARLIER_SHELLS = {
    "5897d0e16352b9023b1402f02f8b8b0045d6f6bef6333235e972b4fa00fe2bda",  # 0.3.0
    "d11e1dd78efc28fdc7a4cd60fddbf77be23792f04a0281f609e5915dfb090caa",  # fead7f0
}


def earlier_view(saved, rebuilt, identities=EARLIER_SHELLS):
    """Accept an archived renderer only with the exact regenerated data."""

    def split(page):
        before, marker, body = page.partition(b'id="experiment">')
        payload, close, after = body.partition(b"</script>")
        require(marker and close, "Invalid offline viewer")
        return payload, digest(before + marker + close + after)

    payload, identity = split(saved)
    return identity in identities and payload == split(rebuilt)[0]


def offline(cfg, files):
    return render([entry(cfg, [case(files)])])
