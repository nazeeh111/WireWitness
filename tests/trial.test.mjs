import { strict as assert } from "node:assert";
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

const root = fileURLToPath(new URL("../", import.meta.url));
const read = path => readFileSync(resolve(root, path));
const library = resolve(root,process.env.WW_DOM || "build/dev/linkedom.mjs");
const skip = existsSync(library) ? false : "make test-ui installs the pinned DOM fixture";
const html = read("docs/trial.html").toString();
const script = html.split("<script>")[1].split("</script>")[0];
const data = JSON.parse(html.split('id="experiment">')[1].split("</script>")[0]);
const source = read("src/wirewitness/static/trial-model.js").toString();
const model = vm.runInNewContext(source+";Trial");
const sha = bytes => createHash("sha256").update(bytes).digest("hex");

async function load() {
  assert.equal(sha(readFileSync(library)),"0f4d0c736eac11c98c1d7b7a041a0c36c8d5aa706dfeae64d84747d8b333f3d3");
  const { parseHTML } = await import(pathToFileURL(library));
  const { document } = parseHTML(html);
  const saved = [];
  const context = vm.createContext({document, URL:{
    createObjectURL(x) {saved.push(x);return "blob:fixture";}, revokeObjectURL() {}
  }, Blob,atob,Uint8Array,setTimeout() {},console});
  new vm.Script(script,{filename:"trial.js"}).runInContext(context);
  const get = id => document.getElementById(id);
  return {get,document,saved,click:id=>get(id).click()};
}

test("The page pins the exact scripts, monitor, family and original download",()=>{
  assert.equal(script,source+"\n"+read("src/wirewitness/static/trial.js").toString());
  assert.ok(html.includes("script-src 'sha256-"+createHash("sha256").update(script).digest("base64")+"'"));
  assert.doesNotMatch(html,/connect-src|<script[^>]+src=|@(?:app|policy|payload|licenses)@/);
  assert.equal(data.reference,read("docs/evidence/mailbox/monitor.sv").toString());
  assert.deepEqual(data.record, JSON.parse(read("docs/evidence/conformance.json")));
  const zip = Buffer.from(data.download.data, "base64");
  assert.equal(sha(zip), data.download.sha256);
  assert.equal(zip.length,data.download.bytes);
});

test("All browser spellings and 718848 responses match the Icarus receipt",()=>{
  const programs = createHash("sha256"), results = createHash("sha256");
  const edges = model.drive(model.defaults);
  for (const code of model.programs()) {
    programs.update(createHash("sha256").update(model.print(code,data.tokens)).digest());
    const logic = model.logic(code);
    const rows = [];
    for (let i = 0; i < 32; i++) {
      const old = i&1, clear = (i>>1)&1;
      const valid = logic.en && !clear;
      const alarm = valid && ((logic.alarms >> (i>>2))&1);
      rows.push(8*valid + 4*alarm + 2*old + (clear ? logic.reset : alarm ? logic.store : old));
    }
    for (let f = 0; f < 2; f++) for (let s = 0; s < 2; s++) {
      const trace = model.run(logic, edges);
      let old = s;
      for (let i = 0; i < 5; i++) {
        const row = rows[i===0 ? 16*f+2+old : 16*edges[i].full+8*edges[i].put+4*edges[i].take+old];
        assert.equal(row>>2&1, trace.alarms[i]);
        assert.equal(row&1, trace.levels[i]);
        rows.push(row);
        old = row&1;
      }
    }
    results.update(Buffer.from(rows));
  }
  assert.equal(programs.digest("hex"),data.record.ordered_program_digests_sha256);
  assert.equal(results.digest("hex"),data.record.response_sha256);
});

test("Only the two recorded four-command orders admit a complete pair",()=>{
  const wins = [];
  for (let i = 0; i < 256; i++) {
    const drive = [0,1,2,3].map(j=>(i>>(j*2))&3);
    const test = model.simulate(drive);
    const counts = Array.from({length:32},(_,mask)=>model.count(test,mask));
    for (let mask=0; mask<32; mask++) {
      const size=model.indices(mask).length;
      if (size===1) assert.ok(counts[mask]>6);
      if (size===2 && counts[mask]===6) wins.push([drive,mask]);
      assert.equal(counts[mask]===6, model.candidates(test,mask).every(
        c=>model.logic(c).key===model.good.key));
    }
    if (counts[31]===6) {
      for (let mask=0;mask<32;mask++) {
        const extra = model.augment(test,mask);
        const proposed = extra.reduce((m,j)=>m|(1<<j),mask);
        assert.equal(counts[proposed],6);
        for (let j=0;j<32;j++) if (model.indices(j).length < extra.length) assert.ok(counts[mask|j]>6);
      }
    }
  }
  assert.deepEqual(wins.sort(),[[[2,0,3,2],24],[[2,3,0,2],24]]);
});

