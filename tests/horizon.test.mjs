import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync,existsSync} from "node:fs";
import {fileURLToPath,pathToFileURL} from "node:url";
import {resolve} from "node:path";
import {createHash} from "node:crypto";
import vm from "node:vm";

const root=fileURLToPath(new URL("../",import.meta.url));
const html=readFileSync(resolve(root,process.env.WW_HORIZON_HTML||"docs/horizon.html"),"utf8");
const js=html.split("<script>")[1].split("</script>")[0];
const cases=JSON.parse(html.split('id="experiment">')[1].split("</script>")[0]).cases;
const library=resolve(root,process.env.WW_DOM||"build/dev/linkedom.mjs");
const skip=existsSync(library)?false:"make test-ui installs the approved DOM fixture";
const digest=d=>createHash("sha256").update(d).digest("hex");

async function view(examples=cases,hash=""){
  assert.equal(digest(readFileSync(library)),"0f4d0c736eac11c98c1d7b7a041a0c36c8d5aa706dfeae64d84747d8b333f3d3");
  const {parseHTML}=await import(pathToFileURL(library));
  const {document}=parseHTML(html);
  const el=q=>{const x=document.querySelector(q);assert.ok(x,"Expected "+q);return x};
  const click=q=>el(q).click();
  const saved=[];
  const context=vm.createContext({
    document,Blob,Uint8Array,atob,console,location:{hash},
    URL:{createObjectURL(blob){saved.push(blob);return "blob:test";},revokeObjectURL(){}},
    setTimeout(){return 1}
  });
  el("#experiment").textContent=JSON.stringify({cases:examples});
  new vm.Script(js,{filename:"horizon.js"}).runInContext(context);
  function choose(i){
    const s=el("#cases");
    for(const opt of s.querySelectorAll("option")) opt.toggleAttribute("selected",opt.value===String(i));
    s.onchange();
  }
  return {el,click,choose,saved,document};
}

test("offline delay explorer embeds checked transcripts and exact downloads",()=>{
  assert.equal(cases.length,11);
  assert.equal(new Set(cases.map(c=>c.report.binding.project)).size,7);
  assert.ok(html.includes("script-src 'sha256-"+createHash("sha256").update(js).digest("base64")+"'"));
  assert.equal(html.match(/<script\b/g).length,2);
  assert.ok(!html.includes("connect-src"));
  for (const c of cases) {
    assert.equal(c.report.proof,"rattle");
    assert.ok(c.downloads["evidence.zip"]);
    for (const asset of Object.values(c.downloads)) {
      const bytes=Buffer.from(asset.data,"base64");
      assert.equal(bytes.length,asset.bytes);
      assert.equal(digest(bytes),asset.sha256);
    }
  }
});

test("encoded hardware counts are reported separately from direct history",{skip},async()=>{
  const c=structuredClone(cases.find(c=>c.report.monitor?.kind==="window"));
  Object.assign(c.report.monitor,{data_bits:2,data_states:3,history_bits:9,state_bits:7});
  const {el}=await view([c]);
  assert.match(el("#hardware").textContent,/2 data bits for 3 distinguishable states.*history uses 9.*declares 7 bits/);
});
test("legal encoding shows both bounds without upgrading a feasible state count",{skip},async()=>{
  const c=structuredClone(cases.find(c=>c.report.monitor?.kind==="window"));
  Object.assign(c.report.monitor,{data_bits:3,data_states:7,history_bits:11,state_bits:7,
    legal_data:{data_states_lower:6,all_menu:false},total_detector:{data_bits:4}});
  const {el}=await view([c]);
  assert.match(el("#hardware").textContent,/7 states in 3 data bits.*6 states are necessary with the implemented pins.*4 data bits/);
  assert.doesNotMatch(el("#hardware").textContent,/7 distinguishable/);
});
test("the same dispatch history explains all four prices",{skip},async()=>{
  const {click,el,document}=await view();
  assert.equal(el("#price").textContent,"8");
  assert.match(el("#explain").textContent,/ready first separates A and B at sample 0/);
  assert.equal(document.querySelectorAll("#waves .trace").length,7);
  assert.equal(document.querySelectorAll("#bands .band").length,4);
  click("#more");
  assert.equal(el("#price").textContent,"5");
  assert.match(el(".trace.used .label").textContent,/sent/);
  el('[data-jump="3"]').onclick();
  assert.equal(el("#price").textContent,"2");
  assert.match(el("#explain").textContent,/toggle first.*sample 2/);
  click(".band:last-child");
  assert.equal(el("#price").textContent,"0");
  assert.equal(el("#deadline").value,"4");
  assert.ok(el("#more").disabled);
  assert.match(el("#explain").textContent,/status first.*sample 4/);
  assert.match(el("#witnessNote").textContent,/additional legal sample/);
  assert.equal(document.querySelectorAll(".trace.used").length,0);
  click("#less");
  assert.equal(el("#price").textContent,"2");
});

