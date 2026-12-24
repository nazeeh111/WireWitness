// Exercise the shipped self-contained HTML, including emitted data and JS.
// The DOM tests intentionally make no layout or browser claims.
import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync, existsSync} from "node:fs";
import {createHash} from "node:crypto";
import {fileURLToPath,pathToFileURL} from "node:url";
import {resolve} from "node:path";
import {createRequire} from "node:module";
import vm from "node:vm";

const root=fileURLToPath(new URL("../",import.meta.url));
const plot=createRequire(import.meta.url)("../src/wirewitness/static/wave.js");
const html=readFileSync(resolve(root,"docs/demo.html"),"utf8");
const script=html.split("<script>")[1].split("</script>")[0];
const payload=JSON.parse(html.split('id="experiment">')[1].split("</script>")[0]);
const library=resolve(root,process.env.WW_DOM||"build/dev/linkedom.mjs");
const skip=existsSync(library)?false:"run make test-ui to fetch the pinned DOM fixture";

test("only the packaged script is authorized offline",()=>{
  const hash=createHash("sha256").update(script).digest("base64");
  assert.ok(html.includes("script-src 'sha256-"+hash+"'"));
  assert.equal(html.includes("connect-src"),false);
  assert.equal(payload.key,null);
  assert.equal(html.match(/<script\b/g).length,2);
  assert.ok(!html.includes('src="http'));
  assert.equal(payload.designs.length,4);
  assert.equal(payload.designs.flatMap(d=>d.profiles).length,6);
});
test("plot geometry and labels across every demo, lane mode, pair and cycle",()=>{
  for(const {profiles} of payload.designs)for(const {report:r} of profiles) {
    assert.equal(r.proof,"rattle");
    for(const width of [320,390,768,1180])for(const split of [true,false])
      for(const index of r.traces.pairs.length?r.traces.pairs.keys():[0])
        for(let cycle=0;cycle<=r.history+r.delay;cycle++){
          const p=plot.render(r,{width,index,cycle,split});
          assert.ok(p.width>=width&&p.height>=100&&p.dx>=16);
          assert.ok(!/undefined|NaN|Infinity/.test(p.svg));
          assert.ok(p.svg.includes("sample "+cycle+'"'));
          assert.equal(p.rows.at(-1).a[r.history],"1");
          assert.equal(p.rows.at(-1).b[r.history],"0");
          if(r.traces.pairs.length){
            for(const row of p.rows.filter(x=>x.kind==="observed"))assert.deepEqual(row.a,row.b);
          }
        }
  }
  assert.equal(plot.hex("0".repeat(60)+"1111"),"000000000000000F");
  assert.equal(plot.hex("x"),"–");
  const r=structuredClone(payload.designs[0].profiles[0].report);
  r.event='<img src="http://example.invalid" onerror="bad()">';
  assert.ok(!plot.render(r,{}).svg.includes("<img"));
});

