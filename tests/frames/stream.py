"""Exercise short reads, input errors and EOF on the confined Linux replay process."""

import os
import socket
import subprocess
from collections import Counter
from pathlib import Path
from runpy import run_path

replay = run_path(str(Path(__file__).resolve().with_name("replay.py")))
BUFFER = 8192


def packets(captures):
    small, big = captures["changed"], captures["evidence"]
    if not len(small) < BUFFER < len(big):
        raise ValueError("The recordings must straddle the input buffer size")
    for name, data in (("small", small), ("large", big)):
        for size in (BUFFER - 1, BUFFER) if len(data) > BUFFER else (BUFFER,):
            parts = [data[i : i + size] for i in range(0, len(data), size)]
            yield f"{name} packets up to {size}", parts, 0
        # Split the magic and final LF. The preceding short read leaves
        # bytes in the buffer which must never become part of the tape.
        parts = [data[:1], data[1:3], data[3:6]]
        parts += [data[i : min(i + BUFFER, len(data) - 1)] for i in range(6, len(data) - 1, BUFFER)]
        parts.append(data[-1:])
        if b"".join(parts) != data or parts[-1] != b"\n":
            raise ValueError(f"Incorrect split of {name}")
        yield name + " split magic and final LF", parts, 0
        yield name + " missing LF", parts[:-1], 1
        yield name + " extra word", parts + [b"0\n"], 1
    yield "EOF without a frame", [], 1
    yield "invalid byte after a valid frame", [small, b"\0"], 1
    # The grammar bounds the value, not the length, of a numeral.
    yield "magic split at full buffer", [b"0" * (BUFFER - 1) + small[:1], small[1:]], 0


def exchange(binary, parts):
    # Unlike a pipe, SEQPACKET preserves the chosen record boundaries.
    # Keep each packet within the reader's buffer to avoid losing any bytes.
    send, receive = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with (
        send,
        receive,
        subprocess.Popen(
            [binary], stdin=receive, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        ) as child,
    ):
        # Start the receiver before sending. Preloading the larger frame
        # could block before the first read on a small socket buffer.
        try:
            send.settimeout(10)
            for part in parts:
                if send.send(part) != len(part):
                    raise AssertionError("Incomplete packet")
            send.shutdown(socket.SHUT_WR)
            out, err = child.communicate(timeout=30)
        finally:
            if child.poll() is None:
                child.kill()
        return child.returncode, out, err


def expect_error(binary, fd, name):
    p = subprocess.run([binary], stdin=fd, capture_output=True, timeout=30, check=False)
    if p.returncode != 2 or p.stdout or p.stderr:
        raise AssertionError((name, 2, p.returncode, p.stdout[:100], p.stderr[:100]))


def read_errors(binary):
    directory = os.open(".", os.O_DIRECTORY | os.O_RDONLY)
    try:
        expect_error(binary, directory, "EISDIR")
    finally:
        os.close(directory)
    # Deliver a complete valid frame, then leave the write end open. On
    # a nonblocking pipe, the second read fails with EAGAIN instead of EOF.
    reader, writer = os.pipe()
    try:
        os.set_blocking(reader, False)
        frame = b"771 1\n1 0 0 0 0 0\n"
        if os.write(writer, frame) != len(frame):
            raise AssertionError("Incomplete frame")
        expect_error(binary, reader, "EAGAIN after valid input")
    finally:
        os.close(reader)
        os.close(writer)


def main():
    binary = replay["arguments"](__doc__)
    statuses = Counter()
    for name, chunks, expected in packets(replay["captures"]()):
        if any(not 0 < len(c) <= BUFFER for c in chunks):
            raise ValueError(f"Invalid packet size in {name}")
        statuses[expected] += 1
        if binary:
            actual, out, err = exchange(binary, chunks)
            if actual != expected or out or err:
                raise AssertionError((name, expected, actual, out[:100], err[:100]))
    if binary:
        read_errors(binary)
    mode = "PASS" if binary else "Prepared only"
    print(
        f"{mode} {statuses.total()} packet streams ({statuses[0]} accept, {statuses[1]} reject)"
        " and 2 read errors (EISDIR, EAGAIN)"
    )


if __name__ == "__main__":
    main()
