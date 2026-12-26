import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {existsSync,readFileSync} from "node:fs";
import {resolve} from "node:path";
import test from "node:test";
import {fileURLToPath,pathToFileURL} from "node:url";
import vm from "node:vm";

const root=fileURLToPath(new URL("../",import.meta.url));
const text=file=>readFileSync(resolve(root,file),"utf8");
const html=text("docs/allocation.html");
const code=html.split("<script>")[1].split("</script>")[0];
const sample=JSON.parse(html.split('id="experiment">')[1].split("</script>")[0]);
const study=JSON.parse(text("integration/filters/marginal-results.json"));
const library=resolve(root,process.env.WW_DOM||"build/dev/linkedom.mjs");
const skip=existsSync(library)?false:"make test-ui installs the approved DOM fixture";
const hash=x=>createHash("sha256").update(x).digest("hex");

async function run(data=sample) {
  assert.equal(hash(readFileSync(library)),"0f4d0c736eac11c98c1d7b7a041a0c36c8d5aa706dfeae64d84747d8b333f3d3");
  const {parseHTML}=await import(pathToFileURL(library));
  const {document}=parseHTML(html);
  const get=id=>document.getElementById(id);
  get("experiment").textContent=JSON.stringify(data);
  const downloads=[];
  const context=vm.createContext({document,Blob,atob,Uint8Array,console,
    URL:{createObjectURL(x){ downloads.push(x);return "blob:test"; },revokeObjectURL(){}},
    setTimeout(){}
  });
  new vm.Script(code,{filename:"allocation.js"}).runInContext(context);
  function input(id,value) {
    get(id).value=String(value);
    get(id).oninput();
  }
  function cut(i) {
    for(const opt of get("cut").querySelectorAll("option"))
      opt.toggleAttribute("selected",opt.value===String(i));
    get("cut").onchange();
  }
  return {get,input,cut,click:id=>get(id).click(),downloads,context};
}

test("four verified exports and the complete replay package",()=>{
  assert.equal(code,text("src/wirewitness/static/allocation.js"));
  assert.ok(html.includes("script-src 'sha256-"+createHash("sha256").update(code).digest("base64")+"'"));
  assert.equal(html.match(/<script\b/g).length,2);
  assert.doesNotMatch(html,/connect-src|<script[^>]+src=|@(?:app|policy|payload|licenses)@/);
  assert.deepEqual(sample.report,study.report);
  assert.equal(sample.transcript,study.closed);
  assert.equal(Object.keys(sample.downloads).length,5);
  for(const [name,file] of Object.entries(sample.downloads)) {
    const bytes=Buffer.from(file.data,"base64");
    assert.equal(file.sha256,hash(bytes));
    assert.equal(file.bytes,bytes.length);
    if(name.endsWith(".sv")) assert.equal(file.sha256,study.checks[name.split("-")[0]].sha256["monitor.sv"]);
  }
});

test("one lost reading is recovered on the second available copy",{skip},async()=>{
  const {get,click,input}=await run();
  assert.match(get("selected").textContent,/s5/);
  assert.match(get("diagnosis").textContent,/ambiguous/);
  assert.equal(get("traces").querySelectorAll(".missing").length,1);
  assert.equal(get("traces").querySelectorAll(".recovered").length,0);
  input("sample",1);
  assert.match(get("reading").textContent,/Input unknown/);
  click("compare");
  assert.match(get("selected").textContent,/s3/);
  assert.match(get("diagnosis").textContent,/Confirmed at sample 4/);
  assert.equal(get("sample").value,"3");
  assert.match(get("reading").textContent,/Age 2 1/);
  assert.equal(get("traces").querySelectorAll(".recovered").length,1);
  assert.match(get("commands").textContent,/near-miss-s3.vcd .*--plan s3/);
  click("next");
  assert.equal(get("sample").value,"4");
  click("compare");
  assert.match(get("diagnosis").textContent,/1011 and 1111/);
  assert.match(get("commands").textContent,/near-miss-s5.vcd .*--plan s5/);
  input("sample",15);
  assert.equal(get("next").disabled,true);
  input("sample",0);
  assert.equal(get("prev").disabled,true);
});

