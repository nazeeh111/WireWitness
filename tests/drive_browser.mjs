// Independent browser regression for the self-contained lab. Render the exact
// generated document in an iframe with its own viewport and original CSP.
// No browser extension, WebDriver, HTTP server or external pages are needed.
import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {mkdtempSync, readFileSync, rmSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {pathToFileURL} from "node:url";

async function exercise(frame, source, widths) {
  const results=[];
  const expect=(ok,message)=>{if(!ok)throw new Error(message);};
  for(const width of widths) {
    const ready=new Promise(resolve=>{frame.onload=resolve;});
    frame.width=width;
    frame.srcdoc=source;
    await ready;
    const doc=frame.contentDocument;
    const get=id=>doc.getElementById(id);
    const text=id=>get(id).textContent;
    const click=id=>get(id).click();
    await doc.fonts.ready;
    const view=doc.documentElement.clientWidth;
    expect(view<=width && view>=width-25,"Wrong viewport "+view);
    const geometry=()=>{
      const detail=width+" · "+text("title")+" · "+text("page");
      const nodes=doc.querySelectorAll("button, select, summary, .toolbar, #edges, #sites, #verdict");
      for(const el of nodes) {
        const rect=el.getBoundingClientRect();
        if(!rect.width || !rect.height)continue;
        const label=el.id || el.tagName+" "+el.textContent.slice(0,30);
        expect(rect.left>=-1 && rect.right<=view+1,detail+" off screen "+label);
        if(el.matches("button, .toolbar, #verdict"))
          expect(el.scrollWidth<=el.clientWidth+1,detail+" clipped "+label+" "+el.scrollWidth+"/"+el.clientWidth);
        if(el.matches("button"))
          expect(rect.width>=24 && rect.height>=24,detail+" small target "+label);
      }
      expect(doc.documentElement.scrollWidth<=view+1,detail+" page overflow");
      const signals=doc.querySelectorAll("#waves svg");
      expect(signals.length>=4 && signals[0].getBoundingClientRect().width>90,detail+" waveform absent");
    };
    geometry();
    expect(text("pins")==="1010" && text("verdict")==="1 fault fits","Missing initial fault");
    expect(text("before")==="Ref0Fault1" && text("after")==="Ref1Fault1","Wrong sample phases");
    click("site-2");
    expect(text("result")==="Conclusive" && doc.activeElement===get("site-2"),"Read or focus lost");
    click("site-2");
    expect(text("verdict")==="1 fault fits","Undo failed");
    const menu=get("experiment-pick");
    expect(menu.options.length===9,"Changed case list");
    const sizes=[];
    for(let i=0;i<menu.options.length;i++) {
      menu.selectedIndex=i;
      menu.dispatchEvent(new Event("change"));
      const count=parseInt(text("timeline"),10);
      click("all");
      expect(text("result")==="Conclusive","Full test not decisive for "+i);
      click("clear");
      expect(text("result")==="Ambiguous","Empty test not ambiguous for "+i);
      click("all");
      const visited=new Set();
      for(let j=0;j<count && !get("prev-page").disabled;j++)click("prev-page");
      for(let j=0;j<count;j++) {
        geometry();
        for(const cell of get("edges").querySelectorAll("button"))visited.add(Number(cell.textContent));
        if(get("next-page").disabled)break;
        click("next-page");
      }
      expect(visited.size===count && visited.has(1) && visited.has(count),"Inaccessible clock in case "+i);
      click("edge-"+count);
      expect(text("cursor").startsWith("Edge "+count),"Edge navigation failed");
      sizes.push(visited.size);
    }
    // Compare the raw access required when the low vs high grant
    // reading is lost. Route selection must leave the lab unchanged.
    menu.selectedIndex=7;
    menu.dispatchEvent(new Event("change"));
    expect(text("plan-cost")==="2 sticky · 8 direct" && text("verdict")==="1,022 faults fit","Wrong grant costs");
    geometry();
    const target=get("read-word");
    target.selectedIndex=0;
    target.dispatchEvent(new Event("change"));
    expect(text("route-action")==="Read sticky after edge 2" && text("fraction")==="1 / 2 reads","Wrong first idle action");
    get("take-split").focus();
    click("take-split");
    expect(doc.activeElement===get("site-0") && text("result")==="Conclusive","Lost grant site");
    click("resolve");
    click("all");
    click("next");
    click("resolve");
    expect(text("plan-cost")==="1 sticky · 0 direct" && text("pins")==="1000","Wrong missed grant");
    geometry();
    menu.selectedIndex=8;
    menu.dispatchEvent(new Event("change"));
    click("all");
    // The 32-bank case combines the low triple and denial. Removing
    // the triple also frees the denial response, even with the high kept.
    click("price-0");
    expect(text("verdict")==="14 faults fit" && text("word-32")==="100000?","Hidden denial lost");
    geometry();
    get("take-split").focus();
    click("take-split");
    expect(text("word-32")==="1000001" && doc.activeElement===get("price-0"),"Split lost selection or focus");
    get("word-32").focus();
    click("word-32");
    expect(text("cursor")==="Edge 5" && doc.activeElement===get("edge-5"),"Word jump failed");
    expect(text("pins")==="100000" && text("result")==="Conclusive","Inspecting a word changed readings");
    click("clear");
    expect(text("verdict")==="8,589,934,591 faults fit","Large count truncated");
    geometry();
    menu.selectedIndex=6;
    menu.dispatchEvent(new Event("change"));
    click("all");
    click("edge-18");
    expect(text("price-result")==="13 of 13 points · all priced errors ruled out","Bad total");
    get("price-1").focus();
    click("price-1");
    expect(text("price-result")==="11 of 13 points · 2 points short","Denial price lost");
    expect(doc.activeElement===get("price-1") && text("result")==="Ambiguous","Price focus lost");
    click("resolve");
    expect(text("result")==="Conclusive" && text("price-result").startsWith("13 of 13"),"Lost synchronization");
    if(width===1440) {
      // Force layout and dispatch resize at the new width. Headless Chrome's
      // virtual clock can finish before the next compositor frame.
      const resize=target=>{
        frame.width=target;
        const widthNow=doc.documentElement.clientWidth;
        expect(widthNow<=target && widthNow>=target-25,"Resize not applied");
        frame.contentWindow.dispatchEvent(new Event("resize"));
      };
      const key=value=>doc.activeElement.dispatchEvent(new doc.defaultView.KeyboardEvent(
        "keydown",{key:value,bubbles:true,cancelable:true}
      ));
      const desktopSlots=get("edges").childElementCount;
      get("site-1").focus();
      resize(320);
      expect(get("edges").childElementCount<desktopSlots && doc.activeElement===get("site-1"),
        "Lost active marker on resize");
      expect(text("cursor")==="Edge 4" && text("result")==="Conclusive","Resize changed the test");
      get("edge-4").focus();
      key("End");
      expect(doc.activeElement===get("edge-18") && text("cursor")==="Edge 18","End failed");
      key("Home");
      key("ArrowRight");
      expect(doc.activeElement===get("edge-2") && text("cursor")==="Edge 2","Step out of reset");
      get("left").focus();
      click("left");
      expect(doc.activeElement===get("edge-1") && text("cursor")==="Edge 1 · reset","Step back to reset");
      key("End");
      key("ArrowLeft");
      get("right").focus();
      click("right");
      expect(doc.activeElement===get("edge-18"),"Last clock lost focus");
      key("Home");
      get("next-page").focus();
      for(let j=0;j<18 && !get("next-page").disabled;j++)click("next-page");
      expect(doc.activeElement.id.startsWith("edge-"),"Disabled page button lost focus");
      key("End");
      resize(1440);
      expect(doc.activeElement===get("edge-18"),"Lost active clock on resize");
      // Tab can focus an unselected marker, outside a narrower clock window.
      get("site-3").focus();
      resize(390);
      expect(doc.activeElement===get("site-3") && text("cursor")==="Edge 10","Lost distant marker");
      expect(text("fraction")==="7 / 7 reads" && text("result")==="Conclusive","Price changed");
      resize(width);
      geometry();

      // A page change can hide the entire paging group on a short trace.
      menu.selectedIndex=0;
      menu.dispatchEvent(new Event("change"));
      get("edge-1").focus();
      resize(320);
      expect(doc.activeElement===get("edge-1") && !get("pan").hidden,"Distant clock lost focus");
      get("next-page").focus();
      resize(width);
      expect(get("pan").hidden && doc.activeElement===get("edge-1"),"Hidden pager kept focus");

    }
    menu.selectedIndex=5;
    menu.dispatchEvent(new Event("change"));
    expect(get("prices").hidden,"Stale word prices");
    const tiles=get("cover-choices").querySelectorAll("button");
    expect(tiles.length===4 && text("cover-result")==="2 reads · Uncovered 00","Controller exercise");
    tiles[0].click();
    expect(text("cover-result")==="3 reads · All single-word faults covered","Missing third read");
    get("proof").open=true;
    get("wiring").open=true;
    geometry();
    results.push({width,view,clocks:sizes});
  }
  return results;
}

const input=readFileSync(new URL("../docs/drive.html",import.meta.url),"utf8");
const widths=[320,390,768,1024,1440];
const work=mkdtempSync(join(tmpdir(),"ww-browser-"));
const chrome=process.env.CHROME || "google-chrome";
try {
  const path=join(work,"layout.html");
  const literal=JSON.stringify(input).replaceAll("<","\\u003c");
  writeFileSync(path, `<!doctype html><meta charset="utf-8"><iframe height="920"></iframe>
<output id="receipt">loading</output><script>
const frame=document.querySelector("iframe");
const output=document.querySelector("output");
function finish(result) {
  frame.remove();
  output.textContent=encodeURIComponent(JSON.stringify(result));
  document.currentScript?.remove();
}
(${exercise.toString()})(frame,${literal},${JSON.stringify(widths)}).then(
  result=>finish({result}),error=>finish({error:String(error)}));
document.currentScript.remove();
</script>`);
  const run=spawnSync(chrome,[
    "--headless","--no-first-run","--disable-background-networking",
    "--user-data-dir="+join(work,"browser"),"--virtual-time-budget=12000",
    "--window-size=1500,980","--dump-dom",pathToFileURL(path).href,
  ],{encoding:"utf8",timeout:90000,maxBuffer:6<<20});
  if(run.error)throw run.error;
  assert.equal(run.status,0,run.stderr.slice(-500));
  const value=run.stdout.match(/<output id="receipt">([^<]+)<\/output>/)?.[1];
  assert.ok(value && value!=="loading","Browser did not complete the lab");
  const answer=JSON.parse(decodeURIComponent(value));
  assert.ok(!answer.error,answer.error);
  assert.deepEqual(answer.result.map(x=>x.width),widths);
  for(const row of answer.result){
    assert.deepEqual(row.clocks,[7,17,21,9,5,6,18,11,44]);
    console.log("Viewport",row.width,"reachable edges",row.clocks.join("/"));
  }
} finally {
  rmSync(work,{recursive:true,force:true,maxRetries:3});
}
