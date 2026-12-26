/* t53u "Add page" wizard: name → values → reading tiles → charts → review.
   Produces a registry entry {type:"custom", page:"page.html?id=<id>", layout:{values,tiles,charts}}
   that devreg.py validates again on PUT. Also used to edit an existing user page.
   Pure helpers (newPageId, toDevice, fromDevice, checkStep) are exported for tests. */
(function(G){
"use strict";
const T={
  en:{wzTitleNew:"Add page", wzTitleEdit:"Edit page", wzStep:"Step {i} of {n}", wzBack:"Back", wzNext:"Next", wzCancel:"Cancel", wzCreate:"Create page", wzSave:"Save changes",
    wzS1:"Name", wzS2:"Values", wzS3:"Tiles", wzS4:"Charts", wzS5:"Review",
    wzName:"Page name", wzNamePh:"e.g. Bedroom overview", wzShow:"Show in the top bar",
    wzValsHint:"Pick the values this page uses. Later steps only offer these.",
    wzReal:"measured", wzSimShort:"simulated", wzSim:"simulated · no sensor yet",
    wzTilesN:"How many reading tiles", wzTile:"Tile {i}",
    wzChartsN:"How many charts", wzChart:"Chart {i}", wzChartTitle:"Title (optional)", wzSeries:"Lines (max 4) and colours",
    wzSum:"Values {n} · tiles {t} · charts {c}", wzSumVals:"Values", wzSumTiles:"Tiles", wzSumCharts:"Charts", wzNone:"none",
    wzSimNote:"Simulated values are demo data until a BH1750 / ENS160 is wired; the page marks them “simulated”.",
    er_name:"Give the page a name (up to 40 characters).", er_values:"Choose at least one value.", er_tiles:"Each tile needs a value.",
    er_series:"Every chart needs 1–4 lines.", er_empty:"Add at least one reading tile or one chart.", er_color:"Colours must be #rrggbb.",
    wzDerived:"Derived readings", wzDerHint:"A formula over two or more sensor readings, e.g. aht21.temp - temp or dew_point(aht21.temp, aht21.hum) - dew_point(temp, hum). Use + - * /, parentheses and apparent_temp, dew_point, magnus_rh, abs, min, max, round, clamp, exp, log, sqrt; readings are <sensor>.<key>. Computed when the page loads (never stored): a value is only shown when every sensor it reads has a fresh sample (within max(180 s, 2 x its sampling interval)).",
    wzDerScript:"Per-sensor formulas (stored with every sample, e.g. a calibrated temperature) are set on the",
    wzDerAdd:"Add derived reading", wzDerLabel:"Label", wzDerUnit:"Unit", wzDerExpr:"Expression", wzDerRemove:"Remove", wzDerOk:"uses {r}",
    wzDerTag:"derived", wzType:"Chart type", wzRange:"Time range", wzTline:"Line", wzTarea:"Area", wzTbar:"Bar", wzTvalue:"Value tile",
    wzRpage:"Page range (buttons on the page)", wzR1h:"Last 1 h", wzR6h:"Last 6 h", wzR1d:"Last day", wzR7d:"Last 7 days",
    er_derived:"Each derived reading needs a label and a valid expression over known readings."}
};
if(G.I18N){ for(const l of Object.keys(T)) Object.assign(G.I18N[l]||(G.I18N[l]={}), T[l]); }
const MAX_TILES=8, MAX_CHARTS=6, MAX_SERIES=4;
/* module groups shown in step 2 (truthful model names) */
const MODULES=[{model:"AHT20", src:"temp", keys:["temp","hum","feels_like"]},
               {model:"BH1750", src:"light", keys:["lux"]},
               {model:"ENS160", src:"air", keys:["eco2","tvoc","aqi"]}];
const CAT=()=> (G.RoomNav&&G.RoomNav.VALUES)||{};
/* t61u: derived readings of the page being edited count as values too */
let CUR_DER=[];
const DERV=()=>{ const o={}; for(const d of CUR_DER) o[d.key]={label:d.label, unit:d.unit, color:d.color, src:"derived", digits:d.decimals}; return o; };
const VAL=()=> Object.assign({}, CAT(), DERV());
const TYPES=["line","area","bar","value"], RANGES=["page","1h","6h","1d","7d"];
const DRV=()=>G.RoomDerive||(typeof require!=="undefined"?require("./derive.js"):null);
function derivedKey(label, list, self){
  let b="="+(String(label||"").toLowerCase().replace(/[^a-z0-9]+/g,"_").replace(/^_+|_+$/g,"").slice(0,20)||"calc");
  if(!/^=[a-z]/.test(b)) b="=calc_"+b.slice(1);
  b=b.slice(0,24); const taken=new Set((list||[]).filter(d=>d!==self).map(d=>d.key));
  if(!taken.has(b)) return b; for(let n=2;;n++){ const k=b.slice(0,21)+"_"+n; if(!taken.has(k)) return k; }
}
/* {ok, refs, error} for one derived reading against the catalog */
function checkDerived(d){
  const p=DRV().parse(d.expr||""); if(!p.ok) return {ok:false, error:p.error};
  const bad=p.refs.filter(r=>!CAT()[r]); if(bad.length) return {ok:false, error:"unknown reading "+bad.join(", ")};
  return {ok:true, refs:p.refs};
}
/* t59u: model names from the sensor definitions, plus user simulated definitions */
function modules(){
  const S=G.RoomSensors, out=MODULES.map(m=>{ const id=S?S.BUILTIN_SRC[m.src]:null; const d=id&&S.get(id); return Object.assign({}, m, {model:(d&&d.model)||m.model}); });
  /* t88u: every other sensor definition (simulated or real, e.g. the AHT21 combo board) is a module of its own */
  if(S) for(const d of S.defs()) if(!Object.values(S.BUILTIN_SRC).includes(d.id) && d.kind==="sensor" && (d.mode==="simulated"||d.mode==="real"))
    out.push({model:d.model+" · "+d.name, src:d.id, keys:(d.values||[]).map(v=>d.id+"."+v.key).filter(k=>VAL()[k])});
  return out.filter(m=>m.keys.length);
}
const lang=()=>(typeof RoomI18n!=="undefined"?RoomI18n.lang():"en");
const tr=k=>(T[lang()]&&T[lang()][k])||T.en[k]||k;
const fmt=(k,o)=>{ let s=tr(k); for(const x in o) s=s.split("{"+x+"}").join(o[x]); return s; };

function newPageId(name, devices){
  let b=String(name||"").toLowerCase().replace(/[^a-z0-9]+/g,"-").replace(/^-+|-+$/g,"").slice(0,24);
  if(!/^[a-z]/.test(b)) b="page";
  const taken=new Set((devices||[]).map(d=>d.id));
  if(!taken.has(b)) return b;
  for(let n=2;;n++){ const id=b+"-"+n; if(!taken.has(id)) return id; }
}
function blank(){ return {id:null, name:"", visible:true, derived:[], values:["temp","hum"], tiles:["temp","hum"], charts:[{title:"", series:[{value:"temp",color:"#e0663d"},{value:"hum",color:"#2f7fd1"}]}]}; }
function fromDevice(d){
  const L=d.layout||{};
  return {id:d.id, name:d.name||"", visible:!!(d.nav&&d.nav.visible), values:(L.values||[]).slice(), tiles:(L.tiles||[]).slice(),
    derived:(L.derived||[]).map(x=>({key:x.key, label:x.label||"", unit:x.unit||"", decimals:x.decimals!=null?x.decimals:1, color:x.color||"#5b6b7a", expr:x.expr||""})),
    charts:(L.charts||[]).map(c=>({title:c.title||"", type:c.type||"line", range:c.range||"page", series:c.series.map(s=>({value:s.value,color:s.color}))}))};
}
/* keep tiles / chart series consistent with the chosen values */
function prune(st){
  CUR_DER=st.derived||[];
  const dk=CUR_DER.map(d=>d.key);   // derived readings are always part of the page values
  st.values=st.values.filter(v=>CAT()[v]).concat(dk);
  const ok=new Set(st.values);
  st.tiles=st.tiles.map(v=>ok.has(v)?v:st.values[0]);
  st.charts.forEach(c=>{ c.series=c.series.filter(s=>ok.has(s.value));
    if(!c.series.length&&st.values.length){ const v=st.values[0]; c.series.push({value:v,color:(VAL()[v]||{}).color||"#2563eb"}); } });
  return st;
}
function checkStep(st, step){
  if(st.derived) CUR_DER=st.derived;
  const V=VAL();
  if(step===1){ const n=(st.name||"").trim(); if(!n||n.length>40||/[\x00-\x1f]/.test(n)) return "er_name"; }
  if(step===2){
    for(const d of st.derived||[]){ if(!(d.label||"").trim() || !/^=[a-z][a-z0-9_]{0,23}$/.test(d.key||"") || !checkDerived(d).ok || !/^#[0-9a-fA-F]{6}$/.test(d.color||"")) return "er_derived"; }
    if(!st.values.length || st.values.some(v=>!V[v])) return "er_values";
  }
  if(step===3){ if(st.tiles.length>MAX_TILES || st.tiles.some(v=>!st.values.includes(v))) return "er_tiles"; }
  if(step===4){
    if(st.charts.length>MAX_CHARTS) return "er_series";
    for(const c of st.charts){
      if(!c.series.length||c.series.length>MAX_SERIES) return "er_series";
      if((c.type&&!TYPES.includes(c.type))||(c.range&&!RANGES.includes(c.range))) return "er_series";
      if(c.series.some(s=>!/^#[0-9a-fA-F]{6}$/.test(s.color))) return "er_color";
    }
    if(!st.tiles.length && !st.charts.length) return "er_empty";
  }
  if(step===5){ for(let i=1;i<5;i++){ const e=checkStep(st,i); if(e) return e; } }
  return null;
}
function toDevice(st, devices){
  if(st.derived) CUR_DER=st.derived;
  const id=st.id||newPageId(st.name, devices);
  const used=[].concat(...st.values.map(v=>{ const d=(st.derived||[]).find(x=>x.key===v); return d?(checkDerived(d).refs||[]):[v]; }));
  const real=used.some(v=>(CAT()[v]||{}).src==="temp");
  const old=(devices||[]).find(d=>d.id===id);
  const order=old?old.nav.order:Math.max(0,...(devices||[]).map(d=>(d.nav&&d.nav.order)||0))+1;
  return {id, type:"custom", name:st.name.trim().slice(0,40), icon:"", page:"page.html?id="+id,
    nav:{visible:!!st.visible, order}, builtin:false, source:{kind:real?"real":"simulated", model:""},
    layout:{values:st.values.slice(), tiles:st.tiles.slice(),
      charts:st.charts.map(c=>({title:(c.title||"").trim().slice(0,40), type:c.type||"line", range:c.range||"page", series:c.series.map(s=>({value:s.value,color:s.color.toLowerCase()}))})),
      derived:(st.derived||[]).map(d=>({key:d.key, label:(d.label||"").trim().slice(0,24), unit:(d.unit||"").trim().slice(0,12), decimals:d.decimals!=null?d.decimals:1, color:(d.color||"#5b6b7a").toLowerCase(), expr:(d.expr||"").trim()}))}};
}

/* ---------------- DOM ---------------- */
const el=(tag,cls,txt)=>{ const e=document.createElement(tag); if(cls) e.className=cls; if(txt!=null) e.textContent=txt; return e; };
const vlabel=k=>{ const d=CUR_DER.find(x=>x.key===k); if(d) return d.label||k.slice(1); return G.RoomNav?G.RoomNav.valueLabel(k,lang()):k; };
const vunit=k=>{ const u=(VAL()[k]||{}).unit; return u?" ("+u+")":""; };
function numSelect(max,cur,on){ const s=el("select","wz-num"); for(let i=0;i<=max;i++){ const o=el("option",null,String(i)); o.value=i; s.appendChild(o); } s.value=String(cur); s.onchange=()=>on(+s.value); return s; }
function valSelect(vals,cur,on){ const s=el("select"); for(const v of vals){ const o=el("option",null,vlabel(v)+vunit(v)); o.value=v; s.appendChild(o); } s.value=cur; s.onchange=()=>on(s.value); return s; }

function open(existing, onSubmit){
  const st=existing?fromDevice(existing):blank();
  CUR_DER=st.derived;
  const editing=!!existing;
  let step=1;
  const root=el("div","hm-modal open"); root.id="wizModal"; root.setAttribute("role","dialog"); root.setAttribute("aria-modal","true");
  const scrim=el("div","hm-scrim"), box=el("div","hm-box wz-box");
  root.appendChild(scrim); root.appendChild(box); document.body.appendChild(root);
  const close=()=>{ root.remove(); document.removeEventListener("keydown",key); };
  const key=e=>{ if(e.key==="Escape") close(); };
  document.addEventListener("keydown",key); scrim.onclick=close;
  function render(){
    box.textContent="";
    const head=el("div","hm-mhead"); head.appendChild(el("h3",null,tr(editing?"wzTitleEdit":"wzTitleNew")));
    const x=el("button","hm-x","×"); x.type="button"; x.setAttribute("aria-label",tr("wzCancel")); x.onclick=close; head.appendChild(x); box.appendChild(head);
    const steps=el("ol","wz-steps");
    for(let i=1;i<=5;i++){ const li=el("li",i===step?"on":(i<step?"done":""),tr("wzS"+i)); steps.appendChild(li); }
    box.appendChild(steps);
    box.appendChild(el("div","wz-stepno",fmt("wzStep",{i:step,n:5})));
    const body=el("div","wz-body"); box.appendChild(body);
    const err=el("p","wz-err"); err.setAttribute("role","alert");
    if(step===1){
      const lab=el("label","wz-field"); lab.appendChild(el("span",null,tr("wzName")));
      const inp=el("input"); inp.type="text"; inp.maxLength=40; inp.value=st.name; inp.placeholder=tr("wzNamePh"); inp.id="wzName";
      inp.oninput=()=>{ st.name=inp.value; }; inp.onkeydown=e=>{ if(e.key==="Enter") next(); };
      lab.appendChild(inp); body.appendChild(lab);
      const c=el("label","wz-check"); const cb=el("input"); cb.type="checkbox"; cb.checked=st.visible; cb.onchange=()=>{ st.visible=cb.checked; };
      c.appendChild(cb); c.appendChild(el("span",null,tr("wzShow"))); body.appendChild(c);
      setTimeout(()=>inp.focus(),0);
    }else if(step===2){
      for(const m of modules()){
        const g=el("fieldset","wz-mod"); const lg=el("legend");
        lg.appendChild(el("b",null,m.model)); lg.appendChild(el("span","wz-tag "+(m.src==="temp"?"real":"sim"),m.src==="temp"?tr("wzReal"):tr("wzSim")));
        g.appendChild(lg);
        for(const k of m.keys){
          const c=el("label","wz-check"); const cb=el("input"); cb.type="checkbox"; cb.value=k; cb.checked=st.values.includes(k);
          cb.onchange=()=>{ const all=Object.keys(VAL()); const set=new Set(st.values); cb.checked?set.add(k):set.delete(k); st.values=all.filter(v=>set.has(v)); };
          c.appendChild(cb); c.appendChild(el("span",null,vlabel(k)+vunit(k))); g.appendChild(c);
        }
        body.appendChild(g);
      }
      /* t61u: derived readings */
      const dg=el("fieldset","wz-mod wz-der"); const dl=el("legend"); dl.appendChild(el("b",null,tr("wzDerived"))); dl.appendChild(el("span","wz-tag",tr("wzDerTag")));
      if(typeof infoTip==="function"){ const sn=el("p"); sn.appendChild(document.createTextNode(tr("wzDerScript")+" ")); const sa=el("a",null,"Sensors"); sa.href="sensors.html"; sn.appendChild(sa);
        dl.appendChild(infoTip([tr("wzValsHint"), tr("wzSimNote"), tr("wzDerHint"), sn])); }
      dg.appendChild(dl);
      st.derived.forEach((d,i)=>{
        const row=el("div","wz-derrow"); row.dataset.key=d.key;
        const f=(lab,inp)=>{ const l=el("label","wz-field"); l.appendChild(el("span",null,lab)); l.appendChild(inp); return l; };
        const li=el("input"); li.type="text"; li.maxLength=24; li.value=d.label; li.className="wz-dlabel";
        const ui=el("input"); ui.type="text"; ui.maxLength=12; ui.value=d.unit; ui.className="wz-dunit";
        const ei=el("input"); ei.type="text"; ei.maxLength=200; ei.value=d.expr; ei.className="wz-dexpr"; ei.spellcheck=false; ei.placeholder="aht21.temp - temp";
        const ci=el("input","wz-color"); ci.type="color"; ci.value=d.color; ci.setAttribute("aria-label",tr("wzDerLabel")+" colour");
        const msg=el("span","wz-dmsg");
        const show=()=>{ const c=checkDerived(d); msg.textContent=c.ok?fmt("wzDerOk",{r:c.refs.join(", ")}):c.error; msg.classList.toggle("bad",!c.ok); };
        li.oninput=()=>{ const old=d.key; d.label=li.value; d.key=derivedKey(d.label, st.derived, d);
          st.values=st.values.map(v=>v===old?d.key:v); st.tiles=st.tiles.map(v=>v===old?d.key:v); st.charts.forEach(c=>c.series.forEach(z=>{ if(z.value===old) z.value=d.key; })); };
        ui.oninput=()=>{ d.unit=ui.value; }; ei.oninput=()=>{ d.expr=ei.value; show(); }; ci.oninput=()=>{ d.color=ci.value; };
        const rm=el("button","sm",tr("wzDerRemove")); rm.type="button"; rm.onclick=()=>{ st.derived.splice(i,1); prune(st); render(); };
        row.appendChild(f(tr("wzDerLabel"),li)); row.appendChild(f(tr("wzDerUnit"),ui)); row.appendChild(f(tr("wzDerExpr"),ei)); row.appendChild(ci); row.appendChild(rm); row.appendChild(msg);
        dg.appendChild(row); show();
      });
      if(st.derived.length<6){ const ad=el("button","sm",tr("wzDerAdd")); ad.type="button"; ad.id="wzDerAdd";
        ad.onclick=()=>{ const d={label:"Difference", unit:"", decimals:1, color:"#5b6b7a", expr:""}; d.key=derivedKey(d.label, st.derived, d); st.derived.push(d); prune(st); render(); }; dg.appendChild(ad); }
      body.appendChild(dg);
    }else if(step===3){
      const r=el("label","wz-field wz-inline"); r.appendChild(el("span",null,tr("wzTilesN")));
      r.appendChild(numSelect(MAX_TILES, st.tiles.length, n=>{ while(st.tiles.length<n) st.tiles.push(st.values[st.tiles.length%st.values.length]); st.tiles.length=n; render(); }));
      body.appendChild(r);
      const prev=el("div","wz-tiles");
      st.tiles.forEach((v,i)=>{ const f=el("label","wz-field wz-inline"); f.appendChild(el("span",null,fmt("wzTile",{i:i+1})));
        f.appendChild(valSelect(st.values,v,nv=>{ st.tiles[i]=nv; })); prev.appendChild(f); });
      body.appendChild(prev);
    }else if(step===4){
      const r=el("label","wz-field wz-inline"); r.appendChild(el("span",null,tr("wzChartsN")));
      r.appendChild(numSelect(MAX_CHARTS, st.charts.length, n=>{
        while(st.charts.length<n){ const v=st.values[st.charts.length%st.values.length]; st.charts.push({title:"",type:"line",range:"page",series:[{value:v,color:(VAL()[v]||{}).color||"#2563eb"}]}); }
        st.charts.length=n; render(); }));
      body.appendChild(r);
      st.charts.forEach((c,ci)=>{
        const g=el("fieldset","wz-chart"); g.appendChild(el("legend",null,fmt("wzChart",{i:ci+1})));
        const tl=el("label","wz-field"); tl.appendChild(el("span",null,tr("wzChartTitle"))); const ti=el("input"); ti.type="text"; ti.maxLength=40; ti.value=c.title;
        ti.oninput=()=>{ c.title=ti.value; }; tl.appendChild(ti); g.appendChild(tl);
        const opts=el("div","wz-copts");
        const sel=(lab,list,cur,pre,on)=>{ const l=el("label","wz-field wz-inline"); l.appendChild(el("span",null,tr(lab))); const s=el("select"); s.className="wz-"+lab.slice(2).toLowerCase();
          for(const v of list){ const o=el("option",null,tr(pre+v)); o.value=v; s.appendChild(o); } s.value=cur; s.onchange=()=>on(s.value); l.appendChild(s); return l; };
        opts.appendChild(sel("wzType",TYPES,c.type||"line","wzT",v=>{ c.type=v; }));
        opts.appendChild(sel("wzRange",RANGES,c.range||"page","wzR",v=>{ c.range=v; }));
        g.appendChild(opts);
        g.appendChild(el("div","wz-sub",tr("wzSeries")));
        for(const v of st.values){
          const row=el("div","wz-ser"); const lab=el("label","wz-check"); const cb=el("input"); cb.type="checkbox";
          let s=c.series.find(z=>z.value===v); cb.checked=!!s;
          const col=el("input","wz-color"); col.type="color"; col.value=s?s.color:((VAL()[v]||{}).color||"#2563eb"); col.disabled=!s;
          col.setAttribute("aria-label",vlabel(v)+" colour");
          cb.onchange=()=>{
            if(cb.checked){ if(c.series.length>=MAX_SERIES){ cb.checked=false; err.textContent=tr("er_series"); return; }
              c.series.push({value:v,color:col.value}); const order=st.values; c.series.sort((a,b)=>order.indexOf(a.value)-order.indexOf(b.value)); }
            else c.series=c.series.filter(z=>z.value!==v);
            col.disabled=!cb.checked; err.textContent="";
          };
          col.oninput=()=>{ const z=c.series.find(q=>q.value===v); if(z) z.color=col.value; };
          lab.appendChild(cb); lab.appendChild(el("span",null,vlabel(v)+vunit(v)));
          row.appendChild(lab); row.appendChild(col); g.appendChild(row);
        }
        body.appendChild(g);
      });
    }else{
      body.appendChild(el("h4","wz-rname",st.name.trim()));
      body.appendChild(el("p","wz-hint",fmt("wzSum",{n:st.values.length,t:st.tiles.length,c:st.charts.length})));
      const dl=el("dl","hm-kv");
      const add=(k,v)=>{ dl.appendChild(el("dt",null,k)); const dd=el("dd"); if(Array.isArray(v)) v.forEach((x,i)=>{ if(i) dd.appendChild(el("br")); if(x.nodeType) dd.appendChild(x); else dd.appendChild(document.createTextNode(x)); }); else dd.textContent=v; dl.appendChild(dd); };
      add(tr("wzSumVals"), st.values.map(v=>{ const d=st.derived.find(x=>x.key===v); if(d) return vlabel(v)+vunit(v)+" = "+d.expr;
        return vlabel(v)+vunit(v)+((VAL()[v]||{}).src==="temp"?"":" · "+tr("wzSimShort")); }).join(", "));
      add(tr("wzSumTiles"), st.tiles.length?st.tiles.map(vlabel).join(", "):tr("wzNone"));
      add(tr("wzSumCharts"), st.charts.length?st.charts.map((c,i)=>{ const sp=el("span","wz-sumchart");
        sp.appendChild(document.createTextNode((c.title||fmt("wzChart",{i:i+1}))+" ("+tr("wzT"+(c.type||"line"))+", "+tr("wzR"+(c.range||"page"))+"): ")); c.series.forEach(s=>{ const dot=el("i","wz-dot"); dot.style.background=s.color; sp.appendChild(dot); sp.appendChild(document.createTextNode(vlabel(s.value)+" ")); }); return sp; }):tr("wzNone"));
      body.appendChild(dl);
    }
    box.appendChild(err);
    const foot=el("div","hm-mfoot");
    const back=el("button","sm",step===1?tr("wzCancel"):tr("wzBack")); back.type="button"; back.onclick=()=>{ if(step===1) close(); else { step--; render(); } };
    const nx=el("button","sm primary",step<5?tr("wzNext"):tr(editing?"wzSave":"wzCreate")); nx.type="button"; nx.id="wzNext"; nx.onclick=next;
    foot.appendChild(back); foot.appendChild(nx); box.appendChild(foot);
    function showErr(k){ err.textContent=tr(k); }
    render.showErr=showErr;
  }
  async function next(){
    if(step===2) prune(st);
    const e=checkStep(st,step); if(e){ render.showErr(e); return; }
    if(step<5){ step++; render(); return; }
    const b=document.getElementById("wzNext"); if(b) b.disabled=true;
    try{ await onSubmit(st); close(); }catch(x){ render.showErr("er_name"); const p=box.querySelector(".wz-err"); if(p) p.textContent=String(x.message||x); if(b) b.disabled=false; }
  }
  render();
  return {root, state:st, go:(n)=>{ step=n; render(); }};
}
const api={derivedKey, checkDerived, setDerived:l=>{ CUR_DER=l||[]; }, open, newPageId, toDevice, fromDevice, checkStep, prune, blank, MODULES, modules, MAX_TILES, MAX_CHARTS, MAX_SERIES};
G.RoomWizard=api;
if(typeof module!=="undefined") module.exports=api;
})(typeof window!=="undefined"?window:globalThis);
