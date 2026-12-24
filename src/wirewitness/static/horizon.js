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
  const variants = new Map();
  for (const [i,c] of cases.entries()) {
    const key = c.report.binding?.project || String(i);
    if (!variants.has(key)) variants.set(key, []);
    variants.get(key).push(i);
  }
  const designs = Array.from(variants.values());
  const limit = () => r.last_eligible_delay ?? r.last_possible_sample;
  const previous = b => b.minimum_history ?? (typeof r.lookback==="number" ? r.lookback : null);
  const readings = n => n+(n===1 ? " earlier reading" : " earlier readings");
  const mode = c => c.lookback==="finite" ? "Best fixed window" :
    c.lookback===0 ? "Target onward" : c.lookback==null ? "From reset" : readings(c.lookback);
  function timing(index) {
    const group=designs.find(ids=>ids.includes(index));
    $("timing").hidden=group.length===1 && r.lookback==null;
    $("modes").hidden=group.length===1;
    $("modes").replaceChildren(...group.map(i=>{
      const button=el("button",mode(cases[i].report));
      button.type="button";
      button.setAttribute("aria-pressed",String(index===i));
      button.onclick=()=>{
        if (index===i) return;
        choose(i,d);
        $("modes").querySelector('[aria-pressed="true"]').focus();
      };
      return button;
    }));
    $("contract").textContent=r.lookback==null ?
      "Use all readings since reset, including the first active sample." :
      r.lookback==="finite" ?
      "Minimize probe cost, then find the shortest history at that cost. Ignore earlier samples." :
      r.lookback===0 ?
      "Use only the target and later readings. The state at the target can be any reachable state." :
      "Use exactly "+readings(r.lookback)+", the target and the allowed delay.";
  }
  let item, r, d, max, active, pair, offset, shorter;
  const action = b => b.cost === null ? "All probes fail" :
    b.selected.length ? b.selected.map(j=>r.actions[j].name).join(" + ") : "No extra probes";
  const current = delay => r.bands.reduce((j,b,k) => b.start <= delay ? k : j, 0);
  function chart() {
    const box = $("chart");
    box.replaceChildren();
    const svg = shape(box,"svg",{viewBox:"0 0 368 166"});
    const peak = Math.max(1,...r.bands.map(b=>b.cost || 0));
    const top = r.bands.some(b=>b.cost===null) ? 46 : 19;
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
      const more = j===max && limit()===null;
      shape(svg,"text",{x:x(j),y:154,"text-anchor":"middle",class:d===j?"now":""},j+(more?"+":""));
    }
    let path = "";
    for (const [k,b] of r.bands.entries()) {
      const start = x(b.start), h = y(b.cost), end = k+1===r.bands.length ? 350 : x(b.end+1);
      if (b.cost === null) {
        line(start,h,end,h,"var(--coral)",{"stroke-width":2,"stroke-dasharray":"4 4"});
      } else {
        path += (k && r.bands[k-1].cost!==null ? " V" : " M"+start+" ")+h+" H"+end;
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

  function waveform(waves, signal, status, sideA, sideB, mark, due, extension, used, begins) {
    const n = sideA.length;
    const row=el("div",undefined,"trace"+(used?" used":""));
    const label=el("div",signal,"label"+(status==="target"?" event-label":""));
    label.append(el("small",status));
    row.append(label);
    const svg=shape(row,"svg",{viewBox:"0 0 "+(48*n)+" 46",preserveAspectRatio:"none",role:"img",
      "aria-label":signal+" from sample "+offset+", A "+sideA+", B "+sideB});
    for (let i=0;i<n;i++) {
      const here=offset+i, xx=i*48;
      if (here>=begins && here<mark) shape(svg,"rect",{x:xx,y:0,width:48,height:46,fill:"var(--gold)",opacity:.045});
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
    $("scopeHeading").textContent=shorter && exists?"One fewer reading":exists?"Two legal histories":"Existing readings suffice";
    $("entries").hidden=true;
    if (!exists) return;
    const row=r.witnesses[pair], b=r.bands[active], focus=row.target, due=focus+d;
    const short=shorter && b.shorter;
    const back=short ? short.history : previous(b);
    const begins=back===null?focus:Math.max(0,focus-back);
    const visibleFrom=back===null?0:begins;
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
      const classes="tick"+(t>=begins && t<focus?" past":"")+(t===focus?" mark":"")+(t===due?" due":"")+(extra && t===n-1?" extra":"");
      ticks.append(el("span",String(t),classes));
    }
    const waves=$("waves");
    waves.replaceChildren(tickRow);
    const signals=r.control.signals;
    const independent=new Set((r.control.independent_inputs||[]).map(bit=>bit.tap));
    const sequence=(ids,j)=>ids.map(i=>item.words[i][j+1]).join("");
    const traces=[-1,...signals.keys()].filter(j=>!independent.has(j)||$("expand").checked).map(j=>{
      const bad=sequence(a,j), clear=sequence(c,j);
      const seen=j>=0 && item.free[j]==="1";
      const bought=j>=0 && (b.selected||[]).some(k=>item.groups[k][j]==="1");
      const first=Array.from(bad).findIndex((v,i)=>i>=visibleFrom && v!==clear[i]);
      const score=j===-1?-1:first<0?Infinity:first;
      return {bad,clear,first,score,seen,bought,name:j<0?"Event":signals[j],j};
    });
    traces.sort((x,y)=>x.score-y.score || x.j-y.j);
    for (const t of traces) {
      const what=t.j<0?"target":independent.has(t.j)?"representative":t.seen?"existing":t.bought?"selected":"optional";
      waveform(waves,t.name,what,t.bad.slice(offset,offset+width),t.clear.slice(offset,offset+width),
        focus,due,extra?n-1:-1,t.bought,begins);
    }
    if (row.paths.every(p=>p.entry_path)) {
      $("entries").hidden=false;
      $("entries").querySelector("div").replaceChildren(
        ...row.paths.map((p,i)=>el("p",(i?"B":"A")+" · "+p.entry_path.map(s=>"S"+s).join(" → "))),
        el("p","S numbers index the reachable states in horizon.json. The two prefixes can have different lengths."));
    }
    if (b.cost===null && !b.proof_pairs.includes(pair)) {
      $("explain").textContent="This pair is evidence for a different interval. Select pair "+(b.proof_pairs[0]+1)+" to inspect the full-menu obstruction.";
      $("witnessNote").textContent="";
      return;
    }
    const hit=traces.find(t=>t.j>=0 && (t.seen || t.bought) && t.first>=0 && t.first<=due);
    const next=traces.find(t=>t.j>=0 && t.first>due);
    let text;
    if (short) {
      const what=short.hidden?"Even all offered probes agree":"The selected probes agree";
      text="With "+readings(short.history)+", "+what.toLowerCase()+" through sample "+due+
        " on this pair despite opposite events. "+
        (short.hidden?"No purchase can fix that window.":
          "The full set of pairs rules out every plan at cost "+b.cost+" or less.");
    } else if (back!==null && back>focus && row.past_loop_end==null) {
      text="This pair has only "+readings(focus)+". The selected window requires "+back+".";
    } else if (hit) {
      text=hit.name+" first separates A and B at sample "+hit.first+".";
      if (hit.first<focus && !traces.some(t=>t.j>=0 && (t.seen || t.bought) && t.bad.slice(focus,due+1)!==t.clear.slice(focus,due+1))) text+=" Only earlier readings distinguish this pair on these probes.";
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
    const left=row.past_loop_end!=null?"Repeat the first "+clocks(row.past_loop_end)+" for a longer past. ":"";
    $("witnessNote").textContent=left+(row.loop!==null?
      "One extra lap is shown. The loop starts at sample "+row.loop+".":
      extra?"The dashed divider marks one additional legal sample after the recorded witness.":"The pair ends at the last recorded sample.");
  }

  function selectPair(index,why=false) {
    if (!r.witnesses.length) return;
    pair=index;
    const b=r.bands[active];
    shorter=why || (b.shorter?.proof_pairs.includes(pair) && !b.proof_pairs.includes(pair));
    const opts=Array.from($("pairs").options);
    opts.forEach((o,i)=>o.selected=i===pair);
    offset=Math.max(0,r.witnesses[pair].target-3);
    histories();
  }

  function jump(delay) {
    d=clamp(delay,max);
    active=current(d);
    const b=r.bands[active];
    const following=r.bands[active+1];
    const short=b.shorter;
    const missing=short?.proof_pairs.find((_,i)=>!short.separators[i].some(k=>b.selected.includes(k)));
    $("showShort").hidden=missing==null;
    $("showShort").onclick=()=>{
      selectPair(missing,true);
      const title=$("scopeHeading");
      title.focus({preventScroll:true});
      $("compare").parentElement.scrollIntoView?.({block:"nearest"});
    };
    $("history").hidden=r.lookback==null;
    const h=previous(b);
    $("history").textContent=h==null?"No finite history works.":
      (r.lookback==="finite"?"Shortest at this price · ":"Fixed window · ")+readings(h);
    shorter=false;
    $("entries").open=false;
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
      const gain=following.cost===null?"the event is hidden":
        b.cost===null?"a decision becomes possible":
        b.cost===following.cost?"the same cost needs "+readings(previous(following)):
        "the cost "+(b.cost>following.cost?"drops":"rises")+" to "+following.cost;
      msg="Wait "+clocks(following.start-d)+" longer and "+gain+".";
      if (limit()!==null && r.lookback==="finite") msg+=" Longer delays leave less room for history.";
    } else if (b.cost===null) {
      msg=b.end===null?"No finite delay suffices, even with all offered probes.":"No later eligible deadline suffices.";
    } else if (!b.cost) {
      msg="The existing signals suffice. "+(d>b.start?"They already work after "+clocks(b.start)+".":"");
    } else {
      msg=b.end===null?"Waiting longer can never lower this price.":"This is the final eligible price.";
    }
    $("consequence").textContent=msg;
    $("budget").textContent=r.budget===null?"":"Budget "+r.budget+" · "+
      (b.within_budget?"within budget":r.earliest_in_budget===null?"unattainable":"first met after "+clocks(r.earliest_in_budget));
    for (const [i,button] of Array.from($("bands").children).entries()) button.setAttribute("aria-pressed",String(i===active));
    chart();
    if (r.witnesses.length) selectPair(b.proof_pairs[0]??missing??r.bands[active-1]?.proof_pairs[0]??0);
    else histories();
    const people=b.proof_pairs.length;
    const proof=b.cost===null?"A full-menu witness prevents a decision.":
      (b.induction==="direct"?"The current readings determine the event.":(b.rank_rows+(b.past_rank_rows||0))+" state pairs certify sufficiency.")+
      (people?" The price follows from "+people+" opposing "+(people===1?"pair":"pairs")+".":"");
    const detail=short?" The shorter window "+(short.hidden?"fails even with all probes.":"costs at least "+short.lower_bound+"."):"";
    $("bounds").textContent=proof+detail+(limit()===null?"":" No legal target survives a delay beyond "+limit()+".");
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

  function handoff() {
    const details=item.handoff;
    $("handoff").hidden=$("code-open").hidden=!details;
    if (!details) return;
    const m=r.monitor, summary=m.pending_code;
    const word=x=>x.toString(2).padStart(m.pins.length,"0");
    const encoder=new Map(details.encoder);
    const code=x=>encoder.get(x).toString(2).padStart(summary.bits,"0");
    const rows=new Map([...encoder.keys()].map(x=>[x,new Map()]));
    for (const [x,y,hit] of details.rows) rows.get(x).set(y,hit);
    const fixed=summary.clique;
    const bound=fixed.length>2**(summary.bits-1)?
      "The readings "+fixed.map(word).join(", ")+" each require a different code. ":
      "The complete conflict graph rules out any narrower code. ";
    $("code-count").textContent=bound+"This monitor saves "+summary.bits+
      " bits between adjacent readings. Copying raw wires takes at least "+summary.raw_bits+
      " bits on this bus. The RAM stores one resolved answer per clock.";
    $("pin-order").textContent="Left to right · "+m.pins.map(p=>p.net).reverse().join(" · ");
    function inputs(id,first) {
      $(id).replaceChildren(...[...encoder.keys()].map(x=>{
        const opt=el("option",word(x));
        opt.value=String(x);
        opt.selected=x===first;
        return opt;
      }));
    }
    function compare() {
      const a=Number($("word-a").value), b=Number($("word-b").value);
      const A=rows.get(a), B=rows.get(b);
      const ys=[...new Set([...A.keys(),...B.keys()])].sort((l,r)=>l-r);
      const conflict=y=>A.has(y)&&B.has(y)&&A.get(y)!==B.get(y);
      const labels=[$("contexts"),$("reply-a"),$("reply-b")];
      for (const [i,title] of ["Saved","A · "+code(a),"B · "+code(b)].entries()) {
        const head=el("th",title);
        head.scope=i?"row":"col";
        labels[i].replaceChildren(head);
      }
      $("no-context").hidden=ys.every(y=>A.has(y)&&B.has(y));
      function cell(n) {
        const c=el("td",n==null?"–":String(n));
        if (n===1) c.classList.add("hit");
        return c;
      }
      const columns=ys.map(y=>{
        const header=el("th"), button=el("button",word(y));
        header.scope="col";
        button.type="button";
        header.append(button);
        const first=cell(A.get(y)), second=cell(B.get(y));
        labels[0].append(header);
        labels[1].append(first);
        labels[2].append(second);
        button.onclick=()=>highlight(y);
        return {y,button,first,second};
      });
      function highlight(y) {
        for (const col of columns) {
          col.button.setAttribute("aria-pressed",String(y===col.y));
          col.first.classList.toggle("pick",y===col.y);
          col.second.classList.toggle("pick",y===col.y);
        }
        const rest=conflict(y)?
          "A gives "+A.get(y)+" and B gives "+B.get(y)+". These first readings cannot share a code.":
          !A.has(y)||!B.has(y)?"Only "+(A.has(y)?"A":"B")+" can be followed by that word. It forces no distinction.":
          "Both give "+A.get(y)+". "+(ys.some(conflict)?"Another column separates them.":
            "No shared next reading separates this pair.");
        $("resolution").textContent="With "+word(y)+" next, "+rest;
      }
      const selected=ys.find(conflict)??ys[0];
      highlight(selected);
      const scroll=$("code-scroll"), active=columns.find(c=>c.y===selected).button;
      scroll.scrollLeft=0;
      if (active.offsetLeft+active.offsetWidth>scroll.clientWidth) {
        scroll.scrollLeft=active.offsetLeft-scroll.clientWidth/2;
      }
    }
    const pairs=[];
    for (const [i,x] of fixed.entries()) for (const y of fixed.slice(i+1)) pairs.push([x,y]);
    // A valid width proof can use a single anchor and the full graph.
    // In that case choose a conflict directly from the reachable rows.
    if (!pairs.length) {
      for (const [x,A] of rows) {
        const other=[...rows].find(([,B])=>[...A].some(([y,v])=>B.has(y)&&B.get(y)!==v));
        if (other) {pairs.push([x,other[0]]);break;}
      }
    }
    let index=0;
    function load() {
      const [x,y]=pairs[index];
      inputs("word-a",x);
      inputs("word-b",y);
      compare();
    }
    $("conflict").hidden=pairs.length<2;
    $("conflict").onclick=()=>{index=(index+1)%pairs.length;load();};
    $("word-a").onchange=$("word-b").onchange=compare;
    load();
  }

  function choose(index,delay=0) {
    item=cases[index]; r=item.report;
    timing(index);
    handoff();
    const count=r.control.independent_inputs?.length || 0;
    $("payload").hidden=count===0;
    $("payload").open=false;
    $("expand").checked=false;
    $("inputs").textContent=count+" independent input "+(count===1?"bit":"bits");
    $("representation").textContent="Each of the "+r.control.moves+" rows represents every assignment of these bits. The example waveforms use zero. Any simultaneous values keep the same event, retained readings and next control state.";
    max=Math.max(r.bands[r.bands.length-1].start,r.implement||0,4);
    if (limit()!==null) max=limit();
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
      if (b.minimum_history!=null) button.lastChild.append(el("small",readings(b.minimum_history)));
      button.onclick=()=>jump(b.start);
      return button;
    }));

    $("coverage").textContent=r.top+" · "+r.control.states+" reachable states · "+r.control.moves+
      " control transitions · "+r.questions+" obligations accepted by Rattle.";
    const m=r.monitor;
    $("hardware").hidden=!m;
    if (m) {
      const ram=r.mapping?.ram||0;
      const area = r.mapping ? " Standalone iCE40 estimate of "+r.mapping.lut4+" LUT4 and "+r.mapping.ff+
        " FF"+(ram?" with "+ram+" RAM "+(ram===1?"block":"blocks"):"")+"." : "";
      const pulse=m.kind==="pulse", ring=m.kind==="ram";
      const valid=pulse||ring||m.kind==="window"?"First valid sample "+((m.previous_samples||0)+m.delay)+". Valid indicates warm-up only. Assume a legal stream.":"Impossible readings suppress valid until reset.";
      const bound=m.legal_data;
      const scope=bound?.all_menu?"all offered pins":"the implemented pins";
      const width=pulse?m.data_bits-m.minimum_bits:0;
      const data=ring?
        " The delay line uses a "+m.ram_bits+" × 1 synchronous RAM and "+m.register_bits+
        " register bits including its read output. The write address also measures warm-up."+
        (m.pending_code?" Between adjacent readings on these pins, the minimum is "+
          m.pending_code.bits+" coded bits or "+m.pending_code.raw_bits+" raw bits.":"") : pulse?
        " Reportable events are at least "+clocks(m.pulse_distance)+" apart. The minimum is "+
        m.minimum_states+" states ("+m.minimum_bits+" data bits). The monitor uses "+m.data_bits+
        " data bits in "+m.block_lengths.length+(m.block_lengths.length===1?" block":" blocks")+
        " of up to "+clocks(m.block_limit)+". "+
        (width?"This is "+width+" "+(width===1?"bit":"bits")+" above the global minimum.":
          "This reaches the global minimum.") : bound?
        " The legal implementation uses "+m.data_states+" states in "+m.data_bits+
        " data bits. "+bound.data_states_lower+" states are necessary with "+scope+
        ". The complete binary detector uses "+m.total_detector.data_bits+" data bits.":
        m.data_bits==null?"":" The encoded monitor uses "+m.data_bits+" data "+
        (m.data_bits===1?"bit":"bits")+" for "+m.data_states+" distinguishable "+
        (m.data_states===1?"state":"states")+"."+(m.counter?" A saturating counter implements the table.":"");
      $("hardware").textContent="The hardware file reports after "+clocks(m.delay)+" using "+
        (m.pins.map(p=>p.net).join(", ")||"no data pins")+". "+valid+
        (ring?data:!data?"":data+(pulse?"":" Direct history uses "+m.history_bits+".")+
        " Including startup and sticky, the encoded design declares "+m.state_bits+" bits.")+area;
    }
    $("sampling").textContent="Start after "+r.reset.signal+" = "+r.reset.active+" spans a rising edge of "+
      r.clock+". Sample just before every active rising edge, including idle cycles. A new reset cancels reports still waiting for later samples.";
    const hashes=["closed.ww  "+item.transcript];
    $("downloads").replaceChildren(...Object.entries(item.downloads).sort(([a],[b])=>Number(b==="evidence.zip")-Number(a==="evidence.zip")).map(([name,data])=>{
      const button=el("button",name+" ↓");
      button.dataset.file=name;
      button.onclick=()=>download(name,data.data);
      hashes.push(name+"  "+data.sha256);
      return button;
    }));
    const demo=!!item.downloads["project.zip"];
    $("bundle").textContent=(demo?
      "Extract project.zip into inputs and evidence.zip into evidence under the Linux archive or checkout root.":
      "Substitute the original project path and the directory containing this report.")+
      " Run from the archive or checkout root. With the wheel, replace ./ww with wirewitness.";
    $("horizon-command").textContent=demo?
      "./ww horizon inputs/project.json --replay evidence --timeout 480":
      "./ww horizon path/to/project.json --replay path/to/bundle --timeout 480";
    $("hashes").textContent="SHA-256\n"+hashes.join("\n");
    jump(delay);
  }
  options("cases",designs.map(group=>cases[group[0]].label));
  $("cases").onchange=()=>choose(designs[Number($("cases").value)][0]);
  $("deadline").oninput=()=>jump(Number($("deadline").value));
  $("more").onclick=()=>jump(d+1);
  $("less").onclick=()=>jump(d-1);
  $("pairs").onchange=()=>selectPair(Number($("pairs").value));
  $("expand").onchange=histories;
  $("prev").onclick=()=>{offset-=6;histories();};
  $("next").onclick=()=>{offset+=6;histories();};
  const launch=globalThis.location?.hash==="#handoff"?cases.findIndex(c=>c.handoff):-1;
  if (launch>=0) {
    $("cases").selectedIndex=designs.findIndex(group=>group.includes(launch));
    choose(launch,cases[launch].report.implement);
    $("handoff").scrollIntoView?.();
  } else choose(0);
})();
