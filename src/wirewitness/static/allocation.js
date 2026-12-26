"use strict";
const by = id => document.getElementById(id);
const set = (id,text) => { by(id).textContent = text; };
const node = (tag, text="", style="") => {
  const result = document.createElement(tag);
  result.textContent = text;
  if (style) result.className = style;
  return result;
};
const data = JSON.parse(by("experiment").textContent);
const r = data.report, points = r.points, lab = data.captures;
const pipeline = r.control?.kind==="pipeline";
const losses = r.control?.erasures||0;
const number = n => n.toLocaleString("en-US");
const states = n => pipeline && n>9999 ? "2^"+Math.round(Math.log2(n)) : number(n);
const exact = n => pipeline ? BigInt(n).toString() : String(n);
const unit = (n, label) => number(n)+" "+label+(n===1?"":"s");
const names = indices => indices.map(i=>r.actions[i].name).join(" + ");
const file = Object.keys(data.downloads).find(name => name.endsWith(".zip"));
const deep=file==="delayed-input.zip";
let current, witness = 0, pair = 0;

function download(name) {
  const bytes = Uint8Array.from(atob(data.downloads[name].data),c=>c.charCodeAt(0));
  const a=node("a");
  a.href=URL.createObjectURL(new Blob([bytes],{type:"application/octet-stream"}));
  a.download=name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
}

function read(id, max, empty) {
  const field=by(id);
  if (field.validity?.badInput) return NaN;
  if (field.value==="") return empty;
  if (!/^\d+$/.test(field.value)) return NaN;
  // Pipeline counts are exact powers of two, but user limits need not be.
  if (id==="bits" && max>512) {
    if(field.value.length>155) return NaN;
    const count=BigInt(field.value);
    return count<=(1n<<512n) ? count : NaN;
  }
  const value=Number(field.value);
  return value<=max ? value : NaN;
}

// Match the CLI. Prices of incomplete curves are proved only on their covered suffix.
function decide(bits, budget, rate, named=false) {
  if ([bits,budget,rate].some(Number.isNaN)) return {message:"Use whole numbers within the limits. State counts start at one."};
  if (!points.length) return {message:"No exact report at this deadline."};
  const fits=points.filter(q=>(named?q.states:q.bits)<=bits);
  if (!fits.length) {
    return {message:bits < (named?r.minimum_states_lower:Math.ceil(Math.log2(r.minimum_states_lower)))
      ?"Even the full menu needs at least "+states(r.minimum_states_lower)+" data states."
      :"Unknown at this storage limit. The search stopped before resolving it."};
  }
  const available=fits.filter(q=>q.cost<=budget);
  if (!available.length) return {message:"This data limit requires a probe budget of at least "+number(fits.at(-1).cost)+"."};
  const cost=q=>q.bits*rate+q.cost;
  available.sort((a,b)=>cost(a)-cost(b) || a.cost-b.cost || a.states-b.states);
  const q=available[0];
  const prefix=!rate||r.complete ? "Minimum" : "Feasible";
  const message=rate ? prefix+" total "+number(cost(q))+" with "+q.name+" · "+number(q.cost)+" for probes + "+number(q.bits*rate)+" for data."
    :prefix+" probe price "+number(q.cost)+" with "+q.name+".";
  return {q, message};
}

function priceRows() {
  const root=by("frontier"), header=node("div","","keys");
  for (const label of ["States","Bits","Purchase","Price"]) header.append(node("span",label));
  root.append(header);
  for (const q of points) {
    const btn=node("button","","slot");
    btn.id="choice-"+q.name;
    btn.append(node("span",states(q.states)),node("span",number(q.bits)),
               node("span",names(q.selected)||"No added probes"),node("strong",number(q.cost)));
    btn.setAttribute("aria-label", (pipeline?states(q.states)+" data states":unit(q.states,"data state"))+", "+unit(q.bits,"bit")+", "+
      (names(q.selected)||"no added probes")+", price "+q.cost);
    btn.onclick=()=>inspect(q);
    root.append(btn);
  }
}

