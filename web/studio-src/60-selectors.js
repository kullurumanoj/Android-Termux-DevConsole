 function syncCustomSelect(select){
  const picker=select&&select._studioPicker;if(!picker)return;
  const options=[...select.options],selected=select.selectedOptions[0];
  picker.value.textContent=selected?selected.textContent.trim():"Choose an option";
  picker.value.title=selected?(selected.title?selected.textContent.trim()+" · "+selected.title:selected.textContent.trim()):"";
  if(!picker.labelledBy)picker.trigger.setAttribute("aria-label",picker.label+": "+picker.value.textContent);
  picker.trigger.disabled=select.disabled||!options.some(option=>!option.disabled);
  picker.trigger.setAttribute("aria-disabled",picker.trigger.disabled?"true":"false");
  picker.count.textContent=options.length+" option"+(options.length===1?"":"s");
  picker.search.classList.toggle("hidden",options.length<7);
  const query=picker.search.classList.contains("hidden")?"":picker.search.value.trim().toLowerCase();
  const visible=options.filter(option=>!query||option.textContent.toLowerCase().includes(query));
  picker.list.replaceChildren();picker.items=[];
  visible.forEach(option=>{
   const item=document.createElement("button");item.type="button";item.className="studio-select-option";
   item.setAttribute("role","option");item.setAttribute("aria-selected",option.value===select.value?"true":"false");
   item.disabled=!!option.disabled;item.tabIndex=option.value===select.value?0:-1;item.dataset.value=option.value;
   const label=document.createElement("span");label.className="studio-select-option-label";label.textContent=option.textContent.trim();
   const check=document.createElement("span");check.className="studio-select-option-check";check.setAttribute("aria-hidden","true");check.textContent="✓";
   if(select.id==="themeSelect"){
    const iconByTheme={system:"i-monitor",light:"i-sun",dark:"i-moon"};
    const main=document.createElement("span");main.className="studio-select-option-main";
    const icon=document.createElementNS("http://www.w3.org/2000/svg","svg");
    icon.setAttribute("class","icon small studio-theme-icon");icon.setAttribute("aria-hidden","true");
    const use=document.createElementNS("http://www.w3.org/2000/svg","use");
    use.setAttribute("href","#"+(iconByTheme[option.value]||"i-monitor"));icon.append(use);
    main.append(icon,label);item.append(main,check);
   }else item.append(label,check);
   item.addEventListener("click",()=>{
    if(item.disabled)return;
    select.value=option.value;select.dispatchEvent(new Event("change",{bubbles:true}));closeCustomSelect(picker,true);
   });
   picker.list.append(item);picker.items.push(item);
  });
  if(!visible.length){const empty=document.createElement("div");empty.className="studio-select-empty";empty.textContent="No matching options.";picker.list.append(empty);}
 }
 function customSelectViewportBounds(){
  const viewport=window.visualViewport;
  return {
   top:viewport?Math.max(0,viewport.offsetTop||0):0,
   left:viewport?Math.max(0,viewport.offsetLeft||0):0,
   width:viewport?Math.min(window.innerWidth,viewport.width||window.innerWidth):window.innerWidth,
   height:viewport?Math.min(window.innerHeight,viewport.height||window.innerHeight):window.innerHeight
  };
 }
 function positionCustomSelect(picker){
  if(!picker||!picker.wrapper.classList.contains("open"))return;
  const rect=picker.trigger.getBoundingClientRect(),viewport=customSelectViewportBounds();
  const edge=12,gap=7,availableWidth=Math.max(120,viewport.width-edge*2);
  const isThemePicker=picker.select.id==="themeSelect";
  const desiredWidth=Math.min(isThemePicker?216:420,Math.max(isThemePicker?200:260,rect.width));
  const width=Math.min(availableWidth,desiredWidth);
  const targetLeft=isThemePicker?rect.right-width:rect.left;
  const left=Math.max(viewport.left+edge,Math.min(targetLeft,viewport.left+viewport.width-edge-width));
  const visibleBottom=viewport.top+viewport.height-edge;
  const availableBelow=Math.max(0,visibleBottom-rect.bottom-gap);
  const availableAbove=Math.max(0,rect.top-gap-(viewport.top+edge));
  const minimumUsefulHeight=Math.min(isThemePicker?170:220,Math.max(100,viewport.height*.38));
  const opensUp=availableBelow<minimumUsefulHeight&&availableAbove>availableBelow;
  const room=opensUp?availableAbove:availableBelow;
  const maxHeight=Math.max(Math.min(96,viewport.height-edge*2),Math.min(isThemePicker?250:390,viewport.height*.55,Math.max(room,96)));
  const menu=picker.menu;
  menu.style.setProperty("--studio-select-left",left+"px");
  menu.style.setProperty("--studio-select-width",width+"px");
  menu.style.setProperty("--studio-select-max-height",maxHeight+"px");
  picker.wrapper.classList.toggle("opens-up",opensUp);menu.classList.toggle("opens-up",opensUp);
  const measuredHeight=Math.min(menu.scrollHeight,maxHeight);
  const preferredTop=opensUp?rect.top-gap-measuredHeight:rect.bottom+gap;
  const top=Math.max(viewport.top+edge,Math.min(preferredTop,visibleBottom-measuredHeight));
  menu.style.setProperty("--studio-select-top",top+"px");
 }
 function refreshOpenCustomSelectPositions(){
  document.querySelectorAll(".studio-select.open").forEach(wrapper=>{
   const picker=wrapper.querySelector("select")?._studioPicker;
   if(picker)positionCustomSelect(picker);
  });
 }
 function closeCustomSelect(picker,restoreFocus){
  if(!picker||!picker.wrapper.classList.contains("open"))return;
  picker.wrapper.classList.remove("open","opens-up");picker.menu.classList.remove("is-floating","opens-up");picker.menu.classList.add("hidden");
  if(picker.menu.parentNode!==picker.wrapper)picker.wrapper.append(picker.menu);
  picker.trigger.setAttribute("aria-expanded","false");
  if(restoreFocus)picker.trigger.focus();
 }
 function closeAllCustomSelects(restoreFocus=false){
  document.querySelectorAll(".studio-select.open").forEach(wrapper=>{
   const active=wrapper.querySelector("select")?._studioPicker;
   if(active)closeCustomSelect(active,restoreFocus);
  });
 }
 function focusCustomSelectItem(picker,where){
  const enabled=picker.items.filter(item=>!item.disabled&&!item.hidden);if(!enabled.length)return;
  const selected=enabled.find(item=>item.getAttribute("aria-selected")==="true"),current=enabled.indexOf(document.activeElement);
  let index=where==="first"?0:where==="last"?enabled.length-1:where==="selected"?(selected?enabled.indexOf(selected):0):current;
  if(where==="next")index=Math.min(enabled.length-1,Math.max(0,current+1));
  if(where==="previous")index=Math.max(0,current<0?0:current-1);
  enabled.forEach((item,i)=>{item.tabIndex=i===index?0:-1;});enabled[index]?.focus();
 }
 function openCustomSelect(picker,where){
  if(!picker||picker.trigger.disabled)return;
  closeAllCustomSelects(false);
  syncCustomSelect(picker.select);picker.menu.classList.remove("hidden","opens-up");picker.menu.classList.add("is-floating");document.body.append(picker.menu);picker.wrapper.classList.add("open");
  picker.trigger.setAttribute("aria-expanded","true");
  positionCustomSelect(picker);
  if(!picker.search.classList.contains("hidden")){
   picker.search.value="";syncCustomSelect(picker.select);positionCustomSelect(picker);
   if(window.innerWidth>560&&!window.matchMedia("(pointer: coarse)").matches)picker.search.focus();
   else focusCustomSelectItem(picker,"selected");
  }else focusCustomSelectItem(picker,where||"selected");
 }
 function enhanceCustomSelect(select){
  if(!select||select._studioPicker)return;
  const labelNode=document.querySelector('label[for="'+select.id+'"]');
  const themeLabel=select.closest(".theme-control")?.querySelector("[data-select-label]");
  let labelText="";
  if(labelNode){labelText=labelNode.textContent.trim();if(!labelNode.id)labelNode.id=select.id+"Label";}
  else if(themeLabel){labelText=themeLabel.textContent.trim();}
  else labelText=select.getAttribute("aria-label")||"Choose an option";
  const wrapper=document.createElement("div");wrapper.className="studio-select";
    const trigger=document.createElement("button");trigger.type="button";trigger.id=select.id+"PickerTrigger";
  trigger.className="studio-select-trigger";trigger.setAttribute("aria-haspopup","listbox");trigger.setAttribute("aria-expanded","false");
  const value=document.createElement("span");value.className="studio-select-value";value.id=select.id+"PickerValue";
  const labelledBy=labelNode?labelNode.id:"";
  if(labelledBy)trigger.setAttribute("aria-labelledby",labelledBy+" "+value.id);
  else trigger.setAttribute("aria-label",labelText+": "+(select.selectedOptions[0]?.textContent.trim()||"Choose an option"));
  const caret=document.createElement("span");caret.className="studio-select-caret";caret.setAttribute("aria-hidden","true");caret.textContent="⌄";
  trigger.append(value,caret);
  const menu=document.createElement("div");menu.className="studio-select-menu hidden"+(select.id==="themeSelect"?" theme-select-menu":"");menu.id=select.id+"PickerMenu";
  const heading=document.createElement("div");heading.className="studio-select-heading";
  const title=document.createElement("strong");title.textContent=labelText;const count=document.createElement("span");heading.append(title,count);
  const search=document.createElement("input");search.type="search";search.className="studio-select-search hidden";search.id=select.id+"PickerSearch";
  search.autocomplete="off";search.setAttribute("aria-label","Search "+labelText.toLowerCase()+" options");search.placeholder="Search "+labelText.toLowerCase()+"…";
  const list=document.createElement("div");list.className="studio-select-options";list.id=select.id+"PickerOptions";
  list.setAttribute("role","listbox");list.setAttribute("aria-label",labelText);trigger.setAttribute("aria-controls",list.id);
  menu.append(heading,search,list);
  const parent=select.parentNode;parent.insertBefore(wrapper,select);wrapper.append(select,trigger,menu);
  select.classList.add("studio-select-native");select.setAttribute("aria-hidden","true");select.tabIndex=-1;
  const picker={select,wrapper,trigger,value,menu,count,search,list,items:[],label:labelText,labelledBy:!!labelledBy};select._studioPicker=picker;
  select.addEventListener("change",()=>syncCustomSelect(select));
  trigger.addEventListener("click",()=>wrapper.classList.contains("open")?closeCustomSelect(picker,false):openCustomSelect(picker,"selected"));
  trigger.addEventListener("keydown",event=>{
   if(event.key==="ArrowDown"||event.key==="ArrowUp"){event.preventDefault();if(!wrapper.classList.contains("open"))openCustomSelect(picker,event.key==="ArrowDown"?"first":"last");else focusCustomSelectItem(picker,event.key==="ArrowDown"?"next":"previous");}
   else if(event.key==="Escape")closeCustomSelect(picker,false);
  });
  search.addEventListener("input",()=>syncCustomSelect(select));
  search.addEventListener("keydown",event=>{
   if(event.key==="ArrowDown"){event.preventDefault();event.stopPropagation();focusCustomSelectItem(picker,"first");}
   if(event.key==="ArrowUp"){event.preventDefault();event.stopPropagation();focusCustomSelectItem(picker,"last");}
   if(event.key==="Escape"){event.preventDefault();event.stopPropagation();closeCustomSelect(picker,true);}
  });
  menu.addEventListener("keydown",event=>{
   if(event.key==="Tab"){
    const searchVisible=!picker.search.classList.contains("hidden"),isOption=picker.items.includes(event.target);
    if(searchVisible&&((event.target===picker.search&&!event.shiftKey)||(isOption&&event.shiftKey)))return;
    closeCustomSelect(picker,false);return;
   }
   if(event.key==="Escape"){event.preventDefault();closeCustomSelect(picker,true);return;}
   if(event.key==="ArrowDown"){event.preventDefault();focusCustomSelectItem(picker,"next");}
   if(event.key==="ArrowUp"){event.preventDefault();focusCustomSelectItem(picker,"previous");}
   if(event.key==="Home"){event.preventDefault();focusCustomSelectItem(picker,"first");}
   if(event.key==="End"){event.preventDefault();focusCustomSelectItem(picker,"last");}
  });
  const observer=new MutationObserver(()=>syncCustomSelect(select));
  observer.observe(select,{childList:true,subtree:true,attributes:true,attributeFilter:["disabled","label","selected","value"]});
  syncCustomSelect(select);
  if(!studioSelectGlobalEventsBound){
   studioSelectGlobalEventsBound=true;
   document.addEventListener("pointerdown",event=>{
    document.querySelectorAll(".studio-select.open").forEach(node=>{const active=node.querySelector("select")?._studioPicker;if(active&&!node.contains(event.target)&&!active.menu.contains(event.target))closeCustomSelect(active,false);});
   });
   // Portalled selectors are outside their trigger in the DOM. Keep them open while
   // focus is inside either surface, then dismiss when keyboard focus leaves.
   document.addEventListener("focusin",event=>{
    const target=event.target;
    document.querySelectorAll(".studio-select.open").forEach(node=>{
     const active=node.querySelector("select")?._studioPicker;
     if(active&&!node.contains(target)&&!active.menu.contains(target))closeCustomSelect(active,false);
    });
    const branchPicker=$("updateBranchPicker");
    if(branchPicker&&!branchPicker.contains(target))closeSourceBranchMenu(false);
   });
   document.addEventListener("keydown",event=>{
    if(event.key==="Escape")closeAllCustomSelects(true);
   });
   document.addEventListener("visibilitychange",()=>{if(document.hidden)closeAllCustomSelects(false);});
   window.addEventListener("resize",refreshOpenCustomSelectPositions,{passive:true});
   window.addEventListener("scroll",refreshOpenCustomSelectPositions,true);
   if(window.visualViewport&&typeof window.visualViewport.addEventListener==="function"){
    window.visualViewport.addEventListener("resize",refreshOpenCustomSelectPositions,{passive:true});
    window.visualViewport.addEventListener("scroll",refreshOpenCustomSelectPositions,{passive:true});
   }
  }
 }
 function enhanceAllSelects(){document.querySelectorAll("select").forEach(enhanceCustomSelect);}

