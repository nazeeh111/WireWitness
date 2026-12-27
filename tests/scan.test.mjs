import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync,existsSync} from "node:fs";
import {fileURLToPath,pathToFileURL} from "node:url";
import {resolve} from "node:path";
import {createHash} from "node:crypto";
import vm from "node:vm";

const root=fileURLToPath(new URL("../",import.meta.url));
const html=readFileSync(resolve(root,process.env.WW_SCAN_HTML||"docs/scan.html"),"utf8");
const js=html.split("<script>")[1].split("</script>")[0];
const lab=JSON.parse(html.split('id="experiment">')[1].split("</script>")[0]);
const cases=lab.cases.slice(0,4);
const library=resolve(root,process.env.WW_DOM||"build/dev/linkedom.mjs");
const skip=existsSync(library)?false:"make test-ui installs the approved DOM fixture";
const digest=d=>createHash("sha256").update(d).digest("hex");

async function view(examples=cases,opts={}){
  assert.equal(digest(readFileSync(library)),"0f4d0c736eac11c98c1d7b7a041a0c36c8d5aa706dfeae64d84747d8b333f3d3");
  const {parseHTML}=await import(pathToFileURL(library));
  const {document}=parseHTML(html);
  const el=q=>{const x=document.querySelector(q);assert.ok(x,"Expected "+q);return x};
  const click=q=>el(q).click();
  const saved=[],events={};
  const context=vm.createContext({
    document,Blob,Uint8Array,atob,console,location:{hash:opts.hash},innerWidth:opts.width,
    URL:{createObjectURL(blob){saved.push(blob);return "blob:test";},revokeObjectURL(){}},
    addEventListener(key,fn){events[key]=fn},
    setTimeout(){return 1}
  });
  el("#experiment").textContent=JSON.stringify({cases:examples,downloads:opts.downloads});
  new vm.Script(js,{filename:"scan.js"}).runInContext(context);
  function choose(i){
    const s=el("#cases");
    for(const opt of s.querySelectorAll("option")) opt.toggleAttribute("selected",opt.value===String(i));
    s.onchange();
  }
  function at(i){const t=el("#target");t.value=String(i);t.onchange({target:t});}
  function through(i){const s=el("#through");s.value=String(i);s.oninput();}
  function resize(width){context.innerWidth=width;events.resize()}
  return {el,click,choose,at,through,document,saved,resize};
}

test("scan contains six checked VCDs and matching inline content",()=>{
  assert.ok(html.includes("script-src 'sha256-"+createHash("sha256").update(js).digest("base64")+"'"));
  assert.ok(!html.includes("connect-src"));
  assert.equal(html.match(/<script\b/g).length,2);
  assert.equal(lab.cases.length,6);
  for(const c of lab.cases) {
    assert.equal(c.report.proof,"rattle");
    for(const a of Object.values(c.downloads)) {
      const data=Buffer.from(a.data,"base64");
      assert.equal(data.length,a.bytes);
      assert.equal(digest(data),a.sha);
    }
    assert.equal(c.downloads["capture.vcd"].sha,c.report.binding.capture);
    const csv=Buffer.from(c.downloads["timeline.csv"].data,"base64").toString().trim().split("\n").slice(1);
    assert.equal(csv.length,c.rows.length);
    for(const [i,row] of c.rows.entries()){
      const [sample,time,online,verdict,decision,delay,,,mask,value]=csv[i].split(",");
      assert.equal(Number(sample),i); assert.equal(time,row.time);
      assert.equal(online,row.online); assert.equal(verdict,row.verdict);
      assert.equal(decision===""?null:Number(decision),row.decided_at);
      assert.equal(delay===""?null:Number(delay),row.delay);
      const actual=c.signals.map((_,j)=>Number(mask)>>j&1 ? String(Number(value)>>j&1):"?").join("");
      assert.equal(row.word,actual);
    }
  }
});

test("omitted taps and unknown mapped samples both count as missing", {skip}, async()=>{
  const item=JSON.parse(JSON.stringify(cases[0]));
  item.report.known=8; item.report.unknown=0; item.report.mapped_channels=1;
  for(const row of item.rows)row.word=row.word[0]+"???";
  const {el}=await view([item]);
  assert.match(el("#facts").textContent,/Missing bits24/);
  assert.match(el("#details").textContent,/Unmapped tap samples24/);
  assert.match(el("#details").textContent,/Mapped X or Z bits0/);
});

