// Use the same pure emitter as the browser. Input comes from a replayed trial.
import {readFileSync} from "node:fs";
import vm from "node:vm";

const path=new URL("../src/wirewitness/static/drive.js",import.meta.url);
const source=readFileSync(path,"utf8");
const model=vm.runInNewContext(source.slice(0,source.indexOf("\n(() => {"))+"\nDrive");
const item=JSON.parse(readFileSync(0,"utf8"));
const all=item.r.readings.map((_,i)=>i);
const runs=all.map(i=>[false,true].map(full=>{
  const enabled=new Set(all);
  if(!full)enabled.delete(i);
  return model.experiment(item,i,enabled);
}));
process.stdout.write(JSON.stringify(runs));
