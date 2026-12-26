"use strict";
const by=id=>document.getElementById(id);
const set=(id,text)=>{by(id).textContent=text;};
const node=(tag,text="",cls="")=>{
  const el=document.createElement(tag);
  el.textContent=text;
  if(cls) el.className=cls;
  return el;
};
const data=JSON.parse(by("experiment").textContent);
const traces=data.runs;
const labels=Object.entries(data.curve.control.ages).sort((a,b)=>a[1]-b[1]);
const size=traces.switched.rows.length;
const real=key=>traces[key].rows.map(r=>r.present);
const presets={switched:real("switched"),fixed:real("fixed"),both:Array(size).fill(3)};
const delay=data.curve.delay, startup=delay+data.curve.history;
const truth=traces.switched.rows.map(r=>r.event_in);
const narrow=window.matchMedia("(max-width: 700px)");
const lane=["Denied request","Tap A","Tap B","Alarm","Known"];
let at=4, mask=[...presets.switched];

function identify(flags) {
  return Object.keys(presets).find(key=>presets[key].every((v,i)=>flags[i]===v))||"edited";
}

// Use the recorded input on each present lane. For local edits only,
// reconstruct the clean line from the circuit and the reference signal.
function analyze(flags) {
  const key=identify(flags), actual=traces[key]?.rows;
  const bits=[1,2].map((age,j)=>flags.map((m,t)=>{
    if(!(m & (1<<j))) return null;
    if(actual) return (actual[t].tap>>j)&1;
    return t>=age ? truth[t-age] : data.curve.control.reset[age-t-1];
  }));
  const answers=flags.map((_,t)=>{
    const first=bits[0][t+1], next=bits[1][t+2];
    const end=first!=null?t+1:next!=null?t+2:size;
    return {end,value:first??next??null,delivery:t+2>=size?"pending":end===size?"lost":"received"};
  });
  const expected=truth.map((_,t)=>t<startup?null:truth[t-delay]);
  const alarm=expected.map((v,t)=>{
    if(v==null) return null;
    if(actual) return actual[t].alarm;
    return bits[1][t-delay+2]??bits[0][t-delay+1]??0;
  });
  const known=flags.map((_,t)=>t<startup?null:actual?actual[t].known:
    Number(answers[t-delay].value!=null));
  return {key,actual,bits,answers,expected,alarm,known};
}

function verifyPresets() {
  for(const [name,run] of Object.entries(traces)){
    const model=analyze(presets[name]);
    let held=0;
    for(const [t,r] of run.rows.entries()){
      const q=model.answers[t];
      const verdict=q.value==null?"ambiguous":q.value?"failure":"clear";
      const due=t>=startup?model.answers[t-delay].value??0:0;
      const known=Number(t>=startup&&model.answers[t-delay].value!=null);
      if(r.known!==known||verdict!==r.verdict || (r.decided??size)!==q.end || r.delivery!==q.delivery ||
        r.valid!==Number(t>=startup)||r.alarm!==due||r.sticky!==held||r.event_in!==truth[t])
        throw Error("Recording does not match the timing contract");
      held|=r.alarm;
    }
  }
}

function control(id,text,pressed,description,fn,cls){
  const b=node("button",text,cls);
  b.id=id;
  b.type="button";
  b.title=description;
  b.setAttribute("aria-label",description);
  b.setAttribute("aria-pressed",String(pressed));
  b.onclick=()=>{fn();render();by(id)?.focus({preventScroll:true});};
  b.onkeydown=event=>{
    if(!["ArrowLeft","ArrowRight","Home","End"].includes(event.key)) return;
    event.preventDefault();
    const [row,i]=id.split("-");
    const delta=event.key==="ArrowLeft"?-1:1;
    const t=event.key==="Home"?0:event.key==="End"?size-1:Math.min(size-1,Math.max(0,Number(i)+delta));
    if(row==="event"||!by(row+"-"+t)) {
      at=t;
      render();
    }
    by(row+"-"+t)?.focus({preventScroll:true});
  };
  return b;
}

function path(svg,d,style){
  if(!d) return;
  const p=document.createElementNS("http://www.w3.org/2000/svg","path");
  p.setAttribute("d",d);
  p.setAttribute("class",style);
  svg.append(p);
}

