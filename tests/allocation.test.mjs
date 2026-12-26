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

// Render an allocation without the OpenTitan lab's custom captures.
const pulse=JSON.parse(text("docs/loss.html").split('id="experiment">')[1].split("</script>")[0]);
const signals=Object.keys(pulse.curve.control.ages);
const indices=nets=>nets.map(net=>signals.indexOf(net));
const local={
  report:pulse.curve,signals,free:indices(pulse.curve.observed),
  groups:pulse.curve.actions.map(a=>indices(a.signals)),
  downloads:Object.fromEntries(pulse.curve.points.map(q=>[q.rtl,pulse.downloads["curve/"+q.rtl]])),
  transcript:JSON.parse(text("integration/erasures/results.json")).files["curve/closed.ww"]
};
const arrivals=get=>Array.from(get("twins").querySelector(".arrival-table").children,
  row=>Array.from(row.children,cell=>cell.textContent));

test("the erasure purchase, wrapper flags and proof rows use the same physical signals",{skip},async()=>{
  const {get,click,input,cut,downloads}=await run(local);
  assert.match(get("guide").href,/docs\/pipeline\.md$/);
  assert.match(get("scope-proof").textContent,/5 price rows/);
  assert.ok(get("digest").textContent.endsWith(local.transcript));
  assert.match(get("choice-b3").textContent,/Early status \+ Late status/);
  assert.equal(get("presence").hidden,false);
  assert.match(get("presence").textContent,/ww_present\[i\]/);
  for(const q of pulse.curve.points) {
    input("bits",q.bits);
    assert.equal(get("answer").dataset.plan,q.name);
    click("rtl");
    const body=Buffer.from(await downloads.at(-1).arrayBuffer());
    assert.equal(hash(body),local.downloads[q.rtl].sha256);
    for(const {index,net} of q.pins) {
      const age=pulse.curve.control.ages[net];
      assert.ok(body.toString().includes("probe["+index+"] = "+net+", age "+age+"."));
      assert.ok(get("pins").textContent.includes("probe["+index+"]  "+net+"  ·  age "+age+"  ·  present["+index+"]"));
    }
  }
  input("rate",11);
  assert.equal(get("answer").dataset.plan,"b4"); // Tie on total, lower probe price.
  input("rate",12);
  assert.equal(get("answer").dataset.plan,"b3");
  assert.match(get("path").textContent,/8 ≤ data states < 16/);
  cut(1);
  assert.match(get("separator").textContent,/Early status/);
  for(let t=2;t<=5;t++){
    assert.deepEqual(arrivals(get).slice(1),[
      ["Event",String(t),"A 0 · B 1"],["lost",String(t),"Before cut"],
      ["stages[0]",String(t+1),"Before cut"],["stages[1]",String(t+2),"Erased"],
      ["Alarm due",String(t+5),"A 0 · B 1"]
    ]);
    if(t<5) click("later");
  }
  assert.equal(get("later").disabled,true);
  input("budget",17);
  assert.equal(get("answer").dataset.plan,"b4");
});

test("one additional code switches the installed 128-stage filter",{skip},async()=>{
  const page=text("docs/deep.html");
  const deep=JSON.parse(page.split('id="experiment">')[1].split("</script>")[0]);
  const results=JSON.parse(text("integration/erasures/deep/results.json")).data;
  assert.equal(page.split("<script>")[1].split("</script>")[0],code);
  assert.equal(deep.transcript,results.curves.e1.sha256["closed.ww"]);
  assert.deepEqual(deep.report.points,results.curves.e1.points);
  const {get,input,click,cut,downloads}=await run(deep);
  assert.match(get("title").textContent,/31 registers/);
  assert.equal(get("boundary").hidden,false);
  assert.equal(get("bits").value,"96");
  assert.match(get("pins").textContent,/probe\[0\].*age 127/);
  assert.match(get("pins").textContent,/probe\[1\].*age 31/);
  for(const [id,cap,key,cost] of [["enough",1n<<127n,"b127",1],["short",(1n<<127n)-1n,"b96",5]]) {
    click(id);
    assert.equal(get("bits").value,cap.toString());
    assert.equal(get("answer").dataset.plan,key);
    assert.equal(get(id).getAttribute("aria-pressed"),"true");
    assert.ok(get("answer").textContent.includes("price "+cost+" with "+key));
    assert.ok(get("commands").textContent.startsWith("wirewitness allocate project.json --replay evidence"));
    click("rtl");
    assert.equal(hash(Buffer.from(await downloads.at(-1).arrayBuffer())),results.curves.e1.sha256[key+"-monitor.sv"]);
  }
  cut(0);
  input("source",102);
  assert.deepEqual(arrivals(get).slice(1),[
    ["Event","102","A 0 · B 1"],["filter_i","102","Before cut"],
    ["stored_vector_q[30]","133","Before cut"],["stored_vector_q[126]","229","Erased"],
    ["stored_vector_q[127]","230","After report"],["Alarm due","229","A 0 · B 1"]
  ]);
  assert.equal(get("later").disabled,true);
  click("evidence");
  const blob=Buffer.from(await downloads.at(-1).arrayBuffer());
  assert.equal(hash(blob),deep.downloads["delayed-input.zip"].sha256);
  click("reset");
  assert.equal(get("bits").value,"96");
  assert.equal(get("answer").dataset.plan,"b96");
});

