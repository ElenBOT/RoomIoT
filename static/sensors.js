/* t92u: Sensors page (sensors.html) — manifest-driven, no code editing.
   Data: GET /hub/drivers (drivers/<id>/manifest.json + data/sensor_prefs.json + live pool doc + sensord runtime).
   Basic view (default): display name, sampling interval, enabled, live readings, and the sensor's
   def derive(raw) -> dict (t93u; numbers or strings): Test runs it on the live raw sample
   (POST /hub/drivers/<id>/preview), Save stores it (PUT …/prefs derived_py), Reset uses the manifest default.
   Advanced view: editable hardware connections, reference wiring, raw reading specs, sensord runtime and the shared RAM pool file.
   All server text is put in the page with textContent. */
(function(G){
"use strict";
const T={en:{sdTitle:"Manage sensors"}};
const I=G.I18N; if(I){ for(const l of Object.keys(T)) Object.assign(I[l]||(I[l]={}), T[l]); }
const STATUS={working:"Working", starting:"Starting", waiting:"Waiting", disconnected:"Disconnected", disabled:"Disabled"};
const doc=()=>G.document;
const $=s=>doc().querySelector(s);
const _D=G.RoomIoTDom||{};
const el=_D.el||((tag,cls,txt)=>{ const e=doc().createElement(tag); if(cls) e.className=cls; if(txt!=null) e.textContent=String(txt); return e; });
const ago=_D.ago||((s)=>{ if(s==null||!isFinite(s)) return "–"; s=Math.max(0,Math.round(s)); if(s<60) return s+"s ago"; if(s<3600) return Math.floor(s/60)+"m "+(s%60)+"s ago"; return Math.floor(s/3600)+"h "+Math.floor(s%3600/60)+"m ago"; });
const fmtVal=_D.fmtVal||((v,digits)=>{ if(typeof v==="string") return v; if(v==null||typeof v!=="number"||!isFinite(v)) return "–"; return digits!=null?v.toFixed(digits):String(v); });
function statusOf(d){ return d&&STATUS[d.status]?d.status:"disconnected"; }
/* one-line live summary for the list, e.g. "30.5 °C · 59.6 %RH" */
function summary(d){
  const parts=[];
  for(const r of (d.readings||[]).slice(0,3)){ const c=(d.computed||{})[r.key]; const v=c?c.value:(d.live&&d.live.values?d.live.values[r.key]:null);
    if(r.key==="validity") continue; parts.push(fmtVal(v,r.digits)+(r.unit?" "+r.unit:"")); }
  return parts.join(" · ");
}
/* rows of the live table: raw readings then derived readings */
function liveRows(d, now){
  const rows=[], ts0=d.live&&d.live.ts;
  for(const r of d.readings||[]){ const c=(d.computed||{})[r.key]; const v=c?c.value:(d.live&&d.live.values?d.live.values[r.key]:null); const ts=c&&c.ts||ts0;
    rows.push({key:r.key, label:r.label||r.key, unit:r.unit||"", digits:r.digits, kind:"raw", value:v, age:ts?now-ts:null}); }
  const items=itemsOf(d);
  items.forEach((x,i)=>{ const c=(d.computed||{})[x.key]; const ts=c&&c.ts;
    rows.push({key:x.key, label:x.label||x.key, unit:x.unit||"", digits:x.digits, kind:"derived", idx:i, value:c?c.value:null, age:ts?now-ts:null}); });
  if(EDIT&&EDIT.id===d.id) EDIT.rows.forEach((x,i)=>rows.push({key:x.key, label:x.label||"", unit:x.unit||"", kind:"editing", idx:i, value:null, age:null}));
  return rows;
}
/* Python-ish repr of the dict derive() returned, e.g. {"feels_like": 34.82, "air_quality": "Good"} */
function showDict(o){ if(o==null) return "None"; const e=Object.entries(o); if(!e.length) return "{}";
  return "{"+e.map(([k,v])=>JSON.stringify(k)+": "+(v==null?"None":typeof v==="string"?JSON.stringify(v):String(v))).join(", ")+"}"; }

let DATA=null, SEL=null, VIEW="basic", DRAFT=null, DIRTY=false, TIMER=null;
let EDIT=null;            /* t116u: unsaved "+ Derived" rows of the selected sensor {id, rows:[{key,label,unit,code}]} */
const RID_RE=/^[A-Za-z_][A-Za-z0-9_]*$/;
const NEW_CODE="def derive(raw):\n    return None\n";
function newCodeFor(d){ const k=d&&d.readings&&d.readings[0]?d.readings[0].key:null; return k?'def derive(raw):\n    return raw["'+k+'"]\n':NEW_CODE; }
function itemsOf(d){
  if(d&&DRAFT&&DRAFT.id===d.id&&Array.isArray(DRAFT.items)) return DRAFT.items;
  return itemsOfSaved(d);
}
function itemsOfSaved(d){
  if(d&&Array.isArray(d.derived_items)) return d.derived_items.map(x=>Object.assign({}, x, {digits:(d.derived||[]).find(y=>y.key===x.key)?.digits}));
  return (d&&d.derived||[]).map(x=>Object.assign({}, x, {code:d.derived_py||""}));
}
function cur(){ return DATA&&DATA.drivers.find(d=>d.id===SEL)||null; }
const api=(url,method,body)=>_D.apiJson?_D.apiJson(url,method,body):fetch(url,{method:method||"GET",cache:"no-store"}).then(r=>r.json());
async function load(force){
  const j=await api("/hub/drivers");
  if(!j||!j.ok){ const w=$("#sdWarn"); w.hidden=false; w.textContent="Could not load sensors: "+((j&&j.error)||"no answer"); return; }
  DATA=j;
  if(!SEL||!cur()){ let q=null; try{ q=new URLSearchParams(location.search).get("id"); }catch(e){} SEL=(q&&j.drivers.some(d=>d.id===q))?q:(j.drivers[0]&&j.drivers[0].id); }
  const w=$("#sdWarn"); w.hidden=!(j.warnings&&j.warnings.length); w.textContent=(j.warnings||[]).join(" · ");
  $("#sdSum").textContent=j.drivers.length+" sensors · sensord "+(j.sensord&&j.sensord.running?"running (pid "+j.sensord.pid+")":"not running");
  renderList();
  if($("#alModal") && !$("#alModal").hidden) syncThresholdField();
  if(force||!$("#sdPanel")||$("#sdPanel").dataset.id!==SEL){ if(force){ const d=cur(); if(d) resetDraft(d); } renderPanel(); } else refreshLive();
  doc().body.dataset.sdReady="1";
  if($("#sdAlerts")) loadAlerts();
}
/* t207u: sidebar order via the 6-dot drag handle, persisted with PUT /hub/drivers/order (same as Home) */
async function saveSidebarOrder(ids, focusId){
  if(!DATA || !Array.isArray(DATA.drivers) || !ids) return;
  const m=new Map(DATA.drivers.map(d=>[d.id,d]));
  DATA.drivers=ids.map(id=>m.get(id)).filter(Boolean);
  renderList();
  try{
    const r=await writeFetch("/hub/drivers/order",{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({order:DATA.drivers.map(d=>d.id)})});
    const j=await r.json().catch(()=>({}));
    if(!r.ok || j.ok===false) throw new Error(j.error||("HTTP "+r.status));
    if(Array.isArray(j.drivers)) DATA.drivers=j.drivers;
  }catch(e){
    const w=$("#sdWarn"); if(w){ w.hidden=false; w.textContent="Could not save sensor order: "+e.message; }
    await load();
  }
  renderList();
  if(focusId && G.RoomReorder) G.RoomReorder.focusGrip($("#sdList"), focusId);
}
function renderList(){
  const box=$("#sdList");
  const R=G.RoomReorder;
  if(R && R.isDragging()) return;   /* don't rebuild rows mid-drag */
  box.textContent="";
  for(const d of DATA.drivers){
    const st=statusOf(d);
    const b=el("button","hm-li sd-li st-"+st+(d.id===SEL?" on":"")); b.type="button"; b.dataset.id=d.id; b.setAttribute("role","listitem");
    if(failureReason(d)) b.title=failureReason(d);
    const a=el("div","hm-li-a"); a.appendChild(el("b","hm-li-model",d.model)); a.appendChild(el("span","hm-li-sub",d.name));
    a.appendChild(el("span","sd-li-sum",summary(d))); b.appendChild(a);
    b.appendChild(el("span","hm-badge st-"+st,STATUS[st]));
    b.onclick=async()=>{ if(d.id===SEL) return; if(!(await confirmLeave())) return;
      SEL=d.id; DRAFT=null; EDIT=null; DIRTY=false; HW_SERVER_ERROR=null;
      try{ history.replaceState(null,"","sensors.html?id="+encodeURIComponent(d.id)); }catch(e){} renderList(); renderPanel(); };
    if(R){
      const row=el("div","rl-row sd-li-row rl-drag st-"+st+(d.id===SEL?" on":"")); row.dataset.reorderId=d.id; row.setAttribute("role","listitem");
      b.removeAttribute("role");
      const ids=()=>DATA.drivers.map(x=>x.id);
      row.appendChild(R.makeGrip(d.name||d.model||d.id,
        (e)=>R.start(e,row,{container:box,itemSelector:".rl-row[data-reorder-id]",onDrop:(from,to,before)=>saveSidebarOrder(R.moveId(ids(),from,to,before))}),
        (delta)=>saveSidebarOrder(R.stepId(ids(),d.id,delta),d.id)));
      row.appendChild(b);
      box.appendChild(row);
    } else box.appendChild(b);
  }
}
function sec(title, id){ const s=el("section","sd-sec"); if(id) s.id=id; s.appendChild(el("h3","sd-h3",title)); return s; }
function kvTable(rows){ const t=el("table","sd-kv"); for(const [k,v] of rows){ if(v==null||v==="") continue; const tr=el("tr"); tr.appendChild(el("th",null,k)); const td=el("td"); if(v instanceof G.Node) td.appendChild(v); else td.textContent=String(v); tr.appendChild(td); t.appendChild(tr); } return t; }
function table(head, rows, cls){ const t=el("table","sd-tbl"+(cls?" "+cls:"")); const h=el("tr"); head.forEach(x=>h.appendChild(el("th",null,x))); const th=el("thead"); th.appendChild(h); t.appendChild(th);
  const tb=el("tbody"); for(const r of rows){ const tr=el("tr"); r.forEach(x=>{ const td=el("td"); if(x instanceof G.Node) td.appendChild(x); else td.textContent=x==null?"–":String(x); tr.appendChild(td); }); tb.appendChild(tr); } t.appendChild(tb); return t; }
function field(label, input, help){ const f=el("label","sd-f"); f.appendChild(el("span","sd-fl",label)); f.appendChild(input); if(help) f.appendChild(el("span","sd-help",help)); return f; }
function msgEl(id){ const m=el("span","hm-msg"); m.id=id; m.setAttribute("role","status"); return m; }
function setMsg(id, text, kind){ const m=$("#"+id); if(m){ m.textContent=text||""; m.className="hm-msg"+(kind?" hm-"+kind:""); } }

/* ---------------- hardware connection settings (fields come from hardware_schema) ---------------- */
const PROTO_LABELS={i2c:"I2C", spi:"SPI", uart:"UART", gpio:"GPIO / 1-Wire", mqtt:"MQTT", virtual:"Virtual"};
const WIRED_PROTO=["i2c","spi","uart","gpio"];
function savedTransport(d){ return (d&&d.hardware&&d.hardware.transport)||"i2c"; }
function draftTransport(d){ return (DRAFT&&d&&DRAFT.id===d.id&&DRAFT.transport)||savedTransport(d); }
function protoInfo(d, t){
  if(d&&d.protocols&&d.protocols[t]) return d.protocols[t];
  if(t===savedTransport(d)) return {wired:WIRED_PROTO.includes(t), defaults:d.hardware_defaults||{}, fields:(d.hardware_schema&&d.hardware_schema.fields)||{}};
  return {wired:WIRED_PROTO.includes(t), defaults:{transport:t}, fields:{}};
}
function protoFields(d, t){ return protoInfo(d, t).fields||{}; }
function protoDefaults(d, t){ return protoInfo(d, t).defaults||{}; }
function hwFields(d){ return protoFields(d, draftTransport(d)); }
function valuesOf(fields, src){
  const o={};
  for(const k of Object.keys(fields)) o[k]=src&&src[k]!=null?String(src[k]):"";
  return o;
}
function hwSnapshot(d){ return valuesOf(protoFields(d, savedTransport(d)), d.hardware); }
function hwCheck(d, values, enabled){
  const errors={}, warnings=[], clean={}, fields=hwFields(d), sc=d.hardware_schema||{};
  const i2c=draftTransport(d)==="i2c";
  const mqtt=draftTransport(d)==="mqtt";
  for(const [k,f] of Object.entries(fields)){
    const v=String(values[k]==null?"":values[k]).trim();
    let typ=f.type||"string", lo=f.min, hi=f.max, label=f.label||k;
    if(i2c&&k==="bus"){ typ="integer"; lo=0; hi=31; label="I2C bus"; }
    if(i2c&&k==="addr"){ typ="hex"; lo=3; hi=119; label="I2C address"; }
    if(typ==="integer"){
      const n=Number(v);
      if(!/^[0-9]+$/.test(v)||!Number.isSafeInteger(n)||(lo!=null&&n<lo)||(hi!=null&&n>hi))
        errors[k]=label+" must be a whole number"+(lo!=null&&hi!=null?" from "+lo+" to "+hi:"")+".";
      else clean[k]=n;
    }else if(typ==="hex"){
      const n=parseInt(v,16);
      if(!/^0[xX][0-9a-fA-F]{1,8}$/.test(v)) errors[k]=label+" must be hexadecimal, for example 0x38.";
      else if((lo!=null&&n<lo)||(hi!=null&&n>hi))
        errors[k]=label+" must be between 0x"+Number(lo||0).toString(16).toUpperCase().padStart(2,"0")+" and 0x"+Number(hi==null?0xFFFFFFFF:hi).toString(16).toUpperCase().padStart(2,"0")+".";
      else clean[k]="0x"+n.toString(16).padStart(2,"0");
    }else{
      const limit=f.max_length||200;
      if(v.length>limit||/[\x00-\x1f\x7f]/.test(v)) errors[k]=label+" must be text of at most "+limit+" characters without control characters.";
      else if(!v&&!f.optional) errors[k]=label+" is required.";
      else if(f.pattern&&v&&!new RegExp("^(?:"+f.pattern+")$").test(v)) errors[k]=label+" has an invalid format"+(f.help?": "+f.help:"")+".";
      else if(mqtt&&k==="topic"&&v&&(v.startsWith("/")||v.endsWith("/")||v.includes("//"))) errors[k]=label+" must not start or end with '/' or contain '//'.";
      else clean[k]=v;
    }
  }
  if(i2c){
    if(clean.bus!=null&&DATA&&Array.isArray(DATA.available_i2c_buses)&&!DATA.available_i2c_buses.includes(clean.bus))
      warnings.push("/dev/i2c-"+clean.bus+" does not exist on this board. Enable the corresponding I2C overlay or choose another bus; the sensor cannot read until the bus is available.");
    if(clean.addr!=null){
      const n=parseInt(clean.addr,16), def=(d.hardware_defaults||{}).addr, options=sc.addr_options||[];
      if(sc.addr_fixed||sc.address_fixed){
        if(def!=null&&n!==parseInt(def,16)) warnings.push(d.model+" has a fixed address of "+def+". At "+clean.addr+" it will probably not respond.");
      }else if(options.length&&!options.some(x=>parseInt(x,16)===n))
        warnings.push(clean.addr+" is not a supported address for "+d.model+" (supported: "+options.join(", ")+"). The sensor may not respond.");
      if(clean.bus!=null&&DATA){      /* warn before a disabled sensor is turned back on */
        for(const o of DATA.drivers||[]){
          const h=o.hardware;
          if(o.id!==d.id&&h&&h.transport==="i2c"&&Number(h.bus)===clean.bus&&parseInt(h.addr,16)===n)
            warnings.push("Same I2C bus and address as "+o.id+"; avoid polling the same physical chip with two instances or check for an I2C address conflict.");
        }
      }
    }
  }
  return {errors,warnings,clean};
}
function hwChanged(d){
  if(!d||!DRAFT||!DRAFT.hardware||!d.hardware) return false;
  if(draftTransport(d)!==savedTransport(d)) return true;
  const a=hwCheck(d,DRAFT.hardware,DRAFT.enabled), saved=hwSnapshot(d), b=hwCheck(d,saved,d.enabled);
  return Object.keys(hwFields(d)).some(k=>{
    if(a.errors[k]||b.errors[k]) return String(DRAFT.hardware[k]).trim()!==saved[k];
    return a.clean[k]!==b.clean[k];
  });
}
function hwPatch(d){
  const dt=draftTransport(d), st=savedTransport(d);
  if(DRAFT.hardwareReset){
    const def=d.hardware_defaults||{};
    if(dt===(d.driver_transport||st||dt) || dt===((d.hardware_defaults||{}).transport))
      if(Object.keys(hwFields(d)).every(k=>String(DRAFT.hardware[k]).trim()===String(def[k]==null?"":def[k]))) return null;
  }
  const c=hwCheck(d,DRAFT.hardware,DRAFT.enabled).clean, out={};
  if(dt!==st) out.transport=dt;
  if(dt!==st){
    for(const k of Object.keys(c)) out[k]=c[k];
    return out;
  }
  const saved=hwCheck(d,hwSnapshot(d),d.enabled).clean;
  for(const k of Object.keys(c)) if(c[k]!==saved[k]) out[k]=c[k];
  if(!Object.keys(out).length) return {};
  return out;
}
let HW_SERVER_ERROR=null;
function paintHardware(){
  const d=cur();
  if(d&&DRAFT&&DRAFT.id===d.id&&(!DRAFT.hardware||!$("#sdHwMessages"))){
    paintPowerAndStatus(d);
    doc().querySelectorAll("#sdPins input, #sdPins button").forEach(x=>{ x.disabled=!!d.enabled||POWER_BUSY; });
  }
  if(!d||!DRAFT||!DRAFT.hardware||DRAFT.id!==d.id) return;
  const box=$("#sdHwMessages"); if(!box) return;
  const c=hwCheck(d,DRAFT.hardware,DRAFT.enabled);
  const errors=Object.values(c.errors);
  for(const k of Object.keys(hwFields(d))){
    const inp=$("#sdHw-"+k); if(!inp) continue;
    let warn=false;
    if(draftTransport(d)==="i2c"){
      if(k==="bus") warn=c.warnings.some(w=>w.startsWith("/dev/i2c-")||(w.startsWith("Conflict:")||w.startsWith("Same I2C")));
      if(k==="addr") warn=c.warnings.some(w=>!w.startsWith("/dev/i2c-"));
    }
    inp.classList.toggle("sd-hw-invalid",!!c.errors[k]);
    inp.classList.toggle("sd-hw-caution",!c.errors[k]&&warn);
    inp.setAttribute("aria-invalid",c.errors[k]?"true":"false");
  }
  box.textContent="";
  const banner=(cls,title,list)=>{
    if(!list.length) return;
    const b=el("div","sd-hw-banner "+cls); b.setAttribute("role",cls==="sd-hw-error"?"alert":"status");
    b.appendChild(el("b",null,title));
    const ul=el("ul"); list.forEach(x=>ul.appendChild(el("li",null,x))); b.appendChild(ul); box.appendChild(b);
  };
  banner("sd-hw-error","Cannot save these connection settings",errors);
  if(HW_SERVER_ERROR&&HW_SERVER_ERROR.id===d.id) banner("sd-hw-error","Not saved",[HW_SERVER_ERROR.text]);
  const warns=c.warnings.slice();
  const sup=d.supported_transports||[];
  if(sup.length&&!sup.includes(draftTransport(d)))
    warns.unshift("This driver natively supports: "+sup.map(x=>PROTO_LABELS[x]||x).join(", ")+"; other protocols require driver support.");
  banner("sd-hw-warning","Check the connection — you can still save",warns);
  paintPowerAndStatus(d);
  const pinErrors=paintPins();
  for(const id of ["sdSaveBtn","sdHwSave"]){ const s=$("#"+id); if(s) s.disabled=errors.length>0||pinErrors.length>0; }
  const locked=!!d.enabled||POWER_BUSY;
  doc().querySelectorAll("#sdHwEditor input, #sdHwEditor select, #sdHwEditor button, #sdPins input, #sdPins button, #sdHw .sd-hw-actions button").forEach(x=>{
    if(x.id==="sdHwSave") x.disabled=locked||x.disabled;
    else if(x.id==="sdHwCancel") x.disabled=locked||!(hwChanged(d)||pinsChanged(d));
    else if(x.id==="sdPinAdd") x.disabled=locked||DRAFT.pins.length>=40;
    else x.disabled=locked;
  });
  const hwSec=$("#sdHw"); if(hwSec) hwSec.classList.toggle("sd-sec-locked", !!d.enabled);
  if(locked&&(hwChanged(d)||pinsChanged(d))){ const s=$("#sdSaveBtn"); if(s) s.disabled=true; }
  const overlay=$("#sdHwOverlay");
  if(overlay&&draftTransport(d)==="i2c")
    overlay.textContent=c.clean.bus!=null?"i2c"+c.clean.bus+" (/dev/i2c-"+c.clean.bus+")":"–";
}
const SD_POWER_SVG='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v8"></path><path d="M6.8 6.8a8 8 0 1 0 10.4 0"></path></svg>';
let POWER_BUSY=false;
const SENSOR_ID_RE=/^[A-Za-z_][A-Za-z0-9_]*$/;
const HW_LOCK_MSG="Turn off the sensor above before editing communication settings.";

function failureReason(d){
  if(!d||statusOf(d)!=="disconnected") return "";
  const st=d.status_detail||{};
  return st.sensor_error||(d.live&&d.live.error)||(st.reason==="stale"?"No recent reading":"No reading received from the sensor");
}
function paintPowerAndStatus(d){
  const b=$("#sdPowerBtn");
  if(b){
    b.className="hm-ic-btn hm-sn-en sd-power"+(d.enabled?" is-on":"");
    b.title=d.enabled?"Enabled (click to stop sampling)":"Disabled (click to enable sampling)";
    b.setAttribute("aria-label",(d.enabled?"Disable ":"Enable ")+d.name);
    b.setAttribute("aria-pressed",d.enabled?"true":"false");
    b.disabled=POWER_BUSY;
  }
  const reason=failureReason(d), why=$("#sdStatusReason"), pill=$("#sdPill");
  if(why){ why.textContent=reason; why.hidden=!reason; }
  if(pill){ const st=statusOf(d); pill.className="hm-badge st-"+st; pill.textContent=STATUS[st]; pill.title=reason; }
}
async function togglePower(){
  const d=cur(); if(!d||POWER_BUSY) return;
  const next=!d.enabled;
  if(next&&(hwChanged(d)||pinsChanged(d))){
    setMsg("sdSaveMsg","Save or cancel the communication changes before turning the sensor on.","bad");
    return;
  }
  syncDraftFromForm();
  POWER_BUSY=true; markDirty();
  let j;
  try{ j=await api("/hub/drivers/"+encodeURIComponent(d.id)+"/prefs","PUT",{enabled:next}); }
  catch(e){ j={ok:false,error:e.message||"no answer"}; }
  POWER_BUSY=false;
  if(!j||!j.ok){
    if(SEL===d.id) setMsg("sdSaveMsg","Not changed: "+((j&&j.error)||"no answer"),"bad");
    markDirty(); return;
  }
  const apply=x=>{
    if(!x) return;
    x.enabled=next;
    x.status=next?"starting":"disabled";
    x.status_detail={status:x.status,reason:next?"first_reading_pending":"disabled"};
  };
  apply(d);
  if(DRAFT&&DRAFT.id===d.id) DRAFT.enabled=next;
  if(G.RoomSensors) G.RoomSensors.load(true);
  await load(false);
  const now=DATA&&DATA.drivers.find(x=>x.id===d.id);
  if(DRAFT&&now&&DRAFT.id===d.id) DRAFT.enabled=!!now.enabled;
  renderList(); markDirty();
  if(SEL===d.id){
    const failed=!(j.sensord&&j.sensord.reloaded);
    setMsg("sdSaveMsg",failed?"Saved, but sensord did not reload. Reload sensord or restart the service.":(next?"Sensor turned on":"Sensor turned off"),failed?"bad":"ok");
  }
  if(next){
    for(const ms of [1000,3000]) G.setTimeout(()=>{ if(!doc().hidden) load(false); },ms);
  }
}

function withoutDefaultWording(text){
  /* 2. Communication shows no "default ..." helper text */
  return String(text||"").replace(/\s*\(\s*default\b[^)]*\)/ig,"").replace(/\bdefault\s+/ig,"").trim();
}
function hardwareEditor(d){
  const wrap=el("div","sd-hw-editor"); wrap.id="sdHwEditor";
  const dt=draftTransport(d);
  const order=(d.protocol_order&&d.protocol_order.length)?d.protocol_order:Object.keys(PROTO_LABELS);
  const prow=el("div","sd-proto-row");
  const sel=el("select"); sel.id="sdHwProtocol"; sel.setAttribute("aria-label","Protocol");
  for(const t of order){ const o=el("option",null,PROTO_LABELS[t]||t.toUpperCase()); o.value=t; sel.appendChild(o); }
  if(!order.includes(dt)){ const o=el("option",null,dt.toUpperCase()); o.value=dt; sel.appendChild(o); }
  sel.value=dt;
  sel.addEventListener("change",()=>{
    if(POWER_BUSY||(cur()&&cur().enabled)) return;
    if(!DRAFT.hwByTransport) DRAFT.hwByTransport={};
    DRAFT.hwByTransport[dt]=Object.assign({},DRAFT.hardware);
    const nt=sel.value;
    DRAFT.transport=nt;
    DRAFT.hardware=DRAFT.hwByTransport[nt]?Object.assign({},DRAFT.hwByTransport[nt]):valuesOf(protoFields(d,nt),protoDefaults(d,nt));
    DRAFT.hardwareReset=false; HW_SERVER_ERROR=null;
    renderPanel();
  });
  prow.appendChild(field("Protocol", sel));
  wrap.appendChild(prow);

  const grid=el("div","pe-grid sd-hw-grid"), sc=d.hardware_schema||{}, def=protoDefaults(d,dt);
  for(const [k,f] of Object.entries(hwFields(d))){
    const inp=el("input"); inp.type="text"; inp.id="sdHw-"+k; inp.value=DRAFT.hardware[k]==null?"":DRAFT.hardware[k];
    inp.autocomplete="off"; inp.spellcheck=false;
    inp.setAttribute("aria-label",f.label||k);
    inp.setAttribute("aria-describedby","sdHwMessages");
    if(f.type==="integer") inp.inputMode="numeric";
    if(f.type==="hex") inp.placeholder="0x38";
    if(dt==="mqtt"&&k==="topic"){ inp.placeholder="roomiot/sensors/"+d.id; if(!inp.value) inp.value="roomiot/sensors/"+d.id; }
    if(dt==="uart"&&k==="device") inp.placeholder="/dev/ttyS1";
    if(dt==="gpio"&&k==="pin") inp.placeholder="PA6";
    let hint="";
    if(dt==="i2c"&&k==="bus") hint+=(hint?" · ":"")+"0–31"+(DATA&&Array.isArray(DATA.available_i2c_buses)?" · available: "+(DATA.available_i2c_buses.join(", ")||"none"):"");
    if(dt==="i2c"&&k==="addr"&&dt===savedTransport(d)){
      if(sc.addr_fixed) hint+=" · fixed for this chip";
      else if((sc.addr_options||[]).length) hint+=" · supported: "+sc.addr_options.join(", ");
    }
    if(!hint&&f.help) hint=withoutDefaultWording(f.help);
    hint=hint.replace(/^(\s*·\s*)+/,"").trim();
    const lab=field(f.label||k,inp,hint);
    inp.addEventListener("input",()=>{ DRAFT.hardware[k]=inp.value; HW_SERVER_ERROR=null; markDirty(); });
    inp.addEventListener("keydown",ev=>{ if(ev.key==="Enter"){ ev.preventDefault(); saveChanges(); } });
    grid.appendChild(lab);
  }
  wrap.appendChild(grid);
  const wired=WIRED_PROTO.includes(dt);
  const pins=wired?pinsEditor(d):null; if(pins) wrap.appendChild(pins);
  const msgs=el("div","sd-hw-messages"); msgs.id="sdHwMessages"; msgs.setAttribute("aria-live","polite"); wrap.appendChild(msgs);
  const actions=el("div","sd-hw-actions");
  const save=el("button","sm primary","Save changes"); save.type="button"; save.id="sdHwSave"; save.onclick=()=>saveChanges();
  const reset=el("button","sm","Reset"); reset.type="button"; reset.id="sdHwReset";
  reset.title="Fill in the driver connection settings; click Save changes to apply";
  reset.onclick=()=>{
    if(POWER_BUSY||!cur()||cur().enabled) return;
    const base=(d.hardware_defaults||{}).transport||savedTransport(d);
    DRAFT.transport=base;
    DRAFT.hwByTransport={};
    DRAFT.hardware=valuesOf(protoFields(d,base),d.hardware_defaults||{});
    DRAFT.pins=pinRows(pinsDefaults(d));
    DRAFT.hardwareReset=true; HW_SERVER_ERROR=null;
    renderPanel();
  };
  const cancel=el("button","sm","Cancel"); cancel.type="button"; cancel.id="sdHwCancel";
  cancel.title="Discard unsaved communication changes"; cancel.onclick=cancelCommunication;
  const msg=msgEl("sdHwSaveMsg");
  actions.append(save,reset,cancel,msg); wrap.appendChild(actions);
  return wrap;
}

/* ---------------- editable wiring record (informational; not sent to sensord) ---------------- */
function pinRows(list){
  return (list||[]).map(p=>({
    header_pin:p.header_pin==null?"":String(p.header_pin),
    gpio:p.gpio==null?"":String(p.gpio),
    signal:p.signal==null?"":String(p.signal),
    note:String(p.bus_fn||p.wire||""),
    noteKey:p.bus_fn?"bus_fn":"wire"
  }));
}
function pinsDefaults(d){ return Array.isArray(d.pins_defaults)?d.pins_defaults:((d.manifest&&d.manifest.pins)||[]); }
function pinsSaved(d){ return Array.isArray(d.pins)?d.pins:pinsDefaults(d); }
function pinsCheck(rows){
  const errors=[], clean=[], bad=new Set();
  if(rows.length>40) errors.push("Wiring can have at most 40 rows.");
  rows.forEach((r,i)=>{
    const where="Wiring row "+(i+1), out={};
    const fail=(k,msg)=>{ errors.push(where+": "+msg); bad.add(i+":"+k); };
    const hp=String(r.header_pin||"").trim();
    if(!hp) out.header_pin=null;
    else if(!/^[0-9]{1,3}$/.test(hp)||Number(hp)<1||Number(hp)>200) fail("header_pin","header pin must be a whole number from 1 to 200, or empty if not connected.");
    else out.header_pin=Number(hp);
    const gpio=String(r.gpio||"").trim(), signal=String(r.signal||"").trim(), note=String(r.note||"").trim();
    if(gpio&&(gpio.length>24||!/^[A-Za-z0-9_.-]+$/.test(gpio))) fail("gpio","GPIO must be a name such as PA18, or empty.");
    if(!signal) fail("signal","signal is required (for example SCL or SDA).");
    else if(signal.length>32||/[\x00-\x1f\x7f]/.test(signal)) fail("signal","signal must be at most 32 characters.");
    if(note.length>200||/[\x00-\x1f\x7f]/.test(note)) fail("note","wire must be at most 200 characters.");
    out.gpio=gpio||null; out.signal=signal;
    if(note) out[r.noteKey==="bus_fn"?"bus_fn":"wire"]=note;
    clean.push(out);
  });
  return {errors,clean,bad};
}
function pinsCanonical(rows){
  return JSON.stringify(rows.map(r=>{
    const hp=String(r.header_pin||"").trim();
    return [/^[0-9]+$/.test(hp)?String(Number(hp)):hp,String(r.gpio||"").trim(),String(r.signal||"").trim(),String(r.note||"").trim()];
  }));
}
function pinsChanged(d){
  if(!d||!DRAFT||DRAFT.id!==d.id||!Array.isArray(DRAFT.pins)) return false;
  return pinsCanonical(DRAFT.pins)!==pinsCanonical(pinRows(pinsSaved(d)));
}
function paintPins(){
  const d=cur(); if(!d||!DRAFT||DRAFT.id!==d.id||!Array.isArray(DRAFT.pins)) return [];
  const c=pinsCheck(DRAFT.pins);
  doc().querySelectorAll("#sdPins [data-pin]").forEach(inp=>{
    const bad=c.bad.has(inp.dataset.pin);
    inp.classList.toggle("sd-hw-invalid",bad);
    inp.setAttribute("aria-invalid",bad?"true":"false");
  });
  const box=$("#sdPinsMessages");
  if(box){
    box.textContent="";
    if(c.errors.length){
      const b=el("div","sd-hw-banner sd-hw-error"); b.setAttribute("role","alert");
      const ul=el("ul"); c.errors.forEach(x=>ul.appendChild(el("li",null,x))); b.appendChild(ul); box.appendChild(b);
    }
  }
  return c.errors;
}
function pinsEditor(d){
  const wrap=el("div","sd-pins-editor"); wrap.id="sdPins";
  const note=el("p","sd-pins-note",draftTransport(d)!=="i2c"
    ?"This table records your actual wiring."
    :"I2C pin-to-bus mapping is determined by the board's hardware / Device Tree overlay; this table records your actual wiring.");
  note.id="sdHwPinNote"; wrap.appendChild(note);
  const scroll=el("div","sd-pins-scroll"), t=el("table","sd-tbl sd-pins");
  const head=el("thead"), hr=el("tr");
  for(const h of ["Header pin","SoC GPIO","Module pin","Wire / notes",""]) hr.appendChild(el("th",null,h));
  head.appendChild(hr); t.appendChild(head);
  const body=el("tbody"); t.appendChild(body); scroll.appendChild(t); wrap.appendChild(scroll);
  const msgs=el("div"); msgs.id="sdPinsMessages"; msgs.setAttribute("aria-live","polite"); wrap.appendChild(msgs);
  const add=el("button","sm","+ Pin"); add.type="button"; add.id="sdPinAdd";
  const render=()=>{
    body.textContent="";
    DRAFT.pins.forEach((r,i)=>{
      const tr=el("tr");
      for(const [k,label] of [["header_pin","Header pin"],["gpio","SoC GPIO"],["signal","Module pin"],["note","Wire / notes"]]){
        const td=el("td"), inp=el("input"); inp.type="text"; inp.value=r[k]; inp.autocomplete="off"; inp.spellcheck=false;
        inp.dataset.pin=i+":"+k;
        inp.setAttribute("aria-label","Wiring row "+(i+1)+" "+label);
        if(k==="header_pin") inp.inputMode="numeric";
        inp.addEventListener("input",()=>{ r[k]=inp.value; HW_SERVER_ERROR=null; markDirty(); });
        inp.addEventListener("keydown",ev=>{ if(ev.key==="Enter"){ ev.preventDefault(); saveChanges(); } });
        td.appendChild(inp); tr.appendChild(td);
      }
      const td=el("td","sd-pin-remove"), rm=el("button","sm","×"); rm.type="button";
      rm.title="Remove row"; rm.setAttribute("aria-label","Remove wiring row "+(i+1));
      rm.onclick=()=>{ if(cur()&&cur().enabled||POWER_BUSY) return; DRAFT.pins.splice(i,1); HW_SERVER_ERROR=null; render(); markDirty(); };
      td.appendChild(rm); tr.appendChild(td); body.appendChild(tr);
    });
    add.disabled=DRAFT.pins.length>=40;
  };
  add.onclick=()=>{
    if(DRAFT.pins.length>=40||POWER_BUSY||(cur()&&cur().enabled)) return;
    DRAFT.pins.push({header_pin:"",gpio:"",signal:"",note:"",noteKey:"wire"});
    render(); markDirty();
    const first=body.querySelector('input[data-pin="'+(DRAFT.pins.length-1)+':header_pin"]'); if(first) first.focus();
  };
  wrap.rerenderPins=render;
  render();
  wrap.appendChild(add);
  return wrap;
}

/* ---------------- t146u: draft (Save changes / Cancel) ---------------- */
function snapshot(d){
  const snap={id:d.id, sensorId:d.id, name:d.name||"", description:d.description||"", enabled:!!d.enabled, interval:String(d.sampling.interval_s),
          timeout:String((d.sampling_info&&d.sampling_info.timeout_s!=null)?d.sampling_info.timeout_s:""),
          items:itemsOfSaved(d).map(cleanItem)};
  snap.transport=savedTransport(d);
  snap.hardware=hwSnapshot(d);
  snap.hwByTransport={};
  snap.pins=pinRows(pinsSaved(d));
  return snap;
}
function resetDraft(d){ DRAFT=d?snapshot(d):null; EDIT=d?{id:d.id, rows:[]}:null; }
function isDirty(){
  const d=cur(); if(!d||!DRAFT||DRAFT.id!==d.id) return false;
  const b=snapshot(d);
  if(DRAFT.sensorId!=null&&DRAFT.sensorId.trim()!==d.id) return true;
  if(DRAFT.name.trim()!==b.name || (DRAFT.description||"").trim()!==b.description || DRAFT.enabled!==b.enabled || String(DRAFT.interval).trim()!==b.interval) return true;
  if(savedTransport(d)==="mqtt"&&DRAFT.timeout!=null&&String(DRAFT.timeout).trim()!==b.timeout) return true;
  if(hwChanged(d)||pinsChanged(d)) return true;
  if(JSON.stringify(DRAFT.items.map(cleanItem))!==JSON.stringify(b.items)) return true;
  if(EDIT&&EDIT.id===d.id&&EDIT.rows.length) return true;
  return false;
}
function markDirty(){
  const on=isDirty();
  paintHardware();
  const p=$("#sdPanel"); if(p) p.classList.toggle("sd-dirty", on);
  const s=$("#sdSaveBtn"), c=$("#sdCancelBtn");
  if(s) s.classList.toggle("sd-has-changes", on);
  if(c) c.disabled=false;
  paintReadingsActions();
  const m=$("#sdSaveMsg");
  if(m && on && !m.classList.contains("hm-bad")) setMsg("sdSaveMsg","Unsaved changes","info");
  if(m && !on && m.textContent==="Unsaved changes") setMsg("sdSaveMsg","","");
}
function syncDraftFromForm(){
  if(!DRAFT) return;
  const nm=$("#sdName"), ds=$("#sdDesc"), iv=$("#sdInterval"), to=$("#sdTimeout"), si=$("#sdId");
  if(nm) DRAFT.name=nm.value;
  if(si&&!si.readOnly) DRAFT.sensorId=si.value;
  if(ds) DRAFT.description=ds.value;
  if(iv&&!iv.readOnly) DRAFT.interval=iv.value;
  if(to&&!to.readOnly) DRAFT.timeout=to.value;
}
function validateDraft(d){
  syncDraftFromForm();
  const n=Math.round(Number(DRAFT.interval));
  if(savedTransport(d)!=="mqtt"&&(String(DRAFT.interval).trim()===""||!isFinite(n)||n!==Number(DRAFT.interval)||!(n>=d.sampling.min_s&&n<=d.sampling.max_s)))
    return "Interval must be a whole number of seconds from "+d.sampling.min_s+" to "+d.sampling.max_s;
  if(savedTransport(d)==="mqtt"&&DRAFT.timeout!=null){
    const t=Number(DRAFT.timeout);
    if(String(DRAFT.timeout).trim()===""||!Number.isInteger(t)||t<5||t>86400) return "Offline timeout must be a whole number of seconds from 5 to 86400";
  }
  const nid=DRAFT.sensorId!=null?DRAFT.sensorId.trim():d.id;
  if(nid!==d.id){
    if(!SENSOR_ID_RE.test(nid)||nid.length>39) return "Sensor ID: letters, digits and _ only; it must start with a letter or _ (max 39)";
    if(DATA&&(DATA.drivers||[]).some(x=>x.id===nid)) return "Sensor ID '"+nid+"' is already used by another sensor";
  }
  if(DRAFT.name.trim().length>48) return "Name must be at most 48 characters";
  if((DRAFT.description||"").trim().length>200) return "Description must be at most 200 characters";
  if(DRAFT.hardware&&d.hardware){
    const he=Object.values(hwCheck(d,DRAFT.hardware,DRAFT.enabled).errors);
    if(he.length) return he[0];
  }
  if(Array.isArray(DRAFT.pins)){
    const pe=pinsCheck(DRAFT.pins).errors;
    if(pe.length) return pe[0];
  }
  if(EDIT&&EDIT.id===d.id&&EDIT.rows.length) return "Finish the new derived reading (click its Value cell) or delete it first";
  const raw=new Set((d.readings||[]).map(r=>r.key)), seen=new Set();
  for(const it of DRAFT.items){
    const k=String(it.key||"").trim();
    if(!RID_RE.test(k)) return "Reading ID '"+k+"': letters, digits and _ only; cannot start with a digit";
    if(raw.has(k)) return "Reading ID '"+k+"' is a raw reading of this sensor";
    if(seen.has(k)) return "Reading ID '"+k+"' is used twice";
    seen.add(k);
  }
  return null;
}
async function saveChanges(){
  const d=cur(); if(!d||!DRAFT) return false;
  if((d.enabled||POWER_BUSY)&&(hwChanged(d)||pinsChanged(d))){
    setMsg("sdSaveMsg",HW_LOCK_MSG,"bad"); setMsg("sdHwSaveMsg",HW_LOCK_MSG,"bad"); return false;
  }
  const err=validateDraft(d);
  if(err){ setMsg("sdSaveMsg",err,"bad"); return false; }
  const b=snapshot(d), patch={};
  const nid=DRAFT.sensorId!=null?DRAFT.sensorId.trim():d.id;
  const renaming=nid!==d.id;
  if(renaming) patch.id=nid;
  if(DRAFT.name.trim()!==b.name) patch.name=DRAFT.name.trim();
  if((DRAFT.description||"").trim()!==b.description) patch.description=(DRAFT.description||"").trim();
  if(DRAFT.enabled!==b.enabled) patch.enabled=DRAFT.enabled;
  const n=Math.round(Number(DRAFT.interval));
  if(savedTransport(d)!=="mqtt"&&n!==Number(b.interval)) patch.sampling={interval_s:n};
  if(savedTransport(d)==="mqtt"&&DRAFT.timeout!=null&&String(DRAFT.timeout).trim()!==b.timeout)
    patch.sampling=Object.assign(patch.sampling||{},{timeout_s:Number(DRAFT.timeout)});
  const items=DRAFT.items.map(cleanItem);
  const itemsChanged=JSON.stringify(items)!==JSON.stringify(b.items);
  if(itemsChanged) patch.derived_items=items;
  if(hwChanged(d)){ const hp=hwPatch(d); if(hp===null||Object.keys(hp).length) patch.hardware=hp; }
  if(pinsChanged(d)){
    const pc=pinsCheck(DRAFT.pins).clean;
    patch.pins=pinsCanonical(DRAFT.pins)===pinsCanonical(pinRows(pinsDefaults(d)))?null:pc;
  }
  if(!Object.keys(patch).length){ setMsg("sdSaveMsg","No changes","info"); markDirty(); return true; }
  setMsg("sdSaveMsg","Saving…","info");
  setMsg("sdHwSaveMsg","Saving…","info");
  let j;
  try{ j=await api("/hub/drivers/"+encodeURIComponent(d.id)+"/prefs","PUT",patch); }
  catch(e){ j={ok:false,error:e.message||"no answer"}; }
  if(!j.ok){
    setMsg("sdSaveMsg","Not saved: "+j.error,"bad");
    setMsg("sdHwSaveMsg","Not saved: "+j.error,"bad");
    if("hardware" in patch||"pins" in patch){ HW_SERVER_ERROR={id:d.id,text:j.error}; paintHardware(); }
    if(G.RoomIoTDom&&G.RoomIoTDom.toast) G.RoomIoTDom.toast("Save failed: "+(j.error||"error"),"err");
    return false;
  }
  HW_SERVER_ERROR=null;
  if(renaming){
    SEL=nid; DRAFT=null; EDIT=null;
    try{ history.replaceState(null,"","sensors.html?id="+encodeURIComponent(nid)); }catch(e){}
  }
  if(G.RoomSensors) G.RoomSensors.load(true);
  await load(true);
  if(renaming) renderList();
  const failedApply=("hardware" in patch)&&!(j.sensord&&j.sensord.reloaded);
  let saved=failedApply?"Saved, but sensord did not reload. Reload sensord or restart the service to apply the connection.":
    "Saved"+(j.sensord&&j.sensord.reloaded?" · sensord updated":"");
  if(renaming&&!failedApply) saved="Saved · Sensor ID renamed "+d.id+" → "+nid;
  setMsg("sdSaveMsg",saved,failedApply?"bad":"ok");
  setMsg("sdHwSaveMsg",saved,failedApply?"bad":"ok");
  if(G.RoomIoTDom&&G.RoomIoTDom.toast) G.RoomIoTDom.toast(saved,failedApply?"err":"ok");
  markDirty();
  if(itemsChanged && G.RoomRecompute){
    const before={}; b.items.forEach(x=>{ before[x.key]=String(x.code||"").trim(); });
    const changed=items.filter(x=>before[x.key]!==String(x.code||"").trim());
    if(changed.length) G.RoomRecompute.confirm({kind:"derived", targetId:renaming?nid:d.id, keys:changed.map(x=>x.key),
      labels:changed.map(x=>x.label||x.key), onStatus:(m,c)=>setMsg("sdSaveMsg", m, c==="err"?"bad":c==="ok"?"ok":"info")});
  }
  return true;
}
function readingsDirty(d){
  if(!d||!DRAFT||DRAFT.id!==d.id) return false;
  if(EDIT&&EDIT.id===d.id&&EDIT.rows.length) return true;
  return JSON.stringify(DRAFT.items.map(cleanItem))!==JSON.stringify(snapshot(d).items);
}
function paintReadingsActions(){
  const d=cur(); if(!d) return;
  const dirty=readingsDirty(d);
  const sv=$("#sdReadingsSave"), cc=$("#sdReadingsCancel");
  if(sv) sv.disabled=!dirty;
  if(cc) cc.disabled=!dirty;
}
function defaultReadingItems(d){
  if(Array.isArray(d.derived_items_default)) return d.derived_items_default.map(x=>Object.assign({}, x));
  const meta=(d.manifest&&d.manifest.derived_meta)||{};
  return Object.keys(meta).map(k=>({key:k, label:meta[k].label||"", unit:meta[k].unit||"", code:d.derived_py_default||""}));
}
function resetReadingsDraft(){
  const d=cur(); if(!d||!DRAFT) return;
  DRAFT.items=defaultReadingItems(d).map(cleanItem);
  if(EDIT&&EDIT.id===d.id) EDIT.rows=[];
  fillLive(d); markDirty();
  setMsg("sdReadingsMsg","Default derived readings restored · click Save to apply","info");
}
function cancelReadings(){
  const d=cur(); if(!d||!DRAFT) return;
  DRAFT.items=snapshot(d).items.map(x=>Object.assign({}, x));
  if(EDIT&&EDIT.id===d.id) EDIT.rows=[];
  fillLive(d); markDirty();
  setMsg("sdReadingsMsg","Readings changes discarded","");
}
function cancelCommunication(){
  const d=cur(); if(!d||!DRAFT||d.enabled||POWER_BUSY) return;
  DRAFT.transport=savedTransport(d);
  DRAFT.hardware=hwSnapshot(d);
  DRAFT.hwByTransport={};
  DRAFT.hardwareReset=false;
  DRAFT.pins=pinRows(pinsSaved(d));
  HW_SERVER_ERROR=null;
  renderPanel();
  setMsg("sdHwSaveMsg","Communication changes discarded","");
}
function cancelChanges(){
  const d=cur(); if(!d) return;
  HW_SERVER_ERROR=null;
  resetDraft(d);
  renderPanel();
  setMsg("sdSaveMsg","Changes discarded","");
}

/* ---------------- t146u: About popups ---------------- */
/* t154u: About texts. Edit them here: each entry is a list of {h: bold subtitle, items: [bullets]}.
   Text between backticks is shown as inline code. Rendered by about-help.js. */
const ABOUT = {
  page: [
    {h:"How sensors are found", items:[
      "`drivers/<driver_id>/manifest.json` is the driver pool: one folder per sensor model. Each sensor in this list is an instance with its own Sensor ID, driver, name, communication settings and wiring.",
      "+ Add sensor opens the driver catalog. Click a driver to create an instance from the driver pool. It starts turned off, so you can set its wiring before turning it on.",
      "The manifest holds the hardware facts (chip, bus, address, pins, raw readings) and names the C plugin that reads the chip.",
      "An invalid manifest is skipped and listed as a warning at the top of this page."]},
    {h:"Writing a manifest", items:[
      "Main fields: `id` (= folder name), `model`, `protocol`, `bus`, `address`, `pins`, `sampling` {default_s, min_s, max_s}, `driver.plugin_c`, `readings`, `derived_py`.",
      "New hardware (a new chip or C plugin) is added on the board, not here: see `docs/driver-guide.md` and `docs/sensors-and-manifests.md`."]},
    {h:"How readings are stored", items:[
      "Each plugin writes its latest sample to a small JSON file in RAM (`/run/sensor_ctx/<id>.json`).",
      "The app stores every raw and derived reading in SQLite `data/sensord/history.db`, and keeps 5 min, 1 h and 6 h averages (rollups) for long ranges.",
      "History is kept for 730 days. Room temperature and humidity always come from the AHT20."]},
    {h:"Derived readings", items:[
      "A Python function `def derive(raw)` computes extra readings from this sensor's raw values, e.g. feels-like temperature.",
      "Derived values are stored with the same timestamp as the raw sample."]},
    {h:"This page", items:[
      "Here you change the name, description, sampling interval and derived readings. Use the power button beside General to turn the sensor on or off. Turn it off before editing Communication.",
      "Changes stay a draft until you click Save changes; Cancel discards them.",
      "Delete sensor removes this sensor instance and stops it. Its driver stays in the driver pool and its history is kept; adding the same Sensor ID again restores its settings."]}
  ],
  interval: (d) => [
    {h:"How often the sensor is read", items:[
      "sensord calls the sensor's `acquire()` once every interval (seconds).",
      "Allowed range for this sensor: "+d.sampling.min_s+"-"+d.sampling.max_s+" s (default "+d.sampling.default_s+" s)."]},
    {h:"Storage estimate", items:[
      "The grey text on the right is the space this sensor uses per day and per 30 days at the chosen interval.",
      "It is based on the measured size of one stored row, rollups included."]},
    {h:"Shared with dashboards", items:[
      "Dashboards that use this sensor show the same interval under Sensor dependency in Manage dashboards; changing it there changes it here too."]}
  ],
  readings: (d) => [
    {h:"Raw readings", items:[
      "Come straight from the sensor's C plugin; their keys and units are defined in `drivers/"+d.id+"/manifest.json`.",
      "They are read-only here."]},
    {h:"Derived readings", items:[
      "Computed from this sensor's raw readings by a Python function `def derive(raw)`, which returns a number, a short text or None.",
      "Click a derived value to edit its code, or use + Derived to add one. Stored with the same timestamp as the raw sample.",
      "When a derived formula changes, you are asked whether to recompute the stored past data."]},
    {h:"Reading IDs", items:[
      "Letters, digits and _ only; cannot start with a digit.",
      "Changes to readings are stored when you click Save changes."]}
  ],
  hardware: (d, m) => [
    {h:"From the manifest", items:[
      m.summary || null,
      "Chip, supply, dependencies and default connection settings come from `drivers/"+d.id+"/manifest.json`. Connection changes are saved as user preferences and restart this sensor without recompiling."]},
    {h:"Header pins", items:[
      "The wiring table records your actual connections. Editing it does not change the board's pin mapping or restart the sensor.",
      "The wiring table is shown only for wired protocols (I2C, SPI, UART, GPIO / 1-Wire). MQTT and Virtual have no wiring."]},
    {h:"Protocol", items:[
      "Protocol chooses how this sensor is reached: I2C, SPI, UART, GPIO / 1-Wire, MQTT or Virtual. A new sensor starts with its driver's default protocol and module pins.",
      "MQTT: a remote node publishes readings to the MQTT broker on this board. Every driver supports MQTT; the payload uses the driver's reading keys.",
      "If the protocol is not one the driver implements, the sensor reports Disconnected when turned on."]},
    {h:"Raw reading specs", items:[
      "Datasheet range, accuracy and resolution of each raw reading."]},
    {h:"Default derive(raw)", items:[
      "The manifest's derived-reading code, used when no custom derived readings are saved."]},
    ...(((m.notes||[]).length || (m.datasheet_notes||[]).length) ? [{h:"Notes", items:[...(m.notes||[]), ...(m.datasheet_notes||[])]}] : [])
  ],
  runtime: [
    {h:"How a sensor runs", items:[
      "sensord runs one C plugin process per sensor: `startup()` once, then `acquire()` every sampling interval.",
      "Plugins are compiled at service start when their source changed."]},
    {h:"Buttons", items:[
      "Test read: asks for one acquisition now (the sensor's minimum interval applies).",
      "Restart plugin: restarts this sensor's process, which runs `startup()` again.",
      "Reload sensord: re-reads the configuration of every sensor."]},
    {h:"New hardware", items:[
      "Adding a new chip, bus or C plugin is done on the board, not here: see `docs/driver-guide.md`."]}
  ],
  pool: (d) => [
    {h:"Shared RAM pool", items:[
      "Each plugin writes its latest sample into a small JSON file in RAM: `/run/sensor_ctx/"+d.id+".json`.",
      "The web app, derived readings and other sensors that depend on this one (e.g. the ENS160 reads the AHT21) read live values from there."]},
    {h:"Fields", items:[
      "`ts`: sample time; `seq`: samples since the plugin started; `status`: e.g. ready, or error (then `error` holds the message).",
      "`values`: the raw readings; `raw`: the raw bytes, when the plugin reports them."]}
  ]
};
function aboutBtn(title, key, build){
  const b=el("button","sm sd-about","About"); b.type="button"; b.setAttribute("aria-haspopup","dialog");
  b.setAttribute("aria-label",title); b.title=title;
  b.onclick=()=>openAbout(title, key, build);
  return b;
}
function openAbout(title, key, build){
  const m=$("#sdAboutModal"); if(!m) return;
  $("#sdAboutTitle").textContent=title;
  const body=$("#sdAboutBody"); body.textContent="";
  const secs=build ? build() : ABOUT[key];
  if(G.RoomAboutHelp) G.RoomAboutHelp.render(body, secs); else body.textContent=(secs||[]).map(x=>x.h).join(", ");
  m.hidden=false; $("#sdAboutOk").focus();
}
function closeAbout(){ const m=$("#sdAboutModal"); if(m) m.hidden=true; }

/* ---------------- t146u: leave with unsaved changes ---------------- */
let LEAVE_RES=null, LEAVE_OK=false;
function confirmLeave(){
  if(!isDirty()) return Promise.resolve(true);
  const m=$("#sdLeaveModal");
  if(!m) return Promise.resolve(G.confirm("This sensor has unsaved changes. Leave and discard them?"));
  m.hidden=false; $("#sdLeaveStay").focus();
  return new Promise(res=>{ LEAVE_RES=res; });
}
function closeLeave(v){ const m=$("#sdLeaveModal"); if(m) m.hidden=true; const r=LEAVE_RES; LEAVE_RES=null; if(r) r(v); if(v) LEAVE_OK=true; }

/* ---------------- t146u: delete sensor (archive) ---------------- */
async function deleteSensor(){
  const d=cur(); if(!d) return;
  const ok=await confirmDelete(d.name||d.id, "sensor");
  if(!ok) return;
  setMsg("sdSaveMsg","Removing…","info");
  const j=await api("/hub/drivers/"+encodeURIComponent(d.id)+"/remove","POST",{});
  if(!j.ok){ setMsg("sdSaveMsg","Not removed: "+j.error,"bad"); return; }
  if(G.RoomSensors) G.RoomSensors.load(true);
  SEL=null; DRAFT=null; EDIT=null;
  try{ history.replaceState(null,"","sensors.html"); }catch(e){}
  await load(true);
  setMsg("sdSaveMsg","Removed "+(d.name||d.id)+" · driver kept in the driver pool · readings history kept","ok");
}

function renderPanel(){
  const box=$("#sdEd"); box.textContent="";
  const d=cur(); if(!d){ box.appendChild(el("p","hm-hint","No sensor drivers found (drivers/<id>/manifest.json).")); return; }
  if(!DRAFT||DRAFT.id!==d.id) resetDraft(d);
  if(!EDIT||EDIT.id!==d.id) EDIT={id:d.id, rows:[]};
  const p=el("div","sd-panel"); p.id="sdPanel"; p.dataset.id=d.id;

  const head=el("div","pe-head sd-head");
  const hl=el("div","sd-head-l");
  const h1=el("h1","sd-title",DRAFT.name||d.name); h1.id="sdHeading"; hl.appendChild(h1);
  const sub=el("p","pe-sub sd-model");
  sub.appendChild(doc().createTextNode(d.model+" · "+d.id+(d.driver_id&&d.driver_id!==d.id?" · driver "+d.driver_id:"")+" · "));
  const st=statusOf(d); const pill=el("span","hm-badge st-"+st,STATUS[st]); pill.id="sdPill"; sub.appendChild(pill);
  const why=el("span","sd-status-reason"); why.id="sdStatusReason"; sub.appendChild(why);
  hl.appendChild(sub);
  head.appendChild(hl);
  const acts=el("div","pe-actions sd-actions");
  const back=el("a","sm navbtn","Back to Home"); back.href="home.html"; back.id="sdBackHome";
  back.onclick=async(ev)=>{ if(!isDirty()) return; ev.preventDefault(); if(await confirmLeave()){ LEAVE_OK=true; location.href="home.html"; } };
  const del=el("button","sm sd-del-sensor","Delete sensor"); del.type="button"; del.id="sdDeleteBtn";
  del.onclick=deleteSensor;
  const sv=el("button","sm primary","Save changes"); sv.type="button"; sv.id="sdSaveBtn"; sv.onclick=()=>saveChanges();
  const cc=el("button","sm","Cancel"); cc.type="button"; cc.id="sdCancelBtn"; cc.title="Discard unsaved changes"; cc.onclick=cancelChanges;
  acts.append(back, del, sv, cc);
  head.appendChild(acts);
  p.appendChild(head);
  const msg=el("div","pe-status sd-status"); msg.id="sdSaveMsg"; msg.setAttribute("role","status"); p.appendChild(msg);

  buildSections(p, d);
  box.appendChild(p);
  fillLive(d); fillRuntime(d);
  markDirty();
}

function card(num, title, id, aboutKey, aboutTitle, dyn){
  const s=el("section","pe-card sd-sec"); if(id) s.id=id;
  const hd=el("div","pe-card-head sd-card-head");
  hd.appendChild(el("h2",null,num+". "+title));
  if(aboutKey){
    const dd=cur();
    hd.appendChild(aboutBtn(aboutTitle||("About "+title.toLowerCase()), aboutKey, dyn&&dd ? ()=>dyn(dd, dd.manifest||{}) : null));
  }
  s.appendChild(hd);
  return s;
}

function buildSections(p, d){
  const m=d.manifest||{};
  /* 1. General (t151u: same layout as Manage dashboards "1. General": ID + Name, then Description; no Enabled here, it stays on Home) */
  const s1=card(1,"General","sdSettings", null);   /* t148u: no About on section 1 */
  const power=el("button","hm-ic-btn hm-sn-en sd-power"); power.type="button"; power.id="sdPowerBtn";
  power.innerHTML=SD_POWER_SVG; power.onclick=togglePower;
  const generalHead=s1.querySelector(".sd-card-head");
  generalHead.insertBefore(power,generalHead.querySelector("h2").nextSibling);
  const g=el("div","pe-grid sd-general");
  const sid=el("input"); sid.id="sdId"; sid.type="text"; sid.value=DRAFT.sensorId!=null?DRAFT.sensorId:d.id;
  sid.maxLength=39; sid.autocomplete="off"; sid.spellcheck=false;
  sid.title="Sensor ID: letters, digits and _ only; it must start with a letter or _"; sid.setAttribute("aria-label","Sensor ID");
  sid.addEventListener("input",()=>{ DRAFT.sensorId=sid.value; markDirty(); });
  sid.addEventListener("keydown",(ev)=>{ if(ev.key==="Enter"){ ev.preventDefault(); saveChanges(); } });
  const idf=el("label",null,"Sensor ID "); idf.appendChild(sid);
  g.appendChild(idf);
  const nm=el("input"); nm.id="sdName"; nm.type="text"; nm.value=DRAFT.name; nm.maxLength=48; nm.placeholder=m.default_name||"";
  nm.setAttribute("aria-label","Name");
  nm.addEventListener("input",()=>{ DRAFT.name=nm.value; const t=$("#sdHeading"); if(t) t.textContent=nm.value.trim()||d.name; markDirty(); });
  nm.addEventListener("keydown",(ev)=>{ if(ev.key==="Enter"){ ev.preventDefault(); saveChanges(); } });
  const nmf=el("label",null,"Name "); nmf.appendChild(nm);
  g.appendChild(nmf);
  s1.appendChild(g);
  const ds=el("input"); ds.id="sdDesc"; ds.type="text"; ds.value=DRAFT.description||""; ds.maxLength=200; ds.placeholder="Short description of this sensor";
  ds.setAttribute("aria-label","Description");
  ds.addEventListener("input",()=>{ DRAFT.description=ds.value; markDirty(); });
  ds.addEventListener("keydown",(ev)=>{ if(ev.key==="Enter"){ ev.preventDefault(); saveChanges(); } });
  const dsf=el("label","pe-full","Description "); dsf.appendChild(ds);
  s1.appendChild(dsf);
  p.appendChild(s1);

  /* 2. Communication */
  const s4=card(2,"Communication","sdHw", "hardware", "About communication", (d,m)=>ABOUT.hardware(d,m));
  const editableHw=Object.keys(hwFields(d)).length>0;
  if(editableHw) s4.appendChild(hardwareEditor(d));
  else s4.appendChild(pinsEditor(d));
  p.appendChild(s4);

  /* 3. Sampling: Sampling interval, Offline timeout, Last interval (same three rows for every protocol) */
  const s2=card(3,"Sampling","sdIntervalSec", "interval", "About sampling", d=>ABOUT.interval(d));
  const si=d.sampling_info||{};
  const mqttSaved=savedTransport(d)==="mqtt";
  const grid3=el("div","sd-smp"); grid3.id="sdSampling";
  const row3=(label, control, note, id)=>{
    const r=el("div","sd-smp-row"); const l=el("span","sd-smp-l",label); r.appendChild(l);
    const c=el("span","sd-smp-c"); c.appendChild(control);
    if(note){ const n=el("span","sd-smp-n",note); if(id) n.id=id; c.appendChild(n); }
    r.appendChild(c); grid3.appendChild(r); return r;
  };
  const iv=el("input"); iv.id="sdInterval"; iv.type="number"; iv.min=d.sampling.min_s; iv.max=d.sampling.max_s; iv.step=1; iv.inputMode="numeric";
  iv.setAttribute("aria-label","Sampling interval in seconds");
  let ivNote="";
  if(mqttSaved){
    iv.value=si.interval_s!=null?String(si.interval_s):String(d.sampling.default_s);
    iv.readOnly=true; iv.disabled=true; iv.classList.add("sd-ro");
    ivNote=si.interval_source==="node"?"(from node)":"(driver default)";
  }else iv.value=DRAFT.interval;
  const SW_SVG='<svg class="sd-sw-ic" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><circle cx="12" cy="13" r="8"></circle><path d="M12 9v4l2.5 2.5"></path><path d="M9 2h6"></path><path d="M12 2v3"></path></svg>';
  const ivRow=el("div","sd-iv-row");
  const sw=el("span","sd-sw"); sw.title="Sampling interval"; sw.innerHTML=SW_SVG;
  const unitS=el("span","sd-iv-u","s");
  const est=el("span","sd-iv-est"); est.id="sdStorageEst";
  const baseBpd=(d.storage&&d.storage.bytes_per_day)?(d.storage.bytes_per_day*(d.sampling.interval_s||60)):0;
  const paintEst=(secVal)=>{
    const s=Math.max(1, Number(secVal)||d.sampling.interval_s||60);
    if(baseBpd>0){
      const bpd=baseBpd/s, kb=bpd/1024, mb=bpd*30/(1024*1024);
      est.textContent="Storage: "+kb.toFixed(0)+" KB/day · "+mb.toFixed(1)+" MB/month";
    } else if(d.storage){
      est.textContent="Storage: "+Number(d.storage.kb_per_day||0).toFixed(0)+" KB/day · "+Number(d.storage.mb_per_month||0).toFixed(1)+" MB/month";
    }
  };
  paintEst(DRAFT.interval);
  iv.addEventListener("input", ()=>{ DRAFT.interval=iv.value; paintEst(iv.value); markDirty(); });
  iv.addEventListener("keydown", (ev)=>{ if(ev.key==="Enter"){ ev.preventDefault(); saveChanges(); } });
  ivRow.append(iv, unitS, sw);
  if(ivNote){ const n=el("span","sd-smp-n",ivNote); n.id="sdIntervalNote"; ivRow.appendChild(n); }
  row3("Sampling interval (s)", ivRow);

  const to=el("input"); to.id="sdTimeout"; to.type="number"; to.min=5; to.max=86400; to.step=1; to.inputMode="numeric";
  to.setAttribute("aria-label","Offline timeout in seconds");
  const toRow=el("div","sd-iv-row");
  let toNote="";
  if(mqttSaved){
    to.value=DRAFT.timeout!=null?DRAFT.timeout:String(si.timeout_s!=null?si.timeout_s:"");
    to.addEventListener("input",()=>{ DRAFT.timeout=to.value; markDirty(); });
    to.addEventListener("keydown",(ev)=>{ if(ev.key==="Enter"){ ev.preventDefault(); saveChanges(); } });
  }else{
    to.value=si.timeout_s!=null?String(si.timeout_s):String(3*(d.sampling.interval_s||60));
    to.readOnly=true; to.disabled=true; to.classList.add("sd-ro");
    toNote="(3 × interval)";
  }
  toRow.append(to, el("span","sd-iv-u","s"));
  if(toNote) toRow.appendChild(el("span","sd-smp-n",toNote));
  row3("Offline timeout (s)", toRow);

  const li=el("span","sd-smp-v"); li.id="sdLastInterval";
  li.textContent=si.last_interval_s!=null?(Number(si.last_interval_s).toFixed(1)+" s"):"—";
  row3("Last interval", li);
  s2.appendChild(grid3);
  const estFoot=el("div","sd-smp-foot"); estFoot.appendChild(est); s2.appendChild(estFoot);
  p.appendChild(s2);

  /* 4. Readings */
  const s3=card(4,"Readings","sdLiveSec", "readings", "About readings", d=>ABOUT.readings(d));
  const hd=s3.querySelector(".sd-card-head");
  const add=el("button","sm","+ Derived"); add.type="button"; add.id="sdAddDerived"; add.title="Add a derived reading (Python def derive(raw))";
  add.onclick=()=>{
    if(!EDIT||EDIT.id!==d.id) EDIT={id:d.id, rows:[]};
    let n=EDIT.rows.length+1, key="derived_"+n;
    const used=new Set([...(d.readings||[]).map(r=>r.key), ...DRAFT.items.map(x=>x.key), ...EDIT.rows.map(x=>x.key)]);
    while(used.has(key)){ n++; key="derived_"+n; }
    EDIT.rows.push({key:key, label:"", unit:"", code:newCodeFor(d)});
    fillLive(cur()||d); markDirty();
    const trs=doc().querySelectorAll("#sdLive tr[data-tier='editing']"); const last=trs[trs.length-1];
    if(last){ const btn=last.querySelector(".pe-derived-btn"); if(btn) btn.focus(); }
  };
  const lt=el("div"); lt.id="sdLive"; s3.appendChild(lt);
  const racts=el("div","sd-hw-actions sd-readings-actions"); racts.id="sdReadingsActions";
  const rsave=el("button","sm primary","Save"); rsave.type="button"; rsave.id="sdReadingsSave"; rsave.title="Save derived readings";
  rsave.onclick=()=>saveChanges();
  const rreset=el("button","sm","Reset to default"); rreset.type="button"; rreset.id="sdReadingsReset";
  rreset.title="Restore the driver's default derived readings; click Save to apply";
  rreset.onclick=()=>resetReadingsDraft();
  const rcancel=el("button","sm","Cancel"); rcancel.type="button"; rcancel.id="sdReadingsCancel";
  rcancel.title="Discard unsaved readings changes"; rcancel.onclick=()=>cancelReadings();
  racts.append(add, rsave, rreset, rcancel, msgEl("sdReadingsMsg"));
  s3.appendChild(racts);
  p.appendChild(s3);

  /* 5. Specifications */
  const s5=card(5,"Specifications","sdSpecs", null);
  let overlay=m.overlay;
  if(editableHw&&d.hardware.transport==="i2c"){ overlay=el("span"); overlay.id="sdHwOverlay"; overlay.textContent=m.overlay||""; }
  s5.appendChild(kvTable([["Chip",m.model+(m.vendor?" ("+m.vendor+")":"")],["Category",m.category],["Driver protocol",String(m.protocol||"").toUpperCase()],
    ["Bus",!editableHw&&m.bus?m.bus+(m.bus_num!=null?" (bus "+m.bus_num+")":""):null],["Address",!editableHw&&m.address?m.address+(m.address_fixed?" (fixed)":""):null],["Bus speed",m.speed_khz?m.speed_khz+" kHz":null],
    ["Device-tree overlay",overlay],["Supply",m.supply_v!=null?m.supply_v+" V":null],["Depends on",(d.depends_on||[]).join(", ")||"none"],["Used by",(d.used_by||[]).join(", ")||"none"],
    ["Driver",d.driver_id||d.id],["Manifest","drivers/"+(d.driver_id||d.id)+"/manifest.json"]]));
  s5.appendChild(el("h4","sd-h4","Raw reading specs"));
  s5.appendChild(table(["Key","Label","Unit","Range","Accuracy","Resolution","Notes"], (m.readings||[]).map(r=>[r.key, r.label, r.unit||"–", r.range?r.range.join(" … "):"–", r.accuracy||"–", r.resolution||"–", r.notes||""]), "sd-spec"));
  p.appendChild(s5);

  /* 6. Runtime */
  const s6=card(6,"Runtime","sdRuntime", "runtime", "About runtime", null);
  const rt=el("div"); rt.id="sdRt"; s6.appendChild(rt);
  const f=el("div","hm-foot");
  const tr=el("button","sm","Test read"); tr.type="button"; tr.id="sdTestRead"; tr.title="Test read (acquire now)";
  const rr=el("button","sm","Restart plugin"); rr.type="button"; rr.id="sdRerun";
  const rl=el("button","sm","Reload sensord"); rl.type="button"; rl.id="sdReload";
  f.appendChild(tr); f.appendChild(rr); f.appendChild(rl); f.appendChild(msgEl("sdRtMsg")); s6.appendChild(f);
  const act=async(url,label)=>{ setMsg("sdRtMsg",label+"…","info"); const j=await api(url,"POST",{}); setMsg("sdRtMsg",j.ok?label+" OK":label+": "+(j.error||"failed"),j.ok?"ok":"bad"); setTimeout(()=>load(),1500); };
  if(savedTransport(d)==="mqtt"){
    tr.disabled=true; tr.classList.add("sd-remote-off");
    tr.title="Test read is not available for remote MQTT sensors";
  }
  tr.onclick=()=>act("/hub/drivers/"+encodeURIComponent(d.id)+"/test-read","Test read");
  rr.onclick=()=>act("/hub/sensord/rerun/"+encodeURIComponent(d.id),"Restart");
  rl.onclick=()=>act("/hub/sensord/reload","Reload");
  p.appendChild(s6);

  /* 7. RAM pool */
  const s7=card(7,"RAM pool","sdPool", "pool", "About RAM pool", d=>ABOUT.pool(d));
  const pb=el("div"); pb.id="sdPoolBody"; s7.appendChild(pb);
  p.appendChild(s7);
}

function fmtCell(v, digits){
  if(typeof v==="boolean") return v?"True":"False";
  return fmtVal(v, digits);
}
function fillLive(d){
  /* t118u: same DOM structure and classes as the Page Editor Metrics table */
  const box=$("#sdLive"); if(!box) return; box.textContent="";
  const now=Date.now()/1000;
  const rows=liveRows(d, now);
  const wrap=el("div","pe-table-wrap sd-live-wrap");
  const t=el("table","pe-table sd-live sd-readings");
  const hr=el("tr"); ["Reading ID","Tier","Value","Label & Unit","Updated",""].forEach(x=>hr.appendChild(el("th",null,x)));
  const th=el("thead"); th.appendChild(hr); t.appendChild(th);
  const tb=el("tbody");
  /* t146u: reading edits go into the draft; Save changes writes them */
  const saveItems=async(items)=>{
    if(DRAFT&&DRAFT.id===d.id) DRAFT.items=items.map(cleanItem);
    fillLive(cur()||d); markDirty();
    return true;
  };
  for(const r of rows){
    const tr=el("tr"); tr.dataset.key=r.key; tr.dataset.tier=r.kind; tr.dataset.metricTier=r.kind;
    const editable=r.kind!=="raw";
    // Reading ID
    const tdId=el("td");
    const inp=el("input"); inp.type="text"; inp.value=r.key||""; inp.placeholder="reading_id";
    inp.spellcheck=false; inp.setAttribute("autocomplete","off"); inp.setAttribute("aria-label","Reading ID");
    if(!editable){ inp.readOnly=true; inp.title="Raw Reading ID (from drivers/"+d.id+"/manifest.json, read-only)"; }
    else {
      inp.title="Reading ID: letters, digits and _ only; cannot start with a digit";
      inp.dataset.tier=r.kind;
      const mark=()=>inp.classList.toggle("bad", !RID_RE.test(inp.value.trim()));
      inp.oninput=()=>{ mark(); if(r.kind==="editing"&&EDIT&&EDIT.rows[r.idx]) EDIT.rows[r.idx].key=inp.value.trim(); };
      inp.onchange=async()=>{
        const nk=inp.value.trim();
        if(r.kind==="editing"){ if(EDIT&&EDIT.rows[r.idx]) EDIT.rows[r.idx].key=nk; mark(); return; }
        if(nk===r.key){ inp.classList.remove("bad"); return; }
        const items=(DRAFT&&DRAFT.id===d.id?DRAFT.items:itemsOf(cur()||d)).map(cleanItem);
        const taken=new Set([...(d.readings||[]).map(x=>x.key), ...items.filter((_,i)=>i!==r.idx).map(x=>x.key)]);
        if(!RID_RE.test(nk)||taken.has(nk)){ inp.classList.add("bad"); inp.title=!RID_RE.test(nk)?"Reading ID: letters, digits and _ only; cannot start with a digit":"Reading ID '"+nk+"' is already used"; return; }
        items[r.idx].key=nk;
        await saveItems(items);
      };
    }
    tdId.appendChild(inp); tr.appendChild(tdId);
    // Tier
    const tdT=el("td"); tdT.appendChild(el("span","pe-tier-pill pe-tier-"+r.kind, r.kind)); tr.appendChild(tdT);
    // Value
    const tdV=el("td");
    const unitTxt=(r.value!=null&&typeof r.value!=="boolean"&&r.unit&&String(r.unit).toLowerCase()!=="bool")?" "+r.unit:"";
    if(r.kind==="raw"){
      /* t151u: raw Value in the same read-only input box as the other read-only cells */
      const vi=el("input","sd-val sd-val-ro"); vi.type="text"; vi.readOnly=true; vi.tabIndex=-1;
      vi.value=fmtCell(r.value,r.digits)+unitTxt; vi.title="Live value (read-only)"; vi.setAttribute("aria-label","Value of "+r.key);
      tdV.appendChild(vi);
    }else{
      const empty=r.kind==="editing";
      const btn=el("button","pe-src-btn pe-derived-btn"+(empty?" is-empty":""), empty?"Write Python…":(fmtCell(r.value,r.digits)+unitTxt));
      btn.type="button"; btn.dataset.role="edit-derived";
      btn.title=(empty?"Click to write":"Click to edit")+" the Python def derive(raw) of "+(r.key||"this derived reading");
      btn.onclick=()=>openDerModal(r.kind, r.idx);
      tdV.appendChild(btn);
    }
    tr.appendChild(tdV);
    // Label & Unit (two separate inputs, like Metrics)
    const tdL=el("td");
    const lw=el("div","pe-lu");
    const il=el("input"); il.type="text"; il.value=r.label||""; il.placeholder="Label"; il.setAttribute("aria-label","Label");
    const iu=el("input","pe-unit-inp"); iu.type="text"; iu.value=r.unit||""; iu.placeholder="Unit"; iu.setAttribute("aria-label","Unit");
    if(!editable){ il.readOnly=true; iu.readOnly=true; il.title="Raw reading label (manifest, read-only)"; iu.title="Raw reading unit (manifest, read-only)"; }
    else {
      const setLocal=(k,v)=>{ if(r.kind==="editing"&&EDIT&&EDIT.rows[r.idx]) EDIT.rows[r.idx][k]=v; };
      il.oninput=()=>setLocal("label", il.value);
      iu.oninput=()=>setLocal("unit", iu.value);
      const saveLU=async()=>{
        if(r.kind!=="derived") return;
        const L=il.value.trim(), U=iu.value.trim();
        if(L===(r.label||"")&&U===(r.unit||"")) return;
        const items=itemsOf(cur()||d).map(cleanItem);
        items[r.idx].label=L; items[r.idx].unit=U;
        await saveItems(items);
      };
      il.onchange=saveLU; iu.onchange=saveLU;
    }
    lw.append(il, iu); tdL.appendChild(lw); tr.appendChild(tdL);
    tr.appendChild(el("td",null,r.kind==="editing"?"–":ago(r.age)));
    // Delete
    const tdD=el("td");
    if(editable){
      const x=el("button","sm pe-x-btn pe-del-btn","×"); x.type="button"; x.title="Delete derived reading"; x.setAttribute("aria-label","Delete derived reading "+r.key);
      x.onclick=async()=>{
        if(r.kind==="editing"){
          if(!(await confirmDelete(r.key||"(new derived reading)"))) return;
          EDIT.rows.splice(r.idx,1); fillLive(cur()||d); return;
        }
        if(!(await confirmDelete(r.key))) return;
        const items=(DRAFT&&DRAFT.id===d.id?DRAFT.items:itemsOf(cur()||d)).filter((_,i)=>i!==r.idx).map(cleanItem);
        await saveItems(items);
      };
      tdD.appendChild(x);
    }
    tr.appendChild(tdD);
    tb.appendChild(tr);
  }
  t.appendChild(tb);
  wrap.appendChild(t);
  box.appendChild(wrap);
  if(d.live&&d.live.error) box.appendChild(el("p","hm-msg hm-bad","Sensor error: "+d.live.error));
  if(!d.live) box.appendChild(el("p","hm-hint","No sample in the shared pool yet."));
}
function cleanItem(x){ return {key:x.key, label:x.label||"", unit:x.unit||"", code:x.code||NEW_CODE}; }

/* ---------------- t116u: delete confirmation ---------------- */
let CONFIRM_RES=null;
function confirmDelete(name, kind){
  const m=$("#sdConfirmModal"); if(!m) return Promise.resolve(G.confirm(kind==="sensor"?"Delete sensor "+name+"?":"Delete derived reading "+name+"?"));
  $("#sdConfirmMsg").textContent="";
  if(kind==="sensor"){
    $("#sdConfirmTitle").textContent="Delete sensor";
    $("#sdConfirmMsg").appendChild(doc().createTextNode("Delete sensor "));
    $("#sdConfirmMsg").appendChild(el("code",null,name));
    $("#sdConfirmMsg").appendChild(doc().createTextNode("? This sensor instance is removed and stops sampling. Its driver stays in the driver pool, its readings history is kept, and adding the same Sensor ID again restores its settings."));
  }else{
    $("#sdConfirmTitle").textContent="Confirm delete";
    $("#sdConfirmMsg").appendChild(doc().createTextNode("Delete derived reading "));
    $("#sdConfirmMsg").appendChild(el("code",null,name));
    $("#sdConfirmMsg").appendChild(doc().createTextNode("? It is removed when you click Save changes."));
  }
  m.hidden=false; $("#sdConfirmCancel").focus();
  return new Promise(res=>{ CONFIRM_RES=res; });
}
function closeConfirm(v){ const m=$("#sdConfirmModal"); if(m) m.hidden=true; const r=CONFIRM_RES; CONFIRM_RES=null; if(r) r(v); }

/* ---------------- t116u: derived reading modal ---------------- */
let MODAL=null;   /* {kind, idx} */
function setDerMsg(text, cls){ const o=$("#sdDerOutMsg"); if(!o) return; o.textContent=text||""; o.className="pe-validate-out"+(cls?" "+cls:""); }
function clearDerErr(){ const w=$("#sdDerCodeWrap"); if(w) w.classList.remove("pe-err-field"); const hi=$("#sdDerLineHi"); if(hi){ hi.hidden=true; } }
function highlightDerLine(lineno){
  const ta=$("#sdDerCode"), hi=$("#sdDerLineHi"), w=$("#sdDerCodeWrap");
  if(w) w.classList.add("pe-err-field");
  const n=Number(lineno)||0; if(!ta||!hi) return;
  if(n<1){ hi.hidden=true; return; }
  const cs=G.getComputedStyle?G.getComputedStyle(ta):null;
  const lh=cs?(parseFloat(cs.lineHeight)||parseFloat(cs.fontSize)*1.45):20, pt=cs?(parseFloat(cs.paddingTop)||0):8;
  hi.style.top=(pt+(n-1)*lh-ta.scrollTop)+"px"; hi.style.height=lh+"px"; hi.hidden=false;
  const top=pt+(n-1)*lh;
  if(top<ta.scrollTop||top+lh>ta.scrollTop+ta.clientHeight) ta.scrollTop=Math.max(0, top-ta.clientHeight/2);
}
function openDerModal(kind, idx){
  const d=cur(); if(!d) return;
  const it=kind==="editing"?(EDIT&&EDIT.rows[idx]):itemsOf(d)[idx];
  if(!it) return;
  MODAL={kind:kind, idx:idx};
  $("#sdDerModalTitle").textContent=kind==="editing"?"New derived reading":("Derived reading: "+it.key);
  $("#sdDerId").value=it.key||""; $("#sdDerId").classList.remove("bad");
  $("#sdDerLabel").value=it.label||""; $("#sdDerUnit").value=it.unit||"";
  $("#sdDerCode").value=it.code||NEW_CODE;
  const sel=$("#sdDerRawSel"); sel.textContent="";
  for(const r of d.readings||[]){ const o=el("option",null,r.key+(r.unit?" ("+r.unit+")":"")); o.value=r.key; sel.appendChild(o); }
  setDerMsg("", ""); clearDerErr();
  $("#sdDerModal").hidden=false;
  $("#sdDerCode").focus();
}
function closeDerModal(){ const m=$("#sdDerModal"); if(m) m.hidden=true; MODAL=null; }
async function validateDer(){
  const d=cur(); if(!d) return {ok:false};
  const key=$("#sdDerId").value.trim();
  setDerMsg("Validating…", "");
  const j=await api("/hub/drivers/"+encodeURIComponent(d.id)+"/validate-derive","POST",{code:$("#sdDerCode").value, key:key});
  if(j.ok){
    setDerMsg("return: "+(j.formatted_result!==undefined?j.formatted_result:String(j.result))+(j.sample_ts?"\n(live raw sample "+ago(Date.now()/1000-j.sample_ts)+")":"\n(no live sample yet)"), "ok");
    clearDerErr();
  }else{
    setDerMsg(j.error||"invalid code", "err");
    highlightDerLine(j.lineno);
    if(j.field==="key") $("#sdDerId").classList.add("bad");
  }
  return j;
}
async function applyDer(){
  const d=cur(); if(!d||!MODAL) return;
  const key=$("#sdDerId").value.trim();
  if(!RID_RE.test(key)){ $("#sdDerId").classList.add("bad"); setDerMsg("Reading ID '"+key+"': letters, digits and _ only; cannot start with a digit","err"); return; }
  const items=(DRAFT&&DRAFT.id===d.id?DRAFT.items:itemsOf(d)).map(cleanItem);
  const entry={key:key, label:$("#sdDerLabel").value.trim(), unit:$("#sdDerUnit").value.trim(), code:$("#sdDerCode").value};
  const others=items.filter((_,i)=>MODAL.kind==="editing"||i!==MODAL.idx).map(x=>x.key);
  if((d.readings||[]).some(x=>x.key===key)||others.includes(key)){ $("#sdDerId").classList.add("bad"); setDerMsg("Reading ID '"+key+"' is already used","err"); return; }
  if(MODAL.kind==="editing") items.push(entry); else items[MODAL.idx]=entry;
  const j=await validateDer();
  if(!j.ok) return;
  /* t146u: keep it in the draft; Save changes writes it */
  if(DRAFT&&DRAFT.id===d.id) DRAFT.items=items;
  if(MODAL.kind==="editing"&&EDIT) EDIT.rows.splice(MODAL.idx,1);
  closeDerModal();
  fillLive(cur()||d);
  markDirty();
}
function wireT116u(){
  const on=(id,ev,fn)=>{ const e=$("#"+id); if(e) e.addEventListener(ev,fn); };
  on("sdConfirmCancel","click",()=>closeConfirm(false));
  on("sdAboutClose","click",closeAbout);
  on("sdAboutOk","click",closeAbout);
  on("sdAboutModal","click",e=>{ if(e.target===$("#sdAboutModal")) closeAbout(); });
  on("sdPageAbout","click",()=>openAbout("About sensors", "page"));
  on("sdLeaveStay","click",()=>closeLeave(false));
  on("sdLeaveDiscard","click",()=>closeLeave(true));
  on("sdLeaveModal","click",e=>{ if(e.target===$("#sdLeaveModal")) closeLeave(false); });
  doc().addEventListener("click",async e=>{
    const a=e.target&&e.target.closest?e.target.closest("a[href]"):null;
    if(!a||a.id==="sdBackHome"||a.target==="_blank"||!isDirty()||LEAVE_OK) return;
    const href=a.getAttribute("href"); if(!href||href.charAt(0)==="#") return;
    e.preventDefault();
    if(await confirmLeave()) location.href=a.href;
  },true);
  G.addEventListener("beforeunload",e=>{ if(isDirty()&&!LEAVE_OK){ e.preventDefault(); e.returnValue=""; } });
  if(location.hash==="#guide") setTimeout(()=>openAbout("About sensors", "page"),300);
  on("sdConfirmOk","click",()=>closeConfirm(true));
  on("sdConfirmModal","click",e=>{ if(e.target===$("#sdConfirmModal")) closeConfirm(false); });
  on("sdDerModalClose","click",closeDerModal);
  on("sdDerCancelBtn","click",closeDerModal);
  on("sdDerModal","click",e=>{ if(e.target===$("#sdDerModal")) closeDerModal(); });
  on("sdDerInsertBtn","click",()=>{
    const k=$("#sdDerRawSel").value, ta=$("#sdDerCode"); if(!k||!ta) return;
    const sn='raw["'+k+'"]', a=ta.selectionStart!=null?ta.selectionStart:ta.value.length, b=ta.selectionEnd!=null?ta.selectionEnd:a;
    ta.value=ta.value.slice(0,a)+sn+ta.value.slice(b); ta.selectionStart=ta.selectionEnd=a+sn.length; ta.focus();
  });
  on("sdDerValidateBtn","click",()=>validateDer());
  on("sdDerApplyBtn","click",()=>applyDer());
  on("sdDerId","input",()=>$("#sdDerId").classList.toggle("bad", !RID_RE.test($("#sdDerId").value.trim())));
  on("sdDerCode","input",clearDerErr);
  on("sdDerCode","keydown",e=>{ const ta=e.target; if(e.key==="Tab"&&!e.shiftKey){ e.preventDefault(); const a=ta.selectionStart, b=ta.selectionEnd; ta.value=ta.value.slice(0,a)+"    "+ta.value.slice(b); ta.selectionStart=ta.selectionEnd=a+4; } });
  on("sdDerCode","scroll",()=>{ const hi=$("#sdDerLineHi"); if(hi&&!hi.hidden) highlightDerLine(hi.dataset.lineno); });
  doc().addEventListener("keydown",e=>{
    if((e.metaKey||e.ctrlKey)&&!e.altKey&&(e.key==="s"||e.key==="S")){
      e.preventDefault();
      const sb=$("#sdSaveBtn"), hb=$("#sdHwSave");
      const amOpen=$("#alModal");
      if(amOpen && !amOpen.hidden){ saveAlertRule(); return; }
      if(sb&&!sb.disabled) saveChanges();
      else if(hb&&!hb.disabled) saveChanges();
      return;
    }
    if(e.key==="Escape"){
      const am=$("#sdAddModal");
      const al=$("#alModal");
      const ac=$("#alConfirmModal");
      if(AL_CONFIRM) closeAlertConfirm(false);
      else if(ac && !ac.hidden) closeAlertConfirm(false);
      else if(al && !al.hidden) closeAlertModal();
      else if(LEAVE_RES) closeLeave(false);
      else if(CONFIRM_RES) closeConfirm(false);
      else if(MODAL) closeDerModal();
      else if(am&&!am.hidden) closeAdd();
      else closeAbout();
    }
  });
}

function fillRuntime(d){
  let box=$("#sdRt"); if(!box) return; box.textContent="";
  const r=d.runtime||{}, b=(d.build&&d.build.current)||{}, lv=d.live||{};
  const built=b.built_at?new Date(b.built_at*1000).toLocaleString():null;
  box.appendChild(kvTable([["C plugin",d.plugin_c+(d.plugin_exists?"":" (missing!)")],["Build",b.ok==null?"no build":(b.ok?"OK":"failed")+(built?" · built "+built:"")+(b.template?" · "+b.template:"")],
    ["sensord",d.sensord_running?"running":"not running"],["Plugin process",r.pid?"pid "+r.pid+" · "+(r.state||"?"):(r.state||"not running")],
    ["period_ms",r.period_ms],["acq_ok",r.acq_ok],["acq_err",r.acq_err],["restarts",r.restarts],["crashes",r.crashes],["last result",r.last_msg]]));
  if(d.build&&d.build.log_tail&&d.build.log_tail.length){ const lg=el("pre","sd-json sd-mono"); lg.textContent=d.build.log_tail.join("\n"); box.appendChild(el("h4","sd-h4","Plugin log (tail)")); box.appendChild(lg); }
  box=$("#sdPoolBody"); if(!box) return; box.textContent="";
  box.appendChild(kvTable([
    ["Pool file",lv.pool_file||((DATA&&DATA.sensord&&DATA.sensord.ctx_dir)||"/run/sensor_ctx")+"/"+d.id+".json"],
    ["Sample",lv.ts?new Date(lv.ts*1000).toLocaleString()+" ("+ago(Date.now()/1000-lv.ts)+") · seq "+lv.seq+" · "+lv.status:"none"],["Raw bytes",lv.raw||null]]));
  const pre=el("pre","sd-json sd-mono"); pre.id="sdPoolJson";
  pre.textContent=JSON.stringify({id:d.id, ts:lv.ts, seq:lv.seq, status:lv.status, values:lv.values, raw:lv.raw, error:lv.error||""}, null, 2);
  box.appendChild(el("h4","sd-h4","Latest pool document"));
  box.appendChild(pre);
}
/* update only the Value / Updated cells so a half-typed edit is not thrown away */
function updateLiveValues(d){
  const box=$("#sdLive"); if(!box) return;
  const rows=liveRows(d, Date.now()/1000);
  for(const r of rows){
    if(r.kind==="editing") continue;
    const tr=box.querySelector('tr[data-tier="'+r.kind+'"][data-key="'+String(r.key).replace(/"/g,'\\"')+'"]'); if(!tr) continue;
    const tds=tr.children;
    const unitTxt=(r.value!=null&&typeof r.value!=="boolean"&&r.unit&&String(r.unit).toLowerCase()!=="bool")?" "+r.unit:"";
    if(r.kind==="raw"){ const v=tds[2]&&tds[2].querySelector(".sd-val"); if(v){ const t=fmtCell(r.value,r.digits)+unitTxt; if(v.tagName==="INPUT") v.value=t; else v.textContent=t; } }
    else { const b=tds[2]&&tds[2].querySelector(".pe-derived-btn"); if(b) b.textContent=fmtCell(r.value,r.digits)+unitTxt; }
    if(tds[4]) tds[4].textContent=ago(r.age);
  }
}
function refreshLive(){
  const d=cur(); if(!d) return;
  const live=$("#sdLive"), ae=doc().activeElement;
  const editing=live&&ae&&live.contains(ae);
  if(!editing && !(DRAFT&&DRAFT.id===d.id&&isDirty())) fillLive(d);
  else updateLiveValues(d);
  fillRuntime(d);
  paintHardware();
  paintPowerAndStatus(d);
}

/* ---------------- Add sensor: two-pane driver catalog (categories | drivers) ---------------- */
const SID_RE=/^[A-Za-z_][A-Za-z0-9_]{0,38}$/;
let POOL=null, ADD_CAT=null, ADD_BUSY=false;
const CATALOG_CATS=[
  {key:"temperature", label:"Temperature", match:["temp_hum","temperature"]},
  {key:"light", label:"Light intensity", match:["light"]},
  {key:"air", label:"Air quality", match:["air_quality","air"]},
  {key:"virtual", label:"Virtual", match:["virtual","generic"]}
];
function catalogCategory(e){
  const c=String(e.category||"");
  const hit=CATALOG_CATS.find(x=>x.match.includes(c));
  return hit?hit.key:"virtual";
}
function addModal(){
  let m=$("#sdAddModal"); if(m) return m;
  m=el("div","pe-modal"); m.id="sdAddModal"; m.hidden=true; m.setAttribute("role","dialog"); m.setAttribute("aria-modal","true");
  m.setAttribute("aria-labelledby","sdAddTitle");
  const box=el("div","pe-modal-box sd-add-box");
  const hd=el("div","pe-modal-head"); const h=el("h3",null,"Add sensor"); h.id="sdAddTitle"; hd.appendChild(h);
  const x=el("button","sm pe-modal-x","×"); x.type="button"; x.setAttribute("aria-label","Close"); x.onclick=closeAdd; hd.appendChild(x);
  box.appendChild(hd);
  const split=el("div","sd-cat-split");
  const side=el("div","sd-cat-side"); side.id="sdCatList"; side.setAttribute("role","tablist"); side.setAttribute("aria-label","Categories");
  const main=el("div","sd-cat-main"); main.id="sdCatDrivers";
  split.append(side, main); box.appendChild(split);
  const foot=el("div","pe-modal-foot");
  const msg=msgEl("sdAddMsg"); foot.appendChild(msg);
  const sp=el("span","sp"); foot.appendChild(sp);
  const cancel=el("button","sm","Cancel"); cancel.type="button"; cancel.onclick=closeAdd;
  foot.appendChild(cancel); box.appendChild(foot);
  m.appendChild(box); doc().body.appendChild(m);
  m.addEventListener("click",ev=>{ if(ev.target===m) closeAdd(); });
  m.addEventListener("keydown",ev=>{ if(ev.key==="Escape") closeAdd(); });
  return m;
}
function renderCatalog(){
  const side=$("#sdCatList"), main=$("#sdCatDrivers"); if(!side||!main) return;
  side.textContent=""; main.textContent="";
  if(!ADD_CAT) ADD_CAT=CATALOG_CATS[0].key;
  for(const c of CATALOG_CATS){
    const n=(POOL||[]).filter(e=>catalogCategory(e)===c.key).length;
    const b=el("button","sd-cat-btn"+(c.key===ADD_CAT?" on":"")); b.type="button"; b.dataset.cat=c.key;
    b.setAttribute("role","tab"); b.setAttribute("aria-selected",c.key===ADD_CAT?"true":"false");
    b.appendChild(el("span","sd-cat-name",c.label));
    b.appendChild(el("span","sd-cat-count",String(n)));
    b.onclick=()=>{ ADD_CAT=c.key; renderCatalog(); };
    side.appendChild(b);
  }
  const list=(POOL||[]).filter(e=>catalogCategory(e)===ADD_CAT);
  if(!list.length){ main.appendChild(el("p","hm-hint","None")); return; }
  const grid=el("div","sd-drv-grid");
  for(const e of list){
    const card=el("button","sd-drv-card"); card.type="button"; card.dataset.driver=e.driver_id;
    card.title="Add "+e.model;
    const top=el("div","sd-drv-top");
    top.appendChild(el("b","sd-drv-model",e.model));
    top.appendChild(el("span","sd-drv-badge",PROTO_LABELS[e.transport]||String(e.transport||"").toUpperCase()));
    card.appendChild(top);
    card.onclick=()=>addFromCatalog(e.driver_id);
    grid.appendChild(card);
  }
  main.appendChild(grid);
}
async function addFromCatalog(driverId){
  if(ADD_BUSY) return;
  ADD_BUSY=true;
  setMsg("sdAddMsg","Adding…","info");
  let j;
  try{ j=await api("/hub/drivers","POST",{driver_id:driverId}); }catch(err){ j={ok:false,error:err.message}; }
  ADD_BUSY=false;
  if(!j||!j.ok){ setMsg("sdAddMsg","Not added: "+((j&&j.error)||"no answer"),"bad"); return; }
  const id=j.created;
  closeAdd();
  SEL=id; DRAFT=null; EDIT=null; DIRTY=false; HW_SERVER_ERROR=null;
  try{ history.replaceState(null,"","sensors.html?id="+encodeURIComponent(id)); }catch(err){}
  if(G.RoomSensors) G.RoomSensors.load(true);
  await load(true);
  setMsg("sdSaveMsg","Added "+id+" (off)","ok");
}
async function openAdd(){
  if(!(await confirmLeave())) return;
  const m=addModal();
  setMsg("sdAddMsg","","");
  let j;
  try{ j=await api("/hub/driver-pool"); }catch(e){ j={ok:false,error:e.message}; }
  if(!j||!j.ok){ const w=$("#sdWarn"); w.hidden=false; w.textContent="Could not load the driver pool: "+((j&&j.error)||"no answer"); return; }
  POOL=j.pool||[];
  if(!ADD_CAT) ADD_CAT=CATALOG_CATS[0].key;
  renderCatalog();
  m.hidden=false;
  const first=m.querySelector(".sd-cat-btn.on"); if(first) first.focus();
}
function closeAdd(){ const m=$("#sdAddModal"); if(m) m.hidden=true; }
function installAddButton(){
  const head=doc().querySelector(".sd-side .pe-side-head"); if(!head||$("#sdAddBtn")) return;
  const b=el("button","sm sd-add-btn","+ Add sensor"); b.type="button"; b.id="sdAddBtn"; b.title="Add a sensor from the driver pool";
  b.onclick=openAdd; head.appendChild(b);
}

/* ---------------- Stage B: compact Alerts panel ---------------- */
let ALERTS={rules:[], history:[]};
let AL_EDIT=null;      /* rule id being edited, or null for a new rule */
let AL_CONFIRM=null;
let AL_BUSY=false;
const AL_OPS=[">",">=","<","<=","==","!=","offline"];

function writeFetch(url, opts){
  const D=G.RoomIoTDom;
  if(D && typeof D.authFetch==="function") return D.authFetch(url, opts);
  return fetch(url, opts);
}
function toastMsg(msg, kind){ if(G.RoomIoTDom && G.RoomIoTDom.toast) G.RoomIoTDom.toast(msg, kind); }

async function alertReq(url, method, body){
  const opts={method:method||"GET", cache:"no-store"};
  if(body!==undefined){ opts.headers={"Content-Type":"application/json"}; opts.body=JSON.stringify(body); }
  const r=await writeFetch(url, opts);
  let j=null;
  try{ j=await r.json(); }catch(e){ j={ok:false, error:"HTTP "+r.status}; }
  if(!r.ok && j && !j.error) j.error="HTTP "+r.status;
  if(!r.ok && j) j.ok=false;
  j=j||{ok:false, error:"HTTP "+r.status};
  j._status=r.status;
  return j;
}

function condSummary(rule){
  const ref=rule.metric_ref||"";
  if(rule.op==="offline") return ref.split(".",1)[0]+" offline";
  const thr=rule.threshold==null?"":String(rule.threshold);
  return ref+" "+rule.op+" "+thr;
}

function metricChoices(){
  const out=[];
  const seen=new Set();
  const drivers=(DATA && Array.isArray(DATA.drivers))?DATA.drivers:[];
  for(const d of drivers){
    if(!d || !d.id) continue;
    if(!seen.has(d.id)){ seen.add(d.id); out.push({value:d.id, label:d.id+" (sensor)"}); }
    const keys=[];
    for(const r of d.readings||[]) if(r && r.key && r.key!=="validity") keys.push(r.key);
    for(const r of d.derived||[]) if(r && r.key) keys.push(r.key);
    for(const k of keys){
      const ref=d.id+"."+k;
      if(seen.has(ref)) continue;
      seen.add(ref);
      out.push({value:ref, label:ref});
    }
  }
  return out;
}

function fillMetricSelect(selected, offline){
  const sel=$("#alMetric"); if(!sel) return;
  const choices=metricChoices();
  if(offline && selected) selected=String(selected).split(".",1)[0];
  if(selected && !choices.some(c=>c.value===selected)){
    choices.push({value:selected, label:selected});
  }
  sel.textContent="";
  if(!choices.length){
    const o=el("option",null,"No sensors loaded"); o.value=""; sel.appendChild(o);
  }
  for(const c of choices){
    if(offline && c.value.indexOf(".")>=0) continue;
    const o=el("option",null,c.label); o.value=c.value; sel.appendChild(o);
  }
  if(selected) sel.value=selected;
  if(!sel.value && sel.options.length) sel.selectedIndex=0;
}

function syncThresholdField(){
  const op=$("#alOp"); const wrap=$("#alThrWrap"); const inp=$("#alThreshold");
  const off=op && op.value==="offline";
  if(wrap) wrap.hidden=!!off;
  if(inp) inp.disabled=!!off;
  const sel=$("#alMetric");
  const cur=sel?sel.value:"";
  fillMetricSelect(cur, off);
}

function renderAlerts(){
  const list=$("#alList"); const ev=$("#alEvents");
  if(!list || !ev) return;
  list.textContent="";
  const rules=ALERTS.rules||[];
  if(!rules.length){
    const empty=el("p","sd-alerts-empty","No alert rules.");
    list.appendChild(empty);
  }
  for(const rule of rules){
    const row=el("div","al-row"+(rule.enabled?"":" al-off"));
    row.setAttribute("role","listitem");
    row.dataset.id=rule.id;
    const main=el("div","al-main");
    main.appendChild(el("span","al-name",rule.name||rule.id));
    main.appendChild(el("span","al-cond",condSummary(rule)));
    row.appendChild(main);
    const acts=el("div","al-acts");
    const lab=el("label","al-en");
    const cb=el("input"); cb.type="checkbox"; cb.checked=!!rule.enabled;
    cb.setAttribute("aria-label","Enabled: "+(rule.name||rule.id));
    cb.addEventListener("change",()=>toggleAlert(rule, cb));
    lab.appendChild(cb);
    lab.appendChild(el("span",null,rule.enabled?"On":"Off"));
    acts.appendChild(lab);
    const test=el("button","sm","Test"); test.type="button"; test.onclick=()=>testAlert(rule);
    const edit=el("button","sm","Edit"); edit.type="button"; edit.onclick=()=>openAlertModal(rule);
    const del=el("button","sm al-del","Delete"); del.type="button"; del.onclick=()=>deleteAlert(rule);
    acts.appendChild(test); acts.appendChild(edit); acts.appendChild(del);
    row.appendChild(acts);
    list.appendChild(row);
  }
  ev.textContent="";
  const hist=(ALERTS.history||[]).slice().reverse();
  if(!hist.length){
    ev.appendChild(el("p","sd-alerts-empty","No alert events yet."));
    return;
  }
  for(const h of hist.slice(0,12)){
    const row=el("div","al-ev");
    const when=h.ts?ago(h.ts):"";
    row.appendChild(el("span","al-ev-msg",h.message||h.name||h.rule_id||"Alert"));
    if(when) row.appendChild(el("span","al-ev-when",when));
    ev.appendChild(row);
  }
}

async function loadAlerts(){
  if(!$("#alList")) return;
  try{
    const j=await alertReq("/hub/alerts","GET");
    if(!j || j.ok===false){ return; }
    ALERTS={rules:Array.isArray(j.rules)?j.rules:[], history:Array.isArray(j.history)?j.history:[]};
    renderAlerts();
  }catch(e){}
}

async function toggleAlert(rule, cb){
  const next=!!cb.checked;
  try{
    const j=await alertReq("/hub/alerts/"+encodeURIComponent(rule.id),"PUT",{enabled:next});
    if(!j || j.ok===false) throw new Error((j&&j.error)||"update failed");
    toastMsg((next?"Enabled ":"Disabled ")+(rule.name||rule.id),"ok");
    await loadAlerts();
  }catch(e){
    cb.checked=!next;
    toastMsg("Could not update rule: "+e.message,"err");
  }
}

async function testAlert(rule){
  try{
    const j=await alertReq("/hub/alerts/"+encodeURIComponent(rule.id)+"/test","POST",{});
    if(!j || j.ok===false) throw new Error((j&&j.error)||"test failed");
    if(j.dry_run) toastMsg("Test OK (dry run, no webhook).","ok");
    else if(j.delivered) toastMsg("Test webhook delivered.","ok");
    else toastMsg("Test webhook failed"+(j.error?": "+j.error:j.status?" (HTTP "+j.status+")":"."),"err");
  }catch(e){
    toastMsg("Test failed: "+e.message,"err");
  }
}

function setAlertErr(msg){
  const e=$("#alFormErr"); if(!e) return;
  e.hidden=!msg; e.textContent=msg||"";
}

function openAlertModal(rule){
  const m=$("#alModal"); if(!m) return;
  AL_EDIT=rule?rule.id:null;
  $("#alModalTitle").textContent=rule?"Edit rule":"Add rule";
  $("#alName").value=rule?(rule.name||""):"";
  $("#alOp").value=rule && AL_OPS.indexOf(rule.op)>=0?rule.op:">";
  $("#alThreshold").value=rule && rule.threshold!=null?String(rule.threshold):"";
  $("#alHyst").value=rule && rule.hysteresis!=null?String(rule.hysteresis):"0";
  $("#alCooldown").value=rule && rule.cooldown_s!=null?String(rule.cooldown_s):"1800";
  $("#alWebhook").value=rule?(rule.webhook_url||""):"";
  $("#alEnabled").checked=rule?!!rule.enabled:true;
  const off=$("#alOp").value==="offline";
  fillMetricSelect(rule?rule.metric_ref:"", off);
  syncThresholdField();
  setAlertErr("");
  m.hidden=false;
  $("#alName").focus();
}

function closeAlertModal(){
  const m=$("#alModal"); if(m) m.hidden=true;
  AL_EDIT=null;
}

function readAlertForm(){
  const name=($("#alName").value||"").trim();
  const op=$("#alOp").value;
  let metric=($("#alMetric").value||"").trim();
  if(!name) return {error:"Name is required."};
  if(!metric) return {error:"Metric is required."};
  if(AL_OPS.indexOf(op)<0) return {error:"Operator is invalid."};
  if(op==="offline") metric=metric.split(".",1)[0];
  const body={name:name, metric_ref:metric, op:op, enabled:!!$("#alEnabled").checked};
  if(op!=="offline"){
    const thr=Number($("#alThreshold").value);
    if($("#alThreshold").value==="" || !Number.isFinite(thr)) return {error:"Threshold must be a number."};
    body.threshold=thr;
  } else body.threshold=null;
  const hy=$("#alHyst").value===""?0:Number($("#alHyst").value);
  if(!Number.isFinite(hy) || hy<0) return {error:"Hysteresis must be 0 or more."};
  body.hysteresis=hy;
  const cd=$("#alCooldown").value===""?1800:Number($("#alCooldown").value);
  if(!Number.isFinite(cd) || cd<0 || Math.floor(cd)!==cd) return {error:"Cooldown must be an integer of 0 or more."};
  body.cooldown_s=cd;
  const wh=($("#alWebhook").value||"").trim();
  if(wh && !(wh.indexOf("http://")===0 || wh.indexOf("https://")===0)) return {error:"Webhook URL must start with http:// or https://."};
  body.webhook_url=wh;
  return {body:body};
}

async function saveAlertRule(){
  if(AL_BUSY) return;
  const parsed=readAlertForm();
  if(parsed.error){ setAlertErr(parsed.error); return; }
  AL_BUSY=true;
  try{
    const editing=AL_EDIT;
    const j=editing
      ? await alertReq("/hub/alerts/"+encodeURIComponent(editing),"PUT",parsed.body)
      : await alertReq("/hub/alerts","POST",parsed.body);
    if(!j || j.ok===false) throw new Error((j&&j.error)||"save failed");
    closeAlertModal();
    toastMsg(editing?"Rule saved.":"Rule added.","ok");
    await loadAlerts();
  }catch(e){
    setAlertErr(e.message||"Save failed.");
    toastMsg("Could not save rule: "+e.message,"err");
  }finally{ AL_BUSY=false; }
}

function closeAlertConfirm(v){
  const m=$("#alConfirmModal"); if(m) m.hidden=true;
  const r=AL_CONFIRM; AL_CONFIRM=null; if(r) r(v);
}

function confirmAlertDelete(name){
  const m=$("#alConfirmModal");
  if(!m) return Promise.resolve(G.confirm("Delete alert rule "+name+"?"));
  const msg=$("#alConfirmMsg");
  msg.textContent="";
  msg.appendChild(doc().createTextNode("Delete alert rule "));
  msg.appendChild(el("code",null,name));
  msg.appendChild(doc().createTextNode("?"));
  m.hidden=false;
  $("#alConfirmCancel").focus();
  return new Promise(res=>{ AL_CONFIRM=res; });
}

async function deleteAlert(rule){
  if(!(await confirmAlertDelete(rule.name||rule.id))) return;
  try{
    const j=await alertReq("/hub/alerts/"+encodeURIComponent(rule.id),"DELETE");
    if(!j || j.ok===false) throw new Error((j&&j.error)||"delete failed");
    toastMsg("Rule deleted.","ok");
    await loadAlerts();
  }catch(e){
    toastMsg("Could not delete rule: "+e.message,"err");
  }
}

function wireAlerts(){
  if(!$("#sdAlerts")) return;
  const on=(id,ev,fn)=>{ const e=$("#"+id); if(e) e.addEventListener(ev,fn); };
  on("alAddBtn","click",()=>openAlertModal(null));
  on("alModalClose","click",closeAlertModal);
  on("alCancelBtn","click",closeAlertModal);
  on("alSaveBtn","click",()=>saveAlertRule());
  on("alModal","click",e=>{ if(e.target===$("#alModal")) closeAlertModal(); });
  on("alOp","change",syncThresholdField);
  on("alConfirmCancel","click",()=>closeAlertConfirm(false));
  on("alConfirmOk","click",()=>closeAlertConfirm(true));
  on("alConfirmModal","click",e=>{ if(e.target===$("#alConfirmModal")) closeAlertConfirm(false); });
  loadAlerts();
}

function boot(){
  wireT116u();
  installAddButton();
  wireAlerts();
  load();
  if(G.RoomIoTLive){ G.RoomIoTLive.subscribe(()=>{ if(!doc().hidden) load(); },{debounceMs:600,fallbackMs:30000}); } else { TIMER=setInterval(()=>{ if(!doc().hidden) load(); },15000); }
}
if(typeof module!=="undefined") module.exports={summary, liveRows, showDict, ago, fmtVal, statusOf, itemsOf, hwCheck};
if(G.document && !(typeof module!=="undefined" && !G.document.getElementById("sdMain"))) G.document.addEventListener("DOMContentLoaded",boot);
})(typeof window!=="undefined"?window:globalThis);
