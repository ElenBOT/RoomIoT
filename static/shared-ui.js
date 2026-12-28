/* t33u shared helpers: BoM apparent temperature + title-chip sample time. */
(function(global){
"use strict";

function roomFetch(url, opts){
  const D=(typeof window!=="undefined"&&window.RoomIoTDom)||(typeof globalThis!=="undefined"&&globalThis.RoomIoTDom);
  if(D&&typeof D.authFetch==="function") return D.authFetch(url, opts);
  return fetch(url, opts);
}
try{
  const _q=new URLSearchParams(location.search);
  const th=_q.get("theme");
  if((th==="dark"||th==="light") && document.documentElement){
    try{localStorage.setItem("theme",th);}catch(e){}
    document.documentElement.dataset.theme=th;
  }
}catch(e){}
const $ = s => document.querySelector(s);
const LS = { get:(k,d)=>{try{return localStorage.getItem(k)??d}catch(e){return d}},
             set:(k,v)=>{try{localStorage.setItem(k,v)}catch(e){}} };

/* Australian Bureau of Meteorology Apparent Temperature, indoor (wind = 0):
   AT = T + 0.33*e - 4.00
   e  = (RH/100) * 6.105 * exp(17.27*T/(237.7+T))   [vapour pressure, hPa]
   Official form is AT = T + 0.33*e - 0.70*ws - 4.00; still indoor air ⇒ ws=0. */
function vaporPressureHpa(t, rh){
  if(!isFinite(t) || !isFinite(rh)) return NaN;
  return (rh/100) * 6.105 * Math.exp(17.27*t/(237.7+t));
}
function apparentTemp(t, rh){
  const e = vaporPressureHpa(t, rh);
  if(!isFinite(e)) return NaN;
  return t + 0.33*e - 4.0;
}
function withFeels(pts){
  if(!pts) return [];
  return pts.map(r=>{
    if(!r) return r;
    if(r.length>=4 && isFinite(r[3])) return r;
    return [r[0], r[1], r[2], apparentTemp(r[1], r[2])];
  });
}

const I18N_EXTRA = {
  en:{
    feelsNow:"Feels like", feelsShort:"feels", feelsPlot:"Feels like (°C)",
    showFeels:"Show feels-like", plotFeels:"Plot feels-like",
    desktopPreview:"Desktop preview (1920px)",
    updatedAt:"Updated",
    updatedAgo:"updated {t} ago",
    updatedAgoCompact:"{t} ago",
    feelsAbout:" Feels-like temperature is the Australian Bureau of Meteorology Apparent Temperature for still indoor air (no wind): it reads a little higher when the air is humid, and a little lower when it is dry."
  }
};

function mergeI18n(I18N){
  if(!I18N) return I18N;
  for(const lang of Object.keys(I18N_EXTRA)){
    if(!I18N[lang]) I18N[lang]={};
    Object.assign(I18N[lang], I18N_EXTRA[lang]);
  }
  return I18N;
}

function trKey(k, fallback){
  let lang="en";
  if(global.RoomI18n) lang=global.RoomI18n.lang();
  const pack = (global.I18N && global.I18N[lang]) || I18N_EXTRA[lang] || I18N_EXTRA.en;
  const extra = I18N_EXTRA[lang]||I18N_EXTRA.en;
  if(pack && pack[k]!=null) return pack[k];
  if(extra[k]!=null) return extra[k];
  return fallback!=null?fallback:k;
}

function pad(n){ return String(n).padStart(2,"0"); }
function fmtClockMin(d){
  let h=d.getHours(); const ap=h<12?"AM":"PM"; h=h%12||12;
  return h+":"+pad(d.getMinutes())+" "+ap;
}
function fmtRel(s){
  s=Math.max(0,s|0);
  if(s<60) return s+"s";
  if(s<3600) return (s/60|0)+"m";
  const h=s/3600|0, m=(s%3600)/60|0;
  return m? (h+"h "+m+"m") : (h+"h");
}

function queryOverride(key){
  try{ return new URLSearchParams(location.search).get(key); }catch(e){ return null; }
}

let _sampleTs=0, _relTimer=null;
function setSampleTs(ts){
  _sampleTs = ts||0;
  paintSampleTime();
}
function getSampleTs(){ return _sampleTs; }

function relUpdatedText(){
  if(!_sampleTs) return "";
  const age=Math.max(0, Math.round(Date.now()/1000 - _sampleTs));
  const compact=(()=>{ try{ return matchMedia("(min-width:761px) and (max-width:1180px)").matches; }catch(e){ return false; } })();
  const key=compact?"updatedAgoCompact":"updatedAgo";
  const fallback=compact?"{t} ago":"updated {t} ago";
  return trKey(key, fallback).replace("{t}", fmtRel(age));
}

function paintSampleTime(){
  const chip=$("#updatedChip"); if(chip) chip.textContent=relUpdatedText();
}

function isSensorPage(){
  const p=document.body && document.body.dataset.page;
  return p==="light"||p==="air"||p==="temp";
}

function ensureTimeChrome(){
  if(!isSensorPage()) return;
  const bar=document.querySelector(".nowbar");
  if(bar){
    bar.querySelectorAll(":scope > .div").forEach(d=>d.setAttribute("hidden",""));
    bar.querySelectorAll(".nowbar-head").forEach(el=>el.remove());
  }
  document.querySelectorAll(".plots-time, #timeDispRow").forEach(el=>el.remove());
  if(!document.getElementById("updatedChip")){
    const chip=document.createElement("span");
    chip.id="updatedChip";
    chip.className="updated-chip";
    chip.setAttribute("aria-live","polite");
    const brand=document.querySelector(".header-bar .brand, header .brand");
    if(brand && brand.parentNode){
      brand.parentNode.insertBefore(chip, brand.nextSibling);
    }else{
      const hb=document.querySelector(".header-bar");
      if(hb) hb.insertBefore(chip, hb.firstChild);
    }
  }
}

function applyTimeMode(){
  if(document.body) document.body.removeAttribute("data-time");
  paintSampleTime();
  if(_relTimer){ clearInterval(_relTimer); _relTimer=null; }
  if(isSensorPage()) _relTimer=setInterval(paintSampleTime, 1000);
}

function mountTimeDisplay(){
  ensureTimeChrome();
  applyTimeMode();
  paintSampleTime();
}


/* t34u: desktop preview — rewrite viewport to 1920px so phone media
   queries evaluate as desktop. Early head script applies this first
   to avoid a layout flash; this module keeps the toggle in sync. */
const PREVIEW_W = 1920;
const VP_PHONE = "width=device-width, initial-scale=1";
const VP_PHONE_IR = "width=device-width, initial-scale=1, viewport-fit=cover";

function readDesktopFlag(){
  const q=queryOverride("desktop");
  if(q==="1"||q==="on"||q==="true") return true;
  if(q==="0"||q==="off"||q==="false") return false;
  return LS.get("desktopPreview","0")==="1";
}
let desktopPreview = false;
try{ desktopPreview = readDesktopFlag(); }catch(e){}

function isDesktopPreview(){ return !!desktopPreview; }

function rememberDeviceWidth(){
  if(!global.__roomDeviceW){
    const w = global.innerWidth || (global.screen && screen.width) || 390;
    // If preview is already on, innerWidth is 1920 — keep any stashed value.
    if(desktopPreview && w>=1800 && global.__roomDeviceW) return global.__roomDeviceW;
    if(!(desktopPreview && w>=1800)) global.__roomDeviceW = w;
    else if(!global.__roomDeviceW) global.__roomDeviceW = (global.screen && screen.width) || 390;
  }
  return global.__roomDeviceW;
}

function phoneViewportContent(){
  const p = document.body && document.body.dataset.page;
  return p==="irctl" ? VP_PHONE_IR : VP_PHONE;
}
function desktopViewportContent(){
  let s = rememberDeviceWidth()/PREVIEW_W;
  if(!(s>0)) s=0.2;
  if(s>1) s=1;
  if(s<0.1) s=0.1;
  s=Math.round(s*1000)/1000;
  return "width="+PREVIEW_W+", initial-scale="+s+", minimum-scale=0.1, maximum-scale=10, user-scalable=yes";
}
function vpMeta(){
  return document.getElementById("vpMeta") || document.querySelector('meta[name="viewport"]');
}

function applyDesktopViewport(on){
  desktopPreview = !!on;
  try{
    const root=document.documentElement;
    if(desktopPreview) root.setAttribute("data-desktop-preview","1");
    else root.removeAttribute("data-desktop-preview");
    if(document.body){
      if(desktopPreview) document.body.setAttribute("data-desktop-preview","1");
      else document.body.removeAttribute("data-desktop-preview");
    }
  }catch(e){}
  const m=vpMeta();
  if(m) m.setAttribute("content", desktopPreview ? desktopViewportContent() : phoneViewportContent());
  const chk=$("#desktopPreviewChk");
  if(chk) chk.checked = desktopPreview;
}

function notifyPreviewLayout(){
  try{ window.dispatchEvent(new Event("resize")); }catch(e){}
  try{
    if(typeof global._onPanel==="function") global._onPanel();
  }catch(e){}
  try{
    // Keep the side panel reachable so the user can turn preview off.
    if(desktopPreview){
      if(typeof global.setPanel==="function") global.setPanel("open");
      else if(document.body) document.body.dataset.panel="open";
    }else{
      const mobile = (typeof global.isMobile==="function") ? global.isMobile()
                    : matchMedia("(max-width:760px)").matches;
      if(typeof global.setPanel==="function") global.setPanel(mobile?"closed":(LS.get("panel","open")));
      else if(document.body) document.body.dataset.panel = mobile?"closed":(LS.get("panel","open"));
    }
  }catch(e){}
  try{ window.dispatchEvent(new Event("resize")); }catch(e){}
  requestAnimationFrame(()=>{
    try{ window.dispatchEvent(new Event("resize")); }catch(e){}
    try{ if(typeof global._onPanel==="function") global._onPanel(); }catch(e){}
  });
}

function setDesktopPreview(on, persist){
  rememberDeviceWidth();
  applyDesktopViewport(on);
  if(persist!==false){
    LS.set("desktopPreview", desktopPreview?"1":"0");
  }
  // Give the browser a tick to re-evaluate media queries at the new width.
  setTimeout(notifyPreviewLayout, 30);
  setTimeout(notifyPreviewLayout, 200);
}

function ensureDesktopToggle(){
  if(document.getElementById("desktopPreviewChk")) return;
  const disp=document.querySelector(".gp-display, aside.panel .grp, .panel .grp");
  // Prefer a Display section if present
  let host=document.querySelector(".gp-display") || document.querySelector("aside.panel .grp");
  if(!host) return;
  const row=document.createElement("div");
  row.className="r checks";
  row.id="desktopPreviewRow";
  row.innerHTML='<label><input type="checkbox" id="desktopPreviewChk"> <span data-i18n="desktopPreview">Desktop preview (1920px)</span></label>';
  host.appendChild(row);
  try{
    const lang=global.RoomI18n?global.RoomI18n.lang():"en";
    const pack=(global.I18N && global.I18N[lang]) || I18N_EXTRA[lang] || I18N_EXTRA.en;
    row.querySelectorAll("[data-i18n]").forEach(el=>{
      const k=el.dataset.i18n; if(pack[k]!=null) el.textContent=pack[k];
    });
  }catch(e){}
}

function bindDesktopToggle(){
  const el=$("#desktopPreviewChk");
  if(!el || el.dataset.bound==="1") return;
  el.dataset.bound="1";
  el.checked = desktopPreview;
  el.onchange=()=> setDesktopPreview(el.checked, true);
}

function mountDesktopPreview(){
  rememberDeviceWidth();
  applyDesktopViewport(desktopPreview);
  ensureDesktopToggle();
  bindDesktopToggle();
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded", mountDesktopPreview);
}else{
  mountDesktopPreview();
}

global.RoomShared = {
  apparentTemp, vaporPressureHpa, withFeels,
  I18N_EXTRA, mergeI18n, trKey,
  setSampleTs, getSampleTs,
  mountTimeDisplay, applyTimeMode, paintSampleTime, ensureTimeChrome,
  queryOverride,
  isDesktopPreview, setDesktopPreview, mountDesktopPreview, applyDesktopViewport
};
})(window);