function recommend(){
  const named=by("use-states").getAttribute("aria-pressed")==="true";
  const cap=read("bits",named?2**512:512,Infinity);
  const result=decide(named && (cap===0 || cap===0n) ? NaN : cap,read("budget",1e15,Infinity),read("rate",1e9,0),named);
  if(deep){
    by("short").setAttribute("aria-pressed",String(cap===(1n<<127n)-1n));
    by("enough").setAttribute("aria-pressed",String(cap===(1n<<127n)));
  }
  set("answer",result.message);
  by("answer").classList.toggle("warn",!result.q);
  by("answer").dataset.plan=result.q?.name||"";
  if (result.q) inspect(result.q);
  else if (current) eligibility(current);
}

function eligibility(q){
  const recommended=by("answer").dataset.plan;
  const named=by("use-states").getAttribute("aria-pressed")==="true";
  const cap=read("bits",named?2**512:512,Infinity);
  const over=(named?q.states:q.bits)>cap || q.cost>read("budget",1e15,Infinity);
  by("eligibility").hidden=q.name===recommended;
  const note=over?"This plan exceeds the current limits.":
    recommended?"The current limits favor "+recommended+".":"These limits have no confirmed choice.";
  set("eligibility","Inspecting "+q.name+" for comparison. "+note);
}

function units(named) {
  by("use-bits").setAttribute("aria-pressed",String(!named));
  by("use-states").setAttribute("aria-pressed",String(named));
  // Number input steppers can round large non-power-of-two budgets.
  by("bits").type=named?"text":"number";
  by("inputs").classList.toggle("states",named);
  by("bits").min=named?"1":"0";
  by("bits").max=named?(1n<<512n).toString():"512";
  set("capacity-label",named?"Data states · 1 to 2^512":"Data bits");
}
function defaults() {
  units(r.initial?.states!=null);
  by("bits").value=String(data.state_limit??r.initial?.bits??(lab?"3":deep?"96":""));
  by("budget").value=String(r.initial?.budget??r.budget??"");
  by("rate").value=String(r.initial?.rate??0);
  recommend();
}

function svg(tag,attrs,text) {
  const x=document.createElementNS("http://www.w3.org/2000/svg",tag);
  for(const [name,value] of Object.entries(attrs)) x.setAttribute(name,String(value));
  if(text!=null) x.textContent=text;
  return x;
}

// Each column is a single settled pre-edge reading. Break the trace at unknowns.
function draw(id, tracks, {at,split,limit=40}={}) {
  const n=tracks[0].bits.length;
  const step=n>22?31:n>10?42:64;
  const left=Math.max(90,Math.min(limit,Math.max(...tracks.map(x=>x.label.length)))*8+23);
  const w=left+n*step+14, h=42+tracks.length*34;
  const space=by(id);
  const picture=svg("svg",{class:"trace",viewBox:"0 0 "+w+" "+h,role:"img",
    "aria-label":tracks.map(t=>t.label+" "+t.bits).join(". ")});
  // Reserve a legible width for long buses, then allow horizontal scrolling.
  picture.style.minWidth=Math.min(w,Math.max(410,w*.81))+"px";
  picture.style.maxWidth=Math.round(w*1.32)+"px";
  if(split!=null) picture.append(svg("rect",{class:"pair-zone",x:left+split*step,y:0,width:(n-split)*step,height:h}));
  if(at!=null) picture.append(svg("rect",{class:"cursor",x:left+at*step,y:0,width:step,height:h}));
  for(let i=0;i<n;i++) {
    const x=left+i*step;
    picture.append(svg("line",{class:"grid",x1:x,x2:x,y1:27,y2:h-8}),
      svg("text",{class:"tick",x:x+step/2,y:20,"text-anchor":"middle"},i));
  }
  for(const [row,track] of tracks.entries()){
    const y=44+row*34;
    if(track.mark!=null) picture.append(svg("rect",{class:track.color?"recovered":"missing",x:left+step*track.mark+2,y:y-14,width:step-4,height:28,rx:3}));
    const title=track.label.length>limit ? "…"+track.label.slice(1-limit) : track.label;
    const name=svg("text",{class:"net",x:left-12,y:y+4,"text-anchor":"end"},title);
    name.append(svg("title",{},track.label));
    picture.append(name);
    let path="",last=false;
    for(let i=0;i<n;i++) {
      const x=left+i*step, bit=track.bits[i];
      const level=y+(bit==="1"?-9:9);
      if(bit==="0"||bit==="1") {
        path+=(last?"V"+level:"M"+x+" "+level)+"H"+(x+step);
        last=true;
      } else {
        const c=x+step/2;
        picture.append(svg("path",{class:"unknown",d:"M"+(c-7)+" "+(y-7)+"l14 14m0 -14l-14 14"}));
        last=false;
      }
    }
    picture.append(svg("path",{class:"wire "+(track.color||""), d:path}));
  }
  if(split!=null) {
    const x=left+split*step;
    picture.append(svg("line",{class:"mark",x1:x,x2:x,y1:25,y2:h-7}));
  }
  space.replaceChildren(picture);
  if(at!=null && space.clientWidth>0) {
    const x=(left+(at+.5)*step)*picture.clientWidth/w;
    if(x<space.scrollLeft||x>space.scrollLeft+space.clientWidth)
      space.scrollLeft=Math.max(0,x-.65*space.clientWidth);
  }
}

