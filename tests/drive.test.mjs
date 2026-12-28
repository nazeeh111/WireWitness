import {strict as assert} from "node:assert";
import {createHash} from "node:crypto";
import {existsSync,readFileSync} from "node:fs";
import {resolve} from "node:path";
import test from "node:test";
import {fileURLToPath,pathToFileURL} from "node:url";
import vm from "node:vm";

const root=fileURLToPath(new URL("../",import.meta.url));
const read=path=>readFileSync(resolve(root,path),"utf8");
const library=resolve(root,process.env.WW_DOM||"build/dev/linkedom.mjs");
const skip=existsSync(library)?false:"make test-ui installs the pinned DOM fixture";
const html=read("docs/drive.html");
const source=read("src/wirewitness/static/drive.js");
const script=html.split("<script>")[1].split("</script>")[0];
const payload=html.split('id="experiment">')[1].split("</script>")[0];
const {items}=JSON.parse(payload);
const model=vm.runInNewContext(source.slice(0,source.indexOf("\n(() => {"))+"\nDrive");
const sha=bytes=>createHash("sha256").update(bytes);

test("The offline page pins its complete script and needs no network connection",()=>{
  assert.equal(script,source);
  assert.ok(html.includes("script-src 'sha256-"+sha(script).digest("base64")+"'"));
  assert.ok(html.includes("default-src 'none'"));
  assert.ok(!html.includes("connect-src"));
  assert.deepEqual(items.map(x=>x.slug),["quiet-cube","quiet-boolean","free-boolean","long","short","window-boolean","wide-boolean"]);
  assert.equal(model.path([0,0,1,0]),"M0 36 H100 H200 V8 H300 V36 H400");
});

// Literal simulation has no prefix masks or subset transform in common
// with the viewer. Try every polarity choice or Boolean table independently.
function oracle(r) {
  const n=r.legal_words.length;
  const positions=r.steps.map(s=>s?r.legal_words.indexOf(s.word):-1);
  const family=new Set();
  if(r.alarm_family==="cube") {
    family.add(0);
    const width=r.pins_lsb.length;
    for(let code=0;code<3**width;code++){
      const term=code.toString(3).padStart(width,"0");
      let table=0;
      r.legal_words.forEach((word,j)=>{
        if(Array.from(term).every((c,i)=>c==="0"||Number(c)===1+Number(word[i])))table+=2**j;
      });
      family.add(table);
    }
  } else for(let t=0;t<2**n;t++)family.add(t);
  const distribution=new Map();
  for(const table of family){
    let latch=false;
    const answers=positions.map(j=>{
      if(j===-1){latch=false;return null;}
      const alarm=Boolean(table & (1<<j));
      latch ||= alarm;
      return {sticky:+latch,alarm:+alarm};
    });
    let changed=0;
    r.readings.forEach(({edge,signal},i)=>{
      if(answers[edge-1][signal]!==r.steps[edge-1][signal])changed+=2**i;
    });
    distribution.set(changed,1+(distribution.get(changed)||0));
  }
  return chosen=>Array.from(distribution).reduce((n,[mask,count])=>n+((mask&chosen)?0:count),0);
}

for(const item of items) {
  test(item.slug+" · counts and deletion witnesses for every subset",()=>{
    const {r}=item, expect=oracle(r), counter=model.counter(r);
    assert.equal(counter.total,expect(0));
    const n=r.readings.length;
    for(let mask=0;mask<2**n;mask++){
      const keep=new Set(r.readings.map((_,i)=>i).filter(i=>mask&(1<<i)));
      const actual=counter.matches(keep);
      assert.equal(actual,expect(mask));
      const file=model.experiment(item,0,keep);
      assert.ok(file.endsWith(r.readings[0].monitor));
      const ticks=file.split("\n").filter(s=>s.trim().startsWith("ww_tick("));
      assert.equal(ticks.length,r.clocks);
      const enabled=[];
      ticks.forEach((line,j)=>{
        const bits=line.slice(0,-2).split(", ").slice(-2);
        if(bits[0]==="1'b1")enabled.push("alarm/"+(j+1));
        if(bits[1]==="1'b1")enabled.push("sticky/"+(j+1));
      });
      assert.deepEqual(enabled,r.readings.filter((x,i)=>keep.has(i)).map(x=>x.signal+"/"+x.edge));
      assert.equal(actual===1,mask===2**n-1);
    }
    r.readings.forEach((x,i)=>{
      const responses=model.rival(r.steps,x.flips);
      r.readings.forEach(({edge,signal},j)=>{
        assert.equal(responses[edge-1][signal]!==r.steps[edge-1][signal],i===j);
      });
    });
    assert.equal(model.counter({...r,legal_words:Array(17)}),null);
  });
}

