/* Local experiments. Text is always treated as data, including pasted RTL. */
const WWEditor=(()=>{
  const drafts=new WeakMap();
  let draft,owner;
  function draftFor(item,r) {
    let d=drafts.get(item);
    if(!d) {
      d={sources:{...(item.sources||{})},cfg:{...item.config,delay:r.delay},nets:item.nets,
         name:Object.keys(item.sources||{})[0],dirty:false};
      drafts.set(item,d);
    }
    if(!d.dirty)d.cfg.delay=r.delay;
    return d;
  }
  function sourceOptions() {
    return Object.keys(draft.sources).map(name=>`<option ${name===draft.name?"selected":""} value="${esc(name)}">${esc(name)}</option>`).join("");
  }
  function field(id,label,value,type="text",limits="") {
    return `<label>${label}<input id="${id}" type="${type}" value="${esc(value)}" ${limits}></label>`;
  }
  function hydrate() {
    const d=draft, c=d.cfg;
    $("#srcFile").innerHTML=sourceOptions();
    $("#source").value=d.sources[d.name]||"";
    $("#source").disabled=!d.name;
    $("#saveRTL").disabled=!d.name;
    $("#edTop").value=c.top||"";
    $("#edClk").value=c.clock||"";
    $("#edReset").value=c.reset?.signal||"";
    $("#edActive").value=String(c.reset?.active??1);
    $("#edStart").value=c.start||"any";
    $("#edEvent").value=c.event||"";
    $("#edHistory").value=c.history||0;
    $("#edDelay").value=c.delay||0;
    $("#edBudget").value=c.budget??"";
    $("#edObserved").value=(c.observed||[]).join(", ");
    $("#extra").value=JSON.stringify(Object.fromEntries(["parameters","assume","prefer"].filter(k=>c[k]!==undefined).map(k=>[k,c[k]])),null,2);
    $("#candidates").value=JSON.stringify(c.candidates||[],null,2);
    drawNets();
  }
  function values(inspect=false) {
    const value=k=>$("#"+k).value.trim();
    const extra=JSON.parse(value("extra")||"{}");
    if(!extra||Object.keys(extra).some(k=>!["parameters","assume","prefer"].includes(k)))throw new Error("Only parameters, assume and prefer belong in advanced settings.");
    if(!Object.keys(draft.sources).length)throw new Error("Load a Verilog source before continuing.");
    const c={...extra,top:value("edTop"),clock:value("edClk"),sources:Object.keys(draft.sources),
      start:value("edStart"),event:value("edEvent")||(inspect?"0":""),
      history:Number(value("edHistory")),delay:Number(value("edDelay")),
      observed:value("edObserved").split(/[,\s]+/).filter(Boolean),
      candidates:inspect?[]:JSON.parse(value("candidates")||"[]")};
    if(value("edReset"))c.reset={signal:value("edReset"),active:Number(value("edActive"))};
    if(value("edBudget")!=="")c.budget=Number(value("edBudget"));
    return c;
  }
  function drawNets() {
    const list=draft.nets||[],query=$("#netQuery").value.toLowerCase();
    const matches=list.filter(n=>n.name.toLowerCase().includes(query));
    $("#netCount").textContent=list.length?num(matches.length)+" nets":"";
    $("#netNames").innerHTML=list.map(n=>`<option value="${esc(n.name)}"></option>`).join("");
    $("#netRows").innerHTML=matches.slice(0,100).map(n=>{
      const key=esc(n.name),w=n.width;
      return `<div class="netRow"><span><code>${key}</code> <small>${w}b · ${n.register?"register":esc(n.direction)}</small></span>
        <button data-net="${key}" data-role="observe" title="Add ${key} to the current probes">Observe</button>
        <button data-net="${key}" data-role="offer" data-width="${w}" title="Offer ${key} as a probe">Offer</button></div>`;
    }).join("")||`<p class="muted">${list.length?"No matching nets.":app.key?"Inspect the source to list its retained signals.":"Open a local studio to re-extract nets from changed RTL."}</p>`;
    if(matches.length>100)$("#netRows").innerHTML+='<p class="muted">First 100 matches. Refine your search to see more.</p>';
  }
  function show(item,r,app) {
    owner=item;draft=draftFor(item,r);
    heading("Experiment",app.key?"Work on trusted RTL. Compilation runs in this local studio.":"Edit a project locally. Download it and run the compiler to produce new results.",
      `<label class="file">${icon("project")}Load files<input class="visuallyHidden" id="upload" type="file" accept=".v,.sv,.vh,.svh,.json,.wwproj" multiple></label>
      <button class="outlined" data-act="newDesign">New design</button>`);
    $("#screen").innerHTML=`<div class="editorGrid">
      <div class="stack">
       <section class="panel">
        <div class="panel-h"><h2>RTL source</h2><div class="inline">
         <select id="srcFile" aria-label="Source file"></select>
         <button class="bare" id="saveRTL" data-save="source" aria-label="Save current source">${icon("export")}</button></div></div>
        <textarea class="source" id="source" spellcheck="false" aria-label="Verilog source"></textarea>
        <div class="body small muted">Load the trusted .sv and .v files together, optionally with a project JSON. A new upload replaces the editor draft.</div>
       </section>
       <section class="panel body block">
        <div class="row"><h2>Signal inventory</h2>${app.key?'<button class="outlined" data-act="inspect">Inspect RTL</button>':'<span class="small muted">Recorded nets</span>'}</div>
        <div class="row"><input id="netQuery" type="search" aria-label="Find a signal" placeholder="Filter by name"><span id="netCount" class="small muted"></span></div>
        <div id="netRows"></div>
       </section>
      </div>
      <section class="panel body block settings">
       <h2>Observation contract</h2>
       <div class="two">${field("edTop","Top module","")}${field("edClk","Clock","")}</div>
       <div class="two">${field("edReset","Reset signal","")}<label>Polarity<select id="edActive"><option value="1">Active high</option><option value="0">Active low</option></select></label></div>
       <label>Start state<select id="edStart"><option value="any">Sliding · arbitrary state</option><option value="reset">First window after reset</option><option value="reachable">Sliding · reachable after reset</option></select></label>
       ${field("edEvent","Failure expression","","text",'list="netNames" spellcheck="false"')}<datalist id="netNames"></datalist>
       <div class="three">${field("edHistory","History",0,"number",'min="0" max="64"')}${field("edDelay","Delay",0,"number",'min="0" max="64"')}${field("edBudget","Budget","","number",'min="0" placeholder="No limit"')}</div>
       ${field("edObserved","Current probes","","text",'placeholder="valid, ready"')}
       <label>Candidate bundles · JSON<textarea class="mono" rows="6" spellcheck="false" id="candidates"></textarea></label>
       <details><summary>Parameters, assumptions and preferred inputs</summary><textarea aria-label="Advanced settings JSON" class="mono" rows="5" spellcheck="false" id="extra"></textarea></details>
       ${app.key?`<label class="choice"><input id="checked" type="checkbox" ${app.native?"checked":"disabled"}>${app.native?"Require the Rattle proof":"Kernel missing · unchecked exploration only"}</label>
       <label class="choice"><input id="map" type="checkbox">Estimate standalone iCE40 area</label>`:'<pre class="cmd">./ww build design.wwproj -o result</pre>'}
       <div class="inline"><button class="outlined" data-act="saveDesign">Save project</button>
       ${app.key?'<button class="primary" data-act="compile">Compile</button>':'<button class="primary" data-act="edit">Local studio</button>'}</div>
       <p class="muted small" id="editorStatus" role="status"></p>
      </section></div>`;
    hydrate();
    $("#netQuery").oninput=drawNets;
    $("#source").oninput=e=>{draft.sources[draft.name]=e.target.value;draft.nets=[];drawNets();dirty();};
    $("#srcFile").onchange=e=>{draft.name=e.target.value;$("#source").value=draft.sources[draft.name];};
    $("#upload").onchange=e=>load(e.target.files);
    $(".settings").oninput=dirty;
    $("#netRows").onclick=e=>{
      const btn=e.target.closest("button[data-net]");
      if(!btn)return;
      const {net,role,width}=btn.dataset;
      try {
        const c=values();
        if(role==="observe")$("#edObserved").value=[...new Set([...c.observed,net])].join(", ");
        else if(!c.candidates.some(a=>a.name===net)) {
          c.candidates.push({name:net,signals:[net],cost:Number(width)});
          $("#candidates").value=JSON.stringify(c.candidates,null,2);
        }
        dirty();
      } catch(err){message(err.message,true);}
    };
    if(draft.dirty)message("Uncompiled draft. The other views show the previous result.");
  }
  function message(s,error=false){
    const m=$("#editorStatus"); if(!m)return;
    m.className=error?"error":"muted small";m.textContent=s;
  }
  function dirty(){
    draft.dirty=true;
    message("Uncompiled draft. The other views show the previous result.");
    try {draft.cfg=values();} catch { /* preserve the editor text while it is being typed */ }
  }
  async function load(files) {
    if(!files?.length)return;
    try {
      const incoming={};let cfg=null;
      for(const f of files) {
        const text=await f.text();
        if(f.name.endsWith(".wwproj")){
          const p=JSON.parse(text);
          if(p.format!=="wirewitness.project/1")throw new Error("Unrecognized project.");
          cfg=p.config;Object.assign(incoming,p.sources);
        } else if(f.name.endsWith(".json"))cfg=JSON.parse(text);
        else incoming[f.name]=text;
      }
      const first=Object.keys(incoming)[0];
      if(!first)throw new Error("Select at least one RTL source file.");
      const top=incoming[first].match(/\bmodule\s+([a-zA-Z_]\w*)/)?.[1]||"";
      draft.sources=incoming;draft.name=first;draft.nets=[];draft.cfg=cfg||{top,clock:"clk",event:"",history:1};
      hydrate();dirty();
    } catch(err){message(err.message,true);}
  }
  async function action(kind) {
    try {
      if(kind==="newDesign"){
        draft.cfg={top:"top",clock:"clk",event:"fault"};draft.sources={"top.sv":"module top(input wire clk, input wire fault);\nendmodule\n"};
        draft.name="top.sv";draft.nets=[];hydrate();dirty();return;
      }
      const config=values(kind==="inspect");
      const project={format:"wirewitness.project/1",config,sources:draft.sources};
      if(kind==="saveDesign")return save("design.wwproj",JSON.stringify(project,null,2),"application/json");
      if(!app.key||!["inspect","compile"].includes(kind))return;
      const session=owner;
      const buttons=[...document.querySelectorAll(".editorGrid button, .editorGrid input, .editorGrid select, .editorGrid textarea")];
      const enabled=buttons.filter(el=>!el.disabled);
      enabled.forEach(el=>el.disabled=true);
      try {
        message(kind==="inspect"?"Extracting retained nets…":"Searching, generating hardware and checking the result…");
        const endpoint=kind==="inspect"?"/inspect":"/compile";
        const response=await fetch(endpoint,{method:"POST",headers:{"Content-Type":"application/json","X-WireWitness":app.key},
          body:JSON.stringify({...project,checked:$("#checked").checked,map:$("#map").checked})});
        const result=await response.json();
        if(!response.ok)throw new Error(result.error||"Analysis failed");
        if(page!=="project"||item()!==session)return;
        if(kind==="inspect"){
          draft.nets=result.nets;drawNets();message(plural(result.nets.length,"net")+" retained");return;
        }
        draft.dirty=false;app.designs.unshift(result);page="trace";initProject(0);window.scrollTo(0,0);
      } finally {
        enabled.forEach(el=>el.disabled=false);
      }
    } catch(err){message(err.message,true);}
  }
  return {show,action};
})();
