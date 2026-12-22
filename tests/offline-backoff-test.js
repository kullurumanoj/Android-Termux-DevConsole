#!/usr/bin/env node
"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const path=require("node:path");
const html=fs.readFileSync(path.join(__dirname,"..","web","offline.html"),"utf8");
const serviceWorker=fs.readFileSync(path.join(__dirname,"..","web","sw.js"),"utf8");
assert.ok(html.includes('id="termux-recovery-guide"'),"offline page exposes a Termux recovery guide");
assert.ok(html.includes("This is a guided recovery page, not a Termux command runner"),"offline page is explicit about browser execution limits");
assert.ok(html.includes("termux-setup-storage"),"recovery guide explains shared-storage permission");
const expectedRecoverySteps=[
 "Prepare and verify a fresh backup BEFORE uninstalling Termux",
 "Uninstall the old Termux app",
 "Enable Android shared-storage access",
 "Bootstrap and restore the selected backup",
 "Review the restore report",
 "Launch Studio"
];
let lastStep=-1;
for(const step of expectedRecoverySteps){
 const index=html.indexOf(step);
 assert.ok(index>lastStep,"offline recovery steps are in the safe order: "+step);
 lastStep=index;
}
assert.ok(html.includes("restore.sh</code> bootstrap is present"),"pre-uninstall checklist requires the new restore helper");
assert.ok(html.includes("every archive"),"pre-uninstall checklist checks all backup checksums");
assert.ok(html.includes('id="recovery-restore-command">BACKUP_DIR="$HOME/storage/shared/TermuxPortable"'),"offline recovery includes a default backup directory");
assert.ok(html.includes("devconsole.backupLocation.v1"),"offline recovery reads the saved backup folder preference");
assert.ok(html.includes("pkg install -y git gh"),"offline fallback installs Git and GitHub CLI only for private source checkout recovery");
assert.ok(html.includes("Termux ARM64 tools"),"recovery guide explains native SDK tool repair");
assert.ok(html.includes("recover your saved branch"),"manual recovery preserves the original DevConsole branch");
assert.ok(html.includes('id="update-command">set -e\npkg install -y git gh'),"offline page provides a fail-fast, branch-aware private checkout fallback");
assert.ok(html.includes('data-copy-feedback="recovery-restore-feedback"'),"restore command has its own copy feedback target");
assert.ok(html.includes('doctor --toolchain'),"recovery guide includes the post-restore toolchain check");
assert.ok(html.includes("RESTORE-AFTER-TERMUX-REINSTALL.txt"),"custom backup locations point to their portable recovery note");
assert.ok(serviceWorker.includes('devconsole-studio-offline-v15'),"offline cache version is bumped to pre-cache the updated recovery guide");
assert.ok(serviceWorker.includes("fetchNavigationWithRetry"),"service worker retries transient navigation errors before showing offline page");
assert.ok(!html.includes('id="termux-recovery-guide" open'),"reinstall recovery guide starts collapsed so the offline page stays calm");

const match=html.match(/<script>([\s\S]*?)<\/script>/);
assert.ok(match,"offline recovery script exists");
const source=match[1].split("async function copyText(text){")[0];
function harness(fetchImpl,backupLocation="",hash=""){
 let id=0;const timers=new Map(),dh={},wh={},navigations=[];
 const status={textContent:""},retry={addEventListener(_n,fn){this.handler=fn;}};
 const nodes={"recovery-folder-label":{textContent:""},"recovery-verify-command":{textContent:""},"recovery-restore-command":{textContent:""},"recovery-doctor-command":{textContent:""}};
 const document={visibilityState:"visible",getElementById(x){return x==="reconnect-status"?status:x==="retry-check"?retry:(nodes[x]||null);},addEventListener(n,fn){dh[n]=fn;}};
 const window={localStorage:{getItem(key){return key==="devconsole.backupLocation.v1"?backupLocation:null;}},location:{hash,replace(x){navigations.push(x);}},setTimeout(fn,delay){const n=++id;timers.set(n,{fn,delay});return n;},clearTimeout(n){timers.delete(n);},addEventListener(n,fn){wh[n]=fn;}};
 vm.runInNewContext(source,{window,document,fetch:fetchImpl,Date,Math,Error,Promise},{filename:"offline.html"});
 async function flush(){await new Promise(r=>setImmediate(r));await new Promise(r=>setImmediate(r));}
 async function fire(){const x=[...timers.entries()][0];assert.ok(x,"retry is scheduled");timers.delete(x[0]);x[1].fn();await flush();return x[1].delay;}
 return {timers,dh,wh,status,retry,navigations,document,nodes,flush,fire};
}
(async()=>{
 const defaults=harness(async()=>{throw Error("offline");});
 assert.ok(defaults.nodes["recovery-restore-command"].textContent.includes('bash "$BACKUP_DIR/restore.sh"'),"new backups use their generated self-bootstrapping helper");
 assert.ok(defaults.nodes["recovery-restore-command"].textContent.includes('select snapshot in "${snapshots[@]}"'),"legacy backups offer a numbered archive chooser");
 assert.ok(defaults.nodes["recovery-restore-command"].textContent.includes('restore local "$snapshot"'),"legacy restore passes the exact selected archive path");
 const custom=harness(async()=>{throw Error("offline");},"/storage/emulated/0/Documents/My Backups");
 assert.ok(custom.nodes["recovery-restore-command"].textContent.startsWith("BACKUP_DIR='/storage/emulated/0/Documents/My Backups'"),"saved absolute folder is shell-quoted into the restore command");
 assert.ok(custom.nodes["recovery-verify-command"].textContent.includes("cd -- '/storage/emulated/0/Documents/My Backups'"),"verification command uses the same saved custom folder");
 assert.ok(custom.nodes["recovery-verify-command"].textContent.includes('sha256sum -c "$archive.sha256"'),"verification checks each selected archive's own checksum");
 assert.ok(custom.nodes["recovery-verify-command"].textContent.includes("[ -f termux_backup.py ] && [ -f restore.sh ]"),"verification checks portable restore helpers");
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
 const hashHealthy=harness(async()=>({ok:true,json:async()=>({ok:true,app:"DevConsole Studio",capabilities:["diagnostics_bundle"]})}),"","#step-4");
 await hashHealthy.flush();
 assert.deepEqual(hashHealthy.navigations,["/#step-4"],"recovery preserves safe workflow hash route");
 const badHash=harness(async()=>({ok:true,json:async()=>({ok:true,app:"DevConsole Studio",capabilities:["diagnostics_bundle"]})}),"","#javascript:alert(1)");
 await badHash.flush();
 assert.deepEqual(badHash.navigations,["/"],"recovery drops unsafe hash route");
 console.log("PASS: bounded exponential retry, manual retry, visibility pause, no overlap, SW retry and hash-preserving recovery redirect");
})().catch(e=>{console.error(e);process.exitCode=1;});
