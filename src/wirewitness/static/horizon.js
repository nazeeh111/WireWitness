(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const cases = JSON.parse($("experiment").textContent).cases;
  const el = (tag, text, cls) => {
    const e = document.createElement(tag);
    if (text !== undefined) e.textContent = text;
    if (cls) e.className = cls;
    return e;
  };
  function shape(parent, tag, attrs, label) {
    const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name,value] of Object.entries(attrs)) e.setAttribute(name, String(value));
    if (label !== undefined) e.textContent = label;
    parent.append(e);
    return e;
  }
  function options(id, names) {
    $(id).replaceChildren(...names.map((name,i) => {
      const o = el("option", name);
      o.value = String(i);
      if (!i) o.selected = true;
      return o;
    }));
    $(id).hidden = names.length <= 1;
  }
  const clocks = n => n + (n === 1 ? " clock" : " clocks");
  const cost = n => n == null ? "Hidden" : String(n);
  const clamp = (v,max) => Math.max(0, Math.min(max,v));
  let item, r, d, max, active, pair, offset;
  const action = b => b.cost === null ? "All probes fail" :
    b.selected.length ? b.selected.map(j=>r.actions[j].name).join(" + ") : "No extra probes";
  const current = delay => r.bands.reduce((j,b,k) => b.start <= delay ? k : j, 0);
  function chart() {
    const box = $("chart");
    box.replaceChildren();
    const svg = shape(box,"svg",{viewBox:"0 0 368 166"});
    const peak = Math.max(1,...r.bands.map(b=>b.cost || 0));
    const top = r.bands[0].cost === null ? 46 : 19;
    const x = i => 20+304*i/Math.max(1,max);
    const y = v => v === null ? 16 : 126-(126-top)*v/peak;
    const at = i => r.bands[current(i)].cost;
    const line = (x1,y1,x2,y2,stroke,attrs={}) => shape(svg,"line",{x1,y1,x2,y2,stroke,...attrs});
    [top,(top+126)/2,126].forEach(t=>line(10,t,352,t,"#38383f"));
    const stride = Math.max(1,Math.ceil(max/7));
    const ticks = [0];
    for (let j=stride;j<max-0.6*stride;j+=stride) ticks.push(j);
    if (max) ticks.push(max);
    for (const j of ticks) {
      line(x(j),12,x(j),130,"#33333a",{"stroke-dasharray":"2 4"});
      const more = j===max && r.last_possible_sample===null;
      shape(svg,"text",{x:x(j),y:154,"text-anchor":"middle",class:d===j?"now":""},j+(more?"+":""));
    }
    let path = "";
    for (const [k,b] of r.bands.entries()) {
      const start = x(b.start), h = y(b.cost), end = k+1===r.bands.length ? 350 : x(b.end+1);
      if (b.cost === null) {
        line(start,h,end,h,"var(--coral)",{"stroke-width":2,"stroke-dasharray":"4 4"});
      } else {
        path += (path ? " V" : "M"+start+" ")+h+" H"+end;
        shape(svg,"rect",{x:start,y:h,width:end-start,height:126-h,fill:"var(--mint)",opacity:.065});
      }
    }
    if (path) shape(svg,"path",{d:path,stroke:"var(--mint)","stroke-width":2.6,fill:"none","stroke-linejoin":"round"});

    let written = -100;
    for (const b of r.bands) {
      const xx=x(b.start), yy=y(b.cost);
      shape(svg,"circle",{cx:xx,cy:yy,r:3.7,fill:b.cost==null?"var(--coral)":"var(--mint)"});
      if (xx-written>48) {
        const txt=cost(b.cost);
        if (txt.length<=6) shape(svg,"text",{x:xx+7,y:yy-6,class:b===r.bands[active]?"now":""},txt);
        written=xx;
      }
    }
    line(x(d),6,x(d),132,"var(--gold)",{"stroke-width":1.3,"stroke-dasharray":"3 3"});
    shape(svg,"circle",{cx:x(d),cy:y(at(d)),r:5.3,fill:"var(--gold)",stroke:"var(--field)","stroke-width":1.5});
    const stops = max<=48 ? Array.from({length:max+1},(_,i)=>i) : r.bands.map(b=>b.start);
    for (const [i,t] of stops.entries()) {
      const left = i ? (x(stops[i-1])+x(t))/2 : 0;
      const right = i+1<stops.length ? (x(t)+x(stops[i+1]))/2 : 368;
      const hit=shape(svg,"rect",{x:left,width:right-left,y:0,height:166,fill:"transparent","data-jump":t});
      hit.onclick=()=>jump(t);
    }
  }

  function waveform(waves, signal, status, sideA, sideB, mark, due, extension, used) {
    const n = sideA.length;
    const row=el("div",undefined,"trace"+(used?" used":""));
    const label=el("div",signal,"label"+(status==="target"?" event-label":""));
    label.append(el("small",status));
    row.append(label);
    const svg=shape(row,"svg",{viewBox:"0 0 "+(48*n)+" 46",preserveAspectRatio:"none",role:"img",
      "aria-label":signal+" from sample "+offset+", A "+sideA+", B "+sideB});
    for (let i=0;i<n;i++) {
      const here=offset+i, xx=i*48;
      if (here===mark || here===due) shape(svg,"rect",{x:xx,y:0,width:48,height:46,fill:here===mark?"var(--gold)":"var(--mint)",opacity:.085});
      if (i) shape(svg,"line",{x1:xx,y1:0,x2:xx,y2:46,stroke:here===extension?"#83838e":"#303036","stroke-dasharray":here===extension?"2 3":"none"});
    }
    for (const [j,bits] of [sideA,sideB].entries()) {
      let path="";
      for (let i=0;i<n;i++) {
        const y=6+21*j+(bits[i]==="1"?0:13);
        path+=(i?" V":"M0 ")+y+" H"+((i+1)*48);
      }
      shape(svg,"path",{d:path,stroke:j?"var(--mint)":"var(--coral)","stroke-width":1.8,
        "vector-effect":"non-scaling-stroke",fill:"none"});
    }
    waves.append(row);
  }

  function histories() {
    const exists = !!r.witnesses.length;
    $("compare").hidden=!exists;
    $("noPair").hidden=exists;
    $("scopeHeading").textContent=exists?"Two legal histories":"Observable immediately";
    if (!exists) return;
    const row=r.witnesses[pair], b=r.bands[active], focus=row.target, due=focus+d;
    const extra=item.extensions[pair];
    const [a,c]=row.paths.map((p,i)=>{
      const ids=p.moves.slice();
      if (extra) ids.push(extra[i]);
      if (row.loop!==null) ids.push(...ids.slice(row.loop));
      return ids;
    });
    const n=a.length, width=Math.min(n,8);
    offset=clamp(offset,n-width);

    const scroll=$("extent").parentElement;
    scroll.hidden=n<=width;
    $("prev").disabled=offset===0;
    $("next").disabled=offset+width===n;
    $("extent").textContent="Samples "+offset+"–"+(offset+width-1)+" of "+n;
    $("target").textContent="Target "+focus+" → "+due;
    const tickRow=el("div",undefined,"trace"), ticks=el("div",undefined,"ticks");
    tickRow.append(el("div","Sample","label"),ticks);
    for (let t=offset;t<offset+width;t++) {
      const classes="tick"+(t===focus?" mark":"")+(t===due?" due":"")+(extra && t===n-1?" extra":"");
      ticks.append(el("span",String(t),classes));
    }
    const waves=$("waves");
    waves.replaceChildren(tickRow);
    const signals=r.control.signals;
    const sequence=(ids,j)=>ids.map(i=>item.words[i][j+1]).join("");
    const traces=[-1,...signals.keys()].map(j=>{
      const bad=sequence(a,j), clear=sequence(c,j);
      const seen=j>=0 && item.free[j]==="1";
      const bought=j>=0 && (b.selected||[]).some(k=>item.groups[k][j]==="1");
      const first=Array.from(bad).findIndex((v,i)=>v!==clear[i]);
      const score=j===-1?-1:first<0?Infinity:first;
      return {bad,clear,first,score,seen,bought,name:j<0?"Event":signals[j],j};
    });
    traces.sort((x,y)=>x.score-y.score || x.j-y.j);
    for (const t of traces) {
      const what=t.j<0?"target":t.seen?"existing":t.bought?"selected":"optional";
      waveform(waves,t.name,what,t.bad.slice(offset,offset+width),t.clear.slice(offset,offset+width),
        focus,due,extra?n-1:-1,t.bought);
    }
    if (b.cost===null && !b.proof_pairs.includes(pair)) {
      $("explain").textContent="This pair is evidence for a different interval. Select pair "+(b.proof_pairs[0]+1)+" to inspect the full-menu obstruction.";
      $("witnessNote").textContent="";
      return;
    }
    const hit=traces.find(t=>t.j>=0 && (t.seen || t.bought) && t.first>=0 && t.first<=due);
    const next=traces.find(t=>t.j>=0 && t.first>due);
    let text;
    if (hit) {
      text=hit.name+" first separates A and B at sample "+hit.first+".";
      if (hit.first<focus) text+=" Earlier readings matter here.";
      if (!hit.seen && next) text+=" Wait until sample "+next.first+" and "+next.name+" would also separate them.";
    } else if (b.cost===null && b.end===null && row.loop!==null) {
      text="Both histories can repeat from sample "+row.loop+". Every offered reading stays identical while the marked events disagree.";
    } else if (b.cost===null) {
      text="Even the full menu agrees through sample "+Math.min(n-1,due)+".";
      if (next) text+=" The first difference is on "+next.name+" at sample "+next.first+".";
    } else {
      text="This pair ends before the deadline. Other legal continuations are covered by the interval proof.";
    }
    $("explain").textContent=text;
    $("witnessNote").textContent=row.loop!==null?
      "One extra lap is shown. The loop starts at sample "+row.loop+".":
      extra?"The dashed divider marks one additional legal sample after the recorded witness.":"The pair ends at the last recorded sample.";
  }

  function jump(delay) {
    d=clamp(delay,max);
    active=current(d);
    const b=r.bands[active];
    const following=r.bands[active+1];
    pair=b.proof_pairs[0]??r.bands[active-1]?.proof_pairs[0]??0;
    if (r.witnesses.length) {
      const opts=Array.from($("pairs").options);
      opts.forEach((o,i)=>o.selected=i===pair);
    }
    offset=Math.max(0,(r.witnesses[pair]?.target||0)-2);
    $("deadline").value=String(d);
    $("deadline").setAttribute("aria-valuetext",clocks(d));
    $("less").disabled=!d;
    $("more").disabled=d===max;
    $("wait").textContent=d?"after "+clocks(d):"immediately";
    $("badge").textContent=b.cost===null?"Ambiguous":d?"Delayed":"Immediate";
    $("price").className=b.cost===null?"hidden":"";
    $("price").textContent=cost(b.cost);
    $("purchase").textContent=action(b);
    let msg;
    if (following) {
      const gain=b.cost===null ? "a decision becomes possible" : "the cost drops to "+following.cost;
      msg="Wait "+clocks(following.start-d)+" longer and "+gain+".";
    } else if (b.cost===null) {
      msg=b.end===null?"No finite delay suffices, even with all offered probes.":"No available deadline suffices.";
    } else if (!b.cost) {
      msg="The existing signals suffice. "+(d>b.start?"They already work after "+clocks(b.start)+".":"");
    } else {
      msg=b.end===null?"Waiting longer can never lower this price.":"This is the lowest attainable price.";
    }
    $("consequence").textContent=msg;
    $("budget").textContent=r.budget===null?"":"Budget "+r.budget+" · "+
      (b.within_budget?"within budget":r.earliest_in_budget===null?"unattainable":"first met after "+clocks(r.earliest_in_budget));
    for (const [i,button] of Array.from($("bands").children).entries()) button.setAttribute("aria-pressed",String(i===active));
    chart();
    histories();
    const people=b.proof_pairs.length;
    const proof=b.cost===null?"A full-menu witness prevents a decision.":
      (b.induction==="direct"?"The current readings determine the event.":b.rank_rows+" state pairs certify sufficiency.")+
      (people?" The price follows from "+people+" opposing "+(people===1?"pair":"pairs")+".":"");
    $("bounds").textContent=proof+(r.last_possible_sample===null?"":" No legal target survives a delay beyond "+r.last_possible_sample+".");
  }

  function download(name,data) {
    const raw=Uint8Array.from(atob(data),c=>c.charCodeAt(0));
    const target=el("a");
    target.href=URL.createObjectURL(new Blob([raw],{type:"application/octet-stream"}));
    target.download=name;
    document.body.append(target);
    target.click();
    target.remove();
    setTimeout(()=>URL.revokeObjectURL(target.href),2000);
  }

  function choose(index) {
    item=cases[index]; r=item.report;
    max=Math.max(r.bands[r.bands.length-1].start,r.implement||0,4);
    if (r.last_possible_sample!==null) max=r.last_possible_sample;
    $("deadline").max=String(max);
    $("deadline").disabled=max===0;
    $("event").textContent=r.event;
    $("assume").hidden=!r.assume.length;
    $("assume").textContent="Conditional on "+r.assume.join(" and ");
    options("pairs",r.witnesses.map((_,i)=>"Pair "+(i+1)));
    $("bands").replaceChildren(...r.bands.map(b=>{
      const button=el("button",undefined,"band");
      const span=b.end===null?b.start+"+ clocks":b.start===b.end?clocks(b.start):b.start+"–"+b.end+" clocks";
      button.append(el("span",span),el("strong",b.cost===null?"Hidden":"Cost "+b.cost),el("span",action(b)));
      button.onclick=()=>jump(b.start);
      return button;
    }));

    $("coverage").textContent=r.top+" · "+r.control.states+" reachable states · "+r.control.moves+
      " control transitions · "+r.questions+" obligations accepted by Rattle.";
    const m=r.monitor;
    $("hardware").hidden=!m;
    if (m) {
      const area = r.mapping ? " Standalone iCE40 estimate of "+r.mapping.lut4+" LUT4 and "+r.mapping.ff+" FF." : "";
      const valid=m.kind==="window"?"Valid indicates warm-up only. Assume a legal stream.":"Impossible readings suppress valid until reset.";
      $("hardware").textContent="The hardware file reports after "+clocks(m.delay)+" using "+
        (m.pins.map(p=>p.net).join(", ")||"no data pins")+". "+valid+area;
    }
    $("sampling").textContent="Start after "+r.reset.signal+" = "+r.reset.active+" spans a rising edge of "+
      r.clock+". Sample just before every active rising edge, including idle cycles.";
    const hashes=["closed.ww  "+item.transcript];
    $("downloads").replaceChildren(...Object.entries(item.downloads).sort(([a],[b])=>Number(b==="evidence.zip")-Number(a==="evidence.zip")).map(([name,data])=>{
      const button=el("button",name+" ↓");
      button.dataset.file=name;
      button.onclick=()=>download(name,data.data);
      hashes.push(name+"  "+data.sha256);
      return button;
    }));
    $("bundle").textContent=item.downloads["project.zip"]?
      "Unzip project.zip here and evidence.zip into an empty evidence directory. Run with WireWitness on your PATH.":
      "Use this report’s evidence directory and the matching project and source files.";
    $("hashes").textContent="SHA-256\n"+hashes.join("\n");
    jump(0);
  }
  options("cases",cases.map(c=>c.label));
  $("cases").onchange=()=>choose(Number($("cases").value));
  $("deadline").oninput=()=>jump(Number($("deadline").value));
  $("more").onclick=()=>jump(d+1);
  $("less").onclick=()=>jump(d-1);
  $("pairs").onchange=()=>{pair=Number($("pairs").value);offset=Math.max(0,r.witnesses[pair].target-2);histories();};
  $("prev").onclick=()=>{offset-=6;histories();};
  $("next").onclick=()=>{offset+=6;histories();};
  choose(0);
})();