async function load(live=false,hash='',input=payload) {
  assert.equal(createHash("sha256").update(readFileSync(library)).digest("hex"),
    "0f4d0c736eac11c98c1d7b7a041a0c36c8d5aa706dfeae64d84747d8b333f3d3");
  const {parseHTML}=await import(pathToFileURL(library));
  const {document,window}=parseHTML(html);
  const el=q=>{const x=document.querySelector(q);assert.ok(x,"Expected "+q);return x};
  // Fill in the small, browser-provided APIs missing from the DOM fixture.
  const sel=Object.getPrototypeOf(el("#projects"));
  if(!Object.getOwnPropertyDescriptor(sel,"value").set) {
    Object.defineProperty(sel,"value",{
      get(){return this.querySelector("option[selected]")?.value??this.querySelector("option")?.value??"";},
      set(v){for(const opt of this.querySelectorAll("option"))opt.toggleAttribute("selected",opt.value===String(v));},
      configurable:true,
    });
  }
  const dialog=el("#dialog");
  dialog.showModal=()=>{dialog.open=true;};
  dialog.close=()=>{dialog.open=false;};
  const saved=[],posts=[];
  const context=vm.createContext({
    document,window:{scrollTo(){},location:{hash}},Blob,Uint8Array,atob,
    URL:{createObjectURL(blob){saved.push(blob);return "blob:test";},revokeObjectURL(){}},
    setTimeout(){return 1;},clearTimeout(){},console,
    async fetch(path,options){
      assert.ok(live);
      assert.equal(options.headers["X-WireWitness"],"fixture");
      const message=JSON.parse(options.body);
      posts.push({path,message});
      return {ok:true,json:async()=>path==="/inspect"?{nets:payload.designs[0].nets}:payload.designs[0]};
    }
  });
  if(live||input!==payload)el("#experiment").textContent=JSON.stringify(live?{...input,key:"fixture",native:true}:input);
  vm.runInContext(script,context);
  const click=q=>el(q).click();
  const change=(q,value)=>{
    const t=el(q);
    if(value!==undefined)t.value=value;
    t.dispatchEvent(new window.Event("change",{bubbles:true}));
  };
  const key=value=>{
    const e=new window.Event("keydown",{bubbles:true,cancelable:true});
    e.key=value;el("#plot").dispatchEvent(e);
  };
  return {el,click,key,saved,posts,change,document,dialog,window};
}
test("hardware counts distinguish shift, encoded and mapped registers",{skip},async()=>{
  const sample=structuredClone(payload);
  const r=sample.designs[0].profiles[1].report;
  r.memory={data_bits:3,data_states:7};
  r.eda={state_relation:"all_binary_transitions",window_equivalence:true};
  r.mapping={ff:6,lut4:21,carry:0};
  const {el,click}=await load(false,"",sample);
  click('[data-profile="1"]');
  click('[data-page="rtl"]');
  const info=el("#screen").textContent.replace(/\s+/g," ");
  assert.match(info,/Encoded monitor.*Data states7.*Data bits3/);
  const fill=Math.ceil(Math.log2(1+r.history+r.delay));
  assert.ok(info.includes("Declared registers"+(4+fill)));
  assert.ok(info.includes("Shift reference")&&info.includes("History flip-flops"+r.metrics.history_ff));
  assert.ok(info.includes("Flip-flops6"));
  click('[data-page="proof"]');
  assert.match(el("#screen").textContent.replace(/\s+/g," "),/State update and resetPassed/);
});
test("offline workflow from collision to repair, hardware and evidence",{skip},async()=>{
  const {el,click,key,change,saved,dialog,document}=await load();
  assert.match(el("#heading").textContent,/Hidden/);
  assert.equal(el("#cycle").textContent,"Cycle 9");
  key("ArrowLeft");assert.equal(el("#cycle").textContent,"Cycle 8");
  key("t");assert.equal(el("#cycle").textContent,"Cycle 9");
  key("s");assert.equal(el('[data-act="split"]').getAttribute("aria-pressed"),"true");
  key("]");assert.match(el(".timing").textContent,/Pair 2 of 2/);
  key("[");assert.match(el(".timing").textContent,/Pair 1 of 2/);
  change("#filter","different");assert.ok(!el("#plot").textContent.includes("Current probes"));
  change("#filter","all");assert.match(el("#plot").textContent,/Current probes/);
  click('[data-page="plan"]');assert.match(el(".matrix").textContent,/Occupancy/);
  let probe=el('[data-probe="0"]');probe.checked=false;change('[data-probe="0"]');
  assert.match(el(".plan").textContent,/still indistinguishable/);
  click('[data-act="restore"]');assert.match(el(".plan").textContent,/Minimum cost/);
  click('[data-pair="1"]');assert.match(el(".timing").textContent,/Pair 2 of 2/);
  click('[data-profile="1"]');assert.match(el("#heading").textContent,/Observable/);
  click('[data-page="rtl"]');assert.match(el(".source").textContent,/past_/);
  click('[data-page="proof"]');assert.match(el("#screen").textContent,/Accepted/);
  click("#download");assert.equal(dialog.open,true);
  for(const what of ["bundle","waves","monitor","image","json","project"])click('[data-save="'+what+'"]');
  assert.equal(saved.length,6);
  assert.equal(Buffer.from(await saved[0].arrayBuffer()).subarray(0,2).toString(),"PK");
  assert.match(await saved[1].text(),/\$enddefinitions/);
  assert.match(await saved[2].text(),/module ww_monitor/);
  assert.ok((await saved[3].text()).startsWith("<svg"));
  assert.equal(JSON.parse(await saved[4].text()).cost,0);
  const portable=JSON.parse(await saved[5].text());
  assert.equal(portable.config.delay,1);assert.ok(portable.sources["mailbox.sv"]);
  click('[data-act="dismiss"]');assert.equal(dialog.open,false);
  change("#projects","2");click('[data-page="trace"]');
  assert.match(el("#heading").textContent,/every candidate/);
  click('[data-page="rtl"]');assert.match(el("#screen").textContent,/Unresolved collision/);
  click("#download");assert.equal(document.querySelector('[data-save="monitor"]'),null);
});
test("local editor imports and exports source as text, retains edits and renders settings",{skip},async()=>{
  const {el,click,saved,window,document}=await load();
  click("#edit");assert.match(el("#source").value,/module mailbox/);
  assert.ok(document.querySelectorAll(".netRow").length>2);
  el("#netQuery").value="take";el("#netQuery").oninput();
  click('[data-net="take"][data-role="observe"]');assert.match(el("#edObserved").value,/take/);
  el("#candidates").value="[";click('[data-act="saveDesign"]');
  assert.equal(el("#editorStatus").className,"error");
  click('[data-act="newDesign"]');
  const source="module local_test(input clk,input fault); // </textarea><img id='attack'>\nendmodule\n";
  await el("#upload").onchange({target:{files:[{name:"local_test.sv",text:async()=>source}]}});
  assert.equal(el("#edTop").value,"local_test");assert.equal(el("#source").value,source);
  assert.equal(document.querySelector("#attack"),null);
  el("#edEvent").value="fault";
  el("#edEvent").dispatchEvent(new window.Event("input",{bubbles:true}));
  click('[data-page="trace"]');click('[data-page="project"]');
  assert.equal(el("#edEvent").value,"fault");
  click('[data-act="saveDesign"]');const project=JSON.parse(await saved.at(-1).text());
  assert.equal(project.format,"wirewitness.project/1");
  assert.equal(project.sources["local_test.sv"],source);
});
test("studio requests match the local protocol and only change views on compile",{skip},async()=>{
  const {el,click,posts}=await load(true);
  click("#edit");
  el("#checked").checked=true;
  click('[data-act="inspect"]');await new Promise(setImmediate);
  assert.equal(posts[0].path,"/inspect");assert.match(el("#editorStatus").textContent,/retained/);
  click('[data-act="compile"]');await new Promise(setImmediate);
  assert.equal(posts[1].path,"/compile");assert.equal(posts[1].message.checked,true);
  assert.ok(posts[1].message.sources["mailbox.sv"]);
  assert.match(el("#heading").textContent,/Hidden/);
});