function captured() {
  const t=Number(by("sample").value);
  const w=lab[current.name].bus;
  const tracks=current.pins.map(p=>{
    const age=/^stored_vector_q\[(\d+)\]$/.exec(p.net);
    const label=age?"Age "+(Number(age[1])+1):({filter_i:"Input",filter_o:"Output",enable_i:"Enable"})[p.net];
    const mark=age?Number(age[1])+2:(p.net==="filter_i"?1:null);
    return {label,bits:w.map(x=>x.at(-p.index-1)).join(""),color:age?"hot":"",mark};
  });
  draw("traces",tracks,{at:t});
  set("cursor","Sample "+t);
  by("prev").disabled=t===0;
  by("next").disabled=t===w.length-1;
  set("reading",tracks.map(b=>b.label+" "+(b.bits[t]==="x"?"unknown":b.bits[t])).join("  ·  "));
}

function captureInfo(q){
  const c=lab[q.name];
  const hidden=c.focus.verdict==="ambiguous";
  set("view-heading","Did the pulse last four clocks?");
  set("compare",hidden?"Recover the missing bit with Age 2 →":"Compare with public pins only →");
  set("view-description","The VCD lost the input at sample 1. The monitor itself saw every bit. Inspect the readings just before each edge.");
  by("sample").max=String(c.samples-1);
  const banner=node("strong",hidden?"Still ambiguous at sample 15. ":"Confirmed at sample 4. ",hidden?"warn":"");
  let message="Both 1011 and 1111 fit the first four inputs. The public pins never recover the missing bit in this capture.";
  if(!hidden) {
    const first=Math.min(...q.selected)+1;
    message="Age "+first+" copies the missing input into sample "+(first+1)+". It reads high, completing 1111 before the falling edge.";
  }
  by("diagnosis").replaceChildren(banner,document.createTextNode(message));
  captured();
}

function inspect(q){
  current=q;
  eligibility(q);
  for(const other of points) by("choice-"+other.name).setAttribute("aria-pressed",String(q===other));
  const m=q.monitor;
  set("selected",q.name+" · price "+number(q.cost));
  if(lab) captureInfo(q);
  else if(losses){
    set("view-heading",q.pins.length+" copies of one event");
    set("view-description","Take the first available copy, then overwrite it if a later copy arrives. At least one must arrive for each event owed. The valid flag only measures elapsed time.");
    pathDiagram(q);
  } else if(pipeline){
    const age=m.age;
    set("view-heading",q.pins[0].net);
    set("view-description","The tap supplies the event "+(age?unit(age,"clock")+" later":"as it happens")+
      ". "+(q.bits?"Store it for "+unit(q.bits,"more clock")+".":"It arrives exactly on time."));
    pathDiagram(q);
  } else {
    const high=q.price_through;
    const range=high==null ? number(q.states)+" or more" : high===q.states?number(high):number(q.states)+"–"+number(high);
    set("view-heading",names(q.selected)||"No added probes");
    set("view-description","This purchase is cheapest at "+range+" data "+(high===1?"state":"states")+". "+
      (m.kind==="scheduled"?"The clock starts repeating at sample "+m.transient+" with period "+m.period+".":"The phase counter stops when the reporter is ready."));
  }
  const fields=[["Data bits",q.bits],["Phase bits",m.phase_bits??m.startup_bits],["Sticky",m.sticky_bits],["RTL bits",m.state_bits]];
  by("metrics").replaceChildren(...fields.map(([label,value])=>{
    const item=node("div");
    item.append(node("dt",label),node("dd",value));
    return item;
  }));
  const map=r.mapping?.[q.name];
  set("mapping",map ? "Recorded standalone iCE40 estimate · "+map.ff+" FF · "+map.lut4+" LUT4"+
    (map.route?" · "+map.route.logic_cells+" placed logic cells":"")+".": "The total counts declared state bits before synthesis. Probe price measures the purchase only.");
  set("pin-heading",losses?q.pins.length+" probes + "+q.pins.length+" presence bits":unit(q.pins.length,"connected pin")+" · bit order");
  set("pins",q.pins.map(p=>"probe["+p.index+"]  "+p.net+
    (losses?"  ·  age "+m.ages[p.index]+"  ·  present["+p.index+"]":"")).join("\n")||"The placeholder port supplies no data.");
  const available=!!data.downloads[q.rtl];
  by("rtl").hidden=!available;
  set("rtl","Save "+q.rtl);
  by("rtl").onclick=()=>download(q.rtl);
  set("top",available?"SystemVerilog · ww_monitor":"See "+q.rtl+" in your export.");
  reasons();
  commands();
}

