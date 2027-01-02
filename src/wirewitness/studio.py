"""Loopback-only editor for trusted RTL. No arbitrary path, tool or command API."""

from __future__ import annotations

import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import proof
from .common import Budget, Error, canonical, parse_json
from .engine import Project, outside_evidence
from .rtl import Circuit, lower
from .spec import Spec, load_project, require
from .viewer import STATIC, capture_case, case, entry, reading_case, render

MAX_REQUEST = 2 * 1024 * 1024


def analyze(
    cfg,
    sources,
    *,
    inspect=False,
    checked=True,
    map_ice=False,
    seconds=120,
    capture=None,
    readings=None,
):
    spec = Spec.parse(cfg)
    require(
        isinstance(sources, dict) and set(sources) == set(spec.sources),
        "Provide every listed RTL source",
    )
    design = lower(spec, sources, seconds)
    if inspect:
        return {"nets": Circuit(design, spec).inventory()}
    project = Project(cfg, sources, design=design, seconds=seconds, masked_writes=True)
    if capture is not None:
        from .diagnosis import Diagnosis

        require(
            isinstance(capture, dict) and isinstance(capture.get("vcd"), str),
            "Load a digital VCD file before diagnosing",
        )
        raw = capture["vcd"].encode("utf-8")
        if readings is not None:
            from .resolution import Resolution

            policy = Resolution(project, raw, capture.get("settings"), readings, timeout=seconds)
            if checked:
                policy.certify(timeout=seconds)
            return reading_case(policy)
        diag = Diagnosis(project, raw, capture.get("settings"), timeout=seconds)
        if checked:
            diag.certify(timeout=seconds)
        return capture_case(diag, raw)
    result = project.search(Budget(seconds))
    if checked:
        result.certify(timeout=seconds)
    result.validate(seconds)
    if map_ice:
        result.synth(timeout=seconds)
    return entry(cfg, [case(result.files())], sources, project.circuit.inventory())


class Handler(BaseHTTPRequestHandler):
    server_version = "WireWitness"

    def log_message(self, *args):
        pass

    def reply(self, status, body, kind="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()
        self.wfile.write(body)

    def error(self, status, message):
        self.reply(status, canonical({"error": message}))

    def allowed(self):
        return self.headers.get("Host") == self.server.authority

    def do_GET(self):
        if not self.allowed() or self.path != "/":
            return self.error(404, "Unknown page")
        self.reply(200, self.server.page, "text/html")

    def do_POST(self):
        if not (
            self.allowed()
            and self.headers.get("Origin") == "http://" + self.server.authority
            and self.headers.get("X-WireWitness") == self.server.token
            and self.headers.get_content_type() == "application/json"
        ):
            return self.error(403, "Open the studio from its local address and try again.")
        if self.path not in ("/inspect", "/compile", "/diagnose", "/resolve"):
            return self.error(404, "Unknown operation")
        length = self.headers.get("Content-Length", "")
        if not length.isdigit() or len(length) > 9 or not 0 < int(length) <= MAX_REQUEST:
            return self.error(413, "Project exceeds the 2 MiB studio limit. Use the CLI.")
        if not self.server.slot.acquire(blocking=False):
            return self.error(409, "Another analysis is running. Retry after it finishes.")
        try:
            self.connection.settimeout(20)
            data = parse_json(self.rfile.read(int(length)).decode("utf-8"))
            require(isinstance(data, dict) and {"config", "sources"} <= data.keys(), "Missing project")
            result = analyze(
                data["config"],
                data["sources"],
                inspect=self.path == "/inspect",
                checked=data.get("checked") is not False,
                map_ice=data.get("map") is True,
                seconds=self.server.seconds,
                capture=(data.get("capture") or {})
                if self.path in ("/diagnose", "/resolve")
                else None,
                readings=(data.get("readings") or []) if self.path == "/resolve" else None,
            )
            self.reply(200, canonical(result))
        except (ValueError, KeyError, TypeError, RecursionError, Error, OSError) as exc:
            self.error(422, str(exc))
        finally:
            self.server.slot.release()


def create(items, port=0, timeout=120):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.authority = f"127.0.0.1:{server.server_port}"
    server.token = secrets.token_urlsafe(32)
    server.slot = threading.Lock()
    server.seconds = timeout
    server.page = render(items, key=server.token, native=bool(proof.executable()))
    return server


def serve(project=None, port=0, timeout=120, offline=None):
    items = json.loads((STATIC / "tour.json").read_text())
    if project:
        cfg, src = load_project(project)
        items.insert(0, analyze(cfg, src, checked=bool(proof.executable()), seconds=timeout))
    if offline is not None:
        outside_evidence(offline.parent)
        with offline.open("xb") as stream:
            stream.write(render(items))
        print(f"Offline studio saved to {offline}")
        return
    require(0 <= port <= 65535, "Use a valid local port from 0 to 65535")
    try:
        server = create(items, port, timeout)
    except PermissionError as exc:
        raise Error(
            "Local serving is unavailable. Use ww studio --offline studio.html to save a standalone studio."
        ) from exc
    with server:
        print(f"WireWitness studio at http://{server.authority}/", flush=True)
        print("Compile trusted RTL only. Press Ctrl+C to stop.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
