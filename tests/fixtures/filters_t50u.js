/* t45u/t46u/t49u/t50u — Highlight rules ("filters").
   t50u: rules may use time functions (duration, ddt, delta, since, latch, windows, span/seg_*)
   and Python-style def; the page evaluates each rule over the whole series at once
   (RoomExpr.evalRows).  Example rule 「冷氣（語言版）」 = ac_detect.py v3 in the language.
   t49u: a rule is an EXPRESSION over this page's sensors (see expr.js:
   tokenizer + parser + interpreter, no eval), e.g.  feels_like > 28 and hum > 60
   or an if/return block.  Samples where it is true are shaded on the chosen
   chart areas exactly like the AC band; the caption can show
   label · hours · % · count.  Per-rule time continuity (t46u): merge brief
   dips, then drop short segments (never across a real data gap).
   Client-side only; rules live in localStorage per page (key filters_v1_<page>,
   format v:2; v:1 range rules {v,lo,hi,share} are migrated on load and the
   original JSON is kept once under filters_v1_<page>_v1bak).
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
    minPre:"Min duration", minSuf:"min", gapPre:"Merge gaps <", gapSuf:"min",
    minTip:"After merging short dips, drop any segment shorter than this.",
    gapTip:"Dips shorter than this are treated as still true. Real data gaps are never merged.",
    ok:"✓ valid", uses:"uses", noVars:"uses no sensor", line:"Line {l}, col {c}: ", runErr:"While evaluating: ",
    notApplied:"not applied until fixed", noTarget:"pick at least one chart", expand:"Expand", collapse:"Collapse",
    unnamed:"(unnamed rule)", help:"Syntax help & examples", vars:"Variables on this page",
    ops:"Operators", fns:"Functions", consts:"Constants", forms:"Two forms",
    formA:"One expression — true/false:", formB:"Statements — if / elif / else, return, x = …; no return = false:",
    braces:"Braces work too:", missing:"A missing reading makes that moment not match.",
    examples:"Examples",
    timeFns:"Time functions — every time is in seconds; minute = 60, hour = 3600, day = 86400",
    tDur:"seconds c has been true without a break (0 when false now)",
    tDdt:"change of x per second (averaged over the last N s)",
    tDelta:"x now − x N seconds ago", tPrev:"x N seconds ago",
    tSince:"seconds since c was last true / until it is next true",
    tOver:"over the window from back seconds ago to ahead seconds later (ahead optional, may be negative)",
    tSma:"centred moving average, N seconds wide", tLatch:"turns true when on is true and stays true until off is true",
    tSeg:"length of / statistic of x over the stretch of c that contains now",
    tGap:"Time functions never reach across a real data gap.",
    tMin:"duration() shades only the part after the threshold. To shade the whole stretch use span(temp > 25) >= 5*minute or the Min duration box. With duration() you can usually set Min duration to 0.",
    defs:"Your own functions (Python syntax)",
    defNote:"def goes at the top level. A function sees its parameters, its own variables, the sensors and constants. Recursion up to 40 deep.",
    tern:"Conditional value", taint:"A variable set inside an if has a value only at the current moment, so it can't go inside a time function.",
    durHint:"uses duration(): Min duration is usually 0 here", slow:"{ms} ms to evaluate"
  },
  zh:{
    section:"標示", open:"規則…", title:"區間標示規則",
    hint:"把規則成立的時段標示出來。規則是用本頁感測器寫的判斷式。",
    add:"新增規則", reset:"還原範例規則", close:"關閉", del:"刪除規則",
    enable:"啟用規則", name:"規則名稱", label:"圖上文字（可放 emoji，可留空）", color:"顏色",
    expr:"判斷式", on:"標示在", hours:"時數", pct:"%數", count:"次數",
    summary:"{n} 條規則，啟用 {m} 條", summary1:"1 條規則，啟用 {m} 條", none:"尚無規則",
    minPre:"至少持續", minSuf:"分", gapPre:"中斷少於", gapSuf:"分視為連續",
    minTip:"合併短中斷之後，短於這個時間的區段會被丟掉。",
    gapTip:"不成立、但短於這個時間的中斷視為連續。真正的資料斷線不會合併。",
    ok:"✓ 正確", uses:"使用", noVars:"沒有用到感測器", line:"第 {l} 行第 {c} 字：", runErr:"計算時：",
    notApplied:"修正前不會套用", noTarget:"至少選一個圖表", expand:"展開", collapse:"收合",
    unnamed:"（未命名規則）", help:"語法說明與範例", vars:"本頁可用變數",
    ops:"運算子", fns:"函式", consts:"常數", forms:"兩種寫法",
    formA:"單一判斷式，結果為 true/false：", formB:"敘述：if / elif / else、return、x = …；沒有 return 視為 false：",
    braces:"也可以用大括號：", missing:"缺資料的時間點視為不成立。",
    examples:"範例",
    timeFns:"時間函式 — 時間一律用秒；minute = 60、hour = 3600、day = 86400",
    tDur:"c 連續成立了幾秒（現在不成立就是 0）",
    tDdt:"x 每秒的變化量（給 N 就是最近 N 秒的平均）",
    tDelta:"現在的 x − N 秒前的 x", tPrev:"N 秒前的 x",
    tSince:"距離上次 c 成立幾秒 / 距離下次成立幾秒",
    tOver:"從 back 秒前到 ahead 秒後這段時間裡（ahead 可省略、可為負）",
    tSma:"N 秒寬、置中的移動平均", tLatch:"on 成立就變 true，一直維持到 off 成立",
    tSeg:"現在所在這一段 c 的長度 / 這段裡 x 的統計",
    tGap:"時間函式不會跨過資料斷線。",
    tMin:"duration() 只會標出「滿門檻之後」那段；要把整段都標出來，用 span(temp > 25) >= 5*minute 或「至少持續」欄位。用 duration() 時「至少持續」通常設 0。",
    defs:"自訂函式（Python 語法）",
    defNote:"def 寫在最外層。函式看得到參數、自己的變數、感測器和常數；可以遞迴（最多 40 層）。",
    tern:"條件取值", taint:"在 if 裡指定的變數只有「當下」的值，不能放進時間函式。",
    durHint:"用了 duration()：這裡「至少持續」通常設 0", slow:"計算 {ms} ms"
  }
};
function lang(){ try{ return localStorage.getItem("lang")==="zh"?"zh":"en"; }catch(e){ return "en"; } }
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
/* Unbridged sample-to-sample intervals (the 3× spacing rule).  refineSpans
   must never merge across one of these, even if the clock gap is short
   enough to pass the "merge gaps" setting. */
