"""Stress the descriptor-zero contract on Linux without sleeps or assumed pipe boundaries."""

import argparse
import json
import os
import socket
import subprocess
import sys
from base64 import b64decode
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile


def captures():
    body = Path("docs/scan.html").read_bytes().split(b'id="experiment">')[1].split(b"</script>")[0]
    item = json.loads(body)["downloads"]["flag-lab.zip"]
    with ZipFile(BytesIO(b64decode(item["data"], validate=True))) as archive:
        small = archive.read("changed/closed.ww")
        big = archive.read("evidence/closed.ww")
    assert (
        sha256(small).hexdigest() == "a13db019c1da181558f6dc444ad84d4154fc813cd997bb2733167f81c1d647c8"
    )
    assert (
        sha256(big).hexdigest() == "95ac53f36faf61c60f71fadb2be10d1af782fffc8bfef2a6a63333df56f598e8"
    )
    return small, big


def vectors():
    small, big = captures()
    assert len(small) < 8192 < len(big)
    for p, data in (("small", small), ("large", big)):
        for n in ((8191, 8192) if len(data) > 8192 else (8192,)):
            parts = [data[i : i + n] for i in range(0, len(data), n)]
            assert b"".join(parts) == data
            yield f"{p} packets up to {n}", parts, 0
        # A stale last buffer or overwriting earlier bytes breaks these.
        parts = [data[:1], data[1:3], data[3:6]]
        parts += [data[i : min(i + 8192, len(data) - 1)] for i in range(6, len(data) - 1, 8192)]
        parts.append(data[-1:])
        assert b"".join(parts) == data
        yield p + " split magic, separate LF", parts, 0
        yield p + " missing LF", parts[:-1], 1
        yield p + " unseen extra word", parts + [b"0\n"], 1
    yield "EOF without a frame", [], 1
    yield "valid prefix followed by invalid byte", [small, b"\0"], 1
    # A valid numeral padded with leading zeroes is still a single numeral.
    # The grammar bounds its value, not its digit count.
    yield "magic split at full buffer", [b"0" * 8191 + small[:1], small[1:]], 0


def run(binary, fd, expected, name):
    p = subprocess.run([binary], stdin=fd, capture_output=True, timeout=30, check=False)
    if p.returncode != expected or p.stdout or p.stderr:
        raise AssertionError((name, p.returncode, p.stdout[:100], p.stderr[:100]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path)
    binary = parser.parse_args().binary
    if binary and sys.platform != "linux":
        parser.error("Use the replay executable on native Linux")
    for title, chunks, code in vectors():
        assert all(0 < len(c) <= 8192 for c in chunks)
        print(title, [len(c) for c in chunks], "expected status", code, flush=True)
        if binary:
            # Launch the reader before sending. A socket may stop accepting
            # writes once part of the larger transcript is queued.
            send, receive = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            with send, receive, subprocess.Popen(
                [binary.resolve()], stdin=receive, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            ) as child:
                try:
                    send.settimeout(5)
                    for part in chunks:
                        if send.send(part) != len(part):
                            raise AssertionError("incomplete packet")
                    send.shutdown(socket.SHUT_WR)
                    out, err = child.communicate(timeout=30)
                finally:
                    if child.poll() is None:
                        child.kill()
                if child.returncode != code or out or err:
                    raise AssertionError((title, child.returncode, out[:100], err[:100]))
    if binary:
        directory = os.open(".", os.O_DIRECTORY | os.O_RDONLY)
        try:
            run(binary.resolve(), directory, 2, "EISDIR")
        finally:
            os.close(directory)
        print("Passed all packet and read-error checks")
    else:
        print("Expected inputs only, executable not run")
