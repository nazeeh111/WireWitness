import {runLab} from "./lab_browser.mjs";

async function examine(frame, source, widths) {
  const results=[];
  for(const width of widths) {
    const ready=new Promise(resolve=>{frame.onload=resolve;});
    frame.width=width;
    frame.srcdoc=source;
    await ready;
    const doc=frame.contentDocument,win=frame.contentWindow;
    await doc.fonts.ready;
    const get=id=>doc.getElementById(id);
    const text=id=>get(id).textContent;
    const click=id=>get(id).click();
    const expect=(ok,message)=>{if(!ok)throw new Error(width+" · "+message);};
    const data=JSON.parse(text("experiment"));
    const selected=()=>get("lines").querySelector('button[aria-pressed="true"]');
    function geometry() {
      const view=doc.documentElement.clientWidth;
      expect(view>width-26 && doc.documentElement.scrollWidth<=view+1,"page overflow");
      for(const e of doc.querySelectorAll("button,summary,#cost-proof,#clock-score,#score-math,.track,.name,.toolbar")) {
        const r=e.getBoundingClientRect();
        if(!r.width || !r.height)continue;
        expect(r.left>=-1 && r.right<=view+1 && e.scrollWidth<=e.clientWidth+1,"clipping "+(e.id||e.textContent.slice(0,34)));
        if(e.tagName==="BUTTON")expect(r.width>=24 && r.height>=24,"small target");
      }
    }
    expect(data.clock.switch===22 && data.clock.total===47 && data.clock.tax===2,"wrong certificate");
    expect(text("title")==="Alarm recovered" && text("settled")==="16 / 16 known","recovery");
    expect(doc.querySelectorAll("#table .diff").length===1,"expected one changed word");
    get("cost-proof").open=true;
    expect(text("cost-proof").includes("47 − 12 × 2 = 23"),"end condition");
    click("initial");
    expect(text("title")==="49,152 possible alarms" && text("settled")==="0 / 16 known","initial count");
    expect(get("clock-score").hidden && get("source").selectedIndex===0,"score leaked into capture");
    expect(text("reading").includes("sticky 1") && selected().textContent==="39","capture site");
    geometry();
    for(const stage of ["initial","final"]) {
      click(stage);
      click("switch-edge");
      expect(selected().textContent==="22" && text("clock-score").includes("Phase change on 1111"),"no phase switch");
      click("last-edge");
      expect(selected().textContent==="23" && text("score-math")==="47 earned + 0 reserve − 24 spent = 23","wrong final account");
      const press=key=>selected().dispatchEvent(new win.KeyboardEvent("keydown",{key,bubbles:true}));
      press("Home");
      let reset=0,raw=0,paid=0;
      const distinct=new Set();
      for(let n=1;n<=23;n++) {
        const step=data.follow[n-1];
        const [state,credit,earned,reserve,spent,score]=data.clock.rows[n-1];
        if(!step)reset++;
        else if(step[2])raw++;
        if(credit!==null) {
          expect(step && !distinct.has(step[1]),"charged twice");
          distinct.add(step[1]);
          paid+=credit;
        }
        expect(paid===earned && raw===spent && paid+reserve-2*raw===n && score===n,"rank at "+n);
        expect(selected().textContent===String(n) && doc.activeElement===selected(),"cursor "+n);
        expect(text("clock-score").includes("State "+state+" ·") && text("score-math").endsWith("= "+n),"score label "+n);
        if(stage==="initial")expect(!text("reading").match(/(sticky|alarm) [01]/),"future answer");
        if(n===13 && stage==="final")expect(text("reading").includes("alarm 1"),"missing extra hit");
        geometry();
        if(n<23)press("ArrowRight");
      }
      expect(reset===4 && raw===12 && distinct.size===16,"wrong resources");
    }
    get("table").querySelectorAll("button")[7].click();
    expect(selected().textContent==="13" && text("decision").includes("Alarm 1"),"extra alarm selection");
    get("evidence").open=true;
    get("pins").open=true;
    geometry();
    results.push({width});
  }
  return results;
}

for(const row of runLab(new URL("../docs/phase.html",import.meta.url),examine)) {
  console.log("Viewport",row.width,"checked all 23 scores in both stages");
}
