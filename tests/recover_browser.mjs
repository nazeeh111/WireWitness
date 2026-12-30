import {runLab} from "./lab_browser.mjs";

async function examine(frame, source, widths) {
  const results=[];
  for(const width of widths) {
    const ready=new Promise(resolve=>{frame.onload=resolve;});
    frame.width=width;
    frame.srcdoc=source;
    await ready;
    const doc=frame.contentDocument;
    const win=frame.contentWindow;
    await doc.fonts.ready;
    const get=id=>doc.getElementById(id);
    const text=id=>get(id).textContent;
    const click=id=>get(id).click();
    const data=JSON.parse(text("experiment"));
    const expect=(ok,message)=>{if(!ok)throw new Error(width+" · "+message);};
    const view=doc.documentElement.clientWidth;
    expect(view<=width && view>=width-25,"Wrong viewport "+view);
    const geometry=()=>{
      expect(doc.documentElement.scrollWidth<=view+1,"document overflow");
      expect(doc.querySelectorAll("#lines svg").length===4,"missing traces");
      for(const item of doc.querySelectorAll("button, select, summary, .track, .toolbar, #finding, .name")) {
        const box=item.getBoundingClientRect();
        if(!box.width || !box.height)continue;
        const name=item.id || item.textContent.slice(0,30);
        expect(box.left>=-1 && box.right<=view+1,"off screen "+name);
        if(item.tagName!=="SELECT")expect(item.scrollWidth<=item.clientWidth+1,"clipped "+name);
        if(item.tagName==="BUTTON") expect(box.width>=24 && box.height>=24,"small target "+name);
      }
    };
    expect(text("title")==="Alarm recovered","missing identified result");
    expect(text("settled")==="15 / 15 known","wrong known count");
    expect(doc.querySelectorAll("#table .diff").length===8,"wrong number of differences");
    const table=get("table").querySelectorAll("button");
    expect(get("table").querySelector(".outside").textContent==="1111—","unreachable word");
    expect(!text("lines").includes("…"),"clipped connector");
    expect(text("command").includes("--history 0"),"missing history override");
    expect([...table].map(n=>n.lastChild.textContent[0]).join("")==="010101010101011","changed table");
    const selected=()=>get("lines").querySelector('button[aria-pressed="true"]');
    geometry();
    const downloads=[];
    const blobs=new Map();
    // Inspect the bytes synchronously. Reading a Blob asynchronously can
    // lose a race against headless Chrome's virtual time deadline.
    const byBlob=new WeakMap();
    win.Blob=class extends win.Blob {
      constructor(parts,options) {
        super(parts,options);
        byBlob.set(this,parts[0]);
      }
    };
    win.URL.createObjectURL=blob=>{
      blobs.set(String(blobs.size),blob);
      return String(blobs.size-1);
    };
    win.HTMLAnchorElement.prototype.click=function() {
      downloads.push([this.download,blobs.get(this.getAttribute("href"))]);
    };
    click("save");
    click("zip");
    click("initial");
    expect(text("title")==="16,384 possible alarms" && text("settled")==="1 / 15 known","initial count");
    expect(text("reading").includes("alarm 1") && selected().textContent==="31","missing sample");
    expect(get("source").selectedIndex===0 && text("phase").startsWith("1 recorded reading."),"wrong source");
    expect(doc.querySelectorAll("#lines .mark").length===1,"disabled channel appeared");
    click("save");
    for(const [i,name] of ["recovered.sv","diagnosis.zip","readback.sv"].entries()) {
      const [filename,blob]=downloads[i];
      const base64=i===1 ? data.bundle : data.sv[name];
      const bytes=byBlob.get(blob);
      const original=atob(base64);
      expect(filename===name && blob.size===original.length && bytes.length===original.length &&
        bytes.every((x,j)=>x===original.charCodeAt(j)),"changed file "+name);
    }
    for(let i=0;i<14;i++) {
      table[i].click();
      const n=data.follow.findIndex(s=>s && (s[2]||s[3]) && parseInt(s[1],2)===i)+1;
      expect(Number(selected().textContent)===n && text("reading").includes("requested"),"wrong next test "+i);
      expect(text("reason").includes("Both fit"),"missing alternative");
      expect(!text("reading").match(/(alarm|sticky) [01]/),"future reading leaked");
      geometry();
    }
    table[0].click();
    get("support").lastChild.click();
    expect(get("source").selectedIndex===0 && text("reading").includes("No reading recorded"),"unmeasured value");
    get("support").firstChild.click();
    expect(text("reading").includes("sticky requested"),"no sticky follow-up");
    click("jump");
    expect(text("reading").includes("alarm requested") && text("decision").includes("0000"),"pair lost during navigation");
    click("final");
    for(let i=0;i<15;i++) {
      table[i].click();
      const expected=[0,1,0,1,0,1,0,1,0,1,0,1,0,1,1][i];
      expect(text("reading").endsWith(" "+expected),"wrong measured value for "+i);
      expect(text("decision").includes("Alarm "+expected),"wrong disposition "+i);
      get("support").firstChild.click();
      geometry();
    }
    for(const [index,size] of [31,28].entries()) {
      get("source").selectedIndex=index;
      get("source").dispatchEvent(new win.Event("change"));
      const key=k=>selected().dispatchEvent(new win.KeyboardEvent("keydown",{key:k,bubbles:true}));
      key("Home");
      for(let n=1;n<=size;n++) {
        expect(Number(selected().textContent)===n && doc.activeElement===selected(),"lost keyboard at "+n);
        if(n===1)expect(text("reading").includes("reset"),"reset lost");
        if(n<size)key("ArrowRight");
      }
      key("ArrowLeft");
      expect(Number(selected().textContent)===size-1,"left arrow");
      key("End");
      expect(get("next").disabled,"end");
    }
    get("pins").open=true;
    get("evidence").open=true;
    geometry();
    results.push({width,edges:59,downloads:downloads.length});
  }
  return results;
}

for(const row of runLab(new URL("../docs/recover.html",import.meta.url),examine)) {
  console.log("Viewport",row.width,"inspected edges",row.edges,"downloads",row.downloads);
}
