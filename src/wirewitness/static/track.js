"use strict";
(() => {
const $ = selector => document.querySelector(selector);
const D = JSON.parse($("#experiment").textContent);
const R = D.report, C = R.control, L = D.look, M = R.memory;
const fmt = x => Number(x).toLocaleString("en-US");
const esc = s => String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const code = s => `<code>${esc(s)}</code>`;
const cycle = L?.cycle.length || 0;
const machine = !!D.table.length;
const views = [
  ...(L?.exit.length ? [["window","Lookback"]] : []),
  ...(L?.clique.length>1 ? [["memory","Memory"]] : []),
  ...(R.traces.collision ? [["cost","Probe cost"]] : []),
  ...(machine ? [["step","Transitions"]] : []),
  ["files","Export"]
];
let page = views[0][0], selected = 0, repeats = 24;
let a = L?.clique[0], b = L?.clique[1];
const reasons = new Map((L?.pairs||[]).map(([p,q,x,y])=>[p+","+q,[x,y]]));

const color = ["#ff947e","#75e4c9"];
const labels = ["A","B"];
const signal = (edge,pin)=>+D.moves[edge][1][pin];
const measure = (name,value)=>`<div><dt>${esc(name)}</dt><dd>${esc(value)}</dd></div>`;

// Prefer a retained contiguous state bus whose values are unique on all
// rows. Otherwise the control-state labels are table IDs, never bit values.
function stateField(){
  const buses = new Map();
  C.registers.forEach((label,k)=>{
    const m=label.match(/^([a-zA-Z_$][\w.$]*)\[(\d+)\]$/);
    if(m && +m[2]<12){
      if(!buses.has(m[1]))buses.set(m[1],[]);
      buses.get(m[1])[+m[2]]=k;
    }
  });
  for(const [name,idx] of /*state-order*/buses){
    if(idx.filter(Number.isInteger).length!==idx.length)continue;
    const nums=D.states.map(row=>idx.reduce((total,k,j)=>total+(+row[k])*2**j,0));
    if(new Set(nums).size===D.states.length && Math.max(...nums)===nums.length-1 && nums.length<=17)
      return {name,nums,levels:true};
  }
  return {name:"State",nums:D.states.map((_,i)=>i),levels:false};
}
const field=stateField();
const stateName = q => field.levels ? field.name+" "+field.nums[q] : "S"+q;
const netlist = pins=>pins.length ? pins.map(i=>code(C.signals[i])).join(", ") : "no data pins";
const expression=code(R.event);
const title = !machine ? "Even the complete history is ambiguous" :
 cycle ? "No fixed window is enough" :
 M.states===1 ? "The current sample is enough" : "What does the monitor have to remember?";
const summary = !machine ? `Two executions agree on every offered channel from reset and disagree on ${expression}.` :
 `Determine ${expression} at every clock using ${netlist(D.chosen)}. ${cycle ? "Keep the observer running from reset." : "Sample immediately before the rising edge."}`;
const badge = (n,text)=>`<span class="badge ${n}">${esc(text)}</span>`;
$("#project").innerHTML=code(R.top)+`<span class="event muted">Continuous observer</span>`;
$("#intro").innerHTML=`<div><h1>${esc(title)}</h1><p>${summary}</p></div>
  <dl class="metrics">${measure("Probe cost",R.cost??"Hidden")}${measure("Control states",C.reachable_states)}
  ${M?measure("Monitor states",M.states):measure("Moves",C.transitions)}</dl>`;
$("nav").innerHTML=views.map(([key,name])=>`<button type="button" id="view-${key}">${esc(name)}</button>`).join("");
for(const [key] of views) $("#view-"+key).onclick=()=>{page=key;screen()};
document.title="WireWitness · "+R.top+" · Continuous observer";

function opposed(){
  if(page==="cost"){
    const [x,y]=R.traces.collision.paths;
    return x.moves.map((e,i)=>[e,y.moves[i]]);
  }
  if(page==="window"){
    const pairs=[...L.cycle,...L.exit];
    return D.moves[pairs.at(-1)[0]][2]?pairs:pairs.map(([x,y])=>[y,x]);
  }
  const pairs=[];
  let i=a,j=b;
  while(pairs.length<=reasons.size){
    const pair=reasons.get(i+","+j);
    if(!pair)break;
    pairs.push(pair);
    const [x,y]=pair.map(e=>D.moves[e]);
    if(x[2]!==y[2])break;
    i=x[3]; j=y[3];
  }
  return pairs;
}

function controls(){
  if(page==="memory"){
    const selection = (key,value)=>`<label for="q${key}" class="${key.toLowerCase()}">${key}</label>
      <select id="q${key}">${L.clique.map(i=>`<option value="${i}" ${i===value?"selected":""}>${esc(stateName(i))}</option>`).join("")}</select>`;
    return `<div><h2>Which states must stay distinct?</h2><p>Choose any two. The same future readings eventually require opposite answers.</p></div>
      <div class="controls">${selection("A",a)}${selection("B",b)}</div>`;
  }
  if(page==="cost"){
    return `<div><h2>Where does the original trace lose information?</h2>
      <p>${machine?"Only the original probes agree here. Inspect the added signals for a difference.":"Even offering the full menu leaves both outcomes possible."}</p></div>`;
  }
  if(!cycle)return `<div><h2>Why a shorter window fails</h2><p>The longest ambiguous suffix has ${fmt(L.exit.length)} matched samples.</p></div>`;
  return `<div><h2>Stretch the matching history</h2>
    <p>Repeat the highlighted ${cycle===1?"clock":"sequence"}. The probes still agree when the event splits.</p></div>
    <div class="controls"><label for="loops">Repeats</label>
    <input type="number" id="loops" min="1" max="1000000" value="${repeats}">
    <button id="once">1×</button><button id="million">1,000,000×</button></div>`;
}

let rows=[], pins=[], loopCount=0;
const short = (s,n=14)=>s.length>n?"…"+s.slice(-n+1):s;
function draw(){
  // Keep the labels and the selected edge visible together. Page through long
  // histories with the cursor rather than making the labels scroll away.
  const outer=$("#wave"), width=outer.clientWidth||910;
  const total=rows.length, narrow=width<550;
  const pad=narrow?82:142, inset=narrow?6:16;
  const digits=Math.max(String(total).length,String(D.states.length).length);
  const min=narrow?Math.max(22,8+7*(digits+1)):Math.max(48,14+8*(digits+1));
  const capacity=Math.max(1,Math.min(21,Math.floor((width-pad-inset)/min)));
  const start=Math.min(Math.max(selected-Math.floor(capacity/2),0),Math.max(0,total-capacity));
  const group=rows.slice(start,start+capacity), n=group.length;
  const step=Math.min(232,Math.max(min,(width-pad-inset)/n)), right=pad+step*n;
  const height=70+(pins.length+4)*44+8;
  const center=i=>pad+(i+.5)*step;
  const text=(x,y,t,fill="#bdbdc6",anchor="middle",extra="")=>
    `<text x="${x}" y="${y}" fill="${fill}" text-anchor="${anchor}" ${extra}>${esc(t)}</text>`;
  const rect=(x,y,w,h,fill)=>`<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${fill}"/>`;
  const line=(x1,y1,x2,y2,stroke)=>`<path d="M${x1} ${y1}L${x2} ${y2}" stroke="${stroke}"/>`;
  const path=(d,stroke,extra="")=>`<path d="${d}" fill="none" stroke="${stroke}" stroke-width="2.2" stroke-linejoin="round" ${extra}/>`;
  const items=[];
  items.push(text(inset,29,"SAMPLE","#a4a5ae","start"));
  for(let i=0;i<n;i++){
    const t=i+start, x=pad+i*step;
    const loop=t<loopCount;
    if(loop)items.push(rect(x,0,step,height,"#29231b"));
    if(t===selected)items.push(rect(x,0,step,height,"#263136"));
    items.push(line(x,0,x,height,"#333338"));
    const stamp=loop?(loopCount===1?(step<35?"L":"Loop"):"L"+(t+1)):(t===total-1?(step<43?"0":"Final"):"−"+(total-1-t));
    items.push(text(center(i),29,stamp,t===selected?"#fff":loop?"#f6c679":"#aaaab4"));
  }
  items.push(line(right,0,right,height,"#333338"));
  let y=67;
  function label(name,shade){
    items.push(line(0,y-22,right,y-22,"#27272b"));
    items.push(text(inset,y+5,short(name,narrow?10:14),shade,"start"));
  }
  function wire(name,values,shade){
    label(name,shade);
    const d=values.map((v,i)=>{
      const target=y+(v?-11:11),end=pad+step*(i+1);
      return `${i?"V"+target:"M"+pad+" "+target}H${end}`;
    }).join("");
    items.push(path(d,shade));
    values.forEach((v,i)=>items.push(text(center(i),y+5,v,shade)));
    y+=44;
  }
  for(const k of pins){
    const split=group.some(([x,y])=>signal(x,k)!==signal(y,k));
    if(!split)wire(C.signals[k],group.map(r=>signal(r[0],k)),"#e8e8eb");
    else{
      label(C.signals[k],"#f6c679");
      group.forEach(([x,z],i)=>{
        const delta=Math.min(11,step/4);
        items.push(text(center(i)-delta,y+5,signal(x,k),color[0]));
        items.push(text(center(i)+delta,y+5,signal(z,k),color[1]));
      });
      y+=44;
    }
  }
  for(let side=0;side<2;side++){
    const shade=color[side];
    label(labels[side]+" · "+field.name,shade);
    group.forEach((r,i)=>{
      const left=pad+i*step,end=left+step;
      const num=field.nums[D.moves[r[side]][0]];
      items.push(path(`M${left} ${y}l5 -13H${end-5}L${end} ${y}l-5 13H${left+5}Z`,shade));
      items.push(text(center(i),y+5,field.levels?num:"S"+num,shade));
    });
    y+=44;
  }
  wire("A · event",group.map(r=>D.moves[r[0]][2]),color[0]);
  wire("B · event",group.map(r=>D.moves[r[1]][2]),color[1]);
  const active=selected-start;
  items.push(line(pad+active*step,0,pad+active*step,height,"#f4f4f6"));
  items.push(line(pad+(active+1)*step,0,pad+(active+1)*step,height,"#f4f4f6"));
  group.forEach((_,i)=>items.push(`<rect data-pick="${start+i}" x="${pad+i*step}" width="${step}" height="${height}" class="hit"/>`));
  outer.innerHTML=`<svg viewBox="0 0 ${width} ${height}" class="${narrow?"small":""}" role="img" aria-label="Synchronized pre-edge traces. Use the sample controls for exact values.">${items.join("")}</svg>`;
  for(const pick of outer.querySelectorAll("[data-pick]"))pick.onclick=()=>seek(Number(pick.dataset.pick));

}
function inspect(){
  const r=rows[selected], pair=r.map(i=>D.moves[i]), isFinal=selected===rows.length-1;
  const shown=!machine?C.signals.map((_,k)=>k):page==="cost"?[...new Set([...D.free,...D.chosen])]:D.chosen;
  const facts= (key,vals)=>`<div class="readout"><code>${esc(key)}</code>
    <div class="answers mono"><span class="a">${esc(vals[0])}</span><span class="b">${esc(vals[1])}</span></div></div>`;
  const lanes=pair.map((edge,i)=>{
    const n=field.nums[edge[0]];
    const slots=field.levels?Array.from({length:C.reachable_states-1},(_,j)=>`<div class="slot ${j<C.reachable_states-1-n?"":"filled"}"></div>`).join(""):"";
    return `<div class="${i?"b":"a"}"><div class="badge">Run ${labels[i]}</div>
      ${slots?`<div class="stack" aria-hidden="true">${slots}</div>`:""}<div class="word mono">${esc(field.levels?n+" / "+(C.reachable_states-1):"S"+n)}</div></div>`;
  }).join("");
  const split=pair[0][2]!==pair[1][2];
  $("#point").innerHTML=`<div><div class="eyebrow">${isFinal?"FINAL SAMPLE":selected<loopCount?"REPEATED STEP":"PRE-EDGE VALUES"}</div>
    <h2>${split?"Opposite outcomes":pair[0][0]===pair[1][0]?"Same control state":"Different control states"}</h2>
    <p>${field.levels?esc(field.name)+" before the edge":"Reachable state IDs before the edge"}</p></div>
    <div class="lanes">${lanes}</div>
    <div class="details">${shown.map(k=>facts(C.signals[k],r.map(e=>signal(e,k)))).join("")}
    ${facts("Event",pair.map(e=>e[2]))}</div>`;
  $("#cursor").textContent=selected<loopCount?"Repeated clock":isFinal?"Final sample":fmt(rows.length-selected-1)+" before final";
  $("#prev").disabled=selected===0;
  $("#next").disabled=isFinal;
}
function seek(index){
  selected=Math.max(0,Math.min(rows.length-1,index));
  draw();inspect();
}
function updateCount(){
  const total=rows.length+(repeats-1)*loopCount;
  $("#total").textContent=fmt(total)+" matched "+(total===1?"sample":"samples");
  if(loopCount)$("#repeatText").textContent="Gold span × "+fmt(repeats)+" · "+fmt(total)+" clocks in full";
}

function exploration(){
  rows=opposed();
  loopCount=page==="window"?cycle:0;
  const paid=page==="cost";
  const more=paid?D.chosen.filter(k=>!D.free.includes(k)):[];
  const shown=!machine ? C.signals.map((_,k)=>k) : paid?[...more,...D.free]:D.chosen;
  pins=shown.slice(0,6);
  const detail=page==="memory" ?
    `If a monitor ever used the same memory for these two histories, this continuation would force it to give one answer for two opposite events. All ${L.clique.length} states in the selector are pairwise distinguishable. ${M.minimal_for_pins?"The monitor meets that lower bound.":"The monitor uses "+M.states+" states. A smaller encoding may exist."}` :
    paid ? (machine?`The measured signals ${netlist(D.free)} match from reset. ${more.length?"The added pins "+netlist(more)+" separate these runs.":""} Every exact monitor must distinguish this pair. The bundle contains ${R.collisions} price witness pair${R.collisions===1?"":"s"}.`:
      "Both runs begin at reset. Even an unlimited amount of memory cannot distinguish these histories from the offered readings.") :
    cycle ? `Both control states are reachable. A matched cycle returns to the same pair, so it can repeat indefinitely. The next ${L.exit.length} sample${L.exit.length===1?"":"s"} still lead to opposite event bits. A monitor running since reset can remember which history it saw.` :
    `The last ${fmt(L.exit.length)} samples can agree while the event differs. With ${fmt(L.exit.length+1)} samples, no such ambiguity remains for these pins.`;
  $("#scene").innerHTML=`<div class="tools">${controls()}</div>
    <div class="split"><div class="plot">
      <div class="head">${badge("a","Run A")}${badge("b","Run B")}<span id="total" class="tally mono"></span></div>
      <div id="wave" class="scroller" tabindex="0" aria-label="Move between samples with the left and right arrow keys"></div>
      <div class="foot"><div id="repeatText">${shown.length>pins.length?`Showing ${pins.length} of ${shown.length} pins`:"Pre-edge samples"}</div>
      <div class="controls"><button id="prev" aria-label="Previous sample">←</button><output id="cursor"></output><button id="next" aria-label="Next sample">→</button></div></div>
    </div><aside id="point" aria-live="polite"></aside></div>
    <p class="explain">${detail}</p>`;
  if(loopCount){
    $("#loops").oninput=()=>{
      const n=Number($("#loops").value);
      if(Number.isInteger(n)&&n>=1&&n<=1000000){repeats=n;updateCount()}
    };
    $("#loops").onchange=()=>{$("#loops").value=String(repeats)};
    for(const [id,n] of [["once",1],["million",1000000]]) $("#"+id).onclick=()=>{
      repeats=n;$("#loops").value=String(n);updateCount();
    };
  }
  if(page==="memory"){
    function swap(which){
      const old=which==="A"?a:b;
      if(which==="A"){a=Number($("#qA").value);if(a===b)b=old}
      else {b=Number($("#qB").value);if(a===b)a=old}
      exploration();
      $("#q"+which).focus();
    }
    $("#qA").onchange=()=>swap("A");
    $("#qB").onchange=()=>swap("B");
  }
  $("#prev").onclick=()=>seek(selected-1);
  $("#next").onclick=()=>seek(selected+1);
  $("#wave").onkeydown=e=>{
    const target={ArrowLeft:selected-1,ArrowRight:selected+1,Home:0,End:rows.length-1};
    if(Object.hasOwn(target,e.key)){e.preventDefault();seek(target[e.key])}
  };
  seek(rows.length-1);updateCount();
}
let inputHistory=[];
function transition(){
  const m=inputHistory.length?inputHistory.at(-1).after:0;
  const active=D.table[m];
  const values=Object.keys(active).sort();
  const name=pattern=>pattern?D.chosen.map((k,j)=>C.signals[k]+"="+pattern[j]).join("  "):"No data pins";
  const choices=values.map((pattern,j)=>`<button id="pick${j}" class="pick">
    <code>${esc(name(pattern))}</code><span class="mono ${active[pattern][0]?"a":"b"}">${active[pattern][0]?"Event":"Clear"} → M${active[pattern][1]}</span></button>`).join("");
  const list=inputHistory.slice(-10).map((row,j)=>
    `<tr><td>${j+Math.max(0,inputHistory.length-10)}</td><td>M${row.before}</td><td>${esc(name(row.word))}</td>
      <td class="${row.out?"a":"b"}">${row.out}</td><td>M${row.after}</td></tr>`).join("");
  $("#scene").innerHTML=`<div class="tools"><div><h2>Step through the monitor</h2>
     <p>Choose an input word. Inspect the pre-edge decision and the next memory state.</p></div>
     <div class="controls"><button id="undo" ${inputHistory.length?"":"disabled"}>Back one clock</button><button id="reset">Reset</button></div></div>
     <div class="split steps"><div class="history"><table class="mono"><thead><tr><th>Clock</th><th>Before</th><th>Inputs</th><th>Event</th><th>After</th></tr></thead>
       <tbody>${list||'<tr><td colspan="5" class="muted">Reset complete. Choose a transition to start.</td></tr>'}</tbody></table></div>
       <aside class="stepper"><div class="eyebrow">MONITOR STATE</div><h2 class="mono" aria-live="polite">M${m} · Clock ${fmt(inputHistory.length)}</h2>
       <div class="files">${choices||"<p>No defined continuation from this state.</p>"}</div></aside></div>
     <p class="explain">These choices come from the generated monitor table. Some can be enabled only by merged states. The table shows the last ten clocks. Simulate the DUT separately to check a specific input history.</p>`;
  values.forEach((pattern,j)=>$("#pick"+j).onclick=()=>{
    const [out,after]=active[pattern];
    inputHistory.push({before:m,word:pattern,out,after});
    transition();
    $("#pick"+Math.min(j,Object.keys(D.table[after]).length-1))?.focus();
  });
  $("#reset").onclick=()=>{inputHistory=[];transition();$("#reset").focus()};
  $("#undo").onclick=()=>{inputHistory.pop();transition();$("#undo").focus()};
}

function files(){
  const names=Object.keys(D.downloads).sort();
  const text=key=>new TextDecoder().decode(Uint8Array.from(atob(D.downloads[key].data),c=>c.charCodeAt(0)));
  const target=machine?"monitor.sv":"track.json";
  const limits=R.assume.length?" Assume "+R.assume.map(esc).join(" and ")+".":"";
  const data=D.downloads[target].data?text(target):"Open this file in the original bundle.";
  $("#scene").innerHTML=`<div class="tools"><div><h2>Download the checked artifacts</h2>
    <p>${C.register_bits} of ${C.total_register_bits} register bits in the control model · ${fmt(C.transitions)} moves · ${fmt(R.questions)} Rattle obligations</p></div></div>
    <div class="hardware"><pre tabindex="0" aria-label="${target}"></pre><div class="files">
    ${names.map((key,j)=>`<button id="save${j}" ${D.downloads[key].data?"":"disabled"}><code>${esc(key)}</code><small>${D.downloads[key].data?fmt(D.downloads[key].bytes)+" B ↓":"In bundle"}</small></button>`).join("")}
    <p>Assert ${code(R.reset.signal)} ${R.reset.active?"high":"low"} /*clear-style*/ Use every clock thereafter.${limits}</p>
    <p>Rattle checks the circuit obligations. The host connects them to the HDL and checks the graph evidence. Run <code>ww track PROJECT --replay BUNDLE</code> on the full bundle to reproduce the checks.</p>
    <div class="eyebrow">TRACK.JSON · SHA256</div><code class="hash">${esc(D.downloads["track.json"].sha)}</code>
    </div></div>`;
  $("pre").textContent=data;
  names.forEach((key,j)=>$("#save"+j).onclick=()=>{
    const bytes=Uint8Array.from(atob(D.downloads[key].data),c=>c.charCodeAt(0));
    const url=URL.createObjectURL(new Blob([bytes],{type:"application/octet-stream"}));
    const anchor=document.createElement("a");anchor.href=url;anchor.download=key;
    document.body.append(anchor);anchor.click();anchor.remove();
    setTimeout(()=>URL.revokeObjectURL(url),2000);
  });
}
function screen(){
  for(const [key] of views){
    const tab=$("#view-"+key);
    if(page===key)tab.setAttribute("aria-current","page");
    else tab.removeAttribute("aria-current");
  }
  if(page==="step")transition();
  else if(page==="files")files();
  else exploration();
}
screen();
if(typeof window!=="undefined")window.addEventListener("resize",()=>{
  if($("#wave"))draw();
});
})();