function reasons(){
  const q=current;
  let summary;
  if(losses) summary="To survive "+unit(losses,"missing reading")+" per event, collect "+(losses+1)+
    " distinct ages in the allowed range. Shared ages count once."+
    (q?.cost?" The checker tests buying and skipping each group against the price bound.":"");
  else if(pipeline && q) summary=q.cost
    ?"A cheaper purchase has no copy in the required age range. Select a rule to see why earlier and later copies cannot replace it."
    :"This plan uses no paid probes. The rules below apply at smaller capacities.";
  else if(!q) summary="The whole menu hides a difference. More data states cannot help at this deadline.";
  else if(!q.cost) {
    if(points.length>1) summary="The public pins suffice. Every smaller data allowance needs paid probes or is infeasible.";
    else if(r.complete) summary="Even buying the whole menu cannot reduce the "+unit(q.states,"data state")+" required here.";
    else summary="This plan needs no paid probes. The minimum memory is unresolved.";
  }
  else if(q.charges) {
    const claims=q.charges.map(([j,c])=>"rule "+(q.active[j]+1)+" pays "+number(c)).join(", ");
    summary="Price "+number(q.cost)+" is necessary. In the checked accounting, "+claims+". Total charges to any one action fit its price.";
  } else summary="The active requirements overlap. The checked cover excludes every purchase below "+number(q.cost)+".";
  set("why",summary);
  by("cut").hidden=by("pair").hidden=!r.cuts.length;
  if(!r.cuts.length){
    set("why",r.complete?"The free readings need only one data state.":
      "The free readings suffice with "+unit(q.states,"data state")+". The minimum memory is unresolved.");
    return;
  }
  const inputs=r.cuts.map((c,i)=>{
    const text="Rule "+(i+1)+" · "+(c.states==null?"every capacity":"below "+states(c.states)+" states");
    const option=node("option",text+(q?.active.includes(i)?" · active":""));
    option.value=String(i);
    return option;
  });
  const first=q?.charges?.[0]?.[0];
  witness=first==null ? (q?.active[0]??0) : q.active[first];
  by("cut").replaceChildren(...inputs);
  inputs[witness].selected=true;
  pair=0;
  showPair();
}

// Bar lengths distinguish existing stages and added monitor delay.
function pathDiagram(q){
  const root=by("path"), age=q.monitor.age;
  root.hidden=false;
  const graph=node("div","","transport-band");
  for (const [k,kind] of [[age,"tapped"],[q.bits,"delayed"]]) {
    if(!k) continue;
    const span=node("span","",kind);
    span.style.flex=String(k);
    graph.append(span);
  }
  graph.hidden=!r.delay;
  const label=node("div","","row");
  label.append(node("span",unit(age,"existing stage"),"tapped"),node("span",unit(q.bits,"added data bit"),"delayed"));
  const taps=losses?[...q.monitor.ages].sort((a,b)=>a-b).map(a=>"+"+a).join(", "):q.pins[0].net;
  const header=node("p","Event → "+taps+" → report at +"+r.delay,"mono");
  // Use exact powers of two for both endpoints. price_through may round up.
  const next=points[points.indexOf(q)+1];
  const band=node("p","Minimum probe price for "+states(q.states)+" ≤ data states"+
    (next?" < "+states(next.states):"")+".","sub");
  root.replaceChildren(header,graph,label,band);
}