async function load(config,width,search="") {
  assert.equal(sha(readFileSync(library)).digest("hex"),"0f4d0c736eac11c98c1d7b7a041a0c36c8d5aa706dfeae64d84747d8b333f3d3");
  const {parseHTML}=await import(pathToFileURL(library));
  const {document}=parseHTML(html);
  const saved=[];
  const get=id=>document.getElementById(id);
  if(config)get("experiment").textContent=JSON.stringify(config);
  if(width)Object.defineProperty(get("edges"),"clientWidth",{value:width});
  const context=vm.createContext({document,location:{search},URLSearchParams,URL:{
    createObjectURL(x){saved.push(x);return "blob:drive";},revokeObjectURL(){}
  },Blob,atob,Uint8Array,Uint32Array,setTimeout(){},console});
  new vm.Script(script,{filename:"drive.js"}).runInContext(context);
  return {document,get,saved,click:id=>get(id).click(),text:id=>get(id).textContent};
}


test("Distinguish the installed probe budget from direct sample access",{skip},async()=>{
  const custom=JSON.parse(JSON.stringify(items[0]));
  custom.r.monitor_status="over_budget";
  custom.r.monitor_price=2;
  const p=await load({items:[custom],lab:false});
  assert.equal(p.get("above").hidden,false);
  assert.match(p.text("above"),/probe budget/);
  assert.match(p.text("above"),/price 2/);
  assert.doesNotMatch(p.text("above"),/direct readings/);
  custom.r.status="over_budget";
  custom.r.requested_raw=0;
  const q=await load({items:[custom],lab:false});
  assert.match(q.text("above"),/probe budget/);
  assert.match(q.text("above"),/0 direct readings/);
});

test("Catch the edge 7 error, compare pin levels, export a real fault, undo and restore",{skip},async()=>{
  const {text,get,click,saved}=await load();
  assert.equal(text("verdict"),"1 fault fits");
  assert.equal(text("pins"),"1010");
  assert.equal(text("before"),"Ref0Fault1");
  assert.equal(text("after"),"Ref1Fault1");
  assert.equal(text("resolve"),"Read alarm before edge 7");
  assert.match(text("explain"),/every legal drive/);
  click("resolve");
  assert.equal(text("verdict"),"Only the reference fits");
  assert.equal(get("site-2").getAttribute("aria-pressed"),"true");
  click("fault-download");
  assert.equal(await saved[0].text(),items[0].r.readings[2].monitor);
  click("save");
  assert.deepEqual(Buffer.from(await saved[1].arrayBuffer()),Buffer.from(items[0].bundle,"base64"));
  click("experiment-download");
  assert.match(await saved[2].text(),/Expect mismatch at edge 7/);
  click("resolve");
  click("experiment-download");
  assert.match(await saved[3].text(),/EXPERIMENT MATCH steps=7 reads=2/);
  click("clear");
  assert.equal(text("verdict"),"69 faults fit");
  click("sticky");
  assert.equal(text("fraction"),"2 / 3 reads");
  click("site-1");
  assert.equal(text("cursor"),"Edge 6");
  assert.equal(text("after"),"Ref1Fault0");
  click("resolve");
  assert.equal(text("resolve"),"Show a fault that fits");
  click("resolve");
  assert.equal(text("cursor"),"Edge 7");
  click("edge-1");
  assert.equal(text("cursor"),"Edge 1 · reset");
  click("right");
  assert.equal(text("pins"),"0000");
  const select=get("experiment-pick");
  select.querySelectorAll("option")[2].selected=true;
  select.dispatchEvent(new (select.ownerDocument.defaultView.Event)("change"));
  assert.equal(text("timeline"),"21 clocks");
  click("sticky");
  assert.equal(text("verdict"),"15 faults fit");
});

test("A narrow viewport can reach the first and last edge without losing a reading",{skip},async()=>{
  const {text,get,click}=await load({lab:true,items:[items[2]]},192);
  assert.equal(get("pan").hidden,false);
  click("prev-page");
  assert.ok(get("edge-1"));
  for(let i=0;i<6;i++)click("next-page");
  click("edge-21");
  assert.equal(text("cursor"),"Edge 21");
  assert.equal(get("next-page").disabled,true);
  assert.equal(text("fraction"),"8 / 9 reads");
  click("all");
  assert.equal(text("result"),"Conclusive");
});