test("a missing reset binding exposes the assumption beside the waveform", {skip}, async()=>{
  const item=structuredClone(cases[0]);
  item.report.anchor="reachable";
  item.report.settings.reset=null;
  item.report.reset_assumption={signal:"rst_n",inactive:1};
  const {el,choose}=await view([item,cases[0]]);
  assert.equal(el("#resetAssumption").hidden,false);
  assert.match(el("#resetAssumption").textContent,/inactive \(rst_n=1\).*--reset-net/);
  assert.match(el("#details").textContent,/Assumed inactive.*RTL assumptions/);
  choose(1);
  assert.equal(el("#resetAssumption").hidden,true);
  assert.match(el("#details").textContent,/rst · checked at retained edges/);
});

test("one observed AXI bit decides sample 2 four clocks later",{skip},async()=>{
  const {click,el,choose,through,document}=await view();
  const result=()=>el("#answer").textContent;
  assert.equal(result(),"Event detected");
  assert.equal(el("#target").value,"2");
  assert.equal(el("#through").value,"6");
  assert.match(el("#compare").textContent,/m_axis_tvalid @ 6/);
  assert.equal(el(".signal td.mark").textContent,"1");
  assert.equal(document.querySelectorAll("td.unknown").length,4);
  assert.equal(el(".latency span").textContent,"+4 clk");
  click("#jump");assert.equal(result(),"Still ambiguous");
  assert.equal(el("#through").value,"5");
  click("#jump");assert.equal(result(),"Event detected");
  click("#reading0");assert.equal(result(),"Event ruled out");
  assert.equal(el("#cases").value,"1");
  assert.equal(el(".signal td.mark").textContent,"0");
  click("#reading1");assert.equal(result(),"Still ambiguous");
  assert.equal(document.querySelectorAll("#reads button").length,5);
  assert.equal(el(".signal td.mark").textContent,"?");
  click("#reading2");assert.equal(result(),"Event detected");
  through(2);assert.equal(result(),"Still ambiguous");
  through(7);assert.equal(result(),"Event detected");
  choose(3);
  assert.equal(result(),"Capture conflict");
  assert.match(el("#reason").textContent,/Sample 6 is the first contradiction/);
  assert.equal(el(".seek").hidden,true);
  assert.equal(el("#alternatives").hidden,true);
  assert.equal(el("#histories").hidden,true);
  assert.equal(document.querySelectorAll(".outcomes:last-child .inconsistent").length,8);
});

test("each displayed history agrees with all observed bits and ends at its certified prefix",{skip},async()=>{
  const {click,el,choose,document}=await view();
  for(const [index,c] of cases.entries()) {
    const pair=c.pair;if(!pair) continue;
    choose(index);
    click("#histories");
    assert.equal(el("#answer").textContent,"Both histories fit");
    assert.equal(el(".seek").hidden,true);
    for(const name of ["clear","failure"]) {
      const waves=document.querySelectorAll("tr.paired."+name);
      assert.equal(waves.length,c.signals.length);
      for(const [k,wave] of waves.entries()) {
        const cells=wave.querySelectorAll("td");
        for(const [i,cell] of cells.entries()) {
          if(i>=pair.end) assert.equal(cell.textContent,"–");
          else {
            assert.equal(cell.textContent,pair[name][i][k]);
            if(c.rows[i].word[k]!=="?") assert.equal(cell.textContent,c.rows[i].word[k]);
          }
        }
      }
    }
    for(const [k,read] of c.report.focus.nearest.entries()) {
      click("#read"+k);
      assert.equal(el(".paired.failure td.mark").textContent,String(read.failure_if));
      assert.equal(el(".paired.clear td.mark").textContent,String(1-read.failure_if));
      assert.match(el("#compare").textContent,/decisive reading/);
    }
    click("#recorded");
    assert.equal(el("#target").value,"2");
  }
});

