/* The exported SVG and the scrubber use exactly the same sample geometry. */
const WWPlot = (() => {
  const ink = "#e1e3e5", sub = "#acafb6", dim = "#99999f", bad = "#ff927c", clear = "#79e4ce";
  const escape = x => String(x).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;");
  const fmt = x => Math.round(x * 100) / 100;
  const hex = s => {
    if (!s || /[x?]/i.test(s)) return "–";
    return s.length === 1 ? s : BigInt("0b" + s).toString(16).toUpperCase().padStart(Math.ceil(s.length/4),"0");
  };
  const clip = (s,n) => s.length<=n ? s : s.slice(0,Math.floor(n*.45))+"…"+s.slice(1-Math.ceil(n*.55));
  const text = (x,y,v,color=sub,size=12,align="start",mono=false) =>
    '<text x="'+fmt(x)+'" y="'+fmt(y)+'" text-anchor="'+align+'" fill="'+color+'" font-size="'+size+
    '" font-family="'+(mono?'IBM Plex Mono, Menlo, monospace':'Public Sans, Helvetica, sans-serif')+'">'+escape(v)+'</text>';
  const rect = (x,y,w,h,fill,opacity=1) =>
    '<rect x="'+fmt(x)+'" y="'+fmt(y)+'" width="'+fmt(w)+'" height="'+fmt(h)+'" fill="'+fill+'" opacity="'+opacity+'"/>';
  const path = (d,c,width=1) => '<path d="'+d+'" stroke="'+c+'" stroke-width="'+width+'" fill="none" stroke-linejoin="round"/>';
  function pairFor(r,i) {
    if (r.traces.pairs.length) return r.traces.pairs[i];
    return r.traces.samples;
  }
  function rows(r,index,filter="main") {
    const pair=pairFor(r,index);
    const rows=[];
    for(const sig of r.traces.signals) {
      if(sig.name===r.event && sig.kind!=="observed") continue;
      const a=pair.bad?.signals[sig.name], b=pair.clear?.signals[sig.name];
      if(filter==="main" && sig.kind==="input" && r.traces.signals.length>7) continue;
      if(filter==="different" && (!a||!b||a.join()===b.join())) continue;
      rows.push({...sig,a,b});
    }
    rows.push({name:r.event,kind:"target",a:pair.bad?.event,b:pair.clear?.event,width:1});
    return rows;
  }

  function line(out,s,t,cy,delta,x,dx,compact,gap=0) {
    const end = s.length, level = v=>v==="1"?cy-delta:cy+delta;
    const xx=i=>fmt(x+i*dx);
    for(let i=0;i<end;i++) {
      const v=s[i], top=level(v);
      const different=t && v!==t[i];
      const color=gap>0?bad:gap<0?clear:different?bad:ink;
      if(v==="x") { out.push(text(xx(i+.5),cy+4,"×",dim,12,"middle",true)); continue; }
      if(different && !gap) {
        out.push(rect(xx(i),cy-delta,dx,delta*2,bad,.09));
        out.push(path("M"+xx(i)+" "+level(t[i])+"H"+xx(i+1),clear,2));
      }
      if(i>0 && s[i-1]!==v && s[i-1]!=="x") {
        out.push(path("M"+xx(i)+" "+level(s[i-1])+"V"+top,color,1.6));
      }
      if(!gap && t && i>0 && t[i-1]!==t[i] && t[i-1]!=="x" && (different || t[i-1]!==s[i-1])) {
        out.push(path("M"+xx(i)+" "+level(t[i-1])+"V"+level(t[i]),clear,1.6));
      }
      out.push(path("M"+xx(i)+" "+top+"H"+xx(i+1),color,2));
      if(different && !gap && dx>36) {
        out.push(text(xx(i+.24),top+(v==="1"?-4:13),"A",bad,11,"middle",true));
        out.push(text(xx(i+.24),level(t[i])+(v==="1"?13:-4),"B",clear,11,"middle",true));
      }
    }
  }

  function bus(out,s,y,x,dx,color) {
    for(let i=0;i<s.length;) {
      let j=i+1;while(j<s.length && s[j]===s[i]) j++;
      const start=fmt(x+i*dx), end=fmt(x+j*dx), span=end-start;
      const wedge=Math.min(5,span/5);
      out.push(path("M"+start+" "+y+"L"+fmt(start+wedge)+" "+(y-9)+"H"+fmt(end-wedge)+"L"+end+" "+y+
        "L"+fmt(end-wedge)+" "+(y+9)+"H"+fmt(start+wedge)+"Z",color,1.2));
      const word=hex(s[i]);
      if(span>=24) {
        const label=clip(word,Math.max(2,Math.floor((span-10)/7)));
        out.push(rect((start+end)/2-label.length*3.6-2, y-8,label.length*7.2+4,16,"#111113"));
        out.push(text((start+end)/2,y+4,label,color,11,"middle",true));
      }
      i=j;
    }
  }

  function render(r,opts={}) {
    const idx=opts.index||0, now=opts.cycle??r.history;
    const samples=r.history+r.delay+1;
    const narrow=opts.width<600, left=narrow?90:Math.min(198,Math.max(142,Math.round(opts.width*.19)||150));
    const right=narrow?68:116;
    const width=Math.round(Math.max(opts.width||840,left+right+samples*(narrow?16:30)));
    const dx=(width-left-right)/samples;
    const set=rows(r,idx,opts.filter);
    const pos=i=>left+(i+.5)*dx, pad=narrow?10:20;
    const colA=width-right*.68, colB=width-right*.27;
    let y=40;
    const groups=[],labels={observed:"Current probes",candidate:"Candidate signals",context:"Internal signals",input:"Other inputs",target:"Failure"};
    for(const item of set) {
      if(!groups.length || groups.at(-1).kind!==item.kind) {
        groups.push({kind:item.kind,y,items:[]});y+=28;
      }
      const diff=item.a&&item.b&&item.a.join()!==item.b.join();
      const split=!!(item.a&&item.b&&(opts.split || (item.width>1 && diff)));
      const h=split?64:diff?52:40;
      groups.at(-1).items.push({...item,y:y+h/2,h,diff,split});y+=h;
    }
    const height=y+12;
    const out=['<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Paired execution values at sample '+now+'" width="'+width+'" height="'+height+'" viewBox="0 0 '+width+' '+height+'">',
      '<title>'+escape(r.top)+" · "+escape(r.event)+" · cycle "+now+'</title>',
      rect(0,0,width,height,"#111113"),
      text(pad,24,"Cycle",dim),text(colA,24,"A",bad,12,"middle",true),text(colB,24,"B",clear,12,"middle",true)];
    for(let i=0;i<=samples;i++) {
      out.push(rect(left+dx*i,33,1,height-45,"#29292c"));
      if(i<samples)out.push(text(pos(i),24,i,i===now?clear:i===r.history?ink:sub,12,"middle",true));
    }
    out.push(rect(left+now*dx,33,dx,height-45,clear,.04));
    out.push(path("M"+fmt(pos(now))+" 30V"+(height-11),clear,1));
    for(const group of groups) {
      out.push(rect(0,group.y,width,28,"#1b1b1e"));
      out.push(text(pad,group.y+18,labels[group.kind],sub,12));
      if(group.kind==="target")out.push(text(width-pad,group.y+18,"Target "+r.history+(r.delay?" · Read "+(samples-1):""),sub,12,"end"));
      for(const row of group.items) {
        const cy=row.y, a=row.a, b=row.b;
        out.push('<g><title>'+escape(row.name)+" · A "+escape(a?.map(hex).join(" ")||"—")+" · B "+escape(b?.map(hex).join(" ")||"—")+'</title>');
        out.push(text(pad,cy+4,clip(row.name,Math.floor((left-pad-10)/(narrow?7:8))),row.kind==="target"?bad:ink,narrow?11:13,"start",true));
        if(row.width>1) {
          if(row.split) {
            bus(out,a,cy-13,left,dx,bad); bus(out,b,cy+13,left,dx,clear);
          } else bus(out,a||b,cy,left,dx,ink);
        } else if(row.split) {
          line(out,a,null,cy-14,7,left,dx,narrow,1);line(out,b,null,cy+14,7,left,dx,narrow,-1);
        } else line(out,a||b,a&&b?b:null,cy,9,left,dx,narrow);
        for(const [v,col,c] of [[a,colA,bad],[b,colB,clear]]) {
          const label=hex(v?.[now]);
          out.push(text(col,cy+4,clip(label,narrow?3:6),a&&b&&a[now]!==b[now]?c:sub,narrow?11:13,"middle",true));
        }
        out.push("</g>");
      }
    }

    out.push('<path d="M'+fmt(pos(now)-4)+' 29h8l-4 6z" fill="'+clear+'"/>');
    if(now!==r.history)out.push(path("M"+fmt(pos(r.history))+" "+(height-12)+"v-13",bad,2));
    out.push("</svg>");
    return {svg:out.join(""),width,height,left,dx,now,rows:set};
  }
  return {render,rows,pairFor,hex};
})();
if(typeof module!=="undefined" && module.exports)module.exports=WWPlot;
