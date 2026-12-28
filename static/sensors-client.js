/* Browser side of sensor definitions & history series (backed by /hub/drivers*).
   - Sensor metadata is loaded from GET /hub/drivers and cached in localStorage.
   - History series are fetched from GET /hub/drivers/<id>/series?from&to&step&tz and cached
     per sensor in a table keyed by step-aligned time.
   - Extra real sensors add values "<id>.<key>" to RoomNav.VALUES so user pages and downloads
     can pick them.
   No eval; definition text is only ever put in the page with textContent. */
(function(G){
"use strict";
const CACHE="hubSensors_v1";
const BUILTIN_SRC={light:"bh1750", air:"ens160", temp:"aht20"};
const DEVICE_SENSOR={temp:"aht20", light:"bh1750", air:"ens160", ac:"ir-led", rf433:"rf433"};
const CAT_TO_TYPE={temp_hum:"temp_hum", light:"light", air:"air"};
const MAX_POINTS=30000, MAX_TOTAL=200000;
let DEFS=null, LOADING=null;
const TABLES={};      // defId -> {keys, rows: Map(t -> [v...]), hi}
const listeners=[];

function lsGet(){ try{ const j=JSON.parse(localStorage.getItem(CACHE)||"null"); return Array.isArray(j)?j:null; }catch(e){ return null; } }
function slim(d){ return {id:d.id,name:d.name,model:d.model,vendor:d.vendor,kind:d.kind||"sensor",device_type:d.device_type||"generic",mode:d.mode||"real",
  builtin:!!d.builtin,script_builtin:!!d.script_builtin,sampling:d.sampling,values:d.values,protocol:{type:d.protocol&&d.protocol.type}}; }
function driverToDef(d){
  const vals=[];
  for(const r of (d.readings||[])){
    vals.push({key:r.key,label:r.label||r.key,unit:r.unit||"",decimals:r.digits!=null?r.digits:1,color:r.color||"#5b6b7a",kind:"raw"});
  }
  for(const dv of (d.derived||[])){
    vals.push({key:dv.key,label:dv.label||dv.key,unit:dv.unit||"",decimals:dv.digits!=null?dv.digits:1,color:dv.color||"#5b6b7a",kind:"derived",text:dv.type==="text"});
  }
  return {
    id:d.id, name:d.name, model:d.model, vendor:d.vendor, kind:"sensor",
    device_type:CAT_TO_TYPE[d.category]||"generic", mode:"real",
    builtin:true, script_builtin:false, sampling:d.sampling, values:vals,
    protocol:{type:(d.manifest&&d.manifest.protocol)||d.driver_transport||""},
  };
}
DEFS=lsGet();
function tz(){ return -new Date().getTimezoneOffset(); }
function defs(){ return DEFS||[]; }
function get(id){ return defs().find(d=>d.id===id)||null; }
function setDefs(list){
  DEFS=list.map(slim);
  try{ localStorage.setItem(CACHE, JSON.stringify(DEFS)); }catch(e){}
  extendCatalog();
  listeners.forEach(f=>{ try{ f(DEFS); }catch(e){} });
}
async function load(force){
  if(LOADING && !force) return LOADING;
  LOADING=(async()=>{
    try{ const r=await fetch("/hub/drivers",{cache:"no-store"}); if(!r.ok) throw new Error("HTTP "+r.status);
      const j=await r.json(); const list=(j.drivers||[]).map(driverToDef); setDefs(list); return j; }
    catch(e){ return null; }
  })();
  return LOADING;
}
/* which definition + value key produces a page value key */
function mapKey(k){
  const V=(G.RoomNav&&G.RoomNav.VALUES)||{}, v=V[k];
  if(k.indexOf(".")>0){ const i=k.indexOf("."); return {def:k.slice(0,i), key:k.slice(i+1)}; }
  if(v && BUILTIN_SRC[v.src] && v.src!=="temp") return {def:BUILTIN_SRC[v.src], key:k};
  return null;
}
function defForDevice(dev){ return dev ? (dev.sensor||DEVICE_SENSOR[dev.id]||null) : null; }
/* real = read by its C plugin in sensord or MQTT; values come from stored history */
const REAL_BUILTIN=["aht20","aht21","bh1750","ens160"];
function isRealDef(id){ const d=get(id); return d ? d.mode==="real" : REAL_BUILTIN.includes(id); }
function mirrorOk(id){ if(isRealDef(id)) return false; const d=get(id); return !!d && d.builtin && d.script_builtin && d.mode==="simulated"; }
function table(id){ return TABLES[id]||(TABLES[id]={keys:null, rows:new Map(), hi:0}); }
function stepOf(id){ const d=get(id); const s=d&&d.sampling&&+d.sampling.interval_s; return s>0?s:60; }
async function fetchSeries(id, from, to, step, opt){
  opt=opt||{};
  step=Math.max(1,Math.round(step));
  const a=Math.ceil(from/step)*step, n=Math.floor((to-a)/step)+1;
  if(n>MAX_TOTAL) throw new Error("too many points ("+n+")");
  const T=table(id);
  const chunk=MAX_POINTS*step;
  for(let s=a; s<=to; s+=chunk){
    const e=Math.min(to, s+chunk-step);
    let skip=true; for(let t=s;t<=e;t+=step){ if(!T.rows.has(t)){ skip=false; break; } }
    if(skip) continue;
    const ctl=typeof AbortController!=="undefined"?new AbortController():null;
    const timer=ctl&&opt.timeout?setTimeout(()=>ctl.abort(),opt.timeout):null;
    try{
      const r=await fetch("/hub/drivers/"+encodeURIComponent(id)+"/series?from="+s+"&to="+e+"&step="+step+"&tz="+tz(),{cache:"no-store",signal:ctl?ctl.signal:undefined});
      const j=await r.json().catch(()=>({ok:false,error:"HTTP "+r.status}));
      if(!r.ok||!j.ok) throw new Error(j.error||("HTTP "+r.status));
      T.keys=j.keys;
      for(const row of j.rows){ T.rows.set(row[0], row.slice(1)); if(row[0]>T.hi) T.hi=row[0]; }
    } finally { if(timer) clearTimeout(timer); }
  }
  return true;
}
/* value of key at time t from the definition table (time floored to the step the table was
   filled with). undefined = not fetched. */
function value(id, key, t, step){
  const T=TABLES[id]; if(!T||!T.keys) return undefined;
  const i=T.keys.indexOf(key); if(i<0) return undefined;
  step=step||stepOf(id);
  const a=t-(((t%step)+step)%step);
  const row=T.rows.get(t)||T.rows.get(a);
  return row?row[i]:undefined;
}
/* fill tables for page value keys over [from, to] (download, user pages) */
async function prefetchKeys(keys, from, to, step, opt){
  const by={};
  for(const k of keys){ const m=mapKey(k); if(m) by[m.def]=1; }
  const res={ok:true, failed:[]};
  for(const id of Object.keys(by)){
    const st=Math.max(step||stepOf(id), stepOf(id));
    try{ await fetchSeries(id, from, to, st, opt); }catch(e){ res.ok=false; res.failed.push({id, error:e.message}); }
  }
  return res;
}
/* keep a definition's table filled up to "now" (Light / Air live view) */
const LIVE={};
function live(id, step){
  if(LIVE[id]) return;
  const tick=async()=>{ const now=Math.floor(Date.now()/1000); const T=table(id); const from=T.hi?T.hi+step:now-now%step;
    if(from<=now) try{ await fetchSeries(id, from, now, step, {timeout:10000}); }catch(e){} };
  LIVE[id]=setInterval(tick, 15000);
}
/* Light / Air page: prefetch the 8-day window the page draws. Resolves {ok, via} */
async function preparePage(page, devId){
  const N=G.RoomNav;
  let dev=null; try{ dev=N?N.deviceFor(N.registry(), N.current()):null; }catch(e){}
  const id=defForDevice(dev)||(page==="light"?"bh1750":"ens160");
  await Promise.race([load(), new Promise(r=>setTimeout(r,2500))]);
  const step=isRealDef(id)?stepOf(id):(N&&N.simStep?N.simStep(page):stepOf(id));
  const now=Math.floor(Date.now()/1000), t1=now-now%step, t0=t1-8*86400;
  try{ await fetchSeries(id, t0, t1, step, {timeout:15000}); live(id, step); return {ok:true, id, step, via:"definition"}; }
  catch(e){ live(id, step); return {ok:false, id, step, via:mirrorOk(id)?"mirror":"none", error:e.message}; }
}
/* every simulated / real definition that is not a built-in device's own sensor → extra values "<def id>.<key>"
   for user pages / downloads */
function extendCatalog(){
  const N=G.RoomNav; if(!N||!N.VALUES) return;
  for(const k of Object.keys(N.VALUES)) if(N.VALUES[k]&&N.VALUES[k].fromDef) delete N.VALUES[k];
  for(const d of defs()){
    if(Object.values(BUILTIN_SRC).includes(d.id)||d.kind!=="sensor"||(d.mode!=="simulated"&&d.mode!=="real")) continue;
    for(const v of d.values||[]){
      N.VALUES[d.id+"."+v.key]={src:d.id, unit:v.unit||"", digits:v.decimals!=null?v.decimals:1, color:v.color||"#5b6b7a",
        col:(d.id+"_"+v.key).replace(/[^a-z0-9_]/gi,"_"), label:{en:d.name+" · "+(v.label||v.key)}, fromDef:true, text:!!v.text};
    }
  }
}
async function valuesNow(){
  try{
    const r=await fetch("/hub/drivers",{cache:"no-store"});
    if(!r.ok) throw 0;
    const j=await r.json();
    const out={};
    for(const d of (j.drivers||[])){
      const vals=Object.assign({}, (d.live&&d.live.values)||{});
      if(d.computed){
        for(const k of Object.keys(d.computed)){
          const c=d.computed[k];
          if(c && c.value!=null) vals[k]=c.value;
        }
      }
      out[d.id]={t:(d.live&&d.live.ts)||0, values:vals};
    }
    return out;
  } catch(e){ return null; }
}
const api={load, defs, get, setDefs, tz, mapKey, defForDevice, mirrorOk, isRealDef, fetchSeries, value, prefetchKeys, preparePage,
  extendCatalog, valuesNow, live, stepOf, onChange:f=>listeners.push(f), _tables:TABLES, DEVICE_SENSOR, BUILTIN_SRC};
G.RoomSensors=api;
if(G.RoomNav) extendCatalog();
if(typeof module!=="undefined") module.exports=api;
})(typeof window!=="undefined"?window:globalThis);
