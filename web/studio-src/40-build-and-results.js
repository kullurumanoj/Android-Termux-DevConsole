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
   if(executionMode!=="github"&&task!=="validate"&&$("runProjectValidation").checked){
     const validationTasks=String(profile&&profile.gradle_tasks&&profile.gradle_tasks.validate||"").trim();
     if(!validationTasks)throw new Error("No project validation tasks are configured. Set GRADLE_VALIDATE_TASKS in this project's profile before enabling pre-build validation.");
     $("viewResult").disabled=true;
     await startAction("validate",[],"Extra checks before build",false,"validate",executionMode);
    }
   $("viewResult").disabled=true;$("viewResult").textContent="Build running…";
   try{
    if(task==="build"||task==="release"){lastBuildTask=task;saveBuildPreference(selectedProfileSlug,task);}
    const job=await runJobRequest("/api/build",{task:task,mode:executionMode,branch:profile.branch,workflow:workflow,inputs:inputs||[],signing_consent:!!localSigningConsent,remember_signing_credentials:!!rememberSigningCredentials,allow_non_release_ref:allowNonReleaseRef},"build");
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
  $("resultSummary").textContent=isValidate?(status==="cancelled"?"Extra checks were cancelled, so the build did not run. See the log below for what finished.":"Extra checks failed, so the build did not run. See the log below for what went wrong."):(success?"Checking available files…":status==="cancelled"?"See the log below for what finished.":status==="failed"?"See the log below for what went wrong.":"Start a build to see results and APKs.");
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
