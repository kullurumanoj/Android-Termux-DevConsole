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
     const summary=data.latest_message?" · "+data.latest_message:"";
     $("updateText").textContent=automaticTrack?"DevConsole update available · "+(data.latest_short||"latest")+summary:switching?"A DevConsole source switch is available for "+data.branch+".":"A DevConsole update is available for "+data.branch+".";
     if(selectionChanged)$("updateText").textContent="The previous branch is no longer available. "+$("updateText").textContent;
     $("applyUpdate").textContent=switching?"Switch & update":"Update";$("applyUpdate").classList.remove("hidden");
    }else{
     $("updateText").textContent=automaticTrack?"DevConsole is up to date on the automatic update track.":"DevConsole is up to date on "+data.branch+".";
     if(selectionChanged)$("updateText").textContent="The previous branch is no longer available. "+$("updateText").textContent;
     $("applyUpdate").classList.add("hidden");
    }
   }catch(error){
    updateCommit="";checkedUpdateBranch="";$("applyUpdate").classList.add("hidden");
    $("updateTechnicalDetails").classList.remove("hidden");$("updateTechnicalText").textContent=error.message;
    $("updateText").textContent=refreshFailed?"Could not refresh source branches. Check GitHub access and retry.":"Could not check for updates. Check GitHub access and retry.";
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
    $("updateTechnicalDetails").classList.remove("hidden");$("updateTechnicalText").textContent=e.message;$("updateText").textContent="DevConsole source branches are unavailable. Tap Check to retry.";
   }
  }
  async function applyUpdate(){
   const target=checkedUpdateBranch||selectedSourceBranch,source=installedUpdateBranch||"current";
   if(!updateCommit||!target)return;
   const automaticTrack=target===DEVCONSOLE_UPDATE_TRACK;
   const switching=target!==source&&!automaticTrack;
   const message=switching
    ?"Switch the DevConsole source from "+source+" to "+target+"? Only the DevConsole CLI and dashboard runtime will be replaced. Your project checkout, project branches, build worktrees, profiles, signing files and build outputs will not be changed."
    :automaticTrack&&target!==source
     ?"Move DevConsole to its automatic update track ("+target+") and install the latest version? Only the DevConsole CLI and dashboard runtime will be replaced. Your project checkout, profiles, signing files and build outputs will not be changed."
     :"Update the DevConsole source from "+target+"? Only the DevConsole CLI and dashboard runtime will be replaced. Your project checkout, profiles, signing files and build outputs will not be changed.";
   if(!(await confirmAction(message,switching?"Switch DevConsole source":"Install Studio update",switching?"Switch & update":"Update")))return;
   let restartPending=false;
   $("applyUpdate").disabled=true;$("checkUpdates").disabled=true;$("updateBranch").disabled=true;closeSourceBranchMenu(false);
   try{
    beginOperation("studio-update",switching?"Switching DevConsole to "+target:"Updating DevConsole from "+target,"Submitting update to Termux…");
    let started;try{started=await postWithQueue("/api/update",{branch:target,commit_sha:updateCommit},"DevConsole update");}
    catch(error){operationFailure(error.message,false,"studio-update");throw error;}
    const job=await pollJob(started.job_id,"studio-update");
    if(job.status==="completed"){
     restartPending=true;
     $("updateText").textContent=switching?"DevConsole source switched to "+target+". Restarting Studio…":"DevConsole updated from "+target+". Restarting Studio…";
     setTimeout(()=>location.reload(),2500);
    }else notify((job.output||"Update failed.").slice(-1200));
   }catch(e){notify(e.message);}
   finally{
    if(!restartPending){$("applyUpdate").disabled=false;$("checkUpdates").disabled=false;$("updateBranch").disabled=false;}
   }
  }
 async function configureKeystore(){
  const file=$("releaseKeystoreFile").files[0],alias=$("releaseKeyAlias").value.trim(),password=$("releaseKeystorePassword").value;
  if(!file||!alias||!password)throw new Error("Choose your existing production keystore and enter its alias and password.");
  $("configureReleaseKey").disabled=true;
  $("releaseSigningFeedback").textContent="Uploading privately and validating the existing signing key…";
  try{
   const uploaded=await api("/api/keystore-upload",{method:"POST",headers:{"Content-Type":"application/octet-stream","X-File-Name":encodeURIComponent(file.name)},body:file});
   await startAction("localkey",[uploaded.path,alias,password],"Validating release keystore");
   await startAction("signmode",["local"],"Enabling Local Termux release signing");
   editingReleaseKey=false;
   await refreshState();renderExecution();
   $("releaseSigningFeedback").textContent="Production keystore validated and saved. Passwords are not retained.";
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
   throw new Error("Complete the keystore path, alias, first and last name, and password confirmation.");
  if(!/^[A-Za-z0-9_.-]{1,128}$/.test(alias))throw new Error("Use letters, numbers, dots, underscores or hyphens for the key alias.");
  if(!/^(~\/|\/|[A-Za-z0-9_.-])/.test(path)||!/[.]((jks)|(keystore))$/i.test(path))throw new Error("Enter a valid .jks or .keystore file path.");
  if(!Number.isInteger(validityYears)||validityYears<1||validityYears>100)throw new Error("Certificate validity must be between 1 and 100 years.");
  if(country&&!/^[A-Z]{2}$/.test(country))throw new Error("Country code must contain two letters, such as IN or US.");
  if(certificateFields.some(value=>value.length>128||/[,+=<>#;"\\]/.test(value)))throw new Error("Certificate fields must be at most 128 characters and cannot contain X.500 separator characters.");
  if(store.length<6)throw new Error("Use a password with at least 6 characters.");
  if(store!==storeConfirm)throw new Error("The password confirmation does not match.");
  const replacementWarning=editingReleaseKey
   ?"Changes the signing key for this project only. The old key file is kept, but apps signed with the new key normally cannot update installations signed with the old key."
   :"Creates a new signing identity for this project only. It normally cannot update an app signed with another key.";
  if(!await confirmAction(replacementWarning+" Continue?","Create new signing key",editingReleaseKey?"Use new key for this project":"Generate key"))return;
  const button=$("createReleaseKey");button.disabled=true;
  $("createReleaseKeyFeedback").textContent="Creating signing key…";
  try{
   const inputs=[path,alias,validityDays,first,last,unit,organization,city,state,country,store,key,...(editingReleaseKey?["replace"]:[])];
   await startAction("createkey",inputs,"Creating new release signing key");
   $("releaseKeyAlias").value=alias;editingReleaseKey=false;
   renderExecution();
   $("createReleaseKeyFeedback").textContent="New signing key saved. Passwords were not retained.";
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
  const restoredNavigation=navigation.view==="tools"&&["utilityHome","guideView","deviceChecksView","historyView","advancedView","backupView"].includes(navigation.utilityView)
   ?{version:1,view:"tools",utilityView:navigation.utilityView,step}
   :{version:1,view:"workflow",step};
  if(force||!sessionStorage.getItem(NAVIGATION_STORAGE_KEY))
   sessionStorage.setItem(NAVIGATION_STORAGE_KEY,JSON.stringify(restoredNavigation));
  if(force)buildPreferenceProfileSlug="";
  return true;
 }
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
    try{await restoreStudioPreferences(true);await refreshState().catch(()=>{});}catch(error){console.warn("Could not reapply the restored Studio preferences",error);}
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
  for(const unit of ["B","KiB","MiB","GiB","TiB"]){
   if(size<1024||unit==="TiB")return size.toFixed(1)+" "+unit;
   size/=1024;
  }
  return size.toFixed(1)+" TiB";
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
    if(!item.checksum_present)select.title="Restore is unavailable because the checksum file is missing.";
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
   "Delete this local backup and its checksum?\n\n"+item.name+"\n"+formatBackupSize(item.size_bytes)+"\n\nA GitHub Release copy is not affected. This cannot be undone.",
   "Delete saved backup","Delete backup"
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
   ?"Stop this restore? If file application is underway, DevConsole will attempt to roll back the file transaction. Package changes already completed after the file transaction was committed cannot be automatically undone."
   :"Stop this backup? An incomplete local archive will be cleaned up. A GitHub upload already accepted remotely may not be retractable.";
  if(!(await confirmAction(message,isRestore?"Cancel restore?":"Cancel backup?","Stop operation")))return;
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
  if(passphrase.length<12){feedback.textContent="Use an encryption passphrase with at least 12 characters.";notify("Encryption passphrase must be at least 12 characters.","error");return;}
  if(isBackup&&passphrase!==confirmation){feedback.textContent="The confirmation does not match the encryption passphrase.";notify("The passphrases do not match.","error");return;}
  let inputs=[],label="",confirmationText="";
  if(action==="backup-local"){
   label="Create encrypted local Termux snapshot";
   inputs=[passphrase,backupDestination,createPortableStudioPreferences()];
   if($("backupLightweight")&&$("backupLightweight").checked)inputs.push("lightweight");
   confirmationText="Create an encrypted backup in "+effectiveDestination+"? It will stay on this device.";
  }else if(action==="backup-github"){
   label="Create and upload encrypted Termux snapshot";
   inputs=[repoName,passphrase,backupDestination,createPortableStudioPreferences()];
   if($("backupLightweight")&&$("backupLightweight").checked)inputs.push("lightweight");
   confirmationText="Create an encrypted backup in "+effectiveDestination+" and upload it to a private GitHub repository? Only the encrypted archive is uploaded.";
  }else if(action==="restore-local"){
   label="Restore encrypted local Termux snapshot";
   inputs=[localPath,passphrase];
   confirmationText="Restore this local backup? Matching files will be replaced; unrelated files will remain.";
  }else{
   label="Restore encrypted Termux snapshot from GitHub";
   inputs=[repoName,releaseTag,passphrase];
   confirmationText="Download and restore this GitHub backup? The archive is verified before files are restored.";
  }
  if(action==="restore-local"||action==="restore-github"){
   if(!(await confirmAction(confirmationText,"Confirm Termux restore","Verify and restore")))return;
  }else if(!(await confirmAction(confirmationText,"Confirm encrypted backup","Create backup")))return;
  setBackupButtonsBusy(true);feedback.textContent=label+"…";
  try{
   const res=await startAction(action,inputs,label,false,"backup");
   const outText=String(res&&res.job&&res.job.output||"");
   if(!isBackup&&outText.includes("[RESTORE_WARNING]")){
    feedback.textContent="Restore applied files, but toolchain verification reported warnings. Run android-devconsole doctor --toolchain in Termux.";
    notify("Restore finished with toolchain warnings — check Live output or run doctor --toolchain.","warning");
   }else if(!isBackup&&outText.includes("[RESTART_REQUIRED]")){
    feedback.textContent="Restore finished. Restart the server in Termux: android-devconsole --web-stop && android-devconsole --web";
    notify("Restore complete — restart DevConsole in Termux to load updated files.","warning");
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
