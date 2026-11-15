 async function checkServerCompatibility(){
  const response=await fetch("/api/health",{cache:"no-store"});
  if(!response.ok)return false;
  const health=await response.json().catch(()=>({}));
  const required=["project_profile_removal","configurable_project_concurrency","portable_studio_preferences","measurable_backup_restore_progress","operation_scoped_locking","queued_job_admission","client_diagnostics","diagnostics_bundle"];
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
  enhanceAllSelects();
  if("serviceWorker" in navigator){
   navigator.serviceWorker.register("/sw.js",{scope:"/",updateViaCache:"none"})
    .catch(error=>console.warn("Offline recovery page could not be cached",error));
  }
  bind();
  let resumeBuildCheck=null,studioReady=false;
  const resumeCurrentTabBuild=()=>{
   if(!studioReady||document.hidden||resumeBuildCheck)return;
   const shouldReturnToBuild=pendingBuildScreenRestore;
   resumeBuildCheck=restoreBuildProgress()
    .then(restored=>{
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
    .catch(error=>console.warn("Could not resume this tab's build",error))
    .finally(()=>{resumeBuildCheck=null;});
  };
  const resumeBackupJob=()=>{if(!document.hidden)restoreBackupProgress().catch(error=>console.warn("Could not reconnect backup or restore progress",error));};
  window.addEventListener("online",()=>{recordClientDiagnostic("browser-online","Browser connectivity was restored.");flushClientDiagnostics();resumeCurrentTabBuild();resumeBackupJob();});
  document.addEventListener("visibilitychange",()=>{recordClientDiagnostic("visibility-change",document.visibilityState||"");resumeCurrentTabBuild();resumeBackupJob();});
  window.addEventListener("pageshow",event=>{recordClientDiagnostic("pageshow",event.persisted?"page restored from back-forward cache":"page shown");resumeCurrentTabBuild();resumeBackupJob();});
  try{await checkServerCompatibility();}catch(error){console.warn("Dashboard API compatibility check failed",error);}
  try{await refreshState();$("branchSelect").value="";selectedBranch="";branchSelectionManual=false;}
  catch(e){$("projectSummary").textContent=e.message;}
  renderMode();renderExecution();
  const navigation=rememberedTabNavigation();
  let recoveredAfterDisconnect=false;
  try{
   const restored=await restoreBuildProgress();
   recoveredAfterDisconnect=restored&&lastJobPurpose==="build"&&!!rememberedBuildJob();
  }catch(e){$("quietNotice").textContent="Could not restore build progress: "+e.message;}
  if(recoveredAfterDisconnect&&!jobDone){
   pendingBuildScreenRestore=false;
   recordClientDiagnostic("build-screen-restored",startupHadConnectionLoss
    ?"Restored this tab to its running build after reconnecting."
    :"Reopened this tab's running build.");
   showStep(4,false);
  }else if(jobDone&&shouldRestoreResultsScreen()){
   showStep(5,false,false);
  }else if(navigation.view==="tools"){
   activeStep=navigation.step;
   showToolsView(navigation.utilityView,false);
  }else showStep(navigation.step,false,false);
  if(rememberedBuildJob()){
   buildWorkflowLocked=true;applyBuildWorkflowLock();
   if(!jobDone)showStep(4,false,false);
  }
  studioReady=true;
  restoreBackupProgress().catch(error=>console.warn("Could not restore backup or restore progress",error));
  if(startupHadConnectionLoss)flushClientDiagnostics();
  loadUpdateBranches();
 }
 init();
})();