/* t66u: small "i" toggle that holds the explanations instead of inline paragraphs.
   parts: strings (one <p> each) or nodes; null/"" skipped. opt.right anchors the popup to the right. */
function infoTip(parts, opt){
  opt=opt||{};
  const d=document.createElement("details"); d.className="ix"+(opt.right?" ix-r":"");
  const s=document.createElement("summary"); s.textContent="i"; s.title=opt.label||"Info"; s.setAttribute("aria-label", opt.label||"Info"); d.appendChild(s);
  const b=document.createElement("div"); b.className="ix-body";
  for(const p of [].concat(parts||[])){
    if(p==null||p==="") continue;
    if(typeof p==="string"){ const e=document.createElement("p"); e.textContent=p; b.appendChild(e); } else b.appendChild(p);
  }
  d.appendChild(b);
  return d;
}
if(typeof document!=="undefined" && !window.__ixClose){
  window.__ixClose=true;
  document.addEventListener("click", e=>{ document.querySelectorAll("details.ix[open]").forEach(d=>{ if(!d.contains(e.target)) d.open=false; }); });
  document.addEventListener("keydown", e=>{ if(e.key==="Escape") document.querySelectorAll("details.ix[open]").forEach(d=>{ d.open=false; }); });
}


/* t141u: Recompute past data confirm modal + background job poller */
(function (G) {
  "use strict";
  let root = null;
  const el = (G.RoomIoTDom && G.RoomIoTDom.el) || ((tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; });

  function ensureModal() {
    if (root) return root;
    root = el("div", "rcm"); root.id = "recomputeModal"; root.hidden = true;
    root.setAttribute("role", "dialog"); root.setAttribute("aria-modal", "true"); root.setAttribute("aria-labelledby", "rcmTitle");
    const scrim = el("div", "rcm-scrim");
    const box = el("div", "rcm-box");
    const h = el("h3", "rcm-title", "Recompute past data?"); h.id = "rcmTitle";
    const body = el("p", "rcm-body"); body.id = "rcmBody";
    const foot = el("div", "rcm-foot");
    const btnNew = el("button", "sm rcm-sec", "Only new data"); btnNew.type = "button"; btnNew.id = "rcmOnlyNew";
    const btnAll = el("button", "sm rcm-primary", "Recompute past data"); btnAll.type = "button"; btnAll.id = "rcmRun";
    foot.append(btnNew, btnAll);
    box.append(h, body, foot);
    root.append(scrim, box);
    document.body.appendChild(root);
    return root;
  }

  async function pollJob(jobId, onStatus) {
    for (let i = 0; i < 600; i++) {
      await new Promise((r) => setTimeout(r, 350));
      try {
        const r = await fetch("/hub/recompute/" + encodeURIComponent(jobId), { cache: "no-store" });
        const j = await r.json();
        const job = j && j.job;
        if (!job) break;
        if (job.status === "done") {
          if (onStatus) onStatus("Recomputed " + (job.done_rows || 0) + " pts", "ok");
          return job;
        }
        if (job.status === "error") {
          if (onStatus) onStatus("Recompute failed: " + (job.error || "error"), "err");
          return job;
        }
        if (onStatus) onStatus("Recomputing… " + (job.progress || 0) + "%", "info");
      } catch (_) { break; }
    }
    return null;
  }

  function confirm(opts) {
    const m = ensureModal();
    const names = (opts.labels && opts.labels.length ? opts.labels : opts.keys || []).join(", ");
    m.querySelector("#rcmBody").textContent =
      "Formula changed for " + (names || "metric") + ". Recompute retained history from raw readings?";
    m.hidden = false;
    const btnAll = m.querySelector("#rcmRun");
    const btnNew = m.querySelector("#rcmOnlyNew");
    const scrim = m.querySelector(".rcm-scrim");
    return new Promise((resolve) => {
      const cleanup = () => {
        m.hidden = true;
        btnAll.onclick = null; btnNew.onclick = null; scrim.onclick = null;
        document.removeEventListener("keydown", onKey);
      };
      const trigger = async (onlyNew) => {
        cleanup();
        try {
          const payload = { kind: opts.kind, target_id: opts.targetId, keys: opts.keys || [], only_new: !!onlyNew };
          if (!onlyNew && opts.onStatus) opts.onStatus("Recomputing… 0%", "info");
          const r = await roomFetch("/hub/recompute", {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
          });
          const j = await r.json().catch(() => ({}));
          if (!onlyNew && j && j.job && j.job.job_id) {
            pollJob(j.job.job_id, opts.onStatus);
          }
          resolve({ recompute: !onlyNew, job: j && j.job });
        } catch (e) {
          if (opts.onStatus) opts.onStatus("Recompute failed: " + e.message, "err");
          resolve({ recompute: !onlyNew, error: e.message });
        }
      };
      /* t161u: Esc and clicking outside do nothing — the popup stays open until a button is chosen,
         so the full-history backfill is never skipped silently. Full recompute is the default (focused). */
      const onKey = (ev) => { if (ev.key === "Escape") { ev.preventDefault(); } };
      btnAll.onclick = () => trigger(false);
      btnNew.onclick = () => trigger(true);
      scrim.onclick = null;
      document.addEventListener("keydown", onKey);
      setTimeout(() => { try { btnAll.focus(); } catch (_) {} }, 10);
    });
  }

  G.RoomRecompute = { confirm };
})(typeof window !== "undefined" ? window : globalThis);
