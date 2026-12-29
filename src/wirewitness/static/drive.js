"use strict";

// The page only lets a reader remove scheduled observations. The native
// receipt contains a different surviving classifier for each deletion.
// Count all survivors when the alphabet or number of positive samples is small.
const Drive = (() => {
  // Low samples force their entire support to zero. Each high reading
  // needs a one somewhere in its support. Inclusion-exclusion on the
  // failing high readings counts tables without enumerating them.
  function booleanModel(r) {
    const words=r.legal_words;
    if(words.length>256)return null;
    const bits=new Map(words.map((w,i)=>[w,1n<<BigInt(i)]));
    let prefix=0n;
    const rows=r.steps.map(step=>{
      if(!step){prefix=0n;return null;}
      const alarm=bits.get(step.word);
      prefix|=alarm;
      return {alarm,sticky:prefix};
    });
    const questions=r.readings.map(({edge,signal})=>({
      support:rows[edge-1][signal], high:r.steps[edge-1][signal]
    }));
    // Cost grows with the number of positive readings, even on edits.
    const positives=questions.filter(q=>q.high).length;
    if(positives>12)return null;
    const total=1n<<BigInt(words.length);
    function restrictions(chosen){
      let zeros=0n;
      const clauses=[];
      for(const i of chosen){
        const {support,high}=questions[i];
        if(high)clauses.push(support);
        else zeros|=support;
      }
      return {zeros,clauses};
    }
    function matches(chosen) {
      const {zeros,clauses}=restrictions(chosen);
      function count(i,off){
        if(i===clauses.length){
          let free=words.length;
          for(let mask=off;mask;mask&=mask-1n)free--;
          return 1n<<BigInt(free);
        }
        return count(i+1,off)-count(i+1,off|clauses[i]);
      }
      return count(0,zeros);
    }
    // After deleting forced zeros, a singleton clause forces a one.
    // Any other free bit may be either value: set all other free bits
    // to one. This only holds for independent Boolean truth-table cells.
    function cells(chosen){
      const {zeros,clauses}=restrictions(chosen);
      let ones=0n;
      for(const support of clauses){
        const left=support & ~zeros;
        if((left & (left-1n))===0n)ones|=left;
      }
      return words.map(w=>zeros & bits.get(w)?0:ones & bits.get(w)?1:null);
    }
    // One omitted reading, two possible answers. Minimize the larger
    // surviving class. Ties keep the earliest scheduled reading.
    function split(chosen){
      if(positives>6 || questions.length>24 || chosen.size===questions.length)return null;
      const current=matches(chosen);
      let best=null;
      for(let i=0;i<questions.length;i++)if(!chosen.has(i)){
        const agree=matches(new Set([...chosen,i]));
        const differ=current-agree;
        const worst=agree>differ?agree:differ;
        if(!best||worst<best.worst)best={i,agree,differ,worst};
      }
      return best;
    }
    return {total,matches,cells,split};
  }

  // Follow only words known low. A first visit to an unresolved word
  // then exposes that word on sticky. If no such path exists, the
  // largest matching table and its deletion agree on every sticky site.
  function identify(r,values) {
    const {start,moves}=r.followup;
    const arcs=new Map();
    for(const [s,i,t,drive] of moves){
      if(!arcs.has(s))arcs.set(s,[]);
      arcs.get(s).push({i,t,drive});
    }
    function routes(zeroOnly){
      const at=new Map([[start,[]]]), paths=new Map();
      for(const [s,prefix] of at){
        for(const move of arcs.get(s)||[]){
          const {i,t}=move;
          if(!paths.has(i))paths.set(i,[...prefix,move]);
          if(!at.has(t) && (!zeroOnly || values[i]===0))at.set(t,[...prefix,move]);
        }
      }
      return paths;
    }
    const sticky=routes(true), any=routes(false);
    const tests=[];
    values.forEach((value,i)=>{
      if(value!==null)return;
      tests.push({i,raw:!sticky.has(i),steps:sticky.get(i)||any.get(i)});
    });
    return tests;
  }

  function counter(r) {
    const words = r.legal_words;
    if (r.readings.length > 128) return null;
    if(r.alarm_family==="boolean"){
      const model=booleanModel(r);
      if(model)return model;
    }
    if (words.length > 16) return null;
    const count = 1 << words.length;
    const domain = count - 1;
    let family;
    if (r.alarm_family === "cube") {
      // Closing under intersection with each signed literal counts distinct
      // behaviors on legal words, even when the pins are correlated.
      const masks = new Set([0,domain]);
      for (let i=0; i<r.pins_lsb.length; i++) {
        let literal = 0;
        words.forEach((w,j)=>{if(w[i]==="1")literal |= 1<<j;});
        for (const prefix of Array.from(masks)) {
          masks.add(prefix & literal);
          masks.add(prefix & (domain ^ literal));
        }
      }
      family = Array.from(masks);
    }
    const bits = new Map(words.map((w,i)=>[w,1<<i]));
    let prefix = 0;
    const rows = r.steps.map(step=>{
      if (!step) {prefix=0; return null;}
      const word = bits.get(step.word);
      prefix |= word;
      return {alarm:word,sticky:prefix};
    });
    const questions = r.readings.map(({edge,signal})=>[rows[edge-1][signal],r.steps[edge-1][signal]]);
    const total = family ? family.length : count;
    // Histogram by which readings catch a candidate. Subset sums give
    // counts for every edit without re-enumerating on each click.
    const counts = questions.length<=16 ? new Uint32Array(1<<questions.length) : null;
    if(counts) {
      for(let k=0;k<total;k++) {
        const f=family ? family[k] : k;
        let failed=0;
        for(let i=0;i<questions.length;i++) {
          const [mask,want]=questions[i];
          if(Number(Boolean(mask&f))!==want)failed |= 1<<i;
        }
        counts[failed]++;
      }
      for(let bit=1;bit<counts.length;bit*=2){
        for(let mask=bit;mask<counts.length;mask++)if(mask&bit)counts[mask]+=counts[mask^bit];
      }
    }
    function matches(chosen) {
      if(counts) {
        let omitted=counts.length-1;
        for(const j of chosen)omitted &= ~(1<<j);
        return counts[omitted];
      }
      const selected = questions.filter((_,i)=>chosen.has(i));
      let n = 0;
      candidate: for(let k=0;k<total;k++) {
        const f = family ? family[k] : k;
        for(const [mask,want] of selected) {
          if (Number(Boolean(mask & f))!==want) continue candidate;
        }
        n++;
      }
      return n;
    }
    return {total,matches};
  }

  function rival(steps, flips) {
    const changed = new Set(flips);
    let sticky=0;
    return steps.map(step=>{
      if (!step) {sticky=0;return null;}
      const alarm=step.alarm ^ Number(changed.has(step.word));
      sticky |= alarm;
      return {alarm,sticky};
    });
  }

  function path(bits) {
    const y = bit=>bit ? 8 : 36;
    let line = "M0 "+y(bits[0]);
    bits.forEach((bit,i)=>{
      if (i && bit!==bits[i-1]) line+=" V"+y(bit);
      line+=" H"+(100*(i+1));
    });
    return line;
  }
  // Export one illustrative fault and this subset of the fixed drive.
  // Only disable existing read enables. The original archive never changes.
  function experiment(item, index, chosen) {
    const {r,bench}=item;
    const use = new Set([...chosen].map(j=>{
      const x=r.readings[j];
      return x.signal+"/"+x.edge;
    }));
    let count=0, reads=0;
    const altered=bench.replace(/^([ \t]*ww_tick\((\d+), [^;\n]*, )1'b([01]), 1'b([01])\);$/gm,
      (_,prefix,edge,raw,sticky)=>{
        if(++count!==Number(edge))throw new Error("Unexpected trial order");
        const a=Number(use.has("alarm/"+edge));
        const b=Number(use.has("sticky/"+edge));
        if(a>Number(raw)||b>Number(sticky))throw new Error("Unscheduled observation");
        reads+=a+b;
        return prefix+"1'b"+a+", 1'b"+b+");";
      });
    if(count!==r.clocks||reads!==chosen.size)throw new Error("Inconsistent trial");
    const selected=r.readings[index];
    const verdict=chosen.has(index)?"mismatch at edge "+selected.edge:"matching selected readings";
    const banner="// Exploratory test of a known faulty monitor. Expect "+verdict+".\n"+
      "// This file is outside the certificate. Use +waves to write trial.vcd.\n";
    const code=altered.replace("module ww_trial;",[
        "module ww_trial;",
        "    integer ww_sample_number;",
        "    wire ["+(Math.max(1,r.pins_lsb.length)-1)+":0] ww_probe_word = ww_unit.ww_taps;",
        "    reg ww_sample_alarm, ww_sample_sticky;",
        "    reg ww_expected_alarm, ww_expected_sticky;",
        "    initial if ($test$plusargs(\"waves\")) begin",
        "        $dumpfile(\"trial.vcd\");",
        "        $dumpvars(1, ww_trial);",
        "    end"
      ].join("\n"))
      .replace("            #4;",[
        "            ww_sample_number = ww_edge;",
        "            ww_sample_alarm = ww_raw; ww_sample_sticky = ww_read;",
        "            ww_expected_alarm = ww_hit; ww_expected_sticky = ww_hold;",
        "            #4;"
      ].join("\n"))
      .replace(/WIREWITNESS TRIAL PASS steps=\d+ reads=\d+/,
        "WIREWITNESS EXPERIMENT MATCH steps="+count+" reads="+reads);
    if(!code.includes("EXPERIMENT MATCH")||!code.includes("ww_expected_alarm = ww_hit"))
      throw new Error("Unexpected simulation template");
    return banner+code+"\n"+selected.monitor;
  }
  return {counter,rival,path,experiment,identify};
})();