test("capture explains the extra edge using the same VCD and exposes replayable downloads",{skip},async()=>{
  const {el,click,saved}=await load();
  click('[data-page="capture"]');
  assert.match(el("#heading").textContent,/Both outcomes/);
  assert.ok(el("#screen").textContent.includes("20"));
  click('[data-act="capInput"]');
  click('[data-profile="1"]');
  assert.match(el("#heading").textContent,/Failure confirmed/);
  assert.match(el(".matrix").textContent,/put/);
  click('[data-act="cycle-10"]');assert.equal(el("#cycle").textContent,"Cycle 10");
  click("#download");
  click('#dialog [data-act="capInput"]');
  click('#dialog [data-act="capZip"]');
  assert.equal(await saved[0].text(),await saved[1].text());
  assert.equal(Buffer.from(await saved[2].arrayBuffer()).subarray(0,2).toString(),"PK");
});

test("same-run reads follow the recorded router and keep what-if paths separate",{skip},async()=>{
  const {el,click,change,document,saved}=await load();
  change("#projects","3");
  click('[data-page="capture"]');
  assert.match(el("#heading").textContent,/missing readings/);
  assert.equal(el(".readTotals .metric").textContent,"3");
  assert.equal(document.querySelectorAll(".lane.possible").length,4);
  assert.match(el(".readNext").textContent,/lane\[0\]/);
  assert.match(el(".readNext").textContent,/Before the rising edge at VCD time 15000/);
  click('[data-act="readRecorded"]');
  assert.equal(document.querySelectorAll(".lane.possible").length,2);
  click('[data-act="readRecorded"]');
  assert.equal(document.querySelectorAll(".lane.possible").length,1);
  assert.match(el(".readNext").textContent,/full\[2\]/);
  click('[data-act="readRecorded"]');
  assert.match(el("#readPlan").textContent,/Failure confirmed/);
  assert.match(el(".readConclusion").textContent,/lost = 1/);
  click('[data-act="readBack"]');
  click('[data-act="read0"]');
  assert.match(el("#readPlan").textContent,/What-if path/);
  assert.match(el(".readConclusion").textContent,/lost = 0/);
  click('[data-act="readReset"]');
  assert.match(el("#readPlan").textContent,/Recorded VCD/);
  assert.match(el(".readProof pre").textContent,/\.\/ww resolve.*--read 'full\[2\]@1=1'.*--replay policy/);
  click('[data-act="readSave"]');
  assert.equal(Buffer.from(await saved[0].arrayBuffer()).subarray(0,2).toString(),"PK");
  click('[data-page="rtl"]');click('[data-save="attachment"]');
  assert.match(await saved[1].text(),/module ww_attached/);
  change("#projects","0");
  click('[data-page="capture"]');
  assert.equal(document.querySelector("#readPlan"),null);
  click('.jumpDelay');assert.match(el("#heading").textContent,/Failure confirmed/);
});