test("changing designs resets the requested delay and identifies a repeating obstruction",{skip},async()=>{
  const {el,choose,click}=await view();
  choose(1);
  assert.equal(el("#price").textContent,"4");
  click("#more");
  assert.equal(el("#price").textContent,"2");
  assert.match(el("#purchase").textContent,/s_axis_tready/);
  assert.match(el("#explain").textContent,/sample 3/);
  choose(2);
  assert.equal(el("#deadline").value,"0");
  assert.equal(el("#price").textContent,"Hidden");
  assert.match(el("#explain").textContent,/can repeat/);
  assert.equal(el("#hardware").hidden,true);
  choose(3);
  assert.equal(el("#price").textContent,"1");
  assert.match(el("#explain").textContent,/Only earlier readings distinguish this pair/);
  assert.match(el("#hardware").textContent,/Impossible readings/);
  click("#prev");
  assert.ok(el("#prev").disabled);
});

test("downloading a bundle returns the exact checked bytes",{skip},async()=>{
  const {click,saved}=await view();
  click('[data-file="evidence.zip"]');
  assert.equal(saved.length,1);
  assert.equal(digest(Buffer.from(await saved[0].arrayBuffer())),cases[0].downloads["evidence.zip"].sha256);
});

test("a directly observable design can omit counterexamples and downloads",{skip},async()=>{
  const c=structuredClone(cases[0]);
  c.report.witnesses=[];
  c.report.bands=[{...c.report.bands.at(-1),start:0}];
  c.downloads={};
  c.report.event="<b>do not execute</b>";
  const {el}=await view([c]);
  assert.ok(el("#compare").hidden);
  assert.equal(el("#event").textContent,c.report.event);
  assert.equal(el("#event").children.length,0);
  assert.equal(el("#price").textContent,"0");
});

test("a later paid reading can split histories before a repeatable tail",{skip},async()=>{
  const c=structuredClone(cases[2]);
  c.report.control.signals=["status"];
  c.free="0";
  c.groups=["1"];
  c.words=["00","10","01"];
  c.report.actions=[{name:"status",cost:2}];
  c.report.witnesses=[{target:0,loop:2,paths:[{moves:[1,2,0]},{moves:[0,0,0]}]}];
  c.report.bands=[
    {start:0,end:0,cost:null,selected:null,proof_pairs:[0]},
    {start:1,end:null,cost:2,selected:[0],proof_pairs:[0],rank_rows:4},
  ];
  const {el,click}=await view([c]);
  assert.match(el("#explain").textContent,/agrees through sample 0/);
  assert.match(el("#explain").textContent,/status at sample 1/);
  assert.doesNotMatch(el("#explain").textContent,/stays identical/);
  click("#more");
  assert.match(el("#explain").textContent,/status first separates.*sample 1/);
});

test("the last legal deadline is selectable even if the price stopped changing",{skip},async()=>{
  const c=structuredClone(cases[0]);
  c.report.last_possible_sample=6;
  c.report.bands.at(-1).end=6;
  const {el,click}=await view([c]);
  assert.equal(Number(el("#deadline").max),6);
  for (let i=0;i<6;i++) click("#more");
  assert.match(el("#wait").textContent,/6 clocks/);
  assert.ok(el("#more").disabled);
  assert.match(el("#bounds").textContent,/beyond 6/);
});