function draw(model){
  const plot=by("plot"), span=narrow.matches?7:size;
  const begin=Math.max(0,Math.min(size-span,at-1));
  plot.style.setProperty("--span",span);
  plot.replaceChildren();
  for(let t=begin;t<begin+span;t++){
    const btn=control("event-"+t,t,t===at,"Inspect event "+t,()=>{at=t;},"tick");
    btn.tabIndex=t===at?0:-1;
    plot.append(btn);
  }
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
  svg.setAttribute("viewBox","0 0 "+(span*100)+" 500");
  svg.setAttribute("preserveAspectRatio","none");
  svg.setAttribute("aria-hidden","true");
  const targets=[at,at+1,at+2,at+delay,at+delay];
  const rows=[truth,...model.bits,model.alarm,model.known];

  for(const [j,values] of rows.entries()){
    let wave="",hatch="",miss="";
    const tap=j===1||j===2;
    for(let t=begin;t<begin+span;t++){
      const selected=t===targets[j], value=values[t], known=value!=null;
      const x=(t-begin)*100, y=j*100;
      const missed=j===3&&known&&model.expected[t]!==value;
      const uncertain=j===4&&value===0;
      const desc=lane[j]+" at "+t+", "+(known?value:tap?"missing":"waiting for startup");
      const cls="bit"+(selected?" selected":"")+(missed||uncertain?" missed":"");
      let cell;
      if(tap){
        cell=control("lane"+j+"-"+t,known?value:"×",known,
          desc+". "+(known?"Hide":"Restore")+" this reading",()=>{mask[t]^=1<<(j-1);},cls);
        // The arrow keys walk the row. Only its selected cell is a tab stop.
        cell.tabIndex=t===Math.min(size-1,targets[j])?0:-1;
      } else {
        cell=node("span",known?value:"–",cls);
        cell.title=desc;
        cell.setAttribute("aria-label",desc);
      }
      plot.append(cell);
      if(known){
        const level=y+(value?18:82);
        wave+=(t===begin||values[t-1]==null?"M"+x+" "+level:"V"+level)+"H"+(x+100);
      } else if(tap){
        for(const dx of [8,33,58]){
          hatch+="M"+(x+dx)+" "+(y+12)+"l-8 12M"+(x+100-dx)+" "+(y+88)+"l8 -12";
        }
      }
      if(missed) miss+="M"+(x+3)+" "+(y+82)+"v-64h94v64";
    }
    path(svg,hatch,"hatch");
    path(svg,wave,j===0?"ref":j===4?"receipt":"wave");
    path(svg,miss,"expected");
  }
  // Connect adjacent cells at their boundaries, leaving the digits clear.
  let thread="";
  for(let j=1;j<targets.length;j++){
    if(targets[j]>=size) break;
    const a=(targets[j-1]-begin)*100+50,b=(targets[j]-begin)*100+50;
    thread+="M"+a+" "+(j*100-30)+"L"+b+" "+(j*100+30);
  }
  path(svg,thread,"thread");
  plot.append(svg);
}

function inspect(model) {
  const q=model.answers[at], due=at+delay;
  const fired=due<size&&at>=data.curve.history;
  const lost=q.delivery==="lost", alarm=model.alarm[due];
  const missed=fired&&alarm!==truth[at];
  set("selected","Event "+at+"  /  "+(at<data.curve.history?"Startup":"Due "+due));
  set("finding",missed?"Missed alarm":lost?"Both copies lost":
    q.value==null?"Still in flight":q.value?"Request detected":"Event ruled out");
  by("finding").className=lost?"bad":q.value===1?"found":"";
  const reason=lost?"Either input fits these readings.":
    q.value==null?"The trace ends before the last copy arrives.":
    "Tap "+(q.end===at+1?"A":"B")+" settles the event at sample "+q.end+".";
  const effect=!fired?(at<data.curve.history?"This event falls in the two-sample warmup.":
    "The deadline falls outside this recording."):missed?
    "At "+due+" the alarm stays low. Known also falls to 0, warning that the denial could have been missed.":
    lost?"Known is 0. The low alarm cannot rule out a denied request.":
    "At "+due+" the alarm reads "+alarm+", matching the reference.";
  set("explanation",reason+" "+effect);
  const steps=by("steps");
  steps.replaceChildren();
  function step(t,signal,word,kind=""){
    const li=node("li","",kind);
    li.append(node("span",String(t).padStart(2,"0")),node("span",signal),node("b",word));
    steps.append(li);
  }
  step(at,"Denied · reference",truth[at]);
  for(let j=0;j<2;j++){
    const t=at+j+1,v=model.bits[j][t];
    step(t,"Tap "+(j?"B":"A"),t>=size?"Outside":v??"Missing",
      t>=size?"":v==null?"bad":"found");
  }
  step(due,"Alarm",due>=size?"Outside":alarm??"Startup",missed?"bad":"");
  step(due,"Known · 7-bit RTL",!fired?(due>=size?"Outside":"Startup"):
    model.known[due]?"1 · Known":"0 · Unknown",!fired?"":model.known[due]?"found":"bad");
  const b=by("compare");
  if(at!==4){
    b.textContent="Follow the pulse at 4";
    b.onclick=()=>select(model.key==="edited"?"switched":model.key,4);
  }else{
    const fixed=model.key==="fixed";
    b.textContent=fixed?"Switch lanes at 6 →":"Keep tap B at 6 →";
    b.onclick=()=>select(fixed?"switched":"fixed",4);
  }
  const total=model.answers.filter(x=>x.delivery!=="pending").length;
  const hit=model.answers.filter(x=>x.delivery==="received").length;
  by("delivery").replaceChildren(node("strong",hit+" of "+total),
    document.createTextNode(" events covered · 2 still in flight"));
}

