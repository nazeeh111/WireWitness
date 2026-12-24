(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const data = JSON.parse($("experiment").textContent);
  const {traces,cut,delay,samples} = data.simulation;
  const letters="ABCDEF";
  const times=Array.from({length:samples},(_,i)=>i);
  const pair=[1,5];
  const alarms=[
    ["s_axil_awready","AWREADY"],["s_axil_wready","WREADY"],["reg_wr_en","reg_wr_en"],
    ["queued","queued"],["ww_alarm","alarm"]
  ];
  const other=[
    ["s_axil_awvalid","AWVALID"],["s_axil_wvalid","WVALID"],["s_axil_bvalid","BVALID"],
    ["s_axil_bready","BREADY"],["reg_wr_ack","reg_wr_ack"],["reg_wr_wait","reg_wr_wait"],
    ["ww_valid","valid"],["ww_sticky","sticky"]
  ];
  let width=2, t=9, expanded=false;
  function el(tag,text,cls) {
    const e=document.createElement(tag);
    if (text!==undefined) e.textContent=text;
    if (cls) e.className=cls;
    return e;
  }
  function graphic(parent,tag,attrs) {
    const e=document.createElementNS("http://www.w3.org/2000/svg",tag);
    for(const [key,value] of Object.entries(attrs)) e.setAttribute(key,value);
    parent.append(e);
    return e;
  }
  const attr=(e,name,v)=>e.setAttribute("aria-"+name,String(v));
  const code=i=>traces[i].code[cut].toString(2).padStart(3,"0");
  const same=(a,b)=>code(a).slice(-width)===code(b).slice(-width);
  const differs=j=>traces[pair[0]].signals.ww_alarm[j]!==traces[pair[1]].signals.ww_alarm[j];
  const differences=()=>times.filter(differs);
  const lettersAt=(key,j)=>pair.filter(i=>traces[i].signals[key][j]==="1").map(i=>letters[i]);
  function collisions() {
    const list=[];
    for (let i=0;i<traces.length;i++) for (let j=i+1;j<traces.length;j++)
      if(same(i,j)) list.push([i,j]);
    return list;
  }
  function pick(which,index) {
    if (pair[1-which]===index) pair[1-which]=pair[which];
    pair[which]=index;
    t=differences()[0];
    render();
  }
  const rows=traces.map((trace,i)=>{
    const entry=el("div",undefined,"entry");
    const word=el("span",undefined,"word");
    const reply=el("span",undefined,"reply");
    attr(reply,"label","Alarms "+trace.response.split("").join(" "));
    for (const c of trace.response) reply.append(el("i",c,c==="1"?"high":""));
    const selectors=el("div",undefined,"selectors");
    const controls=["a","b"].map((cls,which)=>{
      const label=el("label",undefined,cls),input=el("input");
      input.type="radio";
      input.name="trace-"+which;
      input.value=letters[i];
      attr(input,"label",letters[i]+" as "+(which?"second":"first")+" trace");
      input.onchange=()=>pick(which,i);
      label.append(input);
      selectors.append(label);
      return input;
    });
    entry.append(el("strong",letters[i]),word,reply,selectors);
    $("runs").append(entry);
    return {entry,word,controls};
  });
  function history() {
    attr($("two"),"pressed",width===2);
    attr($("three"),"pressed",width===3);
    rows.forEach(({entry,word,controls},i)=>{
      const pos=pair.indexOf(i);
      entry.className="entry"+(pos<0?"":pos===0?" selected a":" selected b");
      const bits=code(i);
      word.replaceChildren(el("span",bits[0],width===2?"masked":""),el("span",bits.slice(1)));
      attr(word,"label","Stored "+bits+", showing "+bits.slice(-width));
      controls.forEach((item,n)=>item.checked=n===pos);
    });
    const [a,b]=pair;
    const lettersAB=letters[a]+" and "+letters[b];
    const hit=same(a,b);
    const remaining=collisions().length;
    $("collision").textContent=hit?lettersAB+" both read "+code(a).slice(-width):
      remaining?lettersAB+" still differ":"Six distinct codes";
    $("collision").className=hit?"":"good";
    $("reason").textContent=hit?
      "The same two bits would have to produce both "+traces[a].response+" and "+traces[b].response+" on identical future inputs.":
      remaining?"This pair is safe. Two other pairs share a code when the top bit is dropped.":
      "All six replies fit in three bits. Two bits give only four codes, whichever encoding you choose.";
    $("find").textContent=remaining?(hit?"Next collision →":"Find a collision →"):"Hide the top bit →";
    $("left-run").textContent="Run "+letters[a];
    $("right-run").textContent="Run "+letters[b];
  }
  $("two").onclick=()=>{width=2;render()};
  $("three").onclick=()=>{width=3;render()};
  $("find").onclick=()=>{
    width=2;
    const list=collisions();
    const index=list.findIndex(row=>pair.every(i=>row.includes(i)));
    [pair[0],pair[1]]=list[(index+1)%list.length];
    t=differences()[0];render();
  };
  const ticks=times.map(j=>{
    const btn=el("button",String(j));
    btn.onclick=()=>sample(j);
    attr(btn,"label","Go to sample "+j);
    $("ticks").append(btn);
    return btn;
  });
  function drawSignal([key,label]) {
    const feature=key==="queued"||key==="ww_alarm";
    const wrap=el("div",undefined,feature?"row trace feature":"row trace");
    const name=el("div",undefined,"name");
    name.title=key;
    const values=el("div",undefined,"values");
    name.append(el("b",label),values);
    const lane=el("div",undefined,"lane");
    const svg=graphic(lane,"svg",{viewBox:"0 0 1000 54",preserveAspectRatio:"none","aria-hidden":"true"});
    graphic(svg,"rect",{x:cut*100,y:0,width:(samples-cut)*100,height:54,class:"shared"});
    for (const j of times) {
      graphic(svg,"path",{d:"M"+j*100+" 0v54",class:j===cut?"cut":"grid"});
      if (feature && differs(j+(key==="queued"?delay:0))) {
        graphic(svg,"rect",{x:j*100,y:0,width:100,height:54,class:"delta"});
      }
    }
    const shade=graphic(svg,"rect",{width:100,height:54,class:"now"});
    const levels=pair.map((i,n)=>{
      const cls=n?"b":"a", bits=traces[i].signals[key];
      let d="";
      for (const j of times) {
        const y=n*24+(bits[j]==="1"?8:22);
        if (bits[j]==="1") graphic(svg,"rect",{x:j*100,y,width:100,height:14,class:cls+" high"});
        d+=(j===0?"M0 ":"V")+y+"H"+(j+1)*100;
      }
      graphic(svg,"path",{d,class:cls});
      const v=el("span",undefined,cls);
      values.append(v);
      return v;
    });
    const mark=graphic(svg,"path",{class:"marker"});
    lane.onclick=event=>{
      const bounds=lane.getBoundingClientRect();
      sample(Math.floor((event.clientX-bounds.left)*samples/bounds.width));
    };
    wrap.append(name,lane);
    $("signals").append(wrap);
    return j=>{
      levels.forEach((v,n)=>v.textContent=traces[pair[n]].signals[key][j]);
      shade.setAttribute("x",String(100*j));
      mark.setAttribute("d","M"+(100*j+50)+" 0v54");
    };
  }
  let lanes=[];
  function inspect() {
    const diff=differences();
    const source=t<cut?t:t-delay;
    const due=source+delay;
    const fire=lettersAt("queued",source);
    const who=fire.length===2?"Both runs":fire.length?"Only "+fire[0]:"Neither run";
    $("source").textContent=String(source);
    $("due").textContent=String(due);
    $("source").className=t===source?"active":"";
    $("due").className=t===due?"active":"";
    attr($("source"),"label","Inspect write at "+source);
    attr($("due"),"label","Inspect alarm at "+due);
    $("source").onclick=()=>sample(source);
    $("due").onclick=()=>sample(due);
    const note=who+" queued a write at "+source+". ";
    const answer=fire.length===1?"The alarms must differ at "+due+".":
      "Both alarms must be "+(fire.length?1:0)+" at "+due+".";
    $("explanation").textContent=note+answer;
    $("decision").textContent=pair.map(i=>
      "Run "+letters[i]+" at "+source+" was "+
      (traces[i].signals.queued[source]==="1"?"confirmed":"ruled out")+" at sample "+data.decisions[i][source]+"."
    ).join(" ")+" Both answers are due at "+due+".";
    const next=diff.find(n=>n>t)??diff[0];
    const target=diff.length===1&&t===next?t-delay:next;
    $("jump").textContent=target===t-delay?"Inspect write →":
      diff.length===1?"See alarm →":"Next difference →";
    $("jump").onclick=()=>sample(target);
    $("spoken").textContent=$("collision").textContent+". Sample "+t+". "+note+answer;
    const id=letters[pair[1]];
    $("commands").textContent=[
      "./ww horizon axi-traces/project/payload.json \\",
      "  --replay axi-traces/evidence --timeout 480",
      "",
      "./ww scan axi-traces/project/payload.json axi-traces/six.vcd \\",
      "  --from-horizon axi-traces/evidence --scope "+id+" \\",
      "  --tap-bus "+id+".probe --reset-net "+id+".rst \\",
      "  --skip 1 --anchor reset --at "+source+" --timeout 480"
    ].join("\n");
  }
  function sample(j) {
    t=Math.max(0,Math.min(samples-1,j));
    $("cursor").value=String(t);
    $("current").textContent="Sample "+t;
    attr($("cursor"),"valuetext","Sample "+t);
    lanes.forEach(update=>update(t));
    ticks.forEach((btn,k)=>attr(btn,"pressed",k===t));
    inspect();
  }
  function render() {
    history();
    $("signals").replaceChildren();
    lanes=(expanded?[...alarms,...other]:alarms).map(drawSignal);
    sample(t);
  }
  $("cursor").oninput=()=>sample(Number($("cursor").value));
  $("more").onclick=()=>{
    expanded=!expanded;
    attr($("more"),"expanded",expanded);
    $("more").textContent=expanded?"Fewer signals":"More signals";
    render();
  };
  const amounts=[1n];
  for(let i=1;i<=128;i++) amounts.push(amounts[i-1]+amounts[Math.max(0,i-3)]);
  const stops=[1,4,8,16,32,64,128].map(d=>{
    const button=el("button",String(d));
    button.onclick=()=>setDelay(d);
    attr(button,"label","Set delay to "+d);
    $("stops").append(button);
    return {button,d};
  });
  function setDelay(d) {
    $("lag").value=String(d);
    $("lag-value").textContent=d+(d===1?" clock":" clocks");
    const c=amounts[d];
    const b=(c-1n).toString(2).length;
    $("minimum").textContent=b+(b===1?" data bit":" data bits")+" required";
    $("count").textContent=c.toLocaleString("en-US")+" distinct states";
    stops.forEach(item=>attr(item.button,"pressed",d===item.d));
    if (d===64||d===128) hardware(d);
  }
  $("lag").oninput=()=>setDelay(Number($("lag").value));
  function hardware(d) {
    const rows=data.placement[d];
    const cells=rows.map(v=>v.cells);
    $("costs").replaceChildren();
    for(const r of rows) {
      const tr=el("tr");
      if(r.cells===Math.min(...cells)) tr.className="best";
      for (const key of ["cap","data","ff","lut","cells"]) tr.append(el("td",String(r[key])));
      tr.lastChild.style.setProperty("--value",100*r.cells/Math.max(...cells)+"%");
      $("costs").append(tr);
    }
    attr($("d64"),"pressed",d===64);
    attr($("d128"),"pressed",d===128);
    const [,three,,ten]=rows;
    $("savings").textContent="At "+d+" clocks, increasing the block limit from 3 to 10 saves "+
      (three.ff-ten.ff)+" registers but costs "+(ten.cells-three.cells)+" extra logic cells.";
  }
  $("d64").onclick=()=>setDelay(64);
  $("d128").onclick=()=>setDelay(128);
  function download(name,contents,type) {
    const blob=new Blob([contents],{type});
    const link=el("a");
    link.href=URL.createObjectURL(blob);
    link.download=name;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(()=>URL.revokeObjectURL(link.href),30000);
  }
  $("get-vcd").onclick=()=>download("six.vcd",data.waveform,"text/plain");
  $("rtl").onclick=()=>download("monitor.sv",data.monitor,"text/plain");
  $("get-zip").onclick=$("archive").onclick=()=>download(
    "wirewitness-axi.zip",Uint8Array.from(atob(data.archive),c=>c.charCodeAt(0)),"application/zip"
  );
  $("checksum").textContent=data.sha256;
  $("transcript").textContent=data.transcript;
  $("assurance").textContent="Rattle accepted "+data.questions+
    " obligations. Both AnTT kernels checked the decoded controller and the four-clock monitor equations. "+
    "RTL elaboration and the readers remain trusted. This page displays recorded results.";
  setDelay(128);
  render();
})();
