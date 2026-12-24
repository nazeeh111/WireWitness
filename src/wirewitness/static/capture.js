/* Capture evidence is independent of the deployment claim on the Traces tab. */
const WWCapture=(()=>{
  const sessions=new WeakMap();
  let display;
  const content=()=>sessions.get(active())||active().capture;
  const chart=()=>display;
  const status={
    failure:["Failure confirmed","Every legal execution matching these readings fails at the target."],
    clear:["Failure ruled out","Every legal execution matching these readings is clear at the target."],
    ambiguous:["Both outcomes fit the capture","One compatible execution fails at the target and another is clear. Unmeasured signals may differ."],
    inconsistent:["Capture conflicts with the model","No legal execution matches these readings. Check the mapping, cycle alignment, reset and assumptions."]
  };
  function startSettings(r){
    return {clock:r.clock,skip:0,map:Object.fromEntries(r.observed.map(name=>[name,name])),reset:null};
  }
  function editor(r,c) {
    const settings=c?.report.settings||startSettings(r);
    return `<article class="panel body block settings">
      <h2>Load a capture</h2>
      <p class="muted small">Use a digital VCD from the active design. The reader samples before rising edges. X and Z are wildcards.</p>
      <label>Waveform<input type="file" id="vcdFile" accept=".vcd"></label>
      <label>Clock path<input type="text" id="capClock" value="${esc(settings.clock)}"></label>
      <label>Reset path · optional<input type="text" id="capReset" value="${esc(settings.reset||"")}"></label>
      <label>Skip rising edges<input type="number" min="0" id="capSkip" value="${settings.skip}"></label>
      <label>Project net to VCD path<textarea class="mono" rows="5" id="capMapping" spellcheck="false">${esc(JSON.stringify(settings.map,null,2))}</textarea></label>
      <p class="muted small">${app.native?"Rattle proof required":"The local kernel is missing. The result will be unchecked."} Only mapped nets constrain the answer.</p>
      <button class="primary" data-act="diagnose">Analyze VCD</button>
      <p id="capStatus" role="status"></p></article>`;
  }
  function explain(c) {
    const d=c.report;
    const reason=d.reason.map(f=>`<tr><td>${code(f.signal)}</td>
        <td class="num">${f.value}</td><td><button class="flat" data-act="cycle-${f.cycle}">Cycle ${f.cycle} ${icon("right")}</button></td></tr>`).join("");
    const why=d.status==="ambiguous"?"Only the mapped readings constrain these two reconstructions. Try a longer delay or include an extra channel.":
      reason?"Drop any one of these readings and the remaining ones no longer force this conclusion. Other explanations may exist.":
      "The model and assumptions alone force this conclusion.";
    return `<article class="panel">
      <div class="panel-h"><h2>${d.status==="ambiguous"?"Compatible executions":"Decisive readings"}</h2>
      <span class="inline small">${marker(checked(d)?"positive":"warning")}${checked(d)?"Rattle checked":"Unchecked"}</span></div>
      ${reason?'<div class="matrix"><table><thead><tr><th>Net</th><th>Value</th><th>Sample</th></tr></thead><tbody>'+reason+'</tbody></table></div>':""}
      <div class="body block"><p class="muted">${esc(why)}</p>
      <div class="inline wrap"><button class="outlined" data-act="capExport">${icon("export")}Export evidence</button>
      <button class="flat" data-act="capInput">Save input VCD</button></div></div></article>`;
  }
  function command(r,c,replay=false) {
    const s=c?.report.settings||startSettings(r);
    const quote=shellWord;
    return ["./ww diagnose",item().sources?"design.wwproj":"project.json","capture.vcd","--clock",quote(s.clock),
      "--skip",s.skip,...(s.reset?["--reset-net",quote(s.reset)]:[]),...Object.entries(s.map).flatMap(([k,v])=>["--probe",quote(k+"="+v)]),
      ...samplingOptions(),replay?"--replay evidence":"-o evidence"].join(" ");
  }
  function history(c) {
    if(!c?.recording)return "";
    return `<article class="panel">
      <div class="panel-h"><h2>Recorded values</h2><span class="small muted">Wishbone readback</span></div>
      <p class="body muted small">These are the simulated scope samples. Only put and ack from the selected window reach the diagnosis. The executions above reconstruct other signals.</p>
      <div class="matrix scrollSamples"><table><thead><tr><th>Tag</th><th>Put</th><th>Ack</th><th>Payload</th><th>Valid</th><th>Alarm</th><th>Sticky</th></tr></thead>
      <tbody>${c.recording.map((r,i)=>{
        const start=c.report.settings.skip;
        const end=start+c.report.edge_times.length;
        return `<tr class="${r.t===41?"targetRow":i<start||i>=end?"faint":""}"><td>${r.t}</td><td>${r.p}</td><td>${r.a}</td><td>0x${r.d.toString(16).toUpperCase().padStart(2,"0")}</td><td>${r.v}</td><td class="${r.g?"hot":""}">${r.g}</td><td>${r.s}</td></tr>`;
      }).join("")}</tbody></table></div></article>`;
  }
  function show(r) {
    const c=content(),d=c?.report;
    const titles=d?status[d.status]:["Analyze a captured waveform","Check whether the observed values force a failure, exclude it or leave both executions possible."];
    const policy=WWReads.has(c);
    const title=policy?"Resolve the missing readings":titles[0];
    const description=policy?"The original readings admit both outcomes. Find the next bit to read from the same execution.":titles[1];
    heading((d&&!checked(d)?"Unchecked · ":"")+title,description,
      delayAction()+ '<button class="flat" data-page="trace">Compiled plan '+icon("right")+'</button>');
    const any=d&&Object.keys(d.samples).length;
    display=any?{...r,traces:{pairs:[],signals:c.signals,samples:d.samples}}:null;
    const summary=d?`<article class="panel body block"><h2>Sampling</h2>
      ${c.source?`<p class="muted small">${esc(c.source)}.${c.recording?" Target tag 41. The VCD clock shows sample order.":""}</p>`:""}
      ${pairs([["Target","Cycle "+r.history],["VCD time",d.edge_times[r.history]],["Clock",d.settings.clock],["Edges skipped",d.settings.skip],
          ["Known bits",num(d.known_bits)],["Wildcard bits",num(d.unknown_bits)],["Diagnosis checks",d.questions]])}
      <p class="muted small">${scope(r)} ${r.reset?(d.settings.reset?"Reset checked at sampled edges.":"Reset assumed from the project."):""} ${r.assume.length?"Conditional on "+esc(r.assume.join(", "))+".":""}</p>
      <details><summary>Mapped signals</summary>${pairs(Object.entries(d.settings.map))}</details></article>`:"";
    $("#screen").innerHTML=`<div class="grid"><div class="stack">
      ${WWReads.panel(c,command(r,c,true))}
      ${policy?'<p class="muted">Original capture · These reconstructions use only the initial readings.</p>':""}
      ${d?explain(c):""}
      ${any?timingPanel(display):""}
      ${history(c)}
      <article class="panel body block"><h2>${d?"Reproduce the diagnosis":"Read your VCD"}</h2>
      <p class="muted">Use the active project and a VCD with the mapped paths. ${d?(checked(d)?"Download the evidence and extract it to a directory named evidence.":"Keep the unchecked trial and run a fresh diagnosis with the checker installed."):"Edit the signal names in this example command."}</p>
      <pre class="cmd" tabindex="0">${esc(command(r,c,!!d&&checked(d)))}</pre>
      ${item().sources?'<div><button data-save="project" class="outlined">Save project</button></div>':""}
      <p class="muted small">${app.key?"Input and output stay in the local studio.":"Run ./ww studio to load new captures interactively."}</p></article>
      </div><div class="stack">${app.key?editor(r,c):""}${summary}${delays(r)}</div></div>`;
    if(display){draw();if(watchPlot)watchPlot.observe($("#plot"));}
  }
  function exportFiles() {
    const c=content();
    if(!c)return exportsPanel();
    modal("Capture evidence",`<p>${checked(c.report)?"Rattle accepted this analysis.":"This analysis is unchecked."} Replay requires the original capture and project.</p>
    <div class="downloads">
      <button data-act="capZip"><span>Diagnosis ZIP<small>Claim, readings and available proof</small></span>${icon("export")}</button>
      ${WWReads.has(c)?'<button data-act="readSave"><span>Read policy ZIP<small>Fixed set, adaptive tree and evidence</small></span>'+icon("export")+'</button>':""}
      <button data-act="capInput"><span>Input VCD<small>Original trace used for this diagnosis</small></span>${icon("export")}</button>
      ${c.output?'<button data-act="capOutput"><span>Compatible VCD<small>Reconstructed sample executions</small></span>'+icon("export")+'</button>':""}
      ${item().sources?'<button data-save="project"><span>Project with RTL<small>design.wwproj</small></span>'+icon("export")+'</button>':""}
    </div>`);
  }
  async function action(kind) {
    const c=content();
    if(kind.startsWith("read"))return WWReads.action(c,kind);
    if(kind==="capInput"&&c)return save("capture.vcd",c.input);
    if(kind==="capOutput"&&c)return save("compatible.vcd",c.output);
    if(kind==="capZip"&&c)return save("evidence.zip",Uint8Array.from(atob(c.bundle),ch=>ch.charCodeAt(0)),"application/zip");
    if(kind==="capExport")return exportFiles();
    if(kind.startsWith("cycle-")){
      if(display){scrub(Number(kind.slice(6)));$("#plot").focus();}
      else notice("No execution matches this capture.");
      return;
    }
    if(kind!=="diagnose"||!app.key)return;
    const btn=$('[data-act="diagnose"]'),line=$("#capStatus"),owner=active();
    btn.disabled=true;
    try {
      const f=$("#vcdFile").files?.[0];
      if(!f)throw new Error("Select a VCD file.");
      if(f.size>2*1024*1024)throw new Error("Use the CLI for files larger than 2 MiB.");
      const settings={clock:$("#capClock").value.trim(),reset:$("#capReset").value.trim()||null,
        map:JSON.parse($("#capMapping").value),skip:Number($("#capSkip").value)};
      const project={config:activeConfig(),sources:item().sources};
      line.textContent="Checking compatible executions…";line.className="muted small";
      const vcd=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(await f.arrayBuffer());
      const response=await fetch("/diagnose",{method:"POST",headers:{"Content-Type":"application/json","X-WireWitness":app.key},
        body:JSON.stringify({...project,checked:app.native,capture:{vcd,settings}})});
      const info=await response.json();
      if(!response.ok)throw new Error(info.error||"Unable to analyze this capture");
      sessions.set(owner,info);
      if(page==="capture"&&active()===owner){cycle=report().history;render();window.scrollTo(0,0);}
    } catch(err){line.className="error";line.textContent=err.message;}
    finally{btn.disabled=false;}
  }
  return {action,show,chart,exportFiles};
})();
