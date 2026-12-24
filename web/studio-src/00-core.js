(() => {
 const token=document.querySelector('meta[name="devconsole-token"]').content;
 const $=id=>document.getElementById(id);

 const THEME_STORAGE_KEY="devconsole.colorTheme";
 const NAVIGATION_STORAGE_KEY="devconsole.navigationState.v1";
 const TAB_ID_STORAGE_KEY="devconsole.browserTabId.v1";
 function createClientId(){
  try{if(window.crypto&&typeof window.crypto.randomUUID==="function")return window.crypto.randomUUID();}catch(_){}
  return "tab-"+Date.now().toString(36)+"-"+Math.random().toString(36).slice(2)+"-"+Math.random().toString(36).slice(2);
 }
 let browserTabId="";
 try{browserTabId=sessionStorage.getItem(TAB_ID_STORAGE_KEY)||"";}catch(_){}
 if(!browserTabId){browserTabId=createClientId();try{sessionStorage.setItem(TAB_ID_STORAGE_KEY,browserTabId);}catch(_){}}
 const tabInstanceId=createClientId();
 let tabPresenceChannel=null;
 try{if(typeof BroadcastChannel==="function")tabPresenceChannel=new BroadcastChannel("devconsole-studio-tab-presence");}catch(_){}
 let duplicatedTabContext=false;
 if(tabPresenceChannel){
  tabPresenceChannel.addEventListener("message",event=>{
   const message=event.data||{};
   if(message.type==="hello"&&message.tabId===browserTabId&&message.instanceId!==tabInstanceId){
    tabPresenceChannel.postMessage({type:"claim",tabId:browserTabId,instanceId:tabInstanceId,targetInstanceId:message.instanceId});
   }else if(message.type==="claim"&&message.tabId===browserTabId&&message.targetInstanceId===tabInstanceId){
    duplicatedTabContext=true;
   }
  });
  window.addEventListener("pagehide",event=>{
   if(!event.persisted)try{tabPresenceChannel.close();}catch(_){}
  });
 }
 function readThemePreference(){
  try{const saved=localStorage.getItem(THEME_STORAGE_KEY);return ["light","dark","system"].includes(saved)?saved:"system";}
  catch(_){return "system";}
 }
 function applyTheme(preference,persist=true){
  const mode=["light","dark","system"].includes(preference)?preference:"system";
  if(persist){try{localStorage.setItem(THEME_STORAGE_KEY,mode);}catch(_){}}
  const dark=mode==="dark"||(mode==="system"&&window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme=dark?"dark":"light";
  const control=document.getElementById("themeSelect");if(control&&control.value!==mode){control.value=mode;if(control._studioPicker)syncCustomSelect(control);}
 }
 applyTheme(readThemePreference(),false);
 function notify(message,tone="info"){
  const region=$("toastRegion");if(!region)return;
  const node=document.createElement("div");node.className="toast "+tone;
  node.setAttribute("role",tone==="error"?"alert":"status");node.textContent=String(message);
  region.append(node);while(region.children.length>3)region.firstElementChild.remove();
  setTimeout(()=>node.remove(),6500);
 }

 let activeOperationTitle="",activeOperationPurpose="",activeOperationJobId="",lastBuildJobId="";
 let buildWorkflowLocked=false,buildRetryRequested=false;
 function isBuildWorkflowPurpose(purpose){return purpose==="build"||purpose==="validate";}
 function hasStartedBuild(){return buildWorkflowLocked||!!rememberedBuildJob();}
 function applyBuildWorkflowLock(){
  const locked=hasStartedBuild();buildWorkflowLocked=locked;
  const disableWithin=(root,except=[])=>{if(!root)return;root.querySelectorAll("button,input,select,textarea").forEach(control=>{
   if(except.includes(control.id))return;
   if(locked){if(control.dataset.buildLockDisabled===undefined)control.dataset.buildLockDisabled=control.disabled?"1":"0";control.disabled=true;}
   else if(control.dataset.buildLockDisabled!==undefined){control.disabled=control.dataset.buildLockDisabled==="1";delete control.dataset.buildLockDisabled;}
  });};
  ["step1","step2","step3"].forEach(id=>disableWithin($(id)));
  disableWithin($("step4"),["startBuild","cancelBuild","viewResult","copyLiveLog","copyResultLog","shareResultLog"]);
  disableWithin($("step5"),["buildAgain","newWorkflow","viewResult","copyResultLog","shareResultLog","copyDebugPath","copyReleasePath","copyAabPath","downloadAab","installDebug","installRelease","copyDebug","copyRelease"]);
  const tools=$("workspaceTools");if(tools){if(locked){if(tools.dataset.buildLockDisabled===undefined)tools.dataset.buildLockDisabled=tools.disabled?"1":"0";tools.disabled=true;}else if(tools.dataset.buildLockDisabled!==undefined){tools.disabled=tools.dataset.buildLockDisabled==="1";delete tools.dataset.buildLockDisabled;}}
  document.querySelectorAll("[data-back]").forEach(button=>{if(locked){if(button.dataset.buildLockDisabled===undefined)button.dataset.buildLockDisabled=button.disabled?"1":"0";button.disabled=true;}else if(button.dataset.buildLockDisabled!==undefined){button.disabled=button.dataset.buildLockDisabled==="1";delete button.dataset.buildLockDisabled;}button.setAttribute("aria-disabled",String(button.disabled));});
  const newWorkflow=$("newWorkflow");if(newWorkflow){const terminalBuild=locked&&isBuildWorkflowPurpose(lastJobPurpose)&&jobDone&&isTerminalJob(lastBuildStatus);if(locked&&!terminalBuild){if(newWorkflow.dataset.buildLockHidden===undefined)newWorkflow.dataset.buildLockHidden=newWorkflow.classList.contains("hidden")?"1":"0";newWorkflow.disabled=true;newWorkflow.classList.add("hidden");}else{newWorkflow.disabled=false;if(newWorkflow.dataset.buildLockHidden==="1")newWorkflow.classList.add("hidden");else if(newWorkflow.dataset.buildLockHidden==="0")newWorkflow.classList.remove("hidden");delete newWorkflow.dataset.buildLockHidden;}}
  const start=$("startBuild");if(start&&locked&&!buildRetryRequested){start.disabled=true;start.setAttribute("aria-disabled","true");start.title="This build already started. Use Build again to retry.";}
  document.body.dataset.buildLocked=locked?"true":"false";
 }
 let userNavigatedDuringInit=false;
 let lastBuildArtifacts=[],lastBuildRemoteUrl="",workspaceRefreshInProgress=false;
 function mountOperationDock(purpose){
  const dock=$("operationDock");let host=null,before=null;
  if(purpose==="import"){host=$("githubImportPanel");before=$("githubImportFeedback");}
  else if(purpose==="source"){host=$("step3");before=$("syncFeedback");}
  else if(purpose==="branch-fetch"){host=$("step2");before=$("branchFetchDetails");}
  else if(purpose==="jdk-install"){host=$("jdkPanel");before=$("jdkFeedback");}
  else if(purpose==="studio-update"){host=$("studioUpdates");before=$("updateBranchMeta");}
  else if(purpose==="device"){host=$("deviceSetupCard");before=$("deviceSetupFeedback");}
  else if(purpose==="install"||purpose==="copy"){host=$("artifactResultsCard");before=$("installFeedback");}
  else if(purpose==="validate"){host=$("step4");before=host?host.querySelector(".navrow"):null;}
  else if(purpose==="action"){
   const utility=[...document.querySelectorAll(".utility-view")].find(view=>!view.classList.contains("hidden"));
   const signingPanel=$("releaseSigningPanel"),signingForm=$("releaseSigningForm");
   if(utility){host=utility;before=utility.querySelector(".navrow");}
   else if(activeStep===4&&signingPanel&&signingForm&&!signingPanel.classList.contains("hidden")&&signingPanel.open&&!signingForm.classList.contains("hidden")){host=signingForm;before=$("releaseSigningFeedback");}
   else{host=$("step"+activeStep);before=host.querySelector(".navrow");}
  }
  else if(purpose==="backup"){
   const toast=$("toastRegion");
   if(toast&&toast.parentNode)toast.parentNode.insertBefore(dock,toast);
   else document.body.append(dock);
   return;
  }
  if(!host){host=document.querySelector(".step-panel:not(.hidden)")||[...document.querySelectorAll(".utility-view")].find(view=>!view.classList.contains("hidden"))||$("workspace-content");before=host.querySelector(".navrow");}
  if(before&&before.parentNode)before.parentNode.insertBefore(dock,before);else host.append(dock);
 }
 function setBackupDockScreen(visible){
  const dock=$("operationDock");
  if(!dock||dock.dataset.purpose!=="backup"||dock.classList.contains("hidden"))return;
  const expanded=!!visible;
  dock.dataset.expanded=expanded?"true":"false";
  dock.dataset.compact=expanded?"false":"true";
  syncOperationControls("backup",dock.dataset.state,!!$("operationLog").textContent.trim());
 }
 function expandBackupDock(){
  const dock=$("operationDock");if(!dock||dock.dataset.purpose!=="backup")return;
  dock.dataset.expanded="true";dock.dataset.compact="false";
  syncOperationControls("backup",dock.dataset.state,!!$("operationLog").textContent.trim());
 }
 function minimizeBackupDock(){
  const dock=$("operationDock");if(!dock||dock.dataset.purpose!=="backup")return;
  dock.dataset.expanded="false";dock.dataset.compact="true";
  syncOperationControls("backup",dock.dataset.state,!!$("operationLog").textContent.trim());
 }
 function beginOperation(purpose,title,detail){
  activeOperationPurpose=purpose||"action";activeOperationTitle=title||"Working…";activeOperationJobId="";mountOperationDock(activeOperationPurpose);
  const d=$("operationDock");d.classList.remove("hidden");d.dataset.state="queued";d.dataset.purpose=activeOperationPurpose;
  const backupView=document.body.dataset.appView==="tools"&&$("backupView")&&!$("backupView").classList.contains("hidden");
  d.dataset.expanded=activeOperationPurpose==="backup"&&backupView?"true":"false";
  d.dataset.compact=activeOperationPurpose==="backup"&&!backupView?"true":"false";
  d.setAttribute("aria-busy","true");$("operationActivity").dataset.state="queued";
  $("operationTitle").textContent=activeOperationTitle;$("operationStatus").textContent="Starting";$("operationTask").classList.remove("hidden");$("operationTask").textContent=detail||"Starting…";$("operationElapsed").textContent="00:00";
  $("operationEta").textContent=activeOperationPurpose==="backup"?"Estimating…":"—";
  $("operationBubblePercent").textContent="0%";$("operationBubbleFill").style.width="0%";$("operationBubble").style.setProperty("--backup-progress","0%");syncBackupBubbleStatus("queued");
  $("operationBubble").classList.toggle("hidden",activeOperationPurpose!=="backup"||d.dataset.compact!=="true");
  $("operationMinimize").classList.toggle("hidden",activeOperationPurpose!=="backup"||d.dataset.compact==="true");
  $("operationProgress").classList.toggle("hidden",activeOperationPurpose!=="backup");
  $("operationProgressPhase").textContent=activeOperationPurpose==="backup"?"Preparing…":"";
  $("operationProgressPercent").textContent=activeOperationPurpose==="backup"?"0%":"";
  $("operationProgressFill").style.width="0%";$("operationProgressTrack").setAttribute("aria-valuenow","0");$("operationProgressTrack").dataset.indeterminate=activeOperationPurpose==="backup"?"true":"false";
  $("operationLastOutput").textContent="Waiting to start…";$("operationLog").textContent="Starting…";
  $("operationDetails").classList.add("hidden");$("operationDetailsToggle").classList.add("hidden");$("operationDetailsToggle").textContent="View output";$("operationDetailsToggle").setAttribute("aria-expanded","false");$("operationCopyLog").classList.add("hidden");$("operationDismiss").classList.add("hidden");
  const cancelButton=$("operationCancel");if(cancelButton){cancelButton.classList.add("hidden");cancelButton.disabled=false;cancelButton.textContent="Cancel";cancelButton.dataset.requested="false";cancelButton.dataset.jobId="";}
 }
 function buildFailure(message,unknown=false){
  const detail=String(message||"Build status could not be confirmed.");$("progressPanel").classList.remove("hidden");$("progressActivity").dataset.state=unknown?"unknown":"failed";
  $("progressTitle").textContent=unknown?"Build status unavailable":"Build could not start";$("progressStatus").textContent=unknown?"Unknown":"Failed";$("progressStatus").classList.remove("status-danger","status-success","status-warning");$("progressStatus").classList.add(unknown?"status-warning":"status-danger");
  $("currentTask").textContent=unknown?"Final build state could not be confirmed":"Build request failed";$("quietNotice").textContent=detail;$("buildLog").textContent=detail;renderBuildAvailability();$("cancelBuild").disabled=true;$("viewResult").disabled=true;$("viewResult").textContent="View result";
 }
 function hasInlineOperationDiagnostics(purpose){
  return ["branch-fetch","install","copy"].includes(String(purpose||""));
 }
 function shouldHideTerminalOperation(purpose,status){
  const terminal=isTerminalJob(status)||status==="missing";
  return terminal&&(hasInlineOperationDiagnostics(purpose)||(status==="completed"&&!["studio-update","selftest","backup"].includes(purpose)));
 }
 function syncBackupBubbleStatus(status){
  const bubble=$("operationBubble"),percent=$("operationBubblePercent");
  const state=String(status||"queued").toLowerCase();
  const label=state==="completed"?"Backup complete":
   state==="cancelled"?"Backup cancelled":
   ["failed","interrupted"].includes(state)?"Backup failed":
   state==="missing"||state==="unknown"?"Backup status unknown":
   state==="queued"?"Backup queued":"Backup in progress";
  bubble.dataset.state=state;
  bubble.setAttribute("aria-label",label+". "+(percent.textContent||"0%")+". Tap to view backup details.");
  bubble.title=label+" · "+(percent.textContent||"0%")+" · Tap to view details";
  const small=bubble.querySelector(".operation-bubble-copy small");
  if(small)small.textContent=label;
 }
 function syncOperationControls(purpose,status,hasOutput,cancelRequested=false){
  const terminal=isTerminalJob(status)||status==="missing",failed=terminal&&status!=="completed";
  const inlineDiagnostics=hasInlineOperationDiagnostics(purpose);
  const detailsOpen=!$("operationDetails").classList.contains("hidden");
  const canInspectOutput=!!hasOutput&&!inlineDiagnostics;
  $("operationDetailsToggle").classList.toggle("hidden",!canInspectOutput);
  $("operationCopyLog").classList.toggle("hidden",!canInspectOutput||!detailsOpen);
  const canDismiss=failed||(terminal&&(purpose==="selftest"||purpose==="backup"));
  $("operationDismiss").classList.toggle("hidden",!canDismiss||inlineDiagnostics);
  const cancelButton=$("operationCancel");
  if(cancelButton){
   const canCancel=purpose==="backup"&&!!activeOperationJobId&&!terminal;
   const locallyRequested=cancelButton.dataset.jobId===activeOperationJobId&&cancelButton.dataset.requested==="true";
   const stopping=!!cancelRequested||locallyRequested;
   cancelButton.classList.toggle("hidden",!canCancel);
   cancelButton.disabled=!canCancel||stopping;
   cancelButton.textContent=stopping?"Stopping…":"Cancel";
   cancelButton.setAttribute("aria-label",stopping?"Backup or restore cancellation requested":"Cancel backup or restore");
  }
  const compact=purpose==="backup"&&$("operationDock").dataset.compact==="true";
  $("operationBubble").classList.toggle("hidden",!compact);
  $("operationMinimize").classList.toggle("hidden",purpose!=="backup"||compact);
  if(purpose==="backup")syncBackupBubbleStatus(status);
 }
 function visibleOperationLogText(value,purpose=activeOperationPurpose){
  const raw=String(value||"");
  if(purpose!=="backup")return raw;
  return raw.split(/\r?\n/).filter(line=>!/^DEVCONSOLE_PROGRESS\|\d{1,3}\|/.test(line)).join("\n");
 }
 function operationFailure(message,unknown=false,purpose=activeOperationPurpose,jobId=""){
  if(purpose!==activeOperationPurpose||(jobId&&jobId!==activeOperationJobId))return;
  const d=$("operationDock"),status=unknown?"missing":"failed",detail=String(message||"Operation could not be confirmed.");
  d.dataset.state=unknown?"unknown":"failed";d.setAttribute("aria-busy","false");$("operationActivity").dataset.state="failed";
  if(purpose==="backup"){$("operationEta").textContent="Stopped";if(!unknown)setBackupButtonsBusy(false);}
  $("operationStatus").textContent=unknown?"Status unknown":"Failed";$("operationTask").classList.remove("hidden");$("operationTask").textContent=detail;$("operationLastOutput").textContent=detail;$("operationLog").textContent+="\n"+detail;
  if(hasInlineOperationDiagnostics(purpose)){d.classList.add("hidden");syncOperationControls(purpose,status,true);return;}
  d.classList.remove("hidden");syncOperationControls(purpose,status,true);
 }
 function formatOperationEta(seconds){
  if(!Number.isFinite(seconds)||seconds<0)return "Estimating…";
  const value=Math.max(1,Math.ceil(seconds));
  if(value<60)return value+" sec";
  const minutes=Math.floor(value/60),remaining=value%60;
  if(minutes<60)return minutes+" min "+(remaining?remaining+" sec":"");
  const hours=Math.floor(minutes/60),mins=minutes%60;
  return hours+" hr "+(mins?mins+" min":"");
 }
 function updateOperation(job,purpose){
  if(!job||purpose==="build"||purpose!==activeOperationPurpose)return;
  if(job.id&&job.id!==activeOperationJobId)return;
  const d=$("operationDock"),status=String(job.status||"running").toLowerCase(),terminal=isTerminalJob(status)||status==="missing";
  if(["failed","cancelled","interrupted"].includes(d.dataset.state)&&!terminal)return;
  const output=String(job.output||job.tail||""),lines=output.split(/\r?\n/).filter(Boolean);
  const isBackup=purpose==="backup";
  const visibleOutput=visibleOperationLogText(output,purpose);
  const visibleLines=visibleOutput.split(/\r?\n/).filter(Boolean);
  const hasOutput=visibleOutput.trim().length>0,last=visibleLines.length?visibleLines[visibleLines.length-1]:"";
  let progressRecord=null;
  if(isBackup){
   for(let i=lines.length-1;i>=0;i--){
    const match=lines[i].match(/^DEVCONSOLE_PROGRESS\|(\d{1,3})\|(.+)$/);
    if(match){progressRecord={percent:Math.max(0,Math.min(100,Number(match[1]))),phase:match[2]};break;}
   }
  }
  const dismissed=isBackup&&terminal&&isBackupOperationDismissed(job.id||"");
  d.classList.toggle("hidden",shouldHideTerminalOperation(purpose,status)||dismissed);
  d.dataset.state=status==="missing"?"unknown":status;d.dataset.purpose=purpose;
  d.setAttribute("aria-busy",terminal?"false":"true");
  $("operationActivity").dataset.state=status==="missing"?"failed":status;
  $("operationTitle").textContent=purpose==="validate"?activeOperationTitle:(job.label||activeOperationTitle);
  $("operationStatus").textContent=status==="missing"?"Unknown":friendlyStatus(status);
  syncOperationControls(purpose,status,hasOutput,!!job.cancel_requested);
  let phase=String(job.current_task||"").trim();
  if(purpose==="import"){if(/receiving objects|resolving deltas|remote:|cloning into/i.test(last))phase=last;else if(/detecting|gradle|android project/i.test(last))phase="Detecting the Android Gradle project…";else if(/profile|reus|creat|selected it in studio/i.test(last))phase="Creating or reusing the DevConsole project profile…";else phase=last||"Importing repository and preparing the project profile…";}
  else if(purpose==="studio-update"){phase=/checking/i.test(last)?"Verifying the selected GitHub commit…":/downloading/i.test(last)?"Downloading the DevConsole source archive…":/validat/i.test(last)?"Validating the update…":/installing/i.test(last)?"Installing the CLI and dashboard files…":last||"Applying the selected DevConsole update…";}
  else if(purpose==="jdk-install"){
   phase=/refreshing|package indexes|reading package lists/i.test(last)?"Refreshing Termux package indexes…":
    /finding|available|openjdk versions/i.test(last)?"Checking available OpenJDK packages…":
    /installing|unpacking|setting up/i.test(last)?"Installing compatible OpenJDK packages…":
    /verifying|health check|javac|compile-and-run/i.test(last)?"Verifying Java and compiler health…":last||"Installing the project-compatible JDK…";
  }else if(isBackup){
   if(progressRecord)phase=progressRecord.phase;
   else if(!phase||["Queued","Completed","Failed"].includes(phase))phase=last||"Preparing backup or restore…";
  }else if(!phase||["Queued","Completed","Failed"].includes(phase))phase=last||"Working in Termux…";
  if(status==="queued"&&!progressRecord)phase=String(job.current_task||"Waiting in the operation queue…");
  if(status==="completed"&&!progressRecord)phase=purpose==="studio-update"?"Update installed. Studio is restarting…":isBackup?"Operation completed successfully":"";
  if(status==="failed")phase=purpose==="validate"?"Checks failed. Open View output for details.":"Operation failed. Open Live output for details.";
  $("operationTask").textContent=phase;
  $("operationTask").classList.toggle("hidden",status==="completed"&&purpose!=="studio-update"&&!isBackup);
  $("operationElapsed").textContent=formatTime(job.elapsed_seconds);
  $("operationLastOutput").textContent=last||"The operation is running. Waiting for output…";
  $("operationLog").textContent=visibleOutput||"No additional log messages yet.";
  if(!$("operationDetails").classList.contains("hidden"))$("operationLog").scrollTop=$("operationLog").scrollHeight;
  if(isBackup){
   $("operationProgress").classList.remove("hidden");
   if(progressRecord){
    const percent=progressRecord.percent;
    const indeterminate=/encrypting|uploading|downloading|package inventory|toolchain verification|checking|decrypting|reading|preparing/i.test(progressRecord.phase);
    $("operationProgressPhase").textContent=progressRecord.phase;
    $("operationProgressPercent").textContent=percent+"%";
    $("operationProgressFill").style.width=percent+"%";
    $("operationBubblePercent").textContent=percent+"%";
    $("operationBubble").style.setProperty("--backup-progress",percent+"%");
    $("operationBubbleFill").style.width=percent+"%";
    $("operationProgressTrack").setAttribute("aria-valuenow",String(percent));
    $("operationProgressTrack").dataset.indeterminate=indeterminate?"true":"false";
    const elapsed=Math.max(0,Number(job.elapsed_seconds)||0);
    $("operationEta").textContent=status==="completed"||percent>=100?"Complete":
     status==="failed"||status==="cancelled"||status==="interrupted"||status==="missing"?"—":
     indeterminate?"Estimating…":
     percent>=3&&elapsed>=4?formatOperationEta(elapsed*(100-percent)/percent):"Estimating…";
   }else{
    $("operationProgressPhase").textContent=phase||"Waiting for progress updates…";
    $("operationProgressTrack").dataset.indeterminate=terminal?"false":"true";
    $("operationEta").textContent=terminal?(status==="completed"?"Complete":"—"):"Estimating…";
   }
   syncBackupBubbleStatus(status);
   setBackupButtonsBusy(!terminal);
  }else{
   $("operationProgress").classList.add("hidden");
   $("operationEta").textContent="—";
  }
 }
 function toggleOperationDetails(){const el=$("operationDetails"),open=el.classList.contains("hidden");el.classList.toggle("hidden",!open);$("operationDetailsToggle").textContent=open?"Hide output":"View output";$("operationDetailsToggle").setAttribute("aria-expanded",open?"true":"false");syncOperationControls(activeOperationPurpose,$("operationDock").dataset.state,!!$("operationLog").textContent.trim());}
 function dismissOperation(){const d=$("operationDock");if(d.getAttribute("aria-busy")!=="true"){if(activeOperationPurpose==="backup")rememberBackupOperationDismissal(activeOperationJobId);d.classList.add("hidden");$("operationDetails").classList.add("hidden");$("operationDetailsToggle").setAttribute("aria-expanded","false");}}
 async function copyOperationLogs(){let content=$("operationLog").textContent||"";if(activeOperationJobId){try{content=await api("/api/jobs/"+activeOperationJobId+"/log",{raw:true});}catch(error){if(!content.trim())throw error;}}content=visibleOperationLogText(content,activeOperationPurpose);if(!content.trim())throw new Error("No operation logs are available yet.");await copyText(content);notify("Operation logs copied.","success");}
 function openDiagnosticsDialog(preview){
  return new Promise(resolve=>{
   const dialog=$("diagnosticsDialog");
   if(!dialog){resolve(null);return;}
   const summary=$("diagnosticsSummary");
   if(summary){
    const count=Number(preview.job_count||0);
    summary.textContent="Includes up to "+count+" recent job"+(count===1?"":"s")+". Sensitive values and paths are redacted automatically.";
   }
   const logs=$("diagIncludeLogs"),history=$("diagIncludeHistory"),repo=$("diagIncludeRepo");
   if(logs)logs.checked=true;
   if(history)history.checked=true;
   if(repo)repo.checked=true;
   const onClose=()=>{
    if(dialog.returnValue==="download"){
     resolve({
      logs:logs?logs.checked:true,
      history:history?history.checked:true,
      repo:repo?repo.checked:true
     });
    }else resolve(null);
   };
   dialog.addEventListener("close",onClose,{once:true});
   if(dialog.open)dialog.close("cancel");
   dialog.showModal();
  });
 }
 async function downloadDiagnostics(triggerButton=$("downloadDiagnostics")){
  const button=triggerButton;if(button)button.disabled=true;
  try{
   await flushClientDiagnostics();
   const headers={"X-DevConsole-Token":token};
   const previewResponse=await fetch("/api/diagnostics?preview=1",{headers,cache:"no-store"});
   if(!previewResponse.ok){const message=await previewResponse.text().catch(()=>"");throw new Error(message||("HTTP "+previewResponse.status));}
   const preview=await previewResponse.json();
   const choice=await openDiagnosticsDialog(preview);
   if(!choice)return;
   const query="?logs="+(choice.logs?"1":"0")+"&history="+(choice.history?"1":"0")+"&repo="+(choice.repo?"1":"0");
   const response=await fetch("/api/diagnostics"+query,{headers,cache:"no-store"});
   if(!response.ok){const message=await response.text().catch(()=>"");throw new Error(message||("HTTP "+response.status));}
   const blob=await response.blob(),url=URL.createObjectURL(blob),link=document.createElement("a");
   link.href=url;link.download="devconsole-diagnostics-redacted-"+new Date().toISOString().replace(/[:.]/g,"-")+".zip";
   document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),10000);
   notify("Diagnostics downloaded. Review the file before sharing.","success");
  }finally{if(button)button.disabled=false;}
 }
 let confirmQueue=Promise.resolve();
 function confirmAction(message,title="Confirm action",confirmLabel="Continue"){
  const next=confirmQueue.then(()=>new Promise(resolve=>{
   const dialog=$("confirmDialog");
   if(!dialog){resolve(false);return;}
   $("confirmTitle").textContent=title;$("confirmMessage").textContent=message;$("confirmAccept").textContent=confirmLabel;
   dialog.addEventListener("close",()=>resolve(dialog.returnValue==="confirm"),{once:true});
   if(dialog.open)dialog.close("cancel");
   dialog.showModal();
  }));
  confirmQueue=next.catch(()=>{});
  return next;
 }
 const labels={offline:"Local Offline",online:"Local Online",github:"GitHub Actions"};
 const executionLabels={offline:"On this phone · Offline",online:"On this phone · Online",github:"GitHub Actions"};
 let profile=null,branches=[],selectedBranch="",activeStep=1,synced=false,executionMode="online",editingReleaseKey=false,validationOptionProfileSlug="",buildPreferenceProfileSlug="",releaseBranchOverrideScope="",lastBuildTask="build";
 let branchFetchInProgress=false,branchFetchRequired=false,branchFetchMessage="",branchFetchCompletedAt=0,sourceSyncInProgress=false,forceFreshSync=false;
 let updateCommit="",checkedUpdateBranch="",installedUpdateBranch="",sourceBranches=[],selectedSourceBranch="",activeJob=null,lastJobId="",lastLog="",lastJobPurpose="",jobDone=false,lastBuildStatus="",lastInstallAction="",lastCopyAction="",workflowsLoaded=false,deviceReadiness=null;
 // Jobs can overlap while the server queues shared Termux operations.
 const pollingJobs=new Map();
 let githubRepositories=[],githubImportLoading=false;
 let jdkInspection=null,jdkLastLoadedSlug="",jdkLoading=false,jdkInstalling=false,jdkRepairing=false,jdkManagerMissing=false,buildSubmitting=false;
 const PROJECT_STORAGE_KEY="devconsole.selectedProjectSlug";
 const LAST_RUN_PROJECT_STORAGE_KEY="devconsole.lastRunProjectSlug.v1";
 const BUILD_JOB_STORAGE_KEY="devconsole.lastBuildJobId";
 const LAST_RESULT_SCREEN_STORAGE_KEY="devconsole.lastBuildResultScreen.v1";
 const BRANCH_WORKFLOW_STORAGE_KEY="devconsole.branchWorkflowState.v1";
 let selectedProfileSlug="",projectSelectionPromise=null,projectSelectionSlug="",branchWorkflowStateLoadedForSlug="";
 let connectionLost=false,pendingBuildScreenRestore=false,diagnosticsFlushInProgress=false;
 const CLIENT_DIAGNOSTICS_PREFIX="devconsole.clientDiagnostics.v1.";
 try{selectedProfileSlug=sessionStorage.getItem(PROJECT_STORAGE_KEY)||"";}catch(_){}
 if(!selectedProfileSlug)selectedProfileSlug=rememberedLastRunProject();
 function rememberedLastRunProject(){
  try{return localStorage.getItem(LAST_RUN_PROJECT_STORAGE_KEY)||"";}catch(_){return "";}
 }
 function rememberLastRunProject(slug=selectedProfileSlug){
  if(!slug)return;
  try{localStorage.setItem(LAST_RUN_PROJECT_STORAGE_KEY,slug);}catch(_){}
 }
 function forgetLastRunProject(slug=""){
  try{
   const saved=localStorage.getItem(LAST_RUN_PROJECT_STORAGE_KEY)||"";
   if(!slug||saved===slug)localStorage.removeItem(LAST_RUN_PROJECT_STORAGE_KEY);
  }catch(_){}
 }
 function clientDiagnosticsStorageKey(){return CLIENT_DIAGNOSTICS_PREFIX+browserTabId;}
 function readClientDiagnostics(){try{const value=JSON.parse(localStorage.getItem(clientDiagnosticsStorageKey())||"[]");return Array.isArray(value)?value.slice(-60):[];}catch(_){return [];}}
 function hasUnresolvedClientDisconnect(){
  const events=readClientDiagnostics();let disconnect=-1,reconnect=-1;
  events.forEach((event,index)=>{if(event&&["api-connection-lost","browser-offline"].includes(event.event))disconnect=index;else if(event&&event.event==="api-reconnected")reconnect=index;});
  return disconnect>reconnect;
 }
 function recordClientDiagnostic(event,detail=""){
  const entry={id:createClientId(),at:new Date().toISOString(),event:String(event||"event").slice(0,48),detail:String(detail||"").slice(0,320),online:navigator.onLine!==false,visibility:document.visibilityState||"",view:document.body&&document.body.dataset.appView||"workflow",step:Number.isInteger(activeStep)?activeStep:null,profile:selectedProfileSlug||"",job_id:rememberedBuildJob()||""};
  try{const events=readClientDiagnostics();events.push(entry);localStorage.setItem(clientDiagnosticsStorageKey(),JSON.stringify(events.slice(-60)));}catch(_){}
  return entry;
 }
 async function flushClientDiagnostics(){
  if(diagnosticsFlushInProgress||navigator.onLine===false)return;
  const pending=readClientDiagnostics();if(!pending.length)return;
  diagnosticsFlushInProgress=true;
  const batch=pending.slice(0,25),sentIds=new Set(batch.map(item=>item.id));
  try{
   const response=await fetch("/api/client-diagnostics",{method:"POST",headers:{"X-DevConsole-Token":token,"Content-Type":"application/json"},body:JSON.stringify({client_id:browserTabId,events:batch}),cache:"no-store",keepalive:true});
   if(!response.ok)return;
   const remaining=readClientDiagnostics().filter(item=>!sentIds.has(item.id));
   try{if(remaining.length)localStorage.setItem(clientDiagnosticsStorageKey(),JSON.stringify(remaining));else localStorage.removeItem(clientDiagnosticsStorageKey());}catch(_){}
  }catch(_){}
  finally{diagnosticsFlushInProgress=false;}
 }
 connectionLost=hasUnresolvedClientDisconnect();
 pendingBuildScreenRestore=connectionLost&&!!rememberedBuildJob();
 function lastResultScreenStorageKey(){return LAST_RESULT_SCREEN_STORAGE_KEY+"."+browserTabId;}
 function rememberResultsScreenPreference(){
  try{
   if(isBuildWorkflowPurpose(lastJobPurpose)&&jobDone&&lastBuildJobId){
    localStorage.setItem(lastResultScreenStorageKey(),JSON.stringify({
     version:1,project:selectedProfileSlug||"",job:lastBuildJobId
    }));
   }
  }catch(_){}
 }
 function shouldRestoreResultsScreen(){
  try{
   const saved=JSON.parse(localStorage.getItem(lastResultScreenStorageKey())||"null");
   return !!saved&&saved.version===1&&saved.project===(selectedProfileSlug||"")&&
    typeof saved.job==="string"&&!!lastBuildJobId&&saved.job===lastBuildJobId&&
    isBuildWorkflowPurpose(lastJobPurpose)&&jobDone&&isTerminalJob(lastBuildStatus);
  }catch(_){return false;}
 }
 function clearResultsScreenPreference(){
  try{localStorage.removeItem(lastResultScreenStorageKey());}catch(_){}
 }
 function persistTabNavigation(state){
  try{sessionStorage.setItem(NAVIGATION_STORAGE_KEY,JSON.stringify({version:1,...state}));}catch(_){}
 }
 function rememberedTabNavigation(){
  try{
   const state=JSON.parse(sessionStorage.getItem(NAVIGATION_STORAGE_KEY)||"null");
   if(!state||state.version!==1)return {view:"workflow",step:1};
   if(state.view==="tools"&&["utilityHome","guideView","deviceChecksView","historyView","advancedView","backupView"].includes(state.utilityView)){
    return {view:"tools",utilityView:state.utilityView,step:Number.isInteger(state.step)&&state.step>=1&&state.step<=5?state.step:1};
   }
   if(state.view==="workflow"&&Number.isInteger(state.step)&&state.step>=1&&state.step<=5)return {view:"workflow",step:state.step};
  }catch(_){}
  return {view:"workflow",step:1};
 }
 async function ensureUniqueBrowserTabContext(){
  if(tabPresenceChannel){
   try{tabPresenceChannel.postMessage({type:"hello",tabId:browserTabId,instanceId:tabInstanceId});}catch(_){}
   await new Promise(resolve=>setTimeout(resolve,180));
  }
  if(!duplicatedTabContext)return false;
  browserTabId=createClientId();
  try{
   sessionStorage.setItem(TAB_ID_STORAGE_KEY,browserTabId);
   for(let i=sessionStorage.length-1;i>=0;i--){
    const key=sessionStorage.key(i)||"";
    if(key===PROJECT_STORAGE_KEY||key===NAVIGATION_STORAGE_KEY||key.startsWith(BUILD_JOB_STORAGE_KEY+"."))sessionStorage.removeItem(key);
   }
  }catch(_){}
  selectedProfileSlug=rememberedLastRunProject();
  activeStep=1;
  activeJob=null;lastJobId="";lastLog="";lastJobPurpose="";jobDone=false;lastBuildStatus="";
  lastBuildArtifacts=[];lastBuildRemoteUrl="";lastBuildJobId="";
  connectionLost=false;pendingBuildScreenRestore=false;
  return true;
 }
 function branchWorkflowStorageKey(slug){return BRANCH_WORKFLOW_STORAGE_KEY+"."+(slug||"");}
 function saveBranchWorkflowState(){
  if(!selectedProfileSlug)return;
  try{sessionStorage.setItem(branchWorkflowStorageKey(selectedProfileSlug),JSON.stringify({
   branch:selectedBranch||"",manual:!!branchSelectionManual,fetchedAt:branchFetchCompletedAt||0,freshSyncRequired:!!forceFreshSync
  }));}catch(_){}
 }
 function setSelectedProject(slug){
  const next=slug||"",changed=next!==selectedProfileSlug;
  selectedProfileSlug=next;
  try{
   if(selectedProfileSlug)sessionStorage.setItem(PROJECT_STORAGE_KEY,selectedProfileSlug);else sessionStorage.removeItem(PROJECT_STORAGE_KEY);
   if(changed||branchWorkflowStateLoadedForSlug!==selectedProfileSlug){
    const saved=selectedProfileSlug?JSON.parse(sessionStorage.getItem(branchWorkflowStorageKey(selectedProfileSlug))||"null"):null;
    branchWorkflowStateLoadedForSlug=selectedProfileSlug;
    selectedBranch=saved&&typeof saved.branch==="string"?saved.branch:"";
    branchFetchCompletedAt=saved&&Number.isFinite(saved.fetchedAt)?saved.fetchedAt:0;
    branchFetchRequired=!branchFetchCompletedAt;
    forceFreshSync=!!(saved&&saved.freshSyncRequired);
    branchSelectionManual=!!(saved&&saved.manual&&selectedBranch);
    synced=false;
   }
  }catch(_){branchFetchCompletedAt=0;branchFetchRequired=true;}
 }
 function buildJobStorageKey(){return BUILD_JOB_STORAGE_KEY+"."+selectedProfileSlug;}
 function rememberBuildJob(jobId){try{sessionStorage.setItem(buildJobStorageKey(),jobId);}catch(_){}buildWorkflowLocked=true;applyBuildWorkflowLock();}
 function rememberedBuildJob(){try{return sessionStorage.getItem(buildJobStorageKey())||"";}catch(_){return "";}}
 function forgetBuildJob(){try{sessionStorage.removeItem(buildJobStorageKey());}catch(_){}buildWorkflowLocked=false;buildRetryRequested=false;applyBuildWorkflowLock();}
 function isTerminalJob(status){return ["completed","failed","cancelled","interrupted"].includes(status);}
 function safeGitHubRunUrl(value){
  const candidate=String(value||"").trim();
  return /^https:\/\/github\.com\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+\/actions\/runs\/[0-9]+\/?$/.test(candidate)?candidate:"";
 }
 async function api(path,options={}){
  const headers={"X-DevConsole-Token":token,...(options.headers||{})};
  if(options.body && !(options.body instanceof Blob)) headers["Content-Type"]="application/json";
  const scopedPath=path.startsWith("/api/")&&selectedProfileSlug
   ?path+(path.includes("?")?"&":"?")+"profile="+encodeURIComponent(selectedProfileSlug)
   :path;
  const method=String(options.method||"GET").toUpperCase();
  const canRetry=method==="GET"&&!options.signal;
  let response;
  try{
   try{response=await fetch(scopedPath,{...options,headers,cache:"no-store"});}
   catch(firstError){
    if(!canRetry)throw firstError;
    await new Promise(resolve=>setTimeout(resolve,350));
    response=await fetch(scopedPath,{...options,headers,cache:"no-store"});
   }
  }
  catch(error){
   if(!connectionLost){connectionLost=true;pendingBuildScreenRestore=!!rememberedBuildJob();recordClientDiagnostic("api-connection-lost",(error&&error.name?error.name+": ":"")+((error&&error.message)||"Dashboard request failed"));}
   throw error;
  }
  if(connectionLost){
   connectionLost=false;
   recordClientDiagnostic("api-reconnected","A local DevConsole API request succeeded again.");
   flushClientDiagnostics();
  }
  const payload=options.raw?await response.text():await response.json().catch(()=>({error:"Invalid server response"}));
  if(!response.ok){
   const error=new Error((payload&&payload.error)||("HTTP "+response.status));
   error.status=response.status;error.code=payload&&payload.code||"";
   error.canQueue=!!(payload&&payload.can_queue);
   error.blocker=payload&&payload.blocker||null;
   recordClientDiagnostic("api-request-failed",(options.method||"GET")+" "+path.split("?")[0]+" · HTTP "+response.status+" · "+error.name);
   throw error;
  }
  return payload;
 }
