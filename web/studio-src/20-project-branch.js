  function renderSyncTimestamp(){
  const node=$("syncTimestamp");if(!node)return;
  const raw=profile&&typeof profile.last_sync_at==="string"?profile.last_sync_at:"";
  const branch=profile&&typeof profile.last_sync_branch==="string"?profile.last_sync_branch:"";
  if(!raw){
   node.textContent="Never synced";node.removeAttribute("datetime");
   node.title="No successful synchronization has been recorded for this project profile.";
   return;
  }
  const date=new Date(raw);
  if(Number.isNaN(date.getTime())){
   node.textContent="Timestamp unavailable";node.removeAttribute("datetime");node.title="The saved synchronization timestamp is invalid.";return;
  }
  const exact=new Intl.DateTimeFormat(undefined,{dateStyle:"medium",timeStyle:"medium"}).format(date);
  const elapsed=Math.max(0,Date.now()-date.getTime());let relative="";
  if(elapsed<60000)relative="just now";
  else if(elapsed<3600000)relative=Math.round(elapsed/60000)+"m ago";
  else if(elapsed<86400000)relative=Math.round(elapsed/3600000)+"h ago";
  else if(elapsed<604800000)relative=Math.round(elapsed/86400000)+"d ago";
  node.textContent=(branch?branch+" · ":"")+exact+(relative?" · "+relative:"");
  node.dateTime=date.toISOString();
  node.title="Last successful sync: "+date.toLocaleString()+" ("+date.toISOString()+")";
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
  if(!(activeJob&&lastJobPurpose==="build"&&!jobDone))executionMode=profile.network_mode==="offline"?"offline":"online";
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
   "Remove "+projectName+" from DevConsole? This removes its project profile and DevConsole signing-settings record only. The original source checkout, build worktree, APK/AAB outputs, actual keystore files and saved build history will remain on disk.",
   "Remove project from DevConsole","Remove project");
  closeProjectActionMenu(true);
  if(!confirmed)return;
  const button=$("removeProject"),feedback=$("removeProjectFeedback");
  button.disabled=true;feedback.textContent="Removing project profile…";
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
   feedback.textContent=result.message||("Removed "+projectName+" from DevConsole.");
   notify(result.message||("Removed "+projectName+" from DevConsole."),"success");
  }catch(error){
   if(error.status===404&&String(error.message).trim()==="Not found"){
    const restartError=new Error("The running DevConsole server is older than this screen. In Termux, run android-devconsole --web-stop, then android-devconsole --web, and reload this page.");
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
  refresh.disabled=true;feedback.textContent="Connecting to GitHub and loading your repositories…";
  list.innerHTML="<p class=\"hint\">Loading repositories…</p>";
  try{
   const data=await api("/api/github/repositories");
   githubRepositories=Array.isArray(data.repositories)?data.repositories:[];
   renderGitHubRepositories();
   feedback.textContent=githubRepositories.length
    ?githubRepositories.length+" repositories loaded, including private repositories."
    :"No personal repositories were returned by the authenticated GitHub account.";
  }catch(error){
   list.innerHTML="<p class=\"hint\">Repository discovery failed.</p>";
   feedback.textContent=error.message+" Check that GitHub CLI is installed and authenticated in Termux (gh auth login), then refresh.";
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
  if(!(await confirmAction(
   "DevConsole will reuse an existing matching Git checkout and profile when available. If the destination belongs to something else, it will preserve that folder and import into the next free sibling directory.",
   "Import GitHub project","Clone and import")))return;
  $("githubImportFeedback").textContent="Importing "+fullName+"…";
  $("githubRepoList").querySelectorAll("button").forEach(button=>button.disabled=true);
  try{
   const job=await runJobRequest("/api/github/import",{repository:fullName},"import");
   if(job.status!=="completed")throw new Error((job.output||"Repository import failed.").slice(-1400));
   setSelectedProject("");
   await refreshState();
   $("githubImportPanel").classList.add("hidden");
   notify(fullName+" imported. Its profile is ready in the project selector.");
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
   set("deviceTermuxOpen",data.termux_open_available,"Installed","Optional · not installed");
   set("deviceFileSharing",data.allow_external_apps,"Enabled","Off · optional");
   set("deviceJava",data.java_available,"Installed","Required for local builds");
   set("deviceKeytool",data.keytool_available,"Installed","Optional · local signing");
   set("deviceGh",data.gh_available,"Installed","Optional · GitHub Actions");
   set("deviceSsh",data.ssh_available,"Installed","Optional · SSH remotes");
   set("deviceDownloads",data.downloads_ready,"Ready","Permission needed");
   $("deviceSetupSummary").textContent=data.downloads_ready?"Android Downloads is ready for APK exports.":"Android Downloads needs permission before APKs can be exported.";
   $("enableTermuxFileSharing").classList.toggle("hidden",data.allow_external_apps);$("enableTermuxFileSharing").disabled=!data.termux_open_available;
   if(!data.downloads_ready)$("deviceSetupFeedback").textContent="Open Termux, run termux-setup-storage, grant access and tap Recheck.";
   else if(!data.termux_open_available)$("deviceSetupFeedback").textContent="APK export is ready. Direct installer hand-off is optional.";
   else if(!data.allow_external_apps)$("deviceSetupFeedback").textContent="APK export is ready. Direct app hand-off remains optional.";
   else $("deviceSetupFeedback").textContent="APK export and direct hand-off are ready.";
   return data;
  }catch(error){$("deviceSetupSummary").textContent="Device checks could not be loaded. Tap Recheck to try again.";throw error;}
 }
 async function enableTermuxFileSharing(){
  if(!(await confirmAction("Enable Termux APK file sharing? DevConsole needs allow-external-apps=true so termux-open can share APKs. Apps separately granted Termux RUN_COMMAND permission may then execute commands inside Termux. Only enable this if you trust those apps.","Enable Termux APK hand-off","Enable")))return;
  const button=$("enableTermuxFileSharing");button.disabled=true;
  $("deviceSetupFeedback").textContent="Saving the Termux setting and reloading Termux preferences…";
  try{
   beginOperation("device","Enabling Termux APK hand-off","Saving the Termux setting…");
   const started=await api("/api/action",{method:"POST",body:JSON.stringify({action:"fileshare",inputs:[],confirmed:true})});
   const job=await pollJob(started.job_id,"device");
   if(job.status!=="completed")throw new Error((job.output||"Termux setup failed.").slice(-1200));
   const readiness=await refreshDeviceReadiness();
   if(!readiness.allow_external_apps)throw new Error("The setting was not detected after the setup action. Reopen Termux and check ~/.termux/termux.properties.");
   $("deviceSetupFeedback").textContent="APK hand-off is enabled and saved. You should not need to repeat this setup. Android may still require its separate Install unknown apps approval.";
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
  const branch=document.createElement("span");branch.className="pill";branch.textContent="Target · "+(profile.branch||"Not configured");
  const isolation=document.createElement("span");isolation.className="pill";isolation.textContent=profile.build_dir?"Separate build copy":"Build location not configured";
  const trust=document.createElement("span");trust.className="pill "+(profile.project_trust&&profile.project_trust.trusted?"status-result-success":"status-result-warning");trust.textContent=profile.project_trust&&profile.project_trust.trusted?"Project trusted":"Trust review needed";
  meta.append(branch,isolation,trust);
  const estimate=document.createElement("p");estimate.className="card-copy";
  const appConfidence=String(profile.package_confidence||"unknown");
  const moduleConfidence=String(profile.gradle_module_confidence||"unknown");
   const detectedVersion=(profile.version_name||profile.version_code)?" · defaultConfig version "+[profile.version_name,profile.version_code].filter(Boolean).join(" / "):" · version unknown";
   const flavors=(profile.flavor_candidates||[]).length?" · flavors declared: "+profile.flavor_candidates.join(", "):"";
   const buildTypes=(profile.build_type_candidates||[]).length?" · build types declared: "+profile.build_type_candidates.join(", "):"";
   estimate.textContent=(profile.package||"App ID unknown")+(profile.version_name?" · v"+profile.version_name:"")+(profile.version_code?" ("+profile.version_code+")":"")+(profile.gradle_module_name?" · module :"+profile.gradle_module_name:"")+flavors+buildTypes;
   const technicalDetails=document.createElement("details");technicalDetails.className="technical-details project-technical-details";
   const technicalSummary=document.createElement("summary");technicalSummary.textContent="Detected project details";
   const technicalContent=document.createElement("div");technicalContent.className="learn-content";technicalContent.appendChild(estimate);
   technicalDetails.append(technicalSummary,technicalContent);
   const metadataEditor=document.createElement("details");metadataEditor.className="project-metadata-editor";
   const editorSummary=document.createElement("summary");editorSummary.textContent="Project metadata · manual overrides";metadataEditor.appendChild(editorSummary);
   const editorNote=document.createElement("p");editorNote.className="card-copy";editorNote.textContent="Use values verified from your project or its release artifact. DevConsole does not guess dynamic Gradle values.";metadataEditor.appendChild(editorNote);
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
   if(canQuick)quickBtn.textContent="Quick build · "+profile.branch;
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
    $("branchNotice").textContent="Remote refresh unavailable. Using the last fetched branch references.";
    $("branchNotice").classList.remove("hidden");
    $("branchFetchDiagnostic").textContent=previousError;
    $("branchFetchDetails").classList.remove("hidden");
   }
   return;
  }
  if(navigator.onLine===false){
   await loadBranches(true);
   if(requireRemote)throw new Error("Remote branch verification is unavailable while offline. Choose Local Offline to use the last synchronized revision.");
   return;
  }
  try{
   await fetchBranches(true);
  }catch(error){
   if(requireRemote)throw error;
   await loadBranches(true);
   branchFetchMessage=error.message;
   $("branchNotice").textContent="Remote refresh unavailable. Using the last fetched branch references.";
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
    selectedBranch=branches.some(b=>b.name===profile.branch)?profile.branch:(branches[0]?.name||"");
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
  }catch(e){$("branchList").textContent=e.message;$("branchNotice").textContent="Unable to read branches. Verify this project is a Git checkout.";$("branchNotice").classList.remove("hidden");if(reload)throw e;}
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