test("three evidence-backed filter contracts preserve the selected delay",{skip},async()=>{
  const {choose,el,click,document}=await view();
  choose(4);
  assert.equal(document.querySelectorAll("#modes button").length,3);
  assert.equal(el("#price").textContent,"6");
  assert.match(el("#history").textContent,/3 earlier readings/);
  assert.doesNotMatch(el("#explain").textContent,/Only earlier readings/);
  click("#showShort");
  assert.equal(el("#scopeHeading").textContent,"One fewer reading");
  assert.equal(el(".legend .a").textContent,"A · event");
  assert.match(el("#explain").textContent,/2 earlier readings.*all offered probes agree/);
  assert.equal(el("#entries").hidden,false);
  assert.match(el("#entries div").textContent,/A · S\d+/);
  click("#modes button:nth-child(2)");
  assert.equal(el("#price").textContent,"4");
  assert.ok(el("#history").hidden);
  assert.ok(el("#showShort").hidden);
  click("#modes button:last-child");
  assert.equal(el("#price").textContent,"Hidden");
  assert.match(el("#history").textContent,/0 earlier/);
  click("#more");
  assert.equal(el("#price").textContent,"2");
  click("#modes button:first-child");
  assert.equal(el("#deadline").value,"1");
  assert.match(el("#history").textContent,/0 earlier/);
  assert.equal(el("#price").textContent,"2");
  assert.match(el("#sampling").textContent,/reset cancels/);
  assert.match(el("#hardware").textContent,/First valid sample 3/);
  choose(0);
  assert.ok(el("#timing").hidden);
});

test("fixed observation can cost more than continuous tracking",{skip},async()=>{
  const {choose,click,el}=await view();
  for(const [design, tracking, fixed] of [[1,"4","6"],[3,"1","3"]]){
    choose(design);
    assert.equal(el("#price").textContent,tracking);
    click("#modes button:last-child");
    assert.equal(el("#price").textContent,fixed);
    assert.match(el("#history").textContent,/0 earlier/);
  }
});

test("lookback and delay are independent on a single internal pipeline pin",{skip},async()=>{
  const {el,click,choose}=await view();
  choose(5);
  assert.equal(el("#price").textContent,"Hidden");
  assert.match(el("#witnessNote").textContent,/Repeat the first 1 clock/);
  click("#more");
  assert.equal(el("#price").textContent,"0");
  assert.match(el("#history").textContent,/1 earlier reading$/);
  assert.match(el("#explain").textContent,/0 earlier readings/);
  assert.match(el("#hardware").textContent,/First valid sample 2/);
});

test("on terminal designs prices may rise, then all pins may fail",{skip},async()=>{
  const c=structuredClone(cases[0]);
  c.report.lookback="finite";
  c.report.last_possible_sample=2;
  c.report.last_eligible_delay=2;
  c.report.bands=[
    {...c.report.bands[3],start:0,end:0,minimum_history:1},
    {...c.report.bands[0],start:1,end:1,minimum_history:0},
    {start:2,end:2,cost:null,selected:null,proof_pairs:[0]},
  ];
  const {el,click}=await view([c]);
  assert.match(el("#consequence").textContent,/rises to 8/);
  click("#more");
  assert.match(el("#consequence").textContent,/event is hidden/);
  click("#more");
  assert.doesNotMatch(el("#consequence").textContent,/null/);
  assert.ok(el("#more").disabled);
  c.report.lookback=1;
  c.report.last_eligible_delay=1;
  c.report.bands.pop();
  const fixed=await view([c]);
  assert.equal(Number(fixed.el("#deadline").max),1);
  assert.match(fixed.el("#bounds").textContent,/beyond 1/);
});

test("symbolic data bits are labeled as examples and do not crowd the useful signals",{skip},async()=>{
  const c=structuredClone(cases[0]);
  c.report.control.independent_inputs=[{tap:c.report.control.signals.length,name:"data"}];
  c.report.control.signals.push("data");
  c.words=c.words.map(w=>w+"0");
  c.free+="1";
  c.groups=c.groups.map(w=>w+"0");
  const {el,document}=await view([c]);
  assert.equal(el("#payload").hidden,false);
  assert.equal(document.querySelectorAll("#waves .trace").length,7);
  assert.match(el("#representation").textContent,/waveforms use zero/);
  el("#expand").checked=true;
  el("#expand").onchange();
  assert.equal(document.querySelectorAll("#waves .trace").length,8);
  assert.ok(el("#waves").textContent.includes("datarepresentative"));
});