test("Repairs minimize edited commands then new readings for all 8192 input and mask pairs",()=>{
  const possible = [[2,0,3,2],[2,3,0,2]];
  for (let i=0;i<256;i++) {
    const drive = [0,1,2,3].map(j=>(i>>(j*2))&3);
    const changes = q => q.filter((cmd,j)=>cmd!==drive[j]).length;
    const nearest = Math.min(...possible.map(changes));
    for (let mask=0;mask<32;mask++) {
      const fix = model.repair(drive,mask);
      assert.equal(changes(fix.commands),nearest);
      assert.equal(fix.changes,nearest);
      assert.ok(possible.some(q=>q.join()===fix.commands.join()));
      assert.deepEqual([...fix.more].sort(),[3,4].filter(j=>!(mask&(1<<j))));
      // Subsequent UI edits must leave the cached search results untouched.
      fix.commands[0]=0;
    }
  }
});

test("A second sample exposes the early alarm and leaves only equivalent circuits",{skip},async()=>{
  const {get,click,saved} = await load();
  assert.equal(get("fits").textContent,"6,912");
  assert.match(get("cause").textContent,/ignores take/);
  assert.equal(get("action").textContent,"Read after edge 4");
  click("download");
  assert.equal(await saved.at(-1).text(),data.early);
  click("action");
  assert.equal(get("fits").textContent,"6");
  assert.match(get("case").textContent,/same behavior/);
  assert.match(get("right").textContent,/probe\[0\] & ~probe\[2\]/);
  assert.equal(get("read-3").getAttribute("aria-pressed"),"true");
  click("next");
  assert.equal(get("counter").textContent,"2 / 5");
  click("read-4");
  assert.equal(get("fits").textContent,"6,912");
  click("read-3");
  assert.equal(get("fits").textContent,"13,824");
  click("save");
  assert.equal(sha(Buffer.from(await saved.at(-1).arrayBuffer())),data.download.sha256);
});

test("When more samples cannot help, change the actual mailbox input",{skip},async()=>{
  const {get,click} = await load();
  click("edit");
  click("put-1");
  assert.match(get("why").textContent,/all five readings/);
  assert.match(get("action").textContent,/complete test/);
  assert.match(get("why").textContent,/and read edge 4\./);
  click("action");
  assert.equal(get("fits").textContent,"6");
  click("restore");
  assert.equal(get("fits").textContent,"6,912");
  assert.equal(get("put-1"),null);
});

test("Local comparisons reject alternate spelling, unsupported text and stale reads",{skip},async()=>{
  const {get,click} = await load();
  async function select(file) {
    Object.defineProperty(get("file"),"files",{configurable:true, value:[file]});
    await get("file").onchange();
  }
  await select(new Blob([data.early]));
  click("action");
  assert.match(get("case").textContent,/fails after edge 4/);
  await select(new Blob([data.reference]));
  assert.match(get("case").textContent,/Exact file/);
  for (const invalid of [data.reference+" ",data.reference.replace("gate_5","gate_2"),"x".repeat(1000)]) {
    await select(new Blob([invalid]));
    assert.match(get("fileStatus").textContent,/No file verdict/);
  }
  let finish;
  const slow = select({size:2,arrayBuffer(){return new Promise(r=>{finish=r;});}});
  await select(new Blob([data.early]));
  finish(new Uint8Array([0,255]).buffer);
  await slow;
  assert.match(get("case").textContent,/fails after edge 4/);
});

test("Cycling comparisons announces the example without replacing the reading verdict",{skip},async()=>{
  const {get,click} = await load();
  const verdict = get("verdict").firstChild;
  click("next");
  assert.ok(get("verdict").firstChild === verdict,"Do not rewrite the live reading result");
  const status = get("comparisonStatus");
  assert.equal(status.getAttribute("role"),"status");
  assert.equal(status.textContent,"Comparison 2 of 53. " + get("case").textContent + ". " + get("cause").textContent);
  click("previous");
  assert.match(status.textContent,/^Comparison 1 of 53\..*ignores take/);
  click("action");
  assert.equal(status.textContent,"");
  assert.equal(get("fits").textContent,"6");
});

test("Local comparison keeps keyboard focus on a visible control",{skip},async()=>{
  const {get,click,document} = await load();
  // LinkeDOM dispatches focus events but does not maintain activeElement.
  let focused = get("load");
  Object.defineProperty(document,"activeElement",{get:()=>focused});
  get("load").addEventListener("focus",()=>{ focused = get("load"); });
  Object.defineProperty(get("file"),"files",{value:[new Blob([data.early])]});
  const pending = get("file").onchange();
  focused = get("next");
  await pending;
  assert.ok(get("picker").hidden);
  const afterLoad = focused.id;
  focused = get("leave");
  click("leave");
  assert.ok(get("leave").hidden);
  assert.deepEqual([afterLoad,focused.id],["load","load"]);
});
