/* t45u…t51u — Highlight rules ("filters").
   A rule is an EXPRESSION over this page's sensors (see expr.js: tokenizer + parser +
   interpreter, no eval), e.g.  feels_like > 28 and hum > 60  or an if/return block.
   Time (t51u): duration(c) >= 10min, delta(x, 1min), min/max/avg/std/sum_over(x, 1h);
   per-rule MERGE_GAP / MAX_EXCEPTIONS settings live in the rule text.  The page evaluates
   each rule over the whole series at once (RoomExpr.evalRows).  Samples where it is true are
   shaded on the chosen chart areas exactly like the AC band; the caption can show
   label · hours · % · count.
   Client-side only; rules live in localStorage per page (key filters_v1_<page>,
   format v:3; v:1 range rules {v,lo,hi,share} and v:2 rules (with the removed "min duration"
   / "merge gaps" boxes) are migrated on load; the original JSON is kept once under
   filters_v1_<page>_v1bak / _v2bak).
   Host pages call RoomFilters.mount({page, vars, charts}) once and feed it data:
     rf.setData(pts[, force])  — the rows the page plots (any resolution)
     rf.setWindow(f,t)         — the visible window, epoch seconds           */
(function(global){
"use strict";
const RX = global.RoomExpr || (typeof require==="function" ? require("./expr.js") : null);

/* ---------------------------------------------------------------- i18n */
const TXT={
  en:{
    section:"Highlight", open:"Rules…", title:"Highlight rules",
    hint:"Shade the time ranges where a rule is true. A rule is an expression over this page's sensors.",
    add:"Add rule", reset:"Restore examples", close:"Close", del:"Delete rule",
    enable:"Enable rule", name:"Rule name", label:"Caption (emoji ok, optional)", color:"Color",
    expr:"Condition", on:"Show on", hours:"Hours", pct:"%", count:"Count",
    summary:"{n} rules · {m} on", summary1:"1 rule · {m} on", none:"No rules yet",
    ok:"✓ valid", uses:"uses", noVars:"uses no sensor", line:"Line {l}, col {c}: ", runErr:"While evaluating: ",
    notApplied:"not applied until fixed", noTarget:"pick at least one chart", expand:"Expand", collapse:"Collapse",
    unnamed:"(unnamed rule)", help:"Syntax help & examples", vars:"Variables on this page",
    ops:"Operators", fns:"Functions", consts:"Constants", forms:"Two forms",
    formA:"One expression — true/false:", formB:"Statements — if / elif / else, return, x = …; no return = false:",
    braces:"Braces work too:", missing:"A missing reading makes that moment not match.",
    examples:"Examples",
    timeFns:"Time — every time needs a unit: 300s · 5min (5m) · 2h (2hr) · 1d",
    tDur:"length of the stretch of c that contains now — the whole stretch gets that value (0 outside). Replaces the old “min duration” box.",
    tDelta:"x now − x one time ago. delta(temp, 1min) < -0.5 = fell by more than 0.5 °C within a minute",
    tOver:"min / max / avg / std / sum of x over the last time",
    tSet:"Per-rule settings (first lines of the rule, constants only):",
    tMerge:"a break shorter than this does not end a stretch (default 0min)",
    tExc:"up to n readings per stretch may fail the condition (default 0)",
    tGap:"Time functions never reach across a real data gap, and delta is not available where readings are more than ~2× the time apart (e.g. zoomed-out coarse data). Rules that don't use them behave as before.",
    slow:"{ms} ms to evaluate"
  }
};
function lang(){ return (typeof RoomI18n!=="undefined"?RoomI18n.lang():"en"); }
function T(k){ const d=TXT[lang()]; return (d&&d[k]!=null)?d[k]:(TXT.en[k]||k); }

/* ------------------------------------------------------ bound parsing */
/* "" → default for that side; "inf"/"+inf"/"∞" → +inf; "-inf" → -inf; else Number. NaN = invalid */
function parseBound(s, side){
  const x=String(s==null?"":s).trim().toLowerCase().replace(/\s+/g,"");
  if(x==="") return side==="lo"?-Infinity:Infinity;
  if(x==="inf"||x==="+inf"||x==="∞"||x==="+∞"||x==="infinity"||x==="+infinity") return Infinity;
  if(x==="-inf"||x==="-∞"||x==="-infinity") return -Infinity;
  if(!/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/.test(x)) return NaN;
  return Number(x);
}
function ser(v){ return v===Infinity?"inf":v===-Infinity?"-inf":v; }   // JSON-safe
function deser(v, side){
  if(v==="inf") return Infinity; if(v==="-inf") return -Infinity;
  if(typeof v==="number" && isFinite(v)) return v;
  return side==="lo"?-Infinity:Infinity;
}
function fmtBound(v){ return v===Infinity?"+inf":v===-Infinity?"-inf":String(v); }

/* ----------------------------------------------------------- the maths */
/* Spans (epoch seconds) in which lo < value < hi.
   Each sample owns the time half-way to its neighbours (Voronoi cell), so a
   run of in-range samples is one gap-free span.  A pair of neighbours whose
   spacing is > 3× the spacing around it is a DATA GAP: it is not bridged (each
   side only extends half of its normal spacing) so an outage never counts as
   "inside the range". */
function computeSpans(pts, col, lo, hi){
  if(!(lo<hi)) return [];
  return computeSpansPred(pts, row=>{ const v=row[col]; return typeof v==="number" && isFinite(v) && v>lo && v<hi; });
}
/* t49u: same, for any predicate row → true/false */
function computeSpansPred(pts, pred){
  const n=pts?pts.length:0, out=[];
  if(n<1) return out;
  const dt=new Array(Math.max(0,n-1));
  const pos=[];
  for(let i=0;i<n-1;i++){ dt[i]=pts[i+1][0]-pts[i][0]; if(dt[i]>0) pos.push(dt[i]); }
  pos.sort((a,b)=>a-b);
  const med=pos.length?pos[pos.length>>1]:60;
  const bridged=i=>{            // between sample i and i+1
    const d=dt[i]; if(!(d>0)) return true;
    const a=i>0?dt[i-1]:0, b=i<n-2?dt[i+1]:0, ref=Math.max(a,b);
    return ref===0 ? true : d<=3*ref;
  };
  const half=(i,side)=>{        // extent of sample i toward the left/right
    const j=side<0?i-1:i;       // pair index
    if(j>=0 && j<n-1 && bridged(j)) return dt[j]/2;
    const k=side<0?i:i-1;       // opposite pair, as the "normal" spacing
    if(k>=0 && k<n-1 && bridged(k) && dt[k]>0) return dt[k]/2;
    return med/2;
  };
  let cur=null;
  for(let i=0;i<n;i++){
    if(!pred(pts[i], i)) { cur=null; continue; }
    const t=pts[i][0], a=t-half(i,-1), b=t+half(i,1);
    if(cur && a<=cur[1]+1e-6){ if(b>cur[1]) cur[1]=b; }
    else{ cur=[a,b]; out.push(cur); }
  }
  return out;
}
/* hours / ratio / count of spans clipped to the visible window [f,t] */
function windowStats(spans, f, t){
  let on=0, n=0;
  for(const s of spans){
    const a=Math.max(s[0],f), b=Math.min(s[1],t);
    if(b>a){ on+=b-a; n++; }
  }
  const W=t-f;
  return {on_s:on, ratio:W>0?on/W:0, n};
}

/* caption text of one rule: "label  5.3h - 22% - 3x"; any part may be absent,
   and "" (nothing at all) when the label is empty and no stat is ticked */
function chipText(r, st){
  const bits=[];
  if(r.showH) bits.push((st.on_s/3600).toFixed(1)+"h");
  if(r.showP) bits.push(Math.round(st.ratio*100)+"%");
  if(r.showN) bits.push(st.n+"x");
  return [String(r.label||"").trim(), bits.join(" - ")].filter(Boolean).join(" ");
}

/* ------------------------------------------------------------- storage */
function key(page){ return "filters_v1_"+page; }
let _seq=0;
function newId(){ return "r"+Date.now().toString(36)+(++_seq); }
const PALETTE=["#dc2626","#f59e0b","#16a34a","#0891b2","#7c3aed","#db2777"];
function mkRule(o){
  return Object.assign({id:newId(), on:true, name:"", expr:"", color:PALETTE[0], label:"", targets:[],
    showH:false, showP:false, showN:false}, o||{});
}
/* page description used for migration / seeds when mount() isn't involved (tests) */
const PAGE_DEF={
  temp:{vars:{temp:["temp"],hum:["hum"],feels_like:["feels","feel_like"]},
        charts:{temp:["temp","feels_like"],hum:["hum"]}},
  light:{vars:{lux:[]}, charts:{lux:["lux"]}},
  air:{vars:{tvoc:[],eco2:[],aqi:[]}, charts:{tvoc:["tvoc"],eco2:["eco2"],aqi:["aqi"]}}
};
function seeds(page){
  if(page==="temp") return [
    mkRule({name:"Feels too hot", expr:"MERGE_GAP = 10min\nduration(feels_like > 28) >= 10min", color:"#dc2626", label:"🥵", targets:["temp","hum"],
      showH:true, showP:true, showN:false}),
    mkRule({name:"Muggy (example)", on:false, color:"#0891b2", label:"💦", targets:["temp","hum"],
      expr:"# warm and humid for 5+ minutes\nMERGE_GAP = 5min\nmuggy = temp > 26 and hum > 65\nif duration(muggy) >= 5min:\n    return true\nreturn false",
      showH:true, showP:false, showN:false}),
    mkRule({name:"Rapid cooling (example)", on:false, color:"#2563eb", label:"📉", targets:["temp","hum"],
      expr:"# falling faster than 0.5 °C per minute, for 5+ minutes\nMERGE_GAP = 2min\nduration(delta(temp, 1min) < -0.5) > 5min",
      showH:true, showP:false, showN:false})];
  if(page==="air") return [mkRule({name:"eCO₂ too high", expr:"MERGE_GAP = 5min\nduration(eco2 > 1000) >= 5min", color:"#f59e0b", label:"",
      targets:["eco2"], showH:false, showP:false, showN:false})];
  return [];
}
/* t60u: the built-in default rules used to have Chinese names; rename exactly those (user-authored names are never touched) */
const SEED_RENAME={"\u9ad4\u611f\u592a\u71b1":"Feels too hot", "\u60b6\u71b1 (if/return \u7bc4\u4f8b)":"Muggy (example)",
  "\u5feb\u901f\u964d\u6eab (delta \u7bc4\u4f8b)":"Rapid cooling (example)", "eCO\u2082 \u592a\u9ad8":"eCO\u2082 too high"};
const AC_LANG_OLD_ID="ac_lang_t50u";           // t50u example rule — removed in t51u
/* old range rule → expression (strict bounds, like before) */
function fmtNum(v){ return String(v); }
function rangeToExpr(name, lo, hi){
  const L=lo!==-Infinity, H=hi!==Infinity;
  if(L&&H) return fmtNum(lo)+" < "+name+" < "+fmtNum(hi);
  if(L) return name+" > "+fmtNum(lo);
  if(H) return name+" < "+fmtNum(hi);
  return "true";
}
function canonVar(page, v){
  const d=PAGE_DEF[page]; if(!d) return v;
  if(Object.prototype.hasOwnProperty.call(d.vars,v)) return v;
  for(const k of Object.keys(d.vars)) if(d.vars[k].indexOf(v)>=0) return k;
  return v;
}
function migrateV1(page, r){
  const name=canonVar(page, String(r.v||""));
  const d=PAGE_DEF[page], charts=d?Object.keys(d.charts):[];
  const targets= r.share ? charts.slice() : charts.filter(c=>d.charts[c].indexOf(name)>=0);
  return {expr:rangeToExpr(name, deser(r.lo,"lo"), deser(r.hi,"hi")), targets:targets.length?targets:charts.slice(), name:""};
}
function cleanTargets(page, t){
  const d=PAGE_DEF[page], ok=d?Object.keys(d.charts):null;
  const a=Array.isArray(t)?t.map(String):[];
  return ok? a.filter((x,i)=>ok.indexOf(x)>=0 && a.indexOf(x)===i) : a;
}
/* v:1 = range rules · v:2 = expression rules + min duration / merge gap boxes · v:3 = expression only */
function minOf(v){ const n=Number(v); return (!isFinite(n)||n<0)?0:Math.min(n,24*60); }
function load(page){
  try{
    const raw=localStorage.getItem(key(page));
    if(raw!=null){
      const j=JSON.parse(raw);
      if(j && Array.isArray(j.rules)){
        const ver=j.v===3?3:(j.v===1?1:2);
        let changed=false, anyV1=false, renamed=false;
        const rules=[];
        for(const r of j.rules){
          if(r.id===AC_LANG_OLD_ID){ changed=true; continue; }
          let ex=r.expr, tg=r.targets, nm=r.name; const v1=typeof ex!=="string";
          let minM=r.minDur, gapM=r.gapMin;
          if(v1){ const m=migrateV1(page,r); ex=m.expr; tg=m.targets; nm=m.name; anyV1=true; changed=true; }   // v1 without the fields = 0/0
          else if(ver<3){ if(minM==null) minM=5; if(gapM==null) gapM=5; }                                      // v2 default was 5/5
          if(ver<3){
            const mg=RX&&RX.migrateDuration? RX.migrateDuration(String(ex), minOf(minM)*60, minOf(gapM)*60) : {text:String(ex)};
            ex=mg.text; changed=true;
          }
          if(Object.prototype.hasOwnProperty.call(SEED_RENAME,nm)){ nm=SEED_RENAME[nm]; renamed=true; changed=true; }
          rules.push(mkRule({
            id:String(r.id||newId()), on:!!r.on, name:String(nm||"").slice(0,60), expr:String(ex).slice(0,4000),
            color:/^#[0-9a-f]{6}$/i.test(r.color)?r.color:PALETTE[0], label:String(r.label||"").slice(0,40),
            targets:cleanTargets(page,tg), showH:!!r.showH, showP:!!r.showP, showN:!!r.showN}));
        }
        if(changed){
          try{ const bk=key(page)+((anyV1||j.v===1)?"_v1bak":(ver<3)?"_v2bak":"_t60ubak"); if(localStorage.getItem(bk)==null) localStorage.setItem(bk, raw); }catch(e){}
          save(page, rules);
        }
        return rules;
      }
    }
  }catch(e){}
  return seeds(page);
}
function save(page, rules){
  try{
    localStorage.setItem(key(page), JSON.stringify({v:3, rules:rules.map(r=>({
      id:r.id, on:r.on, name:r.name, expr:r.expr, color:r.color, label:r.label, targets:r.targets,
      showH:r.showH, showP:r.showP, showN:r.showN}))}));
  }catch(e){}
}

/* ---------------------------------------------------------- colours */
function isDark(){ return document.documentElement.dataset.theme==="dark"; }
function fill(hex){
  const m=/^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex||"");
  if(!m) return "rgba(90,169,230,.16)";
  return "rgba("+parseInt(m[1],16)+","+parseInt(m[2],16)+","+parseInt(m[3],16)+","+(isDark()?0.26:0.20)+")";
}
function esc(s){ return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;"); }

/* ---------------------------------------------------------------- mount */
/* cfg.vars:   [{key, col, unit, names:{en,zh}, aliases:[…], ex:"temp > 30"}]
   cfg.charts: [{key, names:{en,zh}, chart, capEl, vars:[…]}]  — selectable areas
               [{key, follows:["temp","hum"], chart, capEl}]   — combined chart: shown when any followed area is picked */
function mount(cfg){
  const page=cfg.page, vars=cfg.vars, charts=cfg.charts;
  const pick=charts.filter(c=>!c.follows);
  let rules=load(page);
  const spansOf={}, compiled={}, runErr={}, runMs={};
  let pts=null, sig="", win=null;
  const varMap={}, aliasMap={};
  vars.forEach(v=>{ varMap[v.key]=v.col; (v.aliases||[]).forEach(a=>aliasMap[a]=v.key); });
  const nm=o=>o&&o.names? (o.names[lang()]||o.names.en) : (o&&o.key)||"";
  function comp(r){
    const c=RX? RX.compile(r.expr,{vars:varMap, aliases:aliasMap, lang:lang()}) : {ok:false,error:{line:1,col:1,msg:"expr.js missing"}};
    compiled[r.id]=c; return c;
  }
  function onChart(r, c){
    if(!r.on) return false;
    const c0=compiled[r.id]; if(!c0||!c0.ok) return false;
    if(c.follows) return c.follows.some(k=>r.targets.indexOf(k)>=0);
    return r.targets.indexOf(c.key)>=0;
  }

  /* ---- caption chips (one flcap span per chart, next to the AC caption) */
  charts.forEach(c=>{
    const cap=typeof c.capEl==="string"?document.querySelector(c.capEl):c.capEl;
    const el=document.createElement("span"); el.className="flcap";
    if(cap && cap.parentNode) cap.parentNode.insertBefore(el, cap.nextSibling);
    c._flEl=el;
  });
  function paintChips(){
    charts.forEach(c=>{
      if(!c._flEl) return;
      const parts=[];
      rules.forEach(r=>{
        if(!onChart(r,c)) return;
        const sp=spansOf[r.id]; if(!sp || !win) return;
        const txt=chipText(r, windowStats(sp, win[0], win[1]));
        const tip=(r.name?r.name+": ":"")+r.expr.replace(/\s*\n\s*/g," ⏎ ");
        if(txt) parts.push('<span class="flchip" title="'+esc(tip)+'" style="--fl-c:'+r.color+'">'+esc(txt)+'</span>');
      });
      c._flEl.innerHTML=parts.join("");
    });
  }
  function paintBands(){
    charts.forEach(c=>{
      if(!c.chart || typeof c.chart.setBands!=="function") return;
      const bands=[];
      rules.forEach(r=>{
        if(!onChart(r,c)) return;
        const sp=spansOf[r.id]; if(sp && sp.length) bands.push({spans:sp, color:r.color});
      });
      c.chart.setBands(bands);
    });
  }
  function recompute(){
    Object.keys(spansOf).forEach(k=>delete spansOf[k]);
    Object.keys(runErr).forEach(k=>delete runErr[k]);
    Object.keys(runMs).forEach(k=>delete runMs[k]);
    rules.forEach(r=>{
      const c=comp(r);
      if(!pts || !r.on || !c.ok) return;
      const t0=Date.now();
      const res=RX.evalRows(c, pts, lang());          // t50u: whole series at once (time functions)
      const m=res.mask;
      spansOf[r.id]=computeSpansPred(pts,(row,i)=>m[i]===1);
      runMs[r.id]=Date.now()-t0;
      if(res.error) runErr[r.id]=res.error;
    });
    paintBands(); paintChips(); paintStatus();
  }
  const api={
    setData(p, force){
      const s=p&&p.length? p.length+":"+p[0][0]+":"+p[p.length-1][0] : "0";
      if(!force && p===pts && s===sig) return;
      pts=p||[]; sig=s; recompute();
    },
    setWindow(f,t){ win=(f!=null&&t!=null&&t>f)?[f,t]:null; paintChips(); },
    rules:()=>rules.map(r=>Object.assign({},r)),
    refresh(){ recompute(); renderSummary(); },
    _spans:spansOf, _compiled:compiled
  };

  /* ---- sidebar entry */
  /* t48u: the entry is a compact row inside Plot setting (#flOpen/#flSummary are in the page html).
     Fallback for pages without that row: the old stand-alone section. */
  if(!document.getElementById("flOpen")){
    const sec=document.createElement("section"); sec.className="grp gp-filters";
    sec.innerHTML='<h3 id="flSecTitle"></h3><div class="r"><button type="button" id="flOpen" class="sm full"></button></div><div class="hint" id="flSummary"></div>';
    const anchor=document.querySelector(cfg.after||".gp-display")||document.querySelector(".gp-plotset");
    const panel=document.querySelector("aside.panel");
    if(anchor && anchor.parentNode) anchor.parentNode.insertBefore(sec, anchor.nextSibling);
    else if(panel) panel.appendChild(sec);
  }
  function renderSummary(){
    const t=document.getElementById("flSecTitle"), b=document.getElementById("flOpen"), s=document.getElementById("flSummary");
    if(t) t.textContent=T("section"); if(b){ b.textContent=T("open"); b.title=T("title"); b.setAttribute("aria-label",T("title")); }
    if(s) s.textContent=rules.length? T(rules.length===1?"summary1":"summary").replace("{n}",rules.length).replace("{m}",rules.filter(r=>r.on).length) : T("none");
  }

  /* ---- modal */
  const modal=document.createElement("div"); modal.id="flModal";
  modal.setAttribute("role","dialog"); modal.setAttribute("aria-modal","true"); modal.setAttribute("aria-labelledby","flTitle");
  modal.innerHTML='<div class="ac-scrim" id="flScrim"></div><div class="ac-box">'+
    '<div class="ac-head"><h3 id="flTitle"></h3><button type="button" id="flClose"></button></div>'+
    '<div class="hint" id="flHint"></div><details class="fl-help" id="flHelp"><summary id="flHelpSum"></summary><div id="flHelpBody"></div></details>'+
    '<div id="flList"></div>'+
    '<div class="fl-foot"><button type="button" class="sm primary" id="flAdd"></button>'+
    '<button type="button" class="sm" id="flReset"></button></div></div>';
  document.body.appendChild(modal);
  const $m=s=>modal.querySelector(s);
  const openIds=new Set();
  function persist(){ save(page, rules); renderSummary(); recompute(); }

  function statusHtml(r){
    const c=compiled[r.id]||comp(r);
    if(!c.ok){
      const e=c.error;
      return '<span class="fl-err">'+esc(T("line").replace("{l}",e.line).replace("{c}",e.col)+e.msg)+'</span> <span class="fl-na">· '+esc(T("notApplied"))+'</span>';
    }
    let h='<span class="fl-ok">'+esc(T("ok"))+'</span> <span class="fl-uses">· '+
      esc(c.uses.length? T("uses")+" "+c.uses.join(", ") : T("noVars"))+'</span>';
    if(runMs[r.id]>=150) h+=' <span class="fl-uses">· '+esc(T("slow").replace("{ms}",runMs[r.id]))+'</span>';
    if(runErr[r.id]){ const e=runErr[r.id]; h+='<br><span class="fl-err">'+esc(T("runErr")+T("line").replace("{l}",e.line).replace("{c}",e.col)+e.msg)+'</span>'; }
    if(!r.targets.length) h+=' <span class="fl-warn">· '+esc(T("noTarget"))+'</span>';
    return h;
  }
  function paintStatus(){
    if(!modal.classList.contains("open")) return;
    rules.forEach(r=>{
      const el=modal.querySelector('.fl-rule[data-id="'+r.id+'"]'); if(!el) return;
      const st=el.querySelector(".fl-status"); if(st) st.innerHTML=statusHtml(r);
      const c=compiled[r.id]; el.classList.toggle("bad", !!(c&&!c.ok));
      const ta=el.querySelector(".fl-expr"); if(ta) ta.classList.toggle("bad", !!(c&&!c.ok));
    });
  }
  function grow(ta){ ta.style.height="auto"; ta.style.height=Math.min(220, Math.max(38, ta.scrollHeight+2))+"px"; }
  function ruleEl(r){
    const el=document.createElement("div"); el.className="fl-rule"+(r.on?"":" off")+(openIds.has(r.id)?" open":""); el.dataset.id=r.id;
    el.style.setProperty("--fl-c", r.color);
    const chips=pick.map(c=>'<label class="fl-tchip"><input type="checkbox" class="fl-tg" value="'+c.key+'"'+(r.targets.indexOf(c.key)>=0?" checked":"")+'><span>'+esc(nm(c))+'</span></label>').join("");
    el.innerHTML=
      '<div class="fl-r1"><label class="fl-chk fl-en-l" title="'+esc(T("enable"))+'"><input type="checkbox" class="fl-en"'+(r.on?" checked":"")+' aria-label="'+esc(T("enable"))+'"></label>'+
      '<input type="color" class="fl-color" value="'+r.color+'" aria-label="'+esc(T("color"))+'">'+
      '<input type="text" class="fl-name" maxlength="60" placeholder="'+esc(T("name"))+'" aria-label="'+esc(T("name"))+'">'+
      '<button type="button" class="fl-tog sm" aria-expanded="'+(openIds.has(r.id)?"true":"false")+'" title="'+esc(T(openIds.has(r.id)?"collapse":"expand"))+'">▾</button>'+
      '<button type="button" class="fl-del sm" title="'+esc(T("del"))+'" aria-label="'+esc(T("del"))+'">🗑</button></div>'+
      '<div class="fl-peek"></div>'+
      '<div class="fl-body">'+
      '<label class="fl-lbl">'+esc(T("expr"))+'</label>'+
      '<textarea class="fl-expr" rows="1" spellcheck="false" autocapitalize="off" autocomplete="off" autocorrect="off" wrap="off" aria-label="'+esc(T("expr"))+'"></textarea>'+
      '<div class="fl-status" aria-live="polite"></div>'+
      '<div class="fl-lbl">'+esc(T("on"))+'</div><div class="fl-tchips">'+chips+'</div>'+
      '<div class="fl-r1 fl-capr"><input type="text" class="fl-label" maxlength="40" placeholder="'+esc(T("label"))+'" aria-label="'+esc(T("label"))+'"></div>'+
      '<div class="fl-r3">'+
      '<label class="fl-chk"><input type="checkbox" class="fl-sh"'+(r.showH?" checked":"")+'> <span>'+esc(T("hours"))+'</span></label>'+
      '<label class="fl-chk"><input type="checkbox" class="fl-sp"'+(r.showP?" checked":"")+'> <span>'+esc(T("pct"))+'</span></label>'+
      '<label class="fl-chk"><input type="checkbox" class="fl-sn"'+(r.showN?" checked":"")+'> <span>'+esc(T("count"))+'</span></label></div>'+
      '</div>';
    const q=s=>el.querySelector(s);
    q(".fl-name").value=r.name; q(".fl-label").value=r.label;
    const ta=q(".fl-expr"); ta.value=r.expr;
    const peek=()=>{ q(".fl-peek").innerHTML='<b>'+esc(r.name||T("unnamed"))+'</b> <code>'+esc(r.expr.replace(/\s*\n\s*/g," ⏎ "))+'</code>'; };
    peek();
    q(".fl-en").onchange=e=>{ r.on=e.target.checked; el.classList.toggle("off",!r.on); persist(); };
    q(".fl-color").oninput=e=>{ r.color=e.target.value; el.style.setProperty("--fl-c", r.color); persist(); };
    q(".fl-name").oninput=e=>{ r.name=e.target.value; peek(); save(page,rules); paintChips(); };
    q(".fl-label").oninput=e=>{ r.label=e.target.value; persist(); };
    let tmr=null;
    ta.oninput=()=>{ r.expr=ta.value; grow(ta); peek(); comp(r); paintStatus(); clearTimeout(tmr); tmr=setTimeout(persist,250); };
    ta.onkeydown=e=>{ if(e.key==="Tab"){ e.preventDefault(); const a=ta.selectionStart,b=ta.selectionEnd; ta.value=ta.value.slice(0,a)+"    "+ta.value.slice(b); ta.selectionStart=ta.selectionEnd=a+4; ta.oninput(); } };
    el.querySelectorAll(".fl-tg").forEach(cb=>cb.onchange=()=>{
      r.targets=[...el.querySelectorAll(".fl-tg")].filter(x=>x.checked).map(x=>x.value); persist(); });
    q(".fl-tog").onclick=()=>{
      const o=!el.classList.contains("open"); el.classList.toggle("open",o);
      if(o) openIds.add(r.id); else openIds.delete(r.id);
      q(".fl-tog").setAttribute("aria-expanded",o?"true":"false"); q(".fl-tog").title=T(o?"collapse":"expand");
      if(o) grow(ta);
    };
    q(".fl-sh").onchange=e=>{ r.showH=e.target.checked; persist(); };
    q(".fl-sp").onchange=e=>{ r.showP=e.target.checked; persist(); };
    q(".fl-sn").onchange=e=>{ r.showN=e.target.checked; persist(); };
    q(".fl-del").onclick=()=>{ rules=rules.filter(x=>x!==r); openIds.delete(r.id); save(page,rules); renderList(); renderSummary(); recompute(); };
    setTimeout(()=>grow(ta),0);
    return el;
  }
  function timeHelp(){
    const li=(sig,k)=>'<li><code>'+esc(sig)+'</code> '+esc(T(k))+'</li>';
    const ks=vars.map(v=>v.key), a0=ks.indexOf("temp")>=0?"temp":ks[0], a1=ks.indexOf("feels_like")>=0?"feels_like":a0;
    const th=a0==="temp";
    const tx=[
      "duration("+a1+" > "+(th?"28":"1000")+") >= 10min",
      "duration(delta("+a0+", 1min) < -"+(th?"0.5":"50")+") > 5min",
      "max_over("+a0+", 1h) - min_over("+a0+", 1h) > "+(th?"3":"500"),
      "MERGE_GAP = 5min        # breaks under 5 min don't split a stretch",
      "MAX_EXCEPTIONS = 2      # up to 2 stray readings per stretch"];
    return '<div class="fl-h-sec"><b>'+esc(T("timeFns"))+'</b><ul>'+
      li("duration(c)","tDur")+li("delta(x, time)","tDelta")+li("min_over · max_over · avg_over · std_over · sum_over (x, time)","tOver")+'</ul>'+
      '<div>'+esc(T("tSet"))+'</div><ul>'+li("MERGE_GAP = 5min","tMerge")+li("MAX_EXCEPTIONS = 2","tExc")+'</ul>'+
      '<pre>'+esc(tx.join("\n"))+'</pre>'+
      '<div class="fl-h-note">'+esc(T("tGap"))+'</div></div>';
  }
  function helpHtml(){
    const v=vars.map(x=>{
      const al=(x.aliases||[]).filter(a=>a!=="feels");
      return '<li><code>'+esc(x.key)+'</code> '+esc(nm(x))+(x.unit?' ('+esc(x.unit)+')':'')+(al.length?' · <code>'+al.map(esc).join("</code>, <code>")+'</code>':'')+'</li>';
    }).join("");
    const ex=(cfg.examples||[]).map(e=>'<pre>'+esc(e)+'</pre>').join("");
    return '<div class="fl-h-sec"><b>'+esc(T("vars"))+'</b><ul>'+v+'</ul></div>'+
      '<div class="fl-h-sec"><b>'+esc(T("ops"))+'</b> <code>+ - * / % ^ ( )</code> · <code>&lt; &lt;= &gt; &gt;= == !=</code> · <code>and or not</code> (<code>&amp;&amp; || !</code>) · <code>20 &lt; temp &lt; 30</code></div>'+
      '<div class="fl-h-sec"><b>'+esc(T("fns"))+'</b> <code>'+(RX?RX.FUNCS:[]).join(" ")+'</code></div>'+
      '<div class="fl-h-sec"><b>'+esc(T("consts"))+'</b> <code>pi e true false inf</code></div>'+
      timeHelp()+
      '<div class="fl-h-sec"><b>'+esc(T("forms"))+'</b><div>'+esc(T("formA"))+'</div><pre>'+esc(cfg.exA||"")+'</pre>'+
      '<div>'+esc(T("formB"))+'</div><pre>'+esc(cfg.exB||"")+'</pre><div>'+esc(T("braces"))+'</div><pre>'+esc(cfg.exC||"")+'</pre>'+
      '<div class="fl-h-note">'+esc(T("missing"))+'</div></div>'+
      (ex?'<div class="fl-h-sec"><b>'+esc(T("examples"))+'</b>'+ex+'</div>':'');
  }
  function renderText(){
    $m("#flTitle").textContent=T("title"); $m("#flHint").textContent=T("hint");
    $m("#flHelpSum").textContent=T("help"); $m("#flHelpBody").innerHTML=helpHtml();
    $m("#flAdd").textContent="+ "+T("add"); $m("#flReset").textContent=T("reset");
    const c=$m("#flClose"); c.textContent="×"; c.setAttribute("aria-label",T("close"));
  }
  function renderList(){
    const box=$m("#flList"); box.innerHTML="";
    if(!rules.length){ const d=document.createElement("div"); d.className="hint fl-empty"; d.textContent=T("none"); box.appendChild(d); }
    rules.forEach(r=>box.appendChild(ruleEl(r)));
    paintStatus();
  }
  function setOpen(v){
    if(v){
      if(!openIds.size && rules.length<=2) rules.forEach(r=>openIds.add(r.id));
      modal.classList.add("open"); renderText(); renderList();
    } else modal.classList.remove("open");
  }
  document.getElementById("flOpen").onclick=()=>setOpen(true);
  $m("#flClose").onclick=()=>setOpen(false);
  $m("#flScrim").onclick=()=>setOpen(false);
  document.addEventListener("keydown",e=>{ if(e.key==="Escape" && modal.classList.contains("open")) setOpen(false); });
  $m("#flAdd").onclick=()=>{
    const used=rules.length, v0=vars[0];
    const r=mkRule({expr:v0.ex||(v0.key+" > 0"), color:PALETTE[used%PALETTE.length],
      targets:pick.filter(c=>(c.vars||[]).indexOf(v0.key)>=0).map(c=>c.key)});
    rules.push(r); openIds.add(r.id);
    save(page,rules); renderList(); renderSummary(); recompute();
    const last=$m("#flList").lastElementChild; if(last&&last.scrollIntoView) last.scrollIntoView({block:"nearest"});
    const n=last&&last.querySelector(".fl-name"); if(n) n.focus();
  };
  $m("#flReset").onclick=()=>{ rules=seeds(page); openIds.clear(); rules.forEach(r=>openIds.add(r.id)); save(page,rules); renderList(); renderSummary(); recompute(); };
  const ls=document.getElementById("langSel");
  if(ls) ls.addEventListener("change",()=>setTimeout(()=>{ renderSummary(); recompute(); if(modal.classList.contains("open")){ renderText(); renderList(); } },0));
  try{ if(/[?&]filters=1(?:&|$)/.test(location.search)) setOpen(true); }catch(e){}
  rules.forEach(comp);
  renderSummary();
  return api;
}

global.RoomFilters={mount, fill, _t:{computeSpans, computeSpansPred, windowStats,
  parseBound, seeds, chipText, rangeToExpr, migrateV1, load, save, key}};
if(typeof module!=="undefined" && module.exports) module.exports=global.RoomFilters;
})(typeof window!=="undefined"?window:globalThis);
