"""Exercise the HTTP handler in-process without opening a TCP listener."""

import io
import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from wirewitness import proof
from wirewitness.cli import EXAMPLES
from wirewitness.common import Error, canonical
from wirewitness.spec import load_project
from wirewitness.studio import MAX_REQUEST, Handler, serve
from wirewitness.viewer import STATIC, render


class Transport:
    def __init__(self, data):
        self.buffer = io.BytesIO(data)
        self.out = bytearray()

    def settimeout(self, seconds):
        self.seconds = seconds

    def makefile(self, *args, **kw):
        return self.buffer

    def sendall(self, data):
        self.out.extend(data)


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.host = "127.0.0.1:37981"
        self.settings = SimpleNamespace(
            authority=self.host,
            token="fixture-key",
            slot=threading.Lock(),
            page=b"studio",
            seconds=300,
        )

    def request(self, path="/inspect", body=b"{}", method="POST", **headers):
        opts = {
            "Host": self.host,
            "Origin": "http://" + self.host,
            "X-WireWitness": "fixture-key",
            "Content-Length": str(len(body)),
            "Content-Type": "application/json",
            **headers,
        }
        head = (
            f"{method} {path} HTTP/1.1\r\n"
            + "".join(f"{k}: {v}\r\n" for k, v in opts.items())
            + "\r\n"
        )
        sock = Transport(head.encode("ascii") + body)
        Handler(sock, ("127.0.0.1", 2333), self.settings)
        response, raw = bytes(sock.out).split(b"\r\n\r\n", 1)
        self.assertIn(b"Cache-Control: no-store", response)
        self.assertIn(b"X-Frame-Options: DENY", response)
        return int(response.split()[1]), raw

    def test_rejects_cross_origin_rebinding_and_invalid_messages(self):
        self.assertEqual(self.request("/", method="GET"), (200, b"studio"))
        self.assertEqual(self.request("/foo", method="GET")[0], 404)
        for headers in [
            {"Host": "example.com"},
            {"Origin": "null"},
            {"Origin": "http://127.0.0.1:1"},
            {"Content-Type": "text/plain"},
            {"X-WireWitness": "wrong"},
        ]:
            self.assertEqual(self.request(**headers)[0], 403)
        for length in ["0", "invalid", str(MAX_REQUEST + 1)]:
            self.assertEqual(self.request(**{"Content-Length": length})[0], 413)
        self.assertEqual(self.request("/shell")[0], 404)
        self.assertEqual(self.request(body=b'{"config":0,"config":{}}')[0], 422)
        self.assertEqual(self.request(body=b"\xff")[0], 422)
        self.assertEqual(self.request(body=b"{bad")[0], 422)
        with self.settings.slot:
            self.assertEqual(self.request()[0], 409)

    @unittest.skipUnless(
        all(shutil.which(x) for x in ("yosys", "z3", "iverilog", "vvp")), "requires EDA"
    )
    def test_real_inspect_compile_and_portable_import(self):
        cfg, src = load_project(EXAMPLES / "stream.json")
        project = {"format": "wirewitness.project/1", "config": cfg, "sources": src}
        with tempfile.TemporaryDirectory() as folder:
            name = Path(folder) / "design.wwproj"
            name.write_bytes(canonical(project))
            self.assertEqual(load_project(name), (cfg, src))
            name.write_bytes(canonical({**project, "sources": {**src, "a.v": ""}}))
            with self.assertRaises(Error):
                load_project(name)
        status, reply = self.request(body=canonical(project))
        self.assertEqual(status, 200, reply[:400])
        self.assertIn("moved", [r["name"] for r in json.loads(reply)["nets"]])
        checked = bool(proof.executable())
        status, reply = self.request("/compile", canonical({**project, "checked": checked}))
        self.assertEqual(status, 200, reply[:400])
        data = json.loads(reply)
        profile = data["profiles"][0]
        self.assertEqual(profile["report"]["proof"], "rattle" if checked else "unchecked")
        self.assertEqual(profile["report"]["cost"], 2)
        self.assertTrue(profile["report"]["eda"]["source_replay"])
        self.assertIn("module ww_monitor", profile["monitor"])

    @unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "requires Yosys and Z3")
    def test_real_diagnosis_and_resolution(self):
        import base64
        from zipfile import ZipFile

        cfg, src = load_project(EXAMPLES / "router.json")
        input_vcd = (EXAMPLES.parents[2] / "integration/router/router.vcd").read_text()
        data = {
            "config": cfg,
            "sources": src,
            "checked": bool(proof.executable()),
            "capture": {
                "vcd": input_vcd,
                "settings": {
                    "clock": "router_tb.clk",
                    "map": {"issue": "router_tb.issue", "reply": "router_tb.reply"},
                    "reset": "router_tb.rst",
                    "skip": 1,
                },
            },
        }
        status, response = self.request("/diagnose", canonical(data))
        self.assertEqual(status, 200, response[:400])
        self.assertEqual(json.loads(response)["report"]["status"], "ambiguous")
        self.assertEqual(self.request("/resolve", canonical(data))[0], 422)
        data["readings"] = ["lost@1=1"]
        status, response = self.request("/resolve", canonical(data))
        self.assertEqual(status, 200, response[:400])
        result = json.loads(response)
        report = result["report"]
        self.assertEqual(report["worst_cost"], 1)
        self.assertEqual(report["tree"], [0, False, True])
        self.assertEqual(report["sampling_phase"], "before_rising_edge")
        with ZipFile(io.BytesIO(base64.b64decode(result["bundle"]))) as z:
            self.assertEqual(json.loads(z.read("report.json")), report)
            self.assertIn("adversary.json", z.namelist())
            self.assertEqual("closed.ww" in z.namelist(), data["checked"])

    def test_embedded_data_cannot_close_a_script(self):
        inject = "</script><script>throw 'unsafe'</script><!--"
        text = render([{"evil": inject}]).decode()
        self.assertNotIn(inject, text)
        self.assertIn(r"\u003c/script\u003e", text)

    def test_offline_studio_is_reproducible(self):
        with tempfile.TemporaryDirectory() as name:
            page = Path(name) / "studio.html"
            serve(offline=page)
            self.assertEqual(
                page.read_bytes(), (STATIC.parents[2] / "docs" / "demo.html").read_bytes()
            )
            with self.assertRaises(FileExistsError):
                serve(offline=page)


if __name__ == "__main__":
    unittest.main()