test("public example permalinks choose a precomputed capture, ignoring unknown names",{skip},async()=>{
  const router=await load(false,"#router/capture");
  assert.match(router.el("#readPlan").textContent,/Which bit/);
  const late=await load(false,"#mailbox/capture/1");
  assert.match(late.el("#heading").textContent,/Failure confirmed/);
  const unknown=await load(false,"#external/capture");
  assert.match(unknown.el("#heading").textContent,/Hidden/);
});

test("the evidence panel keeps effective CLI flags and never replays an unchecked trial",{skip},async()=>{
  const input=structuredClone(payload);
  const item=input.designs[0];
  item.sources=null;
  const r=item.profiles[1].report;
  item.profiles=[item.profiles[1]];
  item.config.delay=1;
  item.config.event="put && full && !take";
  const show=async()=>{
    const ui=await load(false,"",input);
    ui.click('[data-page="proof"]');
    return ui.el("#proof-command").textContent;
  };
  const flags=" --delay 1 --history 9 --budget 2 --event='put && full && !take' --full-model";
  assert.equal(await show(),"./ww verify project.json path/to/bundle"+flags);
  r.proof="unchecked";
  assert.equal(await show(),"./ww build project.json -o checked-result"+flags);
  r.memory={counter:{limit:4}};
  assert.ok((await show()).endsWith(" --counter"));
  delete item.config.history;
  delete item.config.delay;
  delete item.config.budget;
  r.delay=0;
  delete r.memory;
  item.config.event="ready == 1'b1";
  const command=await show();
  assert.doesNotMatch(command,/--history|--delay|--budget|--explore|verify/);
  assert.ok(command.includes("--event='ready == 1'\\''b1'"));
});

test("a portable project carries the same delay as the active replay",{skip},async()=>{
  const {el,click,saved}=await load();
  click('[data-profile="1"]');
  click('[data-page="proof"]');
  click('#screen [data-save="project"]');
  const current=JSON.parse(await saved[0].text());
  assert.equal(current.config.delay,1);
  assert.equal(el("#proof-command").textContent,"./ww verify design.wwproj path/to/bundle --full-model");
});