test("all targets, cutoffs, keyboard and evidence downloads",{skip},async()=>{
  const {click,el,choose,through,at,saved}=await view();
  const key=(q,k)=>el(q).onkeydown({key:k,preventDefault(){}});
  key("#t2","ArrowRight");assert.equal(el("#target").value,"3");
  key("#t3","Home");assert.equal(el("#target").value,"0");
  key("#t0","End");assert.equal(el("#target").value,"7");
  key("#t7","ArrowLeft");assert.equal(el("#target").value,"6");
  click("#returnFocus");assert.equal(el("#target").value,"2");
  click("#prev");click("#histories");click("#recorded");
  assert.equal(el("#target").value,"2");
  for(const [i,c] of cases.entries()) {
    choose(i);
    for(const row of c.rows) {
      at(row.sample);
      const values={ambiguous:"Still ambiguous",inconsistent:"Capture conflict",clear:"Event ruled out",failure:"Event detected"};
      for(let k=row.sample;k<c.rows.length;k++) {
        if(c.report.status==="compatible") through(k);
        const shown=row.decided_at==null || row.decided_at<=k ? row.verdict : row.online;
        assert.equal(el("#answer").textContent,values[shown]);
      }
    }
  }
  for(const name of ["timeline.csv","capture.vcd","evidence.zip"]) {
    click("#download-"+name.split(".")[0]);
    assert.equal(digest(Buffer.from(await saved.at(-1).arrayBuffer())),cases[3].downloads[name].sha);
  }
});

test("no invented comparison or markup, including a long capture with a single case",{skip},async()=>{
  const c=structuredClone(cases[0]);
  c.report.top="<strong>example</strong>";
  c.report.event="<img src=x onerror=1>";
  c.signals[0]="</code><img>";
  c.pair=null; c.downloads={};
  c.rows=Array.from({length:4096},(_,sample)=>({...c.rows[0],sample,decided_at:sample}));
  const {el,at,click,document}=await view([c]);
  assert.equal(el("#cases").hidden,true);
  assert.equal(el("#top").textContent,c.report.top);
  assert.equal(el("#event").textContent,c.report.event);
  assert.equal(document.querySelector("img"),null);
  assert.equal(document.querySelector(".switch"),null);
  assert.equal(el("#histories").hidden,true);
  assert.equal(el("#alternatives").hidden,true);
  at(4095);
  assert.equal(el("#target").value,"4095");
  assert.ok(el("#t4095"));
  assert.equal(el("#next").disabled,true);
  click("#pageBack");assert.equal(el("#pageNext").disabled,false);
  assert.equal(document.querySelectorAll(".ticks button").length,8);
  const other=structuredClone(cases);
  other[2].rows[0].word="1111";
  const unmatched=await view(other);
  assert.equal(unmatched.document.querySelector(".switch"),null);
});

test("The report bus stays separate from event verdicts and reveals a sticky conflict",{skip},async()=>{
  const testCase=structuredClone(cases[0]);
  for(const [i,row] of testCase.rows.entries()) row.flags=i===6?"1101":i===5?"1000":"11?0";
  testCase.report.flag_audit={
    status:"mismatch",bus:"capture.flags",plan:"b4",delay:4,first_due:6,
    first_mismatch:{sample:6,source:2,observed:"1101",expected:["1100"],reports:{start:5,needs_reset:false}}
  };
  const {el,choose,click}=await view([testCase,cases[0]]);
  assert.match(el("#flagAudit").textContent,/mismatch at sample 6/);
  assert.match(el("#flagAudit").textContent,/reports 5–6/);
  assert.match(el("#flagAudit").textContent,/1101.*1100/);
  assert.equal(el("#chart").querySelectorAll("tr.reported").length,4);
  assert.equal(el("#chart").querySelectorAll("td.conflict").length,1);
  click("#reportEdge");
  assert.equal(el("#target").value,"2");
  assert.ok(el("#t6"));
  click("#launchEdge");
  assert.equal(el("#target").value,"2");
  click("#histories");
  assert.equal(el("#chart").querySelectorAll("tr.reported").length,0);
  choose(1);
  assert.equal(el("#flagAudit").hidden,true);
  assert.equal(el("#chart").querySelectorAll("tr.reported").length,0);
});

test("The audit distinguishes an exact report from a possible completion",{skip},async()=>{
  const examples=["match","compatible","inconsistent_inputs","mismatch"].map((status,i)=>{
    const item=structuredClone(cases[0]);
    for(const row of item.rows)row.flags=i===0?"1100":"11??";
    item.report.flag_audit={
      status, bus:"top.flags",delay:2,first_due:2,exact:i===0?8:6,partial:i===0?0:2,
      first_mismatch:i===3?{sample:0,source:null,observed:"0001",expected:["0000"],
        reports:{start:0,needs_reset:true}}:null
    };
    return item;
  });
  const {el,choose}=await view(examples);
  assert.match(el("#flagAudit").textContent,/All 8 flag words match/);
  choose(1);
  assert.match(el("#flagAudit").textContent,/6 exact · 2 partial/);
  choose(2);
  assert.match(el("#flagAudit").textContent,/Check the taps first/);
  choose(3);
  assert.match(el("#flagAudit").textContent,/measured reset/);
  assert.equal(el("#flagAudit").querySelector("#launchEdge"),null);
});

