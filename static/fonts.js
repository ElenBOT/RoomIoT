/* t48u — text size: presets + per-role px sizes (shared by all pages via localStorage "fontCfg").
   Roles map to CSS custom properties --fs-<role> (see fonts.css); canvas charts read RoomFonts.px("axis").
   Config: {m:"p", p:"S|M|L|XL"}  or  {m:"c", px:{role:px,...}}.
   Migration: the old "font" key (zoom 0.85 / 1 / 1.15 / 1.3) becomes the matching preset.
   t156u: the t112u named custom presets ("+" button, "fontPresets") are removed. The Display row shows
   S / M / L / XL only; the gear popup sliders adjust freely, apply live and save on every change.
   A preset button is highlighted only while the current sizes equal that preset. */
(function(g){
"use strict";
const root=document.documentElement;
const ROLES=[
  {k:"head", min:10,max:30, step:.5, en:"Header title",            smp:"Room IoT"},
  {k:"nav",  min:9, max:22, step:.5, en:"Page buttons (nav)",      smp:"Temp & Humidity"},
  {k:"big",  min:16,max:72, step:1,  en:"Big current readings",    smp:"26.7"},
  {k:"label",min:9, max:24, step:.5, en:"Reading labels & units",  smp:"TEMPERATURE °C"},
  {k:"card", min:9, max:24, step:.5, en:"Chart titles & stat captions", smp:"Temperature (°C) · Min 25.5"},
  {k:"axis", min:8, max:20, step:.5, en:"Chart axis numbers",      smp:"12:00 26.5"},
  {k:"side", min:9, max:22, step:.5, en:"Sidebar text & headings", smp:"Plot setting"},
  {k:"ctl",  min:9, max:22, step:.5, en:"Buttons, inputs & body",  smp:"Apply"},
  {k:"small",min:8, max:18, step:.5, en:"Small print (status chip)",smp:"updated 24s ago"}
];
const PRESETS=[["S",.85],["M",1],["L",1.15],["XL",1.3]];
const TXT={
  en:{title:"Text size",custom:"Custom",presets:"Preset",reset:"Reset",done:"Done",close:"Close",def:"default",
      note:"Sizes are in px and saved in this browser for all pages. Changes apply and are saved as you drag.",
      cur:"Now: ",gear:"Adjust text sizes…",lbl:"Text size"}
};
const $=(s,r)=>(r||document).querySelector(s);
const LS={get:(k,d)=>{try{const v=localStorage.getItem(k);return v==null?d:v}catch(e){return d}},
          set:(k,v)=>{try{localStorage.setItem(k,v)}catch(e){}},
          del:k=>{try{localStorage.removeItem(k)}catch(e){}}};
const clampN=(v,a,b)=>Math.max(a,Math.min(b,v));
const r05=v=>Math.round(v*2)/2;
const curLang=()=>(typeof RoomI18n!=="undefined"?RoomI18n.lang():"en");
const T=k=>(TXT[curLang()]||TXT.en)[k]||TXT.en[k]||k;
const roleName=r=>r[curLang()]||r.en;

/* ---- defaults of the current viewport = whatever CSS gives with no inline override */
function defaults(){
  ROLES.forEach(r=>root.style.removeProperty("--fs-"+r.k));
  const cs=getComputedStyle(root), d={};
  ROLES.forEach(r=>{ d[r.k]=parseFloat(cs.getPropertyValue("--fs-"+r.k))||13; });
  return d;
}
function presetPx(scale,d){ const o={}; ROLES.forEach(r=>{ o[r.k]=clampN(r05(d[r.k]*scale),r.min,r.max); }); return o; }
function clampPx(px){ const o={}; ROLES.forEach(r=>{ const v=parseFloat((px||{})[r.k]); o[r.k]=isFinite(v)?clampN(v,r.min,r.max):null; }); return o; }

/* ---- config */
function load(){
  let c=null; try{ c=JSON.parse(LS.get("fontCfg","null")); }catch(e){}
  if(c && c.m==="p" && PRESETS.some(p=>p[0]===c.p)) return c;
  if(c && c.m==="c" && c.px && typeof c.px==="object") return c;
  /* t156u: a t112u custom preset that was in use keeps its sizes as plain custom sizes */
  if(c && c.m==="u"){
    let u=null; try{ u=JSON.parse(LS.get("fontPresets","[]")); }catch(e){}
    const hit=Array.isArray(u)?u.find(x=>x&&x.id===c.id&&x.px&&typeof x.px==="object"):null;
    if(hit){ c={m:"c",px:hit.px}; LS.set("fontCfg",JSON.stringify(c)); LS.del("fontPresets"); return c; }
  }
  LS.del("fontPresets");
  const old=parseFloat(LS.get("font","1"))||1;     // migrate the old zoom setting
  let best=PRESETS[1]; PRESETS.forEach(p=>{ if(Math.abs(p[1]-old)<Math.abs(best[1]-old)) best=p; });
  c={m:"p",p:best[0]}; LS.set("fontCfg",JSON.stringify(c)); return c;
}

let cfg=load(), eff={}, def={};
function save(){ LS.set("fontCfg",JSON.stringify(cfg)); }

/* current effective px, and which preset (if any) they equal */
function compute(){
  def=defaults();
  if(cfg.m==="p"){
    const p=PRESETS.find(x=>x[0]===cfg.p)||PRESETS[1];
    eff=presetPx(p[1],def);
  }else{
    const px=clampPx(cfg.px);
    eff={}; ROLES.forEach(r=>{ eff[r.k]=px[r.k]==null?def[r.k]:px[r.k]; });
  }
}
function matchName(){
  for(const p of PRESETS){ const px=presetPx(p[1],def); if(ROLES.every(r=>Math.abs(px[r.k]-eff[r.k])<.01)) return p[0]; }
  return "custom";
}
function apply(){
  compute();
  const isDefault=ROLES.every(r=>Math.abs(eff[r.k]-def[r.k])<.01);
  if(isDefault) ROLES.forEach(r=>root.style.removeProperty("--fs-"+r.k));
  else ROLES.forEach(r=>root.style.setProperty("--fs-"+r.k,eff[r.k]+"px"));
  paintSelect(); if(open) paintModal(true);
  try{ g.dispatchEvent(new Event("roomfonts")); }catch(e){}
}
function setPreset(name){ if(!PRESETS.some(p=>p[0]===name)) return; cfg={m:"p",p:name}; save(); apply(); }
function setRole(k,v){
  const r=ROLES.find(x=>x.k===k); if(!r||!isFinite(v)) return;
  const px=Object.assign({},eff); px[k]=clampN(v,r.min,r.max);
  /* if the dragged sizes land exactly on a preset, store it as that preset */
  cfg={m:"c",px}; compute();
  const m=matchName(); if(m!=="custom") cfg={m:"p",p:m};
  save(); apply();
}
function reset(){ cfg={m:"p",p:"M"}; save(); apply(); }

/* ---- Display row: S M L XL buttons + gear (or legacy select + gear) */
let sel=null, gear=null, bar=null;
function paintBar(){
  if(!bar) return;
  const m=matchName();
  bar.innerHTML="";
  PRESETS.forEach(p=>{
    const b=document.createElement("button"); b.type="button"; b.className="fs-preset"+(m===p[0]?" on":"");
    b.textContent=p[0]; b.dataset.key=p[0]; b.title=p[0];
    b.setAttribute("aria-pressed",m===p[0]?"true":"false");
    b.addEventListener("click",()=>setPreset(p[0]));
    bar.appendChild(b);
  });
  if(gear){ gear.title=T("gear"); gear.setAttribute("aria-label",T("gear")); }
}
function paintSelect(){
  if(bar){ paintBar(); return; }
  if(!sel) return;
  const m=matchName(), want=PRESETS.map(p=>p[0]).concat(["custom"]);
  if(sel.options.length!==want.length){
    sel.innerHTML=want.map(v=>'<option value="'+v+'"></option>').join("");
  }
  [...sel.options].forEach(o=>{ o.textContent=o.value==="custom"?T("custom"):o.value; });
  sel.value=m;
  if(gear){ gear.title=T("gear"); gear.setAttribute("aria-label",T("gear")); }
  const lb=sel.closest(".r")&&sel.closest(".r").querySelector("label"); if(lb) lb.textContent=T("lbl");
}
function mountRow(){
  bar=$("#fontPresets");
  if(bar){
    const row=bar.closest(".r"); if(row) row.classList.add("fontrow");
    gear=makeGear(); bar.insertAdjacentElement("afterend",gear);
    paintBar(); return;
  }
  sel=$("#fontSel"); if(!sel) return;
  const row=sel.closest(".r"); if(row) row.classList.add("fontrow");
  sel.onchange=null;
  sel.addEventListener("change",()=>{ if(sel.value==="custom"){ openModal(); paintSelect(); } else setPreset(sel.value); });
  gear=makeGear();
  sel.insertAdjacentElement("afterend",gear);
  paintSelect();
}
function makeGear(){
  const gear=document.createElement("button"); gear.type="button"; gear.id="fontGear"; gear.className="sm";
  gear.innerHTML='<svg viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" d="M8.7 1.3h-1.4l-.2 1.6a5 5 0 0 0-1.3.5l-1.3-.8-1 1 1 1.2a5 5 0 0 0-.5 1.3L2.4 7.3v1.4l1.6.2c.1.5.3.9.5 1.3l-1 1.2 1 1 1.3-.8c.4.2.8.4 1.3.5l.2 1.6h1.4l.2-1.6c.5-.1.9-.3 1.3-.5l1.3.8 1-1-1-1.2c.2-.4.4-.8.5-1.3l1.6-.2V7.3l-1.6-.2a5 5 0 0 0-.5-1.3l1-1.2-1-1-1.3.8a5 5 0 0 0-1.3-.5l-.2-1.6zM8 6.2A1.8 1.8 0 1 1 8 9.8 1.8 1.8 0 0 1 8 6.2z"/></svg>';
  gear.addEventListener("click",openModal);
  return gear;
}

/* ---- modal */
let modal=null, open=false;
function buildModal(){
  modal=document.createElement("div"); modal.id="fsModal";
  modal.setAttribute("role","dialog"); modal.setAttribute("aria-modal","true"); modal.setAttribute("aria-labelledby","fsTitle");
  modal.innerHTML='<div class="ac-scrim" id="fsScrim"></div><div class="ac-box">'+
    '<div class="ac-head"><h3 id="fsTitle"></h3><button type="button" id="fsClose">×</button></div>'+
    '<div class="fs-top" id="fsTop"></div><div id="fsList"></div>'+
    '<div class="fs-note" id="fsNote"></div>'+
    '<div class="fs-foot"><button type="button" class="sm primary" id="fsDone"></button>'+
    '<button type="button" class="sm" id="fsReset"></button></div></div>';
  document.body.appendChild(modal);
  $("#fsScrim").onclick=$("#fsClose").onclick=$("#fsDone").onclick=closeModal;
  $("#fsReset").onclick=reset;
  addEventListener("keydown",e=>{ if(open&&e.key==="Escape") closeModal(); });
  /* build role rows once; live-update on input */
  const list=$("#fsList");
  ROLES.forEach(r=>{
    const row=document.createElement("div"); row.className="fs-row"; row.dataset.k=r.k;
    row.innerHTML='<div class="fs-l"><span class="fs-name"></span><span class="fs-def"></span></div>'+
      '<div class="fs-c"><input type="range" min="'+r.min+'" max="'+r.max+'" step="'+r.step+'" aria-label="'+r.k+'">'+
      '<input type="number" inputmode="decimal" min="'+r.min+'" max="'+r.max+'" step="'+r.step+'"><span class="fs-px">px</span></div>';
    const rg=$("input[type=range]",row), nb=$("input[type=number]",row);
    rg.addEventListener("input",()=>setRole(r.k,parseFloat(rg.value)));
    nb.addEventListener("input",()=>{ const v=parseFloat(nb.value); if(isFinite(v)) setRole(r.k,v); });
    nb.addEventListener("change",()=>{ const v=parseFloat(nb.value); if(isFinite(v)) setRole(r.k,v); else paintModal(true); });
    list.appendChild(row);
  });
}
function paintModal(keepFocus){
  if(!modal) return;
  $("#fsTitle").textContent=T("title"); $("#fsClose").setAttribute("aria-label",T("close"));
  $("#fsDone").textContent=T("done"); $("#fsReset").textContent=T("reset"); $("#fsNote").textContent=T("note");
  const m=matchName(), top=$("#fsTop");
  top.innerHTML=PRESETS.map(p=>'<button type="button" class="sm fs-chip'+(m===p[0]?" on":"")+'" data-p="'+p[0]+'">'+p[0]+'</button>').join("")+
    '<span class="fs-cur">'+T("cur")+(m==="custom"?T("custom"):m)+'</span>';
  top.querySelectorAll(".fs-chip").forEach(b=>b.onclick=()=>setPreset(b.dataset.p));
  ROLES.forEach(r=>{
    const row=$('.fs-row[data-k="'+r.k+'"]',modal), v=eff[r.k];
    $(".fs-name",row).textContent=roleName(r);
    $(".fs-def",row).textContent=T("def")+" "+def[r.k]+"px";
    const rg=$("input[type=range]",row), nb=$("input[type=number]",row);
    if(document.activeElement!==rg) rg.value=v;
    if(document.activeElement!==nb) nb.value=v;
  });
}
function openModal(){
  if(!modal) buildModal();
  open=true; modal.classList.add("open"); paintModal();
}
function closeModal(){ open=false; if(modal) modal.classList.remove("open"); paintSelect(); }

/* ---- boot */
g.RoomFonts={
  px:k=>{ const v=eff[k]; return isFinite(v)?v:(k==="axis"?11:13); },
  apply, setPreset, setRole, reset, open:openModal, close:closeModal,
  roles:()=>ROLES.map(r=>({k:r.k,min:r.min,max:r.max,def:def[r.k],px:eff[r.k]})),
  name:()=>matchName()
};
compute();
{ const isDefault=ROLES.every(r=>Math.abs(eff[r.k]-def[r.k])<.01);
  if(!isDefault) ROLES.forEach(r=>root.style.setProperty("--fs-"+r.k,eff[r.k]+"px")); }   // apply early: no flash
function boot(){
  mountRow(); apply();
  const ls=$("#langSel"); if(ls) ls.addEventListener("change",()=>setTimeout(()=>{ paintSelect(); if(open) paintModal(); },0));
  let tm=null; const re=()=>{ clearTimeout(tm); tm=setTimeout(apply,120); };
  addEventListener("resize",re);
  ["(max-width:760px)","(max-width:1180px)"].forEach(q=>{ try{ matchMedia(q).addEventListener("change",re); }catch(e){} });
  try{ if(/[?&]fonts=1(?:&|$)/.test(location.search)) setTimeout(openModal,400); }catch(e){}
}
if(document.readyState==="loading") document.addEventListener("DOMContentLoaded",boot); else boot();
})(window);
