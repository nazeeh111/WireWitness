"""Self-contained report. No external scripts, telemetry, fonts or rendering service."""

from __future__ import annotations

import io
import json
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from .common import canonical, digest

STATIC = Path(__file__).with_name("static")


def encoded(data):
    return b64encode(data).decode("ascii")


def archive(files):
    from .engine import manifest

    binding = json.loads(files["report.json"])["binding"]
    items = {k: v for k, v in files.items() if k not in ("manifest.json", "report.html")}
    items["manifest.json"] = canonical(manifest(binding, items))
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


def document(name, css, js, config, *, live=False):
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
    csp = "default-src 'none'; font-src data:; style-src 'unsafe-inline'; "
    csp += f"script-src 'sha256-{encoded(sha256(js.encode()).digest())}'; "
    csp += (
        "connect-src 'self'; " if live else ""
    ) + "img-src data:; base-uri 'none'; form-action 'none'"
    head = template.replace("@policy@", csp).replace("@css@", css).replace("@app@", js)
    head = head.replace("@licenses@", license_text.replace("--", "- -"))
    return head.replace("@payload@", payload).encode("utf-8")


def offline(cfg, files):
    return render([entry(cfg, [case(files)])])
