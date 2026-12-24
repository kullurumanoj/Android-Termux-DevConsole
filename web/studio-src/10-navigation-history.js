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