test("A reset or pending conflict has no observed reporter row",{skip},async()=>{
  const item=structuredClone(lab.cases[4]);
  item.pair=null;
  Object.assign(item.report,{status:"inconsistent",first_conflict:0});
  Object.assign(item.report.flag_audit,{
    status:"inconsistent_inputs",input_conflict:0,
    single_flips:{status:"checked",count:2,examples:[
      {field:"probe",name:"early",source:null,report:null,sample:0,bit:1,before:1,after:0},
      {field:"probe",name:"late",source:776,report:null,sample:807,bit:2,before:0,after:1}
    ]}
  });
  const {el,click}=await view([item],{width:320});
  assert.match(el("#flagAudit").textContent,/full flag history/);
  assert.doesNotMatch(el("#compare").textContent,/null|undefined/);
  click("#flip0");
  assert.equal(el("#target").value,"0");
  assert.match(el("#arrivals").textContent,/Reset value.*before launch 0/);
  assert.ok(el("#t0"));
  click("#flip1");
  assert.equal(el("#target").value,"776");
  assert.match(el("#arrivals").textContent,/Due 903.*outside trace/);
  assert.ok(el("#t807"));
  assert.equal(el("#chart").querySelectorAll("td.inspected").length,1);
});

test("Resizing and tabbing follow the inspection point without changing the launch",{skip},async()=>{
  const {el,click,resize}=await view(lab.cases,{hash:"#flags",width:1280});
  function visible(time) {
    assert.equal(el("#target").value,"14");
    const stops=el("#chart").querySelectorAll('.ticks button[tabindex="0"]');
    assert.equal(stops.length,1);
    assert.equal(stops[0].textContent,String(time));
  }
  for(const [button,time] of [["flip0",45],["flip1",141],["reportEdge",141],["lane2",45]]) {
    click("#"+button);
    for(const width of [320,321,1280]) {
      resize(width);
      visible(time);
      if(button.startsWith("flip")) assert.equal(el("#chart").querySelectorAll("td.inspected").length,1);
    }
  }
  assert.match(el("#read0").textContent,/Installed lane 0/);
  assert.match(el("#read1").textContent,/Installed lane 2/);
  assert.match(el("#read2").textContent,/Installed lane 1/);
  assert.match(el("#read3").textContent,/stored_vector_q\[127\] @ 142.*Extra probe.*after report 141/);
  click("#read3");
  assert.match(el("#compare").textContent,/Extra probe.*after report 141/);
  for(const width of [1280,320,1280]) {
    resize(width);
    assert.equal(el("#target").value,"14");
    assert.ok(el(".paired.failure td.mark"));
    assert.equal(el(".paired.clear td.mark").textContent,"0");
  }
  click("#recorded");
  click("#pageNext");
  const first=el("#chart .ticks button").textContent;
  resize(320);
  visible(first);
  click("#reportEdge");
  el("#t141").onkeydown({key:"ArrowRight",preventDefault(){}});
  assert.equal(el("#target").value,"142");
  resize(1280);
  assert.equal(el("#t142").getAttribute("tabindex"),"0");
});

