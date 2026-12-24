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
   if(!studioReady||document.hidden||resumeRetryCount>=4)return;
   const delayMs=Math.min(4000,500*Math.pow(2,resumeRetryCount++));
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
