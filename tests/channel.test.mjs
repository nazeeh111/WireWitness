// Exercise the exact program and data shipped in the standalone channel viewer.
import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync, existsSync} from "node:fs";
import {createHash} from "node:crypto";
import {fileURLToPath,pathToFileURL} from "node:url";
import {resolve} from "node:path";
import vm from "node:vm";

const root=fileURLToPath(new URL("../",import.meta.url));
const html=readFileSync(resolve(root,"docs/channel.html"),"utf8");
const js=html.split("<script>")[1].split("</script>")[0];
const cases=JSON.parse(html.split('id="experiment">')[1].split("</script>")[0]).cases;
const library=resolve(root,process.env.WW_DOM||"build/dev/linkedom.mjs");
const skip=existsSync(library)?false:"make test-ui installs the approved DOM fixture";
const digest=bytes=>createHash("sha256").update(bytes).digest("hex");
const word=(n,size)=>n.toString(2).padStart(size,"0");
const viewTab=name=>'[data-view="'+name+'"]';

async function view(page=html){
  assert.equal(digest(readFileSync(library)),"0f4d0c736eac11c98c1d7b7a041a0c36c8d5aa706dfeae64d84747d8b333f3d3");
  const {parseHTML}=await import(pathToFileURL(library));
  const {document}=parseHTML(page);
  const el=q=>{const x=document.querySelector(q);assert.ok(x,"Expected "+q);return x};
  const click=q=>el(q).click();
  const saved=[];
  const context=vm.createContext({
    document,TextDecoder,Blob,Uint8Array,atob,console,
    URL:{createObjectURL(blob){saved.push(blob);return "blob:test";},revokeObjectURL(){}},
    setTimeout(){return 1}
  });
  new vm.Script(page.split("<script>")[1].split("</script>")[0],{filename:"channel.js"}).runInContext(context);
  function choose(q,num){
    const box=el(q),option=box.querySelector('option[value="'+num+'"]');
    assert.ok(option);
    for(const opt of box.querySelectorAll("option"))opt.toggleAttribute("selected",opt===option);
    box.onchange();
  }
  return {el,click,choose,document,saved};
}

test("the offline page and all linked artifacts match their digests",()=>{
  assert.ok(html.includes("script-src 'sha256-"+createHash("sha256").update(js).digest("base64")+"'"));
  assert.ok(!html.includes("connect-src"));
  assert.equal(html.match(/<script\b/g).length,2);
  assert.equal(cases.length,4);
  for(const c of cases){
    for(const f of Object.values(c.files)){
      const bytes=Buffer.from(f.data,"base64");
      assert.equal(bytes.length,f.bytes);
      assert.equal(digest(bytes),f.sha);
    }
    const rows=JSON.parse(Buffer.from(c.files["channel.json"].data,"base64"));
    for(const key of ["rows","events","sender","side","encoder","width","clique","raw","hidden"])
      assert.deepEqual(rows[key],c[key]);
    assert.equal(c.sha,c.files["channel.json"].sha);
  }
  assert.deepEqual(cases.map(x=>[x.raw?.length,x.width]),[[5,2],[2,1],[3,2],[undefined,null]]);
  assert.deepEqual(cases[1].sender_inputs,cases[1].sender);
  assert.equal(cases[1].sender_minimum,3);
  assert.match(cases[1].options,/--min-inputs/);
  const log=JSON.parse(readFileSync(resolve(root,"integration/channel/results.json")));
  assert.deepEqual(cases[0].samples,log.experiments.requests.cpu_samples);
});

test("stall becomes acceptance with unchanged message, and recovery depends on ready",{skip},async()=>{
  const {el,click}=await view();
  assert.equal(el("#where").textContent,"Clock 33");
  assert.equal(el("#answer").textContent,"010");
  assert.equal(el(".link .unithead code").textContent,"10");
  click("#wire0");
  assert.equal(el("#answer").textContent,"0?0");
  assert.match(el("#repair").textContent,/code\[1\]/);
  click("#repair");
  click("#wire1");
  assert.equal(el("#answer").textContent,"010");
  click("#forward");
  assert.equal(el("#where").textContent,"Clock 34");
  assert.equal(el("#answer").textContent,"00?");
  assert.equal(el("#instant").textContent,"Ambiguous · 00?");
  click("#restore");
  assert.equal(el("#answer").textContent,"001");
  assert.equal(el(".link .unithead code").textContent,"10");
  click("#sampleMode");
  assert.equal(el("#answer").textContent,"001");
  const slider=el("#row");
  slider.value="0";slider.oninput();slider.onchange();
  assert.equal(el("#where").textContent,"Sample 1");
  click("#sampleMode");
  el("#scope").onkeydown({key:"End",preventDefault(){}});
  assert.equal(el("#where").textContent,"Clock 64");
  el("#scope").onkeydown({key:"Home",preventDefault(){}});
  assert.equal(el("#where").textContent,"Clock 15");
});