function sampleGaps(pts){
  const n=pts?pts.length:0, out=[];
  if(n<2) return out;
  const dt=new Array(n-1);
  for(let i=0;i<n-1;i++) dt[i]=pts[i+1][0]-pts[i][0];
  const bridged=i=>{
    const d=dt[i]; if(!(d>0)) return true;
    const a=i>0?dt[i-1]:0, b=i<n-2?dt[i+1]:0, ref=Math.max(a,b);
    return ref===0 ? true : d<=3*ref;
  };
  for(let i=0;i<n-1;i++) if(!bridged(i)) out.push([pts[i][0], pts[i+1][0]]);
  return out;
}
function overlapsGap(a,b,gaps){
  if(!gaps) return false;
  for(const g of gaps){ if(Math.min(b,g[1])>Math.max(a,g[0])) return true; }
  return false;
}
/* Merge short out-of-range dips first, then drop short segments.
   minDurS / mergeGapS are in seconds; 0 leaves that step off.
   A dip is merged only when its length is strictly < mergeGapS and the
   hole is not a real data gap.  A segment is kept when its length is
   >= minDurS ("shorter than" is dropped). */
function refineSpans(spans, minDurS, mergeGapS, gaps){
  if(!spans || !spans.length) return [];
  const out=spans.map(s=>[s[0],s[1]]);
  const mg=+mergeGapS||0, md=+minDurS||0;
  if(mg>0){
    for(let i=0;i<out.length-1;){
      const hole=out[i+1][0]-out[i][1];
      if(hole>=0 && hole<mg && !overlapsGap(out[i][1], out[i+1][0], gaps)){
        out[i][1]=out[i+1][1];
        out.splice(i+1,1);
      }else i++;
    }
  }
  return md>0 ? out.filter(s=>s[1]-s[0]>=md) : out;
}
/* Raw spans + continuity.  minMin / gapMin are minutes (0 = off). */
function ruleSpans(pts, col, lo, hi, minMin, gapMin){
  return refineSpans(computeSpans(pts, col, lo, hi),
    (minMin||0)*60, (gapMin||0)*60, sampleGaps(pts));
}
function predSpans(pts, pred, minMin, gapMin){
  return refineSpans(computeSpansPred(pts, pred), (minMin||0)*60, (gapMin||0)*60, sampleGaps(pts));
}
function clampMin(v){
  const n=Number(v);
  if(!isFinite(n) || n<0) return 0;
  return Math.min(n, 24*60);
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
const DEF_MIN=5, DEF_GAP=5;                // t49u: new rules = at least 5 min, merge gaps < 5 min
function mkRule(o){
  return Object.assign({id:newId(), on:true, name:"", expr:"", color:PALETTE[0], label:"", targets:[],
    showH:false, showP:false, showN:false, minDur:DEF_MIN, gapMin:DEF_GAP}, o||{});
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
    mkRule({name:"體感太熱", expr:"feels_like > 28", color:"#dc2626", label:"🥵", targets:["temp","hum"],
      showH:true, showP:true, showN:false, minDur:10, gapMin:10}),
    mkRule({name:"悶熱 (if/return 範例)", on:false, color:"#0891b2", label:"💦", targets:["temp","hum"],
      expr:"# warm and humid\nif temp > 26 and hum > 65:\n    return true\nreturn false",
      showH:true, showP:false, showN:false, minDur:DEF_MIN, gapMin:DEF_GAP}),
    acLangRule()];
  if(page==="air") return [mkRule({name:"eCO₂ 太高", expr:"eco2 > 1000", color:"#f59e0b", label:"",
      targets:["eco2"], showH:false, showP:false, showN:false, minDur:DEF_MIN, gapMin:DEF_GAP})];
  return [];
}
/* t50u: the AC detector v3 written in the rule language (example, off by default).
   The original detector (ac_detect.py, /api/ac, the blue ❄ band) is unchanged. */
