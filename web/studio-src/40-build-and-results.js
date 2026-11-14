 function renderMode(){
  document.querySelectorAll(".mode-choice").forEach(n=>n.classList.toggle("selected",n.querySelector("input").value===executionMode));
  document.querySelector('input[name="executionMode"][value="'+executionMode+'"]').checked=true;
  $("workflowPanel").classList.toggle("hidden",executionMode!=="github");
  $("jdkPanel").classList.toggle("hidden",executionMode==="github");
  $("modeNote").textContent="Online builds can download missing Gradle dependencies. Offline builds use what is already cached on this phone.";$("modeNote").classList.toggle("hidden",executionMode==="github");
  if(executionMode!=="github"&&profile&&!jdkInspection&&!jdkLoading)loadJdkSettings().catch(error=>{const feedback=$("jdkFeedback");if(feedback)feedback.textContent=error.message;});
  if(executionMode==="github"&&!workflowsLoaded){workflowsLoaded=true;loadWorkflows();}
  renderBuildAvailability();
 }
 async function loadWorkflows(){
  $("workflowSelect").innerHTML='<option value="">Loading workflows…</option>';
  try{
   const data=await api("/api/workflows");$("workflowSelect").innerHTML="";
   if(!data.available){const opt=document.createElement("option");opt.value="";opt.textContent="Unavailable";$("workflowSelect").append(opt);syncCustomSelect($("workflowSelect"));$("workflowHint").textContent=data.error||"GitHub Actions unavailable.";renderBuildAvailability();return;}
   data.workflows.forEach(w=>{const opt=document.createElement("option");opt.value=w.path;opt.textContent=w.name;opt.title=w.path;$("workflowSelect").append(opt);});syncCustomSelect($("workflowSelect"));$("workflowFilePath").textContent=$("workflowSelect").value||"Select a workflow to see its file path.";
   $("workflowHint").textContent=data.workflows.length?data.workflows.length+" workflow(s) available. Select the workflow that builds this project.":"No workflows were found in this repository.";
   renderBuildAvailability();
  }catch(e){$("workflowHint").textContent=e.message;renderBuildAvailability();}
 }
 function renderReleaseSigning(){
  const panel=$("releaseSigningPanel"),release=$("buildKind").value==="release";
  panel.classList.toggle("hidden",!release);
  if(!release){
   renderBuildAvailability();
   return;
  }
  const hasKey=!!(profile&&profile.local_keystore_configured);
  const localMode=!!(profile&&profile.signing_mode==="local");
  const showForm=!hasKey||editingReleaseKey;
  $("releaseSigningStatus").textContent=!hasKey?"Setup required":localMode?"Ready · Local key":"Key saved · Not enabled";
  $("releaseSigningForm").classList.toggle("hidden",!showForm);
  $("releaseSigningReady").classList.toggle("hidden",showForm);
  if(profile&&profile.local_keystore_alias&&!$("releaseKeyAlias").value)$("releaseKeyAlias").value=profile.local_keystore_alias;
  if(!hasKey){
   $("releaseSigningContext").textContent="A signed Release APK is required to update the release app already installed on this phone.";
   $("releaseSigningNotice").textContent="Select your existing production keystore. Do not generate a new key for an app that is already installed.";
  }else if(!localMode){
   $("releaseSigningContext").textContent="The existing keystore is saved, but local Release signing is not enabled yet.";
   $("releaseSigningReadyNote").textContent="Validated keystore found (alias: "+(profile.local_keystore_alias||"configured")+"). Enable Local Termux signing below before building.";
  }else{
   $("releaseSigningContext").textContent="Your existing production key is ready. DevConsole will ask for the passwords when you start the Release build.";
   $("releaseSigningReadyNote").textContent="Local Termux signing is ready · alias: "+(profile.local_keystore_alias||"configured")+". The key itself stays in private Termux storage.";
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
   $("signerPinStatus").textContent=profile.expected_signer_invalid?"Invalid profile fingerprint":pinned?"Publisher pin active":"No publisher pin";
   $("signerPinStatus").className="pill "+(pinned?"status-result-success":"status-result-warning");
   const history=Array.isArray(profile.signer_rotation_history)?profile.signer_rotation_history:[];
   const historyList=$("signerRotationHistory");historyList.replaceChildren();
   if(!history.length){const empty=document.createElement("li");empty.textContent="No signer pin changes recorded.";historyList.appendChild(empty);}
   else history.slice(-10).reverse().forEach(entry=>{
    const item=document.createElement("li");
    item.textContent=(entry.at||"Unknown date")+" · "+String(entry.action||"change").replaceAll("_"," ")+" · "+(entry.old_sha256||"none")+" → "+(entry.new_sha256||"cleared");
    historyList.appendChild(item);
   });
  }
  if(executionMode==="github"&&profile){
   const releaseRef=(profile.github_release_ref||"main").trim()||"main";
   if(profile.branch!==releaseRef){
    $("releaseSigningContext").textContent="This project's GitHub Release ref is configured as "+releaseRef+". Select that branch for a GitHub Release, or build the selected branch locally.";
   }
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
   ?"Runs these configured Gradle tasks before the selected build: "+validationTasks
   :"No validation tasks are configured for this project. Set GRADLE_VALIDATE_TASKS in its project profile to enable this option.";
  validationOption.classList.toggle("hidden",executionMode==="github"||$("buildKind").value==="validate");
  $("executionTitle").textContent=executionLabels[executionMode]+" · "+$("buildKind").selectedOptions[0].textContent;
  $("executionSub").textContent=executionMode==="github"?"Builds remotely on GitHub.":"Builds a separate working copy on this phone.";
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
  const execution=executionMode==="github"?"The selected GitHub Actions workflow will execute repository-controlled build scripts and plugins on its runner.":"Gradle build scripts, plugins, wrapper code and preparation scripts will execute on this phone with the Termux app user permissions.";
  const message="Project execution trust is required before Gradle code can run.\n\nRepository: "+repository+"\nBranch: "+branch+"\nCommit: "+(commit||"unavailable")+"\nTask: "+task+"\n\n"+execution+"\n\nThis is NOT a sandbox. Local imported code may read or change files accessible to Termux. DevConsole filters unrelated credentials from Gradle\u2019s environment, but same-user file access cannot be reliably blocked. Trust is reset when the repository, branch, commit or tracked working-tree changes.\n\nTrust this exact project state and allow the build to continue?";
  if(!current.identity)throw new Error(current.reason||"The selected project has no stable repository/branch/commit identity. Sync the selected branch before building.");
  if(!(await confirmAction(message,"Review project execution trust","Trust this project")))throw new Error("Project execution trust was not granted. No Gradle code was executed.");
  const accepted=await api("/api/trust/accept",{method:"POST",body:JSON.stringify({identity:current.identity})});
  if(!accepted.trusted)throw new Error("The project changed while trust confirmation was open. Review the current project state again.");
  if(profile)profile.project_trust=accepted;
  renderProject();
  return accepted;
 }
 async function startBuild(inputs){
  if(buildSubmitting||(activeJob&&!jobDone))return null;
  if(hasStartedBuild()&&!buildRetryRequested)throw new Error("This workflow has already started. Use Build Again to retry the same configuration.");
  buildRetryRequested=false;
  buildSubmitting=true;renderBuildAvailability();
  try{
   if(!synced||!selectedBranch||!profile||profile.branch!==selectedBranch)throw new Error("Prepare the selected branch before starting a build. Return to Prepare and sync this branch.");
   const task=$("buildKind").value,workflow=$("workflowSelect").value;
   await ensureProjectTrust(task);
   const localSigningConsent=task==="release"&&executionMode!=="github"&&profile&&profile.signing_mode==="local";
   if(localSigningConsent){
    const accepted=await confirmAction("You are authorizing this trusted Gradle project to access the local Release signing material for this build. Its build scripts and plugins can read the keystore file and the signing environment variables needed by the build. DevConsole removes unrelated credentials, but these four signing values are intentionally provided to Gradle for this operation. Do not continue for code you do not personally trust.\n\nRepository: "+(profile.repo||"Local project")+"\nBranch: "+profile.branch+"\nCommit: "+(profile.build_head||"unavailable")+"\n\nAllow Gradle access to this signing material for this Release build?","Local Release signing risk","Allow signing access");
    if(!accepted)throw new Error("Local Release signing was cancelled. No signing material was passed to Gradle.");
   }
   if(executionMode!=="github"){
    const inspection=await loadJdkSettings(!jdkInspection||jdkLastLoadedSlug!==selectedProfileSlug);
    if(!inspection||!inspection.ok)throw new Error((inspection&&inspection.error)||"A compatible, healthy JDK is required for local Gradle builds. Use Repair DevConsole JDK tools if the manager is missing.");
    const missingToolchain=projectHasMissingJdkToolchain(inspection);
    if(missingToolchain)throw new Error("This project needs an additional Java toolchain JDK. Use Install compatible JDK in the Project JDK panel before building.");
    const selectedMode=$("jdkSelection").value||"auto",savedMode=(profile&&profile.jdk_selection)||"auto";
    const selectedHome=selectedMode==="custom"?$("jdkHomeSelect").value:"";
    if(selectedMode!==savedMode||(selectedMode==="custom"&&selectedHome!==(profile.jdk_home||"")))
     throw new Error("Save the changed JDK preference before starting the build.");
   }
    if(executionMode==="github"&&!workflow)throw new Error("Select a GitHub Actions workflow.");
   if(task==="release"&&executionMode==="github"&&profile){
    const releaseRef=(profile.github_release_ref||"main").trim()||"main";
    if(profile.branch!==releaseRef)throw new Error("This project's GitHub Release ref is configured as "+releaseRef+". Select that branch or change GITHUB_RELEASE_REF in the project profile.");
   }
   if(executionMode!=="github"&&task==="release"&&(!profile.local_keystore_configured||profile.signing_mode!=="local"))throw new Error("Release signing is not ready. Configure the existing production keystore in the Release signing section above, then enable Local Termux signing.");
   if(executionMode!=="github"&&task!=="validate"&&$("runProjectValidation").checked){
     const validationTasks=String(profile&&profile.gradle_tasks&&profile.gradle_tasks.validate||"").trim();
     if(!validationTasks)throw new Error("No project validation tasks are configured. Set GRADLE_VALIDATE_TASKS in this project's profile before enabling pre-build validation.");
     $("progressTitle").textContent="Running project validation before build…";
     $("viewResult").disabled=true;
     await startAction("validate",[],"Project tests, lint and validation tasks",false,"action",executionMode);
    }
   $("viewResult").disabled=true;$("viewResult").textContent="Build running…";
   try{
    if(task==="build"||task==="release"){lastBuildTask=task;saveBuildPreference(selectedProfileSlug,task);}
    const job=await runJobRequest("/api/build",{task:task,mode:executionMode,branch:profile.branch,workflow:workflow,inputs:inputs||[],signing_consent:!!localSigningConsent},"build");
    if(job.status==="missing")return job;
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
  try{await api("/api/jobs/"+activeJob+"/cancel",{method:"POST",body:"{}"});$("progressTitle").textContent="Cancellation requested…";}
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
    ?record.filename+" · "+formatBytes(Number(record.size_bytes)||0)+" · Validation: "+validationState+
     ((record.validation&&record.validation.version_name)||(record.validation&&record.validation.version_code)
      ?" · "+[record.validation.version_name,record.validation.version_code].filter(Boolean).join(" / "):"")
    :(item.kind==="aab"?"Build a Release AAB to enable download":"Build this variant to generate an APK");
   if(!ready){
    hint.textContent=record
     ?"Artifact is not available for download: validation is "+validationState+". "+((record.validation&&record.validation.missing_tools||[]).join(", ")||"Review the validation report or rebuild.")
     :lastBuildStatus==="completed"
      ?"The latest build did not produce this artifact."
      :"Only outputs from the latest successful build are shown here.";
    hint.className="artifact-action-hint missing";
   }else if(item.kind==="aab"){
    hint.textContent="Ready for Google Play Console. An AAB cannot be installed directly on your phone.";
    hint.className="artifact-action-hint ready";
   }else if(deviceReadiness&&!deviceReadiness.downloads_ready){
    hint.textContent="APK ready. Enable Downloads access in Device readiness to export it.";
    hint.className="artifact-action-hint warning";
   }else if(deviceReadiness&&deviceReadiness.downloads_ready){
    hint.textContent="Ready to copy into Android Downloads. Android will ask before installation.";
    hint.className="artifact-action-hint ready";
   }else{
    hint.textContent="APK ready. Downloads access will be checked when you copy it.";
    hint.className="artifact-action-hint ready";
   }
   if(ready)readyCount++;
  }
  const remoteCompleted=lastBuildStatus==="completed"&&!!lastBuildRemoteUrl;
  $("artifactOverviewStatus").textContent=remoteCompleted?"GitHub Actions":readyCount?readyCount+" available":"None available";
  $("artifactOverview").textContent=remoteCompleted
   ?"This build completed on GitHub Actions. Open the matching workflow run below to review its artifacts."
   :readyCount===1?"1 artifact from the latest successful build is available."
   :readyCount>1?readyCount+" artifacts from the latest successful build are available."
   :lastBuildStatus==="failed"||lastBuildStatus==="cancelled"||lastBuildStatus==="interrupted"
    ?"The latest build did not complete. Outputs from earlier builds are not shown as current results; use Recent builds to revisit older build records."
    :lastBuildStatus==="completed"?"The latest build completed, but no APK or AAB output was found. Check build diagnostics."
    :"No artifacts from a successful build are available yet.";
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
  const status=lastJobPurpose==="build"?lastBuildStatus:"";
  const success=status==="completed";
  const remoteRunUrl=safeGitHubRunUrl(lastBuildRemoteUrl);
  const remoteCard=$("githubResultCard"),remoteLink=$("githubResultUrl");
  remoteCard.classList.toggle("hidden",!remoteRunUrl||!success);
  if(remoteRunUrl){remoteLink.href=remoteRunUrl;remoteLink.textContent="Open matching workflow run";}
  else remoteLink.removeAttribute("href");
  $("resultHeading").textContent=success?"Build completed":status==="cancelled"?"Build cancelled":status==="failed"?"Build failed":"Build result";
  $("resultHeading").classList.remove("result-heading-success","result-heading-danger","result-heading-warning");
  $("resultHeading").classList.add(success?"result-heading-success":status==="failed"?"result-heading-danger":"result-heading-warning");
  $("resultSummary").textContent=success?"Build completed. Checking available APKs…":status==="cancelled"?"The build was cancelled. Open diagnostics to inspect the last completed task.":status==="failed"?"The build failed. Open diagnostics for the detailed output.":"Start a build to see its result and available APKs.";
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
   ?"Build completed on GitHub Actions. Open the matching workflow run to view its artifacts."
   :availableCount===0?"Build completed, but no APK or AAB was produced. Check build diagnostics."
   :availableCount===1?"Build completed. One artifact is available."
   :"Build completed. "+availableCount+" artifacts are available.";
  $("resultLog").textContent=lastLog||"No logs for this operation.";
  const lines=String(lastLog||"").split(/\r?\n/).filter(Boolean).length;
  $("resultLogMeta").textContent=lines?lines+" lines · saved locally":"No log output";
  $("resultLogState").textContent=lastLog?"Saved":"No log";
 }
 async function runInstall(action){
  lastInstallAction=action;
  const button=action==="installrelease"?$("installRelease"):$("installDebug");
  const artifact=action==="installrelease"?profile.release_apk:profile.debug_apk;
  const label=action==="installrelease"?"Release APK":"Debug APK";
  if(!artifact||!artifact.exists)throw new Error(label+" is not available yet.");
  button.disabled=true;$("installFeedback").classList.remove("hidden");$("installDiagnostics").classList.remove("hidden");setInstallFeedbackTone(null);
  $("installFeedback").textContent="Opening Android Package Installer for "+label+"…";
  $("installLog").textContent="Starting Termux installer hand-off…";
  try{
   beginOperation("install","Opening Android Package Installer for "+label,"Requesting the installer hand-off from Termux…");
   let started;
   try{started=await api("/api/action",{method:"POST",body:JSON.stringify({action:action,inputs:[],confirmed:true})});}
   catch(error){operationFailure(error.message,false,"install");throw error;}
   const job=await pollJob(started.job_id,"install");
   if(job.status!=="completed"){
    setInstallFeedbackTone("warn");$("installFeedback").textContent="Android's installer could not be opened. See Transfer diagnostics.";
    $("installLog").textContent=(job.output||"The Termux installer action failed.").slice(-1800);return;
   }
   setInstallFeedbackTone("ok");$("installFeedback").textContent="Android Package Installer was requested. Complete the confirmation on Android; this request does not confirm that installation finished.";
   $("installLog").textContent=(job.output||"Termux accepted the installer request.")+"\n\nIf Android's installer did not appear, open Downloads and tap the versioned APK copy.";
  }catch(error){setInstallFeedbackTone("warn");$("installFeedback").textContent="Could not request Android Package Installer. See Transfer diagnostics.";$("installLog").textContent=error.message;}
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
  $("installFeedback").textContent="Copying "+label+" to Android Downloads…";
  $("installLog").textContent="Creating a versioned copy. The original build artifact will not be changed.";
  try{
   const result=await startAction(action,[],label,true,"copy");
   if(result.status==="completed"){
    setInstallFeedbackTone("ok");$("installFeedback").textContent=label+" copied to Android Downloads. Open Downloads when you are ready to install it.";
    $("installLog").textContent=result.output||"Copy completed.";await refreshDeviceReadiness().catch(()=>{});
    setArtifactCopyFeedback(kind,"Copied to Android Downloads. Open Downloads to install it.","ready");
   }
  }catch(error){
   setInstallFeedbackTone("warn");$("installFeedback").textContent="Could not copy "+label+" to Downloads. See Transfer diagnostics.";
   setArtifactCopyFeedback(kind,"Copy failed. Check Transfer diagnostics for details.","warning");$("installLog").textContent=error.message;
  }finally{button.disabled=!(artifact&&artifact.exists);}
 }
 async function downloadCurrentArtifact(label,button){
  const index=lastBuildArtifacts.findIndex(record=>record&&record.label===label&&
   typeof record.filename==="string"&&typeof record.relative_path==="string");
  if(lastBuildStatus!=="completed"||!lastBuildJobId||index<0)
   throw new Error(label+" is not available from the latest successful build.");
  if(lastBuildRemoteUrl)
   throw new Error("This artifact belongs to a GitHub Actions run. Open the matching workflow run to download it.");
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
  const buildLogId=lastBuildJobId||(lastJobPurpose==="build"?lastJobId:"");
  if(buildLogId){
   try{return await api("/api/jobs/"+buildLogId+"/log",{raw:true});}
   catch(e){console.warn("Could not retrieve complete saved build log; using visible output.",e);}
  }
  return lastLog||$("resultLog").textContent;
 }
 async function copyLogs(){
  const content=await fetchFullLogs();
  await copyText(content);notify("Logs copied.","success");
 }
 async function downloadLogs(){
  const content=await fetchFullLogs();
  const blob=new Blob([content],{type:"text/plain"});
  const url=URL.createObjectURL(blob),a=document.createElement("a");a.href=url;a.download="devconsole-build.log";a.click();URL.revokeObjectURL(url);
 }
 async function shareLogs(){
  const content=await fetchFullLogs();
  try{
   const file=new File([content],"devconsole-build.log",{type:"text/plain"});
   if(navigator.share&&navigator.canShare&&navigator.canShare({files:[file]}))await navigator.share({files:[file],title:"DevConsole build logs"});
   else {const blob=new Blob([content],{type:"text/plain"});const url=URL.createObjectURL(blob),a=document.createElement("a");a.href=url;a.download="devconsole-build.log";a.click();URL.revokeObjectURL(url);}
  }catch(e){if(e.name!=="AbortError")notify(e.message);}
 }
