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
  assert.deepEqual(items.map(x=>x.slug),["quiet-cube","quiet-boolean","free-boolean","long","short","window-boolean","wide-boolean","grant-boolean","burst-boolean"]);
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

for(const item of items.slice(0,-1)) {
  test(item.slug+" · counts and deletion witnesses for every subset",()=>{
    const {r}=item, expect=oracle(r), counter=model.counter(r);
    assert.equal(Number(counter.total),expect(0));
    const n=r.readings.length;
    for(let mask=0;mask<2**n;mask++){
      const keep=new Set(r.readings.map((_,i)=>i).filter(i=>mask&(1<<i)));
      const actual=Number(counter.matches(keep));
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
    assert.equal(model.counter({...r,legal_words:Array(257)}),null);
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

// This particular minimum drive visits each word exactly once. Instead of
// inclusion-exclusion, simulate at most 16 local tables per reset interval,
// then multiply the independent counts. Check every subset of the 12 reads.
test("The 32-bank drive · exact survivors, forced bits and one-step splits",()=>{
  const item=items.at(-1), {r}=item, model32=model.counter(r);
  const segments=[];
  const positions=new Set();
  r.steps.forEach((step,i)=>{
    if(!step)segments.push([]);
    else{
      assert.ok(!positions.has(step.word));
      positions.add(step.word);
      segments.at(-1).push({step,slot:r.readings.findIndex(x=>x.edge===i+1)});
    }
  });
  assert.equal(segments.length,11);
  assert.equal(positions.size,33);
  assert.equal(model32.total,8589934592n);
  const n=r.readings.length;
  const groups=segments.map(segment=>{
    assert.ok(segment.length<=4);
    const tables=[];
    for(let t=0;t<2**segment.length;t++){
      let sticky=0,failed=0;
      segment.forEach(({step,slot},j)=>{
        sticky|=t>>j&1;
        if(slot>=0 && sticky!==step.sticky)failed+=2**slot;
      });
      tables.push({t,failed});
    }
    return {segment,tables};
  });
  const totals=[];
  for(let mask=0;mask<2**n;mask++){
    let count=1n;
    const cell=new Map();
    for(const {segment,tables} of groups){
      const pass=tables.filter(x=>!(x.failed&mask));
      count*=BigInt(pass.length);
      segment.forEach(({step},j)=>{
        const values=new Set(pass.map(({t})=>t>>j&1));
        cell.set(step.word,values.size===2?null:[...values][0]);
      });
    }
    totals.push(count);
    const chosen=new Set(r.readings.map((_,i)=>i).filter(i=>mask&(1<<i)));
    assert.equal(model32.matches(chosen),count);
    assert.deepEqual([...model32.cells(chosen)],r.legal_words.map(w=>cell.get(w)));
  }
  assert.equal(totals.at(-1),1n);
  for(let mask=0;mask<totals.length;mask++){
    const chosen=new Set();
    let best=null;
    for(let i=0;i<n;i++){
      if(mask&(1<<i)){chosen.add(i);continue;}
      const agree=totals[mask|(1<<i)], differ=totals[mask]-agree;
      const worst=agree>differ?agree:differ;
      if(!best || worst<best.worst)best={i,agree,differ,worst};
    }
    const next=model32.split(chosen);
    assert.deepEqual(next?{...next}:null,best);
  }
  assert.equal(totals[4094],15n);
  assert.equal(totals[4093],2n);
});

test("Overlapping high prefixes, repeated words, direct sites and wide arithmetic",()=>{
  // No assumption of disjoint segments here. Only three of 256 words
  // appear, so check the eight assignments and scale by the exact free factor.
  const words=Array.from({length:256},(_,x)=>x.toString(2).padStart(8,"0"));
  const sequence=[null,0,1,0,null,2,1,null,0,2];
  let sticky=0;
  const steps=sequence.map(x=>{
    if(x===null){sticky=0;return null;}
    const alarm=Number(x===1);
    sticky|=alarm;
    return {word:words[x],alarm,sticky};
  });
  const readings=[{edge:4,signal:"sticky"},{edge:7,signal:"sticky"},
    {edge:9,signal:"alarm"},{edge:10,signal:"sticky"},{edge:3,signal:"alarm"}];
  const trial={legal_words:words,steps,readings,alarm_family:"boolean"};
  const wide=model.counter(trial);
  for(let mask=0;mask<32;mask++){
    const selected=new Set(readings.map((_,i)=>i).filter(i=>(mask>>i)&1));
    const pass=[];
    for(let t=0;t<8;t++){
      let latch=0;
      const run=sequence.map(x=>{
        if(x===null){latch=0;return null;}
        const alarm=t>>x&1;
        latch|=alarm;
        return {alarm,sticky:latch};
      });
      if(readings.every(({edge,signal},i)=>!selected.has(i)||run[edge-1][signal]===steps[edge-1][signal]))
        pass.push(t);
    }
    assert.equal(wide.matches(selected),BigInt(pass.length)<<253n);
    const cells=wide.cells(selected);
    for(let j=0;j<3;j++){
      const values=new Set(pass.map(t=>t>>j&1));
      assert.equal(cells[j],values.size===1?[...values][0]:null);
    }
    assert.ok(cells.slice(3).every(x=>x===null));
  }
  assert.equal(model.counter({...trial,readings:Array(13).fill(readings[0])}),null);
  assert.equal(model.counter({...trial,alarm_family:"cube"}),null);
});

test("A missed low leaves denial open despite a high sticky sample",{skip},async()=>{
  const {text,click,get}=await load({lab:true,items},380,"?case=burst-boolean");
  assert.equal(text("title"),"32 banks, twelve readings");
  assert.equal(text("verdict"),"14 faults fit");
  assert.match(text("reason"),/15 of 8,589,934,592/);
  assert.equal(text("length"),"44 · minimum at any raw budget");
  assert.equal(text("word-32"),"100000?");
  assert.match(text("word-title"),/4 of 33/);
  assert.equal(text("take-split"),"Use sticky after edge 4 = 0");
  assert.match(text("split-hint"),/Reading 0 leaves 1 behavior\. Reading 1 leaves 14/);
  click("take-split");
  assert.equal(text("word-32"),"1000001");
  assert.equal(text("verdict"),"Only the reference fits");
  assert.equal(get("split").hidden,true);
  click("price-1");
  assert.equal(text("verdict"),"1 fault fits");
  assert.equal(text("word-32"),"100000?");
  assert.equal(text("take-split"),"Use sticky after edge 5 = 1");
  click("word-32");
  assert.equal(text("cursor"),"Edge 5");
  assert.equal(text("pins"),"100000");
  assert.equal(text("fraction"),"11 / 12 reads");
  click("clear");
  assert.equal(text("verdict"),"8,589,934,591 faults fit");
  assert.match(text("word-title"),/33 of 33/);
  for(let i=0;i<12;i++)click("take-split");
  assert.equal(text("result"),"Conclusive");
  assert.match(text("price-result"),/^35 of 35/);
});

test("The arbiter distinguishes replacement testing from identifying an unknown alarm",{skip},async()=>{
  const {text,get,click}=await load({lab:true,items},400,"?case=grant-boolean");
  assert.equal(text("title"),"One lost reading, 1,023 alarms");
  assert.equal(text("verdict"),"1,022 faults fit");
  assert.equal(text("plan-total"),"10 further readings");
  assert.equal(text("plan-cost"),"2 sticky · 8 direct");
  assert.match(text("route-action"),/alarm before edge 3/);
  assert.equal(get("read-word").children.length,10);
  assert.equal(text("pins"),"1100");
  click("take-split");
  assert.equal(get("route").hidden,true);
  assert.equal(text("plan-total"),"All outputs determined");
  click("site-1");
  assert.equal(text("plan-total"),"1 further reading");
  assert.equal(text("plan-cost"),"1 sticky · 0 direct");
  assert.match(text("route-action"),/sticky after edge 3/);
  assert.equal(text("word-2"),"1000?");
  click("word-2");
  assert.equal(text("cursor"),"Edge 11");
  assert.equal(text("fraction"),"1 / 2 reads");
  assert.equal(get("learn").hidden,false);
  const cube=await load({lab:true,items},400,"?case=quiet-cube");
  assert.equal(cube.get("pin-map").hidden,true);
  assert.equal(cube.get("learn").hidden,true);
});

// For every set of retained readings, inspect all finite sticky supports
// on these small graphs independently of the browser's zero-edge traversal.
for(const {slug,r} of items.filter(item=>item.r.followup)){
  test(slug+" · all follow-up controls isolate their target and charge direct access exactly",()=>{
    const {moves,start}=r.followup;
    const modelCase=model.counter(r);
    const queue=[[start,0n]],seen=new Set([start+"/0"]);
    const masks=r.legal_words.map(()=>[]);
    for(const [s,mask] of queue) {
      for(const [from,i,to] of moves)if(from===s){
        const next=mask | (1n<<BigInt(i));
        const key=to+"/"+next;
        if(seen.has(key))continue;
        seen.add(key);
        queue.push([to,next]);
        // Every reachable support is explored. Only inclusion-minimal
        // pools containing each target are needed to test isolation.
        for(let j=0;j<masks.length;j++){
          const bit=1n<<BigInt(j);
          if(next&bit && !masks[j].some(x=>(x&next)===x)){
            masks[j]=masks[j].filter(x=>(x&next)!==next);
            masks[j].push(next);
          }
        }
      }
    }
    const all=new Set(masks.flat());
    assert.ok(masks.every(row=>row.length>0),"Every legal pin word has a reachable prefix");
    const n=r.readings.length;
    for(let selection=0;selection<2**n;selection++){
      const chosen=new Set(r.readings.map((_,i)=>i).filter(i=>selection&(1<<i)));
      const values=modelCase.cells(chosen);
      const tests=model.identify(r,values);
      const maximum=values.reduce((m,x,i)=>x===0?m:m|(1n<<BigInt(i)),0n);
      const isolated=new Set();
      for(const pool of all){
        const left=maximum&pool;
        if(left && !(left&(left-1n)))isolated.add(left);
      }
      assert.deepEqual(Array.from(tests,t=>t.i),Array.from(values.keys()).filter(i=>values[i]===null));
      for(const t of tests){
        assert.equal(t.raw,!isolated.has(1n<<BigInt(t.i)));
        let state=start;
        for(const [j,m] of t.steps.entries()){
          assert.ok(moves.some(([s,i,k,drive])=>s===state && m.i===i && m.t===k && drive===m.drive));
          if(j===t.steps.length-1)assert.equal(m.i,t.i);
          else if(!t.raw)assert.equal(values[m.i],0);
          state=m.t;
        }
      }
    }
  });
}