test("pulse reports preserve decimal counts beyond the safe integer range",{skip},async()=>{
  const c=structuredClone(cases[0]);
  const m=c.report.monitor={kind:"pulse",pins:[{net:"a"}],delay:128,previous_samples:0,
    block_lengths:[1,1,...Array(42).fill(3)],block_limit:3,pulse_distance:3,
    minimum_states:"2329656394758689636371",minimum_bits:71,data_bits:86,state_bits:95};
  const hardware=async()=>(await view([c])).el("#hardware").textContent;
  const text=await hardware();
  assert.match(text,/2329656394758689636371 states \(71 data bits\)/);
  assert.match(text,/Reportable events are at least 3 clocks apart/);
  assert.match(text,/86 data bits in 44 blocks/);
  assert.match(text,/15 bits above the global minimum/);
  assert.match(text,/First valid sample 128/);
  assert.doesNotMatch(text,/undefined|null|NaN|Impossible readings/);
  Object.assign(m,{delay:4,minimum_states:"6",minimum_bits:3,data_bits:3,state_bits:7,block_lengths:[1,3]});
  assert.match(await hardware(),/reaches the global minimum/);
});

test("RAM reports distinguish logical storage from block and register counts",{skip},async()=>{
  const c=structuredClone(cases[0]);
  c.report.monitor={kind:"ram",pins:[{net:"ready"}],delay:128,previous_samples:0,
    ram_bits:128,register_bits:11,state_bits:139};
  c.report.mapping={lut4:21,ff:10,ram:1};
  const {el}=await view([c]);
  const text=el("#hardware").textContent;
  assert.match(text,/128 × 1 synchronous RAM and 11 register bits/);
  assert.match(text,/10 FF with 1 RAM block/);
  assert.match(text,/First valid sample 128/);
  assert.doesNotMatch(text,/undefined|null|NaN|Impossible readings|minimum/);
});

function setWord(control,value){
  for (const opt of control.querySelectorAll("option"))
    opt.toggleAttribute("selected",opt.value===String(value));
  control.onchange();
}

test("SERV drilldown answers every next reading and returns to the other designs",{skip},async()=>{
  const {el,document,click,choose}=await view(cases,"#handoff");
  assert.equal(el("#handoff").hidden,false);
  assert.equal(el("#deadline").value,"64");
  assert.equal(el("#horizon-command").textContent,"./ww horizon inputs/project.json --replay evidence --timeout 480");
  assert.equal(el("#price").textContent,"1");
  assert.match(el("#code-count").textContent,/000, 001, 100 each require a different code/);
  assert.match(el("#hardware").textContent,/2 coded bits or 3 raw bits/);
  assert.match(el("#pin-order").textContent,/o_wb_ibus_cyc · o_wb_ibus_adr\[2\] · i_ibus_adr\[2\]/);
  assert.match(el("#resolution").textContent,/With 000 next, A gives 0 and B gives 1/);
  click("#conflict");
  assert.equal(el("#word-b").value,"4");
  assert.match(el("#resolution").textContent,/With 001 next, A gives 1 and B gives 0/);
  click("#conflict");
  assert.equal(el("#word-a").value,"1");
  assert.equal(el("#word-b").value,"4");
  const phase=x=>(x^(x>>1))&1;
  for(let x=0;x<8;x++){
    setWord(el("#word-a"),x);
    const code=x&4?2:phase(x);
    assert.equal(el("#reply-a th").textContent,"A · "+code.toString(2).padStart(2,"0"));
    const next=[...document.querySelectorAll("#contexts button")];
    assert.equal(next.length,8);
    for(let y=0;y<8;y++){
      next[y].click();
      assert.equal(next[y].getAttribute("aria-pressed"),"true");
      assert.equal(document.querySelectorAll('#contexts [aria-pressed="true"]').length,1);
      assert.equal(el("#reply-a td.pick").textContent,String(x&4?0:phase(x)^phase(y)));
    }
  }
  setWord(el("#word-a"),0);
  setWord(el("#word-b"),3);
  assert.match(el("#resolution").textContent,/No shared next reading separates this pair/);
  choose(0);
  assert.equal(el("#handoff").hidden,true);
  assert.equal(el("#code-open").hidden,true);
  choose(6);
  assert.equal(el("#word-b").value,"1");
});

test("missing contexts are never displayed as negative answers",{skip},async()=>{
  const c=structuredClone(cases.find(c=>c.handoff));
  c.handoff.rows=c.handoff.rows.filter(([x,y])=>x!==0||y!==0);
  c.report.monitor.pending_code.clique=[0]; // Native exclusion need not rely on a large clique.
  const {el}=await view([c]);
  assert.match(el("#code-count").textContent,/complete conflict graph/);
  el("#contexts button").click();
  assert.equal(el("#reply-a td.pick").textContent,"–");
  assert.equal(el("#no-context").hidden,false);
  assert.match(el("#resolution").textContent,/Only B can be followed by that word/);
  assert.equal(el("#conflict").hidden,true);
});
