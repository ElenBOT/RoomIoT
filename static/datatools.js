/* t47u — "Data & sensor" sidebar section: Export / Delete / Rate / About in one
   compact row, with modals for the range pickers.  Shared by the Temp &
   Humidity, Light and Air pages.  Pages register a host object:
     window.RoomDataHost = {
       page:"temp"|"light"|"air", sim:bool,          // sim = demo series, nothing stored
       shown(): [f,t],                               // range currently plotted (epoch s)
       all(): [f,t]|null,                            // whole series
       count(f,t): Promise<{n,bytes?}>               // rows in range (f==null → everything)
       exportRange(f,t,fmt): void                    // "csv" | "txt"
       afterDelete(): void,
       info(): string                                // one-line summary under the chip
     }
   The delete button talks to POST /api/delete exactly like the old button did;
   the 8081 dev proxy answers 405 and the modal says so.  Nothing here adds a
   delete path anywhere. */
(function(global){
"use strict";
const $=s=>document.querySelector(s);
const TXT={
  en:{
    section:"Data & sensor", export:"Export", del:"Delete", rate:"Rate", about:"About",
    rateTip:"Sampling resolution", close:"Close",
    simShort:"Simulated demo data",
    simInfo:"Simulated · 1 sample/min · 8 days in this browser",
    rangeLbl:"Range", shown:"Shown", h1:"1 h", h24:"24 h", custom:"Custom", all:"All",
    from:"From", to:"To", badRange:"Pick a valid range (From before To).",
    nrows:"Rows: {n}", nrowsSize:"Rows: {n} · ≈{s}", noRows:"No readings in this range", loading:"counting…",
    expTitle:"Export", expHint:"Downloads the series for the range above.",
    expSim:"Demo series: exports what is charted (1 sample/min), generated in this browser.",
    csv:"CSV", txt:"TXT", nothing:"Nothing to export for this range.",
    delTitle:"Delete readings", delSure:"I understand this cannot be undone",
    delBtn:"Delete", delBtnN:"Delete rows ({n})",
    delSim:"Demo data: nothing is stored on the device, so there is nothing to delete here.",
    delDev:"Disabled on the dev copy (port 8081): the dev proxy is read-only (HTTP 405). Nothing was deleted.",
    delFail:"Delete failed: {m}", delOk:"Deleted readings: {n}.",
    delWarnAll:"This removes EVERY stored reading.",
    rateTitle:"Sampling & storage", every:"Every", sec:"sec", min:"min", hour:"hour", apply:"Apply",
    rateSim:"Demo series: fixed 1 sample per minute, kept in this browser. Nothing is sampled or stored on the device, so there is no resolution to change.",
    rateDev:"Disabled on the dev copy (port 8081): the dev proxy is read-only (HTTP 405). Nothing was changed.",
    rateFail:"Could not apply: {m}"
  }
};
function lang(){ return (typeof RoomI18n!=="undefined"?RoomI18n.lang():"en"); }
function T(k,o){ let s=(TXT[lang()][k]!=null?TXT[lang()][k]:TXT.en[k])||k;
  if(o) for(const x in o) s=s.replace("{"+x+"}",o[x]); return s; }
function esc(s){ return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;"); }
function fmtBytes(b){ b=+b||0; if(b<1024) return Math.round(b)+" B"; if(b<1048576) return (b/1024).toFixed(1)+" kB";
  if(b<1073741824) return (b/1048576).toFixed(2)+" MB"; return (b/1073741824).toFixed(2)+" GB"; }
const pad=n=>String(n).padStart(2,"0");
function toLocalInput(sec){ const d=new Date(sec*1000);
  return d.getFullYear()+"-"+pad(d.getMonth()+1)+"-"+pad(d.getDate())+"T"+pad(d.getHours())+":"+pad(d.getMinutes()); }
function fromLocalInput(v){ if(!v) return NaN; const t=new Date(v).getTime(); return isFinite(t)?Math.floor(t/1000):NaN; }
function fmtDT(sec){ const d=new Date(sec*1000);
  return (d.getMonth()+1)+"/"+d.getDate()+" "+pad(d.getHours())+":"+pad(d.getMinutes()); }
function host(){ return global.RoomDataHost||null; }
function isSim(){ const h=host(); return !h || !!h.sim; }

/* ------------------------------------------------------------ section */
function paintSection(){
  const set=(sel,t)=>{ const e=$(sel); if(e) e.textContent=t; };
  set("#dsTitle",T("section"));
  set("#dsExport .ds-tx",T("export")); set("#dsDelete .ds-tx",T("del")); set("#dsRate .ds-tx",T("rate"));
  const r=$("#dsRate"); if(r){ r.title=T("rateTip"); r.setAttribute("aria-label",T("rateTip")); }
  const h=host(), info=$("#dsInfo");
  if(info){ const v=h&&h.info?h.info():null; info.textContent = v!=null ? v : (isSim()?T("simShort"):""); info.title = isSim()?T("simInfo"):""; }
}

/* ------------------------------------------------------------- modal */
const modal=document.createElement("div"); modal.id="dtModal";
modal.setAttribute("role","dialog"); modal.setAttribute("aria-modal","true"); modal.setAttribute("aria-labelledby","dtTitle");
modal.innerHTML='<div class="ac-scrim" id="dtScrim"></div><div class="ac-box"><div class="ac-head"><h3 id="dtTitle"></h3>'+
  '<button type="button" id="dtClose">×</button></div><div id="dtBody"></div></div>';
document.body.appendChild(modal);
/* Rate pane (temp page only): the real #storeVal/#storeUnit/#storeApply/#est controls.
   They live in a hidden holder so temp.js can bind them at load, and are moved
   into the modal when "Rate" is opened. */
const hold=document.createElement("div"); hold.id="dtRateHold"; hold.hidden=true;
let pane=null;
if(document.body.dataset.page==="temp"){
  pane=document.createElement("div"); pane.id="dtRatePane";
  pane.innerHTML='<div class="r dt-rate"><label id="rpEvery"></label>'+
    '<input type="number" id="storeVal" min="1" value="5">'+
    '<select id="storeUnit"><option value="1"></option><option value="60" selected></option><option value="3600"></option></select>'+
    '<button type="button" id="storeApply" class="sm"></button></div>'+
    '<div class="est" id="est">…</div><div class="dt-msg" id="rateMsg" hidden></div>'+
    '<div class="dt-foot"><button type="button" class="sm" id="rpClose"></button></div>';
  hold.appendChild(pane);
}
document.body.appendChild(hold);
function paintPane(){
  if(!pane) return;
  const set=(sel,t)=>{ const e=pane.querySelector(sel); if(e) e.textContent=t; };
  set("#rpEvery",T("every")); set("#storeApply",T("apply")); set("#rpClose",T("close"));
  const o=pane.querySelectorAll("#storeUnit option"); if(o.length===3){ o[0].textContent=T("sec"); o[1].textContent=T("min"); o[2].textContent=T("hour"); }
}
if(pane){ paintPane(); pane.querySelector("#rpClose").onclick=()=>close(); }
let kind=null, S=null, seq=0, busy=false;
function open(k){
  kind=k; busy=false;
  const h=host(), sh=h&&h.shown?h.shown():null, now=Math.floor(Date.now()/1000);
  const f0=sh&&sh[0]!=null?sh[0]:now-86400, t0=sh&&sh[1]!=null?sh[1]:now;
  S={mode:"shown", cf:toLocalInput(f0), ct:toLocalInput(t0), sure:false, msg:"", ok:false, n:null, bytes:null};
  render(); modal.classList.add("open");
  if(k!=="rate") refreshCount();
}
function close(){ modal.classList.remove("open"); kind=null; seq++; if(pane) hold.appendChild(pane); }
$("#dtClose").onclick=close; $("#dtScrim").onclick=close;
document.addEventListener("keydown",e=>{ if(e.key==="Escape" && modal.classList.contains("open")) close(); });

/* range resolution: [f,t] (f==null && t==null ⇒ everything), or null if invalid */
function resolve(){
  const h=host(), now=Math.floor(Date.now()/1000);
  if(S.mode==="shown"){ const r=h&&h.shown?h.shown():null; return r&&r[0]!=null&&r[1]>r[0]?[r[0],r[1]]:null; }
  if(S.mode==="h1") return [now-3600,now];
  if(S.mode==="h24") return [now-86400,now];
  if(S.mode==="all"){ const a=h&&h.all?h.all():null; return a?[a[0],a[1]]:null; }
  const f=fromLocalInput(S.cf), t=fromLocalInput(S.ct);
  return (isFinite(f)&&isFinite(t)&&t>f)?[f,t]:null;
}
function pickerHtml(){
  const modes=[["shown","shown"],["h1","h1"],["h24","h24"],["custom","custom"],["all","all"]];
  const chips=modes.map(([m,k])=>'<button type="button" class="dt-chip'+(S.mode===m?" on":"")+'" data-mode="'+m+'">'+esc(T(k))+'</button>').join("");
  const cust='<div class="dt-custom"'+(S.mode==="custom"?"":" hidden")+'>'+
    '<label><span>'+esc(T("from"))+'</span><input type="datetime-local" id="dtFrom" value="'+S.cf+'"></label>'+
    '<label><span>'+esc(T("to"))+'</span><input type="datetime-local" id="dtTo" value="'+S.ct+'"></label></div>';
  return '<div class="dt-lbl">'+esc(T("rangeLbl"))+'</div><div class="dt-chips">'+chips+'</div>'+cust+
    '<div class="dt-prev" id="dtPrev" aria-live="polite"></div>';
}
function bindPicker(){
  modal.querySelectorAll(".dt-chip").forEach(b=>b.onclick=()=>{ S.mode=b.dataset.mode; S.msg=""; S.sure=false; render(); refreshCount(); });
  const f=$("#dtFrom"), t=$("#dtTo");
  if(f) f.oninput=()=>{ S.cf=f.value; S.msg=""; refreshCount(); };
  if(t) t.oninput=()=>{ S.ct=t.value; S.msg=""; refreshCount(); };
}
function paintPrev(){
  const p=$("#dtPrev"); if(!p) return;
  const r=resolve();
  if(!r){ p.textContent = S.mode==="custom"?T("badRange"):T("noRows"); p.className="dt-prev bad"; return; }
  let txt;
  if(S.n==null) txt=T("loading");
  else if(S.n===0) txt=T("noRows");
  else txt = S.bytes?T("nrowsSize",{n:S.n.toLocaleString(),s:fmtBytes(S.bytes)}):T("nrows",{n:S.n.toLocaleString()});
  const span = (S.mode==="all") ? "" : "  ("+fmtDT(r[0])+" → "+fmtDT(r[1])+")";
  p.textContent=txt+span; p.className="dt-prev"+(S.n===0?" bad":"");
}
function refreshCount(){
  const my=++seq, r=resolve(), h=host();
  S.n=null; S.bytes=null; S.ok=false; paintPrev(); paintActions();
  if(!r||!h||!h.count) return;
  const all=(S.mode==="all");
  Promise.resolve(h.count(all?null:r[0], all?null:r[1])).then(c=>{
    if(my!==seq) return; S.n=c&&c.n!=null?c.n:0; S.bytes=c&&c.bytes||0; S.ok=true; paintPrev(); paintActions();
  }).catch(()=>{ if(my!==seq) return; S.n=0; S.bytes=0; S.ok=false; paintPrev(); paintActions(); });
}
function setMsg(t,cls){ S.msg=t; const m=$("#dtMsg"); if(m){ m.textContent=t; m.className="dt-msg"+(cls?" "+cls:""); m.hidden=!t; } }

function render(){
  const body=$("#dtBody"), title=$("#dtTitle"); $("#dtClose").setAttribute("aria-label",T("close"));
  if(pane && pane.parentNode===body) hold.appendChild(pane);
  modal.dataset.kind=kind;
  if(kind==="export"){
    title.textContent=T("expTitle");
    body.innerHTML=pickerHtml()+(isSim()?'<div class="hint dt-note">'+esc(T("expSim"))+'</div>':'')+
      '<div class="dt-msg" id="dtMsg" hidden></div>'+
      '<div class="dt-foot"><button type="button" class="sm primary" id="dtCsv">⤓ '+esc(T("csv"))+'</button>'+
      '<button type="button" class="sm" id="dtTxt">⤓ '+esc(T("txt"))+'</button></div>';
    bindPicker();
    $("#dtCsv").onclick=()=>doExport("csv"); $("#dtTxt").onclick=()=>doExport("txt");
  }else if(kind==="delete"){
    title.textContent=T("delTitle");
    const sim=isSim();
    body.innerHTML=pickerHtml()+
      (S.mode==="all"&&!sim?'<div class="dt-warn">'+esc(T("delWarnAll"))+'</div>':'')+
      (sim?'<div class="dt-note-box">'+esc(T("delSim"))+'</div>':'')+
      '<label class="dt-sure"><input type="checkbox" id="dtSure"'+(S.sure?" checked":"")+(sim?" disabled":"")+'> <span>'+esc(T("delSure"))+'</span></label>'+
      '<div class="dt-msg" id="dtMsg" hidden></div>'+
      '<div class="dt-foot"><button type="button" class="sm dt-red" id="dtDoDel" disabled>🗑 '+esc(T("delBtn"))+'</button>'+
      '<button type="button" class="sm" id="dtCancel">'+esc(T("close"))+'</button></div>';
    bindPicker();
    $("#dtSure").onchange=e=>{ S.sure=e.target.checked; paintActions(); };
    $("#dtCancel").onclick=close; $("#dtDoDel").onclick=doDelete;
  }else if(kind==="rate"){
    title.textContent=T("rateTitle");
    if(isSim()){
      body.innerHTML='<div class="dt-note-box">'+esc(T("rateSim"))+'</div>'+
        '<div class="dt-foot"><button type="button" class="sm" id="dtCancel">'+esc(T("close"))+'</button></div>';
      $("#dtCancel").onclick=close;
    }else{
      body.innerHTML=""; paintPane(); body.appendChild(pane);
    }
  }
  paintPrev(); paintActions(); if(S.msg) setMsg(S.msg);
}
function paintActions(){
  if(kind==="delete"){
    const b=$("#dtDoDel"); if(!b) return;
    const ok=!isSim() && S.sure && S.ok && S.n>0 && !!resolve() && !busy;
    b.disabled=!ok;
    b.textContent="🗑 "+(S.n>0?T("delBtnN",{n:S.n.toLocaleString()}):T("delBtn"));
  }else if(kind==="export"){
    const r=resolve(), dis=!r||(S.ok&&S.n===0);
    ["#dtCsv","#dtTxt"].forEach(s=>{ const b=$(s); if(b) b.disabled=dis; });
  }
}

/* ------------------------------------------------------------- actions */
function doExport(fmt){
  const r=resolve(), h=host();
  if(!r||!h||!h.exportRange){ setMsg(T("nothing"),"bad"); return; }
  h.exportRange(r[0],r[1],fmt);
}
async function doDelete(){
  const r=resolve(); if(!r||isSim()||!S.sure) return;
  busy=true; paintActions();
  const body={confirm:true, scope:S.mode==="all"?"all":"range"};
  if(body.scope==="range"){ body.from=r[0]; body.to=r[1]; }
  try{
    const res=await fetch("/api/delete",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    if(res.status===405){ setMsg(T("delDev"),"warn"); }
    else if(!res.ok){ setMsg(T("delFail",{m:(await res.text()).slice(0,160)||res.status}),"bad"); }
    else{
      const j=await res.json();
      setMsg(T("delOk",{n:j.deleted!=null?j.deleted:"?"}),"ok");
      const h=host(); if(h&&h.afterDelete) h.afterDelete();
      S.sure=false; const c=$("#dtSure"); if(c) c.checked=false; refreshCount();
    }
  }catch(e){ setMsg(T("delFail",{m:String(e&&e.message||e)}),"bad"); }
  busy=false; paintActions();
}
/* called by temp.js when POST /api/config fails */
function rateError(e){
  const m=String(e&&e.message||e), dev=/read-only|405/i.test(m);
  const el=$("#rateMsg"); if(!el) return;
  el.textContent = dev?T("rateDev"):T("rateFail",{m:m.replace(/<[^>]*>/g," ").trim().slice(0,160)});
  el.className="dt-msg "+(dev?"warn":"bad"); el.hidden=false;
}

/* --------------------------------------------------- client-side export */
/* For the demo pages: build a CSV/TXT of rows [t, ...values] in the range. */
function buildTable(rows, cols, fmt){
  const iso=t=>new Date(t*1000).toISOString().replace(/\.\d+Z$/,"Z");
  if(fmt==="csv") return ["timestamp_utc,epoch_s,"+cols.map(c=>c.name).join(",")]
    .concat(rows.map(r=>iso(r[0])+","+r[0]+","+cols.map(c=>r[c.col]).join(","))).join("\n")+"\n";
  const w=cols.map(c=>Math.max(8,c.name.length+2));
  return ["# timestamp_utc        epoch_s  "+cols.map((c,i)=>c.name.padStart(w[i])).join(" ")]
    .concat(rows.map(r=>iso(r[0]).replace("T"," ").replace("Z","")+"  "+r[0]+"  "+cols.map((c,i)=>String(r[c.col]).padStart(w[i])).join(" "))).join("\n")+"\n";
}
function download(name, text, mime){
  const blob=new Blob([text],{type:mime+";charset=utf-8"});
  const a=document.createElement("a"); a.href=URL.createObjectURL(blob); a.download=name;
  document.body.appendChild(a); a.click();
  setTimeout(()=>{ URL.revokeObjectURL(a.href); a.remove(); },500);
}
function stamp(f,t){ const d=s=>{ const x=new Date(s*1000); return x.getFullYear()+pad(x.getMonth()+1)+pad(x.getDate())+"-"+pad(x.getHours())+pad(x.getMinutes()); }; return d(f)+"_"+d(t); }

/* -------------------------------------------------------------- wiring */
const bind=(sel,k)=>{ const b=$(sel); if(b) b.addEventListener("click",()=>open(k)); };
bind("#dsExport","export"); bind("#dsDelete","delete"); bind("#dsRate","rate");
const ls=$("#langSel");
if(ls) ls.addEventListener("change",()=>setTimeout(()=>{ paintSection(); if(modal.classList.contains("open")){ const keep=S; render(); S=keep; refreshCount(); } },0));
paintSection(); setInterval(paintSection,5000);
try{ const m=/[?&]data=(export|delete|rate)(?:&|$)/.exec(location.search); if(m) setTimeout(()=>open(m[1]),400); }catch(e){}

global.RoomData={refresh:paintSection, rateError, buildTable, download, stamp, T, fmtBytes, open, _resolveFor:resolve};
})(window);