test("the zero-delay erasure witness distinguishes erased and late copies",{skip},async()=>{
  // Same offered ages as the quoted 'absent' case. Only the free age is timely.
  const report={...pulse.curve,delay:0,history:0,status:"hidden",points:[],
    control:{...pulse.curve.control,coverage_rows:0},
    cuts:[{example:[0,1],from_age:0,erased:[0],states:null,cost:null}]};
  const {get}=await run({...local,report,downloads:{}});
  assert.equal(get("details").hidden,true);
  assert.equal(get("source").hidden,true);
  assert.deepEqual(arrivals(get).slice(2,-1),[
    ["lost","0","Erased"],["stages[0]","1","After report"],
    ["stages[1]","2","After report"],["stages[2]","3","After report"]
  ]);
  assert.doesNotMatch(get("commands").textContent,/--data-states/);
});

test("a 155-digit limit and all three exact boundaries produce full decimal replay commands",{skip},async()=>{
  // Projection of the ordinary denied case in test_pipeline.py at D=H=512.
  // JSON rounds a user limit of 2^512-1. The renderer also embeds the original decimal.
  const limit=(1n<<512n)-1n;
  const points=[[509,11,[1],"stages[2]"],[510,7,[0],"stages[1]"],[512,0,[],"lost"]]
    .map(([bits,cost,selected,net],i)=>({
      bits,states:2**bits,name:"b"+bits,cost,selected,pins:[{index:0,net}],active:cost?[i+1]:[],
      monitor:{age:512-bits,phase_bits:11,sticky_bits:1,state_bits:bits+12}
    }));
  const report={...pulse.curve,points,delay:512,history:512,minimum_states_lower:2**509,
    control:{...pulse.curve.control,erasures:0},initial:{states:Number(limit)},
    cuts:points.map(({states},i)=>({states,separators:[[],[1],[0,1]][i]}))};
  const {get,click,input,cut}=await run({...local,report,downloads:{},state_limit:String(limit)});
  assert.equal(get("bits").type,"text");
  assert.equal(get("bits").value,String(limit));
  assert.equal(get("answer").dataset.plan,"b510");
  assert.match(get("path").textContent,/2\^510 ≤ data states < 2\^512/);
  for(const [bits,below] of [[509,""],[510,"b509"],[512,"b510"]]){
    const states=1n<<BigInt(bits);
    input("bits",states-1n);
    assert.equal(get("answer").dataset.plan,below);
    input("bits",states);
    assert.equal(get("answer").dataset.plan,"b"+bits);
    assert.ok(get("commands").textContent.includes("--data-states "+states+" --budget"));
  }
  input("bits",limit+2n);
  assert.match(get("answer").textContent,/whole numbers/);
  click("reset");
  cut(0);
  assert.equal(get("source").hidden,false);
  input("source",1020);
  assert.deepEqual(arrivals(get).slice(-2),[
    ["stages[2]","1023","Before cut"],["Alarm due","1532","A 0 · B 1"]
  ]);
  assert.equal(get("later").disabled,true);
  click("earlier");
  assert.equal(get("source").value,"1019");
  click("use-bits");
  assert.equal(get("bits").type,"number");
  assert.equal(get("bits").value,"510");
});
