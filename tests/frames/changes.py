"""Compile one invalid implementation per process without changing the tested program."""
import hashlib, json, os, re, runpy, shutil, subprocess, sys, tempfile
from pathlib import Path
mod=runpy.run_path("tests/frames/mutations.py")
CASES={
  "delimiter":("decimal","n == 32 ||","n == 33 ||"),
  "radix":("decimal","checked_mul(10)","checked_mul(11)"),
  "final":("decimal","if live { return None; }","if live && false { return None; }"),
  "tag":("closed_item","!= 515","!= 514"),
  "discovery":("closed_item","_, _) => None","_, _) => Some(())"),
  "count":("closed_items","while left > 0","while left > 1"),
  "suffix":("closed_words","if !words.is_empty()","if false && !words.is_empty()"),
  "status":("verdict","None => 1","None => 0"),
  "descriptor":("receive","io::read(0","io::read(2"),
  "bytes":("receive","input.extend_from_bytes(chunk);","input.extend_from_bytes(&buffer);"),
}
mod["CASES"].update(CASES)
root=Path.cwd()
base=(root/mod["TARGET"]).read_text()
old=json.loads((root/"build/native/build.json").read_text())
assert old['steps'][-1]['kind']=='verdict'
for path, sha in old['sources'].items():
    assert hashlib.sha256(Path(path).read_bytes()).hexdigest()==sha
failures=[]
for name, (fn,_,_) in CASES.items():
    variant=mod['altered'](base,name)
    with tempfile.TemporaryDirectory() as temp:
        folder=Path(temp)
        shutil.copytree('kernel',folder/'kernel')
        (folder/mod['TARGET']).write_text(variant)
        (folder/'tools').mkdir()
        for tool in ('build_kernel.py','deps.py','logic.json'):
            shutil.copyfile(root/'tools'/tool,folder/'tools'/tool)
        out=subprocess.run([sys.executable,'-B','tools/build_kernel.py','--upstream',root/'build/rattle','--kit',root/'build/community','--work',folder/'run','--jobs','2'],cwd=folder,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=460,text=True)
    log=re.sub(r'\x1b\[[0-9;]*m','',out.stdout)
    _,stage,tail=log.partition('Checking theorem witness')
    detail=tail.split('Traceback')[0].strip()
    print(name,out.returncode,detail[:1150],flush=True)
    if not stage or out.returncode==0 or 'Checking verdict witness' in tail or 'error:' not in detail:
        failures.append(name)
    value=detail[:900].replace('%','%25').replace('\r','%0D').replace('\n','%0A')
    print(f'::notice title={name}::{value}',flush=True)
assert not failures,failures
