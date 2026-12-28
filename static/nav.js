/* t52u: registry-driven top nav for every 8081 page.
   - The device registry (GET /hub/devices, file devices.json on the board) says which
     pages exist, their names, whether they show in the top bar and in what order.
   - Home is always first. Phone: Home is a tall icon cell + a 2-column grid; more than
     4 device tabs -> 3 tabs + "More ▾". Desktop: as many tabs as fit the header width,
     the rest go into "More ▾".
   - Renders synchronously from a cached copy (no flicker), then refreshes from the server.
   No eval, no innerHTML with registry text (names are user text). */
(function(g){

function roomFetch(url, opts){
  const D=(typeof window!=="undefined"&&window.RoomIoTDom)||(typeof globalThis!=="undefined"&&globalThis.RoomIoTDom);
  if(D&&typeof D.authFetch==="function") return D.authFetch(url, opts);
  return fetch(url, opts);
}
"use strict";
const TYPE_LABEL={
  home:{en:"Home"},
  temp_hum:{en:"Temp & Humidity"},
  ir_ac:{en:"AC Remote"},
  light:{en:"Light"},
  air:{en:"Air Quality"},
  rf433:{en:"RF 433 MHz"},
  custom:{en:"My page"}
};
const TYPE_TEMPLATE={temp_hum:"index.html",light:"light.html",air:"air.html",ir_ac:"ir-ac.html",rf433:null,custom:"page.html"};
const TYPE_GROUP={temp_hum:"sensor",light:"sensor",air:"sensor",ir_ac:"controller",rf433:"controller",custom:"page"};
const TYPE_ICON={temp_hum:"🌡️",light:"💡",air:"🫧",ir_ac:"❄️",rf433:"📡",custom:""};
/* t53u: values a user page can show (keys = devreg.VALUES). src = built-in device that makes it. */
const VALUES={
  temp:{src:"temp",unit:"°C",digits:1,color:"#e0663d",col:"temp_c",label:{en:"Temperature"}},
  hum:{src:"temp",unit:"%RH",digits:0,color:"#2f7fd1",col:"humidity_pct",label:{en:"Humidity"}},
  feels_like:{src:"temp",unit:"°C",digits:1,color:"#0f766e",col:"feels_like_c",label:{en:"Feels like"}},
  lux:{src:"light",unit:"lx",digits:0,color:"#c48a16",col:"lux_lx",label:{en:"Illuminance"}},
  eco2:{src:"air",unit:"ppm",digits:0,color:"#3b82c4",col:"eco2_ppm",label:{en:"eCO₂"}},
  tvoc:{src:"air",unit:"ppb",digits:0,color:"#0f9d8e",col:"tvoc_ppb",label:{en:"TVOC"}},
  aqi:{src:"air",unit:"",digits:0,color:"#7c5cbf",col:"aqi",label:{en:"AQI"}}
};
const valueLabel=(k,l)=>{ const v=VALUES[k]; return v?(v.label[l||lang()]||v.label.en):k; };
/* keep identical to devreg.DEFAULT (a test compares them) */
const DEFAULT={version:1,devices:[
  {id:"temp",sensor:"aht20",type:"temp_hum",name:"",icon:"🌡️",page:"index.html",nav:{visible:true,order:1},builtin:true,source:{kind:"real",model:"AHT20",api:"/api/current"}},
  {id:"ac",sensor:"ir-led",type:"ir_ac",name:"",icon:"❄️",page:"ir-ac.html",nav:{visible:true,order:2},builtin:true,source:{kind:"not_wired",model:"IR LED (dry-run)"}},
  {id:"light",sensor:"bh1750",type:"light",name:"",icon:"💡",page:"light.html",nav:{visible:true,order:3},builtin:true,source:{kind:"real",model:"BH1750"}},
  {id:"air",sensor:"ens160",type:"air",name:"",icon:"🫧",page:"air.html",nav:{visible:true,order:4},builtin:true,source:{kind:"real",model:"ENS160"}},
  {id:"rf433",sensor:"rf433",type:"rf433",name:"",icon:"📡",page:null,nav:{visible:false,order:5},builtin:true,source:{kind:"planned",model:"RF 433MHz"}}
]};
const CACHE="hubRegistry_v1";
const MORE={en:"More"};
const INST={en:"“{n}” uses this page as a template: it still shows the built-in {t} data; its own data source is not connected yet."};
const PHONE_MAX=4;

const lang=()=>(typeof RoomI18n!=="undefined"?RoomI18n.lang():"en");
function label(d,l){ l=l||lang(); if(d && d.name) return d.name; const t=TYPE_LABEL[d&&d.type]; return t?(t[l]||t.en):(d&&d.id)||"?"; }
function clone(x){ return JSON.parse(JSON.stringify(x)); }
function valid(reg){ return reg && Array.isArray(reg.devices) && reg.devices.every(d=>d && typeof d.id==="string" && TYPE_LABEL[d.type]); }
function sorted(reg){ return reg.devices.map((d,i)=>[d,i]).sort((a,b)=>((a[0].nav&&a[0].nav.order)||0)-((b[0].nav&&b[0].nav.order)||0)||a[1]-b[1]).map(x=>x[0]); }
/* items for the bar: Home + visible devices that have a page */
function items(reg){
  const out=[{id:"home",type:"home",page:"home.html",home:true}];
  for(const d of sorted(reg)) if(d.page && d.nav && d.nav.visible) out.push(d);
  return out;
}
function splitPage(p){ const i=(p||"").indexOf("?"); const file=i<0?p:p.slice(0,i); const m=/[?&](?:dev|id)=([^&]+)/.exec(i<0?"":p.slice(i)); return {file, dev:m?decodeURIComponent(m[1]):null}; }
function current(loc){
  loc=loc||location;
  let file=(loc.pathname||"/").split("/").pop()||"home.html";
  let dev=null; try{ const q=new URLSearchParams(loc.search||""); dev=q.get("dev")||q.get("id"); }catch(e){}
  return {file, dev};
}
function isActive(it,cur){ const p=splitPage(it.page); return p.file===cur.file && (p.dev||null)===(cur.dev||null); }
/* which registry device is this page? (?dev=id, else the device whose page is exactly this file) */
function deviceFor(reg,cur){
  if(cur.dev){ const d=reg.devices.find(x=>x.id===cur.dev); if(d) return d; }
  return reg.devices.find(x=>x.page===cur.file)||null;
}
/* phone: device tabs beyond PHONE_MAX collapse into More (3 shown + More) */
function splitPhone(n){ if(n<=PHONE_MAX) return {shown:n, more:false}; return {shown:PHONE_MAX-1, more:true}; }
/* desktop: widths[0] is Home (always shown); keep the active tab; others in order while they fit. */
function splitDesktop(widths, avail, moreW, gap, activeIdx){
  const n=widths.length, all=widths.reduce((a,b)=>a+b,0)+gap*Math.max(0,n-1);
  if(all<=avail+0.5) return {visible:widths.map((_,i)=>i), more:false};
  const vis=[0]; let used=widths[0]+gap+moreW;
  if(activeIdx>0){ used+=widths[activeIdx]+gap; }
  let full=false;
  for(let i=1;i<n;i++){
    if(i===activeIdx){ vis.push(i); continue; }
    if(!full && used+widths[i]+gap<=avail+0.5){ vis.push(i); used+=widths[i]+gap; } else full=true;   // keep the order: after the first miss, the rest go to More
  }
  vis.sort((a,b)=>a-b);
  return {visible:vis, more:true};
}

let REG=null;
try{ const c=JSON.parse(localStorage.getItem(CACHE)||"null"); if(valid(c)) REG=c; }catch(e){}
if(!REG) REG=clone(DEFAULT);
const listeners=[];
/* t53u: dev settings (sampling rates) cached for synchronous use by the simulated pages */
const SCACHE="hubSettings_v1";
function settings(){ try{ const s=JSON.parse(localStorage.getItem(SCACHE)||"null"); if(s&&s.sampling) return s; }catch(e){} return {sampling:{light:{interval_s:60},air:{interval_s:60},temp:{}}}; }
function simStep(id){ const s=settings().sampling[id]; const v=s&&+s.interval_s; if(v>=30&&v<=3600) return Math.round(v);
  const S=g.RoomSensors; if(S&&S.get&&S.get(id)) return S.stepOf(id);   /* t59u: user definitions carry their own rate */
  return 60; }
async function loadSettings(){
  try{ const r=await fetch("/hub/settings",{cache:"no-store"}); if(!r.ok) throw 0; const j=await r.json();
    const before=localStorage.getItem(SCACHE); localStorage.setItem(SCACHE, JSON.stringify(j.settings));
    return {data:j, changed:before!==JSON.stringify(j.settings)}; }catch(e){ return null; }
}
function setReg(r, from){
  if(!valid(r)) return;
  const same=JSON.stringify(r)===JSON.stringify(REG);
  REG=r; try{ localStorage.setItem(CACHE, JSON.stringify(r)); }catch(e){}
  if(!same || from==="force"){ render(); listeners.forEach(f=>{ try{ f(REG); }catch(e){} }); }
}
async function load(){
  try{
    const r=await fetch("/hub/devices",{cache:"no-store"});
    if(!r.ok) throw new Error(r.status);
    const j=await r.json(); setReg(j.registry); return j;
  }catch(e){ return null; }
}
async function save(reg){
  const r=await roomFetch("/hub/devices",{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify(reg)});
  const j=await r.json().catch(()=>({ok:false,error:"HTTP "+r.status}));
  if(!r.ok||!j.ok) throw new Error(j.error||("HTTP "+r.status));
  setReg(j.registry,"force"); return j.registry;
}

/* ---------------- DOM ---------------- */
let nav=null, menu=null, moreBtn=null, openState=false;
const isPhone=()=>matchMedia("(max-width:760px)").matches;
const el=(g.RoomIoTDom&&g.RoomIoTDom.el)||((tag,cls,txt)=>{ const e=document.createElement(tag); if(cls) e.className=cls; if(txt!=null) e.textContent=txt; return e; });
function link(it,cur,l){
  const a=el("a", it.home?"nav-home":"");
  a.href=it.page; a.dataset.dev=it.id;
  if(it.home){ const i=homeIcon(); a.appendChild(i); a.appendChild(el("span","nav-tx",label(it,l))); a.title=label(it,l); a.setAttribute("aria-label",label(it,l)); }
  else a.textContent=label(it,l);
  if(isActive(it,cur)){ a.classList.add("is-active"); a.setAttribute("aria-current","page"); }
  return a;
}
/* t53u: monochrome house (stroke = currentColor), no emoji */
function homeIcon(){
  const NS="http://www.w3.org/2000/svg", svg=document.createElementNS(NS,"svg");
  svg.setAttribute("viewBox","0 0 24 24"); svg.setAttribute("class","nav-ic nav-house"); svg.setAttribute("aria-hidden","true");
  for(const d of ["M3.5 10.6 12 3.8l8.5 6.8","M6 9.2V19.5a.5.5 0 0 0 .5.5H10v-5.2h4V20h3.5a.5.5 0 0 0 .5-.5V9.2"]){
    const p=document.createElementNS(NS,"path"); p.setAttribute("d",d); svg.appendChild(p);
  }
  return svg;
}
function closeMenu(){ openState=false; if(menu) menu.hidden=true; if(moreBtn) moreBtn.setAttribute("aria-expanded","false"); }
function openMenu(){
  if(!menu||!moreBtn) return;
  openState=true; menu.hidden=false; moreBtn.setAttribute("aria-expanded","true");
  const r=moreBtn.getBoundingClientRect(), W=document.documentElement.clientWidth;
  menu.style.top=Math.round(r.bottom+4)+"px";
  const mw=Math.max(menu.offsetWidth, r.width);
  menu.style.minWidth=Math.round(r.width)+"px";
  menu.style.left=Math.round(Math.max(6, Math.min(W-mw-6, r.right-mw)))+"px";
}
function render(){
  if(typeof document==="undefined") return;
  nav=nav||document.querySelector("nav.pagenav");
  if(!nav) return;
  if(UNIFIED){
    unifyNav();
    if(!moreBtn){
      moreBtn=el("button","nav-more"); moreBtn.type="button"; moreBtn.hidden=true; moreBtn.setAttribute("aria-hidden","true");
      nav.appendChild(moreBtn);
    }
    if(!menu){ menu=el("div","nav-menu"); menu.setAttribute("role","menu"); menu.hidden=true; document.body.appendChild(menu); }
    unifiedLayout();
    return;
  }
  const l=lang(), cur=current(), its=items(REG);
  nav.classList.add("nav-managed");
  nav.textContent="";
  its.forEach(it=>nav.appendChild(link(it,cur,l)));
  moreBtn=el("button","nav-more"); moreBtn.type="button"; moreBtn.setAttribute("aria-haspopup","menu"); moreBtn.setAttribute("aria-expanded","false");
  nav.appendChild(moreBtn);
  if(!menu){
    menu=el("div","nav-menu"); menu.setAttribute("role","menu"); menu.hidden=true; document.body.appendChild(menu);
    document.addEventListener("click",e=>{ if(openState && !menu.contains(e.target) && e.target!==moreBtn && !(moreBtn&&moreBtn.contains(e.target))) closeMenu(); });
    document.addEventListener("keydown",e=>{ if(e.key==="Escape"&&openState){ closeMenu(); moreBtn&&moreBtn.focus(); } });
    addEventListener("scroll",closeMenu,true);
  }
  moreBtn.onclick=e=>{ e.stopPropagation(); openState?closeMenu():openMenu(); };
  nav.dataset.count=String(its.length-1);
  instanceNote(cur,l);
  layout();
}
function layout(){
  if(!nav||!moreBtn) return;
  if(UNIFIED){ unifiedLayout(); return; }
  closeMenu();
  const l=lang(), links=[...nav.querySelectorAll("a")], cur=current();
  links.forEach(a=>{ a.hidden=false; });
  moreBtn.hidden=true;
  let hide=[];
  if(isPhone()){
    const s=splitPhone(links.length-1);
    nav.classList.toggle("nav-2rows", Math.min(s.shown+(s.more?1:0), links.length-1)>2);
    if(s.more){ hide=links.slice(1+s.shown); }
  }else{
    nav.classList.remove("nav-2rows");
    const gap=parseFloat(getComputedStyle(nav).columnGap)||6;
    moreBtn.hidden=false; moreBtn.textContent=MORE[l]+" ▾"; const mw=moreBtn.offsetWidth; moreBtn.hidden=true;
    const widths=links.map(a=>a.offsetWidth);
    const avail=nav.clientWidth;
    const act=links.findIndex(a=>a.classList.contains("is-active"));
    const s=splitDesktop(widths, avail, mw, gap, act);
    if(s.more) hide=links.filter((_,i)=>s.visible.indexOf(i)<0);
  }
  menu.textContent="";
  if(hide.length){
    hide.forEach(a=>{ a.hidden=true; const m=a.cloneNode(true); m.hidden=false; m.setAttribute("role","menuitem"); m.className=a.classList.contains("is-active")?"is-active":""; menu.appendChild(m); });
    const act=hide.find(a=>a.classList.contains("is-active"));
    moreBtn.hidden=false;
    moreBtn.textContent=(act?act.textContent:MORE[l])+" ▾";
    moreBtn.classList.toggle("is-active", !!act);
    moreBtn.title=MORE[l];
  }
}
function instanceNote(cur,l){
  const old=document.getElementById("navInstNote"); if(old) old.remove();
  const oi=document.getElementById("navInst"); if(oi) oi.remove();
  const d=deviceFor(REG,cur);
  if(!d || !cur.dev || d.builtin || d.type==="custom") return;
  const base=REG.devices.find(x=>x.builtin && x.type===d.type);
  const n=el("div","nav-inst-note"); n.id="navInstNote";
  n.textContent=INST[l].replace("{n}",label(d,l)).replace("{t}",label(base||{type:d.type},l));
  const h=document.querySelector("header"); if(h && h.parentNode) h.parentNode.insertBefore(n,h.nextSibling);
  const b=document.querySelector(".header-bar .brand"); const o=document.getElementById("navInst"); if(o) o.remove();
  if(b){ const s=el("span","nav-inst",label(d,l)); s.id="navInst"; b.parentNode.insertBefore(s,b.nextSibling); }
}
function boot(){
  render();
  const b=document.querySelector(".header-bar .brand");
  if(b && !b.closest("a")){ b.classList.add("brand-link"); b.addEventListener("click",()=>{ location.href="home.html"; }); }
  let raf=0; const re=()=>{ cancelAnimationFrame(raf); raf=requestAnimationFrame(layout); };
  addEventListener("resize",re);
  addEventListener("roomfonts",re);
  if(document.fonts&&document.fonts.ready) document.fonts.ready.then(re);
  try{ new MutationObserver(()=>render()).observe(document.documentElement,{attributes:true,attributeFilter:["lang"]}); }catch(e){}
  try{ const ro=new ResizeObserver(re); const h=document.querySelector(".header-bar")||document.querySelector("header"); if(h) ro.observe(h); if(nav) ro.observe(nav); }catch(e){}
  setTimeout(re,600);
  load(); loadSettings(); refreshUnifiedNav();
}
/* t114u: ONE top-bar source. devserver injects the final <nav class="pagenav" data-ssr="1">
   (Home, visible pages by nav order, AC Remote) into every HTML response, so the first paint
   already shows every item at once in the final order. The client never rebuilds the bar from
   the device registry any more, and only refreshes it in place when /hub/pages actually differs. */
const UNIFIED = true;
const PCACHE = "hubPagesNav_v1";
function unifyNav(){
  const n = document.querySelector("nav.pagenav");
  if(!n) return false;
  const home = [...n.querySelectorAll("a")].find(a=>a.getAttribute("href")==="home.html");
  if(home && !home.classList.contains("nav-home")){
    home.classList.add("nav-home"); home.dataset.dev = "home";
    const tx = document.createElement("span"); tx.className = "nav-tx"; tx.textContent = home.textContent;
    home.textContent = ""; home.appendChild(homeIcon()); home.appendChild(tx);
    home.title = tx.textContent; home.setAttribute("aria-label", tx.textContent);
  }
  n.classList.add("nav-managed");
  return true;
}
function navLinks(n){ return [...n.querySelectorAll(":scope > a")]; }
/* entries: [{href,label}] without Home / AC Remote handling differences — the full list */
function applyUnified(entries){
  const n = document.querySelector("nav.pagenav");
  if(!n || !Array.isArray(entries) || !entries.length) return false;
  const cur = navLinks(n).map(a=>[a.getAttribute("href"), a.textContent.replace(/^\s+|\s+$/g,"")]);
  const want = entries.map(e=>[e.href, String(e.label)]);
  if(JSON.stringify(cur)===JSON.stringify(want)) return false;   // identical: leave the DOM untouched
  const c = current();
  const keep = navLinks(n);
  keep.forEach(a=>a.remove());
  const before = moreBtn && moreBtn.parentNode===n ? moreBtn : null;
  want.forEach(([href,label])=>{
    const a = document.createElement("a"); a.href = href; a.textContent = label;
    const sp = splitPage(href);
    if(sp.file===c.file && (sp.dev||null)===(c.dev||null)){ a.className="is-active"; a.setAttribute("aria-current","page"); }
    n.insertBefore(a, before);
  });
  unifyNav();
  layout();
  return true;
}
function entriesFromNav(){
  const n = document.querySelector("nav.pagenav");
  return n ? navLinks(n).map(a=>({href:a.getAttribute("href"), label:a.textContent.replace(/^\s+|\s+$/g,"")})) : [];
}
function entriesFromPages(list){
  const out = [{href:"home.html", label:"Home"}];
  list.filter(p=>!p.nav||p.nav.visible!==false).sort((a,b)=>((a.nav&&a.nav.order)||10)-((b.nav&&b.nav.order)||10))
    .forEach(p=>out.push({href:"page.html?id="+encodeURIComponent(p.id), label:String(p.title||p.id||"")}));
  return out;
}
/* t152u: AC Remote is appended only while the AC control is shown on Home (data/controller_prefs.json).
   If /hub/controllers cannot be read, keep whatever the server-rendered bar currently has. */
async function acShownInNav(){
  try{
    const r = await fetch("/hub/controllers",{cache:"no-store"});
    if(r.ok){
      const j = await r.json();
      const ac = j && Array.isArray(j.controllers) ? j.controllers.find(c=>c && c.id==="ac") : null;
      if(ac) return ac.visible !== false;
    }
  }catch(_){}
  const n = document.querySelector("nav.pagenav");
  return !!(n && n.querySelector('a[href="ir-ac.html"]'));
}
async function refreshUnifiedNav(){
  try{
    if(typeof fetch!=="function") return;
    const r = await fetch("/hub/pages",{cache:"no-store"});
    if(!r.ok) return;
    const j = await r.json();
    if(!j||!j.ok||!Array.isArray(j.pages)) return;
    const entries = entriesFromPages(j.pages);
    if(await acShownInNav()) entries.push({href:"ir-ac.html", label:"AC Remote"});
    try{ localStorage.setItem(PCACHE, JSON.stringify(entries)); }catch(e){}
    applyUnified(entries);
  }catch(_){}
}
function unifiedLayout(){
  if(!nav||!moreBtn) return;
  moreBtn.hidden = true;
  [...nav.querySelectorAll("a")].forEach(a=>{ a.hidden = false; });
  nav.classList.remove("nav-2rows");
  closeMenu();
  revealActive();
}
/* t114u: on the phone strip, scroll the current tab into view horizontally (nav only, never the page) */
function revealActive(){
  if(!nav || nav.scrollWidth<=nav.clientWidth+1) return;
  const a=nav.querySelector(":scope > a.is-active");
  if(!a) return;
  if(getComputedStyle(nav).position==="static") nav.style.position="relative";
  const l=a.offsetLeft-(a.offsetParent===nav?0:nav.offsetLeft), r=l+a.offsetWidth;   // nav is the offsetParent once positioned
  if(l<nav.scrollLeft) nav.scrollLeft=Math.max(0,l-8);
  else if(r>nav.scrollLeft+nav.clientWidth) nav.scrollLeft=r-nav.clientWidth+8;
}

g.RoomNav={DEFAULT, TYPE_LABEL, TYPE_TEMPLATE, TYPE_GROUP, TYPE_ICON, PHONE_MAX, label, items, sorted, splitPage, current, isActive, deviceFor,
  splitPhone, splitDesktop, registry:()=>REG, VALUES, valueLabel, settings, simStep, loadSettings, load, save, setReg, render, layout, onChange:f=>listeners.push(f), lang, refreshUnifiedNav};
if(typeof document!=="undefined" && document.addEventListener){
  if(document.readyState==="loading"){
    if(document.querySelector("nav.pagenav")){
      const n0=document.querySelector("nav.pagenav");
      if(UNIFIED && n0.dataset.ssr!=="1"){ try{ const c=JSON.parse(localStorage.getItem(PCACHE)||"null"); if(Array.isArray(c)) applyUnified(c); }catch(e){} }
      render();
    }
    document.addEventListener("DOMContentLoaded",boot);
  } else boot();
}
})(typeof window!=="undefined"?window:globalThis);