function showBit(c) {
  const finite=c.states!=null, n=finite?Math.round(Math.log2(c.states)):1;
  const cut=r.history+r.delay, source=r.history+pair, due=source+r.delay;
  const allowed=new Set(data.free);
  data.groups.forEach((g,i)=>{
    if(losses?c.example.includes(i):!c.separators.includes(i)) g.forEach(x=>allowed.add(x));
  });
  const arrivals=[...allowed].map(i=>[data.signals[i],source+r.control.ages[data.signals[i]]]);
  arrivals.sort((a,b)=>a[1]-b[1]);
  set("premise",finite?"Vary "+unit(n,"input event")+" before sample "+cut+" · same prior sticky":
    "Two runs agree through the first report");
  by("pair-move").hidden=n===1;
  const range=by("source");
  range.hidden=n<=8;
  range.min=String(r.history);
  range.max=String(r.history+n-1);
  range.value=String(source);
  by("earlier").disabled=pair===0;
  by("later").disabled=pair===n-1;
  set("pair-index",(pair+1)+" / "+n);
  const table=node("div","","arrival-table");
  const add=(a,b,d,cls="")=>{
    const row=node("div","",cls);
    row.append(node("span",a),node("span",b),node("span",d));
    table.append(row);
  };
  add("First difference","Sample","Reading","strong");
  add("Event",source,"A 0 · B 1","wanted");
  for (const [name,at] of arrivals) {
    const missing=c.erased?.includes(at-source);
    add(name,at,missing?"Erased":at<cut?"Before cut":"After report",missing?"warn":"");
  }
  add("Alarm due",due,"A 0 · B 1","wanted");
  by("twins").replaceChildren(table);
  const summary="Choose two event streams differing only at sample "+source+". ";
  set("meaning",summary+(finite
    ?"Every pair of "+states(c.states)+" queued words has a first difference like this. From "+cut+" through "+due+" the available pins agree. Equal codes would force equal alarms."
    :"No available copy arrives by sample "+due+". Even unlimited memory cannot distinguish these runs at the deadline."));
  if(losses){
    const who=c.cost==null?"The entire menu":names(c.example)||"The free taps";
    const bound=c.cost==null?"No purchase suffices.":"Any purchase that covers those ages costs at least "+number(c.cost)+".";
    set("separator","Need "+(losses+1)+" distinct ages from "+c.from_age+" through "+r.delay+". "+bound+
      " Example under permanent loss of "+(c.erased.length?"age "+c.erased.join(", "):"no lanes")+". "+who+
      " cannot meet this rule.");
    return;
  }
  const options=c.separators.map(i=>r.actions[i].name).join(" · ");
  set("separator",options?"Any solution in this range must buy at least one of the following groups. "+options+".":"This holds even with the whole menu.");
}

