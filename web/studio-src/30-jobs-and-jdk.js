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