test("all CPU clocks and wire erasures agree with an independent mask oracle",{skip},async()=>{
  const {el,click,document}=await view();
  const c=cases[0];
  // Work directly from address, byte strobes and the ready pin.
  function predict(x,y){
    const strobe=x&15;
    if(x<16)return [0,0];
    return [strobe===0?1:strobe===15?3:2,y&1?Number(strobe>0&&strobe<15):strobe===0?4:2];
  }
  for(const raw of [false,true]){
    const bits=raw?5:2;
    for(const [i,[clock,x,y,e,code]] of c.samples.entries()){
      click("#t"+i);
      assert.equal(el("#where").textContent,"Clock "+clock);
      assert.deepEqual(predict(x,y),[code,e]);
      click(raw?"#raw":"#coded");
      // Gray order changes one pin per step, including the last transition.
      let previous=0;
      const known=mask=>{
        const values=new Set();
        for(let v=0;v<32;v++){
          const [sent,event]=predict(v,y);
          if(!((raw?x^v:code^sent)&~mask))values.add(event);
        }
        return [4,2,1].map(b=>new Set([...values].map(k=>k&b)).size>1?"?":Number(!!(e&b))).join("");
      };
      for(let j=0;j<2**bits;j++){
        const mask=j^(j>>1);
        if(j)click("#wire"+(bits-1-Math.log2(mask^previous)));
        previous=mask;
        const want=known(mask);
        assert.equal(el("#answer").textContent,want);
        const fix=document.querySelector("#repair");
        assert.equal(!!fix,want.includes("?"));
        if(fix){
          const restores=fix.textContent.split(" + ").length;
          for(let m=mask;;m=(m-1)&mask){
            if(word(m,bits).split("1").length-1<restores)assert.ok(known(mask^m).includes("?"));
            if(!m)break;
          }
        }
      }
    }
  }
});

test("each displayed lower bound pair shares a receiver word and needs different codes",{skip},async()=>{
  const {el,click,choose,document}=await view();
  for(const i of [0,1,2]){
    choose("#cases",i);
    click("#raw");
    assert.equal(document.querySelectorAll("[data-wire]").length,cases[i].raw.length);
    click(viewTab("bound"));
    if(i===1)assert.match(el("#scene").textContent,/encoder needs 3 inputs/);
    const xs=cases[i].clique;
    for(let a=0;a<xs.length;a++)for(let b=0;b<xs.length;b++)if(a!==b){
      click("#pair"+a+"-"+b);
      const [A,B]=[...el("#opposed").querySelectorAll("tr")].map(r=>[...r.querySelectorAll("td")].map(t=>parseInt(t.textContent,2)));
      assert.deepEqual([A[0],B[0]],[xs[a],xs[b]]);
      assert.equal(A[1],B[1]);
      assert.notEqual(A[2],B[2]);
      assert.notEqual(A[3],B[3]);
      for(const [x,y,,e] of [A,B])assert.ok(cases[i].rows.some(([s,t,u])=>s===x&&t===y&&u===e));
    }
    choose("#sideA",el("#sideB").value);
    assert.notEqual(el("#sideA").value,el("#sideB").value);
  }
});

test("hidden example has no hardware and explains the high address conflict",{skip},async()=>{
  const {el,click,choose,document}=await view();
  choose("#cases",3);
  assert.equal(document.querySelector(viewTab("path")),null);
  assert.match(el(".support").textContent,/in:0:high/);
  assert.deepEqual(cases[3].changes,[["in:0:high",0,1]]);
  click(viewTab("rtl"));
  assert.ok(!document.querySelector('[data-file="channel.sv"]'));
  assert.equal(JSON.parse(el("#preview").textContent).width,null);
  assert.match(el("#replay").textContent,/--send mem_wstrb --also/);
});

test("exports are byte-identical and readable without any network access",{skip},async()=>{
  const {el,click,saved}=await view();
  click(viewTab("rtl"));
  assert.match(el("#preview").textContent,/module ww_sender/);
  assert.match(el("#replay").textContent,/--send high mem_wstrb --lut4 --also/);
  assert.match(el(".logic").textContent,/Proposed LUT network/);
  assert.deepEqual([...el(".logic").querySelectorAll("td")].map(t=>Number(t.textContent)),[3,2,4,2,5,2]);
  for(const [name,data] of Object.entries(cases[0].files)){
    if(!name.endsWith(".zip")){
      click('[data-file="'+name+'"]');
      assert.equal(digest(el("#preview").textContent),data.sha);
    }
    click('[data-download="'+name+'"]');
    assert.equal(digest(new Uint8Array(await saved.pop().arrayBuffer())),data.sha);
  }
});

if(process.env.WW_CHANNEL_REPORT)test("standalone CLI report", {skip}, async()=>{
  const {el,click}=await view(readFileSync(process.env.WW_CHANNEL_REPORT,"utf8"));
  assert.doesNotMatch(el("#scene").innerHTML,/NaN|undefined|Infinity/);
  click(viewTab("rtl"));
  assert.match(el("#replay").textContent,/--replay BUNDLE/);
});