function showPair(){
  if(pipeline) return showBit(r.cuts[witness]);
  const c = r.cuts[witness], proof = data.witnesses[witness];
  const packing=c.kind==="packing";
  let paths=proof.paths, split=0;
  if(packing){
    let i=0,j=1;
    for(let h=0;h<pair;h++) {
      j++;
      if(j===c.states){i++;j=i+1;}
    }
    paths=proof.pairs[pair].map(([choice,tail],side)=>proof.prefixes[side?j:i][choice].concat(tail));
    split=proof.prefixes[0][0].length;
    set("premise", "Histories "+(i+1)+" and "+(j+1)+" of "+c.states+
      " · after "+unit(split,"sample")+" · sticky "+proof.sticky+" · "+proof.entry+" entry");
    set("pair-index", (pair+1)+" / "+number(proof.pairs.length));
    by("earlier").disabled=pair===0;
    by("later").disabled=pair+1===proof.pairs.length;
  } else set("premise","Opposite answers from an identical recording · reachable entry");
  by("pair-move").hidden=!packing||proof.pairs.length<=1;
  const available=new Set(data.free);
  data.groups.forEach((bits,i)=>{if(!c.separators.includes(i)) bits.forEach(bit=>available.add(bit));});
  const symbols=(i,k)=>paths[i].map(edge=>data.moves[edge][k]).join("");
  const tracks=[];
  // Show both paths explicitly, including the equality of the tail.
  for(const bit of [...available].slice(0,4)) {
    tracks.push({label:"A · "+data.signals[bit],bits:symbols(0,bit+1)});
    tracks.push({label:"B · "+data.signals[bit],bits:symbols(1,bit+1),color:"alt"});
  }
  tracks.push({label:"A · event",bits:symbols(0,0),color:"hot"},
              {label:"B · event",bits:symbols(1,0),color:"alt"});
  draw("twins",tracks,{split,limit:30});
  const end=paths[0].length-1, event=end-r.delay;
  const result="The event differs at sample "+event+". The alarms must differ at sample "+end+".";
  const agreement=available.size?
    (available.size===1?"The available signal agrees":"All "+unit(available.size,"available signal")+" agree")+
    (packing?" from sample "+split+". ":" throughout. "):"No available pins can distinguish the pair. ";
  const conclusion=packing?"The two prefixes therefore need distinct data codes. Every pair among the "+c.states+" histories has such a test.":"No amount of memory separates these paths.";
  set("meaning",agreement+result+" "+conclusion);
  const show=available.size>4?"Showing four of "+available.size+" signals. ":"";
  const need=packing?"Below "+c.states+" data states, ":"At this deadline, ";
  const alternatives=c.separators.map(i=>r.actions[i].name);
  const separator=alternatives.length ? need+"at least one of these purchases is necessary for the whole rule. "+alternatives.join(" · ")+"."
    :"The rule still holds with the entire menu.";
  set("separator",show+separator+(alternatives.length?" A listed action alone may be insufficient.":""));
}

function commands(){
  const base=lab||deep?"project.json":"PROJECT.json";
  const curve=lab||deep?"evidence":"BUNDLE";
  const command="wirewitness allocate "+base+" --replay "+curve;
  let lines=[command+(current?" --data-states "+exact(current.states)+" --budget "+current.cost:"")];
  if(lab&&current&&["s3","s5"].includes(current.name)){
    lines.push("wirewitness scan project.json near-miss-"+current.name+".vcd --from-allocation evidence --plan "+current.name+
      " --tap-bus near_miss.captured --scope near_miss --skip 1 --anchor reset --reset-net near_miss.rst_ni --at 4 -o scan-"+current.name);
  }
  set("commands",lines.join("\n\n"));
  set("package",deep?
    "Extract delayed-input.zip and run the command in that directory. It includes the OpenTitan source, the project and both monitor installations. Each monitor pairs with its own instrumented design. Supply the presence flags on ww_present.":lab?
    "Extract the zip and run these commands in that directory. It includes the RTL, project, evidence, and the s3 and s5 captures. In a source checkout use the absolute path to ww in place of wirewitness.":
    "Use your original project for PROJECT.json and the evidence directory for BUNDLE. Compile a single monitor with the matching prefixed wrapper.");
}