const AC_LANG_ID="ac_lang_t50u";
const AC_LANG_SRC="# 冷氣（語言版）— 照 ac_detect.py v3 改寫；原本的偵測器 / api/ac 不動\n# 單位：秒（minute = 60, hour = 3600）\n\ndef ah(t, rh):                       # 絕對濕度 g/m³\n    es = 6.112 * exp(17.67 * t / (t + 243.5))\n    return 216.7 * (rh / 100 * es) / (t + 273.15)\n\n# 平滑（Python: sT / smT / smAH / oscT）\nst  = sma(temp, 3*minute)\nsmt = sma(temp, 9*minute)\nsah = sma(ah(temp, hum), 9*minute)\nosc = sma(abs(temp - sma(temp, 31*minute)), 21*minute)\ndT  = delta(smt, 15*minute)\ndAH = delta(sah, 15*minute)\n\n# 1) 觸發：快速降溫（或鋸齒恆溫中重新進入）\ntrig = (dT <= -0.55 and dAH <= -0.45) or dT <= -0.9\n    or (smt <= 29.2 and osc >= 0.12 and dT <= -0.25 and sah <= 18.5)\n\n# 2) 起點 = 觸發前 25 分鐘內的最高點，且之後 50 分鐘內真的降下去\nu = until(trig)\ncool = temp - min_over(smt, 0, 50*minute)\ncah  = sah - min_over(sah, 0, 50*minute)\nconfirmed = cool >= 1.4 or (cool >= 0.9 and (cah >= 0.5 or max_over(osc, 0, 50*minute) >= 0.12))\npeak = u <= 25*minute and temp > max_over(temp, -1*minute, u) and confirmed\nstart = peak or since(peak) + u <= 25*minute\n\n# 3) 鋸齒的谷 / 峰（明顯的局部極值）\ntrough = st == min_over(st, 3*minute, 3*minute)\n    and max_over(st, 18*minute, -1*minute) - st >= 0.2\n    and max_over(st, -1*minute, 18*minute) - st >= 0.16\ncrest = not trough and st == max_over(st, 3*minute, 3*minute)\n    and st - min_over(st, 18*minute, -1*minute) >= 0.2\n    and st - min_over(st, -1*minute, 18*minute) >= 0.16\ndrop6 = delta(st, 6*minute) <= -0.22\nevt = drop6 or trough                # 還在冷的證據\n\n# 4) 結束：回溫(SUSPECT) 持續一段時間才算關\ntr_lvl = min_over(st if trough else inf, hour, -3*minute)\ntr_lvl = tr_lvl if tr_lvl < inf else prev(st, since(evt))\npk_lvl = max_over(st if crest else -inf, hour, -3*minute)\npk_lvl = pk_lvl if pk_lvl > -inf else tr_lvl + 0.8\nidle = since(evt or trig)\nwarm = (st - pk_lvl >= 0.35 and delta(smt, 15*minute) >= 0.18 and st >= 28)\n    or (idle >= 35*minute and st >= tr_lvl + 0.55)\nsus = latch(warm and not start, drop6 or prev(trough, 3*minute) or start)\noff = sus and (duration(sus) >= 25*minute or st >= 29.6\n    or (duration(sus) >= 18*minute and delta(smt, 15*minute) >= 0.3))\non = latch(start, off)\nrun = on and until(evt) <= until(not on)    # 結尾裁到最後一次降溫\n\n# 5) 整段的門檻（Python accept_run）\nif not run:\n    return false\ndur = span(run)\ndrop = seg_first(run, temp) - seg_min(run, smt)\nsaw_n = seg_sum(run, trough)\nmosc = seg_avg(run, osc)\nah_ok = seg_first(run, sah) - seg_last(run, sah) >= 0.3\nsaw_ok = saw_n >= 2 and mosc >= 0.08\nstrong = saw_n >= 4 and mosc >= 0.12\nif dur < 25*minute or dur > 16*hour:\n    return false\nif drop < 2.0 or seg_min(run, temp) < 18:\n    return false\nif drop < 3.0 and not strong:\n    return false\nif not ((drop >= 0.9 and (ah_ok or saw_ok)) or (strong and saw_n >= 3)):\n    return false\nif dur < 45*minute and not (strong or (drop >= 1.4 and ah_ok)):\n    return false\n# v3 降溫證據：某 60 分鐘內 降 ≥2°C、絕對濕度降 ≥2.5、其中 15 分鐘降 ≥1.2°C\npd = delta(smt, hour) <= -2.0 and delta(sah, hour) <= -2.5\n    and max_over(-delta(smt, 15*minute), hour) >= 1.2\nreturn seg_max(run, max_over(pd, 10*minute)) > 0";
function acLangRule(){
  return mkRule({id:AC_LANG_ID, name:"冷氣（語言版）", on:false, color:"#7c3aed", label:"🧊", targets:["temp","hum"],
    expr:AC_LANG_SRC, showH:true, showP:true, showN:true, minDur:25, gapMin:30});
}
/* add it once to an existing temp-page rule list (never re-added after the user deletes it) */
function addAcLangOnce(page, rules){
  if(page!=="temp") return false;
  const flag=key(page)+"_t50u";
  try{ if(localStorage.getItem(flag)!=null) return false; localStorage.setItem(flag,"1"); }catch(e){ return false; }
  if(rules.some(r=>r.id===AC_LANG_ID)) return false;
  rules.push(acLangRule()); return true;
}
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
function load(page){
  try{
    const raw=localStorage.getItem(key(page));
    if(raw!=null){
      const j=JSON.parse(raw);
      if(j && Array.isArray(j.rules)){
        let migrated=false;
        const rules=j.rules.map(r=>{
          let ex=r.expr, tg=r.targets, nm=r.name; const v1=typeof ex!=="string";
          if(v1){ const m=migrateV1(page,r); ex=m.expr; tg=m.targets; nm=m.name; migrated=true; }   // v1 missing minDur/gapMin stay 0 (old behaviour)
          return mkRule({
            id:String(r.id||newId()), on:!!r.on, name:String(nm||"").slice(0,60), expr:String(ex).slice(0,4000),
            color:/^#[0-9a-f]{6}$/i.test(r.color)?r.color:PALETTE[0], label:String(r.label||"").slice(0,40),
            targets:cleanTargets(page,tg), showH:!!r.showH, showP:!!r.showP, showN:!!r.showN,
            minDur:r.minDur==null&&!v1?DEF_MIN:clampMin(r.minDur), gapMin:r.gapMin==null&&!v1?DEF_GAP:clampMin(r.gapMin)});
        });
        if(migrated){
          try{ if(localStorage.getItem(key(page)+"_v1bak")==null) localStorage.setItem(key(page)+"_v1bak", raw); }catch(e){}
        }
        const added=addAcLangOnce(page, rules);
        if(migrated||added) save(page, rules);
        return rules;
      }
    }
  }catch(e){}
  return seeds(page);
}
function save(page, rules){
  try{
    localStorage.setItem(key(page), JSON.stringify({v:2, rules:rules.map(r=>({
      id:r.id, on:r.on, name:r.name, expr:r.expr, color:r.color, label:r.label, targets:r.targets,
      showH:r.showH, showP:r.showP, showN:r.showN,
      minDur:clampMin(r.minDur), gapMin:clampMin(r.gapMin)}))}));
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
      spansOf[r.id]=refineSpans(computeSpansPred(pts,(row,i)=>m[i]===1), (r.minDur||0)*60, (r.gapMin||0)*60, sampleGaps(pts));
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
    if(c.series && c.form==="expr" && /\bduration\s*\(/.test(r.expr) && r.minDur>0) h+=' <span class="fl-warn">· '+esc(T("durHint"))+'</span>';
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
      '<div class="fl-r4">'+
      '<label class="fl-time" title="'+esc(T("minTip"))+'"><span>'+esc(T("minPre"))+'</span><input type="number" class="fl-min" min="0" max="1440" step="1" inputmode="decimal"><span>'+esc(T("minSuf"))+'</span></label>'+
      '<label class="fl-time" title="'+esc(T("gapTip"))+'"><span>'+esc(T("gapPre"))+'</span><input type="number" class="fl-gap" min="0" max="1440" step="1" inputmode="decimal"><span>'+esc(T("gapSuf"))+'</span></label></div>'+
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
    q(".fl-min").value=String(r.minDur||0);
    q(".fl-gap").value=String(r.gapMin||0);
    const mins=(sel,prop)=>{
      const inp=q(sel);
      const apply=()=>{
        const raw=String(inp.value).trim();
        if(raw===""){ r[prop]=0; inp.classList.remove("bad"); persist(); return; }
        const v=Number(raw);
        if(!isFinite(v) || v<0){ inp.classList.add("bad"); return; }
        inp.classList.remove("bad"); r[prop]=clampMin(v); persist();
      };
      inp.oninput=apply;
      inp.onblur=()=>{ apply(); inp.value=String(r[prop]||0); inp.classList.remove("bad"); };
    };
    mins(".fl-min","minDur"); mins(".fl-gap","gapMin");
    q(".fl-del").onclick=()=>{ rules=rules.filter(x=>x!==r); openIds.delete(r.id); save(page,rules); renderList(); renderSummary(); recompute(); };
    setTimeout(()=>grow(ta),0);
    return el;
  }
  function timeHelp(){
    const li=(sig,k)=>'<li><code>'+esc(sig)+'</code> '+esc(T(k))+'</li>';
    /* examples use this page's sensors */
    const ks=vars.map(v=>v.key), a0=ks[0], a1=ks[1]||ks[0];
    const zh=lang()==="zh";
    const tx= ks.indexOf("temp")>=0 && ks.indexOf("hum")>=0 ?
      ["duration(temp > 25) > 5*60", "ddt(temp, 15*minute) * hour < -2      # "+(zh?"每小時降 2°C 以上":"falling > 2 °C per hour"),
       "delta(hum, 10*minute) >= 8", "latch(temp > 28, temp < 26.5)"] :
      ["duration("+a0+" > 1000) > 5*60", "ddt("+a0+", 15*minute) * hour > 100", "delta("+a1+", 10*minute) >= 50", "latch("+a0+" > 1000, "+a0+" < 800)"];
    const dx= ks.indexOf("temp")>=0 && ks.indexOf("hum")>=0 ?
      "def ah(t, rh):          # "+(zh?"絕對濕度 g/m³":"absolute humidity g/m³")+"\n    es = 6.112 * exp(17.67 * t / (t + 243.5))\n    return 216.7 * (rh / 100 * es) / (t + 273.15)\n\ndef smooth(x):\n    return sma(x, 9*minute)\n\ndelta(smooth(ah(temp, hum)), hour) <= -2.5" :
      "def smooth(x):\n    return sma(x, 9*minute)\n\ndef rising(x, n):\n    if delta(x, n) > 0:\n        return true\n    return false\n\nrising(smooth("+a0+"), 10*minute)";
    return '<div class="fl-h-sec"><b>'+esc(T("timeFns"))+'</b><ul>'+
      li("duration(c)","tDur")+li("ddt(x) · ddt(x, N)","tDdt")+li("delta(x, N)","tDelta")+li("prev(x, N)","tPrev")+
      li("since(c) · until(c)","tSince")+li("min_over / max_over / avg_over / sum_over(x, back, ahead)","tOver")+
      li("sma(x, N)","tSma")+li("latch(on, off)","tLatch")+
      li("span(c) · seg_first / seg_last / seg_min / seg_max / seg_avg / seg_sum(c, x)","tSeg")+'</ul>'+
      '<pre>'+esc(tx.join("\n"))+'</pre>'+
      '<div class="fl-h-note">'+esc(T("tGap"))+' '+esc(T("tMin"))+'</div></div>'+
      '<div class="fl-h-sec"><b>'+esc(T("defs"))+'</b><pre>'+esc(dx)+'</pre>'+
      '<div class="fl-h-note">'+esc(T("defNote"))+'</div></div>'+
      '<div class="fl-h-sec"><b>'+esc(T("tern"))+'</b> <code>a if cond else b</code> · <code>'+esc("min_over("+a0+" if "+a1+" > 70 else inf, hour)")+'</code>'+
      '<div class="fl-h-note">'+esc(T("taint"))+'</div></div>';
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
      '<div class="fl-h-sec"><b>'+esc(T("consts"))+'</b> <code>pi e true false inf</code> · <code>minute hour day</code> · <code>True False</code></div>'+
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

global.RoomFilters={mount, fill, _t:{computeSpans, computeSpansPred, sampleGaps, refineSpans, ruleSpans, predSpans, windowStats,
  parseBound, seeds, chipText, clampMin, rangeToExpr, migrateV1, load, save, key, DEF_MIN, DEF_GAP, AC_LANG_SRC, AC_LANG_ID, acLangRule}};
if(typeof module!=="undefined" && module.exports) module.exports=global.RoomFilters;
})(typeof window!=="undefined"?window:globalThis);
