// Independent browser regression for the self-contained lab. Render the exact
// generated document in an iframe with its own viewport and original CSP.
// No browser extension, WebDriver, HTTP server or external pages are needed.
import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {mkdtempSync, readFileSync, rmSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {pathToFileURL} from "node:url";

export function runLab(file,exercise) {
  const input=readFileSync(file,"utf8");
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
    return answer.result;
  } finally {
    rmSync(work,{recursive:true,force:true,maxRetries:3});
  }
}
