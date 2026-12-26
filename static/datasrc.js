/* t53u: one place that turns "values + time range" into rows, for user pages (page.js)
   and the Home download. t79u: temp / hum / feels_like come from /api/history (AHT20) and
   lux / eco2 / tvoc / aqi from /hub/sensors/<id>/series - both the stored sensord history.
   A simulated definition (if any) is still marked as simulated in every output. Nothing here writes or deletes anything. */
(function(G){
"use strict";
const VAL=()=> (G.RoomNav&&G.RoomNav.VALUES)||{};
const MAX_ROWS=500000;

/* fromApi: temp / hum / feels_like come from /api/history (t88u: the AHT20, served from the sensord history).
   isReal: measured, i.e. fromApi or a reading of a real sensor definition (stored sensord history). */
function fromApi(key){ const v=VAL()[key]; return !!v && v.src==="temp"; }
function isReal(key){ if(fromApi(key)) return true; const S=G.RoomSensors, m=S&&S.mapKey(key); return !!(m && S.isRealDef && S.isRealDef(m.def)); }
function feels(t,h){ return (G.RoomShared&&G.RoomShared.apparentTemp)?G.RoomShared.apparentTemp(t,h):null; }

/* evaluate a simulated value at time t (seconds).
   t59u: from the sensor definition's table (filled by RoomSensors.prefetchKeys, produced by
   the definition's script on the server); the browser copy of the built-in demo formula
   is only a fallback while the definition's script is unchanged. */
function simValue(key,t,cache){
  const S=G.RoomSensors, m=S&&S.mapKey(key);
  if(m){ const v=S.value(m.def, m.key, t); if(v!==undefined) return v; if(!S.mirrorOk(m.def)) return null; }
  const D=G.RoomIoT&&G.RoomIoT.demo; if(!D) return null;
  if(key==="lux") return Math.round(D.sampleLux(t));
  if(key==="eco2"||key==="tvoc"||key==="aqi"){
    let a=cache&&cache.t===t?cache.a:null;
    if(!a){ a=D.sampleAir(t); if(cache){ cache.t=t; cache.a=a; } }
    return a[key];
  }
  return null;
}
/* grid of timestamps for simulated-only ranges: aligned to step, capped */
function gridTimes(from,to,step,cap){
  step=Math.max(1,Math.round(step)); cap=cap||MAX_ROWS;
  const out=[]; let t=Math.ceil(from/step)*step;
  for(; t<=to && out.length<cap; t+=step) out.push(t);
  return out;
}
function simStepFor(keys){
  const N=G.RoomNav; let st=Infinity;
  for(const k of keys){ const v=VAL()[k]; if(!v || v.src==="temp") continue;
    const S=G.RoomSensors, m=S&&S.mapKey(k);
    st=Math.min(st, isReal(k)&&m?S.stepOf(m.def):(N&&N.simStep?N.simStep(v.src):60)); }
  return isFinite(st)?st:60;
}
/* parse the production export CSV: timestamp_utc,epoch_s,temp_c,humidity_pct */
function parseExport(text){
  const out=[]; const lines=String(text||"").split(/\r?\n/);
  for(const ln of lines){
    if(!ln || ln[0]==="#" || /^timestamp/i.test(ln)) continue;
    const p=ln.split(","); const e=+p[1], t=parseFloat(p[2]), h=parseFloat(p[3]);
    if(isFinite(e)) out.push([e, isFinite(t)?t:null, isFinite(h)?h:null]);
  }
  return out;
}
async function fetchReal(from,to,opt){
  opt=opt||{};
  if(opt.raw){
    const r=await fetch(`/api/export?from=${Math.floor(from)}&to=${Math.ceil(to)}&format=csv`,{cache:"no-store"});
    if(!r.ok) throw new Error("export HTTP "+r.status);
    return parseExport(await r.text());
  }
  const r=await fetch(`/api/history?from=${Math.floor(from)}&to=${Math.ceil(to)}&max=${opt.max||600}`,{cache:"no-store"});
  if(!r.ok) throw new Error("history HTTP "+r.status);
  const j=await r.json(); return (j.points||[]).map(p=>[p[0],p[1],p[2]]);
}
/* rows for keys over [from,to]. Returns {keys, rows:[[t, v(keys[0]), ...]], simulated:{k:true}, step, realCount}
   opt.raw → every stored reading (download); otherwise ≤ opt.max points (charts). */
/* t61u: derived readings — keys starting with "=" are computed from opt.derived [{key,expr,decimals,...}] */
const DER=()=>G.RoomDerive||(typeof require!=="undefined"?require("./derive.js"):null);
function isDerivedKey(k){ return typeof k==="string" && k[0]==="="; }
/* t92u: which sensor a page reading comes from, and its sampling interval (s) */
function sensorOf(k){ const S=G.RoomSensors; if(fromApi(k)) return (S&&S.BUILTIN_SRC&&S.BUILTIN_SRC.temp)||"aht20"; const m=S&&S.mapKey(k); return m?m.def:k; }
function intervalOf(k){ const S=G.RoomSensors; return S&&S.stepOf?S.stepOf(sensorOf(k)):60; }
/* t92u: derived page readings (keys "=…"), computed at query time and never stored.
   Each referenced reading is fetched as its own series of samples [[ts, v]]; for every time t a derived
   value is only computed when EVERY referenced reading has a sample at or before t within the tolerance
   and those samples are within the tolerance of each other — otherwise null (a gap, never stale data).
   tolerance = max(max_skew, chart bucket), max_skew = max(180 s, 2 × largest sampling interval). */
async function buildDerived(keys,from,to,opt){
  const D=DER(), defs=(opt.derived||[]).filter(d=>keys.includes(d.key));
  const sub=Object.assign({},opt,{derived:null});
  const base=keys.filter(k=>!isDerivedKey(k));
  const res=base.length?await build(base,from,to,sub):{keys:[],rows:[],simulated:{},step:null,realCount:0,defFailed:null};
  const parsed={}, refs=[];
  for(const d of defs){ const p=D.parse(d.expr); parsed[d.key]=p; if(p.ok) p.refs.forEach(r=>{ if(VAL()[r]&&!refs.includes(r)) refs.push(r); }); }
  const per={}, simulated=Object.assign({},res.simulated);
  for(const r of refs){
    const b=await build([r],from,to,sub);
    per[r]=b.rows.filter(x=>x[1]!=null&&isFinite(x[1])).map(x=>[x[0],+x[1]]).sort((a,c)=>a[0]-c[0]);
    if(b.simulated[r]) simulated[r]=true;
  }
  const bucket=(!opt.raw&&opt.max)?Math.ceil((to-from)/opt.max):0;
  const meta={}, cols={}, times=new Set(res.rows.map(r=>r[0]));
  for(const d of defs){
    const p=parsed[d.key], ok=p.ok&&p.refs.every(r=>VAL()[r]);
    const skew=D.maxSkew(ok?p.refs.map(intervalOf):[]), tol=Math.max(skew,bucket);
    const grid=ok?[...new Set([].concat(...p.refs.map(r=>per[r].map(x=>x[0]))))].sort((a,c)=>a-c):[];
    const vals=ok?D.alignCombine(p, per, grid, tol):[];
    const dec=d.decimals!=null?d.decimals:2, m=new Map();
    grid.forEach((t,i)=>{ if(vals[i]!=null){ m.set(t, D.round(vals[i],dec)); times.add(t); } });
    cols[d.key]=m;
    meta[d.key]={label:d.label||d.key.slice(1), unit:d.unit||"", decimals:d.decimals, expr:d.expr, refs:p.ok?p.refs:[],
      error:p.ok?(ok?null:"unknown reading"):p.error, max_skew_s:skew, tolerance_s:tol, sensors:ok?[...new Set(p.refs.map(sensorOf))]:[]};
    if(!ok || p.refs.some(r=>simulated[r])) simulated[d.key]=true;
  }
  const byT=new Map(res.rows.map(r=>[r[0],r]));
  const rows=[];
  for(const t of [...times].sort((a,c)=>a-c)){
    const br=byT.get(t), row=[t];
    for(const k of keys){
      if(isDerivedKey(k)){ const m=cols[k]; row.push(m&&m.has(t)?m.get(t):null); }
      else { const i=res.keys.indexOf(k); row.push(br&&i>=0?br[i+1]:null); }
    }
    if(row.slice(1).some(v=>v!=null)) rows.push(row);
  }
  const sim={}; for(const k of keys) if(simulated[k]) sim[k]=true;
  return {keys:keys.slice(), rows, simulated:sim, step:res.step, realCount:res.realCount, defFailed:res.defFailed, derived:meta};
}
async function build(keys,from,to,opt){
  opt=opt||{};
  if(keys.some(isDerivedKey)) return buildDerived(keys,from,to,opt);
  const anyReal=keys.some(fromApi), simulated={};
  keys.forEach(k=>{ if(!isReal(k)) simulated[k]=true; });
  let times, real=null;
  if(anyReal){
    real=await (opt.fetchReal||fetchReal)(from,to,opt);
    times=real.map(r=>r[0]);
  }else{
    let step=simStepFor(keys);
    if(!opt.raw && opt.max) step=Math.max(step, Math.ceil((to-from)/opt.max));
    times=gridTimes(from,to,step,opt.cap);
  }
  const simKeys=keys.filter(k=>!fromApi(k));
  let defNote=null;
  if(simKeys.length && G.RoomSensors && times.length){
    const st=anyReal?null:Math.max(1,times.length>1?times[1]-times[0]:simStepFor(keys));
    const pf=await G.RoomSensors.prefetchKeys(simKeys, times[0], times[times.length-1], st, {timeout:60000});
    if(!pf.ok) defNote=pf.failed;
  }
  const cache={}, rows=new Array(times.length);
  for(let i=0;i<times.length;i++){
    const t=times[i], row=[t];
    for(const k of keys){
      let v=null;
      if(k==="temp") v=real[i][1];
      else if(k==="hum") v=real[i][2];
      else if(k==="feels_like"){ const a=real[i][1], b=real[i][2]; v=(a!=null&&b!=null)?feels(a,b):null; if(v!=null) v=Math.round(v*10)/10; }
      else v=simValue(k,t,cache);
      row.push(v);
    }
    rows[i]=row;
  }
  // t79u: measured-only output: drop time slots where no value was stored (no filled-in points)
  if(!Object.keys(simulated).length){ for(let i=rows.length-1;i>=0;i--) if(rows[i].slice(1).every(v=>v==null)) rows.splice(i,1); }
  return {keys, rows, simulated, step: anyReal?null:simStepFor(keys), realCount: real?real.length:0, defFailed: defNote};
}
/* how many rows a download would have (cheap): real → count via /api/stats is too coarse,
   so the caller passes the real count if known; simulated-only → grid size */
function estimateSimRows(keys,from,to){ const st=simStepFor(keys); return Math.max(0, Math.floor(to/st)-Math.ceil(from/st)+1); }

/* selection: [{page, pageName, value}] → unique value keys in catalog order */
function dedupe(sel){
  const order=Object.keys(VAL()), set=new Set(sel.map(s=>s.value).filter(k=>order.includes(k)));
  const der=[...new Set(sel.map(s=>s.value).filter(isDerivedKey))];   // t61u: derived readings after the catalog ones
  return order.filter(k=>set.has(k)).concat(der);
}
function colName(k){ if(isDerivedKey(k)) return "calc_"+k.slice(1).replace(/[^a-z0-9_]+/gi,"_"); const v=VAL()[k]; const c=(v&&v.col)||k; return v&&!isReal(k)?c+"_sim":c; }
/* t59u: which sensor definition produces a value (for the export metadata) */
function defOf(k){
  const S=G.RoomSensors; const m=S&&S.mapKey(k); const id=m?m.def:(fromApi(k)?"aht20":null);
  const d=id&&S?S.get(id):null;
  return id?{id, model:d?d.model:(id==="aht20"?"AHT20":id==="aht21"?"AHT21":id==="bh1750"?"BH1750":id==="ens160"?"ENS160":id), mode:d?d.mode:null}:null;
}
function iso(t){ return new Date(t*1000).toISOString().replace(/\.\d{3}Z$/,"Z"); }
function fmtV(k,v,res){ if(v==null||!isFinite(v)) return ""; const dm=res&&res.derived&&res.derived[k]; const d=dm?dm.decimals:(VAL()[k]||{}).digits; return d!=null?Number(v).toFixed(d):String(v); }
function toCSV(res,meta){
  const lines=[], sim=res.keys.filter(k=>res.simulated[k]);
  lines.push("# Room IoT export · from "+iso(meta.from)+" to "+iso(meta.to)+" · pages: "+(meta.pages||[]).join(" | "));
  if(sim.length) lines.push("# SIMULATED (demo, not measured): "+sim.map(colName).join(", ")+" — no sensor is connected for these; values come from the read script of their sensor definition ("+
    [...new Set(sim.map(k=>{ const d=defOf(k); return d?"sensors/"+d.id+".json "+d.model:k; }))].join(", ")+")");
  const meas=res.keys.filter(k=>isReal(k)&&k!=="feels_like");
  if(meas.length) lines.push("# measured: "+meas.map(colName).join(", ")+" — "+[...new Set(meas.map(k=>(defOf(k)||{}).model||k))].join(", ")+" on the board (sensord)");
  if(res.keys.includes("feels_like")) lines.push("# computed: feels_like_c — apparent temperature from the measured temperature + humidity");
  for(const k of res.keys.filter(isDerivedKey)){ const m=(res.derived||{})[k]||{};
    lines.push("# derived: "+colName(k)+" = "+(m.expr||"?")+(m.unit?" ("+m.unit+")":"")+(res.simulated[k]?" — uses simulated readings":"")+(m.error?" — error: "+m.error:"")); }
  lines.push(["timestamp_utc","epoch_s"].concat(res.keys.map(colName)).join(","));
  for(const r of res.rows){
    const out=[iso(r[0]), String(r[0])];
    for(let i=0;i<res.keys.length;i++) out.push(fmtV(res.keys[i], r[i+1], res));
    lines.push(out.join(","));
  }
  return lines.join("\n")+"\n";
}
function toJSON(res,meta){
  const V=VAL();
  return JSON.stringify({meta:{source:"Room IoT (op0-roomiot)", from:iso(meta.from), to:iso(meta.to), pages:meta.pages||[],
      columns:res.keys.map(k=>isDerivedKey(k)?({key:k, name:colName(k), unit:((res.derived||{})[k]||{}).unit||"", simulated:!!res.simulated[k],
        derived:((res.derived||{})[k]||{}).expr||null, label:((res.derived||{})[k]||{}).label||null,
        note:"derived on the page from "+((((res.derived||{})[k]||{}).refs)||[]).join(", ")}):({key:k, name:colName(k), unit:(V[k]||{}).unit||"", simulated:!!res.simulated[k],
        sensor:(defOf(k)||{}).id||null, model:(defOf(k)||{}).model||null,
        note: res.simulated[k]?"simulated demo value, not measured (sensor definition script)":(k==="feels_like"?"computed from measured temperature + humidity":"measured by the "+((defOf(k)||{}).model||"sensor")+" on the board (sensord)")}))},
    rows:res.rows.map(r=>{ const o={t:iso(r[0]), epoch_s:r[0]}; res.keys.forEach((k,i)=>{ o[colName(k)]=r[i+1]; }); return o; })});
}
const api={isDerivedKey, sensorOf, intervalOf, buildDerived, MAX_ROWS, defOf, isReal, fromApi, simValue, gridTimes, simStepFor, parseExport, fetchReal, build, estimateSimRows, dedupe, colName, toCSV, toJSON, iso};
G.RoomSeries=api;
if(typeof module!=="undefined") module.exports=api;
})(typeof window!=="undefined"?window:globalThis);
