"""Inventory replays for a strict-decimal status-only companion. Optional Linux run."""
from pathlib import Path
from collections import Counter
import argparse, base64, io, json, runpy, subprocess, zipfile

frames = runpy.run_path("tests/frames/vectors.py")
retired = {
    "search then replay", "all shared readers", "payment then ordinary",
    "512 free search rails", "large pinned question", "prefix replay", "prefix discovery",
}

def supports(tape):
    head, *lines = tape.splitlines()
    assert head == b"771 " + str(len(lines)).encode() and lines
    return all(not x.startswith(b"0 ") or x.startswith(b"0 0 515 ") for x in lines)

def vectors():
    for name, tape, status, _ in frames["cases"]():
        if name in {"noncanonical plus and tabs", "mixed whitespace"}:
            # Lexical acceptance of these two depends on the byte parser, outside ClosedBatch.
            continue
        yield "synthetic", name, tape, status == 0 and name not in retired
    for name, tape, _, _ in frames["corpus_cases"](Path(".")):
        yield "corpus", name, tape, supports(tape)
    stream = Path("docs/scan.html").read_bytes().split(b'id="experiment">')[1].split(b"</script>")[0]
    download = json.loads(stream)["downloads"]["flag-lab.zip"]
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(download["data"],validate=True))) as z:
        for name in ("changed", "marked", "evidence"):
            tape=z.read(name + "/closed.ww")
            assert supports(tape)
            yield "recorded", name, tape, True
            head,*lines=tape.splitlines()
            k = int(head.split()[1])
            for count in [k - 1, k + 1]:
                yield "count-control", name+" "+str(count), b"771 "+str(count).encode()+b"\n"+b"\n".join(lines)+b"\n", False
            yield "suffix-control", name, tape+b"0\n", False
            yield "truncation", name, tape.rsplit(b" ",1)[0]+b"\n", False
    # Check all mixed orders and reject a true ordinary root in each position.
    end = frames["END"]
    true = [1, 1, *end[2:]]
    matrix = [0,0,515,2,0,0,1,0,1]
    for n in range(1,5):
        for mask in range(1<<n):
            parts=[matrix if mask>>i&1 else end for i in range(n)]
            yield "all orders",str((n,mask)),frames["batch"](*parts), True
            for i in range(n):
                wrong=[*parts[:i],true,*parts[i+1:]]
                yield "bad root",str((n,mask,i)),frames["batch"](*wrong),False

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--binary",type=Path,help="Linux only. Status 0 means success. Status 1 means rejection.")
    args=p.parse_args()
    counts=Counter()
    for group,name,tape,ok in vectors():
        counts[(group,ok)] += 1
        if args.binary:
            run=subprocess.run([args.binary.resolve()],input=tape,capture_output=True,timeout=30)
            if run.returncode!=int(not ok) or run.stdout or run.stderr:
                raise ValueError((group,name,ok,run.returncode,run.stdout[:100],run.stderr[:100]))
    print("Ran status-only companion" if args.binary else "Prepared expected cases only, no execution")
    print("Total",sum(counts.values()),"by group and acceptance",dict(counts))
