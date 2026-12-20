/* An adaptive read plan pertains to the same physical run as its VCD. */
const WWReads=(()=>{
  const sessions=new WeakMap();
  function state(c) {
    if(!sessions.has(c))sessions.set(c,{plan:c.resolution,answers:"",manual:false,menu:""});
    return sessions.get(c);
  }
  function offer(p) {return p.signal+"@"+p.cycle+"="+p.cost;}
  function walk(s) {
    const r=s.plan.report;
    let node=r.tree,spent=0;
    const path=[];
    for(const bit of s.answers){
      const index=node[0], p=r.readings[index];
      path.push({index,p,bit});
      spent+=p.cost;
      node=node[Number(bit)+1];
    }
    return {node,path,spent};
  }
  function lanes(path) {
    const compatible=[0,1,2,3].filter(n=>path.every(({p,bit})=>{
      if(p.signal==="lane[0]")return (n&1)===Number(bit);
      if(p.signal==="lane[1]")return (n>>1)===Number(bit);
      return true;
    }));
    const labels=[0,1,2,3].map(n=>{
      const possible=compatible.includes(n);
      const flag=path.find(({p})=>p.signal==="full["+n+"]");
      return `<div class="lane ${possible?"possible":""} ${flag?.bit==="1"?"failed":""}">
        <span>Lane ${n}</span><code>${flag?"full = "+flag.bit:possible?"?":"—"}</code></div>`;
    });
    return `<div class="lanes" aria-label="Possible destinations">${labels.join("")}</div>`;
  }
  function panel(c,cmd) {
    if(!c||c.report.status!=="ambiguous")return "";
    const s=state(c);
    if(!s.plan)return app.key?form(s):"";
    const r=s.plan.report;
    const {node,path,spent}=walk(s);
    const ask=Array.isArray(node), next=ask?r.readings[node[0]]:null;
    const example=!!s.plan.recorded;
    const showLive=example&&!s.manual;
    const answer=node===null?"No combination of those readings suffices":node?"Failure confirmed":"Failure ruled out";
    const title=ask?"Which bit should I read next?":answer;
    const mode=showLive?"Recorded VCD":example?"What-if path":"Your answers";
    const rows=path.map(({p,bit},i)=>`<li><span class="mono">${i+1}</span>
        <span>${code(p.signal)} <span class="faint">· cycle ${p.cycle}</span></span><code>${bit}</code></li>`).join("");
    const menu=r.readings.map(p=>"--read '"+offer(p)+"'").join(" ");
    const replay=cmd.replace("./ww diagnose","./ww resolve").replace("--replay evidence",menu+" --replay policy");
    const progress=node===null?"":`<span class="mono">${num(spent)} / ${num(r.worst_cost)} spent</span>`;
    return `<article id="readPlan" class="panel" aria-label="Adaptive readings">
      <div class="panel-h"><h2>${title}</h2><span class="muted small">${mode}</span></div>
      <div class="body block skipline">
        ${r.worst_cost===null?'<p>Two compatible executions still disagree. Try another signal or sample.</p>':
        `<div class="readTotals"><span><strong class="metric">${num(r.worst_cost)}</strong> worst-case cost</span>
          <span class="muted">Fixed set <b class="mono">${num(r.fixed_cost)}</b></span>${progress}</div>
        <p class="muted">${example?"A request was issued one clock ago. Read its destination, then check whether that lane is full when the reply arrives.":"Use additional readings of this exact execution. Another run can have different hidden state."}</p>
        ${example?lanes(path):""}
        ${rows?'<ol class="readHistory">'+rows+'</ol>':""}
        ${ask?`<div class="readNext">
          <div>${code(next.signal)} <span>· cycle ${next.cycle}</span><small>Before the rising edge at VCD time ${next.time} · cost ${num(next.cost)}</small></div>
          <div class="inline">
            ${showLive?'<button data-act="readRecorded" class="primary">Read from VCD '+icon("right")+'</button>':""}
            <span class="small muted">${showLive?"What if":"Value"}</span>
            <button class="outlined bit" data-act="read0" aria-label="Answer zero">0</button>
            <button class="outlined bit" data-act="read1" aria-label="Answer one">1</button>
          </div></div>`:
          `<p class="readConclusion ${node?"hot":"trace"}">${s.manual&&example?"In this hypothetical path, ":""}${code(r.event)} = ${Number(node)} at cycle ${r.target_cycle}</p>`}
        <div class="inline">
          ${path.length?`<button class="flat" data-act="readBack">${icon("left")}Undo read</button>
            <button class="flat" data-act="readReset">${icon("reset")}Start over</button>`:""}
        </div>`}
        <details class="readProof"><summary>Cost evidence and replay</summary>
          <div class="block"><p>${checked(r)?"Rattle checked "+plural(r.questions,"circuit obligation")+".":"Unchecked exploration."}
          ${r.lower_bound_nodes?"The host checked "+plural(r.lower_bound_nodes,"adversary node")+" against "+plural(r.witnesses,"example")+" for the adaptive lower bound.":""}</p>
          ${r.readings.length?pairs(r.readings.map(p=>[p.signal+" · cycle "+p.cycle,plural(p.cost,"unit")])):""}
          <div><button data-act="readSave" class="outlined">${icon("export")}Save policy ZIP</button></div>
          ${checked(r)?`<p>Extract to <code>policy</code>. Use the original project and VCD.</p><pre class="cmd" tabindex="0">${esc(replay)}</pre>`:""}
          ${r.tree!==null&&checked(r)?'<p>Recheck the quoted circuit using AnTT. Direct verification has size limits.</p><pre class="cmd" tabindex="0">python3 tools/check_adaptive.py policy/adversary.json</pre>':""}
          </div></details>
        ${app.key?form(s):""}
      </div></article>`;
  }
  function form(s) {
    const value=s.menu||s.plan?.report.readings.map(offer).join("\n")||"";
    return `<details class="readMenu"><summary>Price additional readings</summary>
      <div class="block"><p class="muted">Offer up to 32 single bits from this execution. Enter one <code>net@cycle=price</code> per line. Cycle 0 is the first retained sample.</p>
      <label>Reading menu<textarea id="reads" class="mono" rows="4" spellcheck="false" placeholder="take@9=1">${esc(value)}</textarea></label>
      <div><button class="outlined" data-act="readPlan">Find a policy</button></div>
      <p id="readStatus" class="small" role="status"></p></div></details>`;
  }
  function download(c) {
    const p=state(c).plan;
    if(p)save("policy.zip",Uint8Array.from(atob(p.bundle),ch=>ch.charCodeAt(0)),"application/zip");
  }
  async function action(c,kind) {
    if(!c)return;
    const s=state(c);
    if(kind==="readSave")return download(c);
    if(kind==="readPlan"&&app.key){
      const owner=active(),button=$('[data-act="readPlan"]'),line=$("#readStatus");
      s.menu=$("#reads").value;
      const readings=s.menu.trim().split(/\s+/).filter(Boolean);
      try {
        if(!readings.length)throw new Error("Enter a reading and its price.");
        button.disabled=true;
        line.className="muted";line.textContent="Comparing fixed and adaptive plans…";
        const response=await fetch("/resolve",{method:"POST",
          headers:{"Content-Type":"application/json","X-WireWitness":app.key},
          body:JSON.stringify({config:activeConfig(),sources:item().sources,checked:app.native,
            readings,capture:{vcd:c.input,settings:c.report.settings}})});
        const info=await response.json();
        if(!response.ok)throw new Error(info.error||"Unable to resolve this capture.");
        s.plan=info;s.answers="";s.manual=false;
        if(page!=="capture"||owner!==active())return;
      }catch(err){line.className="error";line.textContent=err.message;return;}
      finally{button.disabled=false;}
    }else if(s.plan){
      const {node}=walk(s);
      if(kind==="readBack")s.answers=s.answers.slice(0,-1);
      if(kind==="readReset")s.answers="";
      if(!s.answers)s.manual=false;
      if(Array.isArray(node)){
        if(kind==="readRecorded"&&s.plan.recorded&&!s.manual)s.answers+=s.plan.recorded[node[0]];
        if(kind==="read0"||kind==="read1"){s.answers+=kind.slice(-1);s.manual=true;}
      }
    }
    render();
    const {node}=walk(s);
    const prompt=Array.isArray(node)?"Read "+s.plan.report.readings[node[0]].signal:
      node===null?"Still ambiguous":node?"Failure confirmed":"Failure ruled out";
    $("#status").textContent=prompt;
    const target=$('[data-act="readRecorded"]')||$('[data-act="read0"]')||$('[data-act="readReset"]');
    target?.focus({preventScroll:true});
    clearTimeout(noticeTimer); noticeTimer=setTimeout(()=>{$("#status").textContent="";},1800);
  }
  return {panel,action,has:c=>!!c&&!!state(c).plan};
})();