function start(){
  if(pipeline){
    by("guide").href="https://github.com/nazeeh111/WireWitness/blob/main/docs/pipeline.md";
    by("source").oninput=()=>{pair=Number(by("source").value)-r.history;showPair();};
    by("presence").hidden=!losses;
  }
  set("subject",lab?"OpenTitan / prim_filter":r.top+" / Probe planner");
  set("title",lab?"One sample short":"Which probes can you leave out?");
  set("lead",lab?"Five high samples set the filter’s stored value. The recorder missed one input. Can a delayed copy tell us if the pulse lasted four clocks?":
    "Compare purchases at the same reporting deadline. Inspect the signals, memory and evidence for each design.");
  if(losses) {
    set("title","What survives a missing reading?");
    set("lead","Allow up to "+unit(losses,"lost reading")+
      " of each owed event across different clocks. A limit per clock would give a different guarantee.");
  }
  if(deep){
    set("subject","OpenTitan / 128-stage input filter");
    set("title","Can a later tap save 31 registers?");
    set("lead","Report each input 127 clocks later, even if one copy goes missing. Try the two state limits. One extra state changes the cheapest purchase.");
    by("guide").href="https://github.com/nazeeh111/WireWitness/tree/main/integration/erasures/deep";
    by("boundary").hidden=false;
    for(const [id,count] of [["short",(1n<<127n)-1n],["enough",1n<<127n]]){
      by(id).onclick=()=>{
        units(true);
        by("bits").value=count.toString();
        recommend();
      };
    }
  }
  const lag=r.delay?unit(r.delay,"clock")+" later":"Same edge";
  set("timing",lag+" · first valid sample "+(r.history+r.delay));
  set("entry",pipeline
    ?unit(r.control.depth,"pipeline stage")+" · "+unit(data.signals.length,"offered signal")
    :unit(r.control.states,"control state")+" · "+unit(r.control.moves,"transition"));
  set("predicate",r.event);
  set("assumptions","Read before each rising edge of "+r.clock+". Reset "+r.reset.signal+
    " is active "+(r.reset.active?"high":"low")+". The monitor may clear at any reachable state. A missed reset pulse is outside this sampled contract. "+
    (r.assume.length?"Active assumptions include "+r.assume.join(", ")+".":"No additional input restrictions."));
  set("status",r.complete?(points.length?"Exact prices":"Hidden"):"Partial curve");
  by("status").classList.toggle("warn",!r.complete||!points.length);
  by("scope").hidden=!lab;
  if(points.length) {
    priceRows();
    for(const k of ["bits","budget","rate"]) by(k).oninput=recommend;
    by("reset").onclick=()=>{by("sample").value="4";defaults();};
    for(const u of ["bits","states"]) by("use-"+u).onclick=()=>{
      if(by("use-"+u).getAttribute("aria-pressed")==="true") return;
      units(u==="states");
      by("bits").value=current?exact(current[u]):"";
      recommend();
    };
    if(!r.complete) set("instructions","Prices are exact from "+unit(points[0].states,"data state")+" up. At least "+unit(r.minimum_states_lower,"state")+" required. Smaller capacities may be unresolved.");
    if(lab){
      by("compare").onclick=()=>{
        const add=current.name==="s5";
        by("sample").value=add?"3":"1";
        inspect(points.find(p=>p.name===(add?"s3":"s5")));
      };
      by("sample").oninput=captured;
      for(const [id,delta] of [["prev",-1],["next",1]]) by(id).onclick=()=>{
        by("sample").value=String(Number(by("sample").value)+delta);
        captured();
      };
    }
    defaults();
    if(!current) inspect(points.at(-1));
  } else {
    set("instructions",losses?"Allowed losses can erase all timely copies.":"Even buying every offered probe hides a required decision.");
    set("view-heading","No exact monitor");
    set("view-description","Compare the executions below. Try a later reporting deadline or a new signal.");
    by("frontier").hidden=by("limits").hidden=by("details").hidden=by("selected").hidden=true;
    reasons();
    commands();
  }
  by("cut").onchange=()=>{witness=Number(by("cut").value);pair=0;showPair();};
  by("earlier").onclick=()=>{pair--;showPair();};
  by("later").onclick=()=>{pair++;showPair();};
  set("scope-proof","Rattle accepted "+number(r.questions)+" obligations. Replay reconstructs the questions, prices and generated files. The RTL import and question construction remain trusted. Mapping numbers are recorded estimates. No board was tested.");
  if(pipeline) set("scope-proof","Rattle accepted "+unit(r.questions,"obligation")+" for the pipeline equations, legal drives and any price charges. Replay also reconstructs the delay line and its bounds. RTL import, wire matching and translation remain trusted.");
  if(losses) set("scope-proof","Rattle checked "+unit(r.questions,"obligation")+" including pipeline equations, legal drives and both decisions at each of "+
    unit(r.control.coverage_rows,"price row")+". The RTL import, construction of proof questions and presence flags are trusted. Physical costs are estimates.");
  set("digest","Closed transcript · SHA-256 "+data.transcript);
  by("evidence").hidden=!file;
  if(file){
    set("evidence",lab||deep?"Download experiment":"Download evidence");
    by("evidence").onclick=()=>download(file);
  }
}
start();
