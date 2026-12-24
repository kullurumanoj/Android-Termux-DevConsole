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
 function scrollWorkspaceToTop(){
  const reduceMotion=window.matchMedia&&window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  window.scrollTo({top:0,behavior:reduceMotion?"auto":"smooth"});
 }
 function playEntrance(node,className){
  if(!node)return;
  node.classList.remove(className);
  if(window.matchMedia&&window.matchMedia("(prefers-reduced-motion: reduce)").matches)return;
  void node.offsetWidth;
  node.classList.add(className);
  const finish=event=>{
   if(event.target!==node)return;
   node.classList.remove(className);
   node.removeEventListener("animationend",finish);
   node.removeEventListener("animationcancel",finish);
  };
  node.addEventListener("animationend",finish);
  node.addEventListener("animationcancel",finish);
 }
 function setAppView(view){
   const tools=view==="tools";
   document.body.dataset.appView=tools?"tools":"workflow";
   const subtitle=$("appContextSubtitle");
   if(subtitle)subtitle.textContent=tools?"Settings, backups & history":"Build Android apps";
   const button=$("workspaceTools");
   if(button){
    const label=tools?"Back to build workflow":"Open workspace tools";
    button.setAttribute("aria-label",label);button.title=label;
    const symbol=button.querySelector("use");if(symbol)symbol.setAttribute("href",tools?"#i-arrow-left":"#i-sliders");
   }
  }
  let handlingPopstate=false;
  function pushNavHistory(state){
   if(handlingPopstate||!window.history||typeof window.history.pushState!=="function")return;
   const hash=state.view==="tools"?"#tools/"+(state.utilityView||"utilityHome"):"#step-"+state.step;
   if(window.location.hash===hash)return;
   try{window.history.pushState(state,"",hash);}catch(_){}
  }
  function showStep(n,focusHeading=true,persistNavigation=true){
   if(hasStartedBuild()&&n<4){recordClientDiagnostic("navigation-blocked","Attempted to leave a workflow after build submission.");n=isBuildWorkflowPurpose(lastJobPurpose)&&jobDone?5:4;}
   closeAllCustomSelects(false);
   setAppView("workflow");
   setBackupDockScreen(false);
   activeStep=n;
   if(persistNavigation){persistTabNavigation({view:"workflow",step:n});pushNavHistory({view:"workflow",step:n});}
   if(n===5)rememberResultsScreenPreference();
   recordClientDiagnostic("navigation","workflow-step-"+n);
   if(n===4&&executionMode!=="github")loadJdkSettings().catch(error=>{const feedback=$("jdkFeedback");if(feedback)feedback.textContent=error.message;});
   const studioVisible=n===1;
   $("studioUpdates").classList.toggle("hidden",!studioVisible);
   $("studioUpdates").setAttribute("aria-hidden",studioVisible?"false":"true");
   closeSourceBranchMenu(false);
   $("workspace-content").classList.remove("hidden");
   $("workspace-content").setAttribute("aria-hidden","false");
   $("utilities-content").classList.add("hidden");
   $("utilities-content").setAttribute("aria-hidden","true");
   $("stepper").classList.remove("hidden");
   $("stepper").setAttribute("aria-hidden","false");
   document.querySelectorAll(".utility-view").forEach(view=>{
    view.classList.add("hidden");view.setAttribute("aria-hidden","true");
   });
   for(let i=1;i<=5;i++){
    const visible=i===n,step=$("step"+i);
    step.classList.toggle("hidden",!visible);step.setAttribute("aria-hidden",visible?"false":"true");
   }
   playEntrance($("workspace-content"),"surface-enter");
   playEntrance($("step"+n),"step-enter");
   const workflowPosition=n;
   $("stepper").style.setProperty("--step-progress",((n-1)/4*100)+"%");
   $("stepper").setAttribute("aria-label","Build workflow, step "+n+" of 5: "+(["","Project","Branch","Prepare","Build","Result"][n]||"Current step"));
   document.querySelectorAll(".stepmark").forEach(node=>{
    const k=Number(node.dataset.step);node.classList.toggle("active",k===workflowPosition);node.classList.toggle("done",k<workflowPosition);
    if(k===workflowPosition)node.setAttribute("aria-current","step");else node.removeAttribute("aria-current");
   });
   scrollWorkspaceToTop();
   if(n===1)renderProject();if(n===2){loadBranches(false).then(()=>autoFetchBranchesIfStale()).catch(()=>{});}if(n===4){renderMode();renderExecution();}if(n===5)renderResult();
   const heading=document.querySelector("#step"+n+" .heading");
   if(heading&&focusHeading){heading.setAttribute("tabindex","-1");heading.focus({preventScroll:true});}
  }
  function showToolsView(viewId="utilityHome",persistNavigation=true){
   // Workspace tools remain accessible during builds.
   closeAllCustomSelects(false);
   setAppView("tools");
   recordClientDiagnostic("navigation","workspace-tools-"+viewId);
   const allowedViews=new Set(["utilityHome","guideView","deviceChecksView","historyView","advancedView","backupView"]);
   const target=allowedViews.has(viewId)?viewId:"utilityHome";
   if(persistNavigation){persistTabNavigation({view:"tools",utilityView:target,step:activeStep});pushNavHistory({view:"tools",utilityView:target,step:activeStep});}
   $("studioUpdates").classList.add("hidden");$("studioUpdates").setAttribute("aria-hidden","true");
   closeSourceBranchMenu(false);
   $("workspace-content").classList.add("hidden");$("workspace-content").setAttribute("aria-hidden","true");
   $("utilities-content").classList.remove("hidden");$("utilities-content").setAttribute("aria-hidden","false");
   $("stepper").classList.add("hidden");$("stepper").setAttribute("aria-hidden","true");
   document.querySelectorAll(".step-panel").forEach(step=>step.setAttribute("aria-hidden","true"));
   document.querySelectorAll(".utility-view").forEach(view=>{
    const visible=view.id===target;view.classList.toggle("hidden",!visible);view.setAttribute("aria-hidden",visible?"false":"true");
   });
   setBackupDockScreen(target==="backupView");
   playEntrance($("utilities-content"),"surface-enter");
   playEntrance($(target),"step-enter");
   scrollWorkspaceToTop();
   const heading=document.querySelector("#"+target+" .heading");
   if(heading){heading.setAttribute("tabindex","-1");heading.focus({preventScroll:true});}
   if(target==="deviceChecksView")refreshDeviceReadiness().catch(error=>{$("deviceSetupFeedback").textContent=error.message;});
   if(target==="historyView")loadHistory();
   if(target==="advancedView")loadConcurrencySettings();
   if(target==="backupView")loadBackupSnapshots(true);
  }
  function openWorkspaceTools(){showToolsView("utilityHome");}
  function friendlyStatus(value){const key=String(value||"").toLowerCase();return ({queued:"Queued",running:"Running",completed:"Completed",failed:"Failed",cancelled:"Cancelled",interrupted:"Interrupted",unknown:"Unknown",prepared:"Ready"})[key]||"Status unavailable";}
  function shortRevision(value){const raw=String(value||"").trim();return raw?raw.slice(0,8):"—";}
  async function copyText(value){const content=String(value||"");if(!content)throw new Error("There is no path to copy.");if(navigator.clipboard&&navigator.clipboard.writeText){try{await navigator.clipboard.writeText(content);return;}catch(_){}}const field=document.createElement("textarea");field.value=content;field.setAttribute("readonly","");field.style.position="fixed";field.style.opacity="0";field.style.pointerEvents="none";document.body.append(field);field.select();const copied=document.execCommand&&document.execCommand("copy");field.remove();if(!copied)throw new Error("Clipboard unavailable. Select the text under File path to copy it.");}
  function formatTime(seconds){
  const s=Math.max(0,Number(seconds)||0),m=Math.floor(s/60),r=s%60,h=Math.floor(m/60);
  return h?String(h).padStart(2,"0")+":"+String(m%60).padStart(2,"0")+":"+String(r).padStart(2,"0"):String(m).padStart(2,"0")+":"+String(r).padStart(2,"0");
 }
