/* t53u: device list (flush rows, model names, no emoji/sparklines), My pages + Add page wizard,
   Download readings modal (datasrc.js). t93u: sensor rows open sensors.html?id=<id>; no sampling section.
   t52u Home: device cards with live status, controllers, nav editor, system/network.
   Data: GET /hub/status (read-only, 8081), GET/PUT /hub/devices (registry), production
   read-only /api/history for the real sensor's sparkline. Simulated devices use the same
   deterministic demo functions as their pages (RoomIoT.demo). All user text goes in via
   textContent. */
(function(){

function roomFetch(url, opts){
  const D=(typeof window!=="undefined"&&window.RoomIoTDom)||(typeof globalThis!=="undefined"&&globalThis.RoomIoTDom);
  if(D&&typeof D.authFetch==="function") return D.authFetch(url, opts);
  return fetch(url, opts);
}
"use strict";
const T={
  en:{navHome:"Home", hmSensors:"Sensors", hmControllers:"Controls", hmNav:"Top bar", hmSystem:"System & network",
    hmNavHint:"Choose which pages show in the top bar and their order (drag ⋮⋮ or use ↑ ↓). Home is always first. Saved on the board, so every phone and computer sees the same bar.",
    hmSave:"Save", hmRevert:"Undo changes", hmDefaults:"Default bar", hmSaved:"Saved ✓", hmDirty:"Unsaved changes", hmSaveFail:"Not saved: {e}",
    hmDefaultsDone:"Default order loaded — press Save to keep it.",
    hmAddPh:"name, e.g. 2F temp", hmAdded:"Added “{n}” (no hardware yet — it shows demo data). Press Save.",
    hmShow:"Show", hmUp:"Move up", hmDown:"Move down", hmRemove:"Remove", hmFixed:"always first", hmNoPage:"no page yet",
    hmNamePh:"(default name)", hmOpen:"Open", hmDrag:"Drag to reorder",
    st_working:"working", st_starting:"starting", st_waiting:"waiting", st_disconnected:"disconnected", st_simulated:"simulated", st_not_wired:"not wired", st_planned:"planned", st_unknown:"checking…",
    rs_fresh:"last reading {a} ago", rs_stale:"last reading {a} ago (over 3 min)", rs_no_reading:"no reading yet", rs_service_unreachable:"the sensor pipeline (sensord) is not running",
    rs_service_starting:"service is starting", rs_first_reading_pending:"service just started — waiting for the first reading", rs_demo_data:"demo data in this browser — no sensor connected",
    rs_dry_run:"wired (IR LED via S8050 on PA6); commands are only logged (dry-run)", rs_placeholder:"wired (SYN115 433 MHz transmitter on PA1); transmit not implemented yet",
    src_real:"real", src_simulated:"simulated", src_not_wired:"not wired", src_planned:"planned",
    acLast:"Last sent (dry-run)", acNever:"nothing sent yet", acSched:"Automation", acSchedOn:"running · every {s} s", acSchedOff:"stopped",
    on:"on", off:"off", mode_cool:"cool", mode_heat:"heat", mode_dry:"dry", mode_fan:"fan", mode_auto:"auto", fan:"fan",
    sysNet:"Network", sysHost:"Machine", sysData:"Data", sysSvc:"Services",
    kHost:"Hostname", kLan:"LAN", kWifi:"Wi-Fi signal", kTs:"Tailscale", kDns:"MagicDNS", kUrls:"Open", kProd:"production", kDev:"dev",
    kUptime:"Uptime", kLoad:"Load (1/5/15 min)", kTemp:"CPU temp", kMem:"RAM", kDisk:"Disk /", kDb:"readings.db", kRows:"Readings", kSince:"Since", kCtl:"ctl.db (AC remote)",
    kDht:"room-iot.service", kDev8081:"web app (8080)", tsOnline:"online", tsOffline:"offline", tsNone:"not available",
    used:"{u} of {t}", running:"running", since:"since {d}", pid:"pid {p}", restarts:"restarts: {n}", ticks:"scheduler {s}",
    ago:"{t} ago", sysAge:"updated {t} ago", sumLine:"{w} working · {d} disconnected", loadFail:"Status unavailable: {e}",
    spark6h:"last 6 h", typ_temp_hum:"Temp & humidity", typ_light:"Light", typ_air:"Air quality", typ_ir_ac:"IR air-con remote", typ_rf433:"RF 433 MHz", typ_custom:"My dashboard",
    hmPages:"Dashboards", hmAddPage:"Manage dashboards", hmPagesNone:"No dashboards yet. “Add dashboard” lets you pick a name, the values, how many readings and plots, and their colours.",
    hmEdit:"Edit", hmDelete:"Delete", hmDelAsk:"Delete the dashboard “{n}”? Only the dashboard layout is removed — no readings are deleted.", hmDeleted:"Deleted “{n}”.", hmCreated:"Created “{n}”.", hmUpdated:"Saved “{n}”.",
    hmPageVals:"{v}", hmPageOf:"Tiles {t} · plots {c}", hmUserPage:"user dashboard",
    hmDownload:"Download readings", hmDlHint:"Pick a time range and which values from which dashboards. Values come from the readings sensord stored on this board (read-only).",
    hmDlOpen:"Download…", dlTitle:"Download readings", dlRange:"Time range", dlFrom:"From", dlTo:"To", dlWhat:"What to include", dlFormat:"Format",
    dlRows:"Rows ≈ {n} · columns {c}", dlRowsCount:"counting…", dlRowsNone:"choose at least one value", dlGo:"Download", dlBusy:"preparing…", dlDone:"Downloaded {f} (rows: {n}).",
    dlTooMany:"Too many rows ({n}); pick a shorter range.", dlFail:"Download failed: {e}", dlSimTag:"simulated", dlAllRange:"all",
    dlBadRange:"“From” must be before “To”.", dlP1h:"1 h", dlP6h:"6 h", dlP1d:"1 day", dlP7d:"7 days", dlP30d:"30 days", dlCustom:"custom", dlNote:"Same value on several dashboards → one column.",
    dlSelAll:"all", dlSelNone:"none",
    hmSensDefs:"Manage sensors", hmAddSensor:"Add sensor", smDefNote:"definition {d}"}
};
const I=(typeof window!=="undefined"&&window.I18N); if(I){ for(const l of Object.keys(T)) Object.assign(I[l]||(I[l]={}), T[l]); }
const $=s=>document.querySelector(s);
const tr=k=>(window.RoomIoT?RoomIoT.tr(k):(T.en[k]||k));
const fmt=(k,o)=>{ let s=tr(k); for(const x in o) s=s.split("{"+x+"}").join(o[x]); return s; };
const lang=()=>(typeof RoomI18n!=="undefined"?RoomI18n.lang():"en");
const el=(window.RoomIoTDom&&window.RoomIoTDom.el)||((tag,cls,txt)=>{ const e=document.createElement(tag); if(cls) e.className=cls; if(txt!=null) e.textContent=txt; return e; });
const css=n=>getComputedStyle(document.documentElement).getPropertyValue(n).trim();
function dur(s){
  s=Math.max(0,Math.round(s));
  if(s<60) return s+" s";
  if(s<3600) return Math.floor(s/60)+" min";
  if(s<86400){ const h=Math.floor(s/3600), m=Math.floor(s%3600/60); return h+" h "+m+" min"; }
  const d=Math.floor(s/86400), h=Math.floor(s%86400/3600); return d+" d "+h+" h";
}
function bytes(b){ if(b==null) return "–"; b=+b; const u=["B","kB","MB","GB","TB"]; let i=0; while(b>=1024&&i<u.length-1){ b/=1024; i++; } return (i?b.toFixed(b<10?2:1):b.toFixed(0))+" "+u[i]; }
function dateStr(ts){ const d=new Date(ts*1000), p=n=>String(n).padStart(2,"0"); return d.getFullYear()+"-"+p(d.getMonth()+1)+"-"+p(d.getDate())+" "+p(d.getHours())+":"+p(d.getMinutes()); }
/* t58u: collapse a repeated model / default page name (e.g. RF 433MHz twice).
   Compare ignoring spaces and case. When they match (or the name is empty, so the
   type label is used and equals the model), show a source/status fallback instead. */
function sameLabel(a,b){ const n=s=>String(s||"").replace(/\s+/g,"").toLowerCase(); return !!n(a) && n(a)===n(b); }
function rowSubtext(model, userName, typLabel, fallback){
  const name=(userName==null?"":String(userName)).trim() || typLabel || "";
  if(name && !sameLabel(name, model)) return name;
  return fallback||"";
}
function kindFallback(kind){
  return {planned:"st_planned", not_wired:"st_not_wired", simulated:"src_simulated", real:"src_real"}[kind]||"";
}

/* ---------- state ---------- */
let STATUS=null, STATUS_ERR=null;
let DRAFT=null;                 // registry being edited
const N=()=>window.RoomNav;
const reg=()=>N().registry();
const devLabel=d=>N().label(d,lang());
const clone=x=>JSON.parse(JSON.stringify(x));
const isDirty=()=>DRAFT && JSON.stringify(normalise(DRAFT))!==JSON.stringify(normalise(reg()));
function normalise(r){ return N().sorted(r).map(d=>[d.id,d.name||"",!!(d.nav&&d.nav.visible),d.type,d.page||null,d.source&&d.source.kind]); }

/* ---------- demo values (same functions as the Light / Air pages) ---------- */
function demoTemp(t,salt){ const D=RoomIoT.demo, h=new Date(t*1000).getHours()+new Date(t*1000).getMinutes()/60;
  return 25.5+1.6*Math.sin((h-9)/24*2*Math.PI)+(D.valueNoise(t,1800,salt)-.5)*0.8; }
function demoHum(t,salt){ return 62+6*Math.cos(new Date(t*1000).getHours()/24*2*Math.PI)+(RoomIoT.demo.valueNoise(t,2400,salt+7)-.5)*4; }
function seedOf(id){ let h=7; for(const c of id) h=(h*31+c.charCodeAt(0))|0; return Math.abs(h)%997; }
/* t59u: current simulated values come from the sensor definitions (server runs each
   definition's script: GET /hub/sensors/values); the browser formula is the fallback
   while the server value is missing and the built-in script is unchanged. */
let DEF_VALS=null;
function defNow(d){
  const S=window.RoomSensors; const id=S?S.defForDevice(d):null;
  const x=id&&DEF_VALS&&DEF_VALS[id]; if(!x||!x.values) return null;
  const v=x.values;
  if(d.type==="light" && v.lux!=null){ return {main:Math.round(v.lux)+" lx", sub:tr("lvl_"+RoomIoT.demo.luxLevelKey(v.lux))}; }
  if(d.type==="air" && v.eco2!=null){ return {main:"eCO₂ "+v.eco2+" ppm", sub:"TVOC "+v.tvoc+" ppb · AQI "+v.aqi}; }
  return null;
}
function demoNow(d,t){
  const D=RoomIoT.demo;
  const fromDef=defNow(d); if(fromDef) return fromDef;
  const S=window.RoomSensors, id=S?S.defForDevice(d):null;
  if(id && !S.mirrorOk(id) && (d.type==="light"||d.type==="air"||d.type==="temp_hum")) return null;   // t79u: no demo values for real sensors
  if(d.type==="light"){ const lx=D.sampleLux(t); return {main:Math.round(lx)+" lx", sub:tr("lvl_"+D.luxLevelKey(lx))}; }
  if(d.type==="air"){ const a=D.sampleAir(t); return {main:"eCO₂ "+a.eco2+" ppm", sub:"TVOC "+a.tvoc+" ppb · AQI "+a.aqi}; }
  if(d.type==="temp_hum"){ const s=seedOf(d.id); return {main:demoTemp(t,s).toFixed(1)+" °C", sub:Math.round(demoHum(t,s))+" %RH"}; }
  return null;
}
/* ---------- t53u device list: flush square rows, model name first, no emoji / charts ---------- */
function badge(st){ return el("span","hm-badge st-"+st, tr("st_"+st)); }
function reasonText(s){
  if(!s) return tr("st_unknown");
  const a=s.age_s!=null?dur(s.age_s):"";
  return fmt("rs_"+s.reason,{a});
}
function modelOf(d){ return (d.source&&d.source.model)||tr("typ_"+d.type); }
function shortReading(d,st,now){
  if(d.source.kind==="real" && (d.type==="temp_hum"||d.type==="custom")) return st&&st.reading?(+st.reading.temp).toFixed(1)+" °C · "+Math.round(+st.reading.hum)+" %RH":"–";
  if(d.source.kind==="real"){ const v=defNow(d); return v?v.main+(v.sub&&d.type==="light"?" · "+v.sub:""):"–"; }
  if(d.source.kind==="simulated"){ const v=demoNow(d,now); return v?v.main+(v.sub&&d.type==="light"?" · "+v.sub:""):"–"; }
  if(d.type==="ir_ac"&&st&&st.ac){ const ac=st.ac, s=ac.last_state||{};
    return ac.last_send_ts?[tr(s.power==="on"?"on":"off"), tr("mode_"+s.mode), (s.set!=null?s.set+" °C":"")].filter(Boolean).join(" · "):tr("acNever"); }
  return "";
}
function ageText(d,st,now){
  if(d.source.kind==="real") return st&&st.age_s!=null?fmt("ago",{t:dur(st.age_s)}):reasonText(st);
  if(d.type==="ir_ac"&&st&&st.ac&&st.ac.last_send_ts) return fmt("ago",{t:dur(now-st.ac.last_send_ts)});
  return "";   // simulated / not wired / planned: the badge says it; full reason is the row tooltip
}
/* t93u: a sensor row opens that sensor's management page (sensors.html?id=<sensor>); display pages
   are reached from the top bar and "My pages". Controllers keep their own page. */
function sensorPage(id){ return "sensors.html?id="+encodeURIComponent(id); }
function sensorIdOf(d){
  if(N().TYPE_GROUP[d.type]!=="sensor") return null;
  const m=(window.RoomSensors&&RoomSensors.DEVICE_SENSOR)||{temp:"aht20", light:"bh1750", air:"ens160"};
  return (d.source&&d.source.sensor)||m[d.id]||null;
}
function row(d,now){
  const st=STATUS&&STATUS.devices?STATUS.devices[d.id]:null, status=st?st.status:"unknown";
  const sid=sensorIdOf(d), href=sid?sensorPage(sid):d.page;
  const r=el(href?"a":"div","hm-li st-"+status); r.dataset.dev=d.id; if(sid) r.dataset.sensor=sid; if(href) r.href=href;
  const a=el("div","hm-li-a");
  const model=modelOf(d);
  const m=el("b","hm-li-model",model); a.appendChild(m);
  let sub=rowSubtext(model, d.name, N().label({type:d.type},lang()), kindFallback(d.source&&d.source.kind)?tr(kindFallback(d.source.kind)):"");
  if(d.type==="ir_ac"&&st&&st.ac){ const extra=tr("acSched")+" "+(st.ac.scheduler&&st.ac.scheduler.running?tr("on"):tr("off")); sub=sub?sub+" · "+extra:extra; }
  a.appendChild(el("span","hm-li-sub",sub));
  r.appendChild(a);
  r.appendChild(el("span","hm-li-val",shortReading(d,st,now)));
  const c=el("div","hm-li-st"); c.appendChild(badge(status)); c.appendChild(el("span","hm-li-age",ageText(d,st,now))); r.appendChild(c);
  r.appendChild(el("span","hm-li-chev",href?"›":""));
  r.title=reasonText(st)||(sid?"Manage "+sid:"");
  return r;
}
function pageRow(d){
  const L=d.layout||{}, r=el("div","hm-li hm-li-page"); r.dataset.dev=d.id;
  const a=el("a","hm-li-a"); a.href=d.page;
  a.appendChild(el("b","hm-li-model",devLabel(d)));
  const dl=k=>{ const x=(L.derived||[]).find(z=>z.key===k); return x?(x.label||k.slice(1))+" (= "+x.expr+")":N().valueLabel(k,lang()); };   // t61u: derived readings
  a.appendChild(el("span","hm-li-sub",(L.values||[]).map(dl).join(" · ")));
  r.appendChild(a);
  r.appendChild(el("span","hm-li-val",fmt("hmPageOf",{t:(L.tiles||[]).length,c:(L.charts||[]).length})));
  const act=el("div","hm-li-act");
  const e=el("button","sm",tr("hmEdit")); e.type="button"; e.onclick=()=>openWizard(d.id); act.appendChild(e);
  const x=el("button","sm hm-danger",tr("hmDelete")); x.type="button"; x.onclick=()=>deletePage(d.id); act.appendChild(x);
  r.appendChild(act);
  return r;
}
/* t88u: real sensors that have no device of their own (e.g. the AHT21 combo board) still get a row on Home:
   model, live values from sensord, its status, and a link to the user page that shows it (if there is one). */
function extraSensors(){
  const S=window.RoomSensors; if(!S) return [];
  const covered=new Set(reg().devices.filter(d=>d.type!=="custom").map(d=>S.defForDevice(d)).filter(Boolean));
  return S.defs().filter(sd=>sd.kind==="sensor"&&sd.mode==="real"&&!covered.has(sd.id));
}
function defValueText(sd){
  const v=DEF_VALS&&DEF_VALS[sd.id]&&DEF_VALS[sd.id].values; if(!v) return "–";
  const parts=(sd.values||[]).filter(x=>x.key!=="feels_like"&&v[x.key]!=null&&isFinite(v[x.key])).slice(0,3)
    .map(x=>Number(v[x.key]).toFixed(x.decimals!=null?x.decimals:1)+(x.unit?" "+x.unit:""));
  return parts.length?parts.join(" · "):"–";
}
function sensorRow(sd,now){
  const st=STATUS&&STATUS.sensors?STATUS.sensors[sd.id]:null, status=st?st.status:"unknown";
  const pg=reg().devices.find(d=>d.type==="custom"&&d.page&&(d.layout&&d.layout.values||[]).some(v=>v.indexOf(sd.id+".")===0));
  const r=el("a","hm-li st-"+status); r.dataset.dev=sd.id; r.dataset.sensor=sd.id; r.href=sensorPage(sd.id);
  const a=el("div","hm-li-a"); a.appendChild(el("b","hm-li-model",sd.model||sd.id));
  a.appendChild(el("span","hm-li-sub",pg?devLabel(pg):(sd.name||""))); r.appendChild(a);
  r.appendChild(el("span","hm-li-val",defValueText(sd)));
  const c=el("div","hm-li-st"); c.appendChild(badge(status)); c.appendChild(el("span","hm-li-age",st&&st.age_s!=null?fmt("ago",{t:dur(st.age_s)}):reasonText(st))); r.appendChild(c);
  r.appendChild(el("span","hm-li-chev","›")); r.title=reasonText(st);
  return r;
}

/* t141u: Home Sensors section backed by /hub/drivers (persisted order, enable toggle, download modal, MB/mo) */
let DRIVERS = null;
let DRIVERS_FAILED = false;   // t141u-b
const H_IC_PWR = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v8"></path><path d="M6.8 6.8a8 8 0 1 0 10.4 0"></path></svg>';

function setSensMsg(txt, cls){
  const m = $("#sensMsg"); if(!m) return;
  m.textContent = txt || "";
  m.className = "hm-inline-msg" + (cls ? " " + cls : "");
}
async function loadDriversHome(){
  try{
    const r = await fetch("/hub/drivers", {cache:"no-store"});
    if(!r.ok){ DRIVERS_FAILED = true; return; }
    const j = await r.json();
    if(j && Array.isArray(j.drivers)) DRIVERS = j.drivers;
    else DRIVERS_FAILED = true;
  }catch(_){ DRIVERS_FAILED = true; }
}
function reordering(){ return !!(window.RoomReorder && window.RoomReorder.isDragging()); }
/* t207u: apply a new id order (from the 6-dot drag handle) and persist it with the existing endpoint */
function reorderByIds(list, ids){ const m=new Map(list.map(x=>[x.id,x])); return ids.map(id=>m.get(id)).filter(Boolean); }
async function saveDriverOrder(focusSid){
  if(!DRIVERS) return;
  try{
    const r = await roomFetch("/hub/drivers/order", {
      method:"PUT", headers:{"Content-Type":"application/json"},
      body: JSON.stringify({order: DRIVERS.map(d=>d.id)})
    });
    const j = await r.json().catch(()=>({}));
    if(!r.ok || j.ok === false) throw new Error(j.error || ("HTTP "+r.status));
    if(Array.isArray(j.drivers)) DRIVERS = j.drivers;
    setSensMsg("", "");
    renderCards();
    if(focusSid && window.RoomReorder) window.RoomReorder.focusGrip($("#gridSensors"), focusSid);
  }catch(e){ setSensMsg("Could not save sensor order: "+e.message, "bad"); }
}
function applyDriverOrder(ids, focusSid){
  if(!DRIVERS || !ids) return;
  DRIVERS = reorderByIds(DRIVERS, ids);
  renderCards();
  saveDriverOrder(focusSid);
}
function driverGrip(drv){
  const R = window.RoomReorder; if(!R) return null;
  const ids = () => DRIVERS.map(d=>d.id);
  return R.makeGrip(drv.name || drv.id,
    (e) => R.start(e, e.currentTarget.closest(".hm-li"), {container: $("#gridSensors"), itemSelector: ".hm-li[data-reorder-id]",
      onDrop: (from, to, before) => applyDriverOrder(R.moveId(ids(), from, to, before))}),
    (delta) => applyDriverOrder(R.stepId(ids(), drv.id, delta), drv.id));
}
async function toggleDriverEnabled(drv){
  const next = !drv.enabled;
  try{
    const r = await roomFetch("/hub/drivers/"+encodeURIComponent(drv.id)+"/prefs", {
      method:"PUT", headers:{"Content-Type":"application/json"},
      body: JSON.stringify({enabled: next})
    });
    const j = await r.json().catch(()=>({}));
    if(!r.ok || j.ok === false){
      setSensMsg(j.error || ("HTTP "+r.status), "bad");
      return;
    }
    drv.enabled = next;
    if(!next) drv.status = "disabled";
    setSensMsg("", "");
    await loadDriversHome();
    renderCards();
  }catch(e){ setSensMsg(e.message, "bad"); }
}
function driverLiveText(drv){
  if(!drv.enabled) return "Disabled";
  const comp = drv.computed || {};
  const parts = (drv.readings || []).slice(0, 3).map(r => {
    const c = comp[r.key];
    const v = c ? c.value : (drv.live && drv.live.values ? drv.live.values[r.key] : null);
    if(v == null || !isFinite(v)) return null;
    const d = r.digits != null ? r.digits : 1;
    return Number(v).toFixed(d) + (r.unit ? " " + r.unit : "");
  }).filter(Boolean);
  return parts.length ? parts.join(" · ") : "–";
}
function driverSensorRow(drv, idx, total){
  const st = drv.status || (drv.enabled ? "unknown" : "disabled");
  const r = el("div", "hm-li hm-li-sens st-" + st + (drv.enabled ? "" : " is-disabled"));
  r.dataset.dev = drv.id; r.dataset.sensor = drv.id; r.dataset.reorderId = drv.id; r.classList.add("rl-drag");

  const a = el("a", "hm-li-a"); a.href = sensorPage(drv.id);
  a.appendChild(el("b", "hm-li-model", drv.name || drv.model || drv.id));
  const mb = drv.storage && drv.storage.mb_per_month != null ? (drv.storage.mb_per_month.toFixed(1) + " MB/mo") : "";
  const subTxt = (drv.model && drv.name && drv.name !== drv.model ? drv.model + (mb ? " · " + mb : "") : mb);
  if(subTxt) a.appendChild(el("span", "hm-li-sub hm-li-mb", subTxt));

  const val = el("span", "hm-li-val", driverLiveText(drv));

  const c = el("div", "hm-li-st");
  const sb = badge(st);
  if(st === "disconnected"){
    const reason = (drv.status_detail && drv.status_detail.sensor_error) || (drv.live && drv.live.error);
    if(reason){ sb.title = reason; r.title = reason; }
  }
  c.appendChild(sb);
  const age = drv.live && drv.live.age_s != null && drv.enabled ? fmt("ago", {t: dur(drv.live.age_s)}) : "";
  if(age) c.appendChild(el("span", "hm-li-age", age));

  const act = el("div", "hm-li-act");
  const mk = (cls, svg, title, aria) => {
    const b = el("button", "hm-ic-btn " + cls); b.type = "button"; b.title = title;
    b.setAttribute("aria-label", aria || title); b.innerHTML = svg; return b;
  };
  // t207u: order is changed with the 6-dot drag handle at the left of the row; buttons: enable, download
  const en = mk("hm-sn-en" + (drv.enabled ? " is-on" : ""), H_IC_PWR,
    drv.enabled ? "Enabled (click to stop sampling)" : "Disabled (click to enable sampling)",
    (drv.enabled ? "Disable " : "Enable ") + drv.name);
  en.setAttribute("aria-pressed", drv.enabled ? "true" : "false");
  en.onclick = () => toggleDriverEnabled(drv);

  const dl = window.RoomDownload ? window.RoomDownload.makeButton("hm-ic-btn hm-sn-dl") : mk("hm-sn-dl", "", "Download");
  dl.title = "Download " + drv.name; dl.setAttribute("aria-label", "Download " + drv.name);
  dl.onclick = () => { if(window.RoomDownload) window.RoomDownload.open({sensorId: drv.id, driver: drv, preset: 86400, trigger: dl}); };

  /* t141u-b: ">" at the far right opens the sensor page, same standalone chevron as the Pages rows */
  const go = el("a", "hm-li-chev hm-li-edit hm-sn-open");
  go.href = sensorPage(drv.id);
  go.title = "Open " + (drv.name || drv.id);
  go.setAttribute("aria-label", "Open " + (drv.name || drv.id));
  go.textContent = "\u203a";

  act.append(en, dl, go);
  const grip = driverGrip(drv);
  if(grip) r.appendChild(grip);
  r.append(a, val, c, act);
  return r;
}

/* t150u: Home Controllers rows — same layout as Sensors / Pages rows:
   name + model | state | status pill | move up, move down, show on Home, (empty download slot), > Manage controllers.
   Data: GET /hub/controllers (devices.json controller entries, read-only, + data/controller_prefs.json). */
let CTLS = null;
const H_IC_EYE_ON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.8-6.5 10-6.5S22 12 22 12s-3.8 6.5-10 6.5S2 12 2 12z"></path><circle cx="12" cy="12" r="3"></circle></svg>';
const H_IC_EYE_OFF = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 3l18 18"></path><path d="M10.6 10.6a3 3 0 0 0 4.2 4.2"></path><path d="M9.9 5.2A10.7 10.7 0 0 1 12 5.5c6.2 0 10 6.5 10 6.5a17 17 0 0 1-3.4 4.2"></path><path d="M6.2 7.1A17.2 17.2 0 0 0 2 12s3.8 6.5 10 6.5c1.5 0 2.9-.3 4.1-.9"></path></svg>';
const CTL_STATUS = {not_wired:"not wired", planned:"planned", wired:"under dev", working:"working", unknown:"checking…"};
function setCtlMsg(txt, cls){ const m=$("#ctlMsg"); if(!m) return; m.textContent=txt||""; m.className="hm-inline-msg"+(cls?" "+cls:""); }
async function loadControllers(){
  try{
    const r=await fetch("/hub/controllers",{cache:"no-store"});
    const j=await r.json();
    if(r.ok && j && Array.isArray(j.controllers)){ CTLS=j.controllers; renderControllers(); }
  }catch(_){}
}
async function saveControllers(body, focusId, errText){
  try{
    const r=await roomFetch("/hub/controllers",{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    const j=await r.json().catch(()=>({}));
    if(!r.ok || j.ok===false) throw new Error(j.error||("HTTP "+r.status));
    if(Array.isArray(j.controllers)) CTLS=j.controllers;
    setCtlMsg("","");
    renderControllers();
    if(N() && typeof N().refreshUnifiedNav==="function") N().refreshUnifiedNav();   /* t152u: hidden controls leave the top bar */

    if(focusId && window.RoomReorder) window.RoomReorder.focusGrip($("#gridCtl"), focusId);
  }catch(e){ setCtlMsg((errText||"Could not save controls: ")+e.message,"bad"); await loadControllers(); }
}
function applyControllerOrder(ids, focusId){
  if(!CTLS || !ids) return;
  CTLS = reorderByIds(CTLS, ids);
  renderControllers();
  saveControllers({order:CTLS.map(c=>c.id)}, focusId, "Could not save control order: ");
}
function controllerGrip(c){
  const R = window.RoomReorder; if(!R) return null;
  const ids = () => CTLS.map(x=>x.id);
  return R.makeGrip(c.name || c.id,
    (e) => R.start(e, e.currentTarget.closest(".hm-li"), {container: $("#gridCtl"), itemSelector: ".hm-li[data-reorder-id]",
      onDrop: (from, to, before) => applyControllerOrder(R.moveId(ids(), from, to, before))}),
    (delta) => applyControllerOrder(R.stepId(ids(), c.id, delta), c.id));
}
function toggleControllerVisible(c){
  c.visible = c.visible===false;
  renderControllers();
  saveControllers({id:c.id, visible:c.visible}, null, "Could not save control visibility: ");
}
function ctlStateText(c){
  const d=c.detail;
  if(c.type==="ir_ac" && d){
    const s=d.last_state||{};
    const last=d.last_send_ts?[s.power==="on"?"on":"off", s.mode, s.set!=null?s.set+" °C":""].filter(Boolean).join(" · "):"nothing sent yet";
    return last+" · Automation "+(d.scheduler&&d.scheduler.running?"on":"off");
  }
  return c.source_kind==="planned"?"planned":"";
}
function controllerRow(c, idx, total){
  const st=c.status||"unknown";
  const vis=c.visible!==false;
  const r=el("div","hm-li hm-li-page hm-li-ctl st-"+st+(vis?"":" is-hidden-nav")); r.dataset.ctl=c.id; r.dataset.reorderId=c.id; r.classList.add("rl-drag");
  const href="controllers.html?id="+encodeURIComponent(c.id);
  const a=el("a","hm-li-a"); a.href=href;
  a.appendChild(el("b","hm-li-model",c.name||c.default_name||c.id));
  const sub=[c.model, c.enabled===false?"disabled":""].filter(Boolean).join(" · ");
  if(sub) a.appendChild(el("span","hm-li-sub",sub));
  r.appendChild(a);
  r.appendChild(el("span","hm-li-val",ctlStateText(c)));
  const sc=el("div","hm-li-st"); sc.appendChild(el("span","hm-badge st-"+st, CTL_STATUS[st]||st)); r.appendChild(sc);
  const act=el("div","hm-li-act");
  const mk=(cls,svg,title,aria)=>{ const b=el("button","hm-ic-btn "+cls); b.type="button"; b.title=title; b.setAttribute("aria-label",aria||title); b.innerHTML=svg; return b; };
  const sh=mk("hm-ct-show"+(vis?" is-on":""), vis?H_IC_EYE_ON:H_IC_EYE_OFF, vis?"Shown on Home (click to hide)":"Hidden on Home (click to show)", (vis?"Hide ":"Show ")+c.name+" on Home");
  sh.setAttribute("aria-pressed", vis?"true":"false"); sh.onclick=()=>toggleControllerVisible(c);
  /* empty placeholder where Download is on the Sensors / Pages rows (keeps the columns aligned) */
  const ph=el("span","hm-ic-btn hm-ic-ph"); ph.setAttribute("aria-hidden","true");
  const go=el("a","hm-li-chev hm-li-edit"); go.href=href; go.title="Manage "+c.name; go.setAttribute("aria-label","Manage "+c.name); go.textContent="\u203a";
  act.append(sh,ph,go);
  r.appendChild(act);
  const grip=controllerGrip(c); if(grip) r.insertBefore(grip, r.firstChild);   /* t207u: handle at the far left */
  return r;
}
function renderControllers(){
  const gc=$("#gridCtl"); if(!gc || !CTLS || reordering()) return;
  gc.textContent="";
  if(!CTLS.length){ gc.appendChild(el("p","hm-li-empty","No controls.")); return; }
  CTLS.forEach((c,i)=>gc.appendChild(controllerRow(c,i,CTLS.length)));
}

function renderCards(){
  const now=Math.floor(Date.now()/1000), r=reg();
  const gs=$("#gridSensors"), gc=$("#gridCtl"); if(!gs||!gc || reordering()) return;   /* t207u: don't rebuild rows mid-drag */
  gs.textContent=""; renderControllers();   /* t150u */
  let w=0,s=0,d=0;
  for(const dev of N().sorted(r)){
    const grp=N().TYPE_GROUP[dev.type];
    /* t150u: controllers are drawn by renderControllers() (same row style as Sensors / Pages) */
  }
  if(Array.isArray(DRIVERS) && DRIVERS.length){
    DRIVERS.forEach((drv, i)=>{
      gs.appendChild(driverSensorRow(drv, i, DRIVERS.length));
      if(drv.status==="working") w++;
      else if(drv.status==="simulated") s++;
      else if(drv.status==="disconnected") d++;
    });
  }
  /* t141u-b: while /hub/drivers is still loading, leave the list empty instead of flashing the
     legacy device rows (placeholder names, "checking…"); only fall back if the drivers call failed. */
  else if(DRIVERS_FAILED) {
    for(const dev of N().sorted(r)){
      const grp=N().TYPE_GROUP[dev.type];
      if(grp==="sensor") gs.appendChild(row(dev,now));
    }
    for(const sd of extraSensors()) gs.appendChild(sensorRow(sd,now));
  }
  const sum=$("#hmSum"); if(sum) sum.textContent=(STATUS||DRIVERS)?fmt("sumLine",{w,s,d}):"";
}

/* ---------- t53u: user pages (Add page wizard) ---------- */
async function saveReg(mut){
  const base=clone(reg()); mut(base);
  const r=await N().save(base);
  if(!isDirty()){ DRAFT=clone(r); } else { /* keep unsaved bar edits, but take the new/removed page */ DRAFT.devices=DRAFT.devices.filter(d=>r.devices.some(z=>z.id===d.id)); for(const d of r.devices){ const o=DRAFT.devices.find(z=>z.id===d.id); if(!o) DRAFT.devices.push(clone(d)); else if(d.type==="custom"){ o.layout=clone(d.layout); o.source=clone(d.source); } } }
  renderEditor();
  renderCards(); return r;
}
function pageMsg(t,cls){ const m=$("#pageMsg"); if(m){ m.textContent=t||""; m.className="hm-msg"+(cls?" "+cls:""); } }
function openWizard(id){
  const ex=id?reg().devices.find(d=>d.id===id&&d.type==="custom"):null;
  return window.RoomWizard.open(ex, async st=>{
    const dev=window.RoomWizard.toDevice(st, reg().devices);
    await saveReg(r=>{ const i=r.devices.findIndex(d=>d.id===dev.id); if(i>=0) r.devices[i]=dev; else r.devices.push(dev); });
    pageMsg(fmt(ex?"hmUpdated":"hmCreated",{n:dev.name}),"hm-ok");
  });
}
async function deletePage(id){
  const d=reg().devices.find(z=>z.id===id); if(!d||d.builtin) return;
  if(!confirm(fmt("hmDelAsk",{n:devLabel(d)}))) return;
  try{ await saveReg(r=>{ r.devices=r.devices.filter(z=>z.id!==id); }); pageMsg(fmt("hmDeleted",{n:devLabel(d)}),"hm-ok"); }
  catch(e){ pageMsg(fmt("hmSaveFail",{e:e.message}),"hm-bad"); }
}

/* ---------- dev settings (kept for the demo pages' localStorage copy). t93u: the Sampling rates section
   is gone from Home - each sensor's interval is set only on sensors.html (PUT /hub/drivers/<id>/prefs). ---------- */
let SETTINGS=null;
async function loadSettings(){
  try{ const r=await fetch("/hub/settings",{cache:"no-store"}); if(!r.ok) throw new Error("HTTP "+r.status); SETTINGS=await r.json();
    try{ localStorage.setItem("hubSettings_v1",JSON.stringify(SETTINGS.settings)); }catch(e){} }
  catch(e){ SETTINGS={error:e.message}; }
}
/* t66u: explanations sit behind an "i" toggle in the section header */
function setInfo(slot, parts){ const s=document.getElementById(slot); if(!s||typeof infoTip!=="function") return; s.textContent=""; const t=infoTip(parts);
  s.appendChild(t); }
/* ---------- t53u: download readings ---------- */
const BUILTIN_PAGES=[{id:"temp",values:["temp","hum","feels_like"]},{id:"light",values:["lux"]},{id:"air",values:["eco2","tvoc","aqi"]}];
function dlGroups(){
  const r=reg(), out=[];
  for(const b of BUILTIN_PAGES){ const d=r.devices.find(z=>z.id===b.id); out.push({id:b.id,name:d?devLabel(d):b.id,model:d&&d.source.model,values:b.values}); }
  for(const d of N().sorted(r)) if(d.type==="custom"){
    /* t61u: a page's derived readings get a page-scoped key ("=<page>.<name>") so two pages can both have "=diff" */
    const L=d.layout||{}, der=(L.derived||[]).map(x=>Object.assign({}, x, {key:"="+d.id+"."+x.key.slice(1)}));
    const vals=(L.values||[]).map(v=>v[0]==="="?"="+d.id+"."+v.slice(1):v);
    out.push({id:d.id,name:devLabel(d),model:tr("hmUserPage"),values:vals,derived:der});
  }
  /* t59u: user simulated sensor definitions can be downloaded too */
  const S=window.RoomSensors;
  if(S) for(const sd of S.defs()) if(!Object.values(S.BUILTIN_SRC).includes(sd.id) && sd.kind==="sensor" && (sd.mode==="simulated"||sd.mode==="real"))
    out.push({id:"def:"+sd.id,name:sd.name,model:sd.model,values:(sd.values||[]).map(v=>sd.id+"."+v.key)});
  return out;
}
function localInput(t){ const d=new Date(t*1000), p=n=>String(n).padStart(2,"0"); return d.getFullYear()+"-"+p(d.getMonth()+1)+"-"+p(d.getDate())+"T"+p(d.getHours())+":"+p(d.getMinutes()); }
function openDownload(){
  const RS=window.RoomSeries;
  const root=el("div","hm-modal open"); root.id="dlModal"; root.setAttribute("role","dialog"); root.setAttribute("aria-modal","true");
  const scrim=el("div","hm-scrim"), box=el("div","hm-box dl-box"); root.appendChild(scrim); root.appendChild(box); document.body.appendChild(root);
  const close=()=>{ root.remove(); document.removeEventListener("keydown",key); };
  const key=e=>{ if(e.key==="Escape") close(); }; document.addEventListener("keydown",key); scrim.onclick=close;
  const head=el("div","hm-mhead"); head.appendChild(el("h3",null,tr("dlTitle"))); const x=el("button","hm-x","×"); x.type="button"; x.onclick=close; head.appendChild(x); box.appendChild(head);
  // range
  const now=Math.floor(Date.now()/1000);
  let from=now-86400, to=now, preset="1d";
  const first=STATUS&&STATUS.system&&STATUS.system.db&&STATUS.system.db.first_ts;
  const rg=el("fieldset","dl-sec"); rg.appendChild(el("legend",null,tr("dlRange")));
  const pres=el("div","dl-presets");
  const P=[["1h",3600],["6h",21600],["1d",86400],["7d",604800],["30d",2592000],["all",null]];
  const fi=el("input"); fi.type="datetime-local"; fi.id="dlFrom"; fi.lang="en"; fi.setAttribute("step","60");
  const ti=el("input"); ti.type="datetime-local"; ti.id="dlTo"; ti.lang="en"; ti.setAttribute("step","60");
  const fe=el("span","dl-echo"); fe.id="dlFromEcho"; const te=el("span","dl-echo"); te.id="dlToEcho";
  const setInputs=()=>{ fi.value=localInput(from); ti.value=localInput(to); fe.textContent=dateStr(from); te.textContent=dateStr(to); };
  P.forEach(([k,sec])=>{ const b=el("button","sm",k==="all"?tr("dlAllRange"):tr("dlP"+k)); b.type="button"; b.dataset.p=k;
    b.onclick=()=>{ preset=k; to=Math.floor(Date.now()/1000); from=sec?to-sec:(first||to-30*86400); setInputs(); mark(); preview(); }; pres.appendChild(b); });
  const mark=()=>pres.querySelectorAll("button").forEach(b=>b.classList.toggle("on",b.dataset.p===preset));
  rg.appendChild(pres);
  const cu=el("div","dl-custom");
  const lf=el("label",null); lf.appendChild(el("span",null,tr("dlFrom"))); lf.appendChild(fi); lf.appendChild(fe);
  const lt=el("label",null); lt.appendChild(el("span",null,tr("dlTo"))); lt.appendChild(ti); lt.appendChild(te);
  cu.appendChild(lf); cu.appendChild(lt); rg.appendChild(cu);
  const onCustom=()=>{ const a=Date.parse(fi.value)/1000, b=Date.parse(ti.value)/1000; if(isFinite(a)) from=Math.floor(a); if(isFinite(b)) to=Math.floor(b); preset="custom"; mark(); preview(); };
  fi.onchange=onCustom; ti.onchange=onCustom;
  box.appendChild(rg);
  // what
  const wh=el("fieldset","dl-sec"); wh.appendChild(el("legend",null,tr("dlWhat")));
  const groups=dlGroups(); const checks=[];
  for(const g of groups){
    const gd=el("div","dl-grp"); gd.dataset.page=g.id;
    const gh=el("label","dl-gh"); const gcb=el("input"); gcb.type="checkbox"; gcb.className="dl-gcb"; gh.appendChild(gcb);
    gh.appendChild(el("b",null,g.name)); if(g.model) gh.appendChild(el("span","dl-model",g.model)); gd.appendChild(gh);
    const vs=el("div","dl-vals"); const mine=[];
    for(const v of g.values){
      const l=el("label","wz-check"); const cb=el("input"); cb.type="checkbox"; cb.dataset.page=g.id; cb.dataset.value=v;
      cb.checked=(g.id==="temp"&&(v==="temp"||v==="hum"));
      const dv=(g.derived||[]).find(x=>x.key===v);
      if(dv){
        const p=window.RoomDerive&&RoomDerive.parse(dv.expr), refs=p&&p.ok?p.refs:[];
        l.appendChild(cb); l.appendChild(el("span",null,(dv.label||v)+(dv.unit?" ("+dv.unit+")":"")+" = "+dv.expr));
        l.appendChild(el("span","wz-tag","derived"));
        if(!refs.length||refs.some(k=>!RS.isReal(k))) l.appendChild(el("span","wz-tag sim",tr("dlSimTag")));
      }else{
      l.appendChild(cb); l.appendChild(el("span",null,N().valueLabel(v,lang())+((N().VALUES[v]||{}).unit?" ("+N().VALUES[v].unit+")":"")));
      if(!RS.isReal(v)) l.appendChild(el("span","wz-tag sim",tr("dlSimTag")));
      }
      vs.appendChild(l); checks.push(cb); mine.push(cb);
      cb.onchange=()=>{ syncG(); preview(); };
    }
    const syncG=()=>{ const n=mine.filter(c=>c.checked).length; gcb.checked=n===mine.length&&n>0; gcb.indeterminate=n>0&&n<mine.length; };
    gcb.onchange=()=>{ mine.forEach(c=>{ c.checked=gcb.checked; }); syncG(); preview(); };
    syncG(); gd.appendChild(vs); wh.appendChild(gd);
  }
  box.appendChild(wh);
  // format
  const fm=el("fieldset","dl-sec dl-fmt"); fm.appendChild(el("legend",null,tr("dlFormat")));
  for(const f of ["csv","json"]){ const l=el("label","wz-check"); const r=el("input"); r.type="radio"; r.name="dlFmt"; r.value=f; r.checked=f==="csv"; l.appendChild(r); l.appendChild(el("span",null,f.toUpperCase())); fm.appendChild(l); }
  box.appendChild(fm);
  const pv=el("p","dl-preview"); pv.id="dlPreview"; pv.setAttribute("role","status"); box.appendChild(pv);
  const foot=el("div","hm-mfoot"); const cb=el("button","sm",tr("wzCancel")); cb.type="button"; cb.onclick=close;
  const go=el("button","sm primary",tr("dlGo")); go.type="button"; go.id="dlGo"; foot.appendChild(cb); foot.appendChild(go); box.appendChild(foot);
  const selected=()=>checks.filter(c=>c.checked).map(c=>({page:c.dataset.page,value:c.dataset.value}));
  const allDer=[].concat(...groups.map(g=>g.derived||[]));
  /* derived readings count by the sensor readings they use (row estimate) */
  const baseKeys=keys=>[...new Set([].concat(...keys.map(k=>{ const d=allDer.find(x=>x.key===k); if(!d) return [k]; const p=window.RoomDerive&&RoomDerive.parse(d.expr); return p&&p.ok?p.refs:[]; })))];
  let pvTimer=0, pvSeq=0, realCache={key:"",n:0};
  async function preview(){
    clearTimeout(pvTimer);
    pvTimer=setTimeout(async()=>{
      const seq=++pvSeq, keys=RS.dedupe(selected());
      if(!keys.length){ pv.textContent=tr("dlRowsNone"); go.disabled=true; return; }
      if(!(from<to)){ pv.textContent=tr("dlBadRange"); go.disabled=true; return; }
      go.disabled=false;
      let n;
      if(baseKeys(keys).some(RS.isReal)){
        const k=from+"-"+to;
        if(realCache.key!==k){ pv.textContent=tr("dlRowsCount");
          try{ const rows=await RS.fetchReal(from,to,{raw:true}); realCache={key:k,n:rows.length,rows}; }catch(e){ pv.textContent=fmt("dlFail",{e:e.message}); return; } }
        n=realCache.n;
      }else n=RS.estimateSimRows(baseKeys(keys),from,to);
      if(seq!==pvSeq) return;
      pv.textContent=fmt("dlRows",{n:n.toLocaleString(),c:keys.length+2});
      if(n>RS.MAX_ROWS){ pv.textContent=fmt("dlTooMany",{n:n.toLocaleString()}); go.disabled=true; }
    },250);
  }
  go.onclick=async()=>{
    const sel=selected(), keys=RS.dedupe(sel); if(!keys.length||!(from<to)) return;
    const fmtSel=(box.querySelector('input[name="dlFmt"]:checked')||{}).value||"csv";
    go.disabled=true; pv.textContent=tr("dlBusy");
    try{
      const k=from+"-"+to;
      const res=await RS.build(keys,from,to,{raw:true, derived:allDer, fetchReal: realCache.key===k&&realCache.rows?async()=>realCache.rows:undefined});
      if(res.rows.length>RS.MAX_ROWS) throw new Error(fmt("dlTooMany",{n:res.rows.length}));
      const pages=[...new Set(sel.map(s=>s.page))].map(id=>{ const g=groups.find(z=>z.id===id); return g?g.name:id; });
      const meta={from,to,pages};
      const text=fmtSel==="json"?RS.toJSON(res,meta):RS.toCSV(res,meta);
      const d=new Date(), p=n=>String(n).padStart(2,"0");
      const fname="room-iot-"+d.getFullYear()+p(d.getMonth()+1)+p(d.getDate())+"-"+p(d.getHours())+p(d.getMinutes())+"."+fmtSel;
      const blob=new Blob([text],{type:fmtSel==="json"?"application/json":"text/csv"});
      const a=el("a"); a.href=URL.createObjectURL(blob); a.download=fname; document.body.appendChild(a); a.click(); setTimeout(()=>{ URL.revokeObjectURL(a.href); a.remove(); },1000);
      pv.textContent=fmt("dlDone",{f:fname,n:res.rows.length.toLocaleString()});
    }catch(e){ pv.textContent=fmt("dlFail",{e:e.message}); }
    go.disabled=false;
  };
  setInputs(); mark(); preview();
  return root;
}

/* ---------- system ---------- */
function sysCard(title, rows){
  const c=el("article","hm-card hm-syscard"); c.appendChild(el("h3",null,title));
  const dl=el("dl","hm-kv");
  for(const [k,v,href] of rows){ dl.appendChild(el("dt",null,k)); const dd=el("dd"); 
    if(Array.isArray(v)) v.forEach((x,i)=>{ if(i) dd.appendChild(document.createElement("br")); if(x&&x.href){ const a=el("a",null,x.text); a.href=x.href; dd.appendChild(a); } else dd.appendChild(document.createTextNode(x)); });
    else if(href){ const a=el("a",null,v); a.href=href; dd.appendChild(a); } else dd.textContent=v;
    dl.appendChild(dd); }
  c.appendChild(dl); return c;
}
function renderSys(){
  const g=$("#gridSys"); if(!g) return; g.textContent="";
  if(!STATUS){ if(STATUS_ERR) g.appendChild(el("p","hm-err",fmt("loadFail",{e:STATUS_ERR}))); return; }
  const s=STATUS.system, now=STATUS.now;
  const ts=s.tailscale||{};
  const host=ts.dns||s.hostname;
  const net=[[tr("kHost"),s.hostname]];
  net.push([tr("kLan"),(s.lan||[]).length?s.lan.map(x=>x.iface+"  "+x.ip):["–"]]);
  if(s.wifi) net.push([tr("kWifi"),Math.round(s.wifi.dbm)+" dBm"]);
  net.push([tr("kTs"), ts.available?[(ts.ip4||"–")+(ts.ip6?"":""), ts.ip6||"", (ts.online?tr("tsOnline"):tr("tsOffline"))+(ts.state&&ts.state!=="Running"?" · "+ts.state:"")].filter(Boolean):[tr("tsNone")]]);
  if(ts.dns) net.push([tr("kDns"),ts.dns]);
  net.push([tr("kUrls"),[{text:"http://"+host+":8080",href:"http://"+host+":8080/"}]]);
  const m=s.mem||{}, dk=s.disk||{};
  const hostRows=[[tr("kUptime"),s.uptime_s!=null?dur(s.uptime_s):"–"],
    [tr("kLoad"),s.load?s.load.map(x=>x.toFixed(2)).join(" / ")+(s.cpus?"  ("+s.cpus+" CPU)":""):"–"]];
  if(s.cpu_temp_c!=null) hostRows.push([tr("kTemp"),s.cpu_temp_c.toFixed(1)+" °C"]);
  hostRows.push([tr("kMem"),m.total?fmt("used",{u:bytes(m.total-m.available),t:bytes(m.total)}):"–"]);
  hostRows.push([tr("kDisk"),dk.total?fmt("used",{u:bytes(dk.used),t:bytes(dk.total)}):"–"]);
  const db=s.db||{};
  const dataRows=[[tr("kDb"),bytes(db.readings_bytes)],[tr("kRows"),db.rows!=null?Number(db.rows).toLocaleString():"–"]];
  if(db.first_ts) dataRows.push([tr("kSince"),dateStr(db.first_ts)]);
  dataRows.push([tr("kCtl"),bytes(db.ctl_bytes)]);
  const svcRows=[];
  for(const v of s.services||[]){
    if(!v.known){ svcRows.push([tr("kDht"),"–"]); continue; }
    svcRows.push([tr("kDht"),[ (v.active||"?")+(v.sub?" ("+v.sub+")":""), v.since?fmt("since",{d:dateStr(v.since)})+" · "+dur(now-v.since):"", [v.pid?fmt("pid",{p:v.pid}):"", fmt("restarts",{n:v.restarts||0})].filter(Boolean).join(" · ")].filter(Boolean)]);
  }
  const dv=s.devserver||{}, sc=dv.scheduler||{};
  svcRows.push([tr("kDev8081"),[tr("running")+" · "+fmt("pid",{p:dv.pid}), dv.since?fmt("since",{d:dateStr(dv.since)}):"", fmt("ticks",{s:sc.running?fmt("acSchedOn",{s:sc.interval_s||60}):tr("acSchedOff")})].filter(Boolean)]);
  g.appendChild(sysCard(tr("sysNet"),net));
  g.appendChild(sysCard(tr("sysHost"),hostRows));
  g.appendChild(sysCard(tr("sysData"),dataRows));
  g.appendChild(sysCard(tr("sysSvc"),svcRows));
}

/* ---------- nav editor ---------- */
const SHORT={temp_hum:"temp",light:"light",air:"air",ir_ac:"ac",rf433:"rf"};
function newId(type, r){ const b=SHORT[type]||"dev"; let n=2; while(r.devices.some(d=>d.id===b+n)) n++; return b+n; }
function addDevice(type,name){
  const r=DRAFT, id=newId(type,r), tpl=N().TYPE_TEMPLATE[type];
  const kind= type==="ir_ac"?"not_wired" : type==="rf433"?"planned" : "simulated";
  const order=Math.max(0,...r.devices.map(d=>d.nav.order||0))+1;
  r.devices.push({id,type,name:(name||"").trim().slice(0,40),icon:N().TYPE_ICON[type],page:tpl?tpl+"?dev="+id:null,nav:{visible:!!tpl,order},builtin:false,source:{kind,model:""}});
  return id;
}
function ordered(){ return N().sorted(DRAFT); }
function renumber(list){ list.forEach((d,i)=>{ d.nav.order=i+1; }); }
function move(id,delta){
  const list=ordered(), i=list.findIndex(d=>d.id===id), j=i+delta;
  if(i<0||j<0||j>=list.length) return;
  [list[i],list[j]]=[list[j],list[i]]; renumber(list); renderEditor(); focusRow(id,delta<0?".hm-up":".hm-down");
}
function focusRow(id,sel){ const b=document.querySelector('#navList li[data-id="'+id+'"] '+sel); if(b&&!b.disabled) b.focus(); }
function setMsg(t,cls){ const m=$("#navMsg"); if(m){ m.textContent=t||""; m.className="hm-msg"+(cls?" "+cls:""); } }
function renderEditor(){
  const ol=$("#navList"); if(!ol||!DRAFT) return;
  ol.textContent="";
  const home=el("li","hm-row hm-home"); home.appendChild(el("span","hm-handle hm-dis","⋮⋮"));
  const hn=el("div","hm-rname"); hn.appendChild(el("b",null,N().label({type:"home"},lang()))); hn.appendChild(el("small",null,tr("hmFixed"))); home.appendChild(hn);
  ol.appendChild(home);
  const list=ordered();
  list.forEach((d,i)=>{
    const li=el("li","hm-row"); li.dataset.id=d.id;
    const h=el("span","hm-handle","⋮⋮"); h.title=tr("hmDrag"); h.setAttribute("aria-hidden","true"); li.appendChild(h);
    const nm=el("div","hm-rname");
    const inp=el("input","hm-name"); inp.type="text"; inp.maxLength=40; inp.value=d.name||""; inp.placeholder=N().label({type:d.type},lang());
    inp.setAttribute("aria-label",N().label(d,lang()));
    inp.oninput=()=>{ d.name=inp.value; dirtyMsg(); };
    nm.appendChild(inp);
    nm.appendChild(el("small",null,(d.type==="custom"?tr("hmUserPage"):modelOf(d)+" · "+tr("src_"+d.source.kind))+(d.page?"":" · "+tr("hmNoPage"))));
    li.appendChild(nm);
    const lab=el("label","hm-show"); const cb=el("input"); cb.type="checkbox"; cb.checked=!!d.nav.visible; cb.disabled=!d.page;
    cb.onchange=()=>{ d.nav.visible=cb.checked; dirtyMsg(); }; lab.appendChild(cb); lab.appendChild(el("span",null,tr("hmShow"))); li.appendChild(lab);
    const up=el("button","sm hm-up","↑"); up.type="button"; up.title=tr("hmUp"); up.setAttribute("aria-label",tr("hmUp")); up.disabled=i===0; up.onclick=()=>move(d.id,-1);
    const dn=el("button","sm hm-down","↓"); dn.type="button"; dn.title=tr("hmDown"); dn.setAttribute("aria-label",tr("hmDown")); dn.disabled=i===list.length-1; dn.onclick=()=>move(d.id,1);
    li.appendChild(up); li.appendChild(dn);
    if(!d.builtin){ const x=el("button","sm hm-rm","×"); x.type="button"; x.title=tr("hmRemove"); x.setAttribute("aria-label",tr("hmRemove"));
      x.onclick=()=>{ DRAFT.devices=DRAFT.devices.filter(z=>z.id!==d.id); renumber(ordered()); renderEditor(); dirtyMsg(); }; li.appendChild(x); }
    else li.appendChild(el("span","hm-rm-sp"));
    h.addEventListener("pointerdown",e=>startDrag(e,li,d.id));
    ol.appendChild(li);
  });
  dirtyMsg(true);
}
function dirtyMsg(keep){ const d=isDirty(); const b=$("#navSave"); if(b) b.disabled=!d; const r=$("#navRevert"); if(r) r.disabled=!d;
  if(!keep||d) { const m=$("#navMsg"); if(d && m && !/hm-ok|hm-bad|hm-info/.test(m.className)) setMsg(tr("hmDirty"),"hm-warn"); if(!d && m && /hm-warn/.test(m.className)) setMsg(""); } }
/* pointer drag (mouse + touch): move the row live; order is written on drop */
function startDrag(e,li,id){
  e.preventDefault();
  const ol=$("#navList"); li.classList.add("hm-dragging"); try{ li.setPointerCapture(e.pointerId); }catch(_){}
  const mv=ev=>{
    const rows=[...ol.querySelectorAll("li.hm-row:not(.hm-home)")];
    const y=ev.clientY; let tgt=null;
    for(const r of rows){ if(r===li) continue; const b=r.getBoundingClientRect(); if(y<b.top+b.height/2){ tgt=r; break; } }
    if(tgt) ol.insertBefore(li,tgt); else ol.appendChild(li);
  };
  const up=()=>{
    li.classList.remove("hm-dragging"); li.removeEventListener("pointermove",mv); li.removeEventListener("pointerup",up); li.removeEventListener("pointercancel",up);
    const ids=[...ol.querySelectorAll("li.hm-row:not(.hm-home)")].map(r=>r.dataset.id);
    ids.forEach((x,i)=>{ const d=DRAFT.devices.find(z=>z.id===x); if(d) d.nav.order=i+1; });
    renderEditor(); dirtyMsg();
  };
  li.addEventListener("pointermove",mv); li.addEventListener("pointerup",up); li.addEventListener("pointercancel",up);
}
/* t129u: Home's own buttons (Manage sensors / Manage pages) - wired on Home and on Settings */
function mountHomeButtons(){
  const add=$("#addPageBtn"), sdb=$("#sensDefsBtn"), asb=$("#addSensorBtn");
  const fill=()=>{ if(add) add.textContent=tr("hmAddPage");   /* t118u: "Manage pages" */
    if(sdb) sdb.textContent=tr("hmSensDefs"); if(asb) asb.textContent="+ "+tr("hmAddSensor"); };
  fill();
  if(sdb) sdb.onclick=()=>{ location.href="sensors.html"; };
  if(asb) asb.onclick=()=>{ location.href="sensors.html#guide"; };
  if(add) add.onclick=()=>{ location.href="page-editor.html"; };   /* t118u: Manage pages */
  return fill;
}
function mountEditor(){
  const dl=$("#dlOpen");
  const fillHome=mountHomeButtons();
  const fill=()=>{ fillHome(); if(dl) dl.textContent=tr("hmDlOpen"); };
  fill();
  if(dl) dl.onclick=()=>openDownload();
  $("#navSave").onclick=async()=>{
    const b=$("#navSave"); b.disabled=true;
    try{ const r=await N().save(DRAFT); DRAFT=clone(r); renderEditor(); renderCards(); setMsg(tr("hmSaved"),"hm-ok"); refresh(true); }
    catch(e){ setMsg(fmt("hmSaveFail",{e:e.message}),"hm-bad"); b.disabled=false; }
  };
  $("#navRevert").onclick=()=>{ DRAFT=clone(reg()); renderEditor(); setMsg(""); };
  $("#navDefaults").onclick=async()=>{
    try{ const j=await (await fetch("/hub/devices?defaults=1",{cache:"no-store"})).json();
      const def=j.registry; // keep user-added devices (hidden), restore built-ins
      const extra=DRAFT.devices.filter(d=>!d.builtin).map(d=>Object.assign(clone(d),{nav:{visible:false,order:1000+d.nav.order}}));
      for(const d of def.devices){ const old=DRAFT.devices.find(z=>z.id===d.id); if(old&&old.name) d.name=old.name; }
      DRAFT={version:1,devices:def.devices.concat(extra)}; renumber(ordered()); renderEditor(); setMsg(tr("hmDefaultsDone"),"hm-info"); $("#navSave").disabled=false;
    }catch(e){ setMsg(fmt("hmSaveFail",{e:e.message}),"hm-bad"); }
  };
  return fill;
}

/* ---------- data ---------- */
async function refresh(force){
  loadDriversHome().then(()=>renderCards());
  loadControllers();
  try{
    const r=await fetch("/hub/status",{cache:"no-store"});
    if(!r.ok) throw new Error("HTTP "+r.status);
    STATUS=await r.json(); STATUS_ERR=null;
    const dot=$("#dot"); if(dot){ dot.style.color=css("--good"); dot.title="ok"; }
    const real=Object.values(STATUS.devices||{}).find(x=>x.reading);
    if(real && window.RoomShared) RoomShared.setSampleTs(real.reading.ts);
  }catch(e){ STATUS_ERR=e.message; const dot=$("#dot"); if(dot) dot.style.color=css("--bad"); }
  if(window.RoomSensors){ const v=await RoomSensors.valuesNow(); if(v) DEF_VALS=v; }
  renderCards(); renderSys();
}
function boot(){
  DRAFT=clone(reg());
  /* t129u: the Top bar editor and Download readings live on settings.html now */
  const SETTINGS_PAGE=document.body.dataset.page==="settings";
  const fill=SETTINGS_PAGE?mountEditor():mountHomeButtons();
  if(SETTINGS_PAGE) renderEditor();
  renderCards(); renderSys();
  if(SETTINGS_PAGE){ setInfo("ixDl", [tr("hmDlHint")]); setInfo("ixNav", [tr("hmNavHint")]); }
  N().onChange(()=>{ if(!isDirty()) DRAFT=clone(reg()); if(SETTINGS_PAGE) renderEditor(); renderCards(); });
  window._onLang=()=>{ fill(); if(SETTINGS_PAGE) renderEditor(); renderCards(); renderSys(); };
  window._onTheme=()=>renderCards();
  addEventListener("resize",()=>{ clearTimeout(boot._r); boot._r=setTimeout(renderCards,200); });
  if(window.RoomSensors){ RoomSensors.onChange(()=>{ renderCards(); }); RoomSensors.load(); }
  refresh(true); loadSettings();
  if(window.RoomIoTLive){ RoomIoTLive.subscribe(()=>refresh(),{debounceMs:600,fallbackMs:30000}); } else { setInterval(()=>{ if(typeof document==="undefined"||!document.hidden) refresh(); },15000); }
  try{ const e=new URLSearchParams(location.search).get("edit"); if(e){ const go=()=>{ if(reg().devices.some(d=>d.id===e)) openWizard(e); }; setTimeout(go,300); } }catch(_){}
}
if(typeof document!=="undefined") document.addEventListener("DOMContentLoaded",boot);
const api={sensorIdOf, sensorPage, demoNow, defNow, _setDefVals:v=>{ DEF_VALS=v; }, dur, bytes, dateStr, localInput, sameLabel, rowSubtext, kindFallback, newId, addDevice:(t,n)=>addDevice(t,n), _draft:()=>DRAFT, openWizard, openDownload, dlGroups};
if(typeof window!=="undefined") window.RoomHome=api;
if(typeof module!=="undefined") module.exports=api;
})();
