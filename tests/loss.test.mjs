import {strict as assert} from "node:assert";
import {createHash} from "node:crypto";
import {existsSync,readFileSync} from "node:fs";
import {resolve} from "node:path";
import test from "node:test";
import {fileURLToPath,pathToFileURL} from "node:url";
import vm from "node:vm";

const root=fileURLToPath(new URL("../",import.meta.url));
const library=resolve(root,process.env.WW_DOM||"build/dev/linkedom.mjs");
const skip=existsSync(library)?false:"make test-ui installs the approved DOM fixture";
const read=file=>readFileSync(resolve(root,file));
const html=read("docs/loss.html").toString();
const code=html.split("<script>")[1].split("</script>")[0];
const payload=JSON.parse(html.split('id="experiment">')[1].split("</script>")[0]);
const sha=bytes=>createHash("sha256").update(bytes).digest("hex");

async function load(mobile=false){
  assert.equal(sha(readFileSync(library)),"0f4d0c736eac11c98c1d7b7a041a0c36c8d5aa706dfeae64d84747d8b333f3d3");
  const {parseHTML}=await import(pathToFileURL(library));
  const {document}=parseHTML(html);
  const saved=[];
  const window={matchMedia(){return {matches:mobile,addEventListener(){}};},addEventListener(){}};
  const context=vm.createContext({document,location:{hash:""},window,URL:{
    createObjectURL(x){saved.push(x);return "blob:fixture";},revokeObjectURL(){}
  },Blob,atob,Uint8Array,setTimeout(){},console});
  new vm.Script(code,{filename:"loss.js"}).runInContext(context);
  const get=id=>document.getElementById(id);
  return {get,document,saved,context,click:id=>get(id).click()};
}

test("Both capture files, the monitor and all downloads match the page",()=>{
  assert.equal(code,read("src/wirewitness/static/loss.js").toString());
  assert.ok(html.includes("script-src 'sha256-"+createHash("sha256").update(code).digest("base64")+"'"));
  assert.doesNotMatch(html,/connect-src|<script[^>]+src=|@(?:app|policy|payload|licenses)@/);
  for(const [key,x] of Object.entries(payload.downloads)){
    const bytes=Buffer.from(x.data,"base64");
    assert.equal(sha(bytes),x.sha256);
    assert.equal(bytes.length,x.bytes);
    if(key.endsWith(".vcd")) assert.deepEqual(bytes,read("integration/erasures/"+key));
    if(key.startsWith("curve/")) assert.equal(sha(bytes),JSON.parse(read("integration/erasures/results.json")).files[key]);
    if(key==="qualified/monitor.sv"){
      assert.match(bytes.toString(),/assign known = valid/u);
      assert.equal(payload.qualified.monitor.data_bits,7);
      assert.equal(payload.qualified.monitor.data_bit_floor,7);
      assert.equal(payload.qualified.monitor.data_codes,81);
    }
  }
});

test("The two recorded masks differ at one clock and hide the same event from different lanes",{skip},async()=>{
  const {get,click,document,saved}=await load();
  assert.match(get("finding").textContent,/Missed alarm/);
  assert.match(get("mode").textContent,/Icarus/);
  assert.match(get("delivery").textContent,/13 of 14/);
  assert.match(get("steps").textContent,/0 · Unknown/);
  assert.equal(get("prices").children.length,3);
  assert.equal(get("plot").querySelector('[aria-label="Known at 9, 0"]').textContent,"0");
  assert.equal(get("lane1-5").textContent,"×");
  assert.equal(get("lane2-6").textContent,"×");
  assert.equal(get("options").children.length,4);
  assert.equal(get("pair").querySelectorAll(".difference").length,3);
  for(const name of ["switched","fixed"]){
    click(name);
    const {detail}=payload.runs[name];
    for(const side of [0,1]){
      const displayed=Array.from(get("pair").children).slice(18+17*side,18+17*side+detail.end)
        .map(el=>el.textContent);
      const events=detail.events.slice(3).split("");
      events[4]=String(side);
      assert.deepEqual(displayed,events);
    }
  }
  assert.equal(get("lane2-6").textContent,"1");
  assert.match(get("finding").textContent,/Request detected/);
  assert.match(get("steps").textContent,/1 · Known/);
  assert.equal(get("plot").querySelector('[aria-label="Known at 9, 1"]').textContent,"1");
  assert.equal(get("options").children.length,2);
  click("compare");
  assert.equal(get("switched").getAttribute("aria-pressed"),"true");
  click("lane1-5");
  assert.equal(get("lane1-5").textContent,"1");
  assert.match(get("mode").textContent,/Local edit/);
  assert.match(get("explanation").textContent,/sample 5/);
  click("reset");
  for(const b of document.querySelectorAll("[data-save]")){
    b.click();
    assert.equal(sha(Buffer.from(await saved.at(-1).arrayBuffer())),payload.downloads[b.dataset.save].sha256);
  }
  assert.equal(saved.length,7);
});

test("All positions remain inspectable in a seven-clock viewport",{skip},async()=>{
  const {get,click,context}=await load(true);
  for(const kind of ["both","switched","fixed"]){
    click(kind);
    for(let i=0;i<16;i++){
      get("event").value=String(i);
      get("event").oninput();
      assert.equal(get("plot").querySelectorAll(".tick").length,7);
      assert.equal(get("event-"+i).getAttribute("aria-pressed"),"true");
      if(i<11) assert.ok(get("event-"+(i+5)));
      if(i<2) assert.match(get("steps").textContent,/Startup/);
      if(i>=11) assert.match(get("steps").textContent,/Outside/);
      if(i===15) assert.match(get("finding").textContent,/flight/);
    }
  }
  get("event-15").onkeydown({key:"Home",preventDefault(){}});
  assert.equal(get("event").value,"0");
  click("next");
  click("next");
  click("prev");
  assert.equal(get("event").value,"1");
  // Check local edits against direct movement of source bits across the two lanes.
  for(let seed=0;seed<128;seed++){
    const flags=Array.from({length:16},(_,i)=>((seed*47+i*29)>>((i+1)%6))&3);
    const model=vm.runInContext("analyze("+JSON.stringify(flags)+")",context);
    for(let t=0;t<16;t++){
      const sample=payload.runs.fixed.rows[t];
      const early=t+1<16&&(flags[t+1]&1);
      const late=t+2<16&&(flags[t+2]&2);
      assert.equal(model.answers[t].end,early?t+1:late?t+2:16);
      assert.equal(model.answers[t].value,early||late?sample.event_in:null);
      if(t>=2&&t<=10){
        assert.equal(model.alarm[t+5],early||late?sample.event_in:0);
        assert.equal(model.known[t+5],early||late?1:0);
      }
      if(t<7) assert.equal(model.known[t],null);
    }
  }
});
