#!/usr/bin/env node
"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const path=require("node:path");
const html=fs.readFileSync(path.join(__dirname,"..","web","offline.html"),"utf8");
const match=html.match(/<script>([\s\S]*?)<\/script>/);
assert.ok(match,"offline recovery script exists");
const source=match[1].split("async function copyText(text){")[0];
function harness(fetchImpl){
 let id=0;const timers=new Map(),dh={},wh={},navigations=[];
 const status={textContent:""},retry={addEventListener(_n,fn){this.handler=fn;}};
 const document={visibilityState:"visible",getElementById(x){return x==="reconnect-status"?status:x==="retry-check"?retry:null;},addEventListener(n,fn){dh[n]=fn;}};
 const window={location:{replace(x){navigations.push(x);}},setTimeout(fn,delay){const n=++id;timers.set(n,{fn,delay});return n;},clearTimeout(n){timers.delete(n);},addEventListener(n,fn){wh[n]=fn;}};
 vm.runInNewContext(source,{window,document,fetch:fetchImpl,Date,Math,Error,Promise},{filename:"offline.html"});
 async function flush(){await new Promise(r=>setImmediate(r));await new Promise(r=>setImmediate(r));}
 async function fire(){const x=[...timers.entries()][0];assert.ok(x,"retry is scheduled");timers.delete(x[0]);x[1].fn();await flush();return x[1].delay;}
 return {timers,dh,wh,status,retry,navigations,document,flush,fire};
}
(async()=>{
 const h=harness(async()=>{throw Error("offline");});
 await h.flush();
 assert.equal([...h.timers.values()][0].delay,2000);
 assert.equal(await h.fire(),2000);
 assert.equal([...h.timers.values()][0].delay,4000);
 assert.equal(await h.fire(),4000);
 assert.equal([...h.timers.values()][0].delay,8000);
 await h.fire();await h.fire();await h.fire();await h.fire();
 assert.equal([...h.timers.values()][0].delay,30000,"retry is capped at thirty seconds");
 h.document.visibilityState="hidden";h.dh.visibilitychange();
 assert.equal(h.timers.size,0,"polling pauses in hidden tabs");
 h.document.visibilityState="visible";h.dh.visibilitychange();await h.flush();
 assert.equal([...h.timers.values()][0].delay,2000,"visible retry resets the backoff");
 h.retry.handler();await h.flush();
 assert.equal([...h.timers.values()][0].delay,2000,"manual retry resets the backoff");
 let active=0,maxActive=0,finish;
 const healthy=harness(()=>{active++;maxActive=Math.max(active,maxActive);return new Promise(resolve=>{finish=value=>{active--;resolve(value);};});});
 healthy.wh.online();
 assert.equal(maxActive,1,"online event cannot overlap the in-flight probe");
 finish({ok:true,json:async()=>({ok:true,app:"DevConsole Studio",capabilities:["diagnostics_bundle"]})});
 await healthy.flush();
 assert.deepEqual(healthy.navigations,["/"]);
 assert.equal(healthy.timers.size,0,"polling stops after recovery");
 console.log("PASS: bounded exponential retry, manual retry, visibility pause, no overlap and recovery redirect");
})().catch(e=>{console.error(e);process.exitCode=1;});