test("All 16 bank-group selections explain the bound without changing the exported test",{skip},async()=>{
  const {get,text,click,saved}=await load({lab:true,items:[items[5]]},176);
  assert.equal(text("title"),"Two slots, three readings");
  assert.equal(text("direct"),"0 · minimum");
  assert.equal(get("cover").hidden,false);
  assert.match(text("method"),/prefix proof/);
  assert.ok(!text("method").includes("No single reading"));
  assert.equal(text("cover-result"),"2 reads · Uncovered 00");
  const tiles=[...get("cover-choices").querySelectorAll("button")];
  assert.deepEqual(tiles.map(t=>t.textContent),["00 + 01","00 + 10","01 + 10","11"]);
  click("experiment-download");
  const baseline=await saved[0].text();
  let fewest=5;
  for(let pattern=0;pattern<16;pattern++) {
    const seen=new Set();
    tiles.forEach((tile,i)=>{
      const want=Boolean(pattern&(1<<i));
      if(tile.getAttribute("aria-pressed")!==String(want))tile.click();
      if(want)for(const w of tile.textContent.split(" + "))seen.add(w);
    });
    const missing=["00","01","10","11"].filter(w=>!seen.has(w));
    const count=tiles.filter(t=>t.getAttribute("aria-pressed")==="true").length;
    if(!missing.length)fewest=Math.min(fewest,count);
    assert.ok(text("cover-result").endsWith(missing.length?
      "Uncovered "+missing.join(", "):"All single-word faults covered"));
  }
  assert.equal(fewest,3);
  click("experiment-download");
  assert.equal(await saved[1].text(),baseline);
  assert.equal(text("result"),"Ambiguous");
  click("resolve");
  assert.equal(text("result"),"Conclusive");
  const plain=await load({lab:false,items:[items[5]]});
  assert.equal(plain.get("cover").hidden,false);
  assert.equal(plain.text("result"),"Conclusive");
  const old=await load({lab:false,items:[items[0]]});
  assert.equal(old.get("cover").hidden,true);
  assert.match(old.text("method"),/No single reading/);
});

test("Every edit to the eleven-bank readings updates the points and the waveform together",{skip},async()=>{
  const entry=items[6];
  const {get,text,click,saved}=await load({lab:true,items:[entry]},265);
  assert.equal(get("cover").hidden,true);
  assert.equal(get("prices").hidden,false);
  assert.equal(text("price-title"),"Why at least 7 readings?");
  assert.equal(text("price-math"),"6 × 2 = 12 points · 13 required");
  assert.match(text("length"),/minimum at any raw budget/);
  assert.equal(text("price-result"),"12 of 13 points · 1 point short");
  assert.match(text("price-0"),/1001 \+ 1010/);
  assert.match(text("price-1"),/1011/);
  click("all");
  click("price-1");
  assert.equal(text("price-result"),"11 of 13 points · 2 points short");
  assert.equal(text("verdict"),"1 fault fits");
  assert.equal(get("site-1").getAttribute("aria-pressed"),"false");
  click("experiment-download");
  const code=await saved[0].text();
  assert.ok(code.endsWith(entry.r.readings[1].monitor));
  click("site-1");
  assert.equal(get("price-1").getAttribute("aria-pressed"),"true");
  assert.equal(text("result"),"Conclusive");
  click("clear");
  let previous=0;
  for(let k=0;k<128;k++) {
    const mask=k^(k>>1);
    if(k)click("price-"+Math.log2(mask^previous));
    previous=mask;
    let paid=0;
    for(let i=0;i<7;i++) {
      const enabled=Boolean(mask&(1<<i));
      assert.equal(get("price-"+i).getAttribute("aria-pressed"),String(enabled));
      if(enabled)paid+=i===6?1:2;
    }
    assert.ok(text("price-result").startsWith(paid+" of 13 points"));
    assert.equal(text("result"),paid===13?"Conclusive":"Ambiguous");
  }
  // On an arbitrary drive one word may be observable at several edges.
  // Give two sites the same exposure and verify that it is counted once.
  const overlap=structuredClone(entry);
  overlap.r.readings[6]={...overlap.r.readings[0]};
  const both=await load({lab:false,items:[overlap]});
  assert.equal(both.text("price-result"),"12 of 13 points · 1 point short");
  both.click("price-0");
  assert.equal(both.text("price-result"),"12 of 13 points · 1 point short");
});

test("Direct experiment links select a checked case and unknown names open the first",{skip},async()=>{
  const lab={lab:true,items};
  const wide=await load(lab,420,"?case=wide-boolean");
  assert.equal(wide.text("title"),"Eleven banks, seven readings");
  const missing=await load(lab,420,"?case=unknown");
  assert.equal(missing.text("title"),"When sticky stays high");
});

test("Local reports open with the certified selection, show budget failures and treat names as text",{skip},async()=>{
  const entry=structuredClone(items[4]);
  entry.title="<i>Controller</i>";
  entry.r.status="over_budget";
  entry.r.requested_raw=0;
  const {get,text,click}=await load({lab:false,items:[entry]});
  assert.equal(get("title").children.length,0);
  assert.equal(get("switch").hidden,true);
  assert.equal(get("above").hidden,false);
  assert.match(text("above"),/Budget exceeded/);
  assert.equal(text("result"),"Conclusive");
  click("resolve");
  assert.equal(text("result"),"Ambiguous");
});
