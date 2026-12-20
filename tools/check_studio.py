#!/usr/bin/env python3
"""Live integration test on a machine that permits loopback. Exercise the actual CLI."""

from __future__ import annotations

import argparse
import base64
import http.client
import io
import json
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
from zipfile import ZipFile

from tour import EXAMPLES, READS, ROOT

sys.path.insert(0, str(ROOT / "src"))
from wirewitness.spec import load_project, require


def exercise(url):
    target = urlsplit(url)
    require(target.hostname == "127.0.0.1" and target.scheme == "http", "Expected a loopback studio")
    authority = target.netloc
    session = http.client.HTTPConnection(authority, timeout=300)
    session.request("GET", "/")
    response = session.getresponse()
    require(response.status == 200, "Studio root unavailable")
    content = response.read().decode()
    config = json.loads(content.split('id="experiment">', 1)[1].split("</script>", 1)[0])
    require(config["native"] and config["key"], "Missing native checker or local token")
    headers = {
        "Origin": f"http://{authority}",
        "X-WireWitness": config["key"],
        "Content-Type": "application/json",
    }
    cfg, sources = load_project(EXAMPLES / "router.json")
    project = {"config": cfg, "sources": sources, "checked": True}

    def post(endpoint, payload=None, *, status=200):
        data = {**project, **(payload or {})}
        session.request("POST", endpoint, json.dumps(data), headers)
        res = session.getresponse()
        body = json.loads(res.read())
        require(res.status == status, f"HTTP {res.status} for {endpoint}. {body.get('error', '')}")
        return body

    before = headers["Origin"]
    headers["Origin"] = "https://example.invalid"
    post("/compile", status=403)
    headers["Origin"] = before
    nets = post("/inspect")["nets"]
    require(any(x["name"] == "lane" and x["width"] == 2 for x in nets), "Missing lane inventory")
    result = post("/compile", {"map": True})["profiles"][0]
    require(result["report"]["proof"] == "rattle", "Unchecked project")
    require(result["report"]["eda"]["attachment"]["pin_bits"] > 0, "No source attachment check")
    require(result["report"]["mapping"]["lut4"] > 0, "Missing synthesis")
    capture = {
        "vcd": (ROOT / "integration/router/router.vcd").read_text(),
        "settings": {
            "clock": "router_tb.clk",
            "reset": "router_tb.rst",
            "skip": 1,
            "map": {"reply": "router_tb.reply", "issue": "router_tb.issue"},
        },
    }
    diag = post("/diagnose", {"capture": capture})
    require(diag["report"]["status"] == "ambiguous", "Unexpected diagnosis")
    post("/resolve", {"capture": capture, "readings": ["rst@1=1"]}, status=422)
    plan = post("/resolve", {"capture": capture, "readings": READS})
    require((plan["report"]["fixed_cost"], plan["report"]["worst_cost"]) == (6, 3), "Wrong costs")
    for item in (result, diag, plan):
        with ZipFile(io.BytesIO(base64.b64decode(item["bundle"], validate=True))) as z:
            require("closed.ww" in z.namelist(), "Download has no replay transcript")
            require(
                json.loads(z.read("report.json")) == item["report"], "Download differs from display"
            )
    session.close()
    print(
        "Live studio passed origin rejection, inspection, compile, synthesis, diagnosis and adaptive reads."
    )


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    with (
        tempfile.TemporaryDirectory(prefix="ww-server-") as folder,
        subprocess.Popen(
            [sys.executable, "-B", "-u", ROOT / "ww", "studio", "--timeout", "300"],
            cwd=folder,
            stdout=subprocess.PIPE,
            text=True,
        ) as server,
    ):
        try:
            match = re.fullmatch(
                r"WireWitness studio at (http://127\.0\.0\.1:\d+/)",
                server.stdout.readline().strip(),
            )
            require(match, "Studio did not report its loopback URL")
            exercise(match[1])
        finally:
            if server.poll() is None:
                server.terminate()


if __name__ == "__main__":
    main()
