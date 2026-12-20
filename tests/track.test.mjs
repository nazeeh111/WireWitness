// Test the actual shipped continuous observer, including the inlined controller.
import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync, existsSync} from "node:fs";
import {createHash} from "node:crypto";
import {fileURLToPath,pathToFileURL} from "node:url";
import {resolve} from "node:path";
import vm from "node:vm";

const root=fileURLToPath(new URL("../",import.meta.url));
const file=process.env.WW_MEMORY||"docs/memory.html";
const html=readFileSync(resolve(root,file),"utf8");
const js=html.split("<script>")[1].split("</script>")[0];
const data=JSON.parse(html.split('id="experiment">')[1].split("</script>")[0]);
const library=resolve(root,process.env.WW_DOM||"build/dev/linkedom.mjs");
const skip=existsSync(library)?false:"make test-ui installs the approved DOM fixture";

async function view(){
  assert.equal(createHash("sha256").update(readFileSync(library)).digest("hex"),
    "0f4d0c736eac11c98c1d7b7a041a0c36c8d5aa706dfeae64d84747d8b333f3d3");
  const {parseHTML}=await import(pathToFileURL(library));
  const {document}=parseHTML(html);
  const el=q=>{const x=document.querySelector(q);assert.ok(x,"Expected "+q);return x};
  const click=q=>el(q).click();
  const saved=[];
  const context=vm.createContext({
    document,TextDecoder,Blob,Uint8Array,atob,console,
    URL:{createObjectURL(blob){saved.push(blob);return "blob:test";},revokeObjectURL(){}},
    setTimeout(){return 1;}
  });
  new vm.Script(js,{filename:"track.js"}).runInContext(context);
  return {el,click,document,saved};
}

test("offline tracker and every individual file are bound to their bytes",()=>{
  const hash=createHash("sha256").update(js).digest("base64");
  assert.ok(html.includes("script-src 'sha256-"+hash+"'"));
  assert.ok(!html.includes("connect-src"));
  assert.equal(html.match(/<script\b/g).length,2);
  for(const f of Object.values(data.downloads)){
    const bytes=Buffer.from(f.data,"base64");
    assert.equal(bytes.length,f.bytes);
    assert.equal(createHash("sha256").update(bytes).digest("hex"),f.sha);
  }
  const proof=JSON.parse(Buffer.from(data.downloads["track.json"].data,"base64"));
  assert.equal(proof.plant.moves.length,36);
  assert.equal(proof.lookback.clique.length,9);
  assert.equal(proof.lookback.history,null);
  assert.deepEqual(data.chosen,[0,1]);
  assert.deepEqual(data.report.control.signals,proof.menu.signals);
});

test("stretch the clock sequence, inspect a sample, then check the price witness",{skip},async()=>{
  const {el,click}=await view();
  assert.match(el("h1").textContent,/No fixed window/);
  assert.match(el("#point").textContent,/Opposite/);
  assert.match(el("#total").textContent,/32 matched/);
  click("#million");
  assert.match(el("#total").textContent,/1,000,008/);
  click("#once");
  assert.match(el("#total").textContent,/9 matched/);
  el("#wave").onkeydown({key:"Home",preventDefault(){}});
  assert.match(el("#cursor").textContent,/Repeated/);
  click("#next");
  assert.match(el("#cursor").textContent,/7 before/);
  click("#view-cost");
  assert.match(el(".explain").textContent,/i_rd/);
  assert.doesNotMatch(el("#wave").innerHTML,/NaN|undefined|Infinity/);
  click("#prev");
  assert.match(el("#point").textContent,/i_rd/);
});

test("the selected clock, labels and nine FIFO samples fit together on small screens",{skip},async()=>{
  const {el}=await view();
  const plot=el("#wave");
  for(const pixels of [292,356,480,694,940]) {
    Object.defineProperty(plot,"clientWidth",{configurable:true,value:pixels});
    for(const key of ["Home","End"]){
      plot.onkeydown({key,preventDefault(){}});
      const svg=plot.querySelector("svg");
      const viewBox=(svg.getAttribute("viewBox")||svg.getAttribute("viewbox")).split(" ").map(Number);
      assert.equal(viewBox[2],pixels);
      assert.match(svg.textContent,/A · o_fill/);
      const cells=svg.querySelectorAll("[data-pick]");
      assert.equal(cells.length,9);
      for(const cell of cells){
        const start=Number(cell.getAttribute("x")),size=Number(cell.getAttribute("width"));
        assert.ok(start>=82 && start+size<=pixels && size>=22);
      }
      assert.equal(el("#cursor").textContent,key==="Home"?"Repeated clock":"Final sample");
    }
  }
});

test("every pair has an opposed exit and a distinct memory lower bound",{skip},async()=>{
  const {el,click}=await view();
  click("#view-memory");
  const select=Object.getPrototypeOf(el("#qA"));
  if(!Object.getOwnPropertyDescriptor(select,"value").set){
    Object.defineProperty(select,"value",{
      get(){return this.querySelector("option[selected]")?.value??this.querySelector("option")?.value??"";},
      set(v){for(const opt of this.querySelectorAll("option"))opt.toggleAttribute("selected",opt.value===String(v));},
      configurable:true
    });
  }
  for(let a=0;a<9;a++)for(let b=0;b<9;b++)if(a!==b){
    for(const [name,v] of [["A",a],["B",b]]){
      const choose=el("#q"+name);choose.value=String(v);choose.onchange();
    }
    assert.equal(el("#qA").value,String(a));
    assert.equal(el("#qB").value,String(b));
    assert.match(el("#point").textContent,/Opposite/);
    assert.doesNotMatch(el("#wave").innerHTML,/NaN|undefined|Infinity/);
  }
});

test("the real FIFO monitor fills, refuses a ninth write and resets",{skip},async()=>{
  const {el,click,saved,document}=await view();
  click("#view-step");
  for(let i=0;i<9;i++){
    const key=Array.from(document.querySelectorAll(".pick")).find(b=>b.textContent.includes("i_rd=0  i_wr=1"));
    assert.ok(key);
    key.click();
    assert.equal(el("tbody tr:last-child td:nth-child(4)").textContent,i===8?"1":"0");
  }
  click("#undo");
  assert.equal(document.querySelectorAll("tbody tr").length,8);
  click("#reset");
  assert.match(el("tbody").textContent,/Reset complete/);
  click("#view-files");
  assert.match(el("pre").textContent,/module ww_monitor/);
  Array.from(document.querySelectorAll(".files button")).find(b=>b.textContent.includes("monitor.sv")).click();
  assert.equal(createHash("sha256").update(await saved[0].text()).digest("hex"),data.downloads["monitor.sv"].sha);
});