test("Follow a lost launch to its altered deadline in the real OpenTitan capture",{skip},async()=>{
  const bundle=lab.downloads["flag-lab.zip"];
  const data=Buffer.from(bundle.data,"base64");
  assert.equal(data.length,bundle.bytes);
  assert.equal(digest(data),bundle.sha256);
  const [original,changed]=lab.cases.slice(4);
  assert.equal(original.report.flag_audit.exact,900);
  assert.deepEqual(original.lanes.map(l=>l.age),[0,127,31]);
  assert.deepEqual(changed.pair,original.pair);
  const delta=original.rows.flatMap((row,i)=>row.flags===changed.rows[i].flags?[]:[i]);
  assert.deepEqual(delta,[141]);
  assert.deepEqual(original.rows.map(x=>x.word),changed.rows.map(x=>x.word));
  for(const width of [320,1280]) {
    const {el,click,choose,at,through,saved}=await view(lab.cases,{hash:"#flags",width,downloads:lab.downloads});
    assert.equal(el("#target").value,"14");
    assert.match(el("#flagAudit").textContent,/1101.*1001/);
    assert.match(el("#compare").textContent,/3 one-bit explanations/);
    assert.match(el("#lane0").textContent,/Missing · raw 1/);
    assert.match(el("#lane2").textContent,/Missing · raw \?/);
    assert.match(el("#arrivals .laneNote").textContent,/lane 0.*at 14.*Alarm 1 at 141.*says 0/);
    through(45);
    assert.equal(el("#arrivals").querySelector(".laneNote"),null);
    assert.match(el("#lane1").textContent,/After cutoff/);
    assert.equal(el("#compare").querySelectorAll(".flipList button").length,3);
    for(const [j,at,label] of [[0,45,"Present · lane 2"],[1,141,"Known"],[2,141,"Present · lane 1"]]) {
      const id="#flip"+j;
      assert.ok(el(id).textContent.includes(label));
      click(id);
      assert.equal(el(id).getAttribute("aria-pressed"),"true");
      assert.equal(el("#target").value,"14");
      assert.equal(el("#answer").textContent,"Still ambiguous");
      assert.ok(el("#t"+at));
      assert.equal(el("#chart").querySelectorAll("td.inspected").length,1);
      assert.equal(el("#chart td.inspected").textContent,j===1?"1":"?");
      assert.equal(el("#deadline code").textContent,"1101");
    }
    assert.equal(el("#answer").textContent,"Still ambiguous");
    assert.equal(el("#arrivals").hidden,false);
    const indices=()=>Array.from(el("#chart").querySelectorAll(".signal .indexBit"),x=>x.textContent);
    assert.deepEqual(indices(),["[126]","[127]","[30]"]);
    assert.equal(el("#chart .signal .indexBit").parentElement.textContent,"stored_vector_q[126]");
    assert.equal(el("#chart").querySelectorAll(".ticks button").length,width===320?5:8);
    for(const [i,t] of [[0,14],[2,45],[1,141]]) {
      assert.match(el("#lane"+i).textContent,/Missing/);
      click("#lane"+i);
      assert.ok(el("#t"+t));
      assert.equal(el("#target").value,"14");
      assert.match(el("#chart td.arrival").textContent,/\?/);
    }
    click("#deadline");
    at(13);
    click("#reportEdge");
    assert.equal(el("#target").value,"14");
    assert.equal(el("#answer").textContent,"Still ambiguous");
    assert.ok(el("#t141"));
    assert.equal(el("#chart").querySelectorAll(".reported .due").length,4);
    assert.equal(el("#chart").querySelectorAll(".reported .conflict").length,1);
    assert.equal(el("#chart td.conflict").parentElement.querySelector("th").textContent,"Known");
    click("#switchAudit");
    assert.match(el("#flagAudit").textContent,/900 flag words match/);
    assert.equal(el("#compare").querySelector(".flipList"),null);
    assert.equal(el("#deadline code").textContent,"1001");
    assert.equal(el("#answer").textContent,"Still ambiguous");
    click("#switchAudit");
    assert.equal(el("#deadline code").textContent,"1101");
    click("#histories");
    assert.ok(el("#arrivals").hidden);
    assert.equal(el("#answer").textContent,"Both fit the taps");
    assert.deepEqual(indices(),["[126]","[126]","[127]","[127]","[30]","[30]"]);
    assert.match(el("#reason").textContent,/observed tap values through sample 899.*flag check is separate/);
    click("#recorded");
    at(13);through(13);
    assert.match(el("#lane0").textContent,/Read 0/);
    assert.match(el("#lane2").textContent,/After cutoff/);
    assert.match(el("#deadline").textContent,/After cutoff/);
    click("#lane2");
    assert.equal(el("#through").value,"44");
    assert.match(el("#lane2").textContent,/Read 0/);
    click("#deadline");
    assert.equal(el("#through").value,"140");
    assert.equal(el("#deadline code").textContent,"1101");
    at(0);
    assert.match(el("#arrivals").textContent,/Warmup/);
    at(899);
    assert.match(el("#arrivals").textContent,/outside trace/);
    assert.ok(el("#lane1").disabled);
    click("#download-flag-lab");
    assert.equal(digest(Buffer.from(await saved.at(-1).arrayBuffer())),bundle.sha256);
    choose(0);
    assert.equal(el("#arrivals").hidden,true);
    assert.equal(el("#flagAudit").hidden,true);
    assert.equal(el("#answer").textContent,"Event detected");
  }
});
