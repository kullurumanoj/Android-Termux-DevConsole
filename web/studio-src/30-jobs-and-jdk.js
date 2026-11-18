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
  $("currentTaskElapsed").textContent="Waiting for task output";
  $("elapsed").textContent="00:00";$("lastOutput").textContent="—";$("exitCode").textContent="—";
  $("buildLog").textContent="Submitting the new build…";
  $("quietNotice").textContent="";
  $("cancelBuild").disabled=true;
  $("viewResult").disabled=true;$("viewResult").textContent="Build running…";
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
  }
  if(purpose==="build"){
   rememberBuildJob(started.job_id);
   recordClientDiagnostic("build-start",String(payload.task||"build")+" / "+String(payload.mode||"local"));
   showStep(4,false);
   $("buildLog").textContent="Waiting for the build worker…";
   $("cancelBuild").disabled=false;
   $("viewResult").disabled=true;$("viewResult").textContent="Build running…";
  }
  return await pollJob(started.job_id,purpose);
 }
 async function pollJob(jobId,purpose){
  if(!jobId)throw new Error("The server did not return a valid job ID. Refresh the workspace and retry.");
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
  }else activeOperationJobId=jobId;
  let consecutiveErrors=0;
  try{
   while(true){
    let data;
    try{
     const hadConnectionErrors=consecutiveErrors>0;
     data=await api("/api/jobs/"+jobId);
     if(hadConnectionErrors&&purpose==="build")recordClientDiagnostic("build-connection-restored","job="+jobId+" after "+consecutiveErrors+" failed poll(s)");
     consecutiveErrors=0;
    }
    catch(error){
     if(error.status===404){
      const message=purpose==="source"
       ?"Studio lost the sync-job record, usually because it restarted during synchronization. The result is unknown; refresh the workspace status and retry sync before continuing."
       :purpose==="branch-fetch"
       ?"Studio lost the branch-fetch job record. Refresh the branch list and retry Fetch branches."
       :purpose==="build"
       ?"The build-job record is no longer available, usually because Studio restarted. Its final result cannot be confirmed; check Termux/Gradle output before starting another build."
       :"This operation's job record is no longer available. Refresh the workspace and retry if needed.";
      if(purpose==="build")buildFailure(message,true);else operationFailure(message,true,purpose,jobId);
      if(purpose==="build"){
       activeJob=null;lastJobId="";lastLog="";jobDone=false;lastBuildStatus="unknown";buildWorkflowLocked=true;applyBuildWorkflowLock();
       $("progressTitle").textContent="Build status unavailable";$("progressStatus").textContent="Unknown";
       $("buildLog").textContent=message;$("quietNotice").textContent=message;
       renderBuildAvailability();$("viewResult").disabled=true;$("viewResult").textContent="View result";$("cancelBuild").disabled=true;
      }else if(purpose==="source"){
       $("syncState").textContent="Status unknown";$("syncFeedback").textContent=message;$("continue3").disabled=true;
      }else if(purpose==="branch-fetch")$("branchNotice").textContent=message;
      else if(purpose==="install"){$("installFeedback").textContent=message;$("installLog").textContent=message;}
      return {status:"missing",output:message,job_id:jobId};
     }
     consecutiveErrors++;
     if(purpose==="build"&&consecutiveErrors===1)recordClientDiagnostic("build-connection-lost","job="+jobId+" · "+(error.status?"HTTP "+error.status:(error.name||"network error")));
     if(purpose==="build")$("quietNotice").textContent="Dashboard connection interrupted. Reconnecting to the same build…";
     if(consecutiveErrors>=120)throw new Error("Could not reconnect to this job after repeated attempts. The job may still be running; use Refresh to reconnect. "+error.message);
     await new Promise(resolve=>setTimeout(resolve,1200));continue;
    }
    const job=data.job;
    if(purpose==="build"){
     const knownStatus=["queued","running","completed","failed","cancelled","interrupted"].includes(job.status);
     if(!knownStatus){
      activeJob=null;lastBuildStatus="unknown";jobDone=false;buildWorkflowLocked=true;applyBuildWorkflowLock();
      buildFailure("DevConsole returned an unrecognized build state. The saved run ID is retained so this tab can check again.",true);
      renderBuildAvailability();
      return {status:"unknown",job_id:jobId,output:job.output||""};
     }
     activeJob=job.status==="queued"||job.status==="running"?jobId:null;
    }else updateOperation(job,purpose);
    updateJobUi(job,purpose);
    if(isTerminalJob(job.status)){
     if(purpose==="build")lastLog=job.output||lastLog;
     if(purpose==="backup"&&job.status==="completed"&&["restore-local","restore-github"].includes(job.action)){
      try{await restoreStudioPreferences(true);await refreshState().catch(()=>{});}catch(error){console.warn("Could not reapply restored Studio preferences",error);}
     }
     if(purpose==="build"){
      jobDone=true;activeJob=null;lastBuildStatus=job.status;rememberBuildJob(jobId);recordClientDiagnostic("build-terminal",job.status+" · job="+jobId+" · exit="+(job.exit_code===null?"unknown":job.exit_code));await loadHistory().catch(()=>{});
      await refreshState().catch(()=>{});
      renderBuildAvailability();$("viewResult").disabled=false;$("viewResult").textContent="View result";
      $("quietNotice").textContent=job.status==="completed"?"Build finished. Review the logs, then open the result.":"Build ended with status: "+job.status+". Review the logs before proceeding.";
     }
     return job;
    }
    await new Promise(resolve=>setTimeout(resolve,900));
   }
  }catch(error){
   if(purpose==="build"){
    buildFailure(error.message,true);
    // A lost dashboard connection is not proof that Gradle is still running.
    // Keep the run ID for a later reattach, but release this tab's local UI guard.
    activeJob=null;lastBuildStatus="unknown";buildWorkflowLocked=true;applyBuildWorkflowLock();$("cancelBuild").disabled=true;
    renderBuildAvailability();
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
  try{jobData=(await api("/api/jobs/"+rememberedId)).job;}
  catch(error){
   if(error.status===404){forgetBuildJob();lastJobId="";return false;}
   throw error;
  }
  if(!jobData||!["local-build","github-build"].includes(jobData.action)){
   forgetBuildJob();lastJobId="";return false;
  }
  const jobId=rememberedId;
  const serverReportsActive=jobData.status==="queued"||jobData.status==="running";
  activeJob=serverReportsActive?jobId:null;
  lastJobId=jobId;lastJobPurpose="build";lastBuildJobId=jobId;lastLog=jobData.output||"";lastBuildStatus=jobData.status;
  lastBuildArtifacts=Array.isArray(jobData.artifacts)?jobData.artifacts.slice():[];
  lastBuildRemoteUrl=safeGitHubRunUrl(jobData.remote_run_url);
  jobDone=isTerminalJob(jobData.status);
  recordClientDiagnostic("build-recovered",jobData.status);
  const label=(jobData.label||"").toLowerCase();
  if(jobData.action==="github-build")executionMode="github";
  else if(label.startsWith("local offline:"))executionMode="offline";
  else executionMode="online";
  const operation=label.split(":").pop().trim();
  if(["build","validate","release"].includes(operation)){$("buildKind").value=operation;syncCustomSelect($("buildKind"));}
  $("progressPanel").classList.remove("hidden");
  renderMode();renderExecution();updateJobUi(jobData,"build");
  renderBuildAvailability();$("viewResult").disabled=!jobDone;
  $("viewResult").textContent=jobDone?"View result":"Build running…";
  if(serverReportsActive)pollJob(jobId,"build").catch(error=>{
   $("quietNotice").textContent=error.message;
  });
  return true;
 }
 function updateJobUi(job,purpose){
  if(purpose==="build")lastLog=job.output||lastLog;
  if(purpose==="build"){
   lastBuildArtifacts=Array.isArray(job.artifacts)?job.artifacts.slice():[];
   lastBuildRemoteUrl=safeGitHubRunUrl(job.remote_run_url);
   lastBuildStatus=job.status;lastLog=job.output||lastLog;
   const terminal=isTerminalJob(job.status);
   $("progressPanel").classList.remove("hidden");$("progressActivity").dataset.state=job.status||"running";
   $("progressTitle").textContent=job.label||"Build running";$("progressStatus").textContent=friendlyStatus(job.status);
   const rawTask=String(job.current_task||"");const task=rawTask.toLowerCase();
   $("currentTask").textContent=job.status==="queued"?(rawTask||"Waiting in the operation queue…"):/resolve|download|dependenc/.test(task)?"Resolving dependencies":/compile|kotlin|javac/.test(task)?"Compiling code":/test|lint|check/.test(task)?"Running checks":/assembl|package|merge|bundle/.test(task)?"Packaging app":/wait|queue/.test(task)?"Preparing build":rawTask||"Preparing build";
   $("currentTask").title=rawTask;
   const taskStartedAt=Date.parse(job.current_task_started_at||job.last_output_at||job.started_at||"");
   const taskAge=Number.isFinite(taskStartedAt)?Math.max(0,Math.floor((Date.now()-taskStartedAt)/1000)):null;
   const formatTaskAge=seconds=>{
    const total=Math.max(0,Math.floor(Number(seconds)||0)),hours=Math.floor(total/3600),minutes=Math.floor((total%3600)/60),remaining=total%60;
    return hours?hours+"h "+minutes+"m "+remaining+"s":minutes?minutes+"m "+remaining+"s":remaining+"s";
   };
   $("currentTaskElapsed").textContent=taskAge===null?"Waiting for task output":(job.status==="running"?"Running for ":"Step time ")+formatTaskAge(taskAge);
   $("elapsed").textContent=formatTime(job.elapsed_seconds);
   $("lastOutput").textContent=job.last_output_at?new Date(job.last_output_at).toLocaleTimeString():"—";
   $("exitCode").textContent=job.exit_code===null?"—":String(job.exit_code);
   $("buildLog").textContent=lastLog||job.tail||"Waiting for build output…";$("buildLog").scrollTop=$("buildLog").scrollHeight;
   const logLines=String(lastLog||job.tail||"").split(/\r?\n/).filter(Boolean).length;
   $("liveLogMeta").textContent=logLines?logLines+" lines · updated live":"Waiting for task output";
   const age=job.last_output_at?Math.max(0,Math.floor((Date.now()-new Date(job.last_output_at).getTime())/1000)):0;
   $("quietNotice").textContent=job.status==="running"&&age>45
    ?"No recent build output for "+age+"s. "+(rawTask||"The current Gradle task")+" has been running for "+(taskAge===null?"an unknown time":formatTaskAge(taskAge))+". Gradle may be resolving dependencies or waiting on a task; the build can still be active."
    :"";
   const active=job.status==="queued"||job.status==="running";
   $("cancelBuild").disabled=!active;$("viewResult").disabled=!terminal;
   $("viewResult").textContent=terminal?"View result":active?"Build running…":"Status unavailable";
   renderBuildAvailability();
   const tone=job.status==="failed"?"status-danger":job.status==="completed"?"status-success":"status-warning";
   $("progressStatus").classList.remove("status-danger","status-success","status-warning");$("progressStatus").classList.add(tone);
  }else if(purpose==="source"){
   $("syncState").textContent=job.status==="completed"?"Ready":friendlyStatus(job.status);
   const syncFailed=isTerminalJob(job.status)&&job.status!=="completed";$("syncFeedback").textContent=syncFailed?"Could not prepare this branch. Review the operation output and retry.":"";$("syncFeedback").classList.toggle("hidden",!syncFailed);
  }else if(purpose==="branch-fetch"){
   const fetchFailed=isTerminalJob(job.status)&&job.status!=="completed";$("branchNotice").textContent=fetchFailed?"Remote branch fetch did not complete. Retry Fetch branches.":"";$("branchNotice").classList.toggle("hidden",!fetchFailed);
  }else if(purpose==="install"){
   const label=lastInstallAction==="installrelease"?"Release APK":"Debug APK";
   $("installFeedback").classList.remove("hidden");$("installDiagnostics").classList.remove("hidden");
   $("installFeedback").textContent=isTerminalJob(job.status)?(job.status==="completed"?"Android Package Installer was requested for "+label+". Complete the confirmation in Android.":"Could not open the installer for "+label+". Open Transfer diagnostics for details."):"Preparing "+label+" installer hand-off…";
   $("installLog").textContent=job.output||job.tail||"Waiting for Termux to request the Android installer…";$("installLog").scrollTop=$("installLog").scrollHeight;
  }else if(purpose==="import"){
   $("githubImportFeedback").textContent=job.status==="completed"?"Repository imported. Loading the project profile…":isTerminalJob(job.status)?"Import could not be completed. Review the message and retry.":"Importing repository…";
  }else if(purpose==="studio-update"){
   $("updateText").textContent=job.status==="completed"?"DevConsole update installed. Studio is restarting…":isTerminalJob(job.status)?"DevConsole update failed. Review the operation details and retry.":"Applying the selected DevConsole update…";
  }else if(purpose==="action"){
   $("releaseSigningFeedback").textContent=job.status==="completed"?"Completed.":job.status==="failed"?"Could not complete this action. Review the settings and retry.":friendlyStatus(job.status);
  }else if(purpose==="device"){
   $("deviceSetupFeedback").textContent=job.status==="completed"?"The Termux setting was updated. Recheck device readiness.":job.status==="failed"?"The setting could not be applied. Retry or review the Termux output.":"Applying the Termux setting…";
  }else if(purpose==="copy"){
   const label=lastCopyAction==="copyrelease"?"Release APK":"Debug APK";
   $("installFeedback").classList.remove("hidden");$("installDiagnostics").classList.remove("hidden");
   $("installFeedback").textContent=isTerminalJob(job.status)?(job.status==="completed"?label+" copied to Android Downloads. Open Downloads to install it.":label+" could not be copied. Open Transfer diagnostics for details."):"Copying "+label+" to Android Downloads…";
   $("installLog").textContent=job.output||"Preparing the versioned APK copy…";
  }
 }
 async function startAction(action,inputs,label,returnJob=false,purpose="action",networkMode=null){
  beginOperation(purpose,label||action,"Starting "+(label||action)+"…");
  const payload={action,inputs:inputs||[],confirmed:true};
  if(networkMode==="offline"||networkMode==="online")payload.network_mode=networkMode;
  let started;try{started=await postWithQueue("/api/action",payload,label||action);}
  catch(error){operationFailure(error.message,false,purpose);throw error;}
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
   await refreshState();synced=profile.branch===selectedBranch&&!!profile.build_head;
   $("syncBranch").textContent=selectedBranch;$("syncProject").textContent=profile.name;
   $("syncState").textContent=synced?"Ready":"Not ready";
   $("sourceHead").textContent=shortRevision(profile.source_head||profile.source_commit);$("worktreeHead").textContent=shortRevision(profile.build_head||profile.build_commit);
    $("sourceHeadFull").textContent=profile.source_head||profile.source_commit||"Not available";$("worktreeHeadFull").textContent=profile.build_head||profile.build_commit||"Not available";
   if(!synced)throw new Error("Sync finished, but Studio could not confirm a ready build worktree for the selected branch.");
   forceFreshSync=false;
   saveBranchWorkflowState();
   $("syncFeedback").textContent="";$("syncFeedback").classList.add("hidden");return job;
  }catch(error){
   synced=false;$("syncState").textContent="Not ready";$("syncFeedback").textContent="Could not prepare this branch. Review the operation output and retry.";$("syncFeedback").classList.remove("hidden");throw error;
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
  if(buildSubmitting||(activeJob&&!jobDone))reason="A build is already running.";
  else if(hasStartedBuild()&&!buildRetryRequested)reason="This workflow has already started. Use Build Again to retry the same configuration.";
  else if(!profile||!selectedProfileSlug)reason="Select a project before starting a build.";
  else if(!synced||!selectedBranch||profile.branch!==selectedBranch)reason="Prepare the selected branch before starting a build. Return to Prepare and sync this branch.";
  else if(local){
   if(jdkLoading||jdkInstalling||jdkRepairing)reason=jdkInstalling?"Wait for JDK installation and verification to finish.":"Wait for automatic JDK detection to finish.";
   else if(!jdkInspection||jdkLastLoadedSlug!==selectedProfileSlug)reason="Wait for automatic JDK detection to finish.";
   else if(!jdkInspection.ok||!jdkInspection.selected)reason="Install or select a healthy JDK compatible with this project's Gradle requirements.";
   else if(projectHasMissingJdkToolchain(jdkInspection))reason="Install the missing Java toolchain before starting a build.";
   else if(selection!==savedSelection||(selection==="custom"&&selectedHome!==savedHome))reason="Save the changed JDK preference before starting a build.";
  }
  if(!reason&&task==="release"&&local&&(!profile.local_keystore_configured||profile.signing_mode!=="local"))
   reason="Configure and enable the existing production signing key before a local Release build.";
  if(!reason&&!local&&!$("workflowSelect").value)reason="Select a GitHub Actions workflow before starting a build.";
  if(!reason&&!local&&task==="release"&&profile){
   const releaseRef=(profile.github_release_ref||"main").trim()||"main";
   if(profile.branch!==releaseRef)reason="Select the configured GitHub Release branch before starting this build.";
  }
  button.disabled=!!reason;
  button.setAttribute("aria-disabled",String(!!reason));
  button.title=reason||"Start the selected build.";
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
  if(project.gradle_version)parts.push("Gradle "+project.gradle_version);else parts.push("Gradle version not detected");
  if(project.agp_version)parts.push("AGP "+project.agp_version+" · "+(project.agp_version_confidence||"unknown")+" confidence · "+(project.agp_version_source||"source not recorded"));
  if(project.minimum_java)parts.push("minimum JDK "+project.minimum_java);
  if(project.agp_compatibility_unknown)parts.push("Automatic JDK selection/install paused: AGP compatibility is unknown.");
  if(selected)parts.push("selected Java "+selected.version+" · "+selected.home);
  $("jdkDetails").textContent=parts.join(" · ")+(inspection.project_directory?"\n"+inspection.project_directory:"");
  $("jdkDetails").style.whiteSpace="pre-line";
  const warnings=inspection.warnings||[];
  if(warnings.length)$("jdkDetails").textContent+="\n"+warnings.join("\n");
  const rejectedCandidates=candidates.filter(item=>!item.healthy||!item.compatible).slice(0,4);
  if(rejectedCandidates.length){
   const details=rejectedCandidates.map(item=>{
    const version=item.version||item.major||"unknown";
    const reason=!item.healthy?(item.reason||"JDK health check failed."):(item.compatibility_reason||"Not compatible with this project.");
    return "Java "+version+" · "+item.home+": "+reason;
   });
   $("jdkDetails").textContent+="\nJDK candidate diagnostics:\n"+details.join("\n");
  }
  const missingToolchain=(inspection.warnings||[]).some(item=>String(item).startsWith("Project toolchain JDK(s) not currently installed:"));
  const needsJdkInstall=!inspection.ok||missingToolchain;
  if(jdkOptions&&(needsJdkInstall||jdkManagerMissing))jdkOptions.open=true;
  if(inspection.ok&&!missingToolchain){
   $("jdkStatus").textContent=mode==="custom"?"Manual override":"Auto · Java "+selected.version;
   $("jdkStatus").className="pill jdk-status";
  }else{
   $("jdkStatus").textContent=missingToolchain&&inspection.ok?"Java toolchain missing":"JDK unavailable";
   $("jdkStatus").className="pill jdk-status status-result-warning";
   if(!inspection.ok)$("jdkDetails").textContent+="\n"+(inspection.error||"No compatible JDK is available.");
  }
  const cannotAutoInstall=!!(project.gradle_agp_conflict||project.agp_compatibility_unknown);
  const savedMode=(profile&&profile.jdk_selection)||"auto";
  const showInstaller=needsJdkInstall&&mode==="auto"&&savedMode==="auto"&&!cannotAutoInstall&&!jdkManagerMissing;
  $("installCompatibleJdk").classList.toggle("hidden",!showInstaller);
  $("installCompatibleJdk").disabled=jdkLoading||jdkInstalling;
  $("installCompatibleJdk").textContent=jdkInstalling?"Installing compatible JDK…":"Install compatible JDK";
  const changed=mode!==savedMode||(mode==="custom"&&homeSelect.value!==savedHome);
  $("saveJdkPreference").classList.toggle("hidden",!changed);
  $("saveJdkPreference").disabled=!changed||jdkLoading||(mode==="custom"&&!homeSelect.value);
  $("saveJdkPreference").textContent="Save JDK preference";
  renderBuildAvailability();
 }
 async function loadJdkSettings(force=false){
  if(!selectedProfileSlug||!profile){renderBuildAvailability();return null;}
  if(jdkLoading){renderBuildAvailability();return null;}
  if(!force&&jdkInspection&&jdkLastLoadedSlug===selectedProfileSlug){renderJdkSettings();return jdkInspection;}
  const expected=selectedProfileSlug;
  jdkLoading=true;$("jdkFeedback").textContent="Checking Java compatibility…";
  $("jdkStatus").textContent="Checking…";$("saveJdkPreference").disabled=true;renderBuildAvailability();
  try{
   const data=await api("/api/jdk");
   if(expected!==selectedProfileSlug)return null;
   jdkInspection=data;jdkLastLoadedSlug=expected;jdkManagerMissing=false;
   $("jdkSelection").value=(profile&&profile.jdk_selection)||"auto";
   renderJdkSettings();
   $("jdkFeedback").textContent=data.ok?"Compatible Java is ready.":"Java setup needs attention. Open Java settings for details.";
   return data;
  }catch(error){
   if(expected===selectedProfileSlug){
    jdkInspection=null;jdkLastLoadedSlug=expected;jdkManagerMissing=error.status===503;
    $("jdkStatus").textContent=jdkManagerMissing?"JDK manager missing":"Check failed";
    $("jdkDetails").textContent=error.message;
    $("jdkFeedback").textContent=jdkManagerMissing
     ?"DevConsole can try to restore the missing JDK manager.":"Could not inspect this project's JDK.";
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
  $("jdkFeedback").textContent="Restoring the JDK manager from the recorded DevConsole source checkout…";
  try{
   const result=await api("/api/jdk/repair",{method:"POST",body:"{}"});
   jdkInspection=result;jdkLastLoadedSlug=selectedProfileSlug;jdkManagerMissing=false;
   $("jdkSelection").value=(profile&&profile.jdk_selection)||"auto";
   renderJdkSettings();
   $("jdkFeedback").textContent=result.ok?"DevConsole JDK tools repaired. A compatible JDK is ready.":"DevConsole JDK tools repaired. Install the compatible JDK to continue.";
  }catch(error){
   jdkManagerMissing=error.status===503;
   $("jdkDetails").textContent=error.message;
   $("jdkFeedback").textContent=error.message;
   renderJdkSettings();
  }finally{
   jdkRepairing=false;button.disabled=false;button.textContent="Repair DevConsole JDK tools";
   renderJdkSettings();renderBuildAvailability();
  }
 }
 async function installCompatibleJdk(){
  if(($("jdkSelection").value||"auto")!=="auto")
   throw new Error("Switch this project's JDK selection to Auto before installing a compatible JDK.");
  const accepted=await confirmAction(
   "DevConsole will refresh Termux package indexes and install only the OpenJDK version(s) required by this project's Gradle and Java toolchain settings. This needs an internet connection and device storage. Project source files will not be changed. Continue?",
   "Install compatible JDK","Install JDK"
  );
  if(!accepted)return;
  jdkInstalling=true;$("installCompatibleJdk").disabled=true;renderBuildAvailability();
  $("jdkFeedback").textContent="Installing the project-compatible Termux OpenJDK package(s)…";
  try{
   const job=await runJobRequest("/api/jdk/install",{},"jdk-install");
   if(job.status!=="completed")
    throw new Error((job.output||"Termux could not install a compatible JDK.").slice(-1200));
   jdkInspection=null;jdkLastLoadedSlug="";
   const refreshed=await loadJdkSettings(true);
   const missingToolchain=refreshed&&(refreshed.warnings||[]).some(item=>String(item).startsWith("Project toolchain JDK(s) not currently installed:"));
   if(!refreshed||!refreshed.ok||missingToolchain)
    throw new Error((refreshed&&refreshed.error)||"Installation finished, but DevConsole could not verify every required JDK.");
   $("jdkFeedback").textContent="Compatible JDK installed and verified. Local builds are ready.";
   notify("Compatible JDK installed and verified.","success");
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