function formatBytes(bytes){
   const value=Math.max(0,Number(bytes)||0);if(value<1024)return value+" B";
   const units=["KB","MB","GB"];let size=value/1024,index=0;
   while(size>=1024&&index<units.length-1){size/=1024;index++;}
   return size.toFixed(size>=10?1:2)+" "+units[index];
  }
  async function downloadHistoryArtifact(jobId,index,filename,button){
   const original=button.textContent;button.disabled=true;button.textContent="Preparing…";
   try{
    const response=await fetch("/api/history/"+encodeURIComponent(jobId)+"/artifacts/"+index,{
     headers:{"X-DevConsole-Token":token},cache:"no-store"
    });
    if(!response.ok){const payload=await response.json().catch(()=>({error:"Artifact download failed."}));throw new Error(payload.error||"Artifact download failed.");}
    const blob=await response.blob(),url=URL.createObjectURL(blob),anchor=document.createElement("a");
    anchor.href=url;anchor.download=String(filename||"devconsole-artifact.apk").replace(/[^A-Za-z0-9._-]/g,"_");
    document.body.append(anchor);anchor.click();anchor.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
    notify("Download requested for "+anchor.download+". Check Android Downloads.","success");
   }catch(error){notify(error.message,"error");}
   finally{button.disabled=false;button.textContent=original;}
  }
  function safeGitHubRunUrl(value){
   try{
    const url=new URL(String(value));
    return url.protocol==="https:"&&url.hostname==="github.com"&&!url.username&&!url.password&&!url.search&&!url.hash&&/^\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+\/actions\/runs\/[0-9]+$/.test(url.pathname)?url.href:"";
   }catch(_){return "";}
  }
   function friendlyValidationLabel(value){
    const key=String(value||"not_verified").toLowerCase();
    return ({fully_validated:"Verified",signature_valid:"Signed",structurally_valid:"Verified",not_verified:"Unverified"})[key]||key.replaceAll("_"," ");
   }
   async function openRunningBuild(job){
    if(!job||!job.id)return;
    const slug=typeof job.profile_slug==="string"&&job.profile_slug?job.profile_slug:selectedProfileSlug;
    if(slug&&slug!==selectedProfileSlug){
     setSelectedProject(slug);
     try{await refreshState(slug);}catch(_){}
    }
    rememberBuildJob(job.id);
    userNavigatedDuringInit=true;
    const restored=await restoreBuildProgress();
    if(!restored){notify("This build is no longer available.","warning");return;}
    showStep(4,true);
   }
   async function loadHistory(){
   const list=$("historyList");if(!list)return;
   list.replaceChildren();
   const loading=document.createElement("div");loading.className="history-empty";loading.textContent="Loading build history…";list.append(loading);
   try{
    const data=await api("/api/history"),jobs=data.jobs||[];list.replaceChildren();
    if(!jobs.length){const empty=document.createElement("div");empty.className="history-empty";empty.textContent="No builds yet.";list.append(empty);return;}
    jobs.forEach(job=>{
     const item=document.createElement("article");item.className="history-item";
     const top=document.createElement("div");top.className="history-top";
     const name=document.createElement("div");name.className="history-name";name.textContent=job.label||job.task||"Build";
     const status=document.createElement("span");status.className="history-status "+(job.status||"");status.textContent=friendlyStatus(job.status);top.append(name,status);
     const meta=document.createElement("div");meta.className="history-meta";
     const date=job.started_at?new Date(job.started_at).toLocaleString():"";
     const mode={offline:"Offline",online:"Online",github:"GitHub Actions"}[job.mode]||"";
     meta.textContent=[job.profile_name||"Project",job.branch||"",mode,date,formatTime(job.elapsed_seconds||0)].filter(Boolean).join(" · ");
     item.append(top,meta);
     const isActiveBuild=job.status==="queued"||job.status==="running";
     const runUrl=safeGitHubRunUrl(job.remote_run_url);
     if(isActiveBuild||runUrl){
      const runActions=document.createElement("div");runActions.className="history-controls";
      if(isActiveBuild){
       const openBuild=document.createElement("button");openBuild.type="button";openBuild.className="btn green small";openBuild.textContent="Open build";
       openBuild.setAttribute("aria-label","Open running build screen");
       openBuild.addEventListener("click",()=>openRunningBuild(job).catch(error=>notify("Could not open running build: "+error.message,"error")));
       runActions.append(openBuild);
      }
      if(runUrl){
       const openRun=document.createElement("a");openRun.className="btn secondary small";openRun.href=runUrl;openRun.target="_blank";openRun.rel="noopener noreferrer";openRun.textContent="Open on GitHub";
       openRun.setAttribute("aria-label","Open GitHub Actions run in a new tab");runActions.append(openRun);
      }
      item.append(runActions);
     }
     if(job.commit){
      const technical=document.createElement("div");technical.className="history-meta history-technical-meta";
      technical.textContent="Commit "+shortRevision(job.commit);item.append(technical);
     }
     const artifacts=Array.isArray(job.artifacts)?job.artifacts:[];
     if(artifacts.length){
      const artifactList=document.createElement("ul");artifactList.className="history-artifacts";
      artifacts.forEach((artifact,index)=>{
       const row=document.createElement("li");
       const icon=document.createElementNS("http://www.w3.org/2000/svg","svg");icon.setAttribute("viewBox","0 0 24 24");icon.setAttribute("class","icon small");icon.setAttribute("aria-hidden","true");
       const use=document.createElementNS("http://www.w3.org/2000/svg","use");use.setAttribute("href","#i-package");icon.append(use);
       const label=document.createElement("span");label.textContent=(artifact.label||"Artifact")+" · "+(artifact.filename||"file")+" · "+formatBytes(artifact.size_bytes);
       const download=document.createElement("button");download.type="button";download.className="btn secondary small";download.textContent="Download";
        const validationState=String(artifact.validation_state||"not_verified");
        const releaseArtifact=["Release APK","Release AAB"].includes(artifact.label);
        const valid=releaseArtifact?["signature_valid","fully_validated"].includes(validationState):["structurally_valid","signature_valid","fully_validated"].includes(validationState);
        download.disabled=!valid;
        download.title=valid?"Download file":"Unavailable ("+friendlyValidationLabel(validationState)+")";
        download.addEventListener("click",()=>downloadHistoryArtifact(job.id,index,artifact.filename,download));
       row.append(icon,label,download);artifactList.append(row);
      });item.append(artifactList);
     }else{
      const note=document.createElement("div");note.className="history-meta";
      note.textContent=job.mode==="github"&&job.status==="completed"?"Built on GitHub. Open the run to download files.":"No APK or AAB generated.";
      item.append(note);
     }
     const historyLog=document.createElement("div");historyLog.className="history-log";
      const controls=document.createElement("div");controls.className="history-log-actions";
      const toggle=document.createElement("button");toggle.type="button";toggle.className="btn ghost small";toggle.textContent="View log";toggle.setAttribute("aria-expanded","false");
      const copy=document.createElement("button");copy.type="button";copy.className="btn secondary small";copy.textContent="Copy log";
      const pre=document.createElement("pre");pre.className="log hidden";pre.textContent="Loading log…";
      async function loadHistoryLog(){if(historyLog.dataset.loaded==="true")return pre.textContent;const content=await api("/api/jobs/"+encodeURIComponent(job.id)+"/log",{raw:true});pre.textContent=content;historyLog.dataset.loaded="true";return content;}
      toggle.addEventListener("click",async()=>{const opening=pre.classList.contains("hidden");pre.classList.toggle("hidden",!opening);toggle.textContent=opening?"Hide log":"View log";toggle.setAttribute("aria-expanded",opening?"true":"false");if(opening)try{await loadHistoryLog();}catch(error){pre.textContent="Could not load this log: "+error.message;}});
      copy.addEventListener("click",async()=>{try{await copyText(await loadHistoryLog());notify("Log copied.","success");}catch(error){notify("Could not copy log: "+error.message,"error");}});
      controls.append(toggle,copy);historyLog.append(controls,pre);item.append(historyLog);list.append(item);
    });
   }catch(error){list.replaceChildren();const failed=document.createElement("div");failed.className="history-empty";failed.textContent="Could not load build history. Try refreshing.";list.append(failed);}
  }
 async function clearHistory(){
   if(!(await confirmAction("Remove saved build records and logs? Your APKs and Downloads stay untouched.","Clear history?","Clear")))return;
   const result=await api("/api/history/clear",{method:"POST"});
   notify(result.message||"Build history cleared.","success");await loadHistory();
  }
  async function loadConcurrencySettings(){
   const input=$("maxConcurrentJobs"),button=$("saveConcurrencySettings"),feedback=$("concurrencyFeedback");
   if(!input||!button||!feedback)return;
   input.disabled=true;button.disabled=true;feedback.textContent="Loading…";
   try{
    const settings=await api("/api/settings");
    input.value=String(settings.max_concurrent_project_jobs);
    input.min=String(settings.minimum_max_concurrent_project_jobs||1);
    input.max=String(settings.maximum_max_concurrent_project_jobs||10);
    const active=Number(settings.active_project_jobs)||0;
    feedback.textContent=active+" active · limit "+settings.max_concurrent_project_jobs+".";
   }catch(error){feedback.textContent="Could not load settings: "+error.message;}
   finally{input.disabled=false;button.disabled=false;}
  }
  async function saveConcurrencySettings(){
   const input=$("maxConcurrentJobs"),button=$("saveConcurrencySettings"),feedback=$("concurrencyFeedback");
   const value=Number(input.value);
   if(!Number.isInteger(value)||value<1||value>10){
    feedback.textContent="Enter a whole number from 1 to 10.";input.focus();return;
   }
   button.disabled=true;feedback.textContent="Saving…";
   try{
    const settings=await api("/api/settings/concurrency",{method:"POST",body:JSON.stringify({max_concurrent_project_jobs:value})});
    input.value=String(settings.max_concurrent_project_jobs);
    const active=Number(settings.active_project_jobs)||0;
    feedback.textContent="Saved · limit "+settings.max_concurrent_project_jobs+" ("+active+" active).";
    notify("Parallel build limit saved: "+settings.max_concurrent_project_jobs+".","success");
   }catch(error){feedback.textContent="Could not save: "+error.message;notify(error.message,"error");}
   finally{button.disabled=false;}
  }
  function renderSyncTimestamp(){
  const node=$("syncTimestamp");if(!node)return;
  const raw=profile&&typeof profile.last_sync_at==="string"?profile.last_sync_at:"";
  const branch=profile&&typeof profile.last_sync_branch==="string"?profile.last_sync_branch:"";
  if(!raw){
   node.textContent="Never synced";node.removeAttribute("datetime");
   node.title="Not synced yet.";
   return;
  }
  const date=new Date(raw);
  if(Number.isNaN(date.getTime())){
   node.textContent="Timestamp unavailable";node.removeAttribute("datetime");node.title="Saved sync date could not be read.";return;
  }
  const exact=new Intl.DateTimeFormat(undefined,{dateStyle:"medium",timeStyle:"medium"}).format(date);
  const elapsed=Math.max(0,Date.now()-date.getTime());let relative="";
  if(elapsed<60000)relative="just now";
  else if(elapsed<3600000)relative=Math.round(elapsed/60000)+"m ago";
  else if(elapsed<86400000)relative=Math.round(elapsed/3600000)+"h ago";
  else if(elapsed<604800000)relative=Math.round(elapsed/86400000)+"d ago";
  node.textContent=(branch?branch+" · ":"")+exact+(relative?" · "+relative:"");
  node.dateTime=date.toISOString();
  node.title="Last synced "+date.toLocaleString();
 }
 async function refreshState(expectedSlug=selectedProfileSlug){
  let data;
  try{data=await api("/api/state");}
  catch(error){
   if(expectedSlug!==selectedProfileSlug)return profile;
   if(expectedSlug&&error.status===404){forgetLastRunProject(expectedSlug);setSelectedProject("");expectedSlug="";data=await api("/api/state");}
   else throw error;
  }
  // Ignore an earlier response when a different project was selected while it was loading.
  if(expectedSlug!==selectedProfileSlug)return profile;
  profile=data.profile;
  if(profile.slug)setSelectedProject(profile.slug);
  if(jdkLastLoadedSlug!==expectedSlug){jdkInspection=null;jdkLastLoadedSlug="";}
  renderSyncTimestamp();
  if(!(activeJob&&isBuildWorkflowPurpose(lastJobPurpose)&&!jobDone))executionMode=profile.network_mode==="offline"?"offline":"online";
  const select=$("profileSelect"),previous=select.value;select.innerHTML="";
  (profile.profiles||[]).forEach(item=>{const opt=document.createElement("option");opt.value=item.slug;opt.textContent=item.name+(item.active?" · Active":"");select.appendChild(opt);});
  if(previous && [...select.options].some(o=>o.value===previous))select.value=previous;
  renderProject();return profile;
 }
 function closeProjectActionMenu(restoreFocus=false){
  const disclosure=document.querySelector(".project-management-details");
  if(!disclosure)return;
  disclosure.open=false;
  if(restoreFocus){const summary=disclosure.querySelector("summary");if(summary)summary.focus();}
 }
 async function removeSelectedProject(){
  const slug=$("profileSelect").value;
  if(!slug){notify("Choose a configured project first.");return;}
  if(projectSelectionPromise&&projectSelectionSlug===slug)await projectSelectionPromise;
  if(selectedProfileSlug!==slug||!profile||profile.slug!==slug){
   throw new Error("The selected project's details are not loaded yet. Wait for the project card to update, then retry.");
  }
  const option=$("profileSelect").selectedOptions[0];
  const projectName=option?option.textContent.replace(/\s+·\s+Active$/,""):slug;
  closeProjectActionMenu(false);
  const confirmed=await confirmAction(
   "Remove "+projectName+" from DevConsole? Your project files, keystores, APKs and build history stay on your phone.",
   "Remove project?","Remove");
  closeProjectActionMenu(true);
  if(!confirmed)return;
  const button=$("removeProject"),feedback=$("removeProjectFeedback");
  button.disabled=true;feedback.textContent="Removing…";
  try{
   const result=await api("/api/projects/remove",{method:"POST",body:JSON.stringify({slug})});
   try{sessionStorage.removeItem(BUILD_JOB_STORAGE_KEY+"."+slug);}catch(_){}
   forgetLastRunProject(slug);
   if(selectedProfileSlug===slug){
    setSelectedProject("");
    activeJob=null;lastJobId="";lastLog="";lastJobPurpose="";jobDone=false;lastBuildStatus="";
    lastBuildArtifacts=[];lastBuildRemoteUrl="";lastBuildJobId="";
    forgetBuildJob();
    $("progressPanel").classList.add("hidden");
    $("viewResult").disabled=true;$("viewResult").textContent="View result";
    branches=[];selectedBranch="";branchSelectionManual=false;branchFetchInProgress=false;
    branchFetchRequired=false;branchFetchMessage="";branchFetchCompletedAt=0;sourceSyncInProgress=false;synced=false;
   }
   await refreshState();
   feedback.textContent=result.message||("Removed "+projectName+".");
   notify(result.message||("Removed "+projectName+"."),"success");
  }catch(error){
   if(error.status===404&&String(error.message).trim()==="Not found"){
    const restartError=new Error("DevConsole needs a restart. Run android-devconsole --web-stop, then android-devconsole --web in Termux.");
    restartError.status=error.status;feedback.textContent=restartError.message;throw restartError;
   }
   feedback.textContent=error.message;
   throw error;
  }finally{button.disabled=false;}
 }
 async function loadGitHubRepositories(){
  if(githubImportLoading)return;
  githubImportLoading=true;
  const list=$("githubRepoList"),feedback=$("githubImportFeedback"),refresh=$("refreshGitHubRepos");
  refresh.disabled=true;feedback.textContent="Loading repositories…";
  list.innerHTML="<p class=\"hint\">Loading repositories…</p>";
  try{
   const data=await api("/api/github/repositories");
   githubRepositories=Array.isArray(data.repositories)?data.repositories:[];
   renderGitHubRepositories();
   feedback.textContent=githubRepositories.length
    ?githubRepositories.length+" repositories ready."
    :"No repositories found for this GitHub account.";
  }catch(error){
   list.innerHTML="<p class=\"hint\">Could not load repositories.</p>";
   feedback.textContent=error.message+" Check GitHub CLI login in Termux (gh auth login), then refresh.";
  }finally{githubImportLoading=false;refresh.disabled=false;}
 }
 function renderGitHubRepositories(){
  const list=$("githubRepoList"),query=$("githubImportSearch").value.trim().toLowerCase();
  list.innerHTML="";
  const visible=githubRepositories.filter(repo=>
   (repo.name_with_owner||"").toLowerCase().includes(query)||(repo.description||"").toLowerCase().includes(query));
  if(!visible.length){
   const empty=document.createElement("p");empty.className="hint";
   empty.textContent=githubRepositories.length?"No repositories match this search.":"No repositories found.";
   list.append(empty);return;
  }
  visible.forEach(repo=>{
   const row=document.createElement("div");row.className="branch-item";
   const details=document.createElement("div");details.className="github-repo-details";
   const name=document.createElement("div");name.className="branch-name";name.textContent=repo.name_with_owner;
   const meta=document.createElement("div");meta.className="branch-meta";
   meta.textContent=(repo.is_private?"Private":"Public")+" · "+(repo.default_branch||"main")+(repo.description?" · "+repo.description:"");
   details.append(name,meta);
   const button=document.createElement("button");button.className="btn secondary small";button.type="button";button.textContent="Import";
   button.setAttribute("aria-label","Import "+repo.name_with_owner);
   button.onclick=()=>importGitHubRepository(repo);
   row.append(details,button);list.append(row);
  });
 }
 async function importGitHubRepository(repository){
  const fullName=repository.name_with_owner;
  $("githubImportFeedback").textContent="Importing "+fullName+"…";
  $("githubRepoList").querySelectorAll("button").forEach(button=>button.disabled=true);
  try{
   const job=await runJobRequest("/api/github/import",{repository:fullName},"import");
   if(job.status!=="completed")throw new Error((job.output||"Repository import failed.").slice(-1400));
   setSelectedProject("");
   await refreshState();
   $("githubImportPanel").classList.add("hidden");
   notify(fullName+" imported.","success");
  }catch(error){
   $("githubImportFeedback").textContent=error.message;
   notify(error.message,"error");
  }finally{
   $("githubRepoList").querySelectorAll("button").forEach(button=>button.disabled=false);
  }
 }
 async function refreshDeviceReadiness(){
  try{
   const data=await api("/api/device-readiness");deviceReadiness=data;if(profile)renderArtifactActions();
   const set=(id,ok,good,bad)=>{const node=$(id);node.textContent=ok?good:bad;node.classList.toggle("status-success",ok);node.classList.toggle("status-warning",!ok);};
   set("deviceTermuxOpen",data.termux_open_available,"Installed","Optional");
   set("deviceFileSharing",data.allow_external_apps,"On","Off");
   set("deviceJava",data.java_available,"Installed","Missing");
   set("deviceKeytool",data.keytool_available,"Installed","Optional");
   set("deviceGh",data.gh_available,"Installed","Optional");
   set("deviceSsh",data.ssh_available,"Installed","Optional");
   set("deviceDownloads",data.downloads_ready,"Ready","Needs access");
   $("deviceSetupSummary").textContent=data.downloads_ready?"Downloads access is ready.":"Grant Downloads access to export APKs.";
   $("enableTermuxFileSharing").classList.toggle("hidden",data.allow_external_apps);$("enableTermuxFileSharing").disabled=!data.termux_open_available;
   if(!data.downloads_ready)$("deviceSetupFeedback").textContent="Run termux-setup-storage in Termux, then tap Recheck.";
   else if(!data.termux_open_available)$("deviceSetupFeedback").textContent="Ready to export APKs. Direct install hand-off is optional.";
   else if(!data.allow_external_apps)$("deviceSetupFeedback").textContent="Ready to export APKs. Direct install hand-off is off.";
   else $("deviceSetupFeedback").textContent="Ready to export and open APKs.";
   return data;
  }catch(error){$("deviceSetupSummary").textContent="Could not check this phone. Tap Recheck.";throw error;}
 }
 async function enableTermuxFileSharing(){
  if(!(await confirmAction("Allow Termux to open APKs directly? Only enable this if you trust apps that have permission to run Termux commands.","Enable APK hand-off?","Enable")))return;
  const button=$("enableTermuxFileSharing");button.disabled=true;
  $("deviceSetupFeedback").textContent="Enabling APK hand-off…";
  try{
   beginOperation("device","Enabling APK hand-off","Updating Termux setting…");
   const started=await api("/api/action",{method:"POST",body:JSON.stringify({action:"fileshare",inputs:[],confirmed:true})});
   const job=await pollJob(started.job_id,"device");
   if(job.status!=="completed")throw new Error((job.output||"Termux setup failed.").slice(-1200));
   const readiness=await refreshDeviceReadiness();
   if(!readiness.allow_external_apps)throw new Error("Could not confirm the setting. Reopen Termux and check again.");
   $("deviceSetupFeedback").textContent="APK hand-off enabled. Android may still ask permission to install unknown apps.";
  }catch(error){
   $("deviceSetupFeedback").textContent="Could not enable APK hand-off: "+error.message;
   notify(error.message);
  }finally{
   button.disabled=!!(deviceReadiness&&deviceReadiness.allow_external_apps);
  }
 }
 function renderProject(){
  if(!profile)return;
  const item=(profile.profiles||[]).find(x=>x.slug===($("profileSelect").value||profile.slug));
  const summary=$("projectSummary");summary.replaceChildren();
  const title=document.createElement("div");title.className="card-title";title.textContent=item?item.name:profile.name;
  const repo=String(profile.repo||"").trim();
  const repositoryLabel=repo&&repo!=="Not configured"?repo.replace(/^https?:\/\/github\.com\//i,"").replace(/\.git$/i,""):"Local Android project";
  const details=document.createElement("p");details.className="card-copy project-repository";details.textContent=repositoryLabel;
  const meta=document.createElement("div");meta.className="project-summary-meta";
  const branch=document.createElement("span");branch.className="pill";branch.textContent=profile.branch||"No branch";
  const isolation=document.createElement("span");isolation.className="pill";isolation.textContent=profile.build_dir?"Separate copy":"No build copy";
  const trust=document.createElement("span");trust.className="pill "+(profile.project_trust&&profile.project_trust.trusted?"status-result-success":"status-result-warning");trust.textContent=profile.project_trust&&profile.project_trust.trusted?"Trusted":"Review needed";
  meta.append(branch,isolation,trust);
  const estimate=document.createElement("p");estimate.className="card-copy";
  estimate.textContent=[profile.package||"",profile.version_name?"v"+profile.version_name:"",profile.gradle_module_name?":"+profile.gradle_module_name:""].filter(Boolean).join(" · ")||"No app metadata detected yet.";
  const technicalDetails=document.createElement("details");technicalDetails.className="technical-details project-technical-details";
  const technicalSummary=document.createElement("summary");technicalSummary.textContent="Detected project details";
  const technicalContent=document.createElement("div");technicalContent.className="learn-content";technicalContent.appendChild(estimate);
  technicalDetails.append(technicalSummary,technicalContent);
  const metadataEditor=document.createElement("details");metadataEditor.className="project-metadata-editor";
  const editorSummary=document.createElement("summary");editorSummary.textContent="Project metadata · manual overrides";metadataEditor.appendChild(editorSummary);
  const editorNote=document.createElement("p");editorNote.className="card-copy";editorNote.textContent="Only needed if Gradle values can’t be detected automatically.";metadataEditor.appendChild(editorNote);
   const fields=[
    {key:"package",label:"Application ID",value:profile.package||"",placeholder:"com.example.app",max:160},
    {key:"version_name",label:"Version name",value:profile.version_name||"",placeholder:"1.2.3",max:160},
    {key:"version_code",label:"Version code",value:profile.version_code||"",placeholder:"123",max:12},
    {key:"flavor",label:"Product flavor",value:profile.flavor||"",placeholder:"free",max:64},
    {key:"build_type",label:"Build type",value:profile.build_type||"",placeholder:"release",max:64}
   ];
   const grid=document.createElement("div");grid.className="project-metadata-grid";
   fields.forEach(field=>{
    const wrapper=document.createElement("div");wrapper.className="project-metadata-field";
    const label=document.createElement("label");label.className="section-label";label.htmlFor="metadata-"+field.key;label.textContent=field.label;
    const input=document.createElement("input");input.className="field";input.type="text";input.id="metadata-"+field.key;input.name=field.key;input.maxLength=field.max;input.autocomplete="off";input.spellcheck=false;input.placeholder=field.placeholder;input.value=field.value;
    wrapper.append(label,input);
    const source=field.key==="package"?profile.package_source:profile[field.key+"_source"];
    if(source){const note=document.createElement("small");note.className="project-metadata-source";note.textContent="Source: "+source;wrapper.appendChild(note);}
    grid.appendChild(wrapper);
   });
   metadataEditor.appendChild(grid);
   const saveRow=document.createElement("div");saveRow.className="project-metadata-actions";
   const save=document.createElement("button");save.type="button";save.className="btn secondary small";save.textContent="Save verified metadata";
   const feedback=document.createElement("p");feedback.className="hint";feedback.id="metadataSaveFeedback";feedback.setAttribute("role","status");feedback.setAttribute("aria-live","polite");
   save.addEventListener("click",async()=>{
    save.disabled=true;save.textContent="Saving…";feedback.textContent="Validating and saving project metadata…";
    try{
     const body={};fields.forEach(field=>{body[field.key]=$("metadata-"+field.key).value.trim();});
     const result=await api("/api/profile/metadata",{method:"POST",body:JSON.stringify(body)});
     if(!result.saved)throw new Error("Project metadata was not saved.");
     await refreshState();
     feedback.textContent="Verified metadata saved to this project profile.";
     notify("Project metadata saved.","success");
    }catch(error){feedback.textContent=error.message;notify(error.message,"error");}
    finally{save.disabled=false;save.textContent="Save verified metadata";}
   });
   saveRow.append(save);metadataEditor.append(saveRow,feedback);
  summary.append(title,details,meta,technicalDetails,metadataEditor);
  $("profileSelect").value=profile.slug||$("profileSelect").value;syncCustomSelect($("profileSelect"));
  const quickBtn=$("quickRebuild");
  if(quickBtn){
   const canQuick=!!(profile&&profile.slug&&profile.branch&&profile.build_head);
   quickBtn.classList.toggle("hidden",!canQuick);
   if(canQuick){quickBtn.textContent="Quick build";quickBtn.title="Quick build · "+profile.branch;}
  }
 }async function selectProject(){
  const slug=$("profileSelect").value;if(!slug)throw new Error("Choose a configured project.");
  if(projectSelectionPromise&&projectSelectionSlug===slug)return projectSelectionPromise;
  if(slug===profile.slug&&slug===selectedProfileSlug)return profile;
  // Project selection belongs to this browser tab; it must not mutate the
  // terminal's global default profile or another tab's selected project.
  setSelectedProject(slug);
  projectSelectionSlug=slug;
  activeJob=null;lastJobId="";lastLog="";lastJobPurpose="";jobDone=false;lastBuildStatus="";
  branches=[];selectedBranch="";branchSelectionManual=false;branchFetchInProgress=false;branchFetchRequired=false;branchFetchMessage="";branchFetchCompletedAt=0;sourceSyncInProgress=false;synced=false;
  lastBuildArtifacts=[];lastBuildRemoteUrl="";lastBuildJobId="";
  $("removeProject").disabled=true;$("continue1").disabled=true;
  const selectedOption=$("profileSelect").selectedOptions[0];
  $("projectSummary").textContent="Loading "+(selectedOption?selectedOption.textContent.replace(" · Active",""):slug)+" project details…";
  const pending=(async()=>{
   try{
    await refreshState(slug);
    if(selectedProfileSlug!==slug)return profile;
    if(!profile||profile.slug!==slug)throw new Error("The selected project details could not be loaded. Choose the project again or refresh the dashboard.");
    return profile;
   }finally{
    if(selectedProfileSlug===slug){$("removeProject").disabled=false;$("continue1").disabled=false;}
   }
  })();
  projectSelectionPromise=pending;
  try{return await pending;}
  finally{if(projectSelectionPromise===pending){projectSelectionPromise=null;projectSelectionSlug="";}}
 }
 function autoFetchBranchesIfStale(){
  if(branchFetchInProgress||!profile||!profile.slug)return;
  if(branchFetchCompletedAt&&Date.now()-branchFetchCompletedAt<60000)return;
  if(navigator.onLine===false)return;
  fetchBranches(true).catch(()=>{});
 }
 async function fetchBranches(silent=false){
  branchFetchInProgress=true;branchFetchRequired=false;branchFetchMessage="";
  $("fetchBranches").disabled=true;$("fetchBranches").setAttribute("aria-busy","true");
  if(!silent){$("branchNotice").textContent="";$("branchNotice").classList.add("hidden");}
  try{
   const job=await runJobRequest("/api/branches/fetch",{},"branch-fetch");
   if(job.status!=="completed")throw new Error((job.output||"Branch fetch failed.").slice(-1200));
   await loadBranches(true);
   branchFetchRequired=false;branchFetchMessage="";branchFetchCompletedAt=Date.now();saveBranchWorkflowState();
  }catch(error){
   branchFetchMessage=error.message;
   throw error;
  }finally{
   branchFetchInProgress=false;$("fetchBranches").disabled=false;$("fetchBranches").removeAttribute("aria-busy");
   renderBranches();
   if(branchFetchMessage){
    $("branchNotice").textContent=silent?"Offline or remote unreachable — using local branches.":"Could not refresh remote branches. Local branches are still available.";
    $("branchNotice").classList.remove("hidden");
    $("branchFetchDiagnostic").textContent=branchFetchMessage;
    $("branchFetchDetails").classList.remove("hidden");
   }else{
    $("branchFetchDetails").classList.add("hidden");
   }
  }
 }
 function selectedBranchRevision(){
  const selected=branches.find(item=>item.name===selectedBranch);
  const revision=selected&&typeof selected.sha==="string"?selected.sha.toLowerCase():"";
  return /^[0-9a-f]{40}$/.test(revision)?revision:"";
 }
 function isSelectedBranchPrepared(){
  const expectedHead=selectedBranchRevision();
  const actualHead=profile&&typeof profile.build_head==="string"?profile.build_head.toLowerCase():"";
  return !!(profile&&profile.branch===selectedBranch&&expectedHead&&actualHead&&actualHead===expectedHead);
 }
 async function ensureLatestBranches(requireRemote=false){
  if(branchFetchInProgress){
   await new Promise(resolve=>{
    const waitForFetch=()=>branchFetchInProgress?setTimeout(waitForFetch,100):resolve();
    waitForFetch();
   });
   if(branchFetchMessage&&requireRemote)throw new Error(branchFetchMessage);
   const previousError=branchFetchMessage;
   await loadBranches(true);
   if(previousError){
    branchFetchMessage=previousError;
    $("branchNotice").textContent="Remote refresh unavailable — using saved branches.";
    $("branchNotice").classList.remove("hidden");
    $("branchFetchDiagnostic").textContent=previousError;
    $("branchFetchDetails").classList.remove("hidden");
   }
   return;
  }
  if(navigator.onLine===false){
   await loadBranches(true);
   if(requireRemote)throw new Error("Offline — switch to On this phone · Offline to use your prepared branch.");
   return;
  }
  try{
   await fetchBranches(true);
  }catch(error){
   if(requireRemote)throw error;
   await loadBranches(true);
   branchFetchMessage=error.message;
   $("branchNotice").textContent="Remote refresh unavailable — using saved branches.";
   $("branchNotice").classList.remove("hidden");
   $("branchFetchDiagnostic").textContent=error.message;
   $("branchFetchDetails").classList.remove("hidden");
  }
 }
 async function loadBranches(reload){
  if(!profile)return;
  try{
   const data=await api("/api/branches");
   branches=(data.branches||[]).slice().sort((a,b)=>{
    const byCommitTime=Number(b.last_commit_at||0)-Number(a.last_commit_at||0);
    return byCommitTime||a.name.localeCompare(b.name,undefined,{sensitivity:"base"});
   });
   if(!branchSelectionManual||!branches.some(b=>b.name===selectedBranch)){
    branchSelectionManual=false;
    selectedBranch=branches[0]?.name||"";
    saveBranchWorkflowState();
   }
   $("branchSelect").value=selectedBranch;
   const datalist=$("branchOptions");datalist.innerHTML="";
   branches.forEach(b=>{const opt=document.createElement("option");opt.value=b.name;datalist.appendChild(opt);});
   synced=!forceFreshSync&&isSelectedBranchPrepared();
   const selectedRevision=selectedBranchRevision();
   const updateAvailable=!!(profile&&profile.branch===selectedBranch&&profile.build_head&&selectedRevision&&profile.build_head.toLowerCase()!==selectedRevision);
   $("syncState").textContent=synced?"Ready":updateAvailable?"Update available":"Not prepared";
   $("continue3").disabled=!synced;
   renderBranches();
   $("branchNotice").textContent="";$("branchNotice").classList.add("hidden");
  }catch(e){$("branchList").textContent=e.message;$("branchNotice").textContent="Could not read branches. Check that this folder is a Git project.";$("branchNotice").classList.remove("hidden");if(reload)throw e;}
 }
 function renderBranches(){
  const title=$("branchRefreshTitle"),copy=title&&title.parentElement?title.parentElement.querySelector(".card-copy"):null;
  if(title&&copy){
   if(branchFetchInProgress){title.textContent="Syncing branches…";copy.textContent="Checking remote in the background. You can pick a local branch now."}
   else{const when=branchFetchCompletedAt?new Date(branchFetchCompletedAt).toLocaleTimeString([],{hour:"numeric",minute:"2-digit"}):"";title.textContent=when?"Updated at "+when:"Local branches ready";copy.textContent="Remote updates happen automatically when online.";}
  }
  const query=$("branchSelect").value.trim().toLowerCase(),list=$("branchList");list.innerHTML="";
  const filtered=branches.filter(b=>b.name.toLowerCase().includes(query)).slice(0,100);
  if(!filtered.length){const msg=document.createElement("p");msg.className="card-copy";msg.textContent="No matching branch. Refine the search or fetch remote branches.";list.append(msg);}
  filtered.forEach(b=>{
   const button=document.createElement("button");button.type="button";button.className="branch-item"+(b.name===selectedBranch?" active":"");
   button.setAttribute("aria-pressed",b.name===selectedBranch?"true":"false");
   const left=document.createElement("span");left.className="branch-row-left";
   const name=document.createElement("span");name.className="branch-name";name.textContent=b.name;
   const meta=document.createElement("span");meta.className="branch-meta";
   const timestamp=branchCommitDate(b.last_commit_at),updated=document.createElement("time");
   if(timestamp){updated.dateTime=timestamp.toISOString();updated.title="Commit timestamp (UTC): "+timestamp.toISOString();}
   updated.textContent=branchUpdatedLabel(b.last_commit_at);
   meta.append(document.createTextNode((b.remote?"Remote branch":"Local only")+" · "),updated);left.append(name,meta);
   const right=document.createElement("span");right.className="pill";
   const branchNeedsUpdate=!!(profile&&b.name===profile.branch&&profile.build_head&&typeof b.sha==="string"&&b.sha.toLowerCase()!==profile.build_head.toLowerCase());
   right.textContent=branchNeedsUpdate?"Update available":(b.name===profile.branch?"Current target":(b.name===selectedBranch?"Selected":"Select"));
   button.append(left,right);button.onclick=()=>{if(selectedBranch!==b.name){synced=false;$("continue3").disabled=true;$("syncState").textContent="Not prepared";$("syncFeedback").textContent="";$("syncFeedback").classList.add("hidden");}selectedBranch=b.name;branchSelectionManual=true;saveBranchWorkflowState();$("branchSelect").value=b.name;renderBranches();};list.append(button);
  });
  $("continue2").disabled=!branches.some(b=>b.name===selectedBranch);
  $("branchNotice").textContent="";$("branchNotice").classList.add("hidden");
 }
 function resetBuildProgressForNewRun(){
  clearResultsScreenPreference();
  activeOperationJobId="";lastBuildJobId="";
  activeJob=null;lastJobId="";lastLog="";lastJobPurpose="build";
  lastBuildStatus="queued";lastBuildArtifacts=[];lastBuildRemoteUrl="";jobDone=false;buildWorkflowLocked=true;buildRetryRequested=false;applyBuildWorkflowLock();
  $("progressPanel").classList.remove("hidden");
  $("progressActivity").dataset.state="queued";
  $("progressTitle").textContent="Submitting build…";
  const status=$("progressStatus");
  status.textContent="Queued";
  status.classList.remove("status-danger","status-success","status-warning");
  status.classList.add("status-warning");
  $("currentTask").textContent="Waiting for build worker";
  $("elapsed").textContent="00:00";$("lastOutput").textContent="—";$("exitCode").textContent="—";
  $("buildLog").textContent="Submitting the new build…";
  $("quietNotice").textContent="";
  $("cancelBuild").disabled=true;$("cancelBuild").textContent="Cancel build";
  $("viewResult").disabled=true;$("viewResult").textContent="Build running…";
 }
 function resetValidationProgressForNewRun(title="Extra checks before build"){
  clearResultsScreenPreference();
  activeJob=null;lastJobId="";lastBuildJobId="";lastLog="";lastJobPurpose="validate";
  lastBuildStatus="queued";lastBuildArtifacts=[];lastBuildRemoteUrl="";jobDone=false;buildWorkflowLocked=true;buildRetryRequested=false;applyBuildWorkflowLock();
  $("operationDock").classList.add("hidden");
  $("progressPanel").classList.remove("hidden");
  $("progressActivity").dataset.state="queued";
  $("progressTitle").textContent=title;
  const status=$("progressStatus");
  status.textContent="Queued";
  status.classList.remove("status-danger","status-success","status-warning");
  status.classList.add("status-warning");
  $("currentTask").textContent="Waiting in queue…";
  $("elapsed").textContent="00:00";$("lastOutput").textContent="—";$("exitCode").textContent="—";
  $("buildLog").textContent="Waiting for check output…";
  $("liveLogMeta").textContent="Tap to view";
  if($("liveLogDetails"))$("liveLogDetails").open=false;
  $("quietNotice").textContent="";
  $("cancelBuild").disabled=true;$("cancelBuild").textContent="Cancel checks";
  $("viewResult").disabled=true;$("viewResult").textContent="Checks running…";
 }
 function validationFailure(message,unknown=false){
  const detail=String(message||"Checks could not be completed.");
  const accepted=!!rememberedBuildJob();
  if(!accepted&&!unknown){lastJobId="";lastBuildJobId="";lastBuildStatus="";jobDone=false;buildWorkflowLocked=false;}
  else if(unknown){lastBuildStatus="unknown";jobDone=false;buildWorkflowLocked=true;}
  $("progressPanel").classList.remove("hidden");$("progressActivity").dataset.state=unknown?"unknown":"failed";
  $("progressTitle").textContent=unknown?"Checks status unavailable":"Checks failed";
  $("progressStatus").textContent=unknown?"Unknown":"Failed";
  $("progressStatus").classList.remove("status-danger","status-success","status-warning");
  $("progressStatus").classList.add(unknown?"status-warning":"status-danger");
  $("currentTask").textContent=unknown?"Final check state could not be confirmed":"Checks did not pass";
  $("quietNotice").textContent=detail;$("buildLog").textContent=detail;
  const lines=detail.split(/\r?\n/).filter(Boolean).length;
  $("liveLogMeta").textContent=lines?lines+(lines===1?" line":" lines")+" · tap to view":"Tap to view";
  $("cancelBuild").disabled=true;$("cancelBuild").textContent="Cancel checks";
  $("viewResult").disabled=!(lastBuildJobId&&jobDone&&isTerminalJob(lastBuildStatus));
  $("viewResult").textContent="View result";
  applyBuildWorkflowLock();
  renderBuildAvailability();
 }
 function clearBuildResumeStateForNewWorkflow(){
  // A new workflow clears this project's last-build pointer; prior results remain in Build history.
  forgetBuildJob();
  clearResultsScreenPreference();
  activeJob=null;lastJobId="";lastLog="";lastJobPurpose="";
  jobDone=false;lastBuildStatus="";lastBuildArtifacts=[];lastBuildRemoteUrl="";lastBuildJobId="";
  branches=[];selectedBranch="";branchSelectionManual=false;
  branchFetchInProgress=false;branchFetchRequired=true;branchFetchMessage="";branchFetchCompletedAt=0;
  sourceSyncInProgress=false;synced=false;forceFreshSync=true;
  saveBranchWorkflowState();
  $("continue2").disabled=true;$("continue3").disabled=true;
  $("syncState").textContent="Not prepared";
  renderBranches();
  $("progressPanel").classList.add("hidden");
  $("progressActivity").dataset.state="idle";
  renderBuildAvailability();$("cancelBuild").disabled=true;
  $("viewResult").disabled=true;$("viewResult").textContent="View result";
 }
 async function postWithQueue(path,payload,label){
  const options={method:"POST",body:JSON.stringify(payload||{})};
  try{return await api(path,options);}
  catch(error){
   if(error.status!==409||!error.canQueue)throw error;
   const blocker=error.blocker&&error.blocker.label||"a conflicting operation";
   notify((label||"Operation")+" queued. Waiting for "+blocker+".","info");
   return await api(path,{...options,body:JSON.stringify({...((payload&&typeof payload==="object")?payload:{}),queue_when_busy:true})});
  }
 }
 async function runJobRequest(path,payload,purpose){
  if(purpose==="build")resetBuildProgressForNewRun();
  else beginOperation(purpose,purpose==="import"?"Importing "+(payload.repository||"GitHub repository"):purpose==="source"?"Preparing "+(payload.branch||"selected branch"):purpose==="branch-fetch"?"Refreshing remote branches":purpose==="jdk-install"?"Installing compatible JDK":"Starting operation…",purpose==="jdk-install"?"Refreshing Termux package indexes and checking the required OpenJDK packages…":"Submitting the request to Termux…");
  let started;try{started=await postWithQueue(path,payload,purpose==="import"?"Repository import":purpose==="studio-update"?"DevConsole update":purpose==="jdk-install"?"JDK installation":purpose==="build"?"Build":purpose==="source"?"Branch sync":"Operation");}
  catch(error){if(purpose==="build")buildFailure(error.message);else operationFailure(error.message,false,purpose);throw error;}
  if(purpose==="build"){
   activeJob=started.job_id;lastJobId=started.job_id;lastJobPurpose="build";lastLog="";
   if(started.job_id)rememberLastRunProject(selectedProfileSlug);
  }
  if(purpose==="build"){
   rememberBuildJob(started.job_id);
   recordClientDiagnostic("build-start",String(payload.task||"build")+" / "+String(payload.mode||"local"));
   showStep(4,false);
   $("buildLog").textContent="Waiting for the build worker…";
   $("cancelBuild").disabled=false;
   $("viewResult").disabled=true;$("viewResult").textContent="Build running…";
  }
  if(purpose==="build")return await pollJob(started.job_id,purpose);
  try{return await pollJob(started.job_id,purpose);}
  catch(error){operationFailure(error.message,false,purpose);throw error;}
 }
 const pollWakeResolvers=new Set();
 function wakeActivePolls(){
  pollWakeResolvers.forEach(wake=>wake());
 }
 function waitForPollDelay(ms){
  return new Promise(resolve=>{
   let settled=false;
   const finish=()=>{
    if(settled)return;
    settled=true;
    clearTimeout(timer);
    pollWakeResolvers.delete(finish);
    resolve();
   };
   const timer=setTimeout(finish,ms);
   pollWakeResolvers.add(finish);
  });
 }
 async function pollJob(jobId,purpose){
  if(!jobId)throw new Error("Could not start this operation. Refresh and try again.");
  const existing=pollingJobs.get(jobId);
  if(existing)return await existing;
  const pending=pollJobLoop(jobId,purpose);
  pollingJobs.set(jobId,pending);
  try{return await pending;}
  finally{if(pollingJobs.get(jobId)===pending)pollingJobs.delete(jobId);}
 }
 async function pollJobLoop(jobId,purpose){
  if(purpose==="build"){
   lastJobId=jobId;lastJobPurpose="build";lastBuildJobId=jobId;
  }else if(purpose==="validate"){
   lastJobId=jobId;lastJobPurpose="validate";
  }else activeOperationJobId=jobId;
  let consecutiveErrors=0;
  try{
   while(true){
    let data;
    try{
     const hadConnectionErrors=consecutiveErrors>0;
     data=await api("/api/jobs/"+encodeURIComponent(jobId));
     if(hadConnectionErrors&&purpose==="build")recordClientDiagnostic("build-connection-restored","job="+jobId+" after "+consecutiveErrors+" failed poll(s)");
     consecutiveErrors=0;
    }
    catch(error){
     if(error.status===404){
      const message=purpose==="source"
       ?"Sync status was lost, usually because Studio restarted. Refresh and prepare again."
       :purpose==="branch-fetch"
       ?"Branch refresh was interrupted. Tap Refresh branches to try again."
       :purpose==="build"
       ?"Build status was lost, usually because Studio restarted. Check Termux output before starting another build."
       :purpose==="validate"
       ?"Check status was lost, usually because Studio restarted. Check Termux output before retrying."
       :"This operation was interrupted. Refresh and try again.";
      if(purpose==="build")buildFailure(message,true);else if(purpose==="validate")validationFailure(message,true);else operationFailure(message,true,purpose,jobId);
      if(purpose==="build"){
       activeJob=null;lastJobId="";lastLog="";jobDone=false;lastBuildStatus="unknown";buildWorkflowLocked=true;applyBuildWorkflowLock();
       $("progressTitle").textContent="Build status unavailable";$("progressStatus").textContent="Unknown";
       $("buildLog").textContent=message;$("quietNotice").textContent=message;
       renderBuildAvailability();$("viewResult").disabled=true;$("viewResult").textContent="View result";$("cancelBuild").disabled=true;
      }else if(purpose==="validate"){
       activeJob=null;lastJobId="";renderBuildAvailability();
      }else if(purpose==="source"){
       $("syncState").textContent="Status unknown";$("syncFeedback").textContent=message;$("continue3").disabled=true;
      }else if(purpose==="branch-fetch")$("branchNotice").textContent=message;
      else if(purpose==="install"){$("installFeedback").textContent=message;$("installLog").textContent=message;}
      return {status:"missing",output:message,job_id:jobId};
     }
     consecutiveErrors++;
     if(purpose==="build"&&consecutiveErrors===1)recordClientDiagnostic("build-connection-lost","job="+jobId+" · "+(error.status?"HTTP "+error.status:(error.name||"network error")));
     if(purpose==="build"||purpose==="validate")$("quietNotice").textContent=purpose==="validate"?"Reconnecting to running checks…":"Reconnecting to the running build…";
     if(consecutiveErrors>=120)throw new Error("Lost connection to this job. Use Refresh to reconnect. "+error.message);
     await waitForPollDelay(1200);continue;
    }
    const job=data.job;
    if(purpose==="build"){
     const knownStatus=["queued","running","completed","failed","cancelled","interrupted"].includes(job.status);
     if(!knownStatus){
      activeJob=null;lastBuildStatus="unknown";jobDone=false;buildWorkflowLocked=true;applyBuildWorkflowLock();
      buildFailure("Build status could not be read. Use Refresh to check again.",true);
      renderBuildAvailability();
      return {status:"unknown",job_id:jobId,output:job.output||""};
     }
     activeJob=job.status==="queued"||job.status==="running"?jobId:null;
    }else if(purpose==="validate"){
     activeJob=job.status==="queued"||job.status==="running"?jobId:null;
    }else updateOperation(job,purpose);
    updateJobUi(job,purpose);
    if(isTerminalJob(job.status)){
     if(purpose==="build"||purpose==="validate")lastLog=job.output||lastLog;
     if(purpose==="backup"&&job.status==="completed"&&["restore-local","restore-github"].includes(job.action)){
      try{await restoreStudioPreferences(true);try{localStorage.setItem(BACKUP_PREFS_APPLIED_KEY,String(jobId));}catch(_){}await refreshState().catch(()=>{});}catch(error){console.warn("Could not reapply restored Studio preferences",error);}
     }
     if(purpose==="build"){
      jobDone=true;activeJob=null;lastBuildStatus=job.status;rememberBuildJob(jobId);recordClientDiagnostic("build-terminal",job.status+" · job="+jobId+" · exit="+(job.exit_code===null?"unknown":job.exit_code));await loadHistory().catch(()=>{});
      await refreshState().catch(()=>{});
      renderBuildAvailability();$("viewResult").disabled=false;$("viewResult").textContent="View result";
      $("quietNotice").textContent=job.status==="completed"?"Build finished.":"Build ended ("+job.status+"). Check the log.";
     }else if(purpose==="validate"){
      activeJob=null;lastLog=job.output||lastLog;
      if(job.status==="completed"){
       $("cancelBuild").disabled=true;$("cancelBuild").textContent="Cancel checks";
       $("viewResult").disabled=true;$("viewResult").textContent="Starting build…";
       $("quietNotice").textContent="Checks passed. Starting build…";
      }else{
       jobDone=true;lastBuildStatus=job.status;lastBuildJobId=jobId;rememberBuildJob(jobId);
       renderBuildAvailability();$("cancelBuild").disabled=true;$("cancelBuild").textContent="Cancel checks";
       $("viewResult").disabled=false;$("viewResult").textContent="View result";
       $("quietNotice").textContent=job.status==="cancelled"?"Checks cancelled.":"Checks ended ("+job.status+"). Open Live build output or View result for details.";
      }
     }
     return job;
    }
    const pollDelay=consecutiveErrors>0?2500:(job.elapsed_seconds>60?2000:job.elapsed_seconds>15?1400:900);
    await waitForPollDelay(pollDelay);
   }
  }catch(error){
   if(purpose==="build"){
    buildFailure(error.message,true);
    // A lost dashboard connection is not proof that Gradle is still running.
    // Keep the run ID for a later reattach, but release this tab's local UI guard.
    activeJob=null;lastBuildStatus="unknown";buildWorkflowLocked=true;applyBuildWorkflowLock();$("cancelBuild").disabled=true;
    renderBuildAvailability();
   }else if(purpose==="validate"){
    activeJob=null;validationFailure(error.message,true);renderBuildAvailability();
   }else operationFailure(error.message,true,purpose,jobId);
   throw error;
  }
 }
 async function restoreBuildProgress(){
  // Always reconcile against the server by this tab's remembered run ID, even
  // when an existing poll loop is still alive after the app was backgrounded.
  // A different tab's active job is never discovered from the server-wide list.
  // A browser tab may resume only the build ID stored in that tab's session.
  // Do not discover jobs from the server-wide list: other tabs may own other builds.
  const rememberedId=rememberedBuildJob();
  if(!rememberedId)return false;
  let jobData;
  try{jobData=(await api("/api/jobs/"+encodeURIComponent(rememberedId))).job;}
  catch(error){
   if(error.status===404){forgetBuildJob();lastJobId="";return false;}
   throw error;
  }
  if(!jobData||!["local-build","github-build","validate"].includes(jobData.action)){
   forgetBuildJob();lastJobId="";return false;
  }
  const jobId=rememberedId;
  const restoredPurpose=jobData.action==="validate"?"validate":"build";
  rememberLastRunProject(selectedProfileSlug);
  const serverReportsActive=jobData.status==="queued"||jobData.status==="running";
  activeJob=serverReportsActive?jobId:null;
  lastJobId=jobId;lastJobPurpose=restoredPurpose;lastBuildJobId=jobId;lastLog=jobData.output||"";lastBuildStatus=jobData.status;
  lastBuildArtifacts=Array.isArray(jobData.artifacts)?jobData.artifacts.slice():[];
  lastBuildRemoteUrl=safeGitHubRunUrl(jobData.remote_run_url);
  jobDone=isTerminalJob(jobData.status);
  recordClientDiagnostic("build-recovered",jobData.status);
  if(restoredPurpose==="build"){
   const label=(jobData.label||"").toLowerCase();
   if(jobData.action==="github-build")executionMode="github";
   else if(label.startsWith("local offline:"))executionMode="offline";
   else executionMode="online";
   const operation=label.split(":").pop().trim();
   if(["build","validate","release"].includes(operation)){$("buildKind").value=operation;syncCustomSelect($("buildKind"));}
  }
  $("progressPanel").classList.remove("hidden");
  renderMode();renderExecution();updateJobUi(jobData,restoredPurpose);
  renderBuildAvailability();$("viewResult").disabled=!jobDone;
  $("viewResult").textContent=jobDone?"View result":restoredPurpose==="validate"?"Checks running…":"Build running…";
  if(serverReportsActive)pollJob(jobId,restoredPurpose).catch(error=>{
   $("quietNotice").textContent=error.message;
  });
  return true;
 }
 function updateJobUi(job,purpose){
  if(purpose==="build"||purpose==="validate"){
   const isValidate=purpose==="validate";
   lastLog=job.output||lastLog;
   if(!isValidate){
    lastBuildArtifacts=Array.isArray(job.artifacts)?job.artifacts.slice():[];
    lastBuildRemoteUrl=safeGitHubRunUrl(job.remote_run_url);
   }
   lastBuildStatus=job.status;
   const terminal=isTerminalJob(job.status);
   $("progressPanel").classList.remove("hidden");$("progressActivity").dataset.state=job.status||"running";
   $("progressTitle").textContent=isValidate?"Extra checks before build":(job.label||"Build running");
   $("progressStatus").textContent=friendlyStatus(job.status);
   const rawTask=String(job.current_task||"");const task=rawTask.toLowerCase();
   $("currentTask").textContent=job.status==="queued"?(rawTask||"Waiting in queue…"):/resolve|download|dependenc/.test(task)?"Resolving dependencies":/compile|kotlin|javac/.test(task)?"Compiling code":/test|lint|check/.test(task)?"Running checks":/assembl|package|merge|bundle/.test(task)?"Packaging app":/wait|queue/.test(task)?(isValidate?"Preparing checks":"Preparing build"):rawTask||(isValidate?"Running checks":"Preparing build");
   $("currentTask").title=rawTask;$("elapsed").textContent=formatTime(job.elapsed_seconds);
   $("lastOutput").textContent=job.last_output_at?new Date(job.last_output_at).toLocaleTimeString():"—";
   $("exitCode").textContent=job.exit_code===null?"—":String(job.exit_code);
   $("buildLog").textContent=lastLog||job.tail||(isValidate?"Waiting for check output…":"Waiting for build output…");$("buildLog").scrollTop=$("buildLog").scrollHeight;
   const logLines=String(lastLog||job.tail||"").split(/\r?\n/).filter(Boolean).length;
   $("liveLogMeta").textContent=logLines?logLines+(logLines===1?" line":" lines")+" · live":"Tap to view";
   const age=job.last_output_at?Math.max(0,Math.floor((Date.now()-new Date(job.last_output_at).getTime())/1000)):0;
   $("quietNotice").textContent=job.status==="running"&&age>45?"Still working. Waiting for new output…":"";
   const active=job.status==="queued"||job.status==="running";
   $("cancelBuild").disabled=!active;
   $("cancelBuild").textContent=isValidate?"Cancel checks":"Cancel build";
   if(isValidate){
    const failedTerminal=terminal&&job.status!=="completed";
    $("viewResult").disabled=!failedTerminal;
    $("viewResult").textContent=failedTerminal?"View result":job.status==="completed"?"Starting build…":"Checks running…";
   }else{
    $("viewResult").disabled=!terminal;
    $("viewResult").textContent=terminal?"View result":active?"Build running…":"Status unavailable";
   }
   renderBuildAvailability();
   const tone=job.status==="failed"?"status-danger":job.status==="completed"?"status-success":"status-warning";
   $("progressStatus").classList.remove("status-danger","status-success","status-warning");$("progressStatus").classList.add(tone);
  }else if(purpose==="source"){
   $("syncState").textContent=job.status==="completed"?"Ready":friendlyStatus(job.status);
   const syncFailed=isTerminalJob(job.status)&&job.status!=="completed";$("syncFeedback").textContent=syncFailed?"Could not prepare this branch. Check the log and retry.":"";$("syncFeedback").classList.toggle("hidden",!syncFailed);
  }else if(purpose==="branch-fetch"){
   const fetchFailed=isTerminalJob(job.status)&&job.status!=="completed";$("branchNotice").textContent=fetchFailed?"Could not refresh remote branches.":"";$("branchNotice").classList.toggle("hidden",!fetchFailed);
  }else if(purpose==="install"){
   const label=lastInstallAction==="installrelease"?"Release APK":"Debug APK";
   $("installFeedback").classList.remove("hidden");$("installDiagnostics").classList.remove("hidden");
   $("installFeedback").textContent=isTerminalJob(job.status)?(job.status==="completed"?"Installer opened for "+label+". Finish installing in Android.":"Could not open installer for "+label+". See transfer log."):"Opening installer…";
   $("installLog").textContent=job.output||job.tail||"Opening Android installer…";$("installLog").scrollTop=$("installLog").scrollHeight;
  }else if(purpose==="import"){
   $("githubImportFeedback").textContent=job.status==="completed"?"Imported. Loading project…":isTerminalJob(job.status)?"Import failed. Check the message and retry.":"Importing repository…";
  }else if(purpose==="studio-update"){
   $("updateText").textContent=job.status==="completed"?"DevConsole update installed. Studio is restarting…":isTerminalJob(job.status)?"DevConsole update failed. Review the operation details and retry.":"Applying the selected DevConsole update…";
  }else if(purpose==="action"){
   $("releaseSigningFeedback").textContent=job.status==="completed"?"Completed.":job.status==="failed"?"Could not complete this action. Review the settings and retry.":friendlyStatus(job.status);
  }else if(purpose==="device"){
   $("deviceSetupFeedback").textContent=job.status==="completed"?"The Termux setting was updated. Recheck device readiness.":job.status==="failed"?"The setting could not be applied. Retry or review the Termux output.":"Applying the Termux setting…";
  }else if(purpose==="copy"){
   const label=lastCopyAction==="copyrelease"?"Release APK":"Debug APK";
   $("installFeedback").classList.remove("hidden");$("installDiagnostics").classList.remove("hidden");
   $("installFeedback").textContent=isTerminalJob(job.status)?(job.status==="completed"?label+" saved to Downloads.":label+" could not be saved. See Transfer log."):"Saving "+label+" to Downloads…";
   $("installLog").textContent=job.output||"Saving APK…";
  }
 }
 async function startAction(action,inputs,label,returnJob=false,purpose="action",networkMode=null){
  const isValidate=purpose==="validate";
  if(isValidate)resetValidationProgressForNewRun(label||"Extra checks before build");
  else beginOperation(purpose,label||action,"Starting "+(label||action)+"…");
  const payload={action,inputs:inputs||[],confirmed:true};
  if(networkMode==="offline"||networkMode==="online")payload.network_mode=networkMode;
  let started;try{started=await postWithQueue("/api/action",payload,label||action);}
  catch(error){if(isValidate)validationFailure(error.message,false);else operationFailure(error.message,false,purpose);throw error;}
  if(isValidate){
   activeJob=started.job_id;lastJobId=started.job_id;lastBuildJobId=started.job_id;lastJobPurpose="validate";lastLog="";
   rememberBuildJob(started.job_id);
   $("cancelBuild").disabled=false;
  }
  if(purpose==="backup")rememberBackupJob(started.job_id);
  const result=await pollJob(started.job_id,purpose);
  if(["profile","signmode","localkey","createkey"].includes(action))await refreshState().catch(()=>{});
  if(result.status==="cancelled"){
   const error=new Error("The operation was cancelled.");
   error.cancelled=true;
   throw error;
  }
  if(result.status!=="completed")throw new Error((result.output||label+" failed").slice(-1200));
  return returnJob?result:{status:result.status,job:result};
 }
 async function prepareSource(){
  if(!selectedBranch)throw new Error("Select a branch first.");
  sourceSyncInProgress=true;synced=false;
  $("continue3").disabled=true;$("syncSource").disabled=true;$("syncSource").setAttribute("aria-busy","true");
  $("syncState").textContent="Preparing";$("syncFeedback").textContent="";$("syncFeedback").classList.add("hidden");
  try{
   const job=await runJobRequest("/api/branches/sync",{branch:selectedBranch},"source");
   if(job.status!=="completed")throw new Error((job.output||"Source synchronization failed.").slice(-1200));
   await refreshState();
   forceFreshSync=false;
   await loadBranches(true);
   synced=isSelectedBranchPrepared();
   $("syncBranch").textContent=selectedBranch;$("syncProject").textContent=profile.name;
   $("syncState").textContent=synced?"Ready":"Not ready";
   $("sourceHead").textContent=shortRevision(profile.source_head||profile.source_commit);$("worktreeHead").textContent=shortRevision(profile.build_head||profile.build_commit);
    $("sourceHeadFull").textContent=profile.source_head||profile.source_commit||"Not available";$("worktreeHeadFull").textContent=profile.build_head||profile.build_commit||"Not available";
   if(!synced)throw new Error("Prepare finished, but the build copy could not be confirmed.");
   forceFreshSync=false;
   branchSelectionManual=true;
   saveBranchWorkflowState();
   $("syncFeedback").textContent="";$("syncFeedback").classList.add("hidden");return job;
  }catch(error){
   synced=false;$("syncState").textContent="Not ready";$("syncFeedback").textContent="Could not prepare this branch. Check the output and retry.";$("syncFeedback").classList.remove("hidden");throw error;
  }finally{
   sourceSyncInProgress=false;$("syncSource").disabled=false;$("syncSource").removeAttribute("aria-busy");
   $("continue3").disabled=!synced;
  }
 }
 function projectHasMissingJdkToolchain(inspection){
  return !!inspection&&(inspection.warnings||[]).some(item=>String(item).startsWith("Project toolchain JDK(s) not currently installed:"));
 }
 function renderBuildAvailability(){
  const button=$("startBuild");if(!button)return;
  const local=executionMode!=="github",task=$("buildKind").value;
  const selection=$("jdkSelection").value||((profile&&profile.jdk_selection)||"auto");
  const savedSelection=(profile&&profile.jdk_selection)||"auto";
  const selectedHome=selection==="custom"?$("jdkHomeSelect").value:"";
  const savedHome=(profile&&profile.jdk_home)||"";
  let reason="";
  if(buildSubmitting||(activeJob&&!jobDone))reason="Build already running.";
  else if(hasStartedBuild()&&!buildRetryRequested)reason="This build already started. Use Build again to retry.";
  else if(!profile||!selectedProfileSlug)reason="Choose a project first.";
  else if(!synced||!selectedBranch||profile.branch!==selectedBranch)reason="Prepare the selected branch before starting a build.";
  else if(local){
   if(jdkLoading||jdkInstalling||jdkRepairing)reason=jdkInstalling?"Installing Java… wait for it to finish.":"Checking Java…";
   else if(!jdkInspection||jdkLastLoadedSlug!==selectedProfileSlug)reason="Checking Java…";
   else if(!jdkInspection.ok||!jdkInspection.selected)reason="No compatible Java version ready. Open Java settings to install or pick one.";
   else if(projectHasMissingJdkToolchain(jdkInspection))reason="Install the required Java version in Java settings first.";
   else if(selection!==savedSelection||(selection==="custom"&&selectedHome!==savedHome))reason="Save your Java setting change first.";
  }
  if(!reason&&task==="release"&&local&&(!profile.local_keystore_configured||profile.signing_mode!=="local"))
   reason="Set up a signing key in Release signing first.";
  if(!reason&&!local&&!$("workflowSelect").value)reason="Select a GitHub Actions workflow first.";
  if(!reason&&!local&&task==="release"&&profile){
   const releaseRef=(profile.github_release_ref||"main").trim()||"main";
   if(profile.branch!==releaseRef&&!$("allowNonReleaseRef")?.checked)
    reason="GitHub Release builds default to "+releaseRef+". Turn on “Allow Release build on this branch” above to run it here.";
  }
  button.disabled=!!reason;
  button.setAttribute("aria-disabled",String(!!reason));
  button.title=reason||"Start the selected build.";
  const note=$("startBuildReason");
  if(note){
   const hideReason=!reason||buildSubmitting||!!(activeJob&&!jobDone);
   note.textContent=hideReason?"":reason;
   note.classList.toggle("hidden",hideReason);
  }
  applyBuildWorkflowLock();
 }
 function renderJdkSettings(){
  const panel=$("jdkPanel");
  if(!panel)return;
  panel.classList.toggle("hidden",executionMode==="github");
  const inspection=jdkInspection;
  const mode=$("jdkSelection").value||((profile&&profile.jdk_selection)||"auto");
  $("jdkPanel").classList.toggle("jdk-manual",mode==="custom");
  $("jdkOverrideBlock").classList.toggle("hidden",mode!=="custom");
  $("repairJdkManager").classList.toggle("hidden",!jdkManagerMissing);
  const homeSelect=$("jdkHomeSelect");
  const savedHome=(profile&&profile.jdk_home)||"";
  const currentHome=homeSelect.value||savedHome;
  const candidates=inspection&&Array.isArray(inspection.candidates)?inspection.candidates:[];
  homeSelect.innerHTML="";
  const placeholder=document.createElement("option");placeholder.value="";placeholder.textContent="Choose a compatible JDK";homeSelect.append(placeholder);
  candidates.filter(item=>item.healthy&&item.compatible).forEach(item=>{
   const option=document.createElement("option");option.value=item.home;
   option.textContent="Java "+item.version+" · "+item.home;homeSelect.append(option);
  });
  if(currentHome&&[...homeSelect.options].some(option=>option.value===currentHome))homeSelect.value=currentHome;
  else homeSelect.value="";
  syncCustomSelect(homeSelect);syncCustomSelect($("jdkSelection"));
  const jdkOptions=panel.querySelector(".jdk-settings-disclosure");
  if(jdkOptions&&mode==="custom")jdkOptions.open=true;
  if(!inspection){
   if(jdkOptions&&jdkManagerMissing)jdkOptions.open=true;
   $("jdkStatus").textContent=jdkLoading?"Checking…":"Not checked";
   $("jdkDetails").textContent=jdkManagerMissing
    ?"The JDK manager is missing. Use Repair DevConsole JDK tools to restore it from your source checkout."
    :"JDK compatibility will be checked when this step opens.";
   $("saveJdkPreference").classList.add("hidden");
   $("installCompatibleJdk").classList.add("hidden");
   renderBuildAvailability();
   return;
  }
  const project=inspection.project||{};
  const selected=inspection.selected;
  const parts=[];
  if(project.gradle_version)parts.push("Gradle "+project.gradle_version);
  if(project.agp_version)parts.push("AGP "+project.agp_version);
  if(project.minimum_java)parts.push("Min Java "+project.minimum_java);
  if(selected)parts.push("Using Java "+selected.version);
  $("jdkDetails").textContent=parts.join(" · ")||"Java compatibility checked.";
  $("jdkDetails").style.whiteSpace="pre-line";
  const warnings=inspection.warnings||[];
  if(warnings.length)$("jdkDetails").textContent+="\n"+warnings.join("\n");
  if(project.agp_compatibility_unknown)$("jdkDetails").textContent+="\nCould not verify AGP compatibility automatically.";
  const missingToolchain=(inspection.warnings||[]).some(item=>String(item).startsWith("Project toolchain JDK(s) not currently installed:"));
  const needsJdkInstall=!inspection.ok||missingToolchain;
  if(jdkOptions&&(needsJdkInstall||jdkManagerMissing))jdkOptions.open=true;
  if(inspection.ok&&!missingToolchain){
   $("jdkStatus").textContent=mode==="custom"?"Manual":"Java "+selected.version;
   $("jdkStatus").className="pill jdk-status";
  }else{
   $("jdkStatus").textContent=missingToolchain&&inspection.ok?"Java missing":"Unavailable";
   $("jdkStatus").className="pill jdk-status status-result-warning";
   if(!inspection.ok)$("jdkDetails").textContent+="\n"+(inspection.error||"No compatible Java version found.");
  }
  const cannotAutoInstall=!!(project.gradle_agp_conflict||project.agp_compatibility_unknown);
  const savedMode=(profile&&profile.jdk_selection)||"auto";
  const showInstaller=needsJdkInstall&&mode==="auto"&&savedMode==="auto"&&!cannotAutoInstall&&!jdkManagerMissing;
  $("installCompatibleJdk").classList.toggle("hidden",!showInstaller);
  $("installCompatibleJdk").disabled=jdkLoading||jdkInstalling;
  $("installCompatibleJdk").textContent=jdkInstalling?"Installing…":"Install Java";
  const changed=mode!==savedMode||(mode==="custom"&&homeSelect.value!==savedHome);
  $("saveJdkPreference").classList.toggle("hidden",!changed);
  $("saveJdkPreference").disabled=!changed||jdkLoading||(mode==="custom"&&!homeSelect.value);
  $("saveJdkPreference").textContent="Save";
  renderBuildAvailability();
 }
 async function loadJdkSettings(force=false){
  if(!selectedProfileSlug||!profile){renderBuildAvailability();return null;}
  if(jdkLoading){renderBuildAvailability();return null;}
  if(!force&&jdkInspection&&jdkLastLoadedSlug===selectedProfileSlug){renderJdkSettings();return jdkInspection;}
  const expected=selectedProfileSlug;
  jdkLoading=true;$("jdkFeedback").textContent="Checking Java…";
  $("jdkStatus").textContent="Checking…";$("saveJdkPreference").disabled=true;renderBuildAvailability();
  try{
   const data=await api("/api/jdk");
   if(expected!==selectedProfileSlug)return null;
   jdkInspection=data;jdkLastLoadedSlug=expected;jdkManagerMissing=false;
   $("jdkSelection").value=(profile&&profile.jdk_selection)||"auto";
   renderJdkSettings();
   $("jdkFeedback").textContent=data.ok?"Ready.":"Needs attention. Open Java settings.";
   return data;
  }catch(error){
   if(expected===selectedProfileSlug){
    jdkInspection=null;jdkLastLoadedSlug=expected;jdkManagerMissing=error.status===503;
    $("jdkStatus").textContent=jdkManagerMissing?"Tools missing":"Check failed";
    $("jdkDetails").textContent=error.message;
    $("jdkFeedback").textContent=jdkManagerMissing
     ?"Repair Java tools to continue.":"Could not check Java for this project.";
   }
   return null;
  }finally{
   jdkLoading=false;
   if(expected===selectedProfileSlug)renderJdkSettings();else renderBuildAvailability();
  }
 }
 async function repairJdkManager(){
  const button=$("repairJdkManager");button.disabled=true;button.textContent="Repairing…";
  jdkRepairing=true;renderBuildAvailability();
  $("jdkFeedback").textContent="Repairing Java tools…";
  try{
   const result=await api("/api/jdk/repair",{method:"POST",body:"{}"});
   jdkInspection=result;jdkLastLoadedSlug=selectedProfileSlug;jdkManagerMissing=false;
   $("jdkSelection").value=(profile&&profile.jdk_selection)||"auto";
   renderJdkSettings();
   $("jdkFeedback").textContent=result.ok?"Java tools repaired. Ready.":"Java tools repaired. Install Java to continue.";
  }catch(error){
   jdkManagerMissing=error.status===503;
   $("jdkDetails").textContent=error.message;
   $("jdkFeedback").textContent=error.message;
   renderJdkSettings();
  }finally{
   jdkRepairing=false;button.disabled=false;button.textContent="Repair Java tools";
   renderJdkSettings();renderBuildAvailability();
  }
 }
 async function installCompatibleJdk(){
  if(($("jdkSelection").value||"auto")!=="auto")
   throw new Error("Switch Java selection to Automatic first.");
  const accepted=await confirmAction(
   "Install the required Java version from Termux? Uses internet and storage. Your project files stay untouched.",
   "Install Java?","Install"
  );
  if(!accepted)return;
  jdkInstalling=true;$("installCompatibleJdk").disabled=true;renderBuildAvailability();
  $("jdkFeedback").textContent="Installing Java…";
  try{
   const job=await runJobRequest("/api/jdk/install",{},"jdk-install");
   if(job.status!=="completed")
    throw new Error((job.output||"Could not install Java.").slice(-1200));
   jdkInspection=null;jdkLastLoadedSlug="";
   const refreshed=await loadJdkSettings(true);
   const missingToolchain=refreshed&&(refreshed.warnings||[]).some(item=>String(item).startsWith("Project toolchain JDK(s) not currently installed:"));
   if(!refreshed||!refreshed.ok||missingToolchain)
    throw new Error((refreshed&&refreshed.error)||"Install finished, but Java could not be verified.");
   $("jdkFeedback").textContent="Java installed and ready.";
   notify("Java installed.","success");
  }catch(error){
   $("jdkFeedback").textContent=error.message;
   throw error;
  }finally{
   jdkInstalling=false;renderJdkSettings();renderBuildAvailability();
  }
 }
 async function saveJdkPreference(){
  const selection=$("jdkSelection").value||"auto";
  const jdkHome=selection==="custom"?$("jdkHomeSelect").value:"";
  if(selection==="custom"&&!jdkHome)throw new Error("Choose a compatible installed JDK for the manual override.");
  const button=$("saveJdkPreference");button.disabled=true;button.textContent="Saving…";
  $("jdkFeedback").textContent="Validating and saving the project JDK preference…";
  try{
   const result=await api("/api/profile/jdk",{method:"POST",body:JSON.stringify({selection:selection,jdk_home:jdkHome})});
   jdkInspection=result;jdkLastLoadedSlug=selectedProfileSlug;
   if(profile){profile.jdk_selection=selection;profile.jdk_home=jdkHome;}
   renderJdkSettings();renderExecution();
   $("jdkFeedback").textContent=result.ok?"Saved. This project will use "+(result.selected?"Java "+result.selected.version:"automatic compatibility selection")+" for local builds.":"Preference saved, but no compatible JDK is currently available.";
  }finally{
   renderJdkSettings();
  }
 }
 function renderMode(){
  document.querySelectorAll(".mode-choice").forEach(n=>n.classList.toggle("selected",n.querySelector("input").value===executionMode));
  document.querySelector('input[name="executionMode"][value="'+executionMode+'"]').checked=true;
  $("workflowPanel").classList.toggle("hidden",executionMode!=="github");
  $("jdkPanel").classList.toggle("hidden",executionMode==="github");
  $("modeNote").textContent="Online can download missing dependencies. Offline uses cached dependencies.";$("modeNote").classList.toggle("hidden",executionMode==="github");
  if(executionMode!=="github"&&profile&&!jdkInspection&&!jdkLoading)loadJdkSettings().catch(error=>{const feedback=$("jdkFeedback");if(feedback)feedback.textContent=error.message;});
  if(executionMode==="github"&&!workflowsLoaded){workflowsLoaded=true;loadWorkflows();}
  renderBuildAvailability();
 }
 async function loadWorkflows(){
  $("workflowSelect").innerHTML='<option value="">Loading workflows…</option>';
  try{
   const data=await api("/api/workflows");$("workflowSelect").innerHTML="";
   if(!data.available){const opt=document.createElement("option");opt.value="";opt.textContent="Unavailable";$("workflowSelect").append(opt);syncCustomSelect($("workflowSelect"));$("workflowHint").textContent=data.error||"GitHub Actions unavailable.";renderBuildAvailability();return;}
   data.workflows.forEach(w=>{const opt=document.createElement("option");opt.value=w.path;opt.textContent=w.name;$("workflowSelect").append(opt);});syncCustomSelect($("workflowSelect"));$("workflowFilePath").textContent=$("workflowSelect").value||"Select a workflow to see its file path.";
   $("workflowHint").textContent=data.workflows.length?"Choose this project’s build workflow.":"No workflows found.";
   renderBuildAvailability();
  }catch(e){$("workflowHint").textContent=e.message;renderBuildAvailability();}
 }
 function renderReleaseSigning(){
  const panel=$("releaseSigningPanel"),release=$("buildKind").value==="release",local=executionMode!=="github";
  panel.classList.toggle("hidden",!release||!local);
  if(!release||!local){
   renderBuildAvailability();
   return;
  }
  const hasKey=!!(profile&&profile.local_keystore_configured);
  const localMode=!!(profile&&profile.signing_mode==="local");
  if(!hasKey||editingReleaseKey)panel.open=true;
  const showForm=!hasKey||editingReleaseKey;
  $("releaseSigningStatus").textContent=!hasKey?"Setup required":localMode?"Ready":"Key saved";
  $("releaseSigningForm").classList.toggle("hidden",!showForm);
  $("releaseSigningReady").classList.toggle("hidden",showForm);
  if(profile&&profile.local_keystore_alias&&!$("releaseKeyAlias").value)$("releaseKeyAlias").value=profile.local_keystore_alias;
  if(!hasKey){
   $("releaseSigningContext").textContent="Needed for signed Release builds.";
   $("releaseSigningNotice").textContent="Use the original key to update an installed app.";
  }else if(!localMode){
   $("releaseSigningContext").textContent="Key saved. Enable local signing.";
   $("releaseSigningReadyNote").textContent="Key ready. Tap Use this key to sign locally.";
  }else{
   $("releaseSigningContext").textContent="Signing key ready.";
   $("releaseSigningReadyNote").textContent="Ready. Your key stays private on this phone.";
  }
  $("useLocalReleaseSigning").classList.toggle("hidden",!hasKey||localMode);
  $("replaceReleaseKey").classList.toggle("hidden",!hasKey||editingReleaseKey);
  const signerInput=$("expectedSignerFingerprint");
  if(signerInput&&profile){
   const activeSlug=String(profile.slug||"");
   if(signerInput.dataset.profileSlug!==activeSlug){
    signerInput.value=String(profile.expected_signer_sha256||"");
    signerInput.dataset.profileSlug=activeSlug;
    signerInput.dataset.dirty="false";
   }else if(signerInput.dataset.dirty!=="true"){
    signerInput.value=String(profile.expected_signer_sha256||"");
   }
   const pinned=!!profile.expected_signer_configured&&/^[0-9a-f]{64}$/.test(String(profile.expected_signer_sha256||""));
   if(profile.expected_signer_invalid&&$("signerPinPanel"))$("signerPinPanel").open=true;
   $("signerPinStatus").textContent=profile.expected_signer_invalid?"Invalid fingerprint":pinned?"Pinned":"Not pinned";
   $("signerPinStatus").className="pill "+(pinned?"status-result-success":"status-result-warning");
   const history=Array.isArray(profile.signer_rotation_history)?profile.signer_rotation_history:[];
   const historyList=$("signerRotationHistory");historyList.replaceChildren();
   if(!history.length){const empty=document.createElement("li");empty.textContent="No changes yet.";historyList.appendChild(empty);}
   else history.slice(-10).reverse().forEach(entry=>{
    const item=document.createElement("li");
    item.textContent=(entry.at||"Unknown date")+" · "+String(entry.action||"change").replaceAll("_"," ")+" · "+(entry.old_sha256||"none")+" → "+(entry.new_sha256||"cleared");
    historyList.appendChild(item);
   });
  }
  renderBuildAvailability();
 }
 function updateDefaultKeystorePath(){
  const field=$("newReleaseKeyPath");
  if(!field||!profile||!profile.slug)return;
  const previous=field.dataset.defaultProfileSlug||"";
  const previousDefault=previous?"~/keys/devconsole-"+previous+"-release.jks":"~/keys/release-key.jks";
  const nextDefault="~/keys/devconsole-"+profile.slug+"-release.jks";
  if(!field.value.trim()||field.value.trim()===previousDefault||field.value.trim()==="~/keys/release-key.jks"){
   field.value=nextDefault;
  }
  field.dataset.defaultProfileSlug=profile.slug;
 }
 function buildPreferenceKey(slug){return "devconsole.buildTask."+String(slug||"");}
 function readBuildPreference(slug){
  try{const value=localStorage.getItem(buildPreferenceKey(slug));return value==="release"?"release":"build";}catch(_){return "build";}
 }
 function saveBuildPreference(slug,value){
  if(!slug||!["build","release"].includes(value))return;
  try{localStorage.setItem(buildPreferenceKey(slug),value);}catch(_){}
 }
 function renderExecution(){
  if(profile&&profile.slug&&buildPreferenceProfileSlug!==profile.slug){
   buildPreferenceProfileSlug=profile.slug;
   $("buildKind").value=readBuildPreference(profile.slug);
   syncCustomSelect($("buildKind"));
  }
  updateDefaultKeystorePath();
  const validationOption=$("projectValidationOption");
  const validationTasks=String(profile&&profile.gradle_tasks&&profile.gradle_tasks.validate||"").trim();
  const validationInput=$("runProjectValidation");
  if(validationOptionProfileSlug!==selectedProfileSlug){
   validationInput.checked=false;
   validationOptionProfileSlug=selectedProfileSlug;
  }
  if(!validationTasks)validationInput.checked=false;
  validationInput.disabled=!validationTasks;
  $("projectValidationHelp").textContent=validationTasks
   ?"Runs this project’s checks before building."
   :"No checks are configured for this project.";
  validationOption.classList.toggle("hidden",executionMode==="github"||$("buildKind").value==="validate");
  const releaseRef=(profile&&profile.github_release_ref||"main").trim()||"main";
  const currentBranch=profile&&profile.branch?profile.branch:selectedBranch;
  const showOverride=executionMode==="github"&&$("buildKind").value==="release"&&!!profile&&currentBranch!==releaseRef;
  const overrideOption=$("githubReleaseBranchOverrideOption"),overrideInput=$("allowNonReleaseRef");
  const overrideScope=selectedProfileSlug+"|"+currentBranch;
  if(overrideInput&&(!showOverride||releaseBranchOverrideScope!==overrideScope)){
   overrideInput.checked=false;
   releaseBranchOverrideScope=showOverride?overrideScope:"";
  }
  if(overrideOption)overrideOption.classList.toggle("hidden",!showOverride);
  const overrideHelp=$("githubReleaseBranchOverrideHelp");
  if(overrideHelp)overrideHelp.textContent="Default release branch is "+releaseRef+". The workflow still controls signing access.";
  $("executionTitle").textContent=executionLabels[executionMode]+" · "+$("buildKind").selectedOptions[0].textContent;
  $("executionSub").textContent=executionMode==="github"?"Builds on GitHub.":"Uses a separate copy on this phone.";
  $("executionBranch").textContent="Branch: "+(profile?profile.branch:selectedBranch);
  renderJdkSettings();
  renderReleaseSigning();
  renderBuildAvailability();
  // Runtime fields: profile.build_dir and profile.network_mode are the server-side build context.
 }
 async function ensureProjectTrust(task){
  const current=await api("/api/trust");
  if(current.trusted)return current;
  const commit=String(current.commit||"").trim();
  const repository=String(current.repository||"").trim()||"Local project";
  const branch=String(current.branch||"").trim()||"Not prepared";
  const execution=executionMode==="github"
   ?"This runs the project’s workflow on GitHub."
   :"This runs the project’s Gradle code on your phone with Termux permissions. Only continue for code you trust.";
  const target=repository+" · "+branch+(commit?" · "+shortRevision(commit):"");
  const message=execution+"\n\n"+target;
  if(!current.identity)throw new Error(current.reason||"Sync this branch before building.");
  if(!(await confirmAction(message,"Trust this project?","Trust & build")))throw new Error("Build cancelled — project not trusted.");
  const accepted=await api("/api/trust/accept",{method:"POST",body:JSON.stringify({identity:current.identity})});
  if(!accepted.trusted)throw new Error("The project changed before confirmation. Try again.");
  if(profile)profile.project_trust=accepted;
  renderProject();
  return accepted;
 }
 async function startBuild(inputs,rememberSigningCredentials=false){
  if(buildSubmitting||(activeJob&&!jobDone))return null;
  if(hasStartedBuild()&&!buildRetryRequested)throw new Error("This build already started. Use Build again to retry.");
  buildRetryRequested=false;
  buildSubmitting=true;renderBuildAvailability();
  try{
   const task=$("buildKind").value,workflow=$("workflowSelect").value;
   await ensureLatestBranches(executionMode!=="offline");
   if(!synced||!selectedBranch||!profile||profile.branch!==selectedBranch){
    if(profile&&selectedBranch)showStep(3);
    throw new Error("Prepare the selected branch before building.");
   }
   await ensureProjectTrust(task);
   const localSigningConsent=task==="release"&&executionMode!=="github"&&profile&&profile.signing_mode==="local";
   if(localSigningConsent){
    const target=(profile.repo||"Local project")+" · "+profile.branch;
    const accepted=await confirmAction("This lets the project’s Gradle build read your keystore and signing passwords. Only continue for code you trust.\n\n"+target,"Allow signing access?","Allow & build");
    if(!accepted)throw new Error("Release build cancelled.");
   }
   if(executionMode!=="github"){
    const inspection=await loadJdkSettings(!jdkInspection||jdkLastLoadedSlug!==selectedProfileSlug);
    if(!inspection||!inspection.ok)throw new Error((inspection&&inspection.error)||"No compatible Java version is ready. Open Java settings.");
    const missingToolchain=projectHasMissingJdkToolchain(inspection);
    if(missingToolchain)throw new Error("Install the required Java version in Java settings before building.");
    const selectedMode=$("jdkSelection").value||"auto",savedMode=(profile&&profile.jdk_selection)||"auto";
    const selectedHome=selectedMode==="custom"?$("jdkHomeSelect").value:"";
    if(selectedMode!==savedMode||(selectedMode==="custom"&&selectedHome!==(profile.jdk_home||"")))
     throw new Error("Save your Java setting change before building.");
   }
    if(executionMode==="github"&&!workflow)throw new Error("Select a GitHub Actions workflow.");
   const allowNonReleaseRef=task==="release"&&executionMode==="github"&&!!$("allowNonReleaseRef")?.checked;
   if(task==="release"&&executionMode==="github"&&profile){
    const releaseRef=(profile.github_release_ref||"main").trim()||"main";
    if(profile.branch!==releaseRef){
     if(!allowNonReleaseRef)throw new Error("Select "+releaseRef+" or enable “Allow Release build on this branch”.");
     const accepted=await confirmAction("Build a signed Release on "+profile.branch+" instead of "+releaseRef+"?\n\nYour GitHub workflow still controls whether this branch can access signing secrets.","Allow Release on this branch?","Continue");
     if(!accepted)throw new Error("Build cancelled.");
    }
   }
   if(executionMode!=="github"&&task==="release"&&(!profile.local_keystore_configured||profile.signing_mode!=="local"))throw new Error("Set up and enable a signing key before building a Release APK.");
   const runValidation=executionMode!=="github"&&task!=="validate"&&$("runProjectValidation").checked;
   if(runValidation){
    const validationTasks=String(profile&&profile.gradle_tasks&&profile.gradle_tasks.validate||"").trim();
    if(!validationTasks)throw new Error("No project validation tasks are configured. Set GRADLE_VALIDATE_TASKS in this project's profile before enabling pre-build validation.");
   }
   $("viewResult").disabled=true;$("viewResult").textContent="Build running…";
   try{
    if(task==="build"||task==="release"){lastBuildTask=task;saveBuildPreference(selectedProfileSlug,task);}
    const job=await runJobRequest("/api/build",{task:task,mode:executionMode,branch:profile.branch,workflow:workflow,inputs:inputs||[],signing_consent:!!localSigningConsent,remember_signing_credentials:!!rememberSigningCredentials,allow_non_release_ref:allowNonReleaseRef,run_validation:runValidation},"build");
    if(job.status==="missing")return job;
    if(task==="release"&&executionMode!=="github"&&profile){
     profile.remembered_signing_credentials=!(inputs&&inputs.length===2&&!rememberSigningCredentials);
    }
    $("progressTitle").textContent=job.status==="completed"?"Build completed":job.status==="cancelled"?"Build cancelled":job.status==="failed"?"Build failed":"Build ended · "+job.status;
    $("viewResult").disabled=false;return job;
   }catch(error){
    if(!activeJob){
     const previousBuildId=rememberedBuildJob();
     const submissionOutcomeUnknown=!Number.isInteger(error.status)||error.status>=500;
     if(previousBuildId){lastBuildJobId=previousBuildId;lastJobId=previousBuildId;lastJobPurpose="build";lastBuildStatus="failed";jobDone=true;}
     else if(submissionOutcomeUnknown){lastJobId="";lastBuildStatus="unknown";jobDone=false;buildWorkflowLocked=true;}
     else{lastJobId="";lastBuildStatus="";jobDone=false;buildWorkflowLocked=false;}
     $("progressTitle").textContent=previousBuildId?"Retry was not accepted":submissionOutcomeUnknown?"Build submission status unknown":"Build was not started";
     $("progressStatus").textContent=previousBuildId?"Not started":submissionOutcomeUnknown?"Unknown":"Not started";
     $("progressStatus").classList.remove("status-success","status-warning");
     $("progressStatus").classList.add(submissionOutcomeUnknown?"status-warning":"status-danger");
     $("currentTask").textContent=submissionOutcomeUnknown?"Checking whether the server accepted the build":"Submission failed";$("elapsed").textContent="00:00";
     $("lastOutput").textContent="—";$("exitCode").textContent="—";
     $("buildLog").textContent=(submissionOutcomeUnknown?"The dashboard could not confirm whether the server accepted this build. Do not start another build until its state is checked.\n\n":"The new build could not be started.\n\n")+error.message;
     $("quietNotice").textContent=submissionOutcomeUnknown?"Build submission is uncertain. The workflow remains locked to prevent a duplicate build.":previousBuildId?"No retry was accepted. The previous build remains available; retry the same workflow.":"No build was accepted. Correct the issue and try again.";
     $("cancelBuild").disabled=true;$("viewResult").disabled=!previousBuildId;
     applyBuildWorkflowLock();
    }
    throw error;
   }
  }finally{
   buildSubmitting=false;
   renderBuildAvailability();
  }
 }
 async function cancelBuild(){
  if(!activeJob)return;$("cancelBuild").disabled=true;
  try{await api("/api/jobs/"+encodeURIComponent(activeJob)+"/cancel",{method:"POST",body:"{}"});$("progressTitle").textContent=lastJobPurpose==="validate"?"Cancelling checks…":"Cancellation requested…";}
  catch(e){$("quietNotice").textContent=e.message;$("cancelBuild").disabled=false;}
 }
 function renderArtifactActions(){
  const artifacts=Array.isArray(lastBuildArtifacts)?lastBuildArtifacts:[];
  const entries=[
   {kind:"debug",label:"Debug APK",profileArtifact:profile&&profile.debug_apk,button:"copyDebug",hint:"debugCopyHint",pathRow:"debugArtifactDetails",pathText:"debugPath",pathButton:"copyDebugPath"},
   {kind:"release",label:"Release APK",profileArtifact:profile&&profile.release_apk,button:"copyRelease",hint:"releaseCopyHint",pathRow:"releaseArtifactDetails",pathText:"releasePath",pathButton:"copyReleasePath"},
   {kind:"aab",label:"Release AAB",profileArtifact:profile&&profile.release_aab,button:"downloadAab",hint:"aabCopyHint",pathRow:"aabArtifactDetails",pathText:"aabPath",pathButton:"copyAabPath"}
  ];
  let readyCount=0;
  for(const item of entries){
   const recordIndex=artifacts.findIndex(record=>record&&record.label===item.label&&
    typeof record.filename==="string"&&typeof record.relative_path==="string"&&
    Number.isFinite(Number(record.size_bytes)));
   const record=recordIndex>=0?artifacts[recordIndex]:null;
   const validationState=record&&record.validation_state?String(record.validation_state):"not_verified";
   const validationAllowed=item.kind==="debug"
    ?["structurally_valid","signature_valid","fully_validated"].includes(validationState)
    :["signature_valid","fully_validated"].includes(validationState);
   const ready=lastBuildStatus==="completed"&&!!record&&validationAllowed;
   const card=$(item.kind+"ArtifactCard"),button=$(item.button),hint=$(item.hint);
   if(card)card.classList.toggle("hidden",!ready);
   const status=$(item.kind+"ArtifactStatus"),meta=$(item.kind+"ArtifactMeta");
   const fullPath=ready&&item.profileArtifact&&typeof item.profileArtifact.path==="string"
    ?item.profileArtifact.path
    :ready&&profile&&profile.build_dir?String(profile.build_dir).replace(/[\\/]+$/,"")+"/"+record.relative_path:"";
   const pathRow=$(item.pathRow),pathButton=$(item.pathButton);
   if(pathRow){pathRow.classList.toggle("hidden",!ready||!fullPath);pathRow.open=false;}
   if(pathButton)pathButton.disabled=!ready||!fullPath;
   const pathText=$(item.pathText);if(pathText)pathText.textContent=fullPath||"Not available";
   if(button){
    button.disabled=!ready;
    button.classList.toggle("green",ready);
    button.classList.toggle("secondary",!ready);
    button.classList.remove("ghost");
   }
   if(status){
    status.textContent=ready?"Ready":"Not built";
    status.classList.remove("status-result-success","status-result-warning");
    status.classList.add(ready?"status-result-success":"status-result-warning");
   }
   if(meta)meta.textContent=record
    ?record.filename+" · "+formatBytes(Number(record.size_bytes)||0)+" · "+friendlyValidationLabel(validationState)+
     ((record.validation&&record.validation.version_name)||(record.validation&&record.validation.version_code)
      ?" · "+[record.validation.version_name,record.validation.version_code].filter(Boolean).join(" / "):"")
    :(item.kind==="aab"?"Build a Release AAB to download":"Build this variant to generate an APK");
   if(!ready){
    hint.textContent=record
     ?"Not ready ("+friendlyValidationLabel(validationState)+"). "+((record.validation&&record.validation.missing_tools||[]).join(", ")||"Rebuild to verify.")
     :lastBuildStatus==="completed"
      ?"Not produced by this build."
      :"Available after a successful build.";
    hint.className="artifact-action-hint missing";
   }else if(item.kind==="aab"){
    hint.textContent="Ready for Play Console. AAB files cannot be installed directly.";
    hint.className="artifact-action-hint ready";
   }else if(deviceReadiness&&!deviceReadiness.downloads_ready){
    hint.textContent="Enable Downloads access in Device readiness to export.";
    hint.className="artifact-action-hint warning";
   }else if(deviceReadiness&&deviceReadiness.downloads_ready){
    hint.textContent="Ready to save to Downloads or install.";
    hint.className="artifact-action-hint ready";
   }else{
    hint.textContent="Ready to save to Downloads.";
    hint.className="artifact-action-hint ready";
   }
   if(ready)readyCount++;
  }
  const remoteCompleted=lastBuildStatus==="completed"&&!!lastBuildRemoteUrl;
  $("artifactOverviewStatus").textContent=remoteCompleted?"GitHub Actions":readyCount?readyCount+" ready":"None";
  $("artifactOverview").textContent=remoteCompleted
   ?"Built on GitHub Actions. Open the run below."
   :readyCount>0?"From your latest build."
   :lastBuildStatus==="failed"||lastBuildStatus==="cancelled"||lastBuildStatus==="interrupted"
    ?(lastJobPurpose==="validate"?"Extra checks stopped before building. Earlier files stay in Build history.":"This build didn’t finish. Earlier files stay in Build history.")
    :lastBuildStatus==="completed"?"Build finished with no APK or AAB."
    :"No files yet.";
  return readyCount;
 }
  function setInstallFeedbackTone(tone){
  const node=$("installFeedback");node.classList.remove("ok","warn");if(tone)node.classList.add(tone);
 }
 function setArtifactCopyFeedback(kind,message,tone){
  const hint=$(kind==="release"?"releaseCopyHint":"debugCopyHint");
  hint.textContent=message;hint.className="artifact-action-hint "+tone;
 }
 function renderResult(){
  const isValidate=lastJobPurpose==="validate";
  const status=isBuildWorkflowPurpose(lastJobPurpose)?lastBuildStatus:"";
  const success=status==="completed";
  const remoteRunUrl=safeGitHubRunUrl(lastBuildRemoteUrl);
  const remoteCard=$("githubResultCard"),remoteLink=$("githubResultUrl");
  remoteCard.classList.toggle("hidden",!remoteRunUrl||!success);
  if(remoteRunUrl){remoteLink.href=remoteRunUrl;remoteLink.textContent="Open matching workflow run";}
  else remoteLink.removeAttribute("href");
  $("resultHeading").textContent=isValidate?(status==="cancelled"?"Checks cancelled":status==="failed"?"Checks failed":success?"Checks completed":"Build result"):(success?"Build completed":status==="cancelled"?"Build cancelled":status==="failed"?"Build failed":"Build result");
  $("resultHeading").classList.remove("result-heading-success","result-heading-danger","result-heading-warning");
  $("resultHeading").classList.add(success?"result-heading-success":status==="failed"?"result-heading-danger":"result-heading-warning");
  $("resultSummary").textContent=isValidate?(success?"Extra checks completed successfully.":status==="cancelled"?"Extra checks were cancelled, so the build did not run. See the log below for what finished.":"Extra checks failed, so the build did not run. See the log below for what went wrong."):(success?"Checking available files…":status==="cancelled"?"See the log below for what finished.":status==="failed"?"See the log below for what went wrong.":"Start a build to see results and APKs.");
  $("resultStatus").textContent=status?friendlyStatus(status):"No build run";
  const resultTone=success?"status-result-success":status==="failed"?"status-result-danger":"status-result-warning";
  $("resultStatus").classList.remove("status-result-success","status-result-danger","status-result-warning");$("resultStatus").classList.add(resultTone);
  $("resultExit").textContent=$("exitCode").textContent;$("resultElapsed").textContent=$("elapsed").textContent;
  $("resultBranch").textContent=profile?profile.branch:"—";
  $("resultCommit").textContent=profile?shortRevision(profile.build_head||profile.build_commit):"—";
  $("resultCommitFull").textContent=profile?(profile.build_head||profile.build_commit||"Not available"):"Not available";
  $("debugPath").textContent=profile&&profile.debug_apk?profile.debug_apk.path:"Not configured";
  $("releasePath").textContent=profile&&profile.release_apk?profile.release_apk.path:"Not configured";
  $("installDebug").disabled=!(profile&&profile.debug_apk&&profile.debug_apk.exists);
  $("installRelease").disabled=!(profile&&profile.release_apk&&profile.release_apk.exists);
  $("installDiagnostics").classList.add("hidden");$("installFeedback").classList.add("hidden");
  const availableCount=renderArtifactActions();
  const primary=$("artifactPrimaryGrid"),secondary=$("otherArtifactGrid"),other=$("otherArtifactDetails");
  const debugCard=$("debugArtifactCard"),releaseCard=$("releaseArtifactCard"),aabCard=$("aabArtifactCard");
  const releaseWasBuilt=lastBuildTask==="release";
  if(releaseWasBuilt){primary.append(releaseCard,aabCard);secondary.append(debugCard);}
  else{primary.append(debugCard);secondary.append(releaseCard,aabCard);}
  other.open=false;
  other.classList.toggle("hidden",secondary.children.length===0);
  $("artifactPrimaryLabel").textContent=releaseWasBuilt?"Release artifacts":"Debug artifacts";

  if(success)$("resultSummary").textContent=remoteRunUrl
   ?"Open the GitHub Actions run below."
   :availableCount===0?"See the log below for details."
   :"Your files are ready below.";
  $("resultLog").textContent=lastLog||"No logs for this operation.";
  const lines=String(lastLog||"").split(/\r?\n/).filter(Boolean).length;
  $("resultLogMeta").textContent=lines?lines+(lines===1?" line":" lines")+" · saved locally":"No log output";
  $("resultLogState").textContent=lastLog?"Saved":"No log";
 }
 async function runInstall(action){
  lastInstallAction=action;
  const button=action==="installrelease"?$("installRelease"):$("installDebug");
  const artifact=action==="installrelease"?profile.release_apk:profile.debug_apk;
  const label=action==="installrelease"?"Release APK":"Debug APK";
  if(!artifact||!artifact.exists)throw new Error(label+" is not available yet.");
  button.disabled=true;$("installFeedback").classList.remove("hidden");$("installDiagnostics").classList.remove("hidden");setInstallFeedbackTone(null);
  $("installFeedback").textContent="Opening Android installer for "+label+"…";
  $("installLog").textContent="Starting installer…";
  try{
   beginOperation("install","Opening Android Package Installer for "+label,"Requesting installer…");
   let started;
   try{started=await api("/api/action",{method:"POST",body:JSON.stringify({action:action,inputs:[],confirmed:true})});}
   catch(error){operationFailure(error.message,false,"install");throw error;}
   const job=await pollJob(started.job_id,"install");
   if(job.status!=="completed"){
    setInstallFeedbackTone("warn");$("installFeedback").textContent="Could not open the installer. See Transfer log.";
    $("installLog").textContent=(job.output||"Installer failed to open.").slice(-1800);return;
   }
   setInstallFeedbackTone("ok");$("installFeedback").textContent="Installer opened. Finish installing in Android.";
   $("installLog").textContent=(job.output||"Installer requested.")+"\n\nIf it didn’t open, save the APK to Downloads and tap it there.";
  }catch(error){setInstallFeedbackTone("warn");$("installFeedback").textContent="Could not open the installer. See Transfer log.";$("installLog").textContent=error.message;}
  finally{button.disabled=!(artifact&&artifact.exists);}
 }
 async function copyApk(kind){
  const release=kind==="release",action=release?"copyrelease":"copydebug";
  const artifact=release?profile.release_apk:profile.debug_apk;
  const button=release?$("copyRelease"):$("copyDebug");
  const label=release?"Release APK":"Debug APK";
  if(!artifact||!artifact.exists){notify(label+" is not available yet.","warning");return;}
  lastCopyAction=action;button.disabled=true;
  $("installFeedback").classList.remove("hidden");$("installDiagnostics").classList.remove("hidden");setInstallFeedbackTone(null);
  $("installFeedback").textContent="Saving "+label+" to Downloads…";
  $("installLog").textContent="Saving a copy to Downloads. Original stays untouched.";
  try{
   const result=await startAction(action,[],label,true,"copy");
   if(result.status==="completed"){
    setInstallFeedbackTone("ok");$("installFeedback").textContent=label+" saved to Downloads.";
    $("installLog").textContent=result.output||"Saved.";await refreshDeviceReadiness().catch(()=>{});
    setArtifactCopyFeedback(kind,"Saved to Downloads.","ready");
   }
  }catch(error){
   setInstallFeedbackTone("warn");$("installFeedback").textContent="Could not save "+label+" to Downloads. See Transfer log.";
   setArtifactCopyFeedback(kind,"Save failed. See Transfer log.","warning");$("installLog").textContent=error.message;
  }finally{button.disabled=!(artifact&&artifact.exists);}
 }
 async function downloadCurrentArtifact(label,button){
  const index=lastBuildArtifacts.findIndex(record=>record&&record.label===label&&
   typeof record.filename==="string"&&typeof record.relative_path==="string");
  if(lastBuildStatus!=="completed"||!lastBuildJobId||index<0)
   throw new Error(label+" is not available from the latest successful build.");
  if(lastBuildRemoteUrl)
   throw new Error("Open the GitHub Actions run to download this file.");
  const record=lastBuildArtifacts[index],previousDisabled=button.disabled;
  button.disabled=true;
  try{
   const response=await fetch("/api/history/"+encodeURIComponent(lastBuildJobId)+"/artifacts/"+index,{
    method:"GET",headers:{"X-DevConsole-Token":token},cache:"no-store"
   });
   if(!response.ok){
    let message="Could not download "+label+".";
    try{const payload=await response.json();if(payload&&payload.error)message=payload.error;}catch(_){}
    throw new Error(message);
   }
   const blob=await response.blob();
   if(!blob.size)throw new Error("The downloaded "+label+" was empty.");
   const objectUrl=URL.createObjectURL(blob),anchor=document.createElement("a");
   anchor.href=objectUrl;anchor.download=record.filename;anchor.rel="noopener";
   document.body.append(anchor);anchor.click();anchor.remove();
   window.setTimeout(()=>URL.revokeObjectURL(objectUrl),1500);
   notify(label+" download started.","success");
  }finally{button.disabled=previousDisabled;}
 }
 async function fetchFullLogs(){
  const buildLogId=lastBuildJobId||(isBuildWorkflowPurpose(lastJobPurpose)?lastJobId:"");
  if(buildLogId){
   try{return await api("/api/jobs/"+encodeURIComponent(buildLogId)+"/log",{raw:true});}
   catch(e){console.warn("Could not retrieve complete saved build log; using visible output.",e);}
  }
  return lastLog||$("resultLog").textContent;
 }
 async function copyLogs(){
  const content=await fetchFullLogs();
  await copyText(content);notify("Logs copied.","success");
 }
 async function shareLogs(){
  const content=await fetchFullLogs();
  try{
   const file=new File([content],"devconsole-build.log",{type:"text/plain"});
   if(navigator.share&&navigator.canShare&&navigator.canShare({files:[file]}))await navigator.share({files:[file],title:"DevConsole build logs"});
   else {const blob=new Blob([content],{type:"text/plain"});const url=URL.createObjectURL(blob),a=document.createElement("a");a.href=url;a.download="devconsole-build.log";a.click();URL.revokeObjectURL(url);}
  }catch(e){if(e.name!=="AbortError")notify(e.message);}
 }
const DEVCONSOLE_UPDATE_TRACK = "main";
  function branchCommitDate(value){
   if(value===null||value===undefined||value==="")return null;
   const numeric=typeof value==="number"?value:
    (typeof value==="string"&&/^\d+(?:\.\d+)?$/.test(value.trim())?Number(value):NaN);
   if(Number.isFinite(numeric)&&numeric<=0)return null;
   const date=new Date(Number.isFinite(numeric)?(numeric<1e12?numeric*1000:numeric):value);
   return Number.isNaN(date.getTime())?null:date;
  }
  function branchUpdatedLabel(value){
   const date=branchCommitDate(value);if(!date)return "Last updated timestamp unavailable";
   const exact=new Intl.DateTimeFormat(undefined,{dateStyle:"medium",timeStyle:"medium"}).format(date);
   const elapsed=Math.max(0,Date.now()-date.getTime());let relative="";
   if(elapsed<3600000)relative=Math.max(1,Math.round(elapsed/60000))+"m ago";
   else if(elapsed<86400000)relative=Math.round(elapsed/3600000)+"h ago";
   else if(elapsed<604800000)relative=Math.round(elapsed/86400000)+"d ago";
   return "Last updated "+exact+(relative?" · "+relative:"");
  }
  function closeSourceBranchMenu(restoreFocus){
   const menu=$("updateBranchMenu"),trigger=$("updateBranch");
   if(!menu||menu.classList.contains("hidden"))return;
   menu.classList.add("hidden");trigger.setAttribute("aria-expanded","false");
   $("studioUpdates").classList.remove("branch-menu-open");
   if(restoreFocus)trigger.focus();
  }
  function openSourceBranchMenu(){
   const menu=$("updateBranchMenu"),trigger=$("updateBranch");
   if(trigger.disabled)return;
   $("studioUpdates").classList.add("branch-menu-open");
   menu.classList.remove("hidden");trigger.setAttribute("aria-expanded","true");
   const selected=menu.querySelector('[aria-checked="true"]')||menu.querySelector("[data-branch]");
   if(selected)selected.focus();
  }
  function updateSourceBranchTrigger(){
   const selected=sourceBranches.find(item=>item.name===selectedSourceBranch);
   $("updateBranchLabel").textContent=selectedSourceBranch||"Choose a branch";
   $("updateBranchLabel").title=selectedSourceBranch||"Choose a branch";
   $("updateBranch").setAttribute("aria-label","DevConsole source branch: "+(selectedSourceBranch||"Choose a branch"));
   $("updateBranchSubtext").textContent=selectedSourceBranch===DEVCONSOLE_UPDATE_TRACK?"Automatic update track":selected&&selected.installed?"Installed DevConsole source":"Switch DevConsole source";
   $("updateBranchMeta").textContent=selected?branchUpdatedLabel(selected.last_commit_at):"Last updated —";
   $("updateBranchCount").textContent=sourceBranches.length+" "+(sourceBranches.length===1?"branch":"branches");
   $("updateBranchOptions").querySelectorAll("[data-branch]").forEach(button=>{
    const active=button.dataset.branch===selectedSourceBranch;
    button.setAttribute("aria-checked",active?"true":"false");button.classList.toggle("selected",active);
   });
  }
  function renderSourceBranchOptions(){
   const list=$("updateBranchOptions");list.replaceChildren();
   sourceBranches.forEach(item=>{
    const option=document.createElement("button");option.type="button";option.className="branch-option";
    option.dataset.branch=item.name;option.setAttribute("role","menuitemradio");
    option.setAttribute("aria-checked",item.name===selectedSourceBranch?"true":"false");
    const top=document.createElement("span");top.className="branch-option-top";
    const name=document.createElement("strong");name.className="branch-option-name";name.textContent=item.name;top.appendChild(name);
    if(item.installed){const badge=document.createElement("span");badge.className="branch-installed-badge";badge.textContent="Installed";top.appendChild(badge);}
    const date=document.createElement("time");date.className="branch-option-date";
    const committedAt=branchCommitDate(item.last_commit_at);
    if(committedAt){date.dateTime=committedAt.toISOString();date.title="Commit timestamp (UTC): "+committedAt.toISOString();}
    date.textContent=branchUpdatedLabel(item.last_commit_at);
    const message=document.createElement("span");message.className="branch-option-message";message.textContent=item.message||"No commit summary";
    option.append(top,date,message);
    option.addEventListener("click",()=>{
     selectedSourceBranch=item.name;updateSourceBranchTrigger();closeSourceBranchMenu(true);
     updateCommit="";checkedUpdateBranch="";$("applyUpdate").classList.add("hidden");checkUpdates(true);
    });
    option.addEventListener("keydown",event=>{
     if(event.key!=="ArrowDown"&&event.key!=="ArrowUp")return;
     event.preventDefault();const choices=[...list.querySelectorAll("[data-branch]")];
     const index=choices.indexOf(option),next=(index+(event.key==="ArrowDown"?1:-1)+choices.length)%choices.length;
     choices[next].focus();
    });
    list.appendChild(option);
   });
  }
  async function refreshUpdateBranchList(preserveSelection=true){
   const trigger=$("updateBranch"),previous=selectedSourceBranch;
   trigger.disabled=true;
   try{
    const data=await api("/api/update-branches");
    if(!data.ok)throw new Error(data.error||"Could not list DevConsole source branches.");
    installedUpdateBranch=data.installed_branch||"main";
    sourceBranches=Array.isArray(data.branches)?data.branches.slice():[];
    if(!sourceBranches.some(item=>item.name===installedUpdateBranch)){
     sourceBranches.unshift({name:installedUpdateBranch,installed:true,last_commit_at:"",message:""});
    }
    const previousStillAvailable=preserveSelection&&previous&&sourceBranches.some(item=>item.name===previous);
    const defaultTrackAvailable=sourceBranches.some(item=>item.name===DEVCONSOLE_UPDATE_TRACK);
    selectedSourceBranch=previousStillAvailable?previous:defaultTrackAvailable?DEVCONSOLE_UPDATE_TRACK:installedUpdateBranch;
    renderSourceBranchOptions();updateSourceBranchTrigger();
    return {selectedBranch:selectedSourceBranch,selectionChanged:!!(previous&&previous!==selectedSourceBranch)};
   }finally{
    trigger.disabled=sourceBranches.length===0;
   }
  }
  async function checkUpdates(manual){
   let refreshFailed=false,selectionChanged=false;
    $("updateTechnicalDetails").classList.add("hidden");
   $("checkUpdates").disabled=true;
   try{
    if(manual){
     $("updateText").textContent="Refreshing source branches from GitHub…";
     try{const refreshed=await refreshUpdateBranchList(true);selectionChanged=refreshed.selectionChanged;}
     catch(error){refreshFailed=true;throw error;}
    }
    const selectedBranch=selectedSourceBranch;
    if(!selectedBranch){
     updateCommit="";checkedUpdateBranch="";$("applyUpdate").classList.add("hidden");
     $("updateText").textContent="Source branch list unavailable. Tap Check to retry loading branches.";return;
    }
    $("updateText").textContent="Checking "+selectedBranch+" on GitHub…";
    const data=await api("/api/update-check?branch="+encodeURIComponent(selectedBranch));
    if(!data.ok)throw new Error(data.error||"The update service returned an unavailable response.");
    installedUpdateBranch=data.installed_branch||installedUpdateBranch||"main";
    checkedUpdateBranch=data.branch;updateCommit=data.latest_sha;
    const automaticTrack=data.branch===DEVCONSOLE_UPDATE_TRACK;
    const branchSwitch=!!data.branch_switch,switching=branchSwitch&&!automaticTrack,technical=$("updateTechnicalDetails");
    $("updateTechnicalText").textContent=branchSwitch?"Installed: "+installedUpdateBranch+" · "+(data.installed_short||"unavailable")+" → "+data.branch+" · "+(data.latest_short||"unavailable"):"Installed and latest: "+data.branch+" · revision "+(data.latest_short||"unavailable");
    if(data.update_available){
     $("updateText").textContent=automaticTrack?"Update available":switching?"Switch to "+data.branch+"?":"Update available for "+data.branch;
     if(selectionChanged)$("updateText").textContent="Previous branch removed. "+$("updateText").textContent;
     $("applyUpdate").textContent=switching?"Switch & update":"Update";$("applyUpdate").classList.remove("hidden");
    }else{
     $("updateText").textContent=automaticTrack?"Up to date":"Up to date on "+data.branch;
     if(selectionChanged)$("updateText").textContent="Previous branch removed. "+$("updateText").textContent;
     $("applyUpdate").classList.add("hidden");
    }
   }catch(error){
    updateCommit="";checkedUpdateBranch="";$("applyUpdate").classList.add("hidden");
    $("updateTechnicalDetails").classList.remove("hidden");$("updateTechnicalText").textContent=error.message;
    $("updateText").textContent=refreshFailed?"Could not load branches.":"Could not check updates.";
   }finally{$("checkUpdates").disabled=false;$("updateBranch").disabled=sourceBranches.length===0;}
  }
 async function loadUpdateBranches(){
   const trigger=$("updateBranch");trigger.disabled=true;$("updateBranchLabel").textContent="Loading branches…";
   $("updateBranchSubtext").textContent="Reading private repository";$("updateBranchMeta").textContent="Loading last-updated dates…";
   try{
    await refreshUpdateBranchList(false);
    await checkUpdates(false);
   }catch(e){
    sourceBranches=[];selectedSourceBranch="";$("updateBranchLabel").textContent="Branches unavailable";
    $("updateBranchSubtext").textContent="Tap Check to retry";$("updateBranchMeta").textContent="Last updated unavailable";
    $("updateBranchCount").textContent="Unavailable";$("updateBranchOptions").replaceChildren();trigger.disabled=true;
    updateCommit="";checkedUpdateBranch="";$("applyUpdate").classList.add("hidden");
    $("updateTechnicalDetails").classList.remove("hidden");$("updateTechnicalText").textContent=e.message;$("updateText").textContent="Updates unavailable. Tap Check to retry.";
   }
  }
  async function applyUpdate(){
   const target=checkedUpdateBranch||selectedSourceBranch,source=installedUpdateBranch||"current";
   if(!updateCommit||!target)return;
   const automaticTrack=target===DEVCONSOLE_UPDATE_TRACK;
   const switching=target!==source&&!automaticTrack;
   const message=switching
    ?"Switch DevConsole from "+source+" to "+target+"? Your projects, keys and builds stay untouched."
    :"Update DevConsole from "+target+"? Your projects, keys and builds stay untouched.";
   if(!(await confirmAction(message,switching?"Switch source?":"Install update?",switching?"Switch & update":"Update")))return;
   let restartPending=false;
   $("applyUpdate").disabled=true;$("checkUpdates").disabled=true;$("updateBranch").disabled=true;closeSourceBranchMenu(false);
   try{
    beginOperation("studio-update",switching?"Switching to "+target:"Updating DevConsole","Starting update…");
    let started;try{started=await postWithQueue("/api/update",{branch:target,commit_sha:updateCommit},"DevConsole update");}
    catch(error){operationFailure(error.message,false,"studio-update");throw error;}
    const job=await pollJob(started.job_id,"studio-update");
    if(job.status==="completed"){
     restartPending=true;
     $("updateText").textContent="Updated. Restarting Studio…";
     setTimeout(()=>location.reload(),2500);
    }else notify((job.output||"Update failed.").slice(-1200));
   }catch(e){notify(e.message);}
   finally{
    if(!restartPending){$("applyUpdate").disabled=false;$("checkUpdates").disabled=false;$("updateBranch").disabled=false;}
   }
  }
 async function configureKeystore(){
  const file=$("releaseKeystoreFile").files[0],alias=$("releaseKeyAlias").value.trim(),password=$("releaseKeystorePassword").value;
  if(!file||!alias||!password)throw new Error("Choose a keystore file and enter its alias and password.");
  $("configureReleaseKey").disabled=true;
  $("releaseSigningFeedback").textContent="Checking signing key…";
  try{
   const uploaded=await api("/api/keystore-upload",{method:"POST",headers:{"Content-Type":"application/octet-stream","X-File-Name":encodeURIComponent(file.name)},body:file});
   await startAction("localkey",[uploaded.path,alias,password],"Checking signing key");
   await startAction("signmode",["local"],"Enabling local signing");
   editingReleaseKey=false;
   await refreshState();renderExecution();
   $("releaseSigningFeedback").textContent="Signing key saved. Passwords are not stored.";
  }finally{
   $("releaseKeystorePassword").value="";$("releaseKeystoreFile").value="";
   $("configureReleaseKey").disabled=false;
  }
 }

 async function createNewReleaseKeystore(){
  const path=$("newReleaseKeyPath").value.trim(),alias=$("newReleaseKeyAlias").value.trim();
  const validityYears=Number($("newReleaseKeyValidity").value);
  const validityDays=String(Math.round(validityYears*365));
  const first=$("newReleaseFirstName").value.trim(),last=$("newReleaseLastName").value.trim();
  const unit=$("newReleaseUnit").value.trim(),organization=$("newReleaseOrganization").value.trim();
  const city=$("newReleaseCity").value.trim(),state=$("newReleaseState").value.trim(),country=$("newReleaseCountry").value.trim().toUpperCase();
  const store=$("newReleaseStorePassword").value;
  const storeConfirm=$("newReleaseStorePasswordConfirm").value;
  const key=store,keyConfirm=storeConfirm;
  const certificateFields=[first,last,unit,organization,city,state];
  if(!path||!alias||!first||!last||!store||!storeConfirm)
   throw new Error("Fill in the path, alias, first and last name, and password.");
  if(!/^[A-Za-z0-9_.-]{1,128}$/.test(alias))throw new Error("Use letters, numbers, dots, underscores or hyphens for the key alias.");
  if(!/^(~\/|\/|[A-Za-z0-9_.-])/.test(path)||!/[.]((jks)|(keystore))$/i.test(path))throw new Error("Enter a valid .jks or .keystore file path.");
  if(!Number.isInteger(validityYears)||validityYears<1||validityYears>100)throw new Error("Validity must be between 1 and 100 years.");
  if(country&&!/^[A-Z]{2}$/.test(country))throw new Error("Use a two-letter country code (for example IN or US).");
  if(certificateFields.some(value=>value.length>128||/[,+=<>#;"\\]/.test(value)))throw new Error("Name and location fields cannot exceed 128 characters or include , + = < > # ; \" \\.");
  if(store.length<6)throw new Error("Password must be at least 6 characters.");
  if(store!==storeConfirm)throw new Error("Passwords do not match.");
  const replacementWarning=editingReleaseKey
   ?"Replaces the signing key for this project only. The old file stays, but a new key cannot normally update apps signed with the old key."
   :"Creates a new signing key for this project only. It cannot normally update an app signed with another key.";
  if(!await confirmAction(replacementWarning+" Continue?","Create new signing key",editingReleaseKey?"Replace key":"Create key"))return;
  const button=$("createReleaseKey");button.disabled=true;
  $("createReleaseKeyFeedback").textContent="Creating signing key…";
  try{
   const inputs=[path,alias,validityDays,first,last,unit,organization,city,state,country,store,key,...(editingReleaseKey?["replace"]:[])];
   await startAction("createkey",inputs,"Creating signing key");
   $("releaseKeyAlias").value=alias;editingReleaseKey=false;
   renderExecution();
   $("createReleaseKeyFeedback").textContent="Signing key created. Passwords were not stored.";
  }finally{
   $("newReleaseStorePassword").value="";$("newReleaseStorePasswordConfirm").value="";
   button.disabled=false;
  }
 }
 async function exportReleaseKeystore(){
  if(!await confirmAction("This copies your signing key to shared storage without extra encryption. Other apps may be able to access it. Continue?","Export signing key","Copy key"))return;
  await settingsAction("exportkey",[]);
  notify("Signing key copied to Android storage. Keep that copy private.","success");
 }
 async function enableLocalReleaseSigning(){
  await settingsAction("signmode",["local"]);
  await refreshState();renderExecution();
 }
 async function settingsAction(action,inputs){return await startAction(action,inputs||[],action);}

 const BACKUP_JOB_STORAGE_KEY="devconsole.backupRestoreJobId.v1";
 const BACKUP_DISMISSED_STORAGE_KEY="devconsole.backupRestoreDismissedJobId.v1";
 const BACKUP_ACTIONS=new Set(["backup-local","backup-github","restore-local","restore-github"]);
 let backupResumeCheck=false;

 function createPortableStudioPreferences(){
  const branches={},buildTasks={};
  try{
   for(let i=0;i<sessionStorage.length;i++){
    const key=sessionStorage.key(i)||"";
    const prefix=BRANCH_WORKFLOW_STORAGE_KEY+".";
    if(!key.startsWith(prefix))continue;
    const slug=key.slice(prefix.length);
    if(!/^[a-z0-9][a-z0-9-]{0,47}$/.test(slug))continue;
    try{
     const saved=JSON.parse(sessionStorage.getItem(key)||"null");
     if(saved&&typeof saved.branch==="string"&&saved.branch.length<=255)branches[slug]=saved.branch;
    }catch(_){}
   }
  }catch(_){}
  try{
   for(let i=0;i<localStorage.length;i++){
    const key=localStorage.key(i)||"";
    const prefix="devconsole.buildTask.";
    if(!key.startsWith(prefix))continue;
    const slug=key.slice(prefix.length),value=localStorage.getItem(key);
    if(/^[a-z0-9][a-z0-9-]{0,47}$/.test(slug)&&["build","release"].includes(value))buildTasks[slug]=value;
   }
  }catch(_){}
  let navigation={view:"workflow",step:1};
  try{navigation=rememberedTabNavigation();}catch(_){}
  if(navigation.view==="tools"&&navigation.utilityView==="backupView"){
   navigation={view:"workflow",step:Number.isInteger(navigation.step)&&navigation.step>=1&&navigation.step<=5?navigation.step:1};
  }
  const backupLocationField=$("backupDestinationPath");
  const backupLocation=backupLocationField
   ?backupLocationField.value.trim()
   :(localStorage.getItem("devconsole.backupLocation.v1")||"");
  if(backupLocation.length>2048||/[\u0000-\u001f]/.test(backupLocation))
   throw new Error("The selected backup folder path is invalid or too long.");
  try{localStorage.setItem("devconsole.backupLocation.v1",backupLocation);}catch(_){}
  const value={
   version:1,
   theme:readThemePreference(),
   selected_project:selectedProfileSlug||"",
   backup_location:backupLocation,
   branches,
   build_tasks:buildTasks,
   navigation
  };
  const serialized=JSON.stringify(value);
  if(new TextEncoder().encode(serialized).length>16_384)
   throw new Error("There are too many saved project preferences to include in one backup. Remove unused project profiles and retry.");
  return serialized;
 }

 async function restoreStudioPreferences(force=false){
  const response=await api("/api/studio-preferences");
  const value=response&&response.preferences;
  if(!value||value.version!==1)return false;
  const validSlug=slug=>typeof slug==="string"&&/^[a-z0-9][a-z0-9-]{0,47}$/.test(slug);
  const theme=["light","dark","system"].includes(value.theme)?value.theme:"system";
  const selected=validSlug(value.selected_project)?value.selected_project:"";
  const backupLocation=typeof value.backup_location==="string"&&value.backup_location.length<=2048&&!/[\u0000-\u001f]/.test(value.backup_location)?value.backup_location:"";
  if(force||!localStorage.getItem(THEME_STORAGE_KEY))applyTheme(theme,true);
  if(force||!localStorage.getItem("devconsole.backupLocation.v1")){
   try{localStorage.setItem("devconsole.backupLocation.v1",backupLocation);}catch(_){}
   const field=$("backupDestinationPath");if(field)field.value=backupLocation;
  }
  if(force){
   for(let i=localStorage.length-1;i>=0;i--){
    const key=localStorage.key(i)||"";
    if(key.startsWith("devconsole.buildTask."))localStorage.removeItem(key);
   }
   for(let i=sessionStorage.length-1;i>=0;i--){
    const key=sessionStorage.key(i)||"";
    if(key.startsWith(BRANCH_WORKFLOW_STORAGE_KEY+"."))sessionStorage.removeItem(key);
   }
  }
  if(value.branches&&typeof value.branches==="object"){
   Object.entries(value.branches).slice(0,40).forEach(([slug,branch])=>{
    if(!validSlug(slug)||typeof branch!=="string"||branch.length>255)return;
    const key=branchWorkflowStorageKey(slug);
    if(force||!sessionStorage.getItem(key))sessionStorage.setItem(key,JSON.stringify({branch,fetchedAt:0}));
   });
  }
  if(value.build_tasks&&typeof value.build_tasks==="object"){
   Object.entries(value.build_tasks).slice(0,40).forEach(([slug,task])=>{
    if(!validSlug(slug)||!["build","release"].includes(task))return;
    const key="devconsole.buildTask."+slug;
    if(force||!localStorage.getItem(key))localStorage.setItem(key,task);
   });
  }
  if(force&&!selected){
   sessionStorage.removeItem(PROJECT_STORAGE_KEY);
   selectedProfileSlug="";
   branchWorkflowStateLoadedForSlug="";
  }else if(selected&&(force||!sessionStorage.getItem(PROJECT_STORAGE_KEY))){
   sessionStorage.setItem(PROJECT_STORAGE_KEY,selected);
   selectedProfileSlug=selected;
   branchWorkflowStateLoadedForSlug="";
  }
  const navigation=value.navigation&&typeof value.navigation==="object"?value.navigation:{};
  const step=[1,2,3,4,5].includes(Number(navigation.step))?Number(navigation.step):1;
  const restoredNavigation=navigation.view==="tools"&&["utilityHome","guideView","deviceChecksView","historyView","advancedView"].includes(navigation.utilityView)
   ?{version:1,view:"tools",utilityView:navigation.utilityView,step}
   :{version:1,view:"workflow",step};
  if(!(activeJob&&!jobDone)&&(force||!sessionStorage.getItem(NAVIGATION_STORAGE_KEY)))
   sessionStorage.setItem(NAVIGATION_STORAGE_KEY,JSON.stringify(restoredNavigation));
  if(force)buildPreferenceProfileSlug="";
  return true;
 }
 const BACKUP_PREFS_APPLIED_KEY="devconsole.appliedRestorePrefsJobId.v1";
 function rememberBackupJob(jobId){
  try{
   if(jobId){localStorage.setItem(BACKUP_JOB_STORAGE_KEY,String(jobId));localStorage.removeItem(BACKUP_DISMISSED_STORAGE_KEY);}
  }catch(_){}
 }
 function forgetBackupJob(){
  try{localStorage.removeItem(BACKUP_JOB_STORAGE_KEY);localStorage.removeItem(BACKUP_DISMISSED_STORAGE_KEY);}catch(_){}
 }
 function isBackupOperationDismissed(jobId){
  try{return !!jobId&&localStorage.getItem(BACKUP_DISMISSED_STORAGE_KEY)===String(jobId);}catch(_){return false;}
 }
 function rememberBackupOperationDismissal(jobId){
  try{if(jobId)localStorage.setItem(BACKUP_DISMISSED_STORAGE_KEY,String(jobId));}catch(_){}
 }
 let backupSnapshotRequest=0,backupManagementBusy=false;
 function setBackupButtonsBusy(busy){
  backupManagementBusy=!!busy;
  ["backupLocalButton","backupGithubButton","restoreLocalButton","restoreGithubButton"].forEach(id=>{
   const button=$(id);if(button)button.disabled=!!busy;
  });
  document.querySelectorAll("[data-backup-delete]").forEach(button=>{button.disabled=backupManagementBusy;});
 }
 async function restoreBackupProgress(){
  if(backupResumeCheck)return false;
  backupResumeCheck=true;
  try{
   let jobId="";
   try{jobId=localStorage.getItem(BACKUP_JOB_STORAGE_KEY)||"";}catch(_){}
   let job=null;
   if(jobId){
    try{job=(await api("/api/jobs/"+encodeURIComponent(jobId))).job;}
    catch(error){if(error.status===404){forgetBackupJob();jobId="";}else throw error;}
   }
   if(!job){
    const history=await api("/api/jobs");
    const active=(Array.isArray(history.jobs)?history.jobs:[])
     .filter(item=>BACKUP_ACTIONS.has(item.action)&&["queued","running"].includes(String(item.status||"").toLowerCase()))
     .sort((a,b)=>String(b.started_at||"").localeCompare(String(a.started_at||"")));
    if(active.length){job=active[0];jobId=job.id||"";rememberBackupJob(jobId);}
   }
   if(!job||!jobId||!BACKUP_ACTIONS.has(job.action)){
    setBackupButtonsBusy(false);
    return false;
   }
   if(isTerminalJob(job.status)&&job.status==="completed"&&["restore-local","restore-github"].includes(job.action)){
    let alreadyApplied=false;
    try{alreadyApplied=localStorage.getItem(BACKUP_PREFS_APPLIED_KEY)===String(jobId);}catch(_){}
    if(!alreadyApplied){
     try{await restoreStudioPreferences(true);try{localStorage.setItem(BACKUP_PREFS_APPLIED_KEY,String(jobId));}catch(_){}await refreshState().catch(()=>{});}catch(error){console.warn("Could not reapply the restored Studio preferences",error);}
    }
   }
   if(isTerminalJob(job.status)&&job.finished_at){
    const finished=Date.parse(job.finished_at);
    if(Number.isFinite(finished)&&Date.now()-finished>7*24*60*60*1000){
     forgetBackupJob();setBackupButtonsBusy(false);return false;
    }
   }
   activeOperationTitle=job.label||"Backup or restore";
   activeOperationPurpose="backup";
   activeOperationJobId=jobId;
   if(!(isTerminalJob(job.status)&&isBackupOperationDismissed(jobId))){
    beginOperation("backup",activeOperationTitle,"Reconnecting to the backup or restore job…");
    activeOperationJobId=jobId;
    updateOperation(job,"backup");
   }else{
    setBackupButtonsBusy(false);
   }
   const active=["queued","running"].includes(String(job.status||"").toLowerCase());
   setBackupButtonsBusy(active);
   if(active){
    pollJob(jobId,"backup").catch(error=>operationFailure(error.message,true,"backup",jobId));
   }
   return true;
  }finally{backupResumeCheck=false;}
 }

 let backupFolderRelative="",backupFolderCurrentPath="",backupFolderTargetId="backupDestinationPath";
 async function loadBackupFolder(relativePath=""){
  const list=$("backupFolderList"),up=$("backupFolderUp"),choose=$("backupFolderChoose");
  list.replaceChildren();up.disabled=true;choose.disabled=true;
  $("backupFolderCurrentPath").textContent="Loading folder…";
  const data=await api("/api/backup/locations?path="+encodeURIComponent(relativePath));
  backupFolderRelative=data.relative_path||"";
  backupFolderCurrentPath=data.path||"";
  $("backupFolderCurrentPath").textContent=backupFolderCurrentPath;
  up.disabled=!!data.is_root;
  choose.disabled=false;
  up.onclick=()=>loadBackupFolder(data.parent||"").catch(error=>notify(error.message,"error"));
  const folders=Array.isArray(data.folders)?data.folders:[];
  const archives=Array.isArray(data.archives)?data.archives:[];
  const pickingRestore=backupFolderTargetId==="backupLocalPath";
  if(pickingRestore)choose.disabled=true;
  if(pickingRestore&&archives.length){
   archives.forEach(item=>{
    const button=document.createElement("button");button.type="button";button.className="backup-folder-item backup-archive-item";
    button.disabled=!item.checksum_present;
    button.textContent=item.name+" · "+formatBackupSize(item.size_bytes)+(item.checksum_present?"":" (checksum missing)");
    button.onclick=()=>{
     $("backupLocalPath").value=item.relative_path;
     $("backupRestoreFeedback").textContent="Selected backup: "+item.name+". Enter passphrase to restore.";
     $("backupFolderDialog").close();
     $("backupRestorePassphrase").focus({preventScroll:true});
    };
    list.append(button);
   });
  }
  folders.forEach(folder=>{
   const button=document.createElement("button");button.type="button";button.className="backup-folder-item";button.textContent=folder.name+"/";
   button.onclick=()=>loadBackupFolder(folder.relative_path).catch(error=>notify(error.message,"error"));
   list.append(button);
  });
  if(!folders.length&&(!pickingRestore||!archives.length)){
   const empty=document.createElement("p");empty.className="hint";
   empty.textContent=pickingRestore?"No backup archives or subfolders here.":"No subfolders here. Tap Use this folder to save backups here.";
   list.append(empty);
  }
 }
 async function openBackupFolderPicker(targetInput="backupDestinationPath"){
  backupFolderTargetId=targetInput==="backupLocalPath"?"backupLocalPath":"backupDestinationPath";
  const dialog=$("backupFolderDialog");
  if(!dialog.open)dialog.showModal();
  try{await loadBackupFolder("");}
  catch(error){
   $("backupFolderCurrentPath").textContent="Shared storage unavailable";
   $("backupFolderList").textContent=error.message;
   $("backupFolderChoose").disabled=true;
   notify(error.message,"error");
  }
 }
 function saveBackupLocationPreference(value){
  const path=String(value||"").trim();
  try{localStorage.setItem("devconsole.backupLocation.v1",path);}catch(_){}
 }
 function chooseBackupFolder(){
  if(!backupFolderCurrentPath)return;
  $(backupFolderTargetId).value=backupFolderCurrentPath;
  if(backupFolderTargetId==="backupLocalPath"){
   $("backupRestoreFeedback").textContent="Local restore folder selected: "+backupFolderCurrentPath;
  }else{
   $("backupCreateFeedback").textContent="Local backup folder selected: "+backupFolderCurrentPath;
   saveBackupLocationPreference(backupFolderCurrentPath);
  }
  $("backupFolderDialog").close();
  if(backupFolderTargetId==="backupDestinationPath")loadBackupSnapshots(true);
 }
 function useDefaultBackupFolder(){
  $("backupDestinationPath").value="";
  saveBackupLocationPreference("");
  $("backupCreateFeedback").textContent="Default backup folder selected: ~/storage/shared/TermuxPortable";
  loadBackupSnapshots(true);
 }
 const backupDestinationField=$("backupDestinationPath");
 if(backupDestinationField){
  const rememberBackupFolder=()=>saveBackupLocationPreference(backupDestinationField.value);
  backupDestinationField.addEventListener("input",rememberBackupFolder);
  backupDestinationField.addEventListener("change",rememberBackupFolder);
 }

 function formatBackupSize(value){
  let size=Math.max(0,Number(value)||0);
  for(const unit of ["B","KB","MB","GB","TB"]){
   if(size<1024||unit==="TB")return (unit==="B"?Math.round(size):size.toFixed(size>=10?1:2))+" "+unit;
   size/=1024;
  }
  return size.toFixed(1)+" TB";
 }
 function formatBackupDate(value){
  const date=new Date(value);
  if(!Number.isFinite(date.getTime()))return "Date unavailable";
  return new Intl.DateTimeFormat(undefined,{
   day:"2-digit",month:"short",year:"numeric",hour:"numeric",minute:"2-digit"
  }).format(date);
 }
 async function loadBackupSnapshots(silent=false){
  const list=$("backupSnapshotList"),summary=$("backupSnapshotSummary"),refresh=$("refreshBackupSnapshots");
  if(!list||!summary)return false;
  const request=++backupSnapshotRequest;
  if(refresh)refresh.disabled=true;
  list.replaceChildren();
  const loading=document.createElement("p");loading.className="hint";loading.textContent="Loading saved backups…";list.append(loading);
  try{
   const folder=$("backupDestinationPath").value.trim();
   const data=await api("/api/backups?path="+encodeURIComponent(folder));
   if(request!==backupSnapshotRequest)return false;
   const items=Array.isArray(data.items)?data.items:[];
   summary.textContent=items.length
    ?items.length+" backup"+(items.length===1?"":"s")+" · "+formatBackupSize(data.total_bytes)+" total"
    :"No saved backups";
   const location=$("backupSnapshotLocation");
   if(location)location.textContent=data.relative_folder?"Folder: "+data.relative_folder:"Folder: TermuxPortable · shared storage";
   list.replaceChildren();
   if(!items.length){
    const empty=document.createElement("p");empty.className="hint backup-snapshots-empty";
    empty.textContent="No backups saved here.";
    list.append(empty);
    return true;
   }
   items.forEach(item=>{
    const row=document.createElement("article");row.className="backup-snapshot-item";
    const copy=document.createElement("div");copy.className="backup-snapshot-copy";
    const date=document.createElement("strong");date.textContent=formatBackupDate(item.created_at);
    const filename=document.createElement("small");filename.textContent=item.name;
    const meta=document.createElement("span");meta.className="backup-snapshot-meta";
    meta.textContent=formatBackupSize(item.size_bytes)+(item.checksum_present?"":" · Checksum missing");
    copy.append(date,filename,meta);
    const actions=document.createElement("div");actions.className="backup-snapshot-actions";
    const select=document.createElement("button");select.type="button";select.className="btn secondary small";
    select.textContent="Restore";select.disabled=!item.checksum_present;
    if(!item.checksum_present)select.title="Restore unavailable — checksum file missing.";
    select.addEventListener("click",()=>{
     $("backupLocalPath").value=item.relative_path;
     $("backupRestoreDetails").open=true;
     $("backupRestoreFeedback").textContent="Selected saved backup: "+item.name+". Enter its passphrase to restore.";
     $("backupRestorePassphrase").focus({preventScroll:true});
    });
    const remove=document.createElement("button");remove.type="button";remove.className="btn ghost small backup-snapshot-delete";
    remove.textContent="Delete";remove.setAttribute("aria-label","Delete backup "+item.name);remove.dataset.backupDelete="true";remove.disabled=backupManagementBusy;
    remove.addEventListener("click",()=>deleteBackupSnapshot(item,remove));
    actions.append(select,remove);row.append(copy,actions);list.append(row);
   });
   return true;
  }catch(error){
   if(request!==backupSnapshotRequest)return false;
   summary.textContent="Could not load saved backups";
   list.replaceChildren();
   const message=document.createElement("p");message.className="hint";
   message.textContent=error.message||"Shared storage is unavailable. Run termux-setup-storage and grant permission.";
   list.append(message);
   if(!silent)notify("Could not load saved backups: "+error.message,"error");
   return false;
  }finally{
   if(request===backupSnapshotRequest&&refresh)refresh.disabled=false;
  }
 }
 async function deleteBackupSnapshot(item,button){
  const folder=$("backupDestinationPath").value.trim();
  const accepted=await confirmAction(
   "Delete this local backup?\n\n"+item.name+"\n"+formatBackupSize(item.size_bytes)+"\n\nA GitHub Release copy is not affected.",
   "Delete backup?","Delete"
  );
  if(!accepted)return;
  if(button)button.disabled=true;
  try{
   await api("/api/backup/delete",{
    method:"POST",body:JSON.stringify({folder,name:item.name})
   });
   notify("Backup deleted.","success");
   await loadBackupSnapshots(true);
  }catch(error){
   notify(error.message||"Could not delete this backup.","error");
   await loadBackupSnapshots(true);
  }finally{
   if(button&&button.isConnected)button.disabled=backupManagementBusy;
  }
 }

 async function cancelBackupRestore(){
  const jobId=activeOperationJobId;
  const dock=$("operationDock");
  const button=$("operationCancel");
  if(activeOperationPurpose!=="backup"||!jobId||!["queued","running"].includes(String(dock.dataset.state||"").toLowerCase()))return;
  if(button&&button.disabled)return;
  const isRestore=/restore/i.test(activeOperationTitle);
  const message=isRestore
   ?"Stop this restore? Files already committed will attempt rollback, but installed package changes cannot be undone."
   :"Stop this backup? Incomplete local files will be cleaned up.";
  if(!(await confirmAction(message,isRestore?"Stop restore?":"Stop backup?","Stop")))return;
  if(button){
   button.disabled=true;
   button.textContent="Stopping…";
   button.dataset.requested="true";
   button.dataset.jobId=jobId;
  }
  $("operationTask").textContent=isRestore
   ?"Cancellation requested. Waiting for restore rollback or shutdown…"
   :"Cancellation requested. Stopping the backup…";
  try{
   await api("/api/jobs/"+encodeURIComponent(jobId)+"/cancel",{method:"POST",body:"{}"});
   notify("Cancellation requested. Waiting for the operation to stop safely.","info");
  }catch(error){
   if(error.status===409){
    try{
     const latest=(await api("/api/jobs/"+encodeURIComponent(jobId))).job;
     updateOperation(latest,"backup");
     if(isTerminalJob(latest.status))return;
    }catch(_){}
   }
   if(button&&button.dataset.jobId===jobId){
    button.disabled=false;button.textContent="Cancel";button.dataset.requested="false";
   }
   notify(error.message||"Could not cancel the backup or restore.","error");
  }
 }

 function bindBackupAction(action,buttonId){
  $(buttonId).onclick=()=>submitBackupAction(action,buttonId).catch(error=>{
   const isBackup=action.startsWith("backup-");
   const message=String(error&&error.message||error||"The backup operation could not be started.");
   $(isBackup?"backupCreateFeedback":"backupRestoreFeedback").textContent=(isBackup?"Backup":"Restore")+" could not be started: "+message;
   setBackupButtonsBusy(false);
   notify(message,"error");
  });
 }
 async function submitBackupAction(action,buttonId){
  const button=$(buttonId),isBackup=action.startsWith("backup-");
  const passphrase=isBackup?$("backupPassphrase").value:$("backupRestorePassphrase").value;
  const confirmation=$("backupPassphraseConfirm").value;
  const repoName=(isBackup?$("backupRepo").value:($("backupRestoreRepo")?$("backupRestoreRepo").value:$("backupRepo").value)).trim();
  const localPath=$("backupLocalPath").value.trim();
  const backupDestination=$("backupDestinationPath").value.trim();
  const effectiveDestination=backupDestination||"~/storage/shared/TermuxPortable";
  const releaseTag=$("backupGithubTag").value.trim();
  const feedback=$(isBackup?"backupCreateFeedback":"backupRestoreFeedback");
  if(action==="restore-local"&&!localPath){
   feedback.textContent="Select a specific backup using a Restore button in Saved backups, or enter its exact encrypted archive path.";
   notify("Choose a specific local backup before restoring.","error");return;
  }
  if(passphrase.length<12){feedback.textContent="Passphrase must be at least 12 characters.";notify("Passphrase must be at least 12 characters.","error");return;}
  if(isBackup&&passphrase!==confirmation){feedback.textContent="Passphrases do not match.";notify("Passphrases do not match.","error");return;}
  let inputs=[],label="",confirmationText="";
  if(action==="backup-local"){
   label="Local backup";
   inputs=[passphrase,backupDestination,createPortableStudioPreferences()];
   if($("backupLightweight")&&$("backupLightweight").checked)inputs.push("lightweight");
  }else if(action==="backup-github"){
   label="GitHub backup";
   inputs=[repoName,passphrase,backupDestination,createPortableStudioPreferences()];
   if($("backupLightweight")&&$("backupLightweight").checked)inputs.push("lightweight");
   confirmationText="Upload an encrypted backup to your private GitHub repository?";
  }else if(action==="restore-local"){
   label="Local restore";
   inputs=[localPath,passphrase];
   confirmationText="Restore this backup? Matching files will be replaced.";
  }else{
   label="GitHub restore";
   inputs=[repoName,releaseTag,passphrase];
   confirmationText="Download and restore this backup from GitHub? Matching files will be replaced.";
  }
  if(action==="restore-local"||action==="restore-github"){
   if(!(await confirmAction(confirmationText,"Restore backup?","Restore")))return;
  }else if(action==="backup-github"){
   if(!(await confirmAction(confirmationText,"Upload backup?","Upload")))return;
  }
  setBackupButtonsBusy(true);feedback.textContent=label+"…";
  try{
   const res=await startAction(action,inputs,label,false,"backup");
   const outText=String(res&&res.job&&res.job.output||"");
   if(!isBackup&&outText.includes("[RESTORE_WARNING]")){
    feedback.textContent="Restore finished with warnings. Run android-devconsole doctor --toolchain in Termux.";
    notify("Restore finished with warnings.","warning");
   }else if(!isBackup&&outText.includes("[RESTART_REQUIRED]")){
    feedback.textContent="Restore complete. Restart DevConsole in Termux to load updated files.";
    notify("Restart DevConsole in Termux to finish.","warning");
   }else{
    feedback.textContent=label+" completed.";
    notify(label+" completed.","success");
   }
  }catch(error){
   const cancelled=error&&error.cancelled===true;
   feedback.textContent=label+(cancelled?" cancelled.":" failed: "+error.message);
   notify(cancelled?label+" cancelled.":error.message,cancelled?"info":"error");
  }finally{
   $("backupPassphrase").value="";$("backupPassphraseConfirm").value="";$("backupRestorePassphrase").value="";
   setBackupButtonsBusy(false);button.disabled=false;
   if(isBackup)await loadBackupSnapshots(true);
  }
 }

 let studioSelectGlobalEventsBound=false;
 function syncCustomSelect(select){
  const picker=select&&select._studioPicker;if(!picker)return;
  const options=[...select.options],selected=select.selectedOptions[0];
  picker.value.textContent=selected?selected.textContent.trim():"Choose an option";
  picker.value.title=selected?(selected.title?selected.textContent.trim()+" · "+selected.title:selected.textContent.trim()):"";
  if(!picker.labelledBy)picker.trigger.setAttribute("aria-label",picker.label+": "+picker.value.textContent);
  picker.trigger.disabled=select.disabled||!options.some(option=>!option.disabled);
  picker.trigger.setAttribute("aria-disabled",picker.trigger.disabled?"true":"false");
  picker.count.textContent=options.length+" option"+(options.length===1?"":"s");
  picker.search.classList.toggle("hidden",options.length<7);
  const query=picker.search.classList.contains("hidden")?"":picker.search.value.trim().toLowerCase();
  const visible=options.filter(option=>!query||option.textContent.toLowerCase().includes(query));
  picker.list.replaceChildren();picker.items=[];
  visible.forEach(option=>{
   const item=document.createElement("button");item.type="button";item.className="studio-select-option";
   item.setAttribute("role","option");item.setAttribute("aria-selected",option.value===select.value?"true":"false");
   item.disabled=!!option.disabled;item.tabIndex=option.value===select.value?0:-1;item.dataset.value=option.value;
   const label=document.createElement("span");label.className="studio-select-option-label";label.textContent=option.textContent.trim();
   const check=document.createElement("span");check.className="studio-select-option-check";check.setAttribute("aria-hidden","true");check.textContent="✓";
   if(select.id==="themeSelect"){
    const iconByTheme={system:"i-monitor",light:"i-sun",dark:"i-moon"};
    const main=document.createElement("span");main.className="studio-select-option-main";
    const icon=document.createElementNS("http://www.w3.org/2000/svg","svg");
    icon.setAttribute("class","icon small studio-theme-icon");icon.setAttribute("aria-hidden","true");
    const use=document.createElementNS("http://www.w3.org/2000/svg","use");
    use.setAttribute("href","#"+(iconByTheme[option.value]||"i-monitor"));icon.append(use);
    main.append(icon,label);item.append(main,check);
   }else item.append(label,check);
   item.addEventListener("click",()=>{
    if(item.disabled)return;
    select.value=option.value;select.dispatchEvent(new Event("change",{bubbles:true}));closeCustomSelect(picker,true);
   });
   picker.list.append(item);picker.items.push(item);
  });
  if(!visible.length){const empty=document.createElement("div");empty.className="studio-select-empty";empty.textContent="No matching options.";picker.list.append(empty);}
 }
 function customSelectViewportBounds(){
  const viewport=window.visualViewport;
  return {
   top:viewport?Math.max(0,viewport.offsetTop||0):0,
   left:viewport?Math.max(0,viewport.offsetLeft||0):0,
   width:viewport?Math.min(window.innerWidth,viewport.width||window.innerWidth):window.innerWidth,
   height:viewport?Math.min(window.innerHeight,viewport.height||window.innerHeight):window.innerHeight
  };
 }
 function positionCustomSelect(picker){
  if(!picker||!picker.wrapper.classList.contains("open"))return;
  const rect=picker.trigger.getBoundingClientRect(),viewport=customSelectViewportBounds();
  const edge=12,gap=7,availableWidth=Math.max(120,viewport.width-edge*2);
  const isThemePicker=picker.select.id==="themeSelect";
  const desiredWidth=Math.min(isThemePicker?216:420,Math.max(isThemePicker?200:260,rect.width));
  const width=Math.min(availableWidth,desiredWidth);
  const targetLeft=isThemePicker?rect.right-width:rect.left;
  const left=Math.max(viewport.left+edge,Math.min(targetLeft,viewport.left+viewport.width-edge-width));
  const visibleBottom=viewport.top+viewport.height-edge;
  const availableBelow=Math.max(0,visibleBottom-rect.bottom-gap);
  const availableAbove=Math.max(0,rect.top-gap-(viewport.top+edge));
  const minimumUsefulHeight=Math.min(isThemePicker?170:220,Math.max(100,viewport.height*.38));
  const opensUp=availableBelow<minimumUsefulHeight&&availableAbove>availableBelow;
  const room=opensUp?availableAbove:availableBelow;
  const maxHeight=Math.max(Math.min(96,viewport.height-edge*2),Math.min(isThemePicker?250:390,viewport.height*.55,Math.max(room,96)));
  const menu=picker.menu;
  menu.style.setProperty("--studio-select-left",left+"px");
  menu.style.setProperty("--studio-select-width",width+"px");
  menu.style.setProperty("--studio-select-max-height",maxHeight+"px");
  picker.wrapper.classList.toggle("opens-up",opensUp);menu.classList.toggle("opens-up",opensUp);
  const measuredHeight=Math.min(menu.scrollHeight,maxHeight);
  const preferredTop=opensUp?rect.top-gap-measuredHeight:rect.bottom+gap;
  const top=Math.max(viewport.top+edge,Math.min(preferredTop,visibleBottom-measuredHeight));
  menu.style.setProperty("--studio-select-top",top+"px");
 }
 function refreshOpenCustomSelectPositions(){
  document.querySelectorAll(".studio-select.open").forEach(wrapper=>{
   const picker=wrapper.querySelector("select")?._studioPicker;
   if(picker)positionCustomSelect(picker);
  });
 }
 function closeCustomSelect(picker,restoreFocus){
  if(!picker||!picker.wrapper.classList.contains("open"))return;
  picker.wrapper.classList.remove("open","opens-up");picker.menu.classList.remove("is-floating","opens-up");picker.menu.classList.add("hidden");
  if(picker.menu.parentNode!==picker.wrapper)picker.wrapper.append(picker.menu);
  picker.trigger.setAttribute("aria-expanded","false");
  if(restoreFocus)picker.trigger.focus();
 }
 function closeAllCustomSelects(restoreFocus=false){
  document.querySelectorAll(".studio-select.open").forEach(wrapper=>{
   const active=wrapper.querySelector("select")?._studioPicker;
   if(active)closeCustomSelect(active,restoreFocus);
  });
 }
 function focusCustomSelectItem(picker,where){
  const enabled=picker.items.filter(item=>!item.disabled&&!item.hidden);if(!enabled.length)return;
  const selected=enabled.find(item=>item.getAttribute("aria-selected")==="true"),current=enabled.indexOf(document.activeElement);
  let index=where==="first"?0:where==="last"?enabled.length-1:where==="selected"?(selected?enabled.indexOf(selected):0):current;
  if(where==="next")index=Math.min(enabled.length-1,Math.max(0,current+1));
  if(where==="previous")index=Math.max(0,current<0?0:current-1);
  enabled.forEach((item,i)=>{item.tabIndex=i===index?0:-1;});enabled[index]?.focus();
 }
 function openCustomSelect(picker,where){
  if(!picker||picker.trigger.disabled)return;
  closeAllCustomSelects(false);
  syncCustomSelect(picker.select);picker.menu.classList.remove("hidden","opens-up");picker.menu.classList.add("is-floating");document.body.append(picker.menu);picker.wrapper.classList.add("open");
  picker.trigger.setAttribute("aria-expanded","true");
  positionCustomSelect(picker);
  if(!picker.search.classList.contains("hidden")){
   picker.search.value="";syncCustomSelect(picker.select);positionCustomSelect(picker);
   if(window.innerWidth>560&&!window.matchMedia("(pointer: coarse)").matches)picker.search.focus();
   else focusCustomSelectItem(picker,"selected");
  }else focusCustomSelectItem(picker,where||"selected");
 }
 function enhanceCustomSelect(select){
  if(!select||select._studioPicker)return;
  const labelNode=document.querySelector('label[for="'+select.id+'"]');
  const themeLabel=select.closest(".theme-control")?.querySelector("[data-select-label]");
  let labelText="";
  if(labelNode){labelText=labelNode.textContent.trim();if(!labelNode.id)labelNode.id=select.id+"Label";}
  else if(themeLabel){labelText=themeLabel.textContent.trim();}
  else labelText=select.getAttribute("aria-label")||"Choose an option";
  const wrapper=document.createElement("div");wrapper.className="studio-select";
    const trigger=document.createElement("button");trigger.type="button";trigger.id=select.id+"PickerTrigger";
  trigger.className="studio-select-trigger";trigger.setAttribute("aria-haspopup","listbox");trigger.setAttribute("aria-expanded","false");
  const value=document.createElement("span");value.className="studio-select-value";value.id=select.id+"PickerValue";
  const labelledBy=labelNode?labelNode.id:"";
  if(labelledBy)trigger.setAttribute("aria-labelledby",labelledBy+" "+value.id);
  else trigger.setAttribute("aria-label",labelText+": "+(select.selectedOptions[0]?.textContent.trim()||"Choose an option"));
  const caret=document.createElement("span");caret.className="studio-select-caret";caret.setAttribute("aria-hidden","true");caret.textContent="⌄";
  trigger.append(value,caret);
  const menu=document.createElement("div");menu.className="studio-select-menu hidden"+(select.id==="themeSelect"?" theme-select-menu":"");menu.id=select.id+"PickerMenu";
  const heading=document.createElement("div");heading.className="studio-select-heading";
  const title=document.createElement("strong");title.textContent=labelText;const count=document.createElement("span");heading.append(title,count);
  const search=document.createElement("input");search.type="search";search.className="studio-select-search hidden";search.id=select.id+"PickerSearch";
  search.autocomplete="off";search.setAttribute("aria-label","Search "+labelText.toLowerCase()+" options");search.placeholder="Search "+labelText.toLowerCase()+"…";
  const list=document.createElement("div");list.className="studio-select-options";list.id=select.id+"PickerOptions";
  list.setAttribute("role","listbox");list.setAttribute("aria-label",labelText);trigger.setAttribute("aria-controls",list.id);
  menu.append(heading,search,list);
  const parent=select.parentNode;parent.insertBefore(wrapper,select);wrapper.append(select,trigger,menu);
  select.classList.add("studio-select-native");select.setAttribute("aria-hidden","true");select.tabIndex=-1;
  const picker={select,wrapper,trigger,value,menu,count,search,list,items:[],label:labelText,labelledBy:!!labelledBy};select._studioPicker=picker;
  select.addEventListener("change",()=>syncCustomSelect(select));
  trigger.addEventListener("click",()=>wrapper.classList.contains("open")?closeCustomSelect(picker,false):openCustomSelect(picker,"selected"));
  trigger.addEventListener("keydown",event=>{
   if(event.key==="ArrowDown"||event.key==="ArrowUp"){event.preventDefault();if(!wrapper.classList.contains("open"))openCustomSelect(picker,event.key==="ArrowDown"?"first":"last");else focusCustomSelectItem(picker,event.key==="ArrowDown"?"next":"previous");}
   else if(event.key==="Escape")closeCustomSelect(picker,false);
  });
  search.addEventListener("input",()=>syncCustomSelect(select));
  search.addEventListener("keydown",event=>{
   if(event.key==="ArrowDown"){event.preventDefault();event.stopPropagation();focusCustomSelectItem(picker,"first");}
   if(event.key==="ArrowUp"){event.preventDefault();event.stopPropagation();focusCustomSelectItem(picker,"last");}
   if(event.key==="Escape"){event.preventDefault();event.stopPropagation();closeCustomSelect(picker,true);}
  });
  menu.addEventListener("keydown",event=>{
   if(event.key==="Tab"){
    const searchVisible=!picker.search.classList.contains("hidden"),isOption=picker.items.includes(event.target);
    if(searchVisible&&((event.target===picker.search&&!event.shiftKey)||(isOption&&event.shiftKey)))return;
    closeCustomSelect(picker,false);return;
   }
   if(event.key==="Escape"){event.preventDefault();closeCustomSelect(picker,true);return;}
   if(event.key==="ArrowDown"){event.preventDefault();focusCustomSelectItem(picker,"next");}
   if(event.key==="ArrowUp"){event.preventDefault();focusCustomSelectItem(picker,"previous");}
   if(event.key==="Home"){event.preventDefault();focusCustomSelectItem(picker,"first");}
   if(event.key==="End"){event.preventDefault();focusCustomSelectItem(picker,"last");}
  });
  const observer=new MutationObserver(()=>syncCustomSelect(select));
  observer.observe(select,{childList:true,subtree:true,attributes:true,attributeFilter:["disabled","label","selected","value"]});
  syncCustomSelect(select);
  if(!studioSelectGlobalEventsBound){
   studioSelectGlobalEventsBound=true;
   document.addEventListener("pointerdown",event=>{
    document.querySelectorAll(".studio-select.open").forEach(node=>{const active=node.querySelector("select")?._studioPicker;if(active&&!node.contains(event.target)&&!active.menu.contains(event.target))closeCustomSelect(active,false);});
   });
   // Portalled selectors are outside their trigger in the DOM. Keep them open while
   // focus is inside either surface, then dismiss when keyboard focus leaves.
   document.addEventListener("focusin",event=>{
    const target=event.target;
    document.querySelectorAll(".studio-select.open").forEach(node=>{
     const active=node.querySelector("select")?._studioPicker;
     if(active&&!node.contains(target)&&!active.menu.contains(target))closeCustomSelect(active,false);
    });
    const branchPicker=$("updateBranchPicker");
    if(branchPicker&&!branchPicker.contains(target))closeSourceBranchMenu(false);
   });
   document.addEventListener("keydown",event=>{
    if(event.key==="Escape")closeAllCustomSelects(true);
   });
   document.addEventListener("visibilitychange",()=>{if(document.hidden)closeAllCustomSelects(false);});
   window.addEventListener("resize",refreshOpenCustomSelectPositions,{passive:true});
   window.addEventListener("scroll",refreshOpenCustomSelectPositions,true);
   if(window.visualViewport&&typeof window.visualViewport.addEventListener==="function"){
    window.visualViewport.addEventListener("resize",refreshOpenCustomSelectPositions,{passive:true});
    window.visualViewport.addEventListener("scroll",refreshOpenCustomSelectPositions,{passive:true});
   }
  }
 }
 function enhanceAllSelects(){document.querySelectorAll("select").forEach(enhanceCustomSelect);}

 function bind(){
  const quickBtn=$("quickRebuild");
  if(quickBtn)quickBtn.onclick=async()=>{
   try{
    await selectProject();
    if(profile&&profile.branch){selectedBranch=profile.branch;branchSelectionManual=true;saveBranchWorkflowState();}
    await ensureLatestBranches(executionMode!=="offline");
    synced=isSelectedBranchPrepared();
    showStep(synced?4:3);
   }catch(e){notify(e.message,"error");}
  };
  document.querySelectorAll(".stepmark").forEach(node=>{
   node.setAttribute("role","button");node.setAttribute("tabindex","0");
   const go=()=>{
    const step=Number(node.dataset.step);
    if(!step||step===activeStep)return;
    if(step===5&&!jobDone)return;
    if(step<=activeStep||(step===2&&profile)||(step===3&&selectedBranch)||(step===4&&synced))showStep(step);
   };
   node.addEventListener("click",go);
   node.addEventListener("keydown",e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();go();}});
  });
  const savedRepo=(()=>{try{return localStorage.getItem("devconsole.backupRepo.v1")||"";}catch(_){return "";}})();
  const repoA=$("backupRepo"),repoB=$("backupRestoreRepo");
  if(savedRepo){if(repoA&&!repoA.value)repoA.value=savedRepo;if(repoB&&!repoB.value)repoB.value=savedRepo;}
  const syncRepo=(from,to)=>{
   const val=from.value.trim();
   if(to&&to.value!==val)to.value=val;
   try{localStorage.setItem("devconsole.backupRepo.v1",val);}catch(_){}
  };
  if(repoA)repoA.addEventListener("input",()=>syncRepo(repoA,repoB));
  if(repoB)repoB.addEventListener("input",()=>syncRepo(repoB,repoA));
  window.addEventListener("popstate",event=>{
   const st=event.state;if(!st)return;
   handlingPopstate=true;
   try{
    if(st.view==="tools")showToolsView(st.utilityView||"utilityHome",false);
    else showStep(Number(st.step)||1,true,false);
   }finally{handlingPopstate=false;}
  });
  $("workspaceTools").onclick=()=>{userNavigatedDuringInit=true;if(document.body.dataset.appView==="tools")showStep(activeStep);else openWorkspaceTools();};
  $("toolsHeaderBack").onclick=()=>{userNavigatedDuringInit=true;showStep(activeStep);};
  $("openGuideTools").onclick=()=>{userNavigatedDuringInit=true;showToolsView("guideView");};
  $("openDeviceTools").onclick=()=>{userNavigatedDuringInit=true;showToolsView("deviceChecksView");};
  $("openHistoryTools").onclick=()=>{userNavigatedDuringInit=true;showToolsView("historyView");};
  $("openAdvancedTools").onclick=()=>{userNavigatedDuringInit=true;showToolsView("advancedView");};
  $("openBackupTools").onclick=()=>{userNavigatedDuringInit=true;showToolsView("backupView");loadBackupSnapshots(true);};
  $("runDevConsoleTests").onclick=async()=>{
   const button=$("runDevConsoleTests");button.disabled=true;
   try{
    showToolsView("utilityHome");
    const result=await startAction("selftest",[],"Self-check",false,"selftest");
    const output=String(result&&result.job&&result.job.output||"");
    notify(output.slice(-500)||"Self-check passed.","success");
   }catch(error){notify("Self-check failed: "+error.message,"error");}
   finally{button.disabled=false;}
  };
  $("returnToWorkflow").onclick=()=>showStep(activeStep);
  document.querySelectorAll("[data-tool-home]").forEach(button=>button.onclick=()=>showToolsView("utilityHome"));
  document.querySelectorAll("[data-workflow-return]").forEach(button=>button.onclick=()=>showStep(activeStep));
  const themeSelect=$("themeSelect");
  if(themeSelect){
   themeSelect.value=readThemePreference();
   themeSelect.addEventListener("change",()=>applyTheme(themeSelect.value,true));
  }
  if(window.matchMedia){
   const colorPreference=window.matchMedia("(prefers-color-scheme: dark)");
   const syncSystemTheme=()=>{if(readThemePreference()==="system")applyTheme("system",false);};
   if(colorPreference.addEventListener)colorPreference.addEventListener("change",syncSystemTheme);
   else if(colorPreference.addListener)colorPreference.addListener(syncSystemTheme);
  }
  $("profileSelect").addEventListener("change",()=>{
   const slug=$("profileSelect").value;
   if(!slug||(profile&&profile.slug===slug&&selectedProfileSlug===slug))return;
   selectProject().catch(error=>notify("Could not load selected project: "+error.message,"error"));
  });
  $("continue1").onclick=async()=>{try{await selectProject();await loadBranches(false);showStep(2);}catch(e){notify(e.message);}};
  $("openGitHubImport").onclick=()=>{$("githubImportPanel").classList.remove("hidden");loadGitHubRepositories();};
  $("removeProject").onclick=()=>removeSelectedProject().catch(error=>{
   $("removeProjectFeedback").textContent=error.message;notify(error.message,"error");
  });
  $("refreshGitHubRepos").onclick=()=>loadGitHubRepositories();
  $("githubImportSearch").addEventListener("input",renderGitHubRepositories);
  $("refreshDeviceReadiness").onclick=()=>refreshDeviceReadiness().catch(e=>{$("deviceSetupFeedback").textContent=e.message;});
  $("enableTermuxFileSharing").onclick=enableTermuxFileSharing;
  $("continue2").onclick=()=>{if(branches.some(b=>b.name===selectedBranch))showStep(synced?4:3);};
  $("continue3").onclick=()=>{if(synced&&!sourceSyncInProgress)showStep(4);};
  
  $("viewResult").onclick=()=>{if(!jobDone||!isTerminalJob(lastBuildStatus))return;showStep(5);};
  document.querySelectorAll("[data-back]").forEach(btn=>btn.onclick=()=>showStep(Number(btn.dataset.back)));
  $("branchSelect").addEventListener("input",renderBranches);
  $("fetchBranches").onclick=()=>fetchBranches().catch(e=>notify(e.message));
  document.querySelectorAll('input[name="executionMode"]').forEach(input=>input.onchange=()=>{executionMode=input.value;renderMode();renderExecution();});
  $("workflowSelect").onchange=()=>{renderExecution();$("workflowFilePath").textContent=$("workflowSelect").value||"Select a workflow to see its file path.";};$("reloadWorkflows").onclick=()=>{workflowsLoaded=true;loadWorkflows();};
  $("buildKind").onchange=()=>{const value=$("buildKind").value;if(value==="build"||value==="release")saveBuildPreference(selectedProfileSlug,value);renderExecution();};
  $("allowNonReleaseRef").onchange=renderBuildAvailability;
  $("jdkSelection").onchange=renderJdkSettings;
  $("jdkHomeSelect").onchange=renderJdkSettings;
  $("repairJdkManager").onclick=()=>repairJdkManager().catch(error=>notify(error.message));
  $("installCompatibleJdk").onclick=()=>installCompatibleJdk().catch(error=>notify(error.message));
  $("saveJdkPreference").onclick=()=>saveJdkPreference().catch(error=>notify(error.message));
  const setKeystoreSetupMode=mode=>{
   const create=mode==="new";
   $("existingReleaseKeyOptions").classList.toggle("hidden",create);
   $("newReleaseKeyOptions").classList.toggle("hidden",!create);
   $("chooseExistingKeystore").classList.toggle("selected",!create);
   $("chooseNewKeystore").classList.toggle("selected",create);
   $("chooseExistingKeystore").setAttribute("aria-pressed",String(!create));
   $("chooseNewKeystore").setAttribute("aria-pressed",String(create));
  };
  $("chooseExistingKeystore").onclick=()=>setKeystoreSetupMode("existing");
  $("chooseNewKeystore").onclick=()=>setKeystoreSetupMode("new");
  $("configureReleaseKey").onclick=()=>configureKeystore().catch(e=>{$("releaseSigningFeedback").textContent=e.message;notify(e.message);});
  $("expectedSignerFingerprint").addEventListener("input",()=>{$("expectedSignerFingerprint").dataset.dirty="true";});
  $("saveExpectedSigner").onclick=async()=>{
   const input=$("expectedSignerFingerprint"),button=$("saveExpectedSigner"),feedback=$("signerPinFeedback");
   const next=input.value.trim().replace(/:/g,"").toLowerCase();
   if(next&&!/^[0-9a-f]{64}$/.test(next)){feedback.textContent="Enter exactly 64 hexadecimal characters, optionally separated by colons.";return;}
   const previous=String(profile&&profile.expected_signer_sha256||"");
   if(next===previous){feedback.textContent="The expected signer fingerprint is unchanged.";return;}
   const action=!previous&&next?"Add publisher pin":previous&&!next?"Clear publisher pin":"Rotate publisher pin";
   const explanation=!previous&&next
    ?"Future Release builds will fail if signed with a different certificate."
    :previous&&!next
     ?"Future Release builds will no longer check the signer certificate."
     :"Change the expected Release signer certificate?";
   if(!await confirmAction(explanation+"\n\nCurrent: "+(previous?previous.slice(0,16)+"…":"none")+"\nNew: "+(next?next.slice(0,16)+"…":"cleared"),action+"?",action))return;
   button.disabled=true;feedback.textContent="Saving…";
   try{
    const result=await api("/api/profile/signer",{method:"POST",body:JSON.stringify({sha256:next,confirmed:true})});
    if(!result.saved)throw new Error("Could not save signer pin.");
    await refreshState();$("expectedSignerFingerprint").dataset.dirty="false";renderExecution();
    feedback.textContent=next?"Signer pin saved.":"Signer pin cleared.";
    notify("Signer pin updated.","success");
   }catch(error){feedback.textContent=error.message;notify(error.message,"error");}
   finally{button.disabled=false;}
  };
  function setReleaseSigningPasswordMode(){
   const useSaved=$("useSavedSigning").checked;
   $("releasePasswordFields").classList.toggle("hidden",useSaved);
   $("releaseStore").disabled=useSaved;$("releaseKey").disabled=useSaved;
   $("releaseStore").required=!useSaved;$("releaseKey").required=!useSaved;
  }
  function openReleaseSigningDialog(){
   const hasSaved=!!(profile&&profile.remembered_signing_credentials);
   $("savedSigningNotice").classList.toggle("hidden",!hasSaved);
   $("useSavedSigningRow").classList.toggle("hidden",!hasSaved);
   $("useSavedSigning").checked=hasSaved;
   $("rememberSigning").checked=false;
   $("releaseStore").value="";$("releaseKey").value="";
   $("forgetSavedSigning").classList.toggle("hidden",!hasSaved);
   setReleaseSigningPasswordMode();
   $("releaseDialog").showModal();
  }
  $("useSavedSigning").onchange=setReleaseSigningPasswordMode;
  $("releaseDialog").addEventListener("close",()=>{
   $("releaseStore").value="";$("releaseKey").value="";
  });
  $("forgetSavedSigning").onclick=async()=>{
   const button=$("forgetSavedSigning");button.disabled=true;
   try{
    await api("/api/signing-credentials/forget",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({})});
    if(profile)profile.remembered_signing_credentials=false;
    $("savedSigningNotice").classList.add("hidden");
    $("useSavedSigningRow").classList.add("hidden");$("useSavedSigning").checked=false;
    $("forgetSavedSigning").classList.add("hidden");$("rememberSigning").checked=false;
    setReleaseSigningPasswordMode();
    notify("Saved passwords removed.","success");
   }catch(error){notify(error.message,"error");}
   finally{button.disabled=false;}
  };
  $("createReleaseKey").onclick=()=>createNewReleaseKeystore().catch(e=>{$("createReleaseKeyFeedback").textContent=e.message;notify(e.message,"error");});
  $("saveReleaseKeyToDevice").onclick=()=>exportReleaseKeystore().catch(e=>notify(e.message,"error"));
  $("useLocalReleaseSigning").onclick=()=>enableLocalReleaseSigning().catch(e=>notify(e.message));
  $("replaceReleaseKey").onclick=()=>{editingReleaseKey=true;renderReleaseSigning();};
  $("syncSource").onclick=async()=>{try{await prepareSource();}catch(e){$("syncFeedback").textContent=e.message;notify(e.message);}};
  $("startBuild").onclick=async()=>{if($("buildKind").value==="release"&&profile.signing_mode==="local"){openReleaseSigningDialog();return;}try{await startBuild([]);}catch(e){notify(e.message);}};
  $("releaseForm").onsubmit=async event=>{
   event.preventDefault();
   const useSaved=$("useSavedSigningRow").classList.contains("hidden")?false:$("useSavedSigning").checked;
   const store=$("releaseStore").value,key=$("releaseKey").value;
   const remember=!useSaved&&$("rememberSigning").checked;
   const inputs=useSaved?[]:[store,key];
   $("releaseDialog").close();$("releaseStore").value="";$("releaseKey").value="";
   try{await startBuild(inputs,remember);}catch(e){
    if(useSaved&&e.message.includes("No usable remembered signing passwords")){
     if(profile)profile.remembered_signing_credentials=false;
     notify("Saved passwords no longer match. Enter them again.","warning");
     openReleaseSigningDialog();return;
    }
    notify(e.message);
   }
  };
  $("cancelRelease").onclick=()=>$("releaseDialog").close();$("cancelBuild").onclick=cancelBuild;
  $("copyLiveLog").onclick=()=>{lastLog=$("buildLog").textContent;copyLogs().catch(e=>notify(e.message));};
  $("installDebug").onclick=()=>runInstall("install");
  $("installRelease").onclick=()=>runInstall("installrelease");
  $("copyDebug").onclick=()=>copyApk("debug");
  $("copyRelease").onclick=()=>copyApk("release");
  $("copyDebugPath").onclick=()=>copyText($("debugPath").textContent).then(()=>notify("Path copied.","success")).catch(error=>notify(error.message,"error"));
  $("copyReleasePath").onclick=()=>copyText($("releasePath").textContent).then(()=>notify("Path copied.","success")).catch(error=>notify(error.message,"error"));
  $("copyAabPath").onclick=()=>copyText($("aabPath").textContent).then(()=>notify("Path copied.","success")).catch(error=>notify(error.message,"error"));
  $("downloadAab").onclick=()=>downloadCurrentArtifact("Release AAB",$("downloadAab")).catch(error=>notify(error.message,"error"));
  $("copyResultLog").onclick=()=>copyLogs().catch(e=>notify(e.message));$("shareResultLog").onclick=shareLogs;
  $("buildAgain").onclick=()=>{if(!hasStartedBuild()||!isTerminalJob(lastBuildStatus)){notify("Wait for the current build to finish.","warning");return;}buildRetryRequested=true;renderBuildAvailability();showStep(4);};
  $("newWorkflow").onclick=()=>{if(hasStartedBuild()&&!(isBuildWorkflowPurpose(lastJobPurpose)&&jobDone&&isTerminalJob(lastBuildStatus))){notify("Wait for the current build to finish.","warning");return;}clearBuildResumeStateForNewWorkflow();showStep(1);};
  $("refreshHistory").onclick=()=>loadHistory();
  $("downloadDiagnostics").onclick=()=>downloadDiagnostics().catch(error=>notify("Diagnostics download failed: "+error.message,"error"));
  $("clearHistory").onclick=()=>clearHistory().catch(error=>notify(error.message,"error"));
  $("refresh").onclick=async()=>{
   const button=$("refresh");
   if(workspaceRefreshInProgress)return;
   workspaceRefreshInProgress=true;button.disabled=true;button.setAttribute("aria-busy","true");button.title="Refreshing workspace…";
   try{
    await refreshState();await loadHistory();
    if(activeJob&&isBuildWorkflowPurpose(lastJobPurpose)){
     const jobId=activeJob,purpose=lastJobPurpose;
     try{
      const data=await api("/api/jobs/"+encodeURIComponent(jobId)),job=data.job;updateJobUi(job,purpose);
      if(isTerminalJob(job.status)){
       if(purpose==="validate"&&job.status==="completed"){activeJob=null;lastLog=job.output||lastLog;}
       else{jobDone=true;lastBuildStatus=job.status;lastLog=job.output||lastLog;activeJob=null;rememberBuildJob(jobId);await loadHistory().catch(()=>{});renderBuildAvailability();$("viewResult").disabled=false;$("viewResult").textContent="View result";}
      }else pollJob(jobId,purpose).catch(error=>{$("quietNotice").textContent=error.message;});
     }catch(error){
      if(error.status!==404)throw error;
      forgetBuildJob();activeJob=null;lastJobId="";lastLog="";jobDone=false;lastBuildStatus="";lastBuildArtifacts=[];lastBuildRemoteUrl="";
      const message="The previous build record is no longer available, usually because Studio restarted. Check Termux/Gradle output before starting another build.";
      $("progressTitle").textContent="Build status unavailable";$("progressStatus").textContent="Unknown";$("buildLog").textContent=message;$("quietNotice").textContent=message;
      renderBuildAvailability();$("viewResult").disabled=true;$("viewResult").textContent="View result";$("cancelBuild").disabled=true;
      await restoreBuildProgress();
     }
    }else await restoreBuildProgress();
    if(activeStep===2)await ensureLatestBranches(executionMode!=="offline");
    if(activeStep===4)renderExecution();
   }catch(e){notify("Refresh failed: "+e.message);}
   finally{
    workspaceRefreshInProgress=false;button.disabled=false;button.removeAttribute("aria-busy");
    button.title="Refresh project and branch state, build status and recent builds";
   }
  };
  $("checkUpdates").onclick=()=>checkUpdates(true);$("applyUpdate").onclick=applyUpdate;
  const updateControls=$("studioUpdates").querySelector(".update-controls");
  const projectActions=document.querySelector(".project-management-details");
  updateControls.addEventListener("toggle",()=> $("studioUpdates").classList.toggle("manage-open",updateControls.open));
  // Close after the outside target receives its click; closing on pointerdown can reflow
  // a normal-flow disclosure before the browser dispatches the click to a control below it.
  document.addEventListener("click",event=>{
   if(projectActions&&projectActions.open&&!projectActions.contains(event.target))projectActions.open=false;
   if(updateControls&&updateControls.open&&!updateControls.contains(event.target))updateControls.open=false;
  });
  document.addEventListener("keydown",event=>{
   if(event.key!=="Escape")return;
   if(projectActions&&projectActions.open){
    event.preventDefault();closeProjectActionMenu(true);event.stopImmediatePropagation();return;
   }
   if(updateControls&&updateControls.open&&!(event.target instanceof Element&&event.target.closest("#updateBranchMenu"))){
    event.preventDefault();updateControls.open=false;const summary=updateControls.querySelector("summary");if(summary)summary.focus();
    event.stopImmediatePropagation();
   }
  });
  $("updateBranch").onclick=()=>{if($("updateBranchMenu").classList.contains("hidden"))openSourceBranchMenu();else closeSourceBranchMenu(false);};
  $("updateBranch").addEventListener("keydown",event=>{if(event.key==="ArrowDown"){event.preventDefault();openSourceBranchMenu();}});
  $("updateBranchMenu").addEventListener("keydown",event=>{if(event.key==="Escape"){event.preventDefault();closeSourceBranchMenu(true);}});
  document.addEventListener("pointerdown",event=>{if(!$("updateBranchPicker").contains(event.target))closeSourceBranchMenu(false);});
  document.addEventListener("keydown",event=>{if(event.key==="Escape")closeSourceBranchMenu(false);});
  $("uploadSecrets").onclick=async()=>{
   const a=$("ghStorePassword").value,b=$("ghAlias").value.trim(),c=$("ghKeyPassword").value;
   if(!a||!b||!c){notify("Enter all three GitHub signing values.");return;}
   try{await settingsAction("ghsecrets",[a,b,c]);$("ghAlias").value="";notify("GitHub signing secrets uploaded.");}
   catch(e){notify(e.message);}
   finally{$("ghStorePassword").value="";$("ghKeyPassword").value="";}
  };
  $("testSsh").onclick=()=>settingsAction("sshtest",[]).catch(e=>notify(e.message));
  $("switchSsh").onclick=()=>settingsAction("remotessh",[]).catch(e=>notify(e.message));
  $("checkGithubRuns").onclick=()=>settingsAction("ghstatus",[]).catch(e=>notify(e.message));
  $("refreshBackupSnapshots").onclick=()=>loadBackupSnapshots().catch(error=>notify(error.message,"error"));
  $("chooseBackupFolder").onclick=()=>openBackupFolderPicker("backupDestinationPath").catch(error=>notify(error.message,"error"));
  $("chooseRestoreFolder").onclick=()=>openBackupFolderPicker("backupLocalPath").catch(error=>notify(error.message,"error"));
  $("backupDefaultFolder").onclick=useDefaultBackupFolder;
  $("backupFolderChoose").onclick=chooseBackupFolder;
  $("backupFolderCancel").onclick=()=>$("backupFolderDialog").close();
  $("backupDestinationPath").addEventListener("input",()=>{
   saveBackupLocationPreference($("backupDestinationPath").value);
  });
  $("backupDestinationPath").addEventListener("change",()=>{
   const value=$("backupDestinationPath").value.trim();
   saveBackupLocationPreference(value);
   loadBackupSnapshots(true);
  });
  bindBackupAction("backup-local","backupLocalButton");
  bindBackupAction("backup-github","backupGithubButton");
  bindBackupAction("restore-local","restoreLocalButton");
  bindBackupAction("restore-github","restoreGithubButton");
  $("saveConcurrencySettings").onclick=()=>saveConcurrencySettings();
  $("operationCancel").onclick=()=>cancelBackupRestore().catch(error=>notify(error.message,"error"));
  $("operationDetailsToggle").onclick=toggleOperationDetails;
  $("operationBubble").onclick=expandBackupDock;
  $("operationMinimize").onclick=minimizeBackupDock;
  $("operationCopyLog").onclick=()=>copyOperationLogs().catch(error=>notify(error.message,"error"));
  $("copyBranchFetchLog").onclick=()=>copyText($("branchFetchDiagnostic").textContent).then(()=>notify("Branch fetch log copied.","success")).catch(error=>notify(error.message,"error"));
  $("copyInstallLog").onclick=()=>copyText($("installLog").textContent).then(()=>notify("Transfer log copied.","success")).catch(error=>notify(error.message,"error"));
  $("operationDismiss").onclick=dismissOperation;
 }
 const PASSWORD_SHOW_ICON='<svg class="icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z"></path><circle cx="12" cy="12" r="3"></circle></svg>';
 const PASSWORD_HIDE_ICON='<svg class="icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="m3 3 18 18"></path><path d="M10.6 10.6a2 2 0 0 0 2.8 2.8"></path><path d="M9.9 5.2A10.7 10.7 0 0 1 12 5c6.4 0 10 7 10 7a15.2 15.2 0 0 1-3.1 3.8"></path><path d="M6.2 6.2C3.5 8 2 12 2 12s3.6 7 10 7a10.7 10.7 0 0 0 4.1-.8"></path></svg>';
 function setPasswordInputVisibility(input,button,visible){
  let selectionStart=null,selectionEnd=null;
  const hadFocus=document.activeElement===input;
  if(hadFocus){
   try{selectionStart=input.selectionStart;selectionEnd=input.selectionEnd;}catch(_){}
  }
  input.type=visible?"text":"password";
  button.innerHTML=visible?PASSWORD_HIDE_ICON:PASSWORD_SHOW_ICON;
  button.setAttribute("aria-pressed",String(visible));
  button.setAttribute("aria-label",visible?"Hide password":"Show password");
  button.title=visible?"Hide password":"Show password";
  if(hadFocus&&selectionStart!==null&&selectionEnd!==null){
   try{input.setSelectionRange(selectionStart,selectionEnd);}catch(_){}
  }
 }
 function enhancePasswordInput(input){
  if(!input||input.nodeType!==1||input.tagName!=="INPUT"||input.type!=="password"||input.closest(".password-field"))return;
  const parent=input.parentNode;
  if(!parent)return;
  const wrapper=document.createElement("div");
  wrapper.className="password-field";
  parent.insertBefore(wrapper,input);
  wrapper.appendChild(input);
  const button=document.createElement("button");
  button.type="button";
  button.className="password-toggle";
  button.setAttribute("aria-label","Show password");
  button.setAttribute("aria-pressed","false");
  button.title="Show password";
  if(input.id)button.setAttribute("aria-controls",input.id);
  button.innerHTML=PASSWORD_SHOW_ICON;
  button.addEventListener("pointerdown",event=>{if(event.button===0)event.preventDefault();});
  button.addEventListener("click",()=>{
   setPasswordInputVisibility(input,button,input.type==="password");
  });
  wrapper.addEventListener("focusout",event=>{
   if(!wrapper.contains(event.relatedTarget)&&input.type==="text"){
    setPasswordInputVisibility(input,button,false);
   }
  });
  wrapper.appendChild(button);
 }
 function enhancePasswordInputs(root=document){
  if(root.nodeType===1&&root.matches&&root.matches('input[type="password"]'))enhancePasswordInput(root);
  if(root.querySelectorAll)root.querySelectorAll('input[type="password"]').forEach(enhancePasswordInput);
 }
 function observePasswordInputs(){
  enhancePasswordInputs();
  if(!document.body||typeof MutationObserver!=="function")return;
  const observer=new MutationObserver(records=>{
   records.forEach(record=>{
    if(record.type==="attributes"){
     enhancePasswordInput(record.target);
     return;
    }
    record.addedNodes.forEach(node=>{
     if(node.nodeType===1)enhancePasswordInputs(node);
    });
   });
  });
  observer.observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:["type"]});
 }
 async function checkServerCompatibility(){
  const response=await fetch("/api/health",{cache:"no-store"});
  if(!response.ok)return false;
  const health=await response.json().catch(()=>({}));
  const required=["project_profile_removal","configurable_project_concurrency","portable_studio_preferences","measurable_backup_restore_progress","operation_scoped_locking","branch_revision_preflight","queued_job_admission","client_diagnostics","diagnostics_bundle","prebuild_validation"];
  const capabilities=new Set(Array.isArray(health.capabilities)?health.capabilities:[]);
  if(!required.every(capability=>capabilities.has(capability))){
   notify("This dashboard screen is newer than its running server. Finish active jobs, then in Termux run android-devconsole --web-stop followed by android-devconsole --web, and reload this page.","warning");
   return false;
  }
  return true;
 }
 async function init(){
  await ensureUniqueBrowserTabContext();
  try{await restoreStudioPreferences(false);}catch(error){console.warn("Could not load portable Studio preferences",error);}
  const startupHadConnectionLoss=pendingBuildScreenRestore;
  recordClientDiagnostic("page-start","DevConsole Studio initialized.");
  window.addEventListener("error",event=>recordClientDiagnostic("window-error",String(event.message||"Browser script error")));
  window.addEventListener("unhandledrejection",event=>recordClientDiagnostic("unhandled-rejection",String(event.reason&&event.reason.message||event.reason||"Unhandled promise rejection")));
  window.addEventListener("offline",()=>{connectionLost=true;pendingBuildScreenRestore=!!rememberedBuildJob();recordClientDiagnostic("browser-offline","The browser reported that network connectivity was lost.");});
  window.addEventListener("pagehide",event=>{recordClientDiagnostic("pagehide",event.persisted?"page entered back-forward cache":"page is unloading");});
  observePasswordInputs();
  enhanceAllSelects();
  if("serviceWorker" in navigator){
   navigator.serviceWorker.register("/sw.js",{scope:"/",updateViaCache:"none"})
    .catch(error=>console.warn("Offline recovery page could not be cached",error));
  }
  bind();
  let resumeBuildCheck=null,studioReady=false;
  let resumeRetryTimer=null,resumeRetryCount=0;
  const clearResumeRetry=()=>{if(resumeRetryTimer!==null){window.clearTimeout(resumeRetryTimer);resumeRetryTimer=null;}};
  const scheduleResumeRetry=()=>{
   clearResumeRetry();
   if(!studioReady||document.hidden||resumeRetryCount>=8)return;
   const delayMs=Math.min(5000,500*Math.pow(2,resumeRetryCount++));
   resumeRetryTimer=window.setTimeout(()=>{resumeRetryTimer=null;resumeCurrentTabBuild();},delayMs);
  };
  const resumeCurrentTabBuild=()=>{
   if(!studioReady||document.hidden||resumeBuildCheck)return;
   if(!rememberedBuildJob()&&!pendingBuildScreenRestore){clearResumeRetry();return;}
   const shouldReturnToBuild=pendingBuildScreenRestore;
   resumeBuildCheck=restoreBuildProgress()
    .then(restored=>{
     clearResumeRetry();resumeRetryCount=0;
     if(restored&&lastJobPurpose==="build"&&rememberedBuildJob()){
      pendingBuildScreenRestore=false;
      if(activeJob&&!jobDone){
       recordClientDiagnostic("build-screen-restored",shouldReturnToBuild
        ?"Returned to the running build after the dashboard reconnected."
        :"Reopened the running build for this browser tab.");
       showStep(4,false);
      }else{
       const savedNavigation=rememberedTabNavigation();
       if(shouldRestoreResultsScreen()||(savedNavigation.view==="workflow"&&savedNavigation.step===5))showStep(5,false);
      }
     }
    })
    .catch(error=>{
     console.warn("Could not resume this tab's build",error);
     scheduleResumeRetry();
    })
    .finally(()=>{resumeBuildCheck=null;});
  };
  const resumeBackupJob=()=>{if(!document.hidden)restoreBackupProgress().catch(error=>console.warn("Could not reconnect backup or restore progress",error));};
  window.addEventListener("online",()=>{resumeRetryCount=0;recordClientDiagnostic("browser-online","Browser connectivity was restored.");flushClientDiagnostics();wakeActivePolls();resumeCurrentTabBuild();resumeBackupJob();});
  window.addEventListener("focus",()=>{resumeRetryCount=0;wakeActivePolls();resumeCurrentTabBuild();});
  document.addEventListener("visibilitychange",()=>{recordClientDiagnostic("visibility-change",document.visibilityState||"");if(document.visibilityState==="hidden")clearResumeRetry();else{resumeRetryCount=0;wakeActivePolls();resumeCurrentTabBuild();resumeBackupJob();}});
  window.addEventListener("pageshow",event=>{recordClientDiagnostic("pageshow",event.persisted?"page restored from back-forward cache":"page shown");resumeRetryCount=0;wakeActivePolls();resumeCurrentTabBuild();resumeBackupJob();});
  try{await checkServerCompatibility();}catch(error){console.warn("Dashboard API compatibility check failed",error);}
  try{await refreshState();$("branchSelect").value="";selectedBranch="";branchSelectionManual=false;}
  catch(e){$("projectSummary").textContent=e.message;}
  renderMode();renderExecution();
  let freshPageLaunch=true;
  try{
   const navigationEntries=window.performance&&window.performance.getEntriesByType("navigation");
   if(navigationEntries&&navigationEntries.length)freshPageLaunch=navigationEntries[0].type==="navigate";
  }catch(_){}
  const hashStepMatch=String(window.location.hash||"").match(/^#step-([1-5])$/);
  const navigation=freshPageLaunch
   ?(hashStepMatch&&rememberedBuildJob()?{view:"workflow",step:Number(hashStepMatch[1])}:{view:"workflow",step:1})
   :rememberedTabNavigation();
  if(freshPageLaunch&&!userNavigatedDuringInit)persistTabNavigation(navigation);
  let recoveredAfterDisconnect=false,startupRestoreFailed=false;
  try{
   const restored=await restoreBuildProgress();
   recoveredAfterDisconnect=restored&&lastJobPurpose==="build"&&!!rememberedBuildJob();
  }catch(e){startupRestoreFailed=true;$("quietNotice").textContent="Could not restore build progress: "+e.message;}
  if(recoveredAfterDisconnect&&!jobDone){
   pendingBuildScreenRestore=false;
   recordClientDiagnostic("build-screen-restored",startupHadConnectionLoss
    ?"Restored this tab to its running build after reconnecting."
    :"Reopened this tab's running build.");
   showStep(4,false);
  }else if(jobDone&&shouldRestoreResultsScreen()&&!userNavigatedDuringInit){
   showStep(5,false,false);
  }else if(!userNavigatedDuringInit){
   if(navigation.view==="tools"){
    activeStep=navigation.step;
    showToolsView(navigation.utilityView,false);
   }else showStep(navigation.step,false,false);
  }
  if(rememberedBuildJob()){
   buildWorkflowLocked=true;applyBuildWorkflowLock();
   if(!jobDone)showStep(4,false,false);
  }
  studioReady=true;
  if(startupRestoreFailed&&rememberedBuildJob()){pendingBuildScreenRestore=true;scheduleResumeRetry();}
  restoreBackupProgress().catch(error=>console.warn("Could not restore backup or restore progress",error));
  if(startupHadConnectionLoss)flushClientDiagnostics();
  loadUpdateBranches();
 }
 init();
})();
