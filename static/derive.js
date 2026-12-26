/* Derived readings — a small, safe math expression over readings (t61u; t92u: functions,
   time alignment and staleness protection).

   Grammar (identical to mathexpr.py on the board, which uses a whitelisted Python AST):
     numbers, names, + - * / , unary minus, parentheses, and calls of the whitelisted functions
       apparent_temp(t, h)  dew_point(t, h)  magnus_rh(rh, t_meas, t_real)
       abs(x)  min(a, b, …)  max(a, b, …)  round(x, digits)  clamp(x, lo, hi)  exp(x)  log(x)  sqrt(x)
     Page formulas may name readings of any sensor ("aht21.temp - temp"); per-sensor formulas
     (Sensors page) only use that sensor's own raw readings ("dew_point(temp, hum)").
   A missing input, a division by zero, a domain error or a non-finite result gives null.

   Cross-sensor formulas are computed at query time only (never stored). alignCombine() and
   liveCheck() make sure two sensors' values are only combined when both are fresh and close
   in time: max_skew = max(180 s, 2 × the largest sampling interval of the referenced sensors). */
(function(G){
"use strict";
/* built-in readings keep their short page keys (temp, lux, ...); other sensors are "<id>.<key>" */
const ALIAS={"aht20.temp":"temp","aht20.hum":"hum","aht20.feels_like":"feels_like","bh1750.lux":"lux",
  "ens160.eco2":"eco2","ens160.tvoc":"tvoc","ens160.aqi":"aqi"};
const KEY_RE=/^=[a-z][a-z0-9_]{0,23}$/;
function es(t){ return 6.112*Math.exp(17.62*t/(243.12+t)); }
function apparentTemp(t,h){ const e=(h/100)*6.105*Math.exp(17.27*t/(237.7+t)); return t+0.33*e-4.0; }
function dewPoint(t,h){ const g=Math.log(h/100)+17.62*t/(243.12+t); return 243.12*g/(17.62-g); }
function magnusRh(rh,tm,tr){ return rh*es(tm)/es(tr); }
function rnd(x,n){ n=n==null?0:Math.trunc(n); if(!(n>=0&&n<=6)) return NaN; const f=Math.pow(10,n); return Math.floor(Math.abs(x)*f+0.5)/f*(x>=0?1:-1); }
/* name: [fn, min args, max args, help] — same list as mathexpr.FUNCS */
const FUNCS={
  apparent_temp:[apparentTemp,2,2,"apparent_temp(t, h) - feels-like °C from temperature and %RH"],
  dew_point:[dewPoint,2,2,"dew_point(t, h) - dew point °C (Magnus)"],
  magnus_rh:[magnusRh,3,3,"magnus_rh(rh, t_meas, t_real) - RH re-computed for the real temperature"],
  abs:[Math.abs,1,1,"abs(x)"], min:[Math.min,2,8,"min(a, b, ...)"], max:[Math.max,2,8,"max(a, b, ...)"],
  round:[rnd,1,2,"round(x, digits=0) - half away from zero"], clamp:[(x,a,b)=>Math.max(a,Math.min(b,x)),3,3,"clamp(x, lo, hi)"],
  exp:[Math.exp,1,1,"exp(x)"], log:[x=>x>0?Math.log(x):NaN,1,1,"log(x) - natural logarithm"], sqrt:[x=>x>=0?Math.sqrt(x):NaN,1,1,"sqrt(x)"]
};
function catalogKey(ref){ return ALIAS[ref]||ref; }
function tokens(src){
  const out=[]; const re=/\s*(?:(\d+(?:\.\d+)?(?:e[-+]?\d+)?|\.\d+)|([a-z][a-z0-9_]*\.[a-z][a-z0-9_]*|[a-z][a-z0-9_]*)|([-+*/(),]))/gy;
  let m, i=0; src=String(src||"");
  if(src.indexOf("__")>=0) throw new Error("'__' is not allowed");
  while(i<src.length){ re.lastIndex=i; m=re.exec(src); if(!m){ if(/^\s*$/.test(src.slice(i))) break; throw new Error("unexpected '"+src.slice(i).trim()[0]+"' at "+(i+1)); }
    i=re.lastIndex; if(m[1]!=null) out.push({t:"n",v:parseFloat(m[1])}); else if(m[2]!=null) out.push({t:"r",v:m[2]}); else out.push({t:m[3]}); }
  return out;
}
const num=a=>(a==null||typeof a!=="number"||!isFinite(a))?null:a;
/* parse → {ok, refs:[catalog keys], fn(vals)} or {ok:false, error}.
   opt.allowed: only these plain names (per-sensor formulas); opt.alias=false keeps names as written. */
function parse(src, opt){
  opt=opt||{};
  try{
    if(String(src||"").length>200) throw new Error("expression is longer than 200 characters");
    const tk=tokens(src); let p=0; const refs=[];
    if(!tk.length) throw new Error("empty expression");
    if(tk.length>120) throw new Error("expression is too long");
    const peek=()=>tk[p]&&tk[p].t, eat=t=>{ if(peek()!==t) throw new Error("expected '"+t+"'"); p++; };
    function factor(){
      const k=tk[p];
      if(!k) throw new Error("expression ends too early");
      if(k.t==="-"){ p++; const f=factor(); return v=>{ const a=f(v); return a==null?null:-a; }; }
      if(k.t==="+"){ p++; return factor(); }
      if(k.t==="n"){ p++; return ()=>k.v; }
      if(k.t==="r"){
        p++;
        if(peek()==="("){
          const F=FUNCS[k.v]; if(!F) throw new Error("unknown function '"+k.v+"'");
          p++; const args=[];
          if(peek()!==")"){ args.push(expr()); while(peek()===","){ p++; args.push(expr()); } }
          eat(")");
          if(args.length<F[1]||args.length>F[2]) throw new Error(k.v+"() takes "+(F[1]===F[2]?F[1]:F[1]+"-"+F[2])+" argument"+(F[2]===1?"":"s"));
          return v=>{ const a=args.map(f=>f(v)); if(a.some(x=>x==null)) return null; return num(F[0].apply(null,a)); };
        }
        if(FUNCS[k.v]) throw new Error(k.v+" is a function: call it, e.g. "+FUNCS[k.v][3].split(" - ")[0]);
        if(opt.allowed && (k.v.indexOf(".")>=0 || !opt.allowed.includes(k.v))) throw new Error("unknown reading '"+k.v+"' (available: "+opt.allowed.join(", ")+")");
        const key=opt.alias===false?k.v:catalogKey(k.v); if(!refs.includes(key)) refs.push(key);
        return v=>num(v[key]);
      }
      if(k.t==="("){ p++; const e=expr(); eat(")"); return e; }
      throw new Error("unexpected '"+k.t+"'");
    }
    function term(){ let f=factor(); while(peek()==="*"||peek()==="/"){ const op=tk[p++].t, a=f, b=factor();
      f=op==="*"?v=>{ const x=a(v), y=b(v); return x==null||y==null?null:num(x*y); }:v=>{ const x=a(v), y=b(v); return x==null||y==null||y===0?null:num(x/y); }; } return f; }
    function expr(){ let f=term(); while(peek()==="+"||peek()==="-"){ const op=tk[p++].t, a=f, b=term();
      f=op==="+"?v=>{ const x=a(v), y=b(v); return x==null||y==null?null:num(x+y); }:v=>{ const x=a(v), y=b(v); return x==null||y==null?null:num(x-y); }; } return f; }
    const fn=expr();
    if(p<tk.length) throw new Error("unexpected '"+(tk[p].v!=null?tk[p].v:tk[p].t)+"'");
    if(!refs.length && opt.requireRef!==false) throw new Error("use at least one sensor reading");
    return {ok:true, refs, fn};
  }catch(e){ return {ok:false, error:e.message}; }
}
function evaluate(src, vals, opt){ const p=parse(src, Object.assign({alias:false, requireRef:false}, opt||{})); if(!p.ok) throw new Error(p.error); return p.fn(vals||{}); }
function isDerived(k){ return typeof k==="string" && k[0]==="="; }

/* ---------- t92u: time alignment + staleness ---------- */
function maxSkew(intervals){ const m=Math.max(0, ...(intervals||[]).filter(x=>isFinite(x))); return Math.max(180, 2*m); }
/* latest [ts, v] of a sorted [[ts, v], …] series at or before t, only if t - ts <= tol */
function pick(arr, t, tol){
  let lo=0, hi=(arr?arr.length:0)-1, idx=-1;
  while(lo<=hi){ const mid=(lo+hi)>>1; if(arr[mid][0]<=t){ idx=mid; lo=mid+1; } else hi=mid-1; }
  if(idx<0) return null; const x=arr[idx]; return (t-x[0]<=tol && x[1]!=null && isFinite(x[1]))?x:null;
}
/* one value per time in times: null whenever ANY referenced reading has no sample within tol before t,
   or the referenced samples are more than tol apart (never mixes stale and fresh data) */
function alignCombine(parsed, series, times, tol){
  return times.map(t=>{
    if(!parsed||!parsed.ok) return null;
    const vals={}; let lo=Infinity, hi=-Infinity;
    for(const r of parsed.refs){ const x=pick(series[r], t, tol); if(!x) return null; vals[r]=x[1]; if(x[0]<lo) lo=x[0]; if(x[0]>hi) hi=x[0]; }
    if(hi-lo>tol) return null;
    const v=parsed.fn(vals); return v==null||!isFinite(v)?null:v;
  });
}
/* live tile: live = {ref: {v, ts}}; sensorOf(ref) names the sensor for the note.
   → {value, stale:[sensor ids], mismatch:[ids]|null, note} */
function liveCheck(parsed, live, skew, now, sensorOf){
  const so=sensorOf||(r=>r);
  if(!parsed||!parsed.ok) return {value:null, stale:[], mismatch:null, note:parsed&&parsed.error||"invalid formula"};
  const stale=[], vals={}, ts=[];
  for(const r of parsed.refs){ const x=live&&live[r];
    if(!x||x.v==null||!isFinite(x.v)||x.ts==null||now-x.ts>skew){ const s=so(r); if(!stale.includes(s)) stale.push(s); continue; }
    vals[r]=x.v; ts.push([x.ts, so(r)]); }
  if(stale.length) return {value:null, stale, mismatch:null, note:"stale: "+stale.join(", ")};
  const a=ts.reduce((m,x)=>x[0]<m[0]?x:m, ts[0]), b=ts.reduce((m,x)=>x[0]>m[0]?x:m, ts[0]);
  if(ts.length>1 && b[0]-a[0]>skew) return {value:null, stale:[], mismatch:[a[1],b[1]], note:"mismatch: "+a[1]+" vs "+b[1]+" ("+Math.round(b[0]-a[0])+" s apart)"};
  const v=parsed.fn(vals); return {value:v==null||!isFinite(v)?null:v, stale:[], mismatch:null, note:null};
}
/* legacy helper (row-wise, same timestamps): add derived columns to a RoomSeries result in place */
function apply(res, derived, wanted){
  const list=(derived||[]).filter(d=>!wanted||wanted.includes(d.key));
  const parsed=list.map(d=>Object.assign({}, d, parse(d.expr)));
  for(const d of parsed){
    res.keys.push(d.key);
    const idx=d.ok?d.refs.map(k=>res.keys.indexOf(k)):[];
    const dec=d.decimals!=null?d.decimals:2;
    for(const row of res.rows){
      let v=null;
      if(d.ok){ const vals={}; d.refs.forEach((k,i)=>{ vals[k]=idx[i]>=0?row[idx[i]+1]:null; }); v=d.fn(vals); v=(v!=null&&isFinite(v))?rnd(v,dec):null; }
      row.push(v);
    }
    res.derived=res.derived||{}; res.derived[d.key]={expr:d.expr, refs:d.ok?d.refs:[], error:d.ok?null:d.error};
  }
  return res;
}
const api={ALIAS, KEY_RE, FUNCS, catalogKey, tokens, parse, evaluate, isDerived, apply, round:rnd,
  apparentTemp, dewPoint, magnusRh, maxSkew, pick, alignCombine, liveCheck};
G.RoomDerive=api;
if(typeof module!=="undefined") module.exports=api;
})(typeof window!=="undefined"?window:globalThis);
