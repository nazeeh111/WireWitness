"use strict";
(() => {
const $ = selector => document.querySelector(selector);
const $$ = selector => [...document.querySelectorAll(selector)];
const cases = JSON.parse($("#experiment").textContent).cases;
const esc = x => String(x).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const word = (x,w) => w ? x.toString(2).padStart(w,"0") : "";
const unique = xs => [...new Set(xs)].sort((a,b)=>a-b);
const noun = (n,s) => n+" "+s+(n===1?"":"s");
const tag = (k,v) => '<div><dt>'+k+'</dt><dd>'+esc(v)+'</dd></div>';
const show = s => '<code>'+esc(s||"∅")+'</code>';
// Find a smallest subset of hidden positions that establishes this row's answer.
// Each alternative answer must differ on at least one restored pin.
function recover(differences){
  const count=x=>{let n=0;while(x){x&=x-1;n++}return n};
  const masks=unique(differences).sort((a,b)=>count(a)-count(b));
  let best=masks.reduce((a,b)=>a|b,0);
  const seen=new Set();
  function visit(mask){
    if(seen.has(mask)||count(mask)>=count(best))return;
    seen.add(mask);
    const miss=masks.find(d=>!(d&mask));
    if(!miss){best=mask;return}
    for(let x=miss;x;x&=x-1)visit(mask|(x&-x));
  }
  visit(0);
  return best;
}
const bit = (w,j) => 1<<(w-1-j);
const labels = (n,base) => Array.from({length:n},(_,i)=>base+"["+(n-i-1)+"]");
let C, enc, view="path", mode="code", hidden=0, capture=true, selected=0;
let left=0, right=1, file="channel.sv";
function start(i){
  C=cases[i]; enc=new Map(C.encoder); hidden=0; mode="code"; view=C.hidden?"bound":"path";
  left=0;right=1;file=C.hidden?"channel.json":"channel.sv";
  capture=!!C.samples.length;
  selected=capture ? Math.max(0,C.samples.findIndex(s=>s[0]===33)) : Math.max(0,C.rows.findIndex(s=>s[2]));
  document.title="WireWitness · "+C.top+" · Observation channel";
  $("#project").innerHTML=cases.length>1
    ? '<select id="cases" aria-label="Channel example">'+cases.map((d,k)=>`<option value="${k}" ${k===i?"selected":""}>${esc(d.label)}</option>`).join("")+'</select>'
    : show(C.top)+'<span class="event muted">Observation channel</span>';
  if($("#cases"))$("#cases").onchange=()=>{start(Number($("#cases").value));$("#cases").focus()};
  const title=C.hidden?"Even the full sender word leaves a conflict":
    noun(C.events.length,"event")+" over "+noun(C.width,"wire");
  const domain={reachable:"after reset",any:"from arbitrary state",reset:"on the first active sample"}[C.start];
  const about=C.hidden?"Two legal samples need different answers despite identical pins.":
    C.samples.length?"A PicoRV32 load or store can wait a clock. See what changes when the bus accepts it.":
    cases.length>1?"Observe a skid buffer "+domain+". Track the spill and refill signals on the same clock.":
    "Detect the requested event bits "+domain+" using only the message and receiver inputs.";
  const facts=C.hidden?tag("Pair", "Hidden"):tag("Raw wires",C.raw.length)+tag("Encoded",C.width)+tag("Sender words",C.encoder.length);
  $("#intro").innerHTML=`<div><h1>${title}</h1><p>${esc(about)}</p></div><dl class="metrics">${facts}</dl>`;
  const tabs=[...(!C.hidden?[["path","Signal path"]]:[]),["bound",C.hidden?"Conflict":"Minimum width"],["rtl","Evidence & RTL"]];
  $("nav").innerHTML=tabs.map(([k,v])=>`<button data-view="${k}">${v}</button>`).join("");
  $$("[data-view]").forEach(b=>b.onclick=()=>{view=b.dataset.view;screen()});
  screen();
}
function restore(id){
  screen();
  if(id)$("#"+id)?.focus({preventScroll:true});
}
function points(){
  return capture?C.samples:C.rows.map(([x,y,e],i)=>[i+1,x,y,e,enc.get(x)]);
}
function move(i,id){
  selected=Math.max(0,Math.min(i,points().length-1));
  restore(id);
}
function frame(){
  const set=points();
  const [step,x,y,e]=set[selected];
  const pins=mode==="code"?labels(C.width,"code"):C.raw.map(i=>C.sender[i]);
  const W=pins.length;
  const message=s=>mode==="code"?enc.get(s):
    C.raw.reduce((v,i)=>2*v+Number(!!(s&bit(C.sender.length,i))),0);
  const tx=message(x);
  const known=((1<<W)-1)^hidden;
  const fits=C.rows.filter(([s,t])=>t===y && ((message(s)^tx)&known)===0);
  const answers=unique(fits.map(a=>a[2]));
  const possible=C.events.map((_,k)=>new Set(answers.map(v=>Number(!!(v&bit(C.events.length,k))))));
  const result=possible.map(s=>s.size===1?[...s][0]:"?").join("");
  const wire=word(tx,W).split("").map((v,i)=>hidden&bit(W,i)?"?":v).join("");
  const seen=word(y,C.side.length), data=word(x,C.sender.length);
  const where=capture?"Clock "+step:"Sample "+step;
  const list=(names,values)=>names.map((name,k)=>`<div class="pin"><code>${esc(name)}</code><b>${values[k]}</b></div>`).join("");
  const lines=pins.map((p,k)=>{
    const off=wire[k]==="?";
    return `<button id="wire${k}" class="wire${off?" off":""}" aria-pressed="${!off}" title="${off?"Restore":"Hide"} ${esc(p)}" aria-label="${off?"Restore":"Hide"} ${esc(p)}" data-wire="${k}">
      <span>${esc(p)}</span><span class="run"><i></i><b>${wire[k]}</b><i></i></span></button>`;
  }).join("");
  const fix=recover(fits.filter(s=>s[2]!==e).map(s=>message(s[0])^tx));
  const restoreNames=pins.filter((_,k)=>fix&bit(W,k));
  const verdict=answers.length>1?"Ambiguous":"Determined";
  const callout=answers.length>1
    ? `<span class="gold">The event word could be ${answers.slice(0,5).map(v=>show(word(v,C.events.length))).join(" or ")}${answers.length>5?" and more":""}.</span>`
    : hidden?"All matching samples still agree on the event bits.":"Every legal sample with these received bits gives the same answer.";
  const stepper=`<div class="controls jump"><button aria-label="Previous sample" id="back" ${selected===0?"disabled":""}>←</button>
    <output id="where">${where}</output><button aria-label="Next sample" id="forward" ${selected===set.length-1?"disabled":""}>→</button></div>`;
  const modes=`<div class="controls" aria-label="Channel mode"><button id="coded" aria-pressed="${mode==="code"}">Encoded</button><button id="raw" aria-pressed="${mode==="raw"}">Raw pins</button></div>`;
  const pathTitle=capture?"PicoRV32 data samples":"Legal samples";
  const track=`<div class="topline"><div><h2>${pathTitle}</h2><p>${capture?"Rising edges from simulation. Idle cycles and instruction fetches omitted.":"Select a legal word to inspect its sender and receiver."}</p></div>
    <div class="controls">${C.samples.length?`<button id="sampleMode">${capture?"All "+C.rows.length+" rows":"CPU recording"}</button>`:""}${stepper}</div></div>`;
  const side=C.side.length?list(C.side,seen):'<p>No side inputs.</p>';
  const outputs=C.names.map((name,k)=>`<div class="pin answer ${result[k]==="?"?"gold":result[k]==="1"?"b":"muted"}"><span>${esc(name)}</span><b>${result[k]}</b></div>`).join("");
  const actual=answers.length>1 ? `<p>Selected event word ${show(word(e,C.events.length))}. Sender word ${show(word(fits.find(s=>s[2]!==e)[0],C.sender.length))} gives a different answer with the same visible inputs.</p><button id="repair">Restore ${restoreNames.map(esc).join(" + ")}</button><span class="muted">Fewest wires for this sample</span>`:"";
  $("#scene").innerHTML=`${track}${capture?timeline(set):samples(set)}
    <section class="bus"><div class="unit source"><div class="unithead"><h3>Sender</h3>${show(data)}</div>
      <div class="pinstack">${list(C.sender,data)}</div></div>
    <div class="unit link"><div class="unithead">${modes}${show(wire)}</div>
      <div class="pinstack">${lines||"<p>No crossing wires needed.</p>"}</div>
      <div class="restore">${hidden
        ? `<span class="${answers.length>1?"gold":"b"}" id="instant">${verdict} · <span class="mono">${result}</span></span><button id="restore">Restore all</button>`
        : `<span>${W?"Select a wire to hide it.":"The receiver works alone."}</span><span class="mobileAnswer mono b">${result}</span>`}</div></div>
    <div class="unit sink"><div class="unithead"><h3>Receiver</h3>${show(seen)}</div>
      <div class="pinstack">${side}</div><div class="outputs" id="outputs">${outputs}</div></div>
    </section>
    <section class="verdict" aria-live="polite"><div><h3 class="${answers.length===1?"b":"gold"}" id="verdict">${verdict}</h3><p>${callout}</p>${actual}</div>
      <div class="number"><span>Event bits</span><strong id="answer">${result}</strong></div></section>
    <p class="muted note">${noun(fits.length,"legal row")} compatible with the receiver. Wire edits are local comparisons against the full sample table. They leave the certified hardware unchanged.</p>`;

  $("#back").onclick=()=>move(selected-1,selected>1?"back":"forward");
  $("#forward").onclick=()=>move(selected+1,selected+2<set.length?"forward":"back");
  $("#coded").onclick=()=>{mode="code";hidden=0;restore("coded")};
  $("#raw").onclick=()=>{mode="raw";hidden=0;restore("raw")};
  if($("#repair"))$("#repair").onclick=()=>{hidden&=~fix;restore("wire"+pins.indexOf(restoreNames[0]))};
  if($("#restore"))$("#restore").onclick=()=>{hidden=0;restore("wire0")};
  if($("#sampleMode"))$("#sampleMode").onclick=()=>{
    capture=!capture;
    selected=points().findIndex(([,a,b,d])=>x===a&&y===b&&e===d);
    if(selected<0)selected=0;
    restore("sampleMode");
  };
  $$("[data-wire]").forEach(b=>b.onclick=()=>{
    hidden^=bit(W,Number(b.dataset.wire));restore(b.id);
  });
  $$("[data-step]").forEach(b=>b.onclick=()=>move(Number(b.dataset.step),b.id));
  if($("#row")){
    $("#row").oninput=()=>{ $(".rowSelect label").textContent="Row "+(1+Number($("#row").value))+" of "+set.length };
    $("#row").onchange=()=>move(Number($("#row").value),"row");
  }
  const bar=$("#scope");
  if(bar){
    centerClock();
    bar.onkeydown=e=>{
      const n={ArrowLeft:selected-1,ArrowRight:selected+1,Home:0,End:set.length-1};
      if(Object.hasOwn(n,e.key)){e.preventDefault();move(n[e.key],"scope")}
    };
  }
}
function centerClock(){
  const bar=$("#scope"),cursor=$(".pulse.active");
  if(!cursor||!bar||!bar.clientWidth||bar.scrollWidth<=bar.clientWidth)return;
  const target=cursor.getBoundingClientRect(), ruler=bar.getBoundingClientRect();
  bar.scrollLeft+=target.left-ruler.left+(target.width-ruler.width)/2;
}
if(typeof window!=="undefined")window.addEventListener("resize",centerClock);
function timeline(set){
  const data=set.map(([n,x,y,e,c],i)=>{
    const ready=y&1;
    const title="Clock "+n+", "+(ready?"accepted":"waiting")+", code "+word(c,C.width)+", events "+word(e,C.events.length);
    return `<button class="pulse ${i===selected?"active":""}" id="t${i}" data-step="${i}" title="${esc(title)}" aria-label="${esc(title)}" aria-pressed="${i===selected}">
      <span>${n}</span><i class="${ready?"high":""}"></i><span>${word(c,C.width)}</span>
      <span class="${e?"b":""}">${word(e,C.events.length)}</span></button>`;
  });
  return `<div class="scope"><div class="ruler"><span>Clock</span><span>ready</span><span>code</span><span>events</span></div>
    <div id="scope" tabindex="0" aria-label="CPU recording. Use left and right arrows to change samples.">${data.join("")}</div></div>`;
}
function samples(set){
  return `<div class="rowSelect"><label for="row">Row ${selected+1} of ${set.length}</label>
    <input type="range" step="1" min="0" max="${set.length-1}" value="${selected}" id="row" ${set.length===1?"disabled":""}>
    <span>Ordered by sender and receiver inputs</span></div>`;
}
function bound(){
  const w=C.width, xs=C.clique;
  const q=w?2**(w-1):0;
  const complete=xs.length>q;
  const lower=C.hidden?"The sender and receiver agree on every input":
    !w?"The receiver already has enough information":
    complete?noun(xs.length,"different message")+" needed":"The graph rules out a narrower code";
  const why=C.hidden?"Both samples are legal. A deterministic sender would produce the same message on both. No receiver can tell which event occurred.":
    !w?"The side inputs determine every event. There is no smaller nonnegative width.":
    complete?`${noun(w-1,"wire")} can carry ${noun(q,"distinct message")}. Each pair below has a common receiver input that forces different answers. A code shared by the pair would fail.`:
    "A clique alone is too small here. The checked coloring exclusion handles the other edges. Each pair shown needs different messages.";
  const bx=x=>word(x,C.sender.length);
  const pair=(a,b)=>{
    if(C.hidden)return C.hidden.map(i=>C.rows[i]);
    const receiver=new Map(C.rows.filter(r=>r[0]===a).map(r=>[r[1],r]));
    const row=C.rows.find(r=>r[0]===b&&receiver.has(r[1])&&receiver.get(r[1])[2]!==r[2]);
    return [receiver.get(row[1]),row];
  };
  const showPair=C.hidden||xs.length>1;
  const witness=showPair?pair(xs[left],xs[right]):[];
  const table=witness.map(([x,y,e],j)=>`<tr><th>${"AB"[j]}</th>
    <td>${show(bx(x))}</td><td>${show(word(y,C.side.length))}</td>
    <td class="${j?"b":"a"}">${C.hidden?"same":word(enc.get(x),w)}</td>
    <td class="${j?"b":"a"}">${word(e,C.events.length)}</td></tr>`).join("");
  const matrix=xs.slice(0,8);
  const switches=C.hidden||xs.length<2?"":`<div class="controls">
    ${[["A",left],["B",right]].map(([id,val])=>`<label for="side${id}">${id}</label>
    <select id="side${id}">${xs.map((x,i)=>`<option value="${i}" ${i===val?"selected":""}>${bx(x)}</option>`).join("")}</select>`).join("")}</div>`;
  const cells=!C.hidden&&xs.length>1?`<div class="separate"><h3>Pick a pair of sender words</h3>
    <p>Cells show the first receiver word that separates that pair.${xs.length>8?" The grid shows eight words. Use the selectors for the rest.":""}</p>
    <div class="tablebox"><table class="grid mono"><thead><tr><th></th>${matrix.map(x=>`<th>${bx(x)}</th>`).join("")}</tr></thead><tbody>
    ${matrix.map((x,i)=>`<tr><th>${bx(x)}</th>${matrix.map((s,j)=>i===j?"<td>·</td>":
      `<td><button id="pair${i}-${j}" data-pair="${i},${j}" aria-pressed="${i===left&&j===right}" aria-label="Compare ${bx(x)} with ${bx(s)}">${word(pair(x,s)[0][1],C.side.length)||"∅"}</button></td>`).join("")}</tr>`).join("")}</tbody></table></div>
    </div>`:"";
  const result=showPair?`<section class="compare"><div class="unithead"><h3>Opposed samples</h3>${switches}</div>
    <div class="tablebox"><table class="mono"><thead><tr><th></th><th>Sender</th><th>Side</th><th>Code</th><th>Events</th></tr></thead>
    <tbody id="opposed">${table}</tbody></table></div>
    <p>Both rows have ${C.side.length?"the same receiver inputs":"no side inputs"}. Their event bits differ. These are legal samples from the model.</p></section>`:"";
  const difference=C.hidden?`<section class="support"><h3>What changed outside these pins?</h3>
    <p>These circuit inputs differ in the two recorded witnesses. Other executions may differ elsewhere.</p>
    <div class="tablebox"><table class="mono"><thead><tr><th>Input</th><th>A</th><th>B</th></tr></thead>
    <tbody>${C.changes.map(([name,a,b])=>`<tr><th>${esc(name)}</th><td class="a">${a}</td><td class="b">${b}</td></tr>`).join("")}</tbody></table></div></section>`:"";
  const support=C.sender_inputs?`<section class="support"><h3>Minimum local inputs</h3>
    <p>At this width the encoder needs ${noun(C.sender_minimum,"input")}.${C.sender_minimum?" This code uses "+C.sender_inputs.map(show).join(", ")+".":""}</p></section>`:"";
  const raw=C.hidden?"":`<section class="support"><h3>Minimum raw projection</h3>
    <p>${C.raw.length?"Transmit "+C.raw.map(k=>show(C.sender[k])).join(", ")+".":"Send no bits."} The raw receiver needs at least ${noun(C.raw.length,"wire")}. The width includes only wires between the two blocks.</p></section>`;
  $("#scene").innerHTML=`<div class="topline"><div><h2>${lower}</h2><p id="bound">${why}</p></div></div>
    <div class="bound-grid">${cells}${difference}<div>${result}${raw}${support}</div></div>`;
  $$("[data-pair]").forEach(b=>b.onclick=()=>{
    [left,right]=b.dataset.pair.split(",").map(Number);restore(b.id);
  });
  if(switches){
    $("#sideA").onchange=()=>{const old=left;left=Number($("#sideA").value);if(right===left)right=old;restore("sideA")};
    $("#sideB").onchange=()=>{const old=right;right=Number($("#sideB").value);if(right===left)left=old;restore("sideB")};
  }
}

function decode(key) {
  const raw=atob(C.files[key].data);
  return Uint8Array.from(raw,c=>c.charCodeAt(0));
}
function save(key) {
  const url=URL.createObjectURL(new Blob([decode(key)],{type:"application/octet-stream"}));
  const a=document.createElement("a");
  a.href=url;a.download=key;document.body.append(a);
  a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),30000);
}
function rtl(){
  const keys=Object.keys(C.files);
  const choices=keys.filter(k=>!k.endsWith(".zip"));
  if(!choices.includes(file))file=choices[0];
  const cmd="./ww encode PROJECT "+C.options+" --replay BUNDLE";
  const rules=C.events.map((e,k)=>{
    const label="events["+(C.events.length-k-1)+"]";
    return `<div><dt>${label}${C.names[k]===label?"":" · "+esc(C.names[k])}</dt><dd>${esc(e)}</dd></div>`;
  }).join("");
  const resources=C.lut4?`<section class="logic">
    <h3>Proposed LUT network</h3><p>Logic nodes before synthesis. Wires and constants cost zero.</p>
    <table><thead><tr><th>Block</th><th>LUT4</th><th>Depth</th></tr></thead>
    <tbody>${[["Sender",C.lut4.sender],["Receiver",C.lut4.receiver],["Raw receiver",C.lut4.raw]].map(([name,item])=>
       `<tr><th>${name}</th><td>${item.lut4}</td><td>${item.depth}</td></tr>`).join("")}</tbody></table>
    </section>`:"";
  const conditions=[
    "Sample "+C.top+" immediately before the rising edge of "+C.clock+".",
    "Entry mode "+C.start+".",
    C.reset?"Reset "+C.reset.signal+" is active at "+C.reset.active+".":"No reset specified.",
    C.assume.length?"Assume "+C.assume.join(" and ")+".":"No further assumptions."
  ].join(" ");
  const listed=keys.map(k=>`<button data-download="${k}"><span>↓  ${esc(k)}</span><small>${C.files[k].bytes.toLocaleString("en-US")} B</small></button>`).join("");
  const bundle=keys.includes("evidence.zip");
  const replay=bundle?"Unzip evidence.zip. Replace PROJECT with the original project file and BUNDLE with the extracted directory.":
    "This report omits large files. Use the original evidence directory for BUNDLE and the original project file for PROJECT.";
  const buttons=choices.map((k,i)=>`<button class="mono" data-file="${k}" id="f${i}" aria-pressed="${file===k}">${k}</button>`).join("");
  $("#scene").innerHTML=`<div class="topline"><div><h2>${noun(C.questions,"native Rattle check")}</h2>
    <p>${esc(conditions)}</p></div></div>
    <div class="hardware">
      <div>${buttons?`<div class="controls tabs">${buttons}</div><pre id="preview" tabindex="0"></pre>`:""}
        <dl class="predicates">${rules}</dl></div>
      <div class="files">
        ${resources}<h3>Download evidence</h3>${listed}
        <p>${replay}</p><code id="replay">${esc(cmd)}</code>
        <p>SHA-256 of channel.json</p><code class="hash">${C.sha}</code>
        <p>Replay checks the circuit questions and certificates.${C.hidden?" This conflict has no RTL.":" Verilog export has separate simulation and SAT checks."} The display itself is outside the proof.</p>
      </div>
    </div>`;
  if(file)$("#preview").textContent=new TextDecoder().decode(decode(file));
  $$("[data-download]").forEach(b=>b.onclick=()=>save(b.dataset.download));
  $$("[data-file]").forEach(b=>b.onclick=()=>{file=b.dataset.file;restore(b.id)});
}
function screen(){
  $$("[data-view]").forEach(b=>{
    if(b.dataset.view===view)b.setAttribute("aria-current","page");
    else b.removeAttribute("aria-current");
  });
  ({path:frame,bound,rtl})[view]();
}
start(0);
})();
