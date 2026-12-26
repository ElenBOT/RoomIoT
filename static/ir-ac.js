/* IR-AC control page (8081). Talks to /ctl/* on the same origin; never POSTs to /api. */
(function(global){
"use strict";
const R = global.RoomIoT || {};
const $ = (s, el=document) => el.querySelector(s);
const $$ = (s, el=document) => [...el.querySelectorAll(s)];
const LS = R.LS || { get:(k,d)=>d, set(){}, getJSON:(k,d)=>d, setJSON(){} };

const MODE_KEYS = ["cool","heat","dry","fan","auto"];
const FAN_KEYS = ["auto","low","mid","high"];
const DAYS = [
  {id:"mon", i:0}, {id:"tue", i:1}, {id:"wed", i:2}, {id:"thu", i:3},
  {id:"fri", i:4}, {id:"sat", i:5}, {id:"sun", i:6}
];
const SENSORS = [
  {id:"temp", unit:"°C", demo:false},
  {id:"hum", unit:"%", demo:false},
  {id:"tvoc", unit:"ppb", demo:true},
  {id:"eco2", unit:"ppm", demo:true},
  {id:"aqi", unit:"", demo:true},
  {id:"lux", unit:"lx", demo:true},
  {id:"ac_on", unit:"", demo:false},
  {id:"time", unit:"", demo:false},
  {id:"day", unit:"", demo:false},
];
const OPS = [">=","<=",">","<","==","!="];

const IR18N = {
  en:{
    dryBadge:"Dry-run",
    banner:"Dry-run only — commands are logged as if an IR frame were sent, but the emitter is not wired and GPIO is not enabled. Nothing reaches the air conditioner.",
    roomTemp:"Room temp", roomHum:"Humidity",
    acDetect:"AC detected", acDetectHint:"from sensors, may lag",
    lastSent:"Last sent", srcReal:"live", srcDemo:"demo",
    tabRemote:"Remote", tabAuto:"Auto", tabLog:"Log",
    brand:"Brand", mode:"Mode", fan:"Fan", swing:"Swing", sleep:"Sleep",
    send:"Send", sending:"Sending…", sent:"Sent",
    pending:"Not sent yet — tap Send to transmit this setting.",
    inSync:"This setting matches the last sent command.",
    oneway:"Infrared is one-way. The power button and this panel show the last command this page sent, not necessarily the real AC state. “Actual detected” is inferred from temperature and can disagree, and may lag a few minutes.",
    safetyTitle:"Compressor protection",
    safetyHint:"Applies to both the remote and automations. Min on/off reduce short cycling; cooldown is the minimum gap between IR commands.",
    minOn:"Min on", minOff:"Min off", cooldown:"Cooldown",
    minutes:"min", seconds:"s", saveSafety:"Save protection", saved:"Saved",
    rulesTitle:"Rules", rulesHint:"Write rules in the text language below. IF a sensor or a time window matches, THEN send an AC command. Higher priority wins when two rules match. Times use Asia/Taipei.",
    newRule:"New rule", loadEx:"Load templates",
    builder:"Rule editor", rName:"Name", rPri:"Priority", enabled:"Enabled",
    ifLbl:"IF (all of these)", thenLbl:"THEN", addCond:"Add condition",
    power:"Power", set:"Setpoint", hyst:"Hysteresis",
    rMinOn:"Min on", rMinOff:"Min off",
    textLbl:"Rule text",
    validate:"Check syntax", saveRule:"Save rule",
    okSyntax:"Looks good",
    simTitle:"Test against history",
    simHint:"Walk the selected window (temp/humidity are real stored readings; air/lux are the same demo series) and show when these rules would have sent a command.",
    fromLbl:"From", toLbl:"To",
    simDisabled:"Include disabled rules",
    simStartOn:"Assume the AC is already on at the start of the window",
    simSavedOnly:"Uses saved rules only — unsaved edits in the editor are ignored.",
    simRunning:"Simulating against history…",
    loading:"Loading…",
    close:"Close",
    discardConfirm:"This rule has unsaved changes. Discard them?",
    waitBtn:"Wait",
    minOnHelp:"After it turns on, stay on at least this long before an automatic off.",
    minOffHelp:"After it turns off, stay off at least this long before an automatic on.",
    coolHelp:"Minimum gap between two IR commands.",
    protectPrefix:"Compressor protection: wait ",
    waitMinSec:(m,s)=> `${m} min ${s} s more`,
    waitSec:(s)=> `${s} s more`,
    inSyncNote:"Already matches the last sent command.",

    simulate:"Simulate",
    simNone:"No fires in this window.",
    simNoneHint:"That can be correct: e.g. an off rule does nothing if the AC already starts off, and a 28 °C rule will not fire if the room never stayed that hot.",
    simSum:(n,p)=> `${n} fire(s) over ${p} points`,
    logTitle:"Activity", refresh:"Refresh",
    logHint:"Manual, rule, and schedule commands.",
    about:"About this page",
    aboutBody:"This is a control surface, not a sensor chart.",
    schedOn:"Scheduler is running in the 8081 process (every 60 s). That process is started with nohup and is not a systemd service, so it stops on reboot until 8081 is started again.",
    schedOff:"Scheduler is not running in this 8081 process.",
    acOn:"On", acOff:"Off", acUnk:"—",
    never:"Never sent",
    condSensor:"Sensor", forMin:"for (min)",
    remove:"Remove", edit:"Edit", del:"Delete",
    confirmDel:"Delete this rule?",
    safetyBlock:"Held by protection",
    cancel:"Cancel", forceSend:"Send anyway",
    safetyCooldown:"Please wait for the send cooldown to finish.",
    safetyMinOn:"The AC was only just turned on. Min-on protection is still holding.",
    safetyMinOff:"The AC was only just turned off. Min-off protection is still holding.",
    loadExOk:"Templates added (all disabled). Enable one after you review it.",
    emptyRules:"No rules yet. Use New rule or Load templates.",
    mode_cool:"Cool", mode_heat:"Heat", mode_dry:"Dry", mode_fan:"Fan", mode_auto:"Auto",
    fan_auto:"Auto", fan_low:"Low", fan_mid:"Mid", fan_high:"High",
    day_mon:"Mon", day_tue:"Tue", day_wed:"Wed", day_thu:"Thu",
    day_fri:"Fri", day_sat:"Sat", day_sun:"Sun",
    src_manual:"manual", src_rule:"rule", src_schedule:"schedule", src_test:"test", src_scheduler:"scheduler",
    deferred:"deferred",
    sensor_temp:"Temp", sensor_hum:"Humidity", sensor_tvoc:"TVOC",
    sensor_eco2:"eCO₂", sensor_aqi:"AQI", sensor_lux:"Lux",
    sensor_ac_on:"AC detected", sensor_time:"Time window", sensor_day:"Weekdays",
    pwrLastSent:"Last sent: ",
    acDetect:"Actual detected (from temperature)",
    acDetectHint:"Inferred from temperature patterns; may lag a few minutes",
    mismatchHint:"The signal may not have arrived, or the AC was turned off with its own remote (detection can lag a few minutes).",
    canSendNow:"Ready to send",
    keepEditing:"Keep editing",
    discardChanges:"Discard changes",
    discardTitle:"Unsaved changes",
    delTitle:"Delete rule",
    enabledOn:"Enabled", enabledOff:"Disabled",
    priLbl:"Priority",
    whenPrefix:"If",
    actOn:"power on", actOff:"power off",
    daysAll:"every day", daysWeekday:"Monday–Friday", daysWeekend:"Saturday–Sunday",
    weekdayPrefix:"",
    andWord:"and",
    previewLbl:"Preview",
    dryRunTest:"test",
    simTag:"",
    liveNow:"Ready to send",
    fanWith:(k)=> "fan "+(IR18N.en["fan_"+k]||k),
    swingWith:(k)=> "swing "+(k==="on"?"on":"off"),
    sleepWith:(k)=> "sleep "+(k==="on"?"on":"off"),
    forDur:(n,u)=> "for "+n+" "+u,
    minutesLong:"min", hoursLong:"h", secondsLong:"s",
    ruleTextEdited:"The rule text was edited directly. Tap Check syntax to refresh this preview.",
    coolDone:"Cooldown finished; ready to send.",
    sendTimeout:"Send timed out (the network may be slow). Tap Retry.",
    sendFail:"Send failed. Tap Retry.",
    retry:"Retry",
    cheatTitle:"Syntax cheat sheet",
    cheatBody:"rule \"Name\"\npri 10\nenabled yes\nif temp >= 28 for 10 min\nthen power on, mode cool, set 26, fan auto\nhysteresis 1\nmin-on 20 min\nmin-off 15 min\n\nConditions (join with and):\n  temp|hum|tvoc|eco2|aqi|lux  <op>  <number>  [for <n> min|h]\n  ac_on == on|off\n  time in 23:00-07:00\n  day in mon-fri            (or mon,wed,sat-sun)\n\nOperators:  >=  <=  >  <  ==  !=\n\nActions (comma-separated):\n  power on|off\n  mode cool|heat|dry|fan|auto\n  set 16-32\n  fan auto|low|mid|high\n  swing on|off\n  sleep on|off\n\nOptional lines:\n  pri <n>            higher wins when two rules match\n  enabled yes|no\n  hysteresis <n>\n  min-on / min-off <n> min\n\nExamples:\n  rule \"Too hot: turn on\"\n  if temp >= 28 for 10 min\n  then power on, mode cool, set 26, fan auto\n\n  rule \"Cool enough: turn off\"\n  if temp <= 25 for 15 min\n  then power off\n\n  rule \"Weeknight off\"\n  if time in 23:00-07:00 and day in mon-fri\n  then power off",
    newRuleText:"rule \"New rule\"\npri 10\nenabled no\nif temp >= 28 for 10 min\nthen power on, mode cool, set 26, fan auto\nhysteresis 1\nmin-on 20 min\nmin-off 15 min",
    oneRuleAtATime:"Please save one rule at a time.",
    rttMs:(ms)=> `Response ${ms} ms`,
  }
};

function lang(){ return (typeof RoomI18n!=="undefined") ? RoomI18n.lang() : "en"; }
function t(k){
  const L = IR18N[lang()] || IR18N.en;
  const v = L[k];
  return v!=null ? v : (IR18N.en[k]!=null ? IR18N.en[k] : k);
}

function syncEnabledLabel(){
  const on = !!( $("#rEn") && $("#rEn").checked );
  const txt=$("#rEnTxt");
  if(txt) txt.textContent = on ? t("enabledOn") : t("enabledOff");
  const lab=$("#rEnLab");
  if(lab) lab.classList.toggle("on", on);
}
function readEnabledFromText(text){
  const m=/\benabled\s+(yes|no|true|false|on|off|1|0)\b/i.exec(text||"");
  if(!m) return true;
  return !/^(no|false|off|0)$/i.test(m[1]);
}
function applyEnabledToText(text, enabled){
  const lines=(text||"").split(/\r?\n/);
  let found=false;
  const out=lines.map(line=>{
    if(/^\s*enabled\s+/i.test(line)){
      found=true;
      return "enabled "+(enabled?"yes":"no");
    }
    return line;
  });
  if(!found && !enabled){
    let i=0;
    while(i<out.length && (/^\s*$/.test(out[i]) || /^\s*rule\s+/i.test(out[i]) || /^\s*pri\s+/i.test(out[i]))) i++;
    out.splice(i, 0, "enabled no");
  }
  return out.join("\n");
}
function fmtWait(s){
  s = Math.max(0, Math.ceil(Number(s)||0));
  if(!s) return "";
  const m = Math.floor(s/60), r = s%60;
  if(m) return t("waitMinSec")(m, r);
  return t("waitSec")(s);
}


function fmtDurHuman(s){
  s = Number(s)||0;
  if(!s) return "";
  if(s%3600===0 && s>=3600) return t("forDur")(s/3600, t("hoursLong"));
  if(s%60===0) return t("forDur")(s/60, t("minutesLong"));
  return t("forDur")(s, t("secondsLong"));
}
function fmtDaysHuman(days){
  if(!days || !days.length || days.length===7) return t("daysAll");
  const arr=[...days].map(Number).filter(n=>n>=0&&n<=6).sort((a,b)=>a-b);
  const key=arr.join(",");
  if(key==="0,1,2,3,4") return t("daysWeekday");
  if(key==="5,6") return t("daysWeekend");
  const names=arr.map(i=>t("day_"+DAYS[i].id));
  let contig=true;
  for(let i=1;i<arr.length;i++) if(arr[i]!==arr[i-1]+1) contig=false;
  if(contig && arr.length>=3) return names[0]+"–"+names[names.length-1];
  return names.join(", ");
}
function fmtHHMM(v){
  if(typeof v==="string" && /^\d{1,2}:\d{2}$/.test(v)) return v.length===4?"0"+v:v;
  return hhmm(Number(v)||0);
}
function fmtCondHuman(c){
  if(!c) return "";
  if(c.kind==="time" || c.sensor==="time"){
    return "time "+fmtHHMM(c.t0)+"–"+fmtHHMM(c.t1);
  }
  if(c.kind==="day" || c.sensor==="day"){
    return fmtDaysHuman(c.days);
  }
  const name=t("sensor_"+(c.sensor||"temp"));
  let v=c.value;
  if(c.sensor==="ac_on") v = Number(c.value)?t("acOn"):t("acOff");
  else if(c.sensor==="temp") v = v+"°C";
  else if(c.sensor==="hum") v = v+"%";
  const opMap={">=":"≥","<=":"≤","!=":"≠","==":"="};
  const op=opMap[c.op||">="]||(c.op||">=");
  let s = name+" "+op+" "+v;
  if(c.for_s) s += " "+fmtDurHuman(c.for_s);
  return s;
}
function fmtActionHuman(a){
  a=a||{};
  const parts=[];
  if(a.power) parts.push(a.power==="on"?t("actOn"):t("actOff"));
  if(a.mode) parts.push(t("mode_"+a.mode));
  if(a.set!=null && a.set!=="") parts.push(a.set+"°C");
  if(a.fan) parts.push(typeof t("fanWith")==="function"?t("fanWith")(a.fan):(t("fan")+" "+t("fan_"+a.fan)));
  if(a.swing) parts.push(typeof t("swingWith")==="function"?t("swingWith")(a.swing):(t("swing")+" "+a.swing));
  if(a.sleep) parts.push(typeof t("sleepWith")==="function"?t("sleepWith")(a.sleep):(t("sleep")+" "+a.sleep));
  return parts.join(", ");
}
function fmtRuleSummary(rule){
  rule=rule||{};
  const pri=rule.priority!=null?rule.priority:0;
  const conds=(rule.conditions||[]).map(fmtCondHuman).filter(Boolean);
  const cond = conds.join(" "+t("andWord")+" ") || "—";
  const then=fmtActionHuman(rule.action||{});
  return t("priLbl")+" "+pri+" | "+t("whenPrefix")+" "+cond+" → "+(then||"—");
}
function stateFromSummary(sum){
  const s={}, m=String(sum||"");
  const grab=(re,k,low)=>{ const x=m.match(re); if(x) s[k]=low?x[1].toLowerCase():x[1]; };
  grab(/POWER=(\w+)/i,"power",true);
  grab(/MODE=(\w+)/i,"mode",true);
  const tset=m.match(/TEMP=([\d.]+)/i); if(tset) s.set=Number(tset[1]);
  grab(/FAN=(\w+)/i,"fan",true);
  grab(/SWING=(\w+)/i,"swing",true);
  grab(/SLEEP=(\w+)/i,"sleep",true);
  return s;
}
function fmtLogSource(e){
  const srcKey="src_"+(e.source||"manual");
  const src=t(srcKey)!==srcKey?t(srcKey):(e.source||"");
  if((e.source||"")==="test") return t("dryRunTest");
  return src;
}
function updateRulePreview(parsed){
  const el=$("#rPreview"); if(!el) return;
  if(!parsed){ el.hidden=true; return; }
  el.hidden=false;
  delete el.dataset.base;
  el.textContent = fmtRuleSummary(parsed);
}

const STATE_CACHE="irCtlCache.v1";
function saveStateCache(s){
  if(!s || !s.brand) return;
  try{
    LS.setJSON(STATE_CACHE,{
      brand:s.brand, brands:s.brands, brand_info:s.brand_info,
      last_state:s.last_state, pending_state:s.pending_state,
      last_send_ts:s.last_send_ts, safety:s.safety
    });
  }catch(_){}
}
function hydrateFromCache(){
  const s=LS.getJSON(STATE_CACHE, null);
  if(!s) return false;
  applyStateFromServer(s, true, {cache:false, snapshot:false});
  return true;
}

let modalTimer=null, modalDeadline=0, modalWhy="", onModalPrimary=null, onModalDanger=null;
function closeModal(){
  if(modalTimer){ clearInterval(modalTimer); modalTimer=null; }
  const box=$("#confirmModal");
  if(box) box.classList.remove("open");
  const d=$("#confirmForce");
  if(d){ d.hidden=false; d.classList.add("btn-danger"); }
}
function openModal(opts){
  opts=opts||{};
  closeModal();
  $("#confirmTitle").textContent = opts.title||"";
  $("#confirmMsg").textContent = opts.msg||"";
  const p=$("#confirmCancel"), d=$("#confirmForce");
  p.textContent = opts.primary||t("cancel");
  if(opts.danger){
    d.hidden=false; d.textContent=opts.danger;
    d.classList.toggle("btn-danger", opts.dangerStyle!=="plain");
  }else{ d.hidden=true; }
  onModalPrimary = opts.onPrimary || closeModal;
  onModalDanger = opts.onDanger || closeModal;
  $("#confirmModal").classList.add("open");
}
let safetyModalPhase="wait"; // "wait" | "ready"
function tickSafetyModal(){
  const remain=Math.max(0, Math.ceil((modalDeadline-Date.now())/1000));
  const map={cooldown:t("safetyCooldown"),"min-on":t("safetyMinOn"),"min-off":t("safetyMinOff")};
  const why=map[modalWhy]||modalWhy||"";
  const p=$("#confirmCancel"), d=$("#confirmForce"), msg=$("#confirmMsg");
  if(remain<=0){
    if(modalTimer){ clearInterval(modalTimer); modalTimer=null; }
    safetyModalPhase="ready";
    msg.textContent = t("coolDone");
    p.textContent = t("send");
    d.hidden=false;
    d.textContent = t("cancel");
    d.classList.remove("btn-danger");
    // Send / Cancel — Wait must never send, including if the click lands as the phase flips.
    onModalPrimary = ()=>{ closeModal(); sendState(false); };
    onModalDanger = ()=> closeModal();
    return;
  }
  safetyModalPhase="wait";
  const wait=fmtWait(remain);
  msg.textContent = (t("protectPrefix")+wait)+(wait?".":"");
  p.textContent = t("waitBtn");
  d.hidden=false;
  d.textContent = t("forceSend");
  d.classList.add("btn-danger");
  onModalPrimary = ()=> closeModal();
  onModalDanger = ()=>{
    closeModal();
    if(pendingForce){ Object.assign(pending, pendingForce.state); pendingForce=null; }
    sendState(true);
  };
}
function openSafetyModal(wait_s, detail){
  modalWhy=detail||"";
  modalDeadline=Date.now()+Math.max(0, Number(wait_s)||0)*1000;
  safetyModalPhase="wait";
  openModal({
    title:t("safetyBlock"),
    msg:"",
    primary:t("waitBtn"),
    danger:t("forceSend"),
    onPrimary:()=> closeModal(),
    onDanger:()=>{
      closeModal();
      if(pendingForce){ Object.assign(pending, pendingForce.state); pendingForce=null; }
      sendState(true);
    }
  });
  tickSafetyModal();
  if(modalTimer) clearInterval(modalTimer);
  modalTimer=setInterval(tickSafetyModal, 250);
}


function applyIrLang(){
  $$("[data-ir]").forEach(el=>{
    const k = el.dataset.ir;
    const v = t(k);
    if(typeof v === "function") return;
    if(v!=null) el.textContent = v;
  });
  try{
    document.documentElement.lang = lang();
  }catch(_){}
  const pwr = $("#pwrBtn");
  if(pwr) renderPowerLabel();
  renderSegments();
  const cheat=$("#cheatBody");
  if(cheat) cheat.textContent = t("cheatBody");
  syncEnabledLabel();
  const tips=[["minOnM","minOnHelp"],["minOffM","minOffHelp"],["coolS","coolHelp"]];
  tips.forEach(([id,k])=>{
    const el=$("#"+id), lab=el && el.closest(".safety-field") && el.closest(".safety-field").querySelector("label");
    if(lab) lab.title = t(k);
  });
  if(rulesLoaded) renderRules();
  if(lastStatePayload) renderStatus(lastStatePayload);
  if(lastLog) renderLog(lastLog);
}

const pending = { power:"off", mode:"cool", set:26, fan:"auto", swing:"off", sleep:"off" };
let lastSent = null;
let rulesLoaded = false;
let builderSavedText = "";
let brandInfo = null;
let brands = [];
let lastStatePayload = null;
let lastRules = [];
let lastLog = [];
let editingId = null;
let syncingText = false;
let pendingForce = null;

function api(path, opts){
  const o = Object.assign({headers:{}}, opts||{});
  if(o.body && typeof o.body === "object" && !(o.body instanceof FormData)){
    o.headers["Content-Type"] = "application/json";
    o.body = JSON.stringify(o.body);
  }
  return fetch(path, o).then(async r=>{
    let data = null;
    const ct = r.headers.get("Content-Type")||"";
    if(ct.includes("json")){
      try{ data = await r.json(); }catch(_){ data = null; }
    }else{
      const txt = await r.text();
      try{ data = JSON.parse(txt); }catch(_){ data = {error:txt||r.statusText}; }
    }
    data = data || {};
    data._status = r.status;
    data._ok = r.ok;
    return data;
  });
}

function fmtWhen(ts){
  if(!ts) return "—";
  const d = new Date(ts*1000);
  const p = n => String(n).padStart(2,"0");
  return `${d.getMonth()+1}/${d.getDate()} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

function statesEq(a,b){
  if(!a||!b) return false;
  return ["power","mode","set","fan","swing","sleep"].every(k=>a[k]===b[k]);
}

function renderPowerLabel(){
  const on = pending.power==="on";
  const btn = $("#pwrBtn");
  btn.classList.toggle("on", on);
  btn.classList.toggle("off", !on);
  btn.setAttribute("aria-pressed", on?"true":"false");
  $("#pwrLbl").textContent = on ? t("acOn") : t("acOff");
  const cap = $("#pwrCap");
  if(cap){
    if(!lastSent) cap.textContent = t("pwrLastSent")+"—";
    else cap.textContent = t("pwrLastSent")+(lastSent.power==="on"?t("acOn"):t("acOff"));
  }
}

function renderSetpoint(){
  $("#setNum").textContent = String(pending.set);
  const lo = brandInfo ? brandInfo.temp_min : 16;
  const hi = brandInfo ? brandInfo.temp_max : 32;
  $("#tempDn").disabled = pending.set <= lo;
  $("#tempUp").disabled = pending.set >= hi;
}

function segBtn(key, prefix, current){
  const b = document.createElement("button");
  b.type="button"; b.dataset.val=key;
  b.textContent = t(prefix+"_"+key);
  if(key===current) b.classList.add("on");
  return b;
}
function renderSegments(){
  const modes = (brandInfo && brandInfo.modes) || MODE_KEYS;
  const fans = (brandInfo && brandInfo.fans) || FAN_KEYS;
  const ms = $("#modeSeg"); ms.innerHTML="";
  modes.forEach(k=> ms.appendChild(segBtn(k,"mode",pending.mode)));
  const fs = $("#fanSeg"); fs.innerHTML=""; fs.classList.add("fans");
  fans.forEach(k=> fs.appendChild(segBtn(k,"fan",pending.fan)));
  const sw = $("#swingBtn");
  sw.classList.toggle("on", pending.swing==="on");
  sw.setAttribute("aria-pressed", pending.swing==="on"?"true":"false");
  sw.disabled = brandInfo && brandInfo.swing===false;
  const sl = $("#sleepBtn");
  sl.classList.toggle("on", pending.sleep==="on");
  sl.setAttribute("aria-pressed", pending.sleep==="on"?"true":"false");
  sl.disabled = brandInfo && brandInfo.sleep===false;
  updateSendHint();
}

function updateSendHint(){
  const dirty = !lastSent || !statesEq(pending, lastSent);
  const btn = $("#sendBtn");
  btn.classList.toggle("dirty", dirty);
  btn.disabled = !dirty;
  $("#pendingHint").textContent = dirty ? t("pending") : t("inSyncNote");
}

function renderBrands(list, selected){
  const sel = $("#brandSel");
  sel.innerHTML = "";
  (list||[]).forEach(b=>{
    const o = document.createElement("option");
    o.value = b.id;
    o.textContent = b.name;
    sel.appendChild(o);
  });
  if(selected) sel.value = selected;
}

function renderStatus(s){
  lastStatePayload = s;
  const bar = $("#nowBar");
  if(bar) bar.classList.remove("is-loading");
  const snap = s.snapshot || {};
  const num = (v,d=1)=> (v==null||v==="") ? "—" : Number(v).toFixed(d);
  $("#roomT").textContent = num(snap.temp,1);
  $("#roomH").textContent = num(snap.hum,0);
  const det = $("#acDet");
  if(snap.ac_on===1){ det.textContent=t("acOn"); det.className="on"; }
  else if(snap.ac_on===0){ det.textContent=t("acOff"); det.className="off"; }
  else { det.textContent=t("acUnk"); det.className="off"; }
  const hasDemo = snap.tvoc!=null;
  $("#demoSensors").hidden = !hasDemo;
  if(hasDemo){
    $("#dTvoc").textContent = num(snap.tvoc,0);
    $("#dEco2").textContent = num(snap.eco2,0);
    $("#dAqi").textContent = num(snap.aqi,0);
    $("#dLux").textContent = num(snap.lux,0);
  }
  const box = $("#lastSentBox");
  const st = s.last_state || lastSent;
  if(!s.last_send_ts && !st){
    box.innerHTML = `<span class="muted">${t("never")}</span>`;
  }else if(st){
    const human = fmtActionHuman(st) || "—";
    const when = s.last_send_ts ? fmtWhen(s.last_send_ts) : "";
    box.innerHTML = `<div>${escapeHtml(human)}</div>`+(when?`<div class="muted">${escapeHtml(when)}</div>`:"");
  }
  const mh = $("#mismatchHint");
  if(mh){
    const lastOn = st && st.power==="on";
    const known = snap.ac_on===0 || snap.ac_on===1;
    const disagree = !!(st && s.last_send_ts && known && (lastOn !== (snap.ac_on===1)));
    mh.hidden = !disagree;
  }
  const note = $("#schedNote");
  if(note){
    const run = s.scheduler && s.scheduler.running;
    note.textContent = run ? t("schedOn") : t("schedOff");
  }
  const safetyIds = ["minOnM","minOffM","coolS"];
  const typing = safetyIds.some(id=>{ const el=$("#"+id); return el && document.activeElement===el; });
  if(!typing && s.safety){
    $("#minOnM").value = Math.round((s.safety.min_on_s||0)/60);
    $("#minOffM").value = Math.round((s.safety.min_off_s||0)/60);
    $("#coolS").value = s.safety.cooldown_s||0;
  }
}

function applyStateFromServer(s, takePending, opts){
  opts = opts||{};
  brands = s.brands || brands;
  brandInfo = s.brand_info || brandInfo;
  renderBrands(brands, s.brand);
  lastSent = s.last_state ? Object.assign({}, s.last_state) : lastSent;
  if(takePending && s.pending_state){
    Object.assign(pending, s.pending_state);
  }
  renderPowerLabel();
  renderSetpoint();
  renderSegments();
  if(opts.snapshot===false){
    // cached first paint: keep live tiles in loading state
    const st = s.last_state;
    const box = $("#lastSentBox");
    if(box && st){
      const human = fmtActionHuman(st) || "—";
      const when = s.last_send_ts ? fmtWhen(s.last_send_ts) : "";
      box.innerHTML = `<div>${escapeHtml(human)}</div>`+(when?`<div class="muted">${escapeHtml(when)}</div>`:"");
    }
  }else{
    renderStatus(s);
  }
  if(opts.cache!==false) saveStateCache(s);
}

async function refreshState(takePending){
  const s = await api("/ctl/state");
  if(!s._ok) return s;
  applyStateFromServer(s, takePending);
  return s;
}

function flash(btn, label){
  if(!btn) return;
  const old = btn.textContent;
  btn.classList.add("okflash");
  btn.textContent = label;
  setTimeout(()=>{ btn.classList.remove("okflash"); btn.textContent=old; }, 1200);
}

const SEND_TIMEOUT_MS = 8000;
let sendGen = 0;
let sendAbort = null;

function isDebug(){
  try{ return new URLSearchParams(location.search).has("debug"); }catch(_){ return false; }
}
function lastSendResource(){
  try{
    const url = new URL("/ctl/send", location.href).href;
    const list = performance.getEntriesByType("resource").filter(e=> e.name===url || e.name.startsWith(url));
    return list.length ? list[list.length-1] : null;
  }catch(_){ return null; }
}
function logSendTiming(ph, note){
  const pre = ph.fetchStart - ph.click;
  const fetchMs = ph.response - ph.fetchStart;
  const renderMs = ph.render - ph.response;
  const total = ph.render - ph.click;
  const rtt = $("#sendRtt");
  if(rtt){
    rtt.hidden = false;
    const fn = t("rttMs");
    rtt.textContent = (typeof fn==="function") ? fn(Math.round(fetchMs)) : ("Response "+Math.round(fetchMs)+" ms");
  }
  let resLine = "";
  const re = lastSendResource();
  if(re){
    const ttfb = re.responseStart && re.requestStart ? (re.responseStart-re.requestStart) : (re.responseStart-re.fetchStart);
    resLine = `resource: start→ttfb ${ttfb.toFixed(1)} ms, transfer ${(re.responseEnd-re.responseStart).toFixed(1)} ms, total ${re.duration.toFixed(1)} ms`;
  }
  const line = `click→fetch ${pre.toFixed(1)} ms | fetch ${fetchMs.toFixed(1)} ms | render ${renderMs.toFixed(1)} ms | total ${total.toFixed(0)} ms`;
  console.log("[ir-send]", line, resLine||"", note||"", ph);
  const dbg = $("#sendDebug");
  if(dbg && isDebug()){
    dbg.hidden = false;
    dbg.textContent = [line, resLine, note].filter(Boolean).join("\n");
  }
}

function restoreSendButton(){
  const btn=$("#sendBtn");
  if(!btn) return;
  btn.textContent = t("send");
  updateSendHint();
}

async function sendState(force, extra, marks){
  // No await before fetch: abort() is synchronous, and there is no debounce,
  // confirm(), rAF chain, pending /ctl/state wait, or minimum spinner delay.
  const ph = Object.assign({click: performance.now()}, marks||{});
  const btn = $("#sendBtn");
  const myGen = ++sendGen;
  if(sendAbort){
    try{ sendAbort.abort(); }catch(_){}
  }
  const ac = new AbortController();
  sendAbort = ac;
  const timer = setTimeout(()=>{ try{ ac.abort(); }catch(_){} }, SEND_TIMEOUT_MS);
  btn.disabled = true;
  btn.textContent = t("sending");
  const body = {state: pending, force: !!force, source:"manual"};
  if(extra) Object.assign(body, extra);
  let res;
  ph.fetchStart = performance.now();
  try{
    res = await api("/ctl/send", {method:"POST", body, signal: ac.signal, cache:"no-store"});
  }catch(e){
    clearTimeout(timer);
    ph.response = performance.now();
    if(myGen!==sendGen) return { _ok:false, _stale:true };
    const timed = (e && e.name==="AbortError") || ac.signal.aborted;
    $("#pendingHint").textContent = timed ? t("sendTimeout") : t("sendFail");
    btn.disabled = false;
    btn.textContent = t("retry");
    ph.render = performance.now();
    logSendTiming(ph, timed?"timeout/abort":"network error");
    return { _ok:false, _timeout:!!timed, error: timed?"timeout":"network" };
  }
  clearTimeout(timer);
  ph.response = performance.now();
  if(myGen!==sendGen) return Object.assign(res||{}, {_stale:true});
  if(res._status===409 && res.error==="safety"){
    pendingForce = {state: Object.assign({}, pending)};
    restoreSendButton();
    openSafetyModal(res.wait_s, res.detail);
    ph.render = performance.now();
    logSendTiming(ph, "409 safety wait_s="+res.wait_s);
    return res;
  }
  if(!res._ok){
    $("#pendingHint").textContent = res.error || t("sendFail");
    btn.disabled = false;
    btn.textContent = t("retry");
    ph.render = performance.now();
    logSendTiming(ph, "error "+(res.error||res._status));
    return res;
  }
  applyStateFromServer(res, true);
  restoreSendButton();
  flash(btn, t("sent"));
  ph.render = performance.now();
  logSendTiming(ph, "ok");
  refreshLog();
  return res;
}

function clampSet(v){
  const lo = brandInfo ? brandInfo.temp_min : 16;
  const hi = brandInfo ? brandInfo.temp_max : 32;
  return Math.max(lo, Math.min(hi, v|0));
}

/* ---------- rules / builder ---------- */
/* visual condition-row builder removed in t25u; editor is text-only */

function fmtDays(days){
  if(!days || days.length===7) return "daily";
  const names=DAYS.map(d=>d.id);
  const have=new Set(days);
  // compress
  const parts=[];
  let i=0;
  const arr=[...days].sort((a,b)=>a-b);
  while(i<arr.length){
    let j=i;
    while(j+1<arr.length && arr[j+1]===arr[j]+1) j++;
    if(j-i>=2) parts.push(names[arr[i]]+"-"+names[arr[j]]);
    else for(let k=i;k<=j;k++) parts.push(names[arr[k]]);
    i=j+1;
  }
  return parts.join(",");
}
function hhmm(m){ const p=n=>String(n).padStart(2,"0"); m=((m%1440)+1440)%1440; return p(Math.floor(m/60))+":"+p(m%60); }
function fmtDur(s){ if(!s) return "0 min"; if(s%3600===0 && s>=3600) return (s/3600)+" h"; if(s%60===0) return (s/60)+" min"; return s+" s"; }

function builderDirty(){
  const card = $("#builderCard");
  if(!card || card.hidden) return false;
  return (editorText()).trim() !== (builderSavedText||"").trim();
}
function editorText(){
  return ($("#rText") && $("#rText").value) || "";
}
function closeBuilder(){
  editingId = null;
  builderSavedText = "";
  $("#builderCard").hidden = true;
}
function requestCloseBuilder(){
  if(!builderDirty()){ closeBuilder(); return; }
  openModal({
    title:t("discardTitle"),
    msg:t("discardConfirm"),
    primary:t("keepEditing"),
    danger:t("discardChanges"),
    onPrimary:()=> closeModal(),
    onDanger:()=>{ closeModal(); closeBuilder(); }
  });
}

function fillEditor(rule, text, id){
  editingId = id||null;
  syncingText = true;
  let body = (text && String(text).trim()) ? text : (t("newRuleText")||"");
  if(rule && "enabled" in rule){
    body = applyEnabledToText(body, rule.enabled!==false);
    if($("#rEn")) $("#rEn").checked = rule.enabled!==false;
  }else if($("#rEn")){
    $("#rEn").checked = readEnabledFromText(body);
  }
  syncEnabledLabel();
  if($("#rText")) $("#rText").value = body;
  if($("#rErr")){ $("#rErr").hidden = true; $("#rErr").style.color=""; $("#rErr").textContent=""; }
  syncingText = false;
  if(rule && (rule.conditions||rule.action||rule.name)) updateRulePreview(rule);
  else { const el=$("#rPreview"); if(el) el.hidden=true; }
  builderSavedText = editorText();
  $("#builderCard").hidden = false;
  $("#builderCard").scrollIntoView({behavior:"smooth", block:"nearest"});
  const ta=$("#rText"); if(ta) ta.focus();
}

function openNewRule(){
  fillEditor({name:"New rule", priority:10, enabled:false, conditions:[], action:{}}, t("newRuleText"), null);
}

function renderRules(rows){
  if(rows){ lastRules = rows; rulesLoaded = true; }
  const ul = $("#ruleList");
  if(!ul) return;
  ul.innerHTML="";
  if(!rulesLoaded){
    const li=document.createElement("li");
    li.className="loading-row";
    li.innerHTML = `<span class="spin" aria-hidden="true"></span><span>${t("loading")}</span>`;
    ul.appendChild(li);
    return;
  }
  if(!lastRules.length){
    const li=document.createElement("li");
    li.className="empty-row";
    li.innerHTML = `<span>${t("emptyRules")}</span>`;
    ul.appendChild(li);
    return;
  }
  lastRules.forEach(r=>{
    const li=document.createElement("li");
    const parsed=r.parsed||{};
    const lab=document.createElement("label");
    lab.className="sw"+(r.enabled?" on":"");
    lab.title=t("enabled");
    const tog=document.createElement("input");
    tog.type="checkbox"; tog.checked=!!r.enabled;
    tog.setAttribute("aria-label", r.enabled?t("enabledOn"):t("enabledOff"));
    const track=document.createElement("span"); track.className="sw-track"; track.setAttribute("aria-hidden","true");
    const txt=document.createElement("span"); txt.className="sw-txt"; txt.textContent=r.enabled?t("enabledOn"):t("enabledOff");
    tog.addEventListener("change", async ()=>{
      lab.classList.toggle("on", tog.checked);
      txt.textContent = tog.checked?t("enabledOn"):t("enabledOff");
      tog.setAttribute("aria-label", tog.checked?t("enabledOn"):t("enabledOff"));
      await api(`/ctl/rules/${r.id}/enable`, {method:"POST", body:{enabled:tog.checked}});
      refreshRules();
    });
    lab.appendChild(tog); lab.appendChild(track); lab.appendChild(txt);
    const mid=document.createElement("div");
    const summary = (parsed && (parsed.conditions||parsed.action)) ? fmtRuleSummary(Object.assign({priority:r.priority,name:r.name}, parsed)) : fmtRuleSummary({priority:r.priority,name:r.name,conditions:[],action:{}});
    mid.innerHTML = `<div class="nm">${escapeHtml(r.name)}</div>
      <div class="meta">${escapeHtml(summary)}</div>`;
    const ops=document.createElement("div"); ops.className="ops";
    const ed=document.createElement("button"); ed.type="button"; ed.className="sm"; ed.textContent=t("edit");
    ed.addEventListener("click", ()=> fillEditor(parsed, r.text, r.id));
    const del=document.createElement("button"); del.type="button"; del.className="sm"; del.textContent=t("del");
    del.addEventListener("click", ()=>{
      openModal({
        title:t("delTitle"),
        msg:t("confirmDel"),
        primary:t("cancel"),
        danger:t("del"),
        onPrimary:()=> closeModal(),
        onDanger: async ()=>{
          closeModal();
          await api(`/ctl/rules/${r.id}`, {method:"DELETE"});
          if(editingId===r.id) closeBuilder();
          refreshRules();
        }
      });
    });
    ops.appendChild(ed); ops.appendChild(del);
    li.appendChild(lab); li.appendChild(mid); li.appendChild(ops);
    ul.appendChild(li);
  });
}
function escapeHtml(s){
  return String(s||"").replace(/[&<>"']/g, c=>({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]));
}
async function refreshRules(){
  const r = await api("/ctl/rules");
  if(r._ok) renderRules(r.rules||[]);
}

async function validateAndMaybeFill(save){
  const en = !!( $("#rEn") && $("#rEn").checked );
  if($("#rText")) $("#rText").value = applyEnabledToText(editorText(), en);
  const text = editorText();
  const v = await api("/ctl/rules/validate", {method:"POST", body:{text}});
  const err = $("#rErr");
  if(!v.ok){
    err.hidden=false;
    err.style.color="var(--bad)";
    err.textContent = (v.line?`L${v.line}: `:"") + (v.error||"error");
    return null;
  }
  err.hidden=false;
  err.style.color="var(--good)";
  err.textContent = t("okSyntax");
  setTimeout(()=>{ if(err.textContent===t("okSyntax")) err.hidden=true; err.style.color=""; }, 1500);
  const rule = (v.rules&&v.rules[0]) || null;
  if(rule && v.text){
    syncingText=true; $("#rText").value=v.rules.length===1? (rule && renderLocal(rule) || v.text.split("\n\n")[0]) : $("#rText").value;
    // use server canonical if single rule
    if(v.rules.length===1){ $("#rText").value = canonicalFrom(rule); }
    syncingText=false;
  }
  if(rule) updateRulePreview(rule);
  if(save){
    if(v.rules.length!==1){
      err.hidden=false; err.style.color="var(--bad)";
      err.textContent = t("oneRuleAtATime");
      return null;
    }
    const body={text: $("#rText").value};
    const path = editingId? `/ctl/rules/${editingId}` : "/ctl/rules";
    const method = editingId? "PUT":"POST";
    const res = await api(path, {method, body});
    if(!res._ok){
      err.hidden=false; err.style.color="var(--bad)";
      err.textContent=(res.line?`L${res.line}: `:"")+(res.error||"error");
      return null;
    }
    const saved = res.rule || (res.rules&&res.rules[0]);
    if(saved) editingId = saved.id;
    builderSavedText = $("#rText").value || "";
    flash($("#rSave"), t("saved"));
    refreshRules();
  }
  return v;
}
function canonicalFrom(rule){
  // server already returned parsed; compose is enough if we refill
  return $("#rText").value;
}
function renderLocal(){ return $("#rText").value; }

async function loadTemplates(){
  const ex = await api("/ctl/rules/examples");
  if(!ex._ok || !ex.text) return;
  const res = await api("/ctl/rules", {method:"POST", body:{text:ex.text}});
  const errBox = $("#rErr");
  if(!res._ok){
    alert(res.error||"error");
    return;
  }
  await refreshRules();
  flash($("#loadEx"), t("loadExOk"));
}

function renderLog(rows){
  lastLog = rows||lastLog;
  const ul=$("#cmdLog");
  ul.innerHTML="";
  if(!lastLog.length){
    const li=document.createElement("li");
    li.innerHTML=`<span class="cmd">—</span>`;
    ul.appendChild(li);
    return;
  }
  lastLog.forEach(e=>{
    const li=document.createElement("li");
    const st = (e.payload && e.payload.state) || (e.state) || stateFromSummary(e.summary);
    const human = fmtActionHuman(st) || e.summary || "—";
    const src = fmtLogSource(e);
    const res = e.result && e.result!=="dry-run" && e.result!=="ok" ? " · "+e.result : "";
    const raw = e.summary && e.summary!==human ? e.summary : "";
    li.innerHTML = `<span class="cmd">${escapeHtml(human)}</span>
      <span class="src">${escapeHtml(src)}${escapeHtml(res)}</span>
      <span class="when">${fmtWhen(e.ts)}</span>`+(raw?`<span class="raw">${escapeHtml(raw)}</span>`:"");
    ul.appendChild(li);
  });
}
async function refreshLog(){
  const r = await api("/ctl/log?limit=80");
  if(r._ok) renderLog(r.log||[]);
}

function normalizeTab(name){
  return (name==="auto"||name==="log") ? name : "remote";
}
function setTab(name, opts){
  opts = opts||{};
  name = normalizeTab(name);
  try{ document.documentElement.setAttribute("data-ir-tab", name); }catch(_){}
  $$(".ir-tab").forEach(b=>{
    const on=b.dataset.tab===name;
    b.classList.toggle("on", on);
    b.setAttribute("aria-selected", on?"true":"false");
  });
  ["remote","auto","log"].forEach(n=>{
    const el=$("#tab-"+n);
    if(el) el.hidden = n!==name;
  });
  try{ LS.set("irTab", name); }catch(_){}
  if(opts.silent) return;
  if(name==="log") refreshLog();
  if(name==="auto") refreshRules();
}
function syncTabFromStorage(){
  let saved="remote";
  try{ saved = document.documentElement.getAttribute("data-ir-tab") || LS.get("irTab","remote"); }catch(_){}
  setTab(saved, {silent:true});
}

function bind(){
  $$(".ir-tab").forEach(b=> b.addEventListener("click", ()=> setTab(b.dataset.tab)));
  $("#pwrBtn").addEventListener("click", ()=>{
    const click = performance.now();
    pending.power = pending.power==="on"?"off":"on";
    renderPowerLabel(); updateSendHint();
    sendState(false, null, {click});
  });
  $("#tempDn").addEventListener("click", ()=>{ pending.set=clampSet(pending.set-1); renderSetpoint(); updateSendHint(); });
  $("#tempUp").addEventListener("click", ()=>{ pending.set=clampSet(pending.set+1); renderSetpoint(); updateSendHint(); });
  $("#modeSeg").addEventListener("click", e=>{
    const b=e.target.closest("button"); if(!b) return;
    pending.mode=b.dataset.val; renderSegments();
  });
  $("#fanSeg").addEventListener("click", e=>{
    const b=e.target.closest("button"); if(!b) return;
    pending.fan=b.dataset.val; renderSegments();
  });
  $("#swingBtn").addEventListener("click", ()=>{ pending.swing=pending.swing==="on"?"off":"on"; renderSegments(); });
  $("#sleepBtn").addEventListener("click", ()=>{ pending.sleep=pending.sleep==="on"?"off":"on"; renderSegments(); });
  $("#sendBtn").addEventListener("click", ()=> sendState(false, null, {click: performance.now()}));
  $("#brandSel").addEventListener("change", async ()=>{
    const s = await api("/ctl/state", {method:"POST", body:{brand:$("#brandSel").value}});
    if(s._ok) applyStateFromServer(s, true);
  });
  if($("#saveSafety")) $("#saveSafety").addEventListener("click", async ()=>{
    const safety={
      min_on_s: (Number($("#minOnM").value)||0)*60,
      min_off_s: (Number($("#minOffM").value)||0)*60,
      cooldown_s: Number($("#coolS").value)||0,
    };
    const s=await api("/ctl/state",{method:"POST", body:{safety}});
    if(s._ok){ applyStateFromServer(s,false); flash($("#saveSafety"), t("saved")); }
  });
  $("#newRule").addEventListener("click", openNewRule);
  $("#loadEx").addEventListener("click", loadTemplates);
  $("#closeBuilder").addEventListener("click", requestCloseBuilder);
  if($("#rEn")) $("#rEn").addEventListener("change", ()=>{
    syncEnabledLabel();
    if(syncingText) return;
    if($("#rText")) $("#rText").value = applyEnabledToText(editorText(), $("#rEn").checked);
  });
  $("#rText").addEventListener("input", ()=>{
    if(syncingText) return;
    if($("#rEn")) $("#rEn").checked = readEnabledFromText(editorText());
    syncEnabledLabel();
    const el=$("#rPreview");
    if(!el || el.hidden) return;
    if(!el.dataset.base) el.dataset.base = el.textContent;
    el.textContent = el.dataset.base + " — " + t("ruleTextEdited");
  });
  $("#rValidate").addEventListener("click", ()=> validateAndMaybeFill(false));
  $("#rSave").addEventListener("click", ()=> validateAndMaybeFill(true));
  $("#logRefresh").addEventListener("click", refreshLog);
  $("#confirmCancel").addEventListener("click", ()=> (onModalPrimary||closeModal)());
  $("#confirmScrim").addEventListener("click", ()=> (onModalPrimary||closeModal)());
  $("#confirmForce").addEventListener("click", ()=> (onModalDanger||closeModal)());
  document.addEventListener("keydown", e=>{
    if(e.key!=="Escape") return;
    if($("#confirmModal").classList.contains("open")){
      (onModalPrimary||closeModal)();
      return;
    }
    if($("#builderCard") && !$("#builderCard").hidden) requestCloseBuilder();
  });
}

function boot(){
  try{ hydrateFromCache(); }catch(_){}
  applyIrLang();
  bind();
  setTab(LS.get("irTab","remote"));
  refreshState(true).then(()=>{$("#dot")&&($("#dot").className="ok");});
  refreshRules();
  refreshLog();
  setInterval(()=> refreshState(false), 30000);
  window.addEventListener("pageshow", ()=> syncTabFromStorage());
  if(isDebug()){
    const dbg=$("#sendDebug");
    if(dbg){ dbg.hidden=false; dbg.textContent="debug on — send a command to see timing phases"; }
  }
  if(typeof R==="object"){
    global._onLang = applyIrLang;
  }
}

if(document.readyState==="loading") document.addEventListener("DOMContentLoaded", boot);
else boot();
})(window);
