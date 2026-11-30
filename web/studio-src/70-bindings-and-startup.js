 function bind(){
  const quickBtn=$("quickRebuild");
  if(quickBtn)quickBtn.onclick=async()=>{
   try{
    await selectProject();
    if(profile&&profile.branch){selectedBranch=profile.branch;branchSelectionManual=true;saveBranchWorkflowState();}
    if(branchFetchInProgress){
     await new Promise(resolve=>{
      const waitForFetch=()=>branchFetchInProgress?setTimeout(waitForFetch,100):resolve();
      waitForFetch();
     });
     if(branchFetchMessage&&navigator.onLine!==false)throw new Error(branchFetchMessage);
     if(branchFetchMessage)await loadBranches(true);
    }else if(navigator.onLine!==false){
     await fetchBranches(true);
    }else{
     // Offline Quick Build can use the last fetched remote-tracking SHA, but
     // still requires the same exact worktree/revision match as online builds.
     await loadBranches(true);
    }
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
  $("workspaceTools").onclick=()=>{if(document.body.dataset.appView==="tools")showStep(activeStep);else openWorkspaceTools();};
  $("toolsHeaderBack").onclick=()=>showStep(activeStep);
  $("openGuideTools").onclick=()=>showToolsView("guideView");
  $("openDeviceTools").onclick=()=>showToolsView("deviceChecksView");
  $("openHistoryTools").onclick=()=>showToolsView("historyView");
  $("openAdvancedTools").onclick=()=>showToolsView("advancedView");
  $("openBackupTools").onclick=()=>{showToolsView("backupView");loadBackupSnapshots(true);};
  $("runDevConsoleTests").onclick=async()=>{
   const button=$("runDevConsoleTests");button.disabled=true;
   try{
    showToolsView("utilityHome");
    const result=await startAction("selftest",[],"Complete DevConsole verification suite",false,"selftest");
    const output=String(result&&result.job&&result.job.output||"");
    notify(output.slice(-500)||"DevConsole verification completed.","success");
   }catch(error){notify("DevConsole verification failed: "+error.message,"error");}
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
    ?"This establishes the expected production publisher certificate. Future Release APK/AAB validation will reject a different signer."
    :previous&&!next
     ?"This removes publisher identity enforcement. Future Release artifacts may still have a mathematically valid signature but will no longer be checked against the previous publisher fingerprint."
     :"This changes the expected production publisher identity. Verify your Play App Signing/key-rotation plan before proceeding.";
   if(!await confirmAction(explanation+"\\n\\nCurrent: "+(previous||"not configured")+"\\nNew: "+(next||"cleared")+"\\n\\nThis change is recorded in the project audit history. Continue?","Confirm signer pin change",action))return;
   button.disabled=true;feedback.textContent="Saving the signer pin and recording the change…";
   try{
    const result=await api("/api/profile/signer",{method:"POST",body:JSON.stringify({sha256:next,confirmed:true})});
    if(!result.saved)throw new Error("The signer pin was not saved.");
    await refreshState();$("expectedSignerFingerprint").dataset.dirty="false";renderExecution();
    feedback.textContent=next?"Expected production signer saved. Release validation will enforce this fingerprint.":"Publisher pin cleared. Release identity will no longer be pinned.";
    notify("Expected production signer updated.","success");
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
    notify("Saved signing passwords forgotten on this device.","success");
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
     notify("The saved passwords no longer match this keystore. Enter them again.","warning");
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
  $("copyDebugPath").onclick=()=>copyText($("debugPath").textContent).then(()=>notify("Debug APK path copied.","success")).catch(error=>notify(error.message,"error"));
  $("copyReleasePath").onclick=()=>copyText($("releasePath").textContent).then(()=>notify("Release APK path copied.","success")).catch(error=>notify(error.message,"error"));
  $("copyAabPath").onclick=()=>copyText($("aabPath").textContent).then(()=>notify("Release AAB path copied.","success")).catch(error=>notify(error.message,"error"));
  $("downloadAab").onclick=()=>downloadCurrentArtifact("Release AAB",$("downloadAab")).catch(error=>notify(error.message,"error"));
  $("copyResultLog").onclick=()=>copyLogs().catch(e=>notify(e.message));$("shareResultLog").onclick=shareLogs;
  $("buildAgain").onclick=()=>{if(!hasStartedBuild()||!isTerminalJob(lastBuildStatus)){notify("The current build must finish before it can be retried.","warning");return;}buildRetryRequested=true;renderBuildAvailability();showStep(4);};
  $("newWorkflow").onclick=()=>{if(hasStartedBuild()&&!(lastJobPurpose==="build"&&jobDone&&isTerminalJob(lastBuildStatus))){notify("Wait until the current build reaches a confirmed final state before starting a new build.","warning");return;}clearBuildResumeStateForNewWorkflow();showStep(1);};
  $("refreshHistory").onclick=()=>loadHistory();
  $("downloadDiagnostics").onclick=()=>downloadDiagnostics().catch(error=>notify("Diagnostics download failed: "+error.message,"error"));
  $("exportBuildDiagnostics").onclick=event=>downloadDiagnostics(event.currentTarget).catch(error=>notify("Diagnostics download failed: "+error.message,"error"));
  $("exportResultDiagnostics").onclick=event=>downloadDiagnostics(event.currentTarget).catch(error=>notify("Diagnostics download failed: "+error.message,"error"));
  $("clearHistory").onclick=()=>clearHistory().catch(error=>notify(error.message,"error"));
  $("refresh").onclick=async()=>{
   const button=$("refresh");
   if(workspaceRefreshInProgress)return;
   workspaceRefreshInProgress=true;button.disabled=true;button.setAttribute("aria-busy","true");button.title="Refreshing workspace…";
   try{
    await refreshState();await loadHistory();
    if(activeJob&&lastJobPurpose==="build"){
     const jobId=activeJob;
     try{
      const data=await api("/api/jobs/"+encodeURIComponent(jobId)),job=data.job;updateJobUi(job,"build");
      if(isTerminalJob(job.status)){
       jobDone=true;lastBuildStatus=job.status;lastLog=job.output||lastLog;activeJob=null;rememberBuildJob(jobId);await loadHistory().catch(()=>{});
       renderBuildAvailability();$("viewResult").disabled=false;$("viewResult").textContent="View result";
      }else pollJob(jobId,"build").catch(error=>{$("quietNotice").textContent=error.message;});
     }catch(error){
      if(error.status!==404)throw error;
      forgetBuildJob();activeJob=null;lastJobId="";lastLog="";jobDone=false;lastBuildStatus="";lastBuildArtifacts=[];lastBuildRemoteUrl="";
      const message="The previous build record is no longer available, usually because Studio restarted. Check Termux/Gradle output before starting another build.";
      $("progressTitle").textContent="Build status unavailable";$("progressStatus").textContent="Unknown";$("buildLog").textContent=message;$("quietNotice").textContent=message;
      renderBuildAvailability();$("viewResult").disabled=true;$("viewResult").textContent="View result";$("cancelBuild").disabled=true;
      await restoreBuildProgress();
     }
    }else await restoreBuildProgress();
    if(activeStep===2)await loadBranches(false);
    if(activeStep===4)renderExecution();
   }catch(e){notify("Refresh failed: "+e.message);}
   finally{
    workspaceRefreshInProgress=false;button.disabled=false;button.removeAttribute("aria-busy");
    button.title="Refresh project state, build status and recent builds";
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