test("recommendation, inspection and budget are distinct",{skip},async()=>{
  const {get,input,click,downloads}=await run();
  for(const [bits,name] of ["s1","s2","s3","s5"].entries()) {
    input("bits",bits);
    assert.equal(get("answer").dataset.plan,name);
    assert.equal(get("metrics").querySelector("dd").textContent,String(bits));
    assert.equal(get("choice-"+name).getAttribute("aria-pressed"),"true");
    click("rtl");
    assert.equal(hash(Buffer.from(await downloads.at(-1).arrayBuffer())),study.checks[name].sha256["monitor.sv"]);
  }
  input("rate",2);
  input("budget",1);
  assert.equal(get("answer").dataset.plan,"s3");
  assert.match(get("answer").textContent,/total 5/);
  click("choice-s1");
  assert.equal(get("answer").dataset.plan,"s3");
  assert.match(get("eligibility").textContent,/exceeds/);
  input("bits",0);
  assert.match(get("answer").textContent,/at least 4/);
  input("bits","-1");
  assert.match(get("answer").textContent,/whole numbers/);
  click("reset");
  click("use-states");
  input("bits","4");
  assert.equal(get("answer").dataset.plan,"s3");
  input("bits","0");
  assert.match(get("answer").textContent,/State counts/);
  click("evidence");
  assert.equal(hash(Buffer.from(await downloads.at(-1).arrayBuffer())),sample.downloads["near-miss.zip"].sha256);
});

test("all shown histories agree on the claimed continuation and disagree at the owed event",{skip},async()=>{
  const {get,click,cut}=await run();
  for(const [j,w] of sample.witnesses.entries()){
    cut(j);
    let index=0;
    const crossing=sample.report.cuts[j].separators;
    const keys=[...sample.free,...sample.groups.flatMap((g,i)=>crossing.includes(i)?[]:g)];
    for(let a=0;a<w.prefixes.length;a++) for(let b=a+1;b<w.prefixes.length;b++){
      const paths=w.pairs[index].map(([p,x],j)=>w.prefixes[j?b:a][p].concat(x));
      assert.equal(paths[0].length,paths[1].length);
      const split=w.prefixes[0][0].length;
      for(let t=split;t<paths[0].length;t++) for(const key of keys)
        assert.equal(sample.moves[paths[0][t]][key+1],sample.moves[paths[1][t]][key+1]);
      const goal=paths[0].length-1-sample.report.delay;
      const event=paths.map(path=>path.map(i=>sample.moves[i][0]).join(""));
      assert.notEqual(event[0][goal],event[1][goal]);
      const caption=get("twins").querySelector("svg").getAttribute("aria-label");
      assert.ok(caption.endsWith("A · event "+event[0]+". B · event "+event[1]));
      assert.equal(get("pair-index").textContent,(index+1)+" / "+w.pairs.length);
      if(++index<w.pairs.length) click("later");
    }
    assert.equal(index,w.pairs.length);
    assert.equal(get("later").disabled,true);
  }
});

test("unresolved, hidden and user-defined reports",{skip},async()=>{
  const free=sample.report.points.at(-1);
  const partial={...sample,captures:null,witnesses:[],report:{...sample.report,
    complete:false,status:"partial",minimum_states_lower:1,cuts:[],points:[{...free,active:[]}]}};
  const {get,input}=await run(partial);
  input("bits",0);
  assert.match(get("answer").textContent,/Unknown/);
  assert.match(get("why").textContent,/unresolved/);
  input("bits",3);input("rate",1);
  assert.match(get("answer").textContent,/Feasible/);
  const bound=await run({...partial,witnesses:sample.witnesses.slice(0,1),report:{...partial.report,
    complete:true,status:"exact",minimum_states_lower:5,actions:[],
    cuts:[{...sample.report.cuts[0],separators:[]}]}});
  assert.match(bound.get("why").textContent,/whole menu cannot reduce the 5 data states/);
  input("bits",2);
  assert.match(get("answer").textContent,/Unknown/);
  const hidden=await run({...partial,witnesses:[{paths:[[0],[1]]}],report:{...partial.report,
    event:"<b>stored_value_q</b>",points:[],complete:true,status:"hidden",
    cuts:[{kind:"collision",states:null,separators:[]}]}});
  assert.equal(hidden.get("predicate").querySelector("b"),null);
  assert.equal(hidden.get("details").hidden,true);
  assert.match(hidden.get("why").textContent,/whole menu/);
});
