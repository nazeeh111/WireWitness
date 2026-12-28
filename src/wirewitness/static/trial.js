(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const data = JSON.parse($("experiment").textContent);
  const fmt = n => n.toLocaleString("en-US");
  const text = (id,value) => { $(id).textContent = value; };
  const same = (a,b) => a.join() === b.join();
  const make = (tag, cls, value) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (value !== undefined) el.textContent = value;
    return el;
  };
  const save = (name, blob) => {
    const url = URL.createObjectURL(blob);
    const a = make("a");
    a.href = url;
    a.download = name;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  };
  const record = data.record;
  if (Trial.print(Trial.golden,data.tokens) !== data.reference ||
      Trial.print(Trial.early,data.tokens) !== data.early ||
      Trial.family.length !== record.behaviors ||
      Trial.family.reduce((n,g) => n + g.codes.length,0) !== record.programs ||
      Trial.good.codes.length !== record.equivalent.length) {
    throw new Error("The embedded circuit family does not match the example");
  }

  let commands = [...Trial.defaults];
  let mask = 16;
  let index = 0;
  let editing = false;
  let local = null;
  let shown = Trial.early;
  const selected = i => !!(mask & (1 << i));

  function trace(values) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns,"svg");
    svg.setAttribute("viewBox","0 0 500 44");
    svg.setAttribute("preserveAspectRatio","none");
    svg.setAttribute("aria-hidden","true");
    const start = values[0] === null ? 1 : 0;
    const height = bit => bit ? 8 : 36;
    let path = "M" + (100 * start) + " " + height(values[start]);
    values.slice(start).forEach(bit => { path += " V" + height(bit) + " h100"; });
    const fill = document.createElementNS(ns,"path");
    fill.setAttribute("d",path + " V36 H" + (100 * start) + " Z");
    fill.setAttribute("class","fill");
    const stroke = document.createElementNS(ns,"path");
    stroke.setAttribute("d",path);
    svg.append(fill,stroke);
    return svg;
  }

  function signal(name, values, cls, note, bit, flags=0) {
    const row = make("div","line signal " + cls);
    const label = make("div","label",name);
    const lane = make("div","wave");
    const cells = make("div","cells");
    values.forEach((v,i) => {
      const toggle = editing && bit && i > 0;
      const item = make(toggle ? "button" : "span","",v === null ? "?" : v);
      const desc = note + " " + (i+1) + " · " + (v === null ? "arbitrary initial state" : v);
      item.setAttribute("title",desc);
      item.setAttribute("aria-label",(toggle ? "Toggle " : "") + desc);
      if (selected(i)) item.classList.add("selected");
      if (flags & (1 << i)) item.classList.add("difference");
      if (toggle) {
        item.id = name + "-" + i;
        item.setAttribute("aria-pressed",String(!!v));
        item.onclick = () => { commands[i-1] ^= bit; refresh(); };
      }
      cells.append(item);
    });
    lane.append(cells,trace(values));
    row.append(label,lane);
    $("waves").append(row);
  }

  function timeline(sim, witness) {
    const {edges,target} = sim;
    const flags = target.word ^ witness.word;
    ["edges","waves","readings"].forEach(id => $(id).replaceChildren());
    edges.forEach(({name},i) => {
      const active = selected(i);
      const heading = make("span",active ? "sampled" : "");
      heading.append(make("span","",i+1),make("b","",name));
      $("edges").append(heading);
      const cell = make("div",active ? "chosen" : "");
      const button = make("button");
      button.id = "read-" + i;
      button.setAttribute("aria-label","Read sticky after edge " + (i+1) +
        ", reference " + target.levels[i]);
      button.setAttribute("aria-pressed",String(active));
      button.title = (active ? "Remove" : "Add") + " reading after edge " + (i+1);
      button.onclick = () => { mask ^= 1 << i; refresh(); };
      button.append(make("span","",active ? target.levels[i] : "+"));
      cell.append(button);
      $("readings").append(cell);
    });
    signal("put",edges.map(e => e.put),"","Put before edge",2);
    signal("take",edges.map(e => e.take),"","Take before edge",1);
    signal("full",edges.map(e => e.full),"logic","Full before edge");
    signal("dropped",edges.map(e => e.drop),"logic","Drop at edge");
    signal("Reference",target.levels,"ref","Reference sticky after edge");
    signal(local ? "Local" : "Other",witness.levels,"other","Comparison sticky after edge",0,flags);
    text("hint",editing ? "Toggle put or take to change the drive. Edge 1 always clears the mailbox."
      : "Choose which sticky levels to read after the edges. Inputs and full are shown before each edge.");
    $("edit").setAttribute("aria-pressed",String(editing));
    text("edit",editing ? "Finish editing" : "Edit inputs");
  }

  function advise(sim, n) {
    const complete = n === Trial.good.codes.length;
    $("bench").classList.toggle("complete",complete);
    const k = Trial.indices(mask).length;
    text("verdict",complete ? "Only correct monitors fit" :
      !k ? "No readings selected" : "A fault can still pass");
    text("fits",fmt(n));
    const count = k === 1 ? "one reading" : k + " readings";
    text("detail",complete ? "programs match the readings. All six agree with the reference on every binary history in this two-gate family."
      : !k ? "All programs fit an empty capture. Only six have the required behavior."
      : "programs match " + count + ". Of those, " + fmt(n - 6) + " can give a wrong result.");
    const extra = Trial.augment(sim,mask);
    const action = $("action");
    if (complete) {
      text("why",k === 2 ? "The rise requires a true alarm on edge 5. The earlier low excludes every premature alarm."
        : "Just two of these readings are enough. Remove the others to see which ones matter.");
      text("action",k === 2 ? "Remove the earlier reading" : "Keep just edges 4 and 5");
      action.onclick = () => { mask = k === 2 ? 16 : 24; refresh(); };
    } else if (!extra) {
      const fix = Trial.repair(commands,mask);
      const changed = fix.commands.flatMap((c,i) => commands[i] === c ? [] : [i+2]);
      const which = changed.length === 1 ? "edge " + changed[0] : "edges " + changed.join(", ");
      const reads = fix.more.map(i => i+1).sort();
      text("why","Even all five readings leave a fault hidden. Change " + which +
        (reads.length === 2 ? " and read edges " + reads.join(" and ") + "." :
         reads.length ? " and read edge " + reads[0] + "." : " to expose it."));
      text("action","Use the closest complete test");
      action.onclick = () => {
        commands = fix.commands;
        for (const i of fix.more) mask |= 1 << i;
        refresh();
      };
    } else {
      const edge = extra[0];
      text("why",extra.length === 1 ? (edge === 3 && mask === 16 && same(commands,Trial.defaults)
        ? "Read just before the blocked write. A low bit rules out an alarm during replacement."
        : "One more reading can rule out every incorrect program.")
        : "Two additional readings can rule out all the faulty programs. Start with edge " + (edge+1) + ".");
      text("action","Read after edge " + (edge+1));
      action.onclick = () => { mask |= 1 << edge; refresh(); };
    }
  }

  function lines(code) {
    return Trial.print(code,data.tokens).split("\n").map(line => line.trim())
      .filter(line => /^(assign |wire gate_|if \(clear\)|else if \(alarm\))/.test(line));
  }

  function compare(sim, witness, choices) {
    const target = sim.target;
    const difference = witness.word ^ target.word;
    const mismatch = Trial.indices(difference & mask);
    const misses = Trial.indices(difference);
    const equivalent = Trial.logic(shown).key === Trial.good.key;
    const equal = same(shown,Trial.golden);
    $("picker").hidden = !!local || choices.length < 2;
    text("counter",(index+1) + " / " + choices.length);
    text("altTitle",local ? "Local file" : "Other monitor");
    $("right").closest("section").classList.toggle("complete",equivalent);
    $("bench").classList.toggle("wrong-file",!!local && !equivalent);
    if (equivalent) {
      text("case",equal ? "Exact file match" : "The same behavior on every edge");
      text("cause",equal ? "The file matches the archived monitor byte for byte." :
        same(shown,Trial.swapped) ? "Swapping the inputs to the first AND gate preserves every result. Even a complete test cannot recover their written order." :
        "This arrangement computes the same drop condition and sticky update for all binary inputs.");
    } else if (mismatch.length) {
      const i = mismatch[0];
      text("verdict","File fails after edge " + (i+1));
      text("case","This file fails after edge " + (i+1));
      text("cause","The selected sticky level should be " + target.levels[i] +
        ". This implementation produces " + witness.levels[i] + ".");
    } else if (misses.length) {
      const i = misses[0];
      const early = same(shown,Trial.early) && same(commands,Trial.defaults);
      text("case", early ? "An early alarm looks like a real drop" : "A hidden difference after edge " + (i+1));
      text("cause",early ? "The other monitor ignores take. It fires while the full slot is being replaced, so both sticky bits end high." :
        "The other sticky bit is " + witness.levels[i] + " after edge " + (i+1) +
        ". The reference reads " + target.levels[i] + ". The selected samples miss this difference.");
    } else {
      text("case","These commands hide a fault");
      const other = Trial.run(Trial.logic(shown),Trial.drive(Trial.defaults));
      text("cause","Both sticky traces agree for all five edges here. On the original drive the other monitor reads " +
        other.levels.slice(-2).join("") + " instead of 01.");
    }
    const left = lines(Trial.golden), right = lines(shown);
    ["left","right"].forEach((side,j) => {
      $(side).replaceChildren(...(j ? right : left).map((line,i) =>
        make("span",left[i] === right[i] ? "" : "change",line)));
    });
    $("download").hidden = !!local;
    $("leave").hidden = !local;
  }

  function refresh(change=0) {
    const active = document.activeElement?.id;
    const sim = Trial.simulate(commands);
    const choices = Trial.candidates(sim,mask);
    index = change ? (index + change + choices.length) % choices.length : 0;
    shown = local || choices[index];
    const witness = Trial.run(Trial.logic(shown),sim.edges);
    if (!change) advise(sim, Trial.count(sim,mask));
    timeline(sim,witness);
    compare(sim,witness,choices);
    text("comparisonStatus",change ? "Comparison " + (index+1) + " of " + choices.length + ". " +
      $("case").textContent + ". " + $("cause").textContent : "");
    // A local result can hide the picker or download button. Leaving hides its own button.
    const target = active ? $(active) : null;
    if (target?.closest("[hidden]")) $("load").focus();
    else if (target && target !== document.activeElement) target.focus({preventScroll:true});
  }

  $("edit").onclick = () => { editing = !editing; refresh(); };
  $("previous").onclick = () => refresh(-1);
  $("next").onclick = () => refresh(1);
  $("save").onclick = () => {
    const bytes = Uint8Array.from(atob(data.download.data),c => c.charCodeAt(0));
    save("trigger-lab.zip",new Blob([bytes],{type:"application/zip"}));
  };
  $("download").onclick = () => save("alternative.sv",new Blob([Trial.print(shown,data.tokens)],{type:"text/plain"}));
  $("load").onclick = () => $("file").click();
  let revision = 0;
  function leave() {
    revision++;
    local = null;
    text("fileStatus","");
    $("file").value = "";
    refresh();
  }
  $("leave").onclick = leave;
  $("restore").onclick = () => {
    commands = [...Trial.defaults];
    mask = 16;
    editing = false;
    leave();
  };
  $("file").onchange = async () => {
    const file = $("file").files[0];
    if (!file) return;
    const current = ++revision;
    local = null;
    text("fileStatus","Checking the two-gate spelling locally…");
    refresh();
    let found = null;
    try {
      if (file.size <= 720) {
        const bytes = new Uint8Array(await file.arrayBuffer());
        found = Trial.recognize(String.fromCharCode(...bytes), data.tokens);
      }
    } catch {
      if (current === revision) text("fileStatus","Could not read the file. No comparison.");
      return;
    } finally {
      if (current === revision) $("file").value = "";
    }
    if (current !== revision) return;
    local = found;
    text("fileStatus",found ? "Matched this file to a program in the modeled family." :
      "Outside this exact two-gate template. No file verdict. Showing the built-in example.");
    refresh();
  };
  refresh();
})();
