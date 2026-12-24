import test from "node:test";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {existsSync,readFileSync} from "node:fs";
import {resolve} from "node:path";
import {fileURLToPath,pathToFileURL} from "node:url";
import vm from "node:vm";

const root=fileURLToPath(new URL("../",import.meta.url));
const read=path=>readFileSync(resolve(root,path),"utf8");
const html=read("docs/state.html");
const js=html.split("<script>")[1].split("</script>")[0];
const lab=JSON.parse(html.split('id="experiment">')[1].split("</script>")[0]);
const {traces,cut,delay}=lab.simulation;
const hash=d=>createHash("sha256").update(d).digest("hex");
const library=resolve(root,process.env.WW_DOM||"build/dev/linkedom.mjs");
const skip=existsSync(library)?false:"make test-ui installs the approved DOM fixture";

async function page(){
  assert.equal(hash(readFileSync(library)),"0f4d0c736eac11c98c1d7b7a041a0c36c8d5aa706dfeae64d84747d8b333f3d3");
  const {parseHTML}=await import(pathToFileURL(library));
  const {document}=parseHTML(html);
  const saved=[];
  new vm.Script(js,{filename:"state.js"}).runInContext(vm.createContext({
    document,Blob,atob,Uint8Array,console,
    URL:{createObjectURL(blob){saved.push(blob);return "blob:lab"},revokeObjectURL(){}},
    setTimeout(){}
  }));
  const el=q=>{const x=document.querySelector(q);assert.ok(x,"Expected "+q);return x};
  const all=q=>Array.from(document.querySelectorAll(q));
  const click=q=>el(q).click();
  function move(q,value){const x=el(q);x.value=String(value);x.oninput()}
  const select=(n,i)=>all('input[name="trace-'+n+'"]')[i].onchange();
  return {el,all,click,move,select,saved};
}

test("archive, monitor, traces and script policy match their recorded inputs",()=>{
  assert.equal(js,read("src/wirewitness/static/state.js"));
  assert.equal(hash(Buffer.from(lab.archive,"base64")),lab.sha256);
  assert.deepEqual(lab.simulation,JSON.parse(read("integration/axil_write/six.json")));
  assert.equal(hash(lab.monitor),lab.simulation.sha256["monitor.sv"]);
  const inputs=JSON.parse(read("docs/evidence/axi-spacing.json")).inputs;
  assert.equal(inputs["monitor.sv"],hash(lab.monitor));
  assert.equal(inputs["closed.ww"],lab.transcript);
  assert.ok(html.includes("script-src 'sha256-"+createHash("sha256").update(js).digest("base64")+"'"));
  assert.equal(html.match(/<script\b/g).length,2);
  assert.doesNotMatch(html,/connect-src|<script[^>]+src=|@(?:app|policy|payload|licenses)@/);
  assert.deepEqual(traces.map(v=>v.code[cut]),[0,1,2,3,4,5]);
  assert.equal(new Set(traces.map(v=>v.response)).size,6);
  const columns=["s_axil_awready","s_axil_wready","reg_wr_en","s_axil_awvalid",
                 "s_axil_wvalid","s_axil_bvalid","s_axil_bready"];
  assert.equal(Object.values(lab.simulation.fixed_payload_msb_first).join("").length+columns.length,78);
  for(const key of [...columns,"ww_valid"]) {
    assert.equal(new Set(traces.map(v=>v.signals[key].slice(cut))).size,1);
  }
});

test("the lost high bit and both collisions can be explored without changing the traces",{skip},async()=>{
  const {el,all,click}=await page();
  assert.equal(all(".entry").length,6);
  assert.equal(el("#collision").textContent,"B and F both read 01");
  assert.match(el("#explanation").textContent,/Only F .* at 5.* differ at 9/);
  assert.match(el("#decision").textContent,/Run B .* ruled out at sample 5.*Run F .* confirmed at sample 6/);
  assert.equal(all(".selected .masked").length,2);
  const plot=el("#signals").innerHTML;
  click("#three");
  assert.equal(all(".masked").length,0);
  assert.equal(el("#signals").innerHTML,plot);
  assert.equal(el("#collision").textContent,"Six distinct codes");
  click("#two");
  click("#find");
  assert.equal(el("#collision").textContent,"A and E both read 00");
  click("#find");
  assert.equal(el("#collision").textContent,"B and F both read 01");
  click("#jump");assert.equal(el("#cursor").value,"5");
  click("#jump");assert.equal(el("#cursor").value,"9");
  click("#source");assert.equal(el("#cursor").value,"5");
  click("#due");assert.equal(el("#cursor").value,"9");
});

