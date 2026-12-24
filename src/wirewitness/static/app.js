"use strict";
const app = JSON.parse(document.querySelector("#experiment").textContent);
const $ = s => document.querySelector(s);
const esc = x => String(x).replace(/[<>"'&]/g,k=>({"<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;","&":"&amp;"})[k]);
const num = x => x == null ? "—" : Number(x).toLocaleString("en-US");
const plural = (n,word) => num(n)+" "+word+(n===1?"":"s");
const code = v => "<code>"+esc(v)+"</code>";
const paths = {
  capture:"M3 4h18v16H3zM3 12h4l2-4 4 8 2-4h6",
  trace:"M2 12h4V5h5v14h5v-7h6",
  plan:"M4 6h9m4 0h3M4 12h3m4 0h9M4 18h10m4 0h2M13 4v4m-6 2v4m7 2v4",
  rtl:"m8 6-6 6 6 6m8-12 6 6-6 6M14 3l-4 18",
  proof:"M12 2 3 6v6c0 5 4 8 9 10 5-2 9-5 9-10V6ZM8 12l3 3 5-6",
  project:"M3 5h7l2 3h9v12H3z",
  help:"M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M9 9a3 3 0 1 1 5 2c-2 1-2 2-2 3m0 3h.01",
  down:"m6 9 6 6 6-6",right:"m9 6 6 6-6 6",left:"m15 6-6 6 6 6",
  export:"M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  close:"M6 6l12 12M6 18 18 6",check:"m4 12 5 5L20 6",
  arrow:"M4 12h15m-6-6 6 6-6 6",plus:"M12 5v14M5 12h14",
  chip:"M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M5 9H2m3 6H2m20-6h-3m3 6h-3M9 19v3m6-3v3",
  edit:"M14 5l5 5M4 20l4-1L21 6l-3-3L5 16Z",clock:"M12 3a9 9 0 1 0 9 9 9 9 0 0 0-9-9m0 4v6l3 2",
  copy:"M9 8h11v13H9zM5 16H3V3h11v2",reset:"M4 9a8 8 0 1 1 1 9M4 4v5h5"
};
const icon = (key) => `<svg aria-hidden="true" class="icon" viewBox="0 0 24 24"><path d="${paths[key]}"/></svg>`;
const navItems = [["trace","Traces"],["capture","Capture"],["plan","Probes"],["rtl","RTL"],["proof","Proof"],["project","Project"],["help","Guide"]];
const statusTitle = {
  repair:"Hidden from the current probes",observable:"Observable with the current probes",
  hidden:"Hidden even with every candidate",constant:"Constant within this window",over_budget:"Repair exceeds the budget"
};
let selected=0,profile=0,page="trace",pair=0,cycle=0,split=false,filter="main",trial=new Set(),lastPlot;
const item=()=>app.designs[selected], active=()=>item().profiles[profile], report=()=>active().report;
const selectedCost=()=>[...trial].reduce((cost,i)=>cost+report().actions[i].cost,0);
const checked=r=>r.proof==="rattle";
const available=r=>r.selected!==null;
const aligned=r=>available(r)&&trial.size===r.selected.length&&r.selected.every(i=>trial.has(i));
const marker=kind=>`<span class="dot ${kind}" aria-hidden="true"></span>`;
const labelAction=(r,i)=>esc(r.actions[i].name)+(r.actions.filter(x=>x.name===r.actions[i].name).length>1?` · age ${r.actions[i].depth}`:"");
let noticeTimer;
function notice(message) {
  $("#status").textContent=message;
  clearTimeout(noticeTimer);
  noticeTimer=setTimeout(()=>{$("#status").textContent="";},4000);
}
function mini(action,title,symbol,disabled=false) {
  return `<button class="bare" data-act="${action}" title="${title}" aria-label="${title}" ${disabled?"disabled":""}>${icon(symbol)}</button>`;
}
function modal(title,body) {
  const dlg=$("#dialog");
  dlg.innerHTML=`<div class="panel-h"><h2 id="dialogTitle">${esc(title)}</h2>${mini("dismiss","Close","close")}</div><div class="body block">${body}</div>`;
  if(!dlg.open)dlg.showModal();
}
function save(name,content,type="text/plain") {
  const url=URL.createObjectURL(new Blob([content],{type}));
  const a=document.createElement("a");
  a.download=name;a.href=url;document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),15000);
}
function exportsPanel() {
  const r=report();
  let files=[
    ["bundle","Evidence bundle","ZIP with machine inputs, traces, result and available RTL"],
    ["waves","Waveform file","VCD · All executions on a shared clock"],
    ["image","Timing diagram","SVG · Current pair, cursor and display mode"],
    ["json","Analysis report","JSON · Signals, costs, pairs and checks"]
  ];
  if(active().attachment)files.splice(1,0,["attachment","Source wrapper","Connect the original RTL without flattening"]);
  if(active().monitor)files.splice(1,0,["monitor","Standalone monitor","SystemVerilog · Compiled probe plan"]);
  if(item().sources)files.push(["project","Portable project","Active project and RTL sources · .wwproj"]);
  modal("Export "+r.top,`<p>${r.status==="over_budget"?"The compiled repair exceeds the budget. ":""}${checked(r)?"The native checker accepted this result.":"This result has no checked proof."} Exports use the compiled plan. The bundle can contain internal signals and logic.</p>
    <div class="downloads">${files.map(([id,title,sub])=>`<button data-save="${id}"><span>${title}<small>${sub}</small></span>${icon("export")}</button>`).join("")}</div>`);
}
function activeConfig() {
  const r=report(),cfg=item().config;
  return (cfg.delay??0)===r.delay?cfg:{...cfg,delay:r.delay};
}
function download(key) {
  const data=active(), r=report(), basename=r.top+"-d"+r.delay;
  if(key==="bundle")save(basename+".zip",Uint8Array.from(atob(data.bundle),c=>c.charCodeAt(0)),"application/zip");
  if(key==="waves")save(basename+".vcd",data.vcd);
  if(key==="attachment"&&data.attachment)save("attached.sv",data.attachment);
  if(key==="monitor"&&data.monitor)save("monitor.sv",data.monitor);
  if(key==="image")save(basename+".svg",WWPlot.render(r,{cycle,index:pair,width:1080,filter,split}).svg,"image/svg+xml");
  if(key==="json")save("report.json",JSON.stringify(r,null,2),"application/json");
  if(key==="project")save("design.wwproj",JSON.stringify({format:"wirewitness.project/1",config:activeConfig(),sources:item().sources},null,2),"application/json");
  if(key==="source")save($("#srcFile").value,$("#source").value);
}
function initProject(i,j=0) {
  selected=i;profile=j;
  const r=report();
  pair=0;cycle=r.history;filter="main";trial=new Set(r.selected||[]);
  $("#projectName").textContent=r.top;
  $("#projects").innerHTML=app.designs.map((x,k)=>`<option value="${k}" ${i===k?"selected":""}>${esc(x.config.top)}</option>`).join("");
  $("#projects").disabled=app.designs.length<2;
  $("#down").innerHTML=app.designs.length>1?icon("down"):"";
  document.title=r.top+" · WireWitness";
  $("#mode").innerHTML=marker(checked(r)?"positive":"warning")+(checked(r)?"Rattle checked":"Unchecked");
  render();
}
function explain(r) {
  const n=r.history+r.delay+1;
  if(r.status==="constant")return r.constant?"Every legal window includes the failure. Check the assumptions.":"No legal window includes the failure. Check the assumptions.";
  if(r.status==="observable")return `The existing signals determine the event${r.delay?" after "+plural(r.delay,"cycle"):" on the same cycle"}. No new probes are required.`;
  if(r.status==="hidden")return "One failing run and one clear run match on every offered sample. A deterministic trigger cannot separate them.";
  if(r.status==="over_budget")return `The cheapest repair costs ${num(r.cost)} units. The current budget is ${num(r.budget)}.`;
  return `The probes match across ${plural(n,"sample")}, but only run A fails at cycle ${r.history}.`;
}
function delayAction() {
  const profiles=item().profiles;
  if(profiles.length<2)return "";
  const next=profile===0?1:0;
  const label=profile===0?"Wait "+plural(profiles[next].report.delay,"clock"):"Compare same cycle";
  return `<button class="outlined jumpDelay" data-profile="${next}">${icon("clock")}${label}</button>`;
}
function heading(title,subtitle,actions="") {
  $("#heading").innerHTML=`<div><h1>${esc(title)}</h1><p>${esc(subtitle)}</p></div>${actions?'<div class="links">'+actions+"</div>":""}`;
}
function view(next) {
  if(next==="help")return help();
  page=next;
  render();
  window.scrollTo(0,0);
  $("#main").focus({preventScroll:true});
}
function render() {
  watchPlot?.disconnect();
  const r=report();
  $("#views").innerHTML=navItems.map(([key,title])=>`<button data-page="${key}" aria-label="${title}" ${page===key?'aria-current="page"':""}>${icon(key)}<span>${title}</span></button>`).join("");
  if(page==="capture")return WWCapture.show(r);
  if(page==="project")return WWEditor.show(item(),r,app);
  if(page==="proof")return evidence(r);
  if(page==="rtl")return hardware(r);
  if(page==="plan")return placement(r);
  heading(statusTitle[r.status],explain(r),
    delayAction()+`<button class="flat" data-page="capture">${icon("capture")}${active().capture?.resolution?"Try adaptive reads":"Analyze VCD"}${icon("right")}</button>`);
  $("#screen").innerHTML=`<div class="grid">
    <div class="stack">${timingPanel(r)}${facts(r)}</div>
    <div class="stack" id="side">${plan(r)}${delays(r)}</div></div>`;
  draw();
  if(typeof ResizeObserver!=="undefined")watchPlot.observe($("#plot"));
}
const watchPlot=typeof ResizeObserver==="undefined"?null:new ResizeObserver(entries=>{
  if((page==="trace"||page==="capture")&&entries.some(e=>e.target===$("#plot")&&e.contentRect.width))draw();
});
function timingPanel(r) {
  const len=r.traces.pairs.length;
  return `<article class="panel timing">
    <div class="panel-h"><h2>${len?"Conflicting executions":"Sample executions"}</h2>
      ${len>1?`<div class="pager">${mini("prev","Previous pair","left",pair===0)}<span>Pair ${pair+1} of ${len}</span>${mini("next","Next pair","right",pair===len-1)}</div>`:""}
    </div>
    <div class="plot-tools">
      <div class="legend">${(len||r.traces.samples.bad)?'<span><b class="hot">A</b> Failure</span>':""}${(len||r.traces.samples.clear)?'<span><b class="trace">B</b> Clear</span>':""}<span class="common">Shared</span></div>
      <div class="viewButtons"><button data-act="split" aria-pressed="${split}">${split?"Overlay":"Split lanes"}</button>
      <select id="filter" aria-label="Signal filter">${[["main","Key signals"],["different","Differences"],["all","All signals"]].map(([k,v])=>`<option value="${k}" ${k===filter?"selected":""}>${v}</option>`).join("")}</select></div>
    </div>
    <div id="plot" tabindex="0" role="slider" aria-label="Inspect sample cycle" aria-valuemin="0" aria-valuemax="${r.history+r.delay}" aria-valuenow="${cycle}"></div>
    <div class="plot-footer"><span id="readout"></span><div class="pager">${mini("earlier","Earlier sample","left")}<span id="cycle"></span>${mini("later","Later sample","right")}</div></div>
    <details class="numbers"><summary>Exact sample values</summary><div id="exact"></div></details>
  </article>`;
}
function chartReport() {return page==="capture"?WWCapture.chart():report();}
function draw() {
  const el=$("#plot"); if(!el)return;
  const r=chartReport();
  lastPlot=WWPlot.render(r,{width:el.clientWidth||880,index:page==="capture"?0:pair,cycle,split,filter});
  el.innerHTML=lastPlot.svg;
  el.setAttribute("aria-valuenow",cycle);
  const changes=lastPlot.rows.filter(t=>t.a&&t.b&&t.a[cycle]!==t.b[cycle]);
  const desc=changes.length?plural(changes.length,"displayed difference"):"Displayed values agree";
  $("#readout").innerHTML=`<span class="inline">${marker(changes.length?"hot":"faint")}${cycle===r.history?"Target · ":""}${lastPlot.rows[0]?.a&&lastPlot.rows[0]?.b?desc:"Single outcome"}</span>`;
  $("#cycle").textContent="Cycle "+cycle;
  $('[data-act="earlier"]').disabled=cycle===0;
  $('[data-act="later"]').disabled=cycle===r.history+r.delay;
  if($("#exact").parentElement.open)exact();
}
function exact() {
  const rows=lastPlot.rows;
  $("#exact").innerHTML=`<table><thead><tr><th>Signal</th><th>Run A · binary</th><th>Run B · binary</th></tr></thead><tbody>${rows.map(t=>`<tr><td>${code(t.name)}</td><td>${code(t.a?.[cycle]??"—")}</td><td>${code(t.b?.[cycle]??"—")}</td></tr>`).join("")}</tbody></table>`;
}
function scrub(i) {
  cycle=Math.min(report().history+report().delay,Math.max(0,i));draw();
  const p=$("#plot"), x=lastPlot.left+cycle*lastPlot.dx;
  if(x<p.scrollLeft||x+lastPlot.dx>p.scrollLeft+p.clientWidth)p.scrollLeft=x-p.clientWidth/2;
}
function pick(e) {
  const el=$("#plot");
  if(!el||!e.target.closest("#plot"))return;
  const x=e.clientX-el.getBoundingClientRect().left+el.scrollLeft;
  if(x<lastPlot.left||x>lastPlot.left+(report().history+report().delay+1)*lastPlot.dx)return;
  const next=Math.floor((x-lastPlot.left)/lastPlot.dx);
  if(next!==cycle)scrub(next);
}
function facts(r) {
  const pairData=WWPlot.pairFor(r,pair);
  const diff=r.traces.signals.filter(s=>s.kind!=="observed"&&s.kind!=="input"&&s.name!==r.event
    &&pairData.bad&&pairData.clear&&pairData.bad.signals[s.name][r.history]!==pairData.clear.signals[s.name][r.history]);
  const detail=diff.length?`At the target, ${diff.slice(0,3).map(s=>code(s.name)+" is "+code(WWPlot.hex(pairData.bad.signals[s.name][r.history]))+" in A and "+code(WWPlot.hex(pairData.clear.signals[s.name][r.history]))+" in B").join(". ")}.`:
    (r.status==="observable"?"Compare the visible samples above with the logic the compiler selected.":"The event is evaluated before the active edge. Earlier cycles can supply its history.");
  return `<article class="panel body"><div class="row"><h2>Failure condition</h2><button class="flat" data-page="project">${icon("project")}Project</button></div>
    <div class="predicate">${code(r.event)}</div><p class="muted">${detail}</p>
    <p class="faint footnote">${scope(r)}${r.assume.length?" Assumptions are listed under Evidence.":""}</p></article>`;
}
function scope(r) {
  if(r.start==="reachable")return "Sliding windows after reset · "+num(r.reachability.reachable_states)+" reachable states.";
  return r.start==="reset"?"First complete window following one reset edge.":"Sliding window. Initial register values are unconstrained.";
}
function plan(r) {
  const cost=selectedCost(),match=aligned(r), over=r.budget!=null&&cost>r.budget;
  const covered=r.traces.pairs.filter(p=>p.different.some(i=>trial.has(i))).length;
  let note;
  if(match)note=checked(r)?"Minimum cost for this experiment":"Candidate from an unchecked search";
  else if(!available(r))note="No combination separates every pair";
  else if(covered<r.traces.pairs.length)note=plural(r.traces.pairs.length-covered,"pair")+" still indistinguishable";
  else note="Recorded pairs split. This alternative has no proof.";
  return `<article class="panel plan">
    <div class="panel-h"><h2>Probe plan</h2><button class="flat" data-page="plan">Compare ${icon("right")}</button></div>
    <div class="budget"><div><span class="metric ${over?"warning":""}">${num(cost)}</span><span class="muted"> ${r.budget==null?"cost units":"/ "+num(r.budget)+" units"}</span></div>
    <span class="small muted">${r.traces.pairs.length?covered+" of "+r.traces.pairs.length+" pairs split":"No conflicts"}</span></div>
    <p class="note ${over?"warning":"muted"}" aria-live="polite">${esc(note)}</p>
    <div class="probelist">${r.actions.map((a,i)=>`<label class="probe">
      <input type="checkbox" value="${i}" data-probe="${i}" ${trial.has(i)?"checked":""}>
      <span><strong>${labelAction(r,i)}</strong><small title="${esc(a.signals.join(", "))}">${esc(a.signals.join(" · "))}</small></span>
      <span class="num">+${num(a.cost)}</span></label>`).join("")||'<p class="muted">No extra probes offered</p>'}</div>
    <div class="planFoot">${!match&&available(r)?`<button class="outlined" data-act="restore">${icon("reset")}Restore compiled plan</button>`:
      `<button class="outlined" data-page="${available(r)?"rtl":"proof"}">${icon(available(r)?"chip":"proof")}${available(r)?"Inspect hardware":"Why it stays hidden"}${icon("arrow")}</button>`}
    </div></article>`;
}
function delays(r) {
  const cases=item().profiles;
  if(cases.length<2)return `<article class="panel body block"><h2>Timing contract</h2>${pairs([["Clock",r.clock],["History",plural(r.history,"cycle")],["Detection delay",plural(r.delay,"cycle")]])}<p class="muted small">${scope(r)}</p></article>`;
  return `<article class="panel"><div class="panel-h"><h2>Detection delay</h2>${icon("clock")}</div>
    <div class="delayList">${cases.map((c,i)=>`<button data-profile="${i}" aria-pressed="${profile===i}"><span>${c.report.delay?plural(c.report.delay,"cycle"):"Same cycle"}</span><span>${c.report.cost==null?"Hidden":plural(c.report.cost,"unit")}</span></button>`).join("")}</div>
    <p class="body muted small">${esc(delayText(cases,r))}</p></article>`;
}
function delayText(cases,r) {
  const free=cases.map(x=>x.report).find(x=>x.cost===0);
  if(free && free.delay>0)return "Waiting "+plural(free.delay,"cycle")+" lets the monitor use only "+free.pins.map(p=>p.net).join(" and ")+".";
  return "Each row uses a separately compiled monitor.";
}
function pairs(items) {
  return `<dl>${items.map(([name,value])=>`<div><dt>${esc(name)}</dt><dd>${esc(value??"—")}</dd></div>`).join("")}</dl>`;
}
function placement(r) {
  heading("Probe selection","Each conflict requires at least one probe that separates its two executions.");
  $("#screen").innerHTML=`<div class="grid"><div class="stack">
   <article class="panel"><div class="panel-h"><h2>Conflict matrix</h2><button class="flat" data-page="trace">View traces ${icon("right")}</button></div>
    <div class="matrix">${matrix(r)}</div>
    <p class="body small muted">A check means the signal bundle differs in at least one permitted sample. Matching every recorded pair is necessary. The separate detector proof establishes sufficiency.</p></article>
   <article class="panel body block"><h2>Compiled decision</h2>
    ${pairs([["Available now",r.observed.join(", ")||"None"],["Additional units",num(r.cost)],["Budget",r.budget==null?"Unbounded":num(r.budget)],["Window",scope(r)]])}
    <p class="muted">${esc(explain(r))}</p></article>
   </div><div id="side" class="stack">${plan(r)}${delays(r)}</div></div>`;
}
function matrix(r) {
  if(!r.traces.pairs.length)return '<p class="body muted">The compiled detector needs no additional probes.</p>';
  const list=r.traces.pairs;
  return `<table><thead><tr><th>Candidate</th><th>Cost</th>${list.map((_,i)=>`<th><button class="flat" data-pair="${i}">Pair ${i+1}</button></th>`).join("")}</tr></thead>
   <tbody>${r.actions.map((a,i)=>`<tr><td>${labelAction(r,i)}</td><td class="num">${num(a.cost)}</td>${list.map(p=>`<td>${p.different.includes(i)?'<span class="trace" role="img" aria-label="Different">'+icon("check")+'</span>':'<span aria-label="Same">—</span>'}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
}
function hardware(r) {
  heading("Generated hardware",available(r)?"The monitor consumes only the listed probe bits, clock and clear.":"No exact observer can be generated from the offered probes.");
  if(!available(r)){
    $("#screen").innerHTML=`<article class="panel body block"><h2>Unresolved collision</h2><p>${esc(explain(r))}</p><div><button data-page="trace" class="outlined">Check the traces</button></div></article>`;return;
  }
  const cells=r.mapping, pins=r.pins;
  const mem=r.memory,fill=Math.ceil(Math.log2(1+r.history+r.delay));
  $("#screen").innerHTML=`<div class="grid"><article class="panel">
   <div class="panel-h"><h2>monitor.sv</h2><button data-save="monitor" class="outlined">${icon("export")}Save RTL</button></div>
   <pre class="source" tabindex="0">${esc(active().monitor)}</pre>
   <div class="body block"><p class="small muted">${active().attachment?"Compile your original RTL with monitor.sv and attached.sv. Use ww_attached as the top to preserve the source hierarchy.":"Internal taps require a flattened integration. Compile monitor.sv and instrumented.sv with ww_instrumented as the top."}</p>
   ${active().attachment?'<div><button class="outlined" data-save="attachment">'+icon("export")+'Save source wrapper</button></div>':""}
   </div></article>
   <div class="stack"><article class="panel body block"><h2>Probe connections</h2>
   ${pins.length?pairs(pins.map(p=>["probe["+p.index+"]",p.net])):"No data inputs. Tie probe[0] low."}
   <p class="muted">Sample alarm before the rising edge. Read sticky after it. ${scope(r)}</p></article>
   ${mem?`<article class="panel body block"><h2>Encoded monitor</h2>
    ${pairs([["Data states",mem.data_states],["Data bits",mem.data_bits],["Startup bits",fill],["Sticky bit",1],["Declared registers",mem.data_bits+fill+1]])}
    <p class="muted">${checked(r)?"Minimum data width for the complete binary window function.":"Proposed encoding. Rebuild with the native checker to verify its data width."} Mapping may change register counts.</p></article>`:""}
   <article class="panel body block"><h2>${mem?"Shift reference":"Implementation"}</h2>${pairs([["Method",r.method],["Probe bits",r.metrics.wires],["History flip-flops",r.metrics.history_ff],["AND depth",r.metrics.depth]])}</article>
   ${cells?`<article class="panel body block"><h2>Standalone iCE40</h2>${pairs([["LUT4",cells.lut4],["Flip-flops",cells.ff],["Carry cells",cells.carry],["Routed logic cells",cells.route?.logic_cells]])}
   <p class="small muted">${cells.route?"HX8K, CT256. Unconstrained pins. ":""}No board measurements.</p></article>`:""}</div></div>`;
}
// Use the effective config in a source-free CLI report. Supplying absent
// defaults would change the project digest. A portable project already
// contains the active settings, including the selected delay profile.
function shellWord(value) {
  return "'"+String(value).replaceAll("'","'\\''")+"'";
}
function samplingOptions() {
  if(item().sources) return [];
  const cfg=activeConfig(), flags=[];
  for(const key of ["delay","history","budget"]) {
    if(Number.isInteger(cfg[key])) flags.push("--"+key,String(cfg[key]));
  }
  if(typeof cfg.event==="string") flags.push("--event="+shellWord(cfg.event));
  return flags;
}
function proofCommand(r) {
  const source=item().sources?"design.wwproj":"project.json";
  const args=checked(r)?["./ww","verify",source,"path/to/bundle"]:
    ["./ww","build",source,"-o","checked-result"];
  args.push(...samplingOptions());
  if(r.certificate_path==="optimum"||r.certificate_path==="hidden") args.push("--full-model");
  if(!checked(r)&&r.memory) args.push(r.memory.counter?"--counter":"--min-data");
  return args.join(" ");
}
function evidence(r) {
  const tests=r.proof_questions;
  const meaning={
    optimum:"One circuit binds the selected price, the exact detector and a lower bound against every cheaper classifier.",
    hidden:"Two legal executions agree on the entire menu and disagree on the event. No deterministic classifier of these readings can work.",
    miter:"The detector reads only the original probes. A disagreement check establishes its correctness at zero added price.",
    bound_and_miter:"The shared circuit proves a price lower bound. A separate disagreement check verifies the detector.",
    cover_and_miter:"One check rules out cheaper covers. A separate disagreement check verifies the detector."
  };
  heading("Evidence",checked(r)?"The Rattle checker accepted "+plural(tests.length,"obligation")+". The questions and replay transcript are in the bundle.":"The native checker did not run. These are pending obligations.");
  $("#screen").innerHTML=`<div class="grid"><div class="stack">
   <article class="panel"><div class="panel-h"><h2>Proof obligations</h2><button class="outlined" data-save="bundle">${icon("export")}Bundle</button></div>
   <div class="matrix proofTable"><table><thead><tr><th>Question</th><th>Gates</th><th>Free bits</th><th>Leaves</th></tr></thead><tbody>
   ${tests.map(t=>`<tr><td>${esc(t.name)}</td><td class="num">${num(t.gates)}</td><td class="num">${num(t.free)}</td><td class="num">${num(t.leaves)}</td></tr>`).join("")}</tbody></table></div></article>
   <article class="panel body block"><h2>What is checked</h2>
   <p class="muted">${checked(r)?(meaning[r.certificate_path]||"The checker accepted the recorded mathematical questions."):"The claims below still need native verification."} The host translates RTL, observations and costs into these questions. That translation and Yosys remain trusted.</p>
   <p class="muted">${scope(r)} ${r.assume.length?"The checks depend on "+esc(r.assume.join(" and "))+".":"No additional environment assumptions."}</p>
   <p class="muted">${checked(r)?"Extract the bundle to a new directory and substitute its path below.":"Keep this unchecked trial. With the native checker installed, build again in a fresh directory."}
   ${item().sources?"Save the active project as design.wwproj.":"Use the path to your original project in place of project.json."}
   Run from the Linux archive or checkout root. With the wheel, replace <code>./ww</code> with <code>wirewitness</code>.</p>
   ${item().sources?'<div><button data-save="project" class="outlined">Save project</button></div>':""}
   <pre id="proof-command" class="cmd" tabindex="0">${esc(proofCommand(r))}</pre></article></div>
   <div class="stack"><article class="panel body block"><h2>Independent checks</h2>
   ${pairs([["Rattle",checked(r)?"Accepted":"Skipped"],["Yosys SAT",r.eda.yosys_sat_checks?plural(r.eda.yosys_sat_checks,"check"):"—"],
   ["Source simulation",r.eda.source_replay?"Passed":"—"],["Monitor simulation",r.eda.monitor_replay?"Passed":"—"],
   ...(r.memory?[["All reference words",r.eda.window_equivalence?"Passed":"—"],["State update and reset",r.eda.state_relation?"Passed":"—"]]:[["All probe words",r.eda.observer_equivalence?"Passed":"—"]]),["DUT transitions",r.eda.dut_preservation?"Passed":"—"],["Source wrapper",r.eda.attachment?"Passed":"—"],
   ["Wrapper build",r.eda.integration_elaborated?"Passed":"—"],["Wrapper simulation",r.eda.integration_replay?"Passed":"—"]])}<p class="small muted">A dash marks a check that was skipped or did not apply.</p></article>
   <article class="panel body block"><h2>Design identity</h2>${pairs([["Top",r.top],["State bits",num(r.rtl.state_bits)],["Logic gates",num(r.rtl.gates)],["Compiler",r.version]])}
   <span class="muted small">Netlist SHA-256</span><code class="digest">${esc(r.binding.netlist)}</code></article></div></div>`;
}
function help() {
  modal("Reading WireWitness",`<p>The two executions are independent. When present, A fails at the target while B is clear at that cycle. They can both have earlier failures.</p>
    <p>Change the cursor to compare signal values. The thin line follows the inspected cycle. A dash means a value is unknown or unavailable.</p>
    <p>Toggle candidates to see which recorded pairs they separate. Only the compiled selection has the stated checks. Prices belong to the project. They are separate from synthesis counts.</p>
    ${pairs([["Move cursor","←  →"],["Target","T"],["Next pair","]"],["Previous pair","["],["Switch lanes","S"]])}
    <div class="inline"><button data-act="dismiss" class="outlined">Close</button></div>`);
}
function edit() {
  if(app.key||page!=="project")return view("project");
  modal("Use your own RTL",`<p>This offline report can explore existing results. To compile trusted RTL, run the local studio from a WireWitness checkout.</p>
    <pre class="cmd">./ww studio</pre><p>Open its local address and select Project. Load a Verilog file or paste the design. You can also edit a starter project from the CLI.</p>
    <pre class="cmd">./ww init experiment
./ww build experiment/project.json -o result</pre>`);
}
function action(kind) {
  const r=report(),last=r.history+r.delay;
  switch(kind) {
    case "dismiss":$("#dialog").close();break;
    case "prev":case "next":pair=Math.max(0,Math.min(Math.max(0,r.traces.pairs.length-1),pair+(kind==="next"?1:-1)));render();break;
    case "later":case "earlier":scrub(cycle+(kind==="later"?1:-1));break;
    case "split":split=!split;render();break;
    case "restore":trial=new Set(r.selected||[]);updateTrial();break;
    case "edit":edit();break;
    default:if(page==="project")WWEditor.action(kind);else if(page==="capture")WWCapture.action(kind);
  }
}
function updateTrial() {
  const r=report();
  $("#side").innerHTML=plan(r)+delays(r);
}
function start() {
  if(!app.designs.length)return;
  $("#download").innerHTML=icon("export")+"<span>Export</span>";
  $("#download").setAttribute("aria-label","Export");
  $("#download").onclick=()=>page==="capture"?WWCapture.exportFiles():exportsPanel();
  $("#edit").innerHTML=icon("project")+"<span>"+(app.key?"Open RTL":"Use your RTL")+"</span>";
  $("#edit").setAttribute("aria-label",app.key?"Open RTL":"Use your RTL");
  $("#edit").onclick=edit;
  document.addEventListener("click",e=>{
    const btn=e.target.closest("button"); if(!btn||btn.disabled)return;
    const d=btn.dataset;
    if(d.page)view(d.page);
    else if(d.act)action(d.act);
    else if(d.save)download(d.save);
    else if(d.profile!=null){
      initProject(selected,Number(d.profile));window.scrollTo(0,0);
      $("#main").focus({preventScroll:true});
    }
    else if(d.pair!=null){pair=Number(d.pair);view("trace");}
  });
  document.addEventListener("change",e=>{
    const t=e.target;
    if(t.id==="projects")initProject(Number(t.value));
    if(t.id==="filter"){filter=t.value;draw();if($(".numbers")?.open)exact();}
    if(t.hasAttribute("data-probe")){
      const i=Number(t.value);t.checked?trial.add(i):trial.delete(i);
      updateTrial();$('[data-probe="'+i+'"]')?.focus({preventScroll:true});
    }
  });
  document.addEventListener("toggle",e=>{if(e.target.matches?.(".numbers")&&e.target.open)exact();},true);
  document.addEventListener("pointerdown",e=>{if(e.target.closest("#plot")){$("#plot").focus();pick(e);}});
  document.addEventListener("pointermove",e=>{if(e.buttons===1)pick(e);});
  document.addEventListener("keydown",e=>{
    if(!$("#plot")||e.ctrlKey||e.altKey||e.metaKey||$("#dialog").open||e.target.closest("input,select,textarea"))return;
    if(e.key==="ArrowLeft"||e.key==="ArrowRight") {
      e.preventDefault(); action(e.key==="ArrowLeft"?"earlier":"later");
    } else if(e.key==="t")scrub(report().history);
    else if(e.key==="s")action("split");
    else if(page==="trace"&&e.key==="]")action("next");
    else if(page==="trace"&&e.key==="[")action("prev");
  });
  // A public permalink selects only examples already embedded in this page.
  function fromLink(){
    const [,design,section,delay]=/^#([A-Za-z_][A-Za-z0-9_$]*)\/(trace|capture|proof|plan|rtl|project)(?:\/(\d+))?$/.exec(window.location?.hash||"")||[];
    const i=app.designs.findIndex(x=>x.config.top===design);
    if(i<0)return false;
    const j=delay==null?0:app.designs[i].profiles.findIndex(c=>c.report.delay===Number(delay));
    if(j<0)return false;
    page=section;initProject(i,j);return true;
  }
  if(!fromLink())initProject(0);
  window.addEventListener?.("hashchange",fromLink);
}
start();
