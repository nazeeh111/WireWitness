"use strict";
// A position in the trace never changes which readings constrain the alarm.
(() => {
const $ = id => document.getElementById(id);
const data = JSON.parse($("experiment").textContent);
const ref = new Set(data.reference);
const planned = new Map();
const readings = data.observations.filter(r => r.source === "readback");
const number = n => BigInt(n).toLocaleString("en-US");
const label = w => w === "" ? "∅" : w;
const bits = (w,n) => w.length > n ? "…" + w.slice(1-n) : label(w);
const el = (tag, text, cls) => {
  const node = document.createElement(tag);
  if(text !== undefined) node.textContent = text;
  if(cls) node.className = cls;
  return node;
};
function button(parent, title, click) {
  const node = el("button",title);
  node.onclick = click;
  parent.append(node);
  return node;
}
function pair(id, name, value) {
  const row = el("div");
  row.append(el("dt",name),el("dd",value));
  if(id === "costs") $(id).append(row);
  else $(id).append(...row.children);
}
function download(name, base64) {
  const bytes = Uint8Array.from(atob(base64), c => c.charCodeAt(0));
  const url = URL.createObjectURL(new Blob([bytes],{type:"application/octet-stream"}));
  const a = el("a");
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
const math = state => ({
  low:new Set(Object.keys(state.off || {})),
  high:new Set(Object.keys(state.on || {})),
  free:new Set(state.free || [])
});
const traces = data.captures.map((c,i) => {
  const end = c.terminal_mismatch_ps;
  return {
    title:"VCD " + (i+1), steps:end === null ? data.steps : data.steps.slice(0,Math.ceil(end / 10000)),
    samples:c.samples, end
  };
});
if(data.follow) {
  data.follow.forEach((s,i) => { if(s && (s[2] || s[3])) planned.set(s[1],i+1); });
}
let revealed, facts, cells, word, source, edge, runs;
const follow = traces.length;
const has = (o,k) => Object.hasOwn(o,k);
function value(w) {
  if(cells.high.has(w)) return "1";
  if(cells.low.has(w)) return "0";
  return facts.conflict ? "—" : "?";
}
function differs(w) {
  return cells.high.has(w) ? !ref.has(w) : cells.low.has(w) && ref.has(w);
}
function point(row) {
  return row.source === "readback" ? follow : row.source-1;
}
function showWord(w) {
  word = w;
  if(planned.has(w) && (revealed || cells.free.has(w))) {
    source = follow;
    edge = planned.get(w);
  } else if(!facts.conflict) {
    const idx = facts.on[w]?.[0] ?? facts.off[w];
    const row = data.observations[idx-1];
    source = point(row);
    edge = row.edge;
  }
  refresh();
}
function jumpTo(run,index,focus=false) {
  source = run;
  edge = index;
  const step = runs[run].steps[edge-1];
  if(step && !facts.conflict && !cells.free.size) word = step[1];
  refresh(focus);
}
function panel() {
  const n = data.legal.length, k = cells.free.size;
  const unit = n===1 ? "word" : "words";
  const fits = facts.fits ? "The reference still fits." : "The reference is excluded.";
  let title, finding;
  if(facts.conflict) {
    title = "No alarm table fits";
    finding = "The enabled readings contradict one another. Inspect the conflicting samples.";
  } else if(k) {
    title = facts.count === null ? "Alarm still ambiguous" : `${number(facts.count)} possible alarms`;
    finding = `${k} of ${n} legal ${unit} still unresolved. ${fits} Select a ? to see how to distinguish two answers.`;
  } else {
    const count = data.legal.filter(differs).length;
    title = "Alarm recovered";
    finding = count ? `It differs from ${data.event} on ${count} of ${n} legal ${unit}.` :
      `It agrees with ${data.event} on ${n} legal ${unit}.`;
    if(revealed && data.initial.count !== null) {
      finding += ` The capture alone allowed ${number(data.initial.count)} tables.`;
    }
  }
  $("title").textContent = title;
  $("finding").textContent = finding;
  $("settled").textContent = facts.conflict ? "Conflict" : `${n-k} / ${n} known`;
  $("table").hidden = !!facts.conflict;
  $("key").textContent = facts.conflict ?
    "A single fixed alarm cannot explain these measurements." :
    "Pin word above, alarm bit below." + (k ? " ? means either value." : "") +
    (data.legal.some(differs) ? " ≠ marks a difference from the reference." : "") +
    (domain.length>n ? " A dash marks an unreachable word." : "") +
    (data.pins.length ? "" : " ∅ is the empty input.");
  if(!facts.conflict) {
    for(const w of data.legal) {
      const node = words.get(w);
      const delta = differs(w);
      node.lastChild.textContent = value(w) + (delta ? " ≠" : "");
      node.className = delta ? "diff" : cells.free.has(w) ? "free" : "";
      node.setAttribute("aria-label",`${label(w)}, alarm ${cells.free.has(w) ? "unknown" : value(w)}, reference ${Number(ref.has(w))}`);
    }
  }
  $("save").hidden = !!facts.conflict;
  $("save").classList.add("primary");
  $("downloads").replaceChildren();
  let headline, message;
  if(facts.conflict) {
    headline = "Check the capture";
    message = "Verify reset, timing and pin order. Use the same device and configuration for every run. No monitor can be recovered from this evidence.";
  } else if(k) {
    headline = "Measure the missing bits";
    message = "Run readback.sv on the same monitor. Its answers distinguish the remaining tables. The example files agree on the capture. They differ only on " + label(planned.keys().next().value) + ". The trace follows your selection.";
    if(revealed) throw new Error("Incomplete readback");
    if(data.final) message = "Choose With readback to include the recorded answers from the same monitor.";
    $("save").textContent = "Save readback.sv";
    $("save").onclick = () => download("readback.sv",data.sv["readback.sv"]);
    for(const file of ["maximum.sv","without.sv"]) {
      if(data.sv[file]) button($("downloads"), file, () => download(file,data.sv[file]));
    }
  } else {
    headline = "Recovered monitor";
    message = "This SystemVerilog monitor reproduces the alarm on legal pin words. Its gates and its behavior on unreachable words can differ from the device.";
    $("save").textContent = "Save recovered.sv";
    $("save").onclick = () => download("recovered.sv",data.sv["recovered.sv"]);
  }
  $("result").textContent = headline;
  $("explain").textContent = message;
}
const words = new Map();
const dense = data.pins.length===4 && data.legal.length>=12;
const domain = dense ? Array.from({length:16},(_,j)=>j.toString(2).padStart(4,"0")) : data.legal;
$("table").classList.toggle("dense",dense);
for(const w of domain) {
  if(dense && !data.legal.includes(w)) {
    const outside = el("div",undefined,"outside");
    outside.append(el("span",w),el("span","—"));
    outside.setAttribute("aria-label",w+", unreachable");
    $("table").append(outside);
    continue;
  }
  const node = button($("table"),"",() => showWord(w));
  node.append(el("span",label(w)),el("strong"));
  words.set(w,node);
}
$("table").style.setProperty("--word-width",Math.max(52,8*data.pins.length+14)+"px");
function explain() {
  $("support").replaceChildren();
  const references = nums => {
    for(const j of nums) {
      const row = data.observations[j-1], run = point(row);
      button($("support"),`${runs[run].title} · ${row.signal} ${row.value} at ${row.edge}`,() => {
        source = run;
        edge = row.edge;
        draw();
      });
    }
  };
  if(facts.conflict) {
    $("decision").textContent = "Conflicting readings";
    $("reason").textContent = "The high reading requires at least one word to fire. The low readings rule out every word it covers.";
    references([facts.conflict.positive, ...facts.conflict.negative]);
    return;
  }
  for(const [w,b] of words) b.setAttribute("aria-pressed",String(w===word));
  const node = words.get(word), parent = $("table");
  const box = node.getBoundingClientRect(), area = parent.getBoundingClientRect();
  if(box.top < area.top || box.bottom > area.bottom) parent.scrollTop += box.top - area.top;
  $("decision").textContent = `${label(word)}  ·  Alarm ${value(word)}  ·  Reference ${Number(ref.has(word))}`;
  if(cells.free.has(word)) {
    const i = planned.get(word);
    const name = data.follow[i-1][2] ? "alarm before" : "sticky after";
    $("reason").textContent = `A fires on every word allowed by the low readings. B clears only ${label(word)}. Both fit the capture. Read ${name} edge ${i} of the follow-up to tell them apart.`;
    button($("support"),`Compare at edge ${i}`,() => jumpTo(follow,i));
    const i0 = traces.findIndex(t => t.steps.some(s => s && s[1] === word));
    if(i0 >= 0) {
      const at = traces[i0].steps.findIndex(s => s && s[1] === word)+1;
      button($("support"),`Find in VCD ${i0+1}`,() => jumpTo(i0,at));
    }
  } else if(has(facts.off,word)) {
    const j = facts.off[word];
    $("reason").textContent = data.observations[j-1].signal === "alarm" ?
      "The direct reading was low at this word." :
      "Sticky was low. Every word since the last reset, including this one, must have been quiet.";
    references([j]);
  } else {
    const list = facts.on[word];
    const row = data.observations[list[0]-1];
    $("reason").textContent = row.signal === "alarm" ? "A direct reading caught the alarm high." :
      list.length === 1 ? "Sticky was high. This is the only distinct word since reset." :
      "Sticky was high. The low readings exclude every other word since reset.";
    references(list);
  }
}
function draw(focus=false) {
  const trace = runs[source], steps = trace.steps;
  const request = source === follow && !revealed;
  const twin = cells.free.has(word);
  const events = new Map(trace.samples.map(([i,signal,y]) => [i+signal,y]));
  const desired = new Set();
  if(request) {
    for(const i of planned.values()) desired.add(i);
  } else {
    for(const [i] of trace.samples) desired.add(i);
  }
  const count = steps.length;
  const slot = Math.max(44,10 + Math.min(8,Math.max(data.pins.length,data.inputs.length))*8);
  const lines = $("lines");
  const space = lines.clientWidth - parseFloat(getComputedStyle(lines).getPropertyValue("--label"));
  const size = Math.max(1,Math.min(count,Math.floor(space / slot)));
  const start = Math.max(0,Math.min(edge-1-Math.floor(size/2),count-size));
  const indices = Array.from({length:size},(_,j) => start+j+1);
  const textWidth = Math.max(3,Math.floor((space/size-6)/8));
  const retainFocus = focus || lines.contains(document.activeElement);
  $("source").selectedIndex = source;
  $("cursor").textContent = `${edge} / ${count}`;
  $("prev").disabled = edge === 1;
  $("next").disabled = edge === count;
  $("position").max = count;
  $("position").value = edge;
  $("position").setAttribute("aria-valuetext",`Edge ${edge} of ${count}`);
  $("jump").disabled = !desired.size || desired.size === 1 && desired.has(edge);
  $("jump").textContent = request ? "Next request" : "Next reading";
  $("jump").onclick = () => {
    const list = [...desired].sort((a,b) => a-b);
    jumpTo(source,list.find(n => n>edge) || list[0]);
  };
  lines.replaceChildren();
  lines.style.setProperty("--cols",size);
  function row(title, renderCell, cls) {
    const track = el("div",undefined,"track");
    for(const i of indices) {
      const item = renderCell(i,steps[i-1]);
      if(i===edge) item.classList.add("here");
      track.append(item);
    }
    lines.append(el("span",title,"name " + (cls || "")),track);
    return track;
  }
  row("Edge",i => {
    const b = el("button",i);
    b.id = "edge-"+i;
    b.tabIndex = i===edge ? 0 : -1;
    b.setAttribute("aria-pressed",String(i===edge));
    b.setAttribute("aria-label","Edge "+i);
    b.onclick = () => jumpTo(source,i,true);
    return b;
  });
  for(const [k,name] of [[0,"Drive"],[1,"Pins"]]) {
    if(k===0 && !data.inputs.length) continue;
    row(name,(i,s) => el("span",s ? bits(s[k],textWidth) : k===0 ? "rst" : "—",!s ? "blank" : ""));
  }
  const separator = () => lines.append(el("span",undefined,"boundary"));
  const beforeRise = trace.end !== null && trace.end%10000===4000;
  function curve(name,values,other,post) {
    const track = row(name,() => el("span"),other ? "compare" : "");
    const svg = document.createElementNS("http://www.w3.org/2000/svg","svg");
    const path = document.createElementNS(svg.namespaceURI,"path");
    const y = i => values[i-1] ? 5 : 22;
    svg.setAttribute("viewBox",`0 0 ${size*32} 27`);
    svg.setAttribute("preserveAspectRatio","none");
    svg.setAttribute("aria-hidden","true");
    if(other) svg.classList.add("other");
    const timed = post && beforeRise ? indices.filter(i => i<count) : indices;
    const d = timed.map((i,j) => `${j===0 ? "M0 " : "V"}${y(i)}H${(j+1)*32}`).join(" ");
    path.setAttribute("d",d);
    path.setAttribute("vector-effect","non-scaling-stroke");
    svg.append(path);
    track.append(svg);
  }
  const models = [];
  if(!facts.conflict) {
    const max = w => !cells.low.has(w);
    const series = twin ? [["A",max],["B",w => max(w) && w!==word]] :
      [["Reference", w => ref.has(w)], [cells.free.size ? "Possible" : "Recovered",max]];
    for(const [name,alarm] of series) {
      let latch = false;
      const raw = steps.map(s => Number(!!s && alarm(s[1])));
      const sticky = steps.map((s,j) => Number(latch = !!s && (latch || raw[j])));
      models.push({name,alarm:raw,sticky});
    }
  }
  for(const [signal,k,suffix,phase] of [["alarm",2,"alarm","pre"],["sticky",3,"sticky","post"]]) {
    separator();
    for(const [j,m] of models.entries()) {
      const tag = {Reference:"Ref", Recovered:"Learned"}[m.name] ?? m.name;
      curve(tag + " " + suffix,m[signal],j===1,k===3);
    }
    row((request ? "Ask " : "Read ") + phase,(i,s) => {
      const value = events.get(i+signal);
      if(value === undefined) return request && s && s[k] ? el("span","?","mark") : el("span","—","blank");
      const miss = models.length && !twin && models[0][signal][i-1] !== value;
      const box = el("span",value,miss ? "miss" : "mark");
      box.title = `${signal} ${value} at ${i}${miss ? ", differs from reference" : ""}`;
      return box;
    },"record");
  }
  // @score-row@
  const s = steps[edge-1];
  const describe = (signal,k) => {
    const y = events.get(edge+signal);
    if(y !== undefined) return `${signal} ${y}`;
    return request && s && s[k] ? `${signal} requested` : null;
  };
  const values = [describe("alarm",2),describe("sticky",3)].filter(Boolean);
  const heading = !s ? "Sampled reset" : values.length ? values.join(" · ") :
    request ? "No reading requested" : "No reading recorded";
  $("reading").textContent = `Edge ${edge}  ·  ${heading}`;
  let detail = !s ? "Reset clears sticky for the next segment." :
    (s[0] ? "Drive " + s[0] + " · " : "") + "Pins " + label(s[1]) + ".";
  if(s && models.length) {
    const before = beforeRise && edge===count;
    const predictions = models.map(m => m.name+" "+m.alarm[edge-1]+(before ? "" : "/"+m.sticky[edge-1]));
    detail += ` Predicted ${before ? "alarm" : "alarm/sticky"} · ${predictions.join(" · ")}.`;
  }
  $("sample").textContent = detail;
  $("phase").textContent = trace.end !== null ?
    `Capture stopped at the first mismatch, ${number(trace.end)} ps${beforeRise ? ", before the rising edge" : ""}. Only enabled readings count.` :
    request ? "Proposed drive. ? marks a requested reading. No answer is used here." :
    `${number(trace.samples.length)} recorded ${trace.samples.length===1 ? "reading" : "readings"}. Alarm before the edge, sticky after it. A dash means unobserved.`;
  $("trace-note").textContent = facts.conflict ? "Conflicting evidence prevents a consistent prediction." :
    twin ? `Simulated A and B differ only on ${label(word)}. Select another ? in the table to change the pair.` :
    "Traces show model predictions. Only the sample rows show readings.";
  if(retainFocus) $("edge-"+edge).focus({preventScroll:true});
}
function refresh(focus=false) {
  explain();
  draw(focus);
}
function selectStage(after) {
  revealed = after;
  facts = after ? data.final : data.initial;
  cells = math(facts);
  runs = traces.slice();
  if(data.follow) runs.push({
    title:after ? "Readback" : "Planned test", steps:data.follow, end:null,
    samples:after ? readings.map(r => [r.edge,r.signal,r.value]) : []
  });
  $("source").replaceChildren(...runs.map(t => el("option",t.title)));
  $("initial").setAttribute("aria-pressed",String(!after));
  $("final").setAttribute("aria-pressed",String(after));
  $("drive").textContent = after ? "View readback" : "View test";
  panel();
  if(facts.conflict) {
    const row = data.observations[facts.conflict.positive-1];
    source = point(row);
    edge = row.edge;
    refresh();
  } else if(cells.free.size) {
    word = planned.keys().next().value;
    const first = data.observations[0];
    source = first ? point(first) : 0;
    edge = first ? first.edge : 1;
    refresh();
  } else {
    const w = data.legal.find(w => differs(w) && planned.has(w)) ??
      data.legal.find(differs) ?? planned.keys().next().value ?? data.legal[0];
    showWord(w);
  }
}
$("source").onchange = event => {
  const n = event.target.selectedIndex;
  const i = runs[n].samples[0]?.[0] ?? (n===follow ? planned.values().next().value : 1);
  jumpTo(n,i);
};
$("lines").onkeydown = event => {
  const count = runs[source].steps.length;
  const target = {ArrowLeft:edge-1,ArrowRight:edge+1,Home:1,End:count}[event.key];
  if(target===undefined || event.ctrlKey || event.metaKey || event.altKey) return;
  event.preventDefault();
  jumpTo(source,Math.max(1,Math.min(target,count)),true);
};
$("prev").onclick = () => jumpTo(source,edge-1);
$("next").onclick = () => jumpTo(source,edge+1);
$("position").oninput = event => jumpTo(source,Number(event.target.value));
$("zip").onclick = () => download("diagnosis.zip",data.bundle);
$("initial").onclick = () => selectStage(false);
$("final").onclick = () => selectStage(true);
$("stages").hidden = !data.final;
$("design").textContent = `${data.top} / ${data.event}`;
document.title = `Alarm recovery · ${data.top} · WireWitness`;
if(data.assume.length) {
  $("assume").hidden = false;
  $("assume").textContent = "Conditional on " + data.assume.join(" and ");
}
$("plan").hidden = !data.price;
if(data.price) {
  const p = data.price;
  const clocks = p.clocks;
  $("drive").onclick = () => {
    const i = planned.get(word) ?? planned.values().next().value;
    jumpTo(follow,i);
    $("scope").scrollIntoView({block:"nearest"});
    $("edge-"+i).focus({preventScroll:true});
  };
  if(!p.within_budget) {
    $("budget").hidden = false;
    $("budget").textContent = `The requested limit of ${data.budget} direct readings is insufficient. This test needs ${p.minimum_direct}.`;
  }
  pair("costs","Readings",number(p.minimum_readings));
  pair("costs","Direct",number(p.direct_readings));
  pair("costs","Sticky",number(p.minimum_readings-p.direct_readings));
  pair("costs","Clocks",number(clocks));
  let bound = `At most ${p.clock_bound_at_direct} direct readings. ` +
    (p.clock_optimal ? "Shortest worst-case drive, including resets." :
     `Feasible drive, including resets. The lower bound is ${p.clock_lower} clocks.`);
  if(p.entry_states || p.distance_rows) {
    const proof = p.entry_states ? `Entry prices on ${p.entry_states} controller states` :
      `Distances over ${number(p.distance_rows)} states`;
    bound += ` ${proof} raise the bound from ${p.setup_lower} to ${p.clock_lower}.`;
  }
  if(p.prior_clocks > clocks) bound += ` The previous drive took ${p.prior_clocks}.`;
  $("bound").textContent = bound;
  if(p.first_split) {
    const first = planned.keys().next().value;
    $("split").textContent = `First test on ${label(first)} · ${number(p.first_split.if_low)} tables if low, ${number(p.first_split.if_high)} if high.`;
  }
}
pair("mapping","Pins, low bit first",data.pins.join(", ") || "No pins");
pair("mapping","Drive, low bit first",data.inputs.join(", ") || "No drive inputs");
$("checked").textContent = `Both native Rattle programs checked ${data.questions} diagnosis obligations. Counts of compatible tables and first-test splits come from host arithmetic.`;
const captures = data.captures.map((c,i) => `capture-${i+1}.vcd`);
$("command").textContent = [
  "./ww trial-diagnose project.json trial",...captures,
  ...(data.history ? ["--history","0"] : []),
  ...(data.budget === null ? [] : ["--raw-budget",data.budget]),
  ...(data.final ? ["--readback","readings.txt"] : []),
  "--replay diagnosis"
].join(" ");
pair("hashes","Transcript SHA-256",data.transcript);
if(data.answer) pair("hashes","Answers SHA-256",data.answer);
data.captures.forEach((c,i) => pair("hashes",`VCD ${i+1} SHA-256`,c.vcd_sha256));
// @score-panel@
selectStage(!!data.final);
let width = $("lines").clientWidth;
new ResizeObserver(() => {
  if($("lines").clientWidth !== width) {
    width = $("lines").clientWidth;
    draw();
  }
}).observe($("lines"));
})();