(() => {
  const get = id=>document.getElementById(id);
  const set = (id,s)=>{get(id).textContent=s;};
  const make = (tag,cls="",s="")=>{
    const el=document.createElement(tag);
    if(cls)el.className=cls;
    el.textContent=s;
    return el;
  };
  const shape = (tag,attrs)=>{
    const el=document.createElementNS("http://www.w3.org/2000/svg",tag);
    for(const [k,v] of Object.entries(attrs)) el.setAttribute(k,v);
    return el;
  };
  const {items,lab} = JSON.parse(get("experiment").textContent);
  const num = n=>n.toLocaleString("en-US");
  const name = s=>s==="sticky"?"sticky":"alarm";
  const phase = s=>s==="sticky"?"after":"before";
  const site = x=>name(x.signal)+" "+phase(x.signal)+" edge "+x.edge;
  const brief = (s,n=14)=>s.length>n?s.slice(0,Math.max(1,n-4))+"…"+s.slice(-3):s;
  const shown = s=>s || "∅";
  const clear = el=>el.replaceChildren();
  const pressed = (el,yes)=>el.setAttribute("aria-pressed",String(yes));
  const activate = (id,handler)=>get(id).addEventListener("click",handler);
  const controls = get("experiment-pick");
  let item, r, alternatives, chosen, focused, cursor, start, span, stats, differences;
  const all = ()=>new Set(r.readings.map((_,i)=>i));
  const current = ()=>r.readings[focused];
  const openSlot = ()=>r.readings.findIndex((_,i)=>!chosen.has(i));

  function capacity() {
    const width = get("edges").clientWidth || 692;
    const wide=r.pins_lsb.length>4||r.inputs_lsb.length>4;
    const px = wide?68:width<335?34:width<480?42:53;
    return Math.max(1,Math.min(r.clocks,Math.floor(width/px)));
  }

  function center() {
    span=capacity();
    const high=r.clocks-span;
    start=Math.max(0,Math.min(cursor-Math.floor(span/2),high));
  }

  function pick(i, jump=true) {
    focused=(i+r.readings.length)%r.readings.length;
    alternatives=Drive.rival(r.steps,current().flips);
    differences=r.steps.map((step,j)=>step && {
      alarm:step.alarm!==alternatives[j].alarm,
      sticky:step.sticky!==alternatives[j].sticky
    });
    if(jump) {
      cursor=current().edge-1;
      if(cursor<start || cursor>=start+span) center();
    }
  }

  function move(i) {
    if(i<0 || i>=r.clocks)return;
    cursor=i;
    if(cursor<start || cursor>=start+span)center();
    for (const el of get("screen").querySelectorAll("[data-edge]")) {
      const hit=Number(el.getAttribute("data-edge"))===i+1;
      el.classList.toggle("here",hit);
      if(el.tagName==="BUTTON")el.setAttribute("aria-pressed",String(hit));
    }
    if(!get("edge-"+(i+1)))plot();
    edgeInfo();
  }

  function focusCursor() {
    get("edge-"+(cursor+1)).focus();
  }

  // A page or step button can disable itself at the end of the trace.
  function navigate(id,action) {
    activate(id,()=>{
      const button=get(id), hadFocus=document.activeElement===button;
      action();
      if(hadFocus && button.disabled)focusCursor();
    });
  }

  function edgeInfo() {
    const s=r.steps[cursor], a=alternatives[cursor];
    set("cursor","Edge "+(cursor+1)+(s?"":" · reset"));
    set("inputs",s?shown(s.drive):"Reset");
    set("pins",s?shown(s.word):"—");
    for(const id of ["before","after"]) {
      const key=id==="before"?"alarm":"sticky";
      const into=get(id);
      clear(into);
      for (const [label,row,cls] of [["Ref",s,"ref"],["Fault",a,"bad"]]) {
        const el=make("span",cls,label);
        el.append(make("b","",row?row[key]:0));
        into.append(el);
      }
    }
    markWord?.();
    get("left").disabled=cursor===0;
    get("right").disabled=cursor===r.clocks-1;
  }

  function cell(tag,i,value) {
    const el=make(tag,i===cursor?"here":"",value);
    el.setAttribute("data-edge",i+1);
    return el;
  }

  function wave(label,code,rows,field,bus=false) {
    const row=make("div","tier signal "+code);
    const cells=make("div","cells");
    row.append(make("span","",label),cells);
    get("waves").append(row);
    const svg=shape("svg",{viewBox:"0 0 "+(100*span)+" 44",preserveAspectRatio:"none","aria-hidden":"true"});
    const samples=[];
    for(let i=start; i<start+span; i++) {
      const step=rows[i], value=step?step[field]:bus?"":0;
      const text=bus?step?value.length>6?"…"+value.slice(-4):shown(value):field==="word"?"RST":"—":value;
      const el=cell("span",i,text);
      el.title=label+" · edge "+(i+1)+" · "+(step?shown(String(value)):"reset");
      el.setAttribute("aria-label",el.title);
      if(!step && bus)el.classList.add("reset");
      if(!bus && differences[i]?.[field])el.classList.add("diff");
      el.addEventListener("click",()=>move(i));
      cells.append(el);
      if(bus && step) {
        const x=(i-start)*100;
        svg.append(shape("path",{class:"bus",d:"M"+x+" 22 l6 -14 h88 l6 14 -6 14 h-88 z"}));
      }
      samples.push(value);
    }
    if(!bus) {
      const d=Drive.path(samples);
      svg.append(shape("path",{class:"fill",d:d+" V36 H0 Z"}),shape("path",{d}));
    }
    cells.append(svg);
  }

  function toggle(i,viaPlot) {
    if(chosen.has(i))chosen.delete(i);
    else chosen.add(i);
    pick(i);
    update();
    if(viaPlot)get("site-"+i)?.focus?.({preventScroll:true});
  }

  function plot() {
    get("screen").style.setProperty("--n",String(span));
    for(const id of ["edges","waves","sites"])clear(get(id));
    for(let i=start;i<start+span;i++) {
      const edge=cell("button",i,i+1);
      edge.id="edge-"+(i+1);
      edge.setAttribute("aria-label","Inspect edge "+(i+1)+(r.steps[i]?"":" · reset"));
      pressed(edge,i===cursor);
      edge.addEventListener("click",()=>move(i));
      get("edges").append(edge);
      const col=cell("span",i,"");
      r.readings.forEach((x,j)=>{
        if(x.edge!==i+1)return;
        const button=make("button",j===focused?"spot":"");
        button.id="site-"+j;
        button.title="Read "+site(x)+" · expect "+r.steps[i][x.signal];
        button.setAttribute("aria-label",button.title);
        pressed(button,chosen.has(j));
        const m=make("i","marker "+x.signal);
        m.setAttribute("aria-hidden","true");
        button.append(m);
        button.addEventListener("click",()=>toggle(j,true));
        col.append(button);
      });
      get("sites").append(col);
    }
    wave("Drive","bus-row",r.steps,"drive",true);
    wave("Probe pins","bus-row",r.steps,"word",true);
    wave("Alarm · ref","ref divider",r.steps,"alarm");
    wave("Alarm · bad","bad",alternatives,"alarm");
    wave("Sticky · ref","ref divider",r.steps,"sticky");
    wave("Sticky · bad","bad",alternatives,"sticky");
    get("pan").hidden=span===r.clocks;
    set("page",(start+1)+"–"+(start+span)+" of "+r.clocks);
    get("prev-page").disabled=start===0;
    get("next-page").disabled=start+span===r.clocks;
  }

  function outcome() {
    const n=r.readings.length, full=n===chosen.size;
    const missing=n-chosen.size;
    const matches=stats ? stats.matches(chosen) : null;
    const one=typeof matches==="bigint" ? 1n : 1;
    const wrong=stats ? matches-one : missing;
    const x=current();
    const on=chosen.has(focused);
    const prefix=stats?"":"At least ";
    get("outcome").classList.toggle("complete",full);
    set("result",full?"Conclusive":"Ambiguous");
    set("fraction",chosen.size+" / "+n+" reads");
    set("verdict",full?"Only the reference fits":prefix+num(wrong)+(wrong===one?" fault fits":" faults fit"));
    const what=stats?" of "+num(stats.total)+" distinct alarm behaviors":"";
    set("reason",full?
      (stats?"One"+what+" agrees with every reading.":"Every permitted alarm that fits agrees on all legal pin words.")+" Remove any reading to expose a gap.":
      stats ? num(matches)+what+" match these readings, including the reference." :
      "Each omitted reading hides a distinct error. The total number of possible errors may be larger.");
    set("fault-index","Fault "+(focused+1)+" / "+n);
    get("back").disabled=get("next").disabled=n===1;
    const word=x.flips.find(w=>r.steps[x.edge-1].word===w) ?? x.flips[0];
    const high=r.alarm_words.includes(word);
    set("fault",(high?"Misses ":"Fires on ")+(word?brief(word):"the only input")+
      (x.flips.length>1?" and "+(x.flips.length-1)+" more":""));
    const row=x.edge-1;
    const prev=r.steps[row][x.signal], other=alternatives[row][x.signal];
    const same=differences.every(d=>!d?.sticky);
    const blind=x.flips.every(w=>r.post_rise_only.includes(w));
    const lead=blind ? "Sticky agrees on every legal drive. " :
      same ? "Sticky agrees throughout this drive. " : "";
    const detail="The "+site(x)+" reads "+prev+" for the reference and "+other+" for this fault.";
    const suffix=on && !full ? " This fault is caught. Another still fits." : "";
    set("explain",lead+detail+suffix);
    const allSticky=r.readings.every((e,i)=>chosen.has(i)===(e.signal==="sticky"));
    pressed(get("sticky"),allSticky);
    pressed(get("clear"),chosen.size===0);
    pressed(get("all"),full);
    get("sticky").disabled=!r.raw_edges.length || !r.sticky_edges.length;
    get("resolve").classList.toggle("remove",full);
    set("resolve",on&&!full?"Show a fault that fits":(on?"Omit ":"Read ")+site(x));
    set("demo","This replacement changes "+(x.flips.length===1?"one legal word":num(x.flips.length)+" legal words")+
      ". Only the "+site(x)+" catches it in the original test.");
    set("formula",x.monitor.split("\n").find(s=>s.includes("assign alarm")).trim());
    set("prediction",on?"Expect a mismatch at edge "+x.edge+".":"The fault passes your current readings.");
    set("simulate","Save experiment.sv beside the evidence/ directory. It contains the displayed fault and your current reading choices. These commands use Icarus to write trial.vcd in the working directory. Use a fresh folder.");
  }

  function update() {plot();edgeInfo();outcome();refreshPrices?.();refreshWords?.();}

  function download(name,content,type) {
    const a=make("a");
    const url=URL.createObjectURL(new Blob([content],{type}));
    a.download=name;
    a.href=url;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(()=>URL.revokeObjectURL(url),30000);
  }

  // These are upper bounds on the faults a single reading can expose.
  // They may come from different drives. Never change the hardware selection.
  function cover() {
    const area=get("cover-choices");
    clear(area);
    const masks=r.one_read_masks;
    get("cover").hidden=!masks;
    if(!masks)return;
    const words=r.legal_words;
    const names=mask=>words.filter((_,i)=>mask & (1<<i));
    const used=new Set();
    const setup=item.slug==="window-boolean";
    set("cover-hint",(setup?
      "A low sticky bit can clear two bank codes. Catching a missed denial on 11 needs its own reading. ":
      "Each group bounds which single-word faults one reading could expose. ")+
      "Choose groups to cover every pin word. This leaves the waveform unchanged.");
    function score() {
      let seen=0;
      for(const mask of used)seen|=mask;
      const missed=names(~seen);
      get("cover-result").className=missed.length?"":"complete";
      set("cover-result",used.size+(used.size===1?" read · ":" reads · ")+
        (missed.length?"Uncovered "+missed.join(", "):"All single-word faults covered"));
    }
    for(const mask of masks) {
      const group=names(mask);
      const button=make("button","",group.join(" + "));
      button.setAttribute("aria-label","One reading covering "+group.join(" and "));
      if(setup&&!(mask&1))used.add(mask);
      pressed(button,used.has(mask));
      button.addEventListener("click",()=>{
        if(!used.delete(mask))used.add(mask);
        pressed(button,used.has(mask));
        score();
      });
      area.append(button);
    }
    score();
  }

  // A pin word may still go either way even when the test detects its
  // single flip. Several other bits can change at once to hide that flip.
  let refreshWords,markWord;
  function wordPanel(){
    const panel=get("pin-map"), grid=get("word-grid");
    clear(grid);
    refreshWords=markWord=null;
    panel.hidden=!(r.followup && stats?.cells);
    if(panel.hidden)return;
    const words=r.legal_words;
    const cells=words.map((word,j)=>{
      const edge=r.steps.findIndex(step=>step?.word===word);
      const button=make("button"), value=make("b");
      button.id="word-"+j;
      button.tabIndex=j===0?0:-1;
      button.append(make("span","",shown(word)),value);
      button.addEventListener("click",()=>{move(edge);focusCursor();});
      button.addEventListener("keydown",e=>{
        const next={ArrowRight:j+1,ArrowLeft:j-1,Home:0,End:words.length-1}[e.key];
        if(next===undefined)return;
        e.preventDefault();
        if(!cells[next])return;
        button.tabIndex=-1;
        cells[next].button.tabIndex=0;
        cells[next].button.focus();
      });
      grid.append(button);
      return {button,value,edge};
    });
    const target=get("read-word");
    let tests=[];
    function showRoute(){
      const test=tests[target.selectedIndex]||tests[0];
      const list=get("route-steps");
      clear(list);
      if(!test)return;
      const edge=test.steps.length+1;
      set("route-action",(test.raw?"Read alarm before":"Read sticky after")+" edge "+edge);
      set("route-why",test.raw?
        "Every path to this word crosses an earlier word that could fire. Sticky can hide the answer, so read the alarm directly.":
        edge===2?"The word is reachable immediately after reset. Its alarm determines the first sticky value.":
        "The earlier words on this path are known low. Sticky will report the alarm on the final word.");
      const add=(n,drive,pins)=>{
        const row=make("tr");
        for(const x of [n,drive,pins])row.append(make("td","",x));
        list.append(row);
      };
      add(1,"Reset","—");
      test.steps.forEach(({i,drive},j)=>add(j+2,shown(drive),shown(words[i])));
    }
    target.onchange=showRoute;
    function chooseWord(index){
      const j=tests.findIndex(x=>x.i===index);
      if(j>=0)target.selectedIndex=j;
      showRoute();
    }
    function identify(values){
      tests=Drive.identify(r,values);
      clear(target);
      for(const test of tests){
        const caption=shown(words[test.i])+" · "+(test.raw?"direct":"sticky");
        target.append(make("option","",caption));
      }
      get("route").hidden=tests.length===0;
      const direct=tests.filter(x=>x.raw).length;
      const sticky=tests.length-direct;
      set("plan-total",tests.length?tests.length+(tests.length===1?" further reading":" further readings"):"All outputs determined");
      set("plan-cost",tests.length?sticky+" sticky · "+direct+" direct":"No further readings needed");
      set("plan-explain",tests.length?
        "To identify any alarm that still fits, each uncertain word needs a separate reading in the worst case. These counts assume repeatable reset and a reliable sticky bit.":
        "The selected readings determine the alarm on every legal word. Omit a reading to plan another measurement.");
      if(tests.length)target.selectedIndex=0;
      chooseWord(words.indexOf(r.steps[cursor]?.word));
    }
    markWord=()=>{
      const active=words.indexOf(r.steps[cursor]?.word);
      if(tests.length)chooseWord(active);
      cells.forEach(({button},i)=>{
        button.setAttribute("aria-current",String(active===i));
        button.tabIndex=i===Math.max(0,active)?0:-1;
      });
    };
    const suggest=get("take-split");
    let proposed;
    suggest.onclick=()=>{
      const index=proposed.i;
      toggle(index,false);
      (get("price-"+index)||get("site-"+index))?.focus();
    };
    refreshWords=()=>{
      const values=stats.cells(chosen);
      const free=values.filter(v=>v===null).length;
      set("word-title",free===0?"Alarm known on all "+words.length+" words":
        "Alarm uncertain on "+free+" of "+words.length+" words");
      cells.forEach(({button,value,edge},i)=>{
        const v=values[i];
        value.textContent=v===null?"?":String(v);
        button.classList.toggle("open",v===null);
        button.setAttribute("aria-label","Pin word "+shown(words[i])+". Alarm "+
          (v===null?"can be zero or one":"must be "+v)+". Inspect edge "+(edge+1));
      });
      identify(values);
      proposed=stats.split(chosen);
      get("split").hidden=!proposed;
      if(proposed){
        const {i,agree,differ}=proposed;
        const x=r.readings[i];
        const ref=r.steps[x.edge-1][x.signal];
        set("split-hint",(chosen.size+1===r.readings.length?
          "One reading is missing. ":"This omitted reading minimizes the larger group left by either answer. ")+
          "Reading "+ref+" leaves "+num(agree)+(agree===1n?" behavior":" behaviors")+
          ". Reading "+(1-ref)+" leaves "+num(differ)+".");
        set("take-split","Use "+site(x)+" = "+ref);
      }
    };
  }

  // Prices bound one reading on *any* drive. The groups below are
  // reconstructed on this drive by flipping a single truth-table cell.
  let refreshPrices;
  function pricePanel() {
    const panel=get("prices"), into=get("price-rows");
    clear(into);
    const book=r.read_prices;
    refreshPrices=null;
    panel.hidden=!book;
    if(!book)return;
    const {cap,fees}=book;
    const labels=r.legal_words;
    const total=fees.reduce((n,f)=>n+f,0);
    const fewer=r.read_lower-1;
    set("price-title","Why at least "+r.read_lower+" readings?");
    set("price-hint",(r.read_bound_method==="distinct_words"?
      "Repeats cost no extra points. Between resets, at most "+cap+" distinct non-alarm words can appear. Each is worth one point. Each missed alarm is worth "+cap+" and needs its own reading. ":
      item.slug==="wide-boolean"?
      "Each bank is worth one point. A low sticky reading can test two banks. A missed denial on 1011 is worth two points and needs a separate reading. ":
      "Give each single-word error its checked price in points. ")+
      "On any legal drive, one reading can rule out at most "+cap+" points. "+
      "Try switching readings off here or on the waveform.");
    set("price-math",fewer+" × "+cap+" = "+(fewer*cap)+" points · "+total+" required");
    const rows=r.readings.map(()=>[]);
    for(let j=0;j<labels.length;j++){
      const other=Drive.rival(r.steps,[labels[j]]);
      r.readings.forEach(({edge,signal},i)=>{
        if(r.steps[edge-1][signal]!==other[edge-1][signal])rows[i].push(j);
      });
    }
    const buttons=rows.map((group,i)=>{
      const entry=r.readings[i];
      const button=make("button");
      const names=group.map(j=>labels[j]||"∅");
      const points=group.reduce((n,j)=>n+fees[j],0);
      const value=points+(points===1?" pt":" pts");
      button.id="price-"+i;
      button.setAttribute("aria-label",site(entry)+". Detects single flips on "+
        (names.join(", ")||"no words")+". "+value);
      button.append(make("span","",name(entry.signal)+" "+entry.edge),
        make("b","",names.join(" + ")||"—"),make("span","",value));
      button.addEventListener("click",()=>toggle(i,false));
      into.append(button);
      return button;
    });
    refreshPrices=()=>{
      const seen=new Set();
      rows.forEach((group,i)=>{
        pressed(buttons[i],chosen.has(i));
        if(chosen.has(i))group.forEach(j=>seen.add(j));
      });
      const paid=Array.from(seen).reduce((n,j)=>n+fees[j],0);
      const gap=total-paid;
      set("price-result",paid+" of "+total+" points · "+(gap?
        gap+(gap===1?" point short":" points short"):
        "all priced errors ruled out"));
      get("price-result").className=gap?"":"complete";
    };
  }

  function describe() {
    const cube=r.alarm_family==="cube";
    const family=cube?"conjunctions of signed pins, including constants":"Boolean functions of the pins";
    const allSticky=r.sticky_sufficient?"Sticky alone can distinguish all of them.":
      "Even unlimited sticky readings can miss a fault.";
    cover();
    pricePanel();
    wordPanel();
    const labTitle=item.slug==="grant-boolean"?"One lost reading, 1,023 alarms":
      item.slug==="burst-boolean"?"32 banks, twelve readings":
      item.slug==="wide-boolean"?"Eleven banks, seven readings":
      item.slug==="window-boolean"?"Two slots, three readings":
      item.slug==="short"||item.slug==="long"?"Spend a read, save four clocks":
      item.slug==="quiet-cube"?"When sticky stays high":"What can hide after a hit?";
    set("title",lab?labTitle:item.title);
    document.title=get("title").textContent+" · WireWitness";
    set("lead",item.intro || "Remove a reading to see an incorrect trigger pass. Each column compares the reference with one faulty implementation on the same inputs.");
    set("timeline",r.clocks+" clocks");
    set("family","The test covers all "+family+" on "+r.legal_words.length+
      " legal pin "+(r.legal_words.length===1?"word. ":"words. ")+allSticky);
    set("direct",r.raw_edges.length===r.minimum_raw?r.minimum_raw+" · minimum":
      r.raw_edges.length+" used · minimum "+r.minimum_raw);
    set("length",r.clocks+(r.clock_optimal?" · minimum":" · lower bound "+r.clock_lower)+
      (r.clock_optimal&&(r.unrestricted_clock_lower===r.clocks||
        (r.clock_direct_debit===0&&!r.raw_edges.length))?
        " at any raw budget":" at ≤"+r.clock_bound_at_raw+" raw"));
    set("total",r.readings.length+(r.read_optimal?" · minimum on any drive":
      r.read_optimal_on_drive?" · minimum here":" · lower bound "+r.read_lower_on_drive));
    const warnings=[];
    if(r.monitor_status==="over_budget")warnings.push("The monitor exceeds the project probe budget at price "+r.monitor_price+".");
    if(r.status==="over_budget")warnings.push("Budget exceeded. You allowed "+r.requested_raw+
      " direct readings. The minimum is "+r.minimum_raw+". This is the least extra access needed.");
    get("above").hidden=warnings.length===0;
    set("above",warnings.join(" "));
    const pins=xs=>xs.length?xs.slice().reverse().join(" · "):"No variable bits";
    clear(get("mapping"));
    for(const [k,v] of [
      ["Module",r.top], ["Event",r.event],
      ["Probe price",String(r.monitor_price)],
      ["Drive · MSB first",pins(r.inputs_lsb)],
      ["Pins · MSB first",pins(r.pins_lsb)],
      ["Reset",r.reset.signal+" = "+r.reset.active],
      ["Rules",r.assume.join(" and ")||"No additional input constraints"],
      ["Control graph",r.states+" states · "+r.moves+" moves"],
      ["After a hit only",r.post_rise_only.map(shown).join(", ")||"None"]
    ]) {
      const entry=make("div");
      entry.append(make("dt","",k),make("dd","",v));
      get("mapping").append(entry);
    }
    set("method","The original test has "+item.questions+" native obligations. Each chosen reading has an alternative that disagrees there and matches every other scheduled reading. "+
      (r.read_bound_method==="distinct_words"?
        "Between resets, even a burst of arbitrary length can visit at most "+r.segment_capacity+" distinct non-alarm words. Testing all "+r.legal_words.length+" words needs at least "+r.reset_lower+" reset clocks and "+r.unrestricted_clock_lower+" clocks overall, even with direct access. At least "+r.read_lower+" readings are necessary on any drive.":
      r.read_bound_method==="read_capacity"?
        "The price proof bounds how much a single reading can reveal, including a low sticky sample covering several faults. Every legal drive needs at least "+r.read_lower+" readings.":
      r.read_bound_method==="prefix_cover"?
        "The prefix proof tracks which faults can share a sticky reading. Branching on the faults left after each possible reading proves that every legal drive needs at least "+r.read_lower+" readings.":
        "A separate set of "+r.read_lower+" faults forces at least that many readings on any legal drive, however long. No single reading can expose two of them."));
    set("hash",item.transcript);
    set("zip-label",lab?"Lab ZIP":"Test ZIP");
    set("bundle-text",lab?
      "Extract the ZIP. Run these commands with the installed wheel, both native programs and the pinned EDA tools. For a source checkout, substitute the path to its ww executable.":
      "Extract the test ZIP into a fresh evidence/ directory. Use your original project path and any history override. With a source checkout, replace wirewitness with the path to ww.");
    set("commands","wirewitness trial project.json --replay evidence\nwirewitness replay evidence/closed.ww");
    get("learn").hidden=cube;
    set("simulation","iverilog -g2012 -s ww_trial -o experiment.vvp evidence/instrumented.sv experiment.sv\nvvp experiment.vvp +waves\nwirewitness trial-wave evidence/report.json trial.vcd"+(item.clock && item.clock!=="clk" ? " --clock '"+item.clock+"'":""));
  }

  function load(i) {
    item=items[i];
    r=item.r;
    stats=Drive.counter(r);
    chosen=all();
    const raw=r.readings.findIndex(x=>x.signal==="alarm");
    const first=(item.slug==="burst-boolean"||item.slug==="grant-boolean")?0:raw<0?r.readings.length-1:raw;
    if(lab)chosen.delete(first);
    cursor=r.readings[first].edge-1;
    center();
    pick(first);
    describe();
    update();
  }

  function preset(which) {
    chosen=all();
    if(which==="clear")chosen.clear();
    if(which==="sticky")r.readings.forEach((x,i)=>{if(x.signal==="alarm")chosen.delete(i);});
    const first=openSlot();
    if(first>=0)pick(first);
    update();
  }

  function scroll(amount) {
    const offset=cursor-start;
    start=Math.max(0,Math.min(r.clocks-span,start+amount*span));
    cursor=start+offset;
    plot();
    edgeInfo();
  }

  activate("resolve",()=>{
    if(chosen.has(focused)&&openSlot()>=0) {pick(openSlot());update();}
    else toggle(focused,false);
  });
  for(const id of ["clear","sticky","all"])activate(id,()=>preset(id));
  for(const [id,direction] of [["next",1],["back",-1]])activate(id,()=>{pick(focused+direction);update();});
  navigate("left",()=>move(cursor-1));
  navigate("right",()=>move(cursor+1));
  navigate("prev-page",()=>scroll(-1));
  navigate("next-page",()=>scroll(1));
  get("edges").addEventListener("keydown",event=>{
    if(event.altKey || event.ctrlKey || event.metaKey || event.shiftKey)return;
    const i=Number(event.target.getAttribute("data-edge"))-1;
    if(i<0)return;
    const to={ArrowLeft:i-1,ArrowRight:i+1,Home:0,End:r.clocks-1}[event.key];
    if(!Number.isInteger(to))return;
    event.preventDefault();
    move(Math.max(0,Math.min(to,r.clocks-1)));
    focusCursor();
  });
  activate("experiment-download",()=>download("experiment.sv",Drive.experiment(item,focused,chosen),"text/plain;charset=utf-8"));
  activate("fault-download",()=>download("fault.sv",current().monitor,"text/plain;charset=utf-8"));
  activate("save",()=>download("wirewitness-"+item.slug+".zip",Uint8Array.from(atob(item.bundle),c=>c.charCodeAt(0)),"application/zip"));
  for(const a of document.querySelectorAll('a[href="#proof"]'))a.addEventListener("click",()=>{get("proof").open=true;});

  items.forEach((item,i)=>{
    const option=make("option","",item.title);
    option.value=String(i);
    controls.append(option);
  });
  get("switch").hidden=items.length===1;
  controls.addEventListener("change",()=>load(Number(controls.value)));
  const link=lab&&typeof location!=="undefined"?
    new URLSearchParams(location.search).get("case"):null;
  const initial=Math.max(0,items.findIndex(item=>item.slug===link));
  if(initial)controls.selectedIndex=initial;
  load(initial);
  function resizePlot() {
    if(capacity()===span)return;
    // A tab stop can be several clocks away from the inspection cursor.
    // Keep both in view when possible. A resize never changes the readings.
    const active=document.activeElement;
    const cell=active?.closest("#edges [data-edge], #sites [data-edge]");
    const edge=cell?Number(cell.getAttribute("data-edge"))-1:cursor;
    center();
    if(Math.abs(cursor-edge)>=span)cursor=edge;
    start=Math.max(edge-span+1,Math.min(start,edge));
    plot();
    edgeInfo();
    if(cell)get(active.id).focus({preventScroll:true});
    else if(get("pan").contains(active) && (active.disabled || get("pan").hidden))focusCursor();
  }
  if(typeof window!=="undefined")window.addEventListener("resize",resizePlot);
  if(typeof ResizeObserver!=="undefined")new ResizeObserver(resizePlot).observe(get("edges"));
})();
