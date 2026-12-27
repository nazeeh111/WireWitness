"use strict";
(() => {
const $ = query => document.querySelector(query);
const {cases,downloads} = JSON.parse($("#experiment").textContent);
const glyph = {failure:"1",clear:"0",ambiguous:"?",inconsistent:"×"};
const status = {failure:"Event detected",clear:"Event ruled out",ambiguous:"Still ambiguous",inconsistent:"Capture conflict"};
const noun = (n,word) => n+" "+word+(n===1?"":"s");
function tag(kind,text,cls) {
  const node = document.createElement(kind);
  if(text!=null) node.textContent = text;
  if(cls) node.className = cls;
  return node;
}
function button(id,text,act,label) {
  const node = tag("button",text);
  node.id = id;
  node.onclick = act;
  if(label) node.setAttribute("aria-label",label);
  return node;
}
function pressed(node,value) {
  node.setAttribute("aria-pressed",String(value));
}
function datum(key,value) {
  const wrap = tag("div");
  wrap.append(tag("dt",key),tag("dd",value));
  return wrap;
}
function focus(id) {
  $("#"+id)?.focus({preventScroll:true});
}

// Switch only between supplied scans of the same contract and sampling times.
// All but one bit must be identical. The missing case must list that bit as
// decisive for the same target, and both complete scans must agree with it.
function singleBit(item) {
  const r = item.report, target = r.focus.sample;
  if(r.status!=="compatible" || cases.length<3) return null;
  const key = c => JSON.stringify([c.report.binding.project,c.report.binding.netlist,
    c.report.anchor,c.report.event,c.report.settings,c.signals,c.report.focus.sample]);
  const contract = key(item), groups = new Map();
  outer: for(const [i,c] of cases.entries()) {
    if(c===item || c.report.status!=="compatible" || key(c)!==contract || item.rows.length!==c.rows.length) continue;
    let change;
    for(const [j,row] of item.rows.entries()) {
      const alt=c.rows[j];
      if(row.time!==alt.time) continue outer;
      if(row.word===alt.word) continue;
      for(let k=0;k<row.word.length;k++) {
        if(row.word[k]===alt.word[k]) continue;
        if(change) continue outer;
        change={at:j,pin:k};
      }
    }
    if(!change) continue;
    const {at,pin}=change, id=at+"/"+pin;
    if(!groups.has(id)) groups.set(id,{at,pin,indices:{}});
    const v=groups.get(id).indices;
    v[item.rows[at].word[pin]]=cases.indexOf(item);
    v[c.rows[at].word[pin]]=i;
  }
  for(const {at,pin,indices} of groups.values()) {
    if(Object.keys(indices).length!==3) continue;
    const absent=cases[indices["?"]].report.focus;
    const read=absent.nearest.find(x=>x.sample===at && x.signal===item.signals[pin]);
    if(absent.verdict!=="ambiguous" || !read || at<target) continue;
    const matches = [0,1].every(bit=>{
      const row=cases[indices[bit]].rows[target];
      return row.decided_at===at && row.verdict===(read.failure_if===bit?"failure":"clear");
    });
    if(matches) return {indices,at,pin};
  }
  return null;
}

let item, report, probe, target, through, start, paired, chosen, inspection;
// The selected launch and the sample being inspected may be far apart.
let cursor, columns;
const end = () => item.rows.length-1;
const sample = () => item.rows[target];
const limit = () => paired ? item.pair.end-1 : through;
const bad = () => report.status==="inconsistent";
const width = () => Math.min(item.rows.length,
  end()>=100 && globalThis.innerWidth<=560 ? end()>=1000 ? 4 : 5 : 8);
function show(i) {
  cursor=i;
  if(i<start || i>=start+width()) {
    start=Math.min(end()+1-width(),Math.max(0,i-2));
  }
}
function setTarget(i,restore=false) {
  target=Math.min(end(),Math.max(0,i));
  through=sample().delay>0 ? sample().decided_at : end();
  paired=false; chosen=null; inspection=null;
  show(target);
  render();
  if(restore) focus("t"+target);
}
function setLimit(i) {
  inspection=null;
  through=Math.max(target,Math.min(end(),i));
  show(through);
  render();
}
function setPair(read=null) {
  if(target!==item.pair.target) {
    target=item.pair.target;
    through=sample().decided_at ?? end();
  }
  paired=true; chosen=read;inspection=null;
  show(read?.sample ?? target);
  render();
  const mark=$("#chart .mark");
  if(mark) {
    const viewport=$("#chart");
    viewport.scrollTop=Math.max(0,mark.offsetTop-viewport.clientHeight/2);
  }
}
function useCase(i,restore) {
  item=cases[i]; report=item.report;
  probe=singleBit(item);
  document.title="WireWitness · "+report.top+" · Capture scan";
  $("h1").textContent=report.flag_audit?"Does the report fit?":"When did we know?";
  $("#top").textContent=report.top;
  $("#event").textContent=report.event;
  picker.querySelectorAll("option")[i].selected=true;
  $("#facts").replaceChildren(
    datum("Samples",item.rows.length),
    datum("Missing bits",item.rows.length*item.signals.length-report.known),
    datum("Decided later",report.delayed)
  );
  start=0;
  $("#histories").hidden=!item.pair;
  $("#recorded").disabled=!item.pair;
  $("#histories").title=item.pair?"Compare possible histories for sample "+item.pair.target:"";
  $("#target").max=String(end());
  $("#target").classList.toggle("wide",end()>999);
  $("#through").max=String(end());
  setTarget(report.focus.sample);
  evidence();
  if(restore) focus(restore);
}

// In a consistent capture, possible outcomes only shrink as evidence arrives.
// The saved first-decision clock therefore determines every intermediate view.
// For inconsistent captures the certificate gives no such intermediate claim.
function by(row) {
  if(bad()) return "inconsistent";
  if(row.sample>through) return null;
  return row.decided_at!=null && row.decided_at<=through ? row.verdict : "ambiguous";
}
function singleFlips(panel,changes) {
  const n=changes.count;
  panel.append(tag("h3",n?noun(n,"one-bit explanation"):"One bit cannot explain this"));
  if(!n) {
    panel.append(tag("p","No single binary probe, presence or flag change makes the whole trace consistent."));
    return;
  }
  panel.append(tag("p","Each change alone could explain all "+item.rows.length+" samples. Inspect a position. The recording stays unchanged."));
  const list=tag("div",null,"flipList");
  for(const [j,c] of changes.examples.entries()) {
    const id="flip"+j;
    const field=c.field==="report"?["Prior sticky","Alarm","Known","Valid"][c.bit]:
      (c.field==="present"?"Present":"Data")+" · lane "+c.bit;
    const b=button(id,null,()=>{
      target=c.source ?? c.report ?? c.sample;
      through=end();
      paired=false;chosen=null;inspection=c;
      show(c.sample);
      render();
      focus(id);
    },"Inspect "+field+" at sample "+c.sample+", "+c.before+" to "+c.after);
    pressed(b,inspection===c);
    const when=c.report!=null?"report "+c.report:c.source==null?"reset value":"no report in trace";
    b.title=c.name+" · sample "+c.sample+" · "+when;
    b.append(tag("span",field),tag("code",c.before+" → "+c.after),tag("small","Sample "+c.sample+" · "+when));
    list.append(b);
  }
  panel.append(list);
  if(n>changes.examples.length)
    panel.append(tag("p","First "+changes.examples.length+" shown. See timeline.csv for all "+n+" positions.","quiet"));
  if(target!==report.focus.sample)
    panel.append(button("returnFocus","Back to sample "+report.focus.sample,()=>setTarget(report.focus.sample,true)));
}
function describe() {
  const r=sample(), conflict=report.first_conflict;
  const result=paired?"ambiguous":by(r);
  let reason;
  if(bad()) {
    reason="No history matches the full capture. Sample "+conflict+" is the first contradiction.";
  } else if(paired) {
    reason=(report.flag_audit?"Both histories agree with the observed tap values through sample "+limit()+". The flag check is separate.":"The recordings match through sample "+limit()+".")+" The event at "+target+" differs between histories.";
  } else if(r.verdict==="ambiguous") {
    reason="Both outcomes at "+target+" remain possible through the last sample.";
  } else if(r.delay===0) {
    reason="The readings through sample "+target+" already settle the event at that edge.";
  } else {
    reason=(result==="ambiguous"?"Both outcomes fit through "+through+". ":"At sample "+target+" both outcomes fit. ")+
      "Sample "+r.decided_at+" decides it "+noun(r.delay,"clock")+" later.";
  }
  $("#targetTime").textContent="VCD tick "+r.time;
  const answer=$("#answer");
  answer.textContent=paired?(report.flag_audit?"Both fit the taps":"Both histories fit"):status[result];
  answer.className=result;
  $("#reason").textContent=report.flag_audit && !paired?"Tap evidence only. "+reason:reason;
  const panel=$("#compare");
  panel.replaceChildren();
  const flips=report.flag_audit?.single_flips;
  if(!paired && flips?.status==="checked") {
    singleFlips(panel,flips);
  } else if(paired && chosen) {
    panel.append(tag("h3","One decisive reading"),tag("p",chosen.signal+" @ "+chosen.sample,"kv"),
      tag("p","Across all histories through "+limit()+", a "+chosen.failure_if+" here implies the event and a "+(1-chosen.failure_if)+" rules it out."));
    if(item.lanes) panel.append(tag("p",readingSite(chosen)+". This needs a reliable reading of the same launch.","quiet"));
  } else if(target!==report.focus.sample) {
    panel.append(tag("h3","Scan focus"),
      button("returnFocus","Back to sample "+report.focus.sample,()=>setTarget(report.focus.sample,true)));
  } else if(probe && !paired) {
    const {pin,at,indices}=probe;
    const choices=tag("div",null,"switch");
    choices.setAttribute("role","group");
    choices.setAttribute("aria-label","Change one recorded bit");
    for(const [j,bit] of ["0","?","1"].entries()) {
      const i=indices[bit], id="reading"+j;
      const b=button(id,bit,()=>useCase(i,id),bit==="?"?"Hide this reading":"Use recorded "+bit);
      const answer=cases[i].rows[target].verdict;
      b.append(tag("small",answer==="ambiguous"?"Missing":answer==="failure"?"Event":"Clear"));
      pressed(b,cases[i]===item);
      choices.append(b);
    }
    panel.append(tag("h3","Change one reading"),tag("p",item.signals[pin]+" @ "+at,"kv"),
      choices,tag("p","Only this bit changes across the three captures. Choose ? to hide it.","quiet"));
  } else if(bad()) {
    panel.append(tag("h3","Check the recording"),tag("p","Inspect the reset edge, sample alignment and listed assumptions."));
  } else {
    panel.append(tag("h3",paired?"Two completions":"Selected sample"),
      tag("p",paired?"The paired traces stop at the last ambiguous sample. Each is one example.":"VCD tick "+r.time));
  }
}
function clock(i) {
  const name="Sample "+i+", VCD tick "+item.rows[i].time;
  if(paired) return tag("span",String(i),"index");
  const b=button("t"+i,i,()=>setTarget(i,true),"Inspect "+name.toLowerCase());
  b.title=name;
  pressed(b,target===i);
  b.setAttribute("tabindex",i===cursor?"0":"-1");
  b.onkeydown=event=>{
    const next={ArrowLeft:i-1,ArrowRight:i+1,Home:0,End:end()}[event.key];
    if(next==null) return;
    event.preventDefault();
    setTarget(next,true);
  };
  return b;
}
// Follow one event through physical lanes. Paging to a copy keeps the
// original event selected. The capture-wide audit stays independent.
function arrivals() {
  const path=$("#arrivals"), audit=report.flag_audit;
  path.replaceChildren();
  path.hidden=paired || !audit || !item.lanes;
  if(path.hidden) return;
  if(inspection?.field && inspection.field!=="report" && inspection.source==null) {
    path.append(tag("strong","Reset value · lane "+inspection.bit+" at "+inspection.sample),
      tag("p","This copy came from the pipeline's reset state, before launch 0. No report is due for it."));
    return;
  }
  const due=target+audit.delay, launch=target;
  const title=tag("div",null,"routeTitle");
  title.append(tag("strong","Launch "+launch));
  const waiting=due<audit.first_due;
  title.append(tag("span",waiting?"Warmup · no report":due>end()?"Due "+due+" · outside trace":"Report due at "+due));
  path.append(title);
  const line=tag("div",null,"laneList");
  const points=item.lanes.map((lane,i)=>({...lane,i})).sort((a,b)=>a.age-b.age);
  let excluded="";
  for(const {pin,age,i,marks,payloads} of points) {
    const at=launch+age, mark=marks[at], bit=item.rows[at]?.word[pin];
    const id="lane"+i;
    const raw=payloads?.[at];
    const dropped=raw==null?"Missing":"Missing · raw "+raw;
    const value=mark==null?"Outside trace":at>through?"After cutoff":mark==="0"?dropped:mark==="?"?"Mark unknown":bit==="?"?"Data unknown":"Read "+bit;
    if(!waiting && due<=through && mark==="0" && (raw==="0" || raw==="1")) {
      const alarm=item.rows[due].flags[2];
      if(alarm!=="?" && alarm!==raw && !excluded)
        excluded="Why not lane "+i+"? Its low mark hides a recorded "+raw+" at "+at+
          ". Raising that mark alone would require Alarm "+raw+" at "+due+". The recording says "+alarm+".";
    }
    const b=button(id,null,()=>{
      if(at>through) setLimit(at);
      else {show(at);plot()}
      focus(id);
    }, "Inspect lane "+i+" at sample "+at+" · "+item.signals[pin]+" · "+value);
    b.disabled=at>end();
    b.title=item.signals[pin]+" · age "+age;
    if(inspection && inspection.field!=="report" && inspection.bit===i && inspection.sample===at)
      b.classList.add("inspected");
    b.append(tag("small","Lane "+i+" · "+at),tag("span",value,at>through?"quiet":mark==="1"&&bit!=="?"?"clear":"ambiguous"));
    if(at>=start && at<start+width()) b.classList.add("inView");
    line.append(b);
  }
  if(!waiting && due<=end()) {
    const flags=due>through?"After cutoff":item.rows[due].flags;
    const b=button("deadline",null,()=>{
      if(due>through) setLimit(due);
      else {show(due);plot()}
      focus("deadline");
    },"Inspect flags at sample "+due+" · "+flags);
    b.className="deadline"+(due>=start && due<start+width()?" inView":"");
    if(inspection?.field==="report" && inspection.sample===due) b.classList.add("inspected");
    b.append(tag("small","Flags · "+due),due>through?tag("span",flags,"quiet"):
      tag("code",flags,due===audit.first_mismatch?.sample?"failure":""));
    line.append(b);
  }
  path.append(line);
  if(excluded && audit.single_flips?.status==="checked") path.append(tag("p",excluded,"laneNote"));
}
function plot() {
  columns=width();
  arrivals();
  const table=tag("table");
  table.setAttribute("aria-label", paired ? "Possible histories for the event at sample "+target : "Sampled signals and event verdicts");
  const cols=tag("colgroup");
  cols.append(tag("col",null,"pin"));
  const times=Array.from({length:width()},(_,i)=>i+start);
  times.forEach(()=>cols.append(tag("col")));
  table.append(cols);
  function row(name,cls,cell,heading=false) {
    const tr=tag("tr",null,cls);
    const label=tag("th");
    label.scope="row";
    label.append(name);
    tr.append(label);
    for(const i of times) {
      const td=tag(heading?"th":"td");
      if(heading) td.scope="col";
      if(i===target) td.classList.add("target");
      if(i===limit() && !bad()) td.classList.add("through");
      if(i>limit()) td.classList.add("after");
      if(paired) td.classList.add("frozen");
      else if(!heading) td.onclick=()=>setTarget(i,true);
      cell(td,i);
      tr.append(td);
    }
    table.append(tr);
  }
  row("Sample","ticks",(td,i)=>td.append(clock(i)),true);
  if(!paired && sample().delay>0 && times.includes(target) && times.includes(sample().decided_at)) {
    const tr=tag("tr",null,"latency");
    tr.append(tag("th","First decision"));
    const left=target-start, length=sample().delay+1;
    for(const [span,text] of [[left,""],[length,"+"+sample().delay],[width()-left-length,""]]) {
      if(!span) continue;
      const cell=tag("td");
      cell.colSpan=span;
      if(text) {
        cell.append(tag("span",text+" clk"));
        cell.title="From sample "+target+" to "+sample().decided_at;
      }
      tr.append(cell);
    }
    table.append(tr);
  }
  for(const [k,name] of item.signals.entries()) {
    for(const side of paired?["failure","clear"]:[""]) {
      const label=tag("span",null,"label");
      label.title=name;
      const signal=tag("span",null,"name");
      // Keep the index readable when neighboring signals share a long prefix.
      const parts=name.match(/^(.+?)(\[-?\d+\])$/);
      if(parts) signal.append(tag("span",parts[1],"stem"),tag("span",parts[2],"indexBit"));
      else signal.append(tag("span",name,"stem"));
      label.append(signal);
      if(side) label.append(tag("span",glyph[side],"bit "+side));
      const at=i=>paired?item.pair[side][i]?.[k]:item.rows[i]?.word[k];
      const cls=paired?"signal paired "+side+(side==="failure"?" first":""):"signal";
      row(label,cls,(td,i)=>{
        const bit=at(i), prev=at(i-1);
        if(bit==null) {
          td.classList.add("blank");
          td.textContent="–";
          td.title="Beyond the two histories";
          return;
        }
        td.title=name+" @ "+i+" = "+bit;
        if(!paired && item.lanes?.some(l=>l.pin===k && i===target+l.age))
          td.classList.add("arrival");
        if(inspection && inspection.field!=="report" && i===inspection.sample && item.lanes?.[inspection.bit].pin===k)
          td.classList.add("inspected");
        if(bit==="?") td.classList.add("unknown");
        else {
          const trace=tag("span",null,"trace "+(bit==="1"?"high":"low")+(side?" "+side:""));
          if(i!==start && prev!=="?" && bit!==prev) trace.classList.add("transition");
          td.append(trace);
        }
        td.append(tag("span",bit,"value"));
        if(paired && item.pair.clear[i][k]!==item.pair.failure[i][k]) td.classList.add("changed");
        if(paired ? chosen?.sample===i && chosen.signal===name : probe && probe.pin===k && probe.at===i && target===report.focus.sample) td.classList.add("mark");
      });
    }
  }
  if(!paired) {
    if(report.flag_audit) {
      const issue=report.flag_audit.first_mismatch;
      for(const [k,name] of ["Valid","Known","Alarm","Prior sticky"].entries()) {
        row(name,"reported",(td,i)=>{
          const bit=item.rows[i].flags[k];
          td.title="Recorded "+name.toLowerCase()+" at sample "+i+" · "+bit;
          td.textContent=bit;
          if(bit==="?") td.classList.add("unknown");
          if(inspection?.field==="report" && i===inspection.sample && k===3-inspection.bit)
            td.classList.add("inspected");
          if(issue && i>=issue.reports.start && i<=issue.sample) td.classList.add("chain");
          if(i===target+report.flag_audit.delay && i>=report.flag_audit.first_due) td.classList.add("due");
          if(issue && i===issue.sample && bit!=="?" && issue.expected.every(word=>word[k]!==bit))
            td.classList.add("conflict");
        });
      }
    }
    function verdict(td,i,value) {
      const text=value?status[value]:"Beyond the selected interval";
      td.title="Sample "+i+" · "+text;
      td.setAttribute("aria-label",text);
      td.append(tag("span",value?glyph[value]:"–","flag "+(value||"quiet")));
    }
    row("At each edge","outcomes",(td,i)=>verdict(td,i,item.rows[i].online));
    row(bad()||through===end()?"Full trace":"Through "+through,"outcomes",(td,i)=>verdict(td,i,by(item.rows[i])));
  }
  $("#chart").replaceChildren(table);
  const paging=width()<item.rows.length;
  $(".pager").hidden=!paging;
  if(paging) {
    $("#pageBack").disabled=start===0;
    $("#pageNext").disabled=start+width()===item.rows.length;
    $("#range").textContent=start+"–"+(start+width()-1)+" of "+item.rows.length+" samples";
  }
}
function controls() {
  const r=sample(), before=r.delay>0 && through<r.decided_at;
  pressed($("#recorded"),!paired);
  pressed($("#histories"),paired);
  $("#prev").disabled=target===0;
  $("#next").disabled=target===end();
  $("#target").value=String(target);
  const legend=$("#legend");
  legend.replaceChildren();
  function swatch(text,cls) {
    const k=tag("span",null,cls);
    k.append(tag("i"),text);
    legend.append(k);
  }
  if(paired) {
    swatch("1 · Event","failure"); swatch("0 · Clear","clear");
  } else swatch("Missing bit","ambiguous");
  const jump=$("#jump");
  $(".seek").hidden=paired || bad() || target===end();
  $("#last").textContent=through;
  $("#through").min=String(target);
  $("#through").value=String(through);
  $("#through").setAttribute("aria-valuetext","Through sample "+through);
  jump.hidden=r.delay==null || r.delay===0;
  jump.textContent=before?"See sample "+r.decided_at:"Stop at "+(r.decided_at-1);
  jump.onclick=()=>setLimit(before?r.decided_at:r.decided_at-1);
  $("#explain").textContent=paired?
    "Upper traces show a history with the event at "+target+". Lower traces show one without it. Dashes mark the end of the pair.":
    bad()?"The lower row marks the entire capture inconsistent, even where a shorter prefix gave an answer.":
    "Pick a sample to inspect. Event values use 1 for detected, 0 for ruled out and ? for either outcome.";
}
function readingSite(read) {
  const j=item.lanes.findIndex(lane=>item.signals[lane.pin]===read.signal);
  const audit=report.flag_audit, due=report.focus.sample+audit.delay;
  const later=due>=audit.first_due && read.sample>due;
  return (j<0?"Extra probe":"Installed lane "+j)+(later?" · after report "+due:"");
}
function readings() {
  const f=report.focus;
  $("#alternatives").hidden=!item.pair;
  if(!item.pair) return;
  const count=f.single_reads;
  $("#alternativeTitle").textContent=count? noun(count,"decisive reading"):"No single reading suffices";
  $("#alternativeNote").textContent="With samples 0–"+(item.pair.end-1)+", "+
    (count?"each option alone settles the event at "+f.sample+". Select one to compare the two histories.":
      "no missing bit in this menu can decide the event at "+f.sample+" for both values.")+
    (count>f.nearest.length?" Showing the nearest "+f.nearest.length+".":"");
  if(item.lanes && count) $("#alternativeNote").textContent+=" These are reliable measurements you would need to obtain. They do not change the flag audit.";
  const list=$("#reads");
  list.replaceChildren();
  for(const [i,read] of f.nearest.entries()) {
    const id="read"+i;
    const b=button(id,null,()=>{setPair(read);focus(id)});
    const site=tag("span",null,"readSite");
    site.append(tag("code",read.signal+" @ "+read.sample));
    if(item.lanes) site.append(tag("small",readingSite(read)));
    b.append(site,tag("span","Event if "+read.failure_if,"pick-bit"));
    pressed(b,read===chosen);
    list.append(b);
  }
}
function save(name,file) {
  const bytes=Uint8Array.from(atob(file.data),c=>c.charCodeAt(0));
  const url=URL.createObjectURL(new Blob([bytes],{type:"application/octet-stream"}));
  const a=tag("a");
  a.href=url;a.download=name;
  document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),30000);
}
function flagAudit(audit) {
  const panel=$("#flagAudit");
  panel.hidden=!audit;
  panel.replaceChildren();
  if(!audit) return;
  panel.className=audit.status;
  const buttons=tag("div");
  const box=tag("div"), issue=audit.first_mismatch;
  panel.append(box);
  if(issue) {
    const e=issue.reports, t=issue.sample;
    const when=e.needs_reset?"The prefix conflicts with the measured reset.":
      e.start===t?"This report alone conflicts with the tap readings.":
      "With the taps fixed, reports "+e.start+"–"+t+" conflict for either incoming sticky value.";
    box.append(tag("h3","First flag mismatch at sample "+t),
      tag("p","Recorded "+issue.observed+" · expected "+issue.expected.join(" or ")+
        " in valid, known, alarm, sticky order. "+when+" This check uses the full capture."));
    buttons.append(button("reportEdge",issue.source==null?"Warmup "+t:"Report "+t,()=>{
      // A reporting edge is not a new launch. Keep the event that produced it.
      setTarget(issue.source ?? t);
      through=Math.max(through,t);
      show(t);
      render();
      focus("reportEdge");
    }));
    if(issue.source!=null && issue.source!==t)
      buttons.append(button("launchEdge","Launch "+issue.source,()=>setTarget(issue.source,true)));
  } else if(audit.status==="inconsistent_inputs") {
    box.append(tag("h3","Check the taps first"),
      tag("p","Input readings conflict at sample "+audit.input_conflict+". "+
        (audit.single_flips?.status==="checked"?"Each proposed change must also fit the full flag history.":"Reporter flags were not compared.")));
  } else {
    box.append(tag("h3",audit.status==="match"?"All "+audit.exact+" flag words match":"A compatible flag history exists"),
      tag("p",audit.exact+" exact · "+audit.partial+" partial. Blue labels show the recorded flags. "+
        "The flag check uses the full capture. The first report is due at sample "+audit.first_due+"."));
  }
  if(downloads?.["flag-lab.zip"]) {
    const peer=cases.findIndex(c=>c!==item && c.report.flag_audit);
    if(peer>=0) {
      const swap=button("switchAudit",issue?"Restore Known":"Flip Known at 141",()=>useCase(peer,"switchAudit"));
      swap.className="switchAudit";
      buttons.append(swap);
    }
  }
  if(buttons.children.length) panel.append(buttons);
}
function evidence() {
  const r=report,d=$("#details");
  $("#proof").textContent=r.proof==="rattle"?
    "Rattle checked "+noun(r.questions,"obligation")+", including "+noun(r.transfers,r.pipeline?"first-reading check":"capture transfer")+".":
    "Unchecked report";
  const files=$("#downloads");
  files.replaceChildren();
  d.replaceChildren();
  const add=(k,v)=>d.append(tag("dt",k),tag("dd",v));
  add("Starting states",r.anchor==="reset"?"Immediately after the measured reset edge":"Any reachable state");
  add("Clock",r.settings.clock);
  const warning=$("#resetAssumption"),assumed=r.reset_assumption;
  warning.hidden=!!r.settings.reset;
  const level=assumed?" ("+assumed.signal+"="+assumed.inactive+")":"";
  warning.textContent=r.settings.reset?"":"Reset assumed inactive"+level+" throughout the retained capture. Use --reset-net PATH to check it.";
  add("Reset",r.settings.reset ? r.settings.reset+" · checked at retained edges" : "Assumed inactive"+level);
  add("Skipped edges",r.settings.skip);
  add(r.delivery?"Masked or unknown bits":"Mapped X or Z bits",r.unknown);
  flagAudit(r.flag_audit);
  if(r.flag_audit) {
    add("Report bus",r.flag_audit.bus+" · valid, known, alarm, prior sticky");
    add("Report delay",noun(r.flag_audit.delay,"clock"));
    add("Monitor SHA-256",r.flag_audit.monitor_sha256);
  }
  const delivery=$("#delivery");
  delivery.hidden=!r.delivery;
  if(r.delivery){
    const a=r.delivery;
    if(r.flag_audit) delivery.hidden=true;
    delivery.textContent=(a.lost?"All copies of event "+a.first_lost+" were marked missing. A lost event can affect a valid alarm only if a report was owed. This count includes startup and deadlines beyond the recording. ":"")+
      "Across "+a.lanes+" lanes, "+a.received+" events had a marked copy, "+a.lost+" had none, "+a.uncertain+" had unknown coverage and "+a.pending+" were still in flight.";
    if(r.flag_audit) add("Delivery",delivery.textContent);
    add("Missing all copies",a.lost);
    add("Presence flags","Only high marks supply event evidence."+(r.flag_audit?" For an unknown mark, the flag audit tries both absence and delivery of the recorded value.":""));
    for(const [name,path] of Object.entries(r.settings.present)) add("Present · "+name,path);
  }
  add("Unmapped tap samples",(item.signals.length-r.mapped_channels)*item.rows.length);
  add("Event",r.event);
  add("RTL assumptions",r.assume.join(" · ") || "None");
  if(r.pipeline) add("Pipeline",noun(r.pipeline.depth,"stage")+" · "+noun(r.pipeline.distinct_rows,"distinct observation pattern"));
  else add("Control table",noun(r.states,"state")+" · "+noun(r.moves,"move"));
  add("Trace range",item.rows[0].time+"–"+item.rows[end()].time+" VCD ticks");
  for(const [name,path] of Object.entries(r.settings.map)) add(name,path);
  for(const name of ["flag-lab.zip","timeline.csv","capture.vcd","evidence.zip"]) {
    const file=item.downloads[name] ?? (r.flag_audit && downloads?.[name]);
    if(!file) continue;
    const b=button("download-"+name.split(".")[0],name,()=>save(name,file),"Download "+name);
    b.append(tag("small",file.bytes.toLocaleString("en-US")+" B"));
    files.append(b);add(name+" SHA-256",file.sha ?? file.sha256);
  }
  if(!files.children.length) files.append(tag("p","Use the files beside this report."));
  for(const [name,sha] of Object.entries(r.binding)) {
    if(typeof sha==="string") add(name+" SHA-256",sha);
  }
}
function render() {
  controls();
  plot();
  describe();
  readings();
}
const picker=$("#cases");
picker.hidden=cases.length<2;
for(const [i,c] of cases.entries()) {
  const e=tag("option",c.label);
  e.value=String(i);
  picker.append(e);
}
picker.onchange=()=>useCase(Number(picker.value));
$("#target").onchange=event=>{
  const x=event.target.value;
  setTarget(x!=="" && Number.isInteger(Number(x)) ? Number(x) : target);
};
$("#prev").onclick=()=>setTarget(target-1);
$("#next").onclick=()=>setTarget(target+1);
$("#through").oninput=()=>setLimit(Number($("#through").value));
$("#recorded").onclick=()=>{paired=false;chosen=null;inspection=null;show(target);render()};
$("#histories").onclick=()=>setPair();
function page(direction) {
  start=Math.max(0,Math.min(end()+1-width(),start+direction*width()));
  cursor=target>=start && target<start+width()?target:start;
  plot();
}
$("#pageBack").onclick=()=>page(-1);
$("#pageNext").onclick=()=>page(1);
globalThis.addEventListener?.("resize",()=>{
  if(columns===width()) return;
  const active=document.activeElement?.id;
  start=Math.min(start,item.rows.length-width());
  show(cursor);
  plot();
  if(active) focus(active);
});
function openExample() {
  const index=globalThis.location?.hash==="#flags"?
    cases.findIndex(c=>c.report.flag_audit?.status==="mismatch"):0;
  useCase(Math.max(0,index));
}
globalThis.addEventListener?.("hashchange",()=>{
  if(globalThis.location.hash==="#flags") openExample();
});
openExample();
})();
