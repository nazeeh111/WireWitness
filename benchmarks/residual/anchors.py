"""Compare three reference decoder inputs with prior compact observer exports."""

import argparse
import base64
import io
import json
import zipfile
from hashlib import sha256
from pathlib import Path

from workloads import cases


def check(name, read):
    spec = next(item for item in cases() if item["name"] == name)
    doc = json.loads(read("manifest.json"))
    for key in ("monitor.sv", "horizon.json", "report.json"):
        if sha256(read(key)).hexdigest() != doc["files"][key]:
            raise ValueError(f"changed file {key}")
    report = json.loads(read("report.json"))
    impl = report["monitor"]
    if not (
        impl["kind"] == "window"
        and impl["valid"] == "warm"
        and impl["pins"] == spec["pins"]
        and impl["delay"] == spec["delay"]
        and impl["delay"] + impl.get("previous_samples", 0) == spec["fill"]
        and json.loads(read("horizon.json"))["compact"]["detector"] == spec["detector"]
    ):
        raise ValueError(f"different decoder for {name}")
    print(name, "monitor.sv", doc["files"]["monitor.sv"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gallery", type=Path, default=Path("docs/horizon.html"))
    parser.add_argument("--axil", type=Path, required=True)
    args = parser.parse_args()
    data = args.gallery.read_text().split('id="experiment">', 1)[1].split("</script>", 1)[0]
    found = set()
    for item in json.loads(data)["cases"]:
        report = item["report"]
        m = report["monitor"]
        if not m or m["kind"] != "window":
            continue
        name = {("dispatch", 4): "dispatch_toggle", ("prim_filter", 0): "filter_rise"}.get(
            (report["top"], m["delay"])
        )
        if name:
            download = item["downloads"]["evidence.zip"]
            raw = base64.b64decode(download["data"], validate=True)
            if sha256(raw).hexdigest() != download["sha256"]:
                raise ValueError("wrong gallery archive")
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                check(name, z.read)
            found.add(name)
    if len(found) != 2:
        raise ValueError("missing gallery anchor")
    check("axil_d1", lambda key: (args.axil / key).read_bytes())