function histories(model){
  const target=model.answers[at], cutoff=target.end;
  set("window","Through "+(cutoff-1));
  set("meaning","These event streams differ at sample "+at+" and match every reading "+
    (cutoff===size?"in the capture.":"before tap "+(cutoff===at+1?"A":"B")+" settles the question at "+cutoff+"."));
  const pair=by("pair");
  pair.replaceChildren();
  for(const [j,label] of ["Time","Clear","Denied"].entries()){
    pair.append(node("b",label));
    for(let t=0;t<size;t++){
      const cls=(j===0?"index ":"")+(t===at?"difference":t>=cutoff?"unseen":"");
      const v=model.answers[t];
      const bit=t>=cutoff?"·":t===at?j-1:v.end<cutoff?v.value:0;
      pair.append(node("span",j?bit:t,cls));
    }
  }
  const choices=labels.filter(([,a])=>at+a<cutoff);
  set("reading",choices.length===1?"Only one extra reading in this interval would decide it.":
    "Any of these "+choices.length+" readings would settle it on its own.");
  const box=by("options");
  box.replaceChildren();
  for(const [name,a] of choices){
    const el=node("span",name+" ");
    el.append(node("b","@"+(at+a)));
    box.append(el);
  }
}

function render(){
  const model=analyze(mask);
  for(const id of Object.keys(presets)) by(id).setAttribute("aria-pressed",String(id===model.key));
  set("mode",model.actual?"Icarus VCD":"Local edit");
  by("event").value=String(at);
  set("clock",at+" / 15");
  by("prev").disabled=at===0;
  by("next").disabled=at===size-1;
  draw(model);
  inspect(model);
  histories(model);
}
function select(key,t){
  at=t;
  mask=[...presets[key]];
  render();
}
function download(name){
  const bytes=Uint8Array.from(atob(data.downloads[name].data),c=>c.charCodeAt(0));
  const link=document.createElement("a");
  const url=URL.createObjectURL(new Blob([bytes],{type:"application/octet-stream"}));
  link.href=url;
  link.download=name.split("/").at(-1);
  document.body.append(link);
  link.click();link.remove();
  setTimeout(()=>URL.revokeObjectURL(url),30000);
}
function highlight(){
  const hash=location.hash;
  for(const a of document.querySelectorAll(".rail a:not(.mark)")){
    if(a.getAttribute("href")===(hash&&hash!=="#top"?hash:"#timeline"))
      a.setAttribute("aria-current","location");
    else a.removeAttribute("aria-current");
  }
}
function init(){
  verifyPresets();
  for(const name of Object.keys(presets)) by(name).onclick=()=>select(name,at);
  by("reset").onclick=()=>select("switched",4);
  by("prev").onclick=()=>{if(at>0){at--;render();}};
  by("next").onclick=()=>{if(at<size-1){at++;render();}};
  by("event").oninput=()=>{at=Number(by("event").value);render();};
  narrow.addEventListener("change",render);
  window.addEventListener("hashchange",highlight);
  highlight();
  for(const point of data.curve.points){
    const tr=node("tr"), info=point.monitor;
    for(const val of [point.bits,info.ages.join(", "),point.cost,data.curve.mapping[point.name].route.logic_cells])
      tr.append(node("td",val));
    const button=node("button",point.name+" ↓");
    button.setAttribute("aria-label","Download "+point.rtl);
    button.dataset.save="curve/"+point.rtl;
    const td=node("td");
    td.append(button);tr.append(td);
    by("prices").append(tr);
  }
  const q=data.qualified, row=node("tr","","qualified");
  const bits=node("th",q.monitor.data_bits+" · Known");
  bits.setAttribute("scope","row");
  row.append(bits);
  for(const v of [q.pins.map(p=>p.age).join(", "),q.fixed_probe_cost,q.mapping.route.logic_cells])
    row.append(node("td",v));
  const save=node("button","q7 ↓"), td=node("td");
  save.setAttribute("aria-label","Download 7-bit monitor with Known");
  save.dataset.save="qualified/monitor.sv";
  td.append(save);row.append(td);by("prices").append(row);
  for(const b of document.querySelectorAll("[data-save]")) b.onclick=()=>download(b.dataset.save);
  set("commands",data.commands);
  set("digest","ZIP · SHA-256 "+data.downloads["denied-lab.zip"].sha256);
  render();
}
init();