test("all fifteen pairs and every pre-edge sample track the compiled Icarus fixture",{skip},async()=>{
  const {el,all,select,move,click}=await page();
  click("#more");
  assert.equal(all(".trace").length,13);
  for(let a=0;a<6;a++) for(let b=a+1;b<6;b++){
    select(0,a);select(1,b);
    const [x,y]=[a,b].map(k=>traces[k].signals);
    const first=Array.from(x.ww_alarm).findIndex((c,j)=>c!==y.ww_alarm[j]);
    assert.equal(Number(el("#cursor").value),first);
    assert.equal(el("#left-run").textContent,"Run "+"ABCDEF"[a]);
    assert.equal(el("#right-run").textContent,"Run "+"ABCDEF"[b]);
    const rows=all(".trace");
    for(let j=0;j<10;j++){
      move("#cursor",j);
      assert.equal(el("#current").textContent,"Sample "+j);
      assert.equal(el('#ticks [aria-pressed="true"]').textContent,String(j));
      for(const row of rows){
        const name=row.querySelector(".name").title;
        assert.equal(row.querySelector(".values").textContent,x[name][j]+y[name][j],name);
      }
      const source=j<cut?j:j-delay;
      assert.ok(el("#commands").textContent.includes("--at "+source));
      assert.ok(el("#commands").textContent.includes("--tap-bus "+"ABCDEF"[b]+".probe"));
    }
  }
  click("#more");assert.equal(all(".trace").length,5);
  select(1,4);
  assert.equal(el("#left-run").textContent,"Run F");
  assert.equal(el("#right-run").textContent,"Run E");
});

test("analytical delays and observed implementation costs stay distinct",{skip},async()=>{
  const {el,all,move,click}=await page();
  const runs=JSON.parse(read("benchmarks/residual/pulse-results.json")).profiles;
  for(const [d,states,bits] of [[1,"2",1],[4,"6",3],[64,"55,315,679,788",36],
      [128,"2,329,656,394,758,689,636,371",71]]){
    move("#lag",d);
    assert.ok(el("#minimum").textContent.startsWith(bits+" data bit"));
    assert.equal(el("#count").textContent,states+" distinct states");
    if(d>=64){
      const rows=all("#costs tr");
      assert.equal(rows.length,4);
      for (const row of rows){
        const n=Array.from(row.querySelectorAll("td"),c=>Number(c.textContent));
        const r=runs["d"+d+"cap"+n[0]];
        assert.deepEqual(n,[r.cap,r.data_bits,r.mapping.ff,r.mapping.lut4,r.routes[0].logic_cells]);
      }
    }
  }
  click("#d64");assert.equal(el("#lag").value,"64");
  click("#d128");assert.equal(el("#lag").value,"128");
  assert.equal(el("#cursor").value,"9");
  assert.match(el("#savings").textContent,/9 registers.*718 extra/);
});

test("downloads return the exact replay, sampled VCD and actual hardware",{skip},async()=>{
  const {click,saved}=await page();
  for(const q of ["#get-zip","#archive","#get-vcd","#rtl"]) click(q);
  assert.equal(saved.length,4);
  for (const archive of saved.slice(0,2)) assert.equal(hash(Buffer.from(await archive.arrayBuffer())),lab.sha256);
  assert.equal(await saved[2].text(),lab.waveform);
  assert.equal(await saved[3].text(),lab.monitor);
});

test("both replay commands use the extracted Linux launcher and one archive directory",{skip},async()=>{
  const {el}=await page();
  const cmd=el("#commands").textContent;
  assert.ok(cmd.startsWith("./ww horizon axi-traces/project/payload.json"));
  assert.ok(cmd.includes("--replay axi-traces/evidence"));
  assert.ok(cmd.includes("./ww scan axi-traces/project/payload.json axi-traces/six.vcd"));
  assert.ok(cmd.includes("--from-horizon axi-traces/evidence"));
});
