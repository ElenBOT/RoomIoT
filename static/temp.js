/* Temp / humidity page logic (merged feels-like page, t33u). */
const $ = s => document.querySelector(s);
const api = async (p,o) => { const r = await fetch(p,o); if(!r.ok) throw new Error((await r.text())||r.status); return r.json(); };
const clamp = (v,a,b) => Math.max(a,Math.min(b,v));
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const pad = n => String(n).padStart(2,"0");
const LS = { get:(k,d)=>{try{return localStorage.getItem(k)??d}catch(e){return d}},
             set:(k,v)=>{try{localStorage.setItem(k,v)}catch(e){}} };

function fmtBytes(b){ b=+b;
  if(b<1024) return b.toFixed(0)+" B";
  if(b<1048576) return (b/1024).toFixed(1)+" kB";
  if(b<1073741824) return (b/1048576).toFixed(2)+" MB";
  return (b/1073741824).toFixed(2)+" GB"; }
function fmtAgo(s){ s=Math.max(0,s|0);
  if(s<60) return s+"s ago"; if(s<3600) return (s/60|0)+"m ago";
  return (s/3600|0)+"h "+((s%3600)/60|0)+"m ago"; }
function fmtDur(s){ if(s<60) return s+" s"; if(s<3600) return (s/60)+" min";
  if(s<86400) return (s/3600)+" h"; return (s/86400)+" d"; }
/* From/To are three fields each: #<w>Date (native calendar) + #<w>H : #<w>M (typed) */
function partsEpoch(w){
  const dv = $("#"+w+"Date").value;                 // "YYYY-MM-DD" or ""
  if(!dv) return null;
  const [Y,Mo,D] = dv.split("-").map(Number);
  if(!Y || !Mo || !D) return null;
  const h = clamp(parseInt($("#"+w+"H").value,10)||0, 0, 23);
  const m = clamp(parseInt($("#"+w+"M").value,10)||0, 0, 59);
  return Math.round(new Date(Y, Mo-1, D, h, m, 0, 0).getTime()/1000);
}
const fromEpoch = () => partsEpoch("from");
const toEpoch   = () => partsEpoch("to");
function setParts(w,epoch){
  const d = new Date(epoch*1000);
  if(isMobile()){ d.setSeconds(0,0); d.setMinutes(Math.round(d.getMinutes()/10)*10); } // 10-min grid
  $("#"+w+"Date").value = d.getFullYear()+"-"+pad(d.getMonth()+1)+"-"+pad(d.getDate());
  $("#"+w+"H").value = d.getHours();
  $("#"+w+"M").value = pad(d.getMinutes());
}

/* ---------------- i18n ---------------- */
const I18N = {
  en:{title:"Room IoT",sensorNote:"AHT20",tempChip:"AHT20",aboutBtn:"About",aboutTitle:"About the sensor",navTemp:"Temp & Humidity",navIr:"AC Remote",navLight:"Light",navAir:"Air Quality",tempNow:"Temperature",humNow:"Humidity",
    tempPlot:"Temperature (°C)",humPlot:"Humidity (%RH)",
    viewset:"View setting",plotset:"Plot setting",tYlbl:"Temp °C",hYlbl:"Hum %RH",
    autoY:"auto-scale Y",maxXlbl:"Max X pts",layoutLbl:"Layout",
    acDetect:"detect AC on",
    acParams:"AC detect params",
    acParamsHint:"Tune thresholds; Apply rescans history.",
    acReset:"Defaults",
    acHelpMinRun:"Ignore runs shorter than this.",
    acHelpShortRun:"Below this, need clearer sawtooth or deep drop+AH.",
    acHelpMinSpan:"Min peak-to-trough °C; shallow weather cool is rejected.",
    acHelpMinSpanNosaw:"Without strong sawtooth, require this deeper span.",
    acHelpMergeGap:"Bridge brief gaps (e.g. setpoint bump).",
    acHelpDTFast:"°C drop over ~15 min to start a candidate (with AH).",
    acHelpDTVery:"Faster °C drop that can trigger without AH.",
    acHelpDAHFast:"Absolute humidity drop (g/m³) over ~15 min.",
    acHelpOscOn:"Sawtooth strength while holding setpoint.",
    acHelpProm:"Min trough/peak height (°C) to count as a cycle.",
    fromLbl:"From",toLbl:"To",
    aboutRange:"Statistic",
    minLbl:"Min", maxLbl:"Max", avgLbl:"Avg",
    stdLbl:"Std",
    stdTip:"Sample standard deviation (n−1) over the visible-window points.",
    tempAbout:'The AHT20 is a digital temperature and humidity sensor on a 20–30 cm lead, away from the heat of the board. Humidity is measured with a capacitive polymer element (typical accuracy ±2% RH, 0–100% RH); temperature with an on-chip band-gap sensor (typical accuracy ±0.3 °C, −40 to +85 °C). Readings are sent over I²C with a CRC-8 check; resolution is about 0.01 °C and 0.024% RH. Feels-like temperature is the Australian Bureau of Meteorology Apparent Temperature for still indoor air (no wind): it reads a little higher when the air is humid, and a little lower when it is dry.',
    feelsNow:"Feels like", feelsShort:"feels", feelsPlot:"Feels like (°C)",
    showFeels:"Show feels-like", plotFeels:"Plot feels-like",
    updatedAt:"Updated", updatedAgo:"updated {t} ago",
    statHint:"Checked items appear at the top-right of each chart.",
    storage:"Resolution",storeEvery:"Every",apply:"Apply",saved:"✓ saved",
    export:"Export (shown range)",display:"Display",fontLbl:"Text size", desktopPreview:"Desktop preview (1920px)",
    del:"Delete readings",delRange:"Delete shown range",delAll:"Delete ALL",
    sec:"sec",min:"min",hour:"hour"}
};
if(window.RoomShared) RoomShared.mergeI18n(I18N);
window.I18N=I18N;
let lang = (window.RoomI18n?RoomI18n.lang():"en"); if(!I18N[lang]) lang="en";
function pageTitle(){
  const d=I18N[lang]||I18N.en;
  return (d.title||"Room IoT")+" — "+(d.navTemp||"Temp & Humidity");
}
function applyLang(){
  const d=I18N[lang];
  document.querySelectorAll("[data-i18n]").forEach(el=>{
    const k=el.dataset.i18n; if(d[k]!=null) el.textContent=d[k];
  });
  const gear=$("#acGear");
  if(gear && d.acParams){ gear.title=d.acParams; gear.setAttribute("aria-label", d.acParams); }
  $("#langSel").value=lang; document.documentElement.lang = lang;
  document.title = pageTitle();
  if(typeof mountStatChecks==="function") mountStatChecks();
  if(typeof scheduleChartCaps==="function") scheduleChartCaps();
  if(window.RoomShared){ RoomShared.applyTimeMode(); }
  try{ updateEst(); }catch(e){}
  if(window.RoomData) window.RoomData.refresh();
}
$("#langSel").onchange = e => { LS.set("lang",e.target.value); lang=(window.RoomI18n?RoomI18n.lang():"en"); applyLang();
  if(typeof refreshAc==="function") refreshAc(true); };

/* ---------------- theme ---------------- */
function applyTheme(){
  const t = LS.get("theme","light");
  document.documentElement.dataset.theme = t;
  $("#themeBtn").textContent = t==="dark" ? "☀️" : "🌙";
  allCharts().forEach(c=>c.recolor());
}
$("#themeBtn").onclick = () => {
  LS.set("theme", (LS.get("theme","light")==="dark") ? "light" : "dark"); applyTheme();
  requestAnimationFrame(redrawCharts);
};

/* ---------------- panel show/hide + mobile drawer ---------------- */
const isMobile = () => matchMedia("(max-width:760px)").matches;
function setPanel(state){
  document.body.dataset.panel = state;
  if(!isMobile()) LS.set("panel", state);
  requestAnimationFrame(redrawCharts);
}
$("#panelBtn").onclick = () =>
  setPanel(document.body.dataset.panel==="open" ? "closed" : "open");
document.getElementById("backdrop").onclick = () => setPanel("closed");
/* phone: minute box steps by 10; PC: by 1 */
function applyDtStep(){
  const s = isMobile() ? "10" : "1";
  $("#fromM").step = s; $("#toM").step = s;
}
matchMedia("(max-width:760px)").addEventListener("change", e => {
  const preview = window.RoomShared && RoomShared.isDesktopPreview && RoomShared.isDesktopPreview();
  setPanel(preview ? "open" : (e.matches ? "closed" : LS.get("panel","open")));
  applyDtStep(); applyLayout();
});
addEventListener("resize", () => redrawCharts());

/* ---------------- text size ---------------- */
/* t48u: sizes are handled by fonts.js (CSS custom properties); charts redraw on "roomfonts". */
function applyFont(){ requestAnimationFrame(redrawCharts); }
addEventListener("roomfonts",()=>applyFont());

/* ---------------- chart ----------------
   series: [{varName, unit, col}]  — col = index into a [ts, temp, hum] row.
   One series → single Y axis. Two → temp on the left axis, hum on the right,
   both lines on one canvas (the "combined" layout).                        */
const FSZ=k=>(window.RoomFonts?window.RoomFonts.px(k):(k==="axis"?11:13));
const mLx=()=>Math.round(42*Math.max(1,FSZ("axis")/11));
class Chart{
  constructor(canvas, series){
    this.c=canvas; this.series=series;
    this.colors=series.map(s=>css(s.varName));
    this.ranges=series.map(()=>null); this.autoY=true;
    this.pts=[]; this.hoverTime=null; this.peer=null; this._raf=0; this.acSpans=[];
    this.sel=null; this._dragging=false; this.onSelect=null; this.onPan=null; this.onZoom=null;
    this._ptrs=new Map(); this._gest=null;
    canvas.addEventListener("pointermove",e=>this._ptrMove(e));
    canvas.addEventListener("pointerleave",()=>{ if(!this._dragging) this.setHover(null); });
    canvas.addEventListener("pointerdown",e=>this._ptrDown(e));
    canvas.addEventListener("pointerup",e=>this._ptrUp(e));
    canvas.addEventListener("pointercancel",e=>this._ptrUp(e));
    canvas.addEventListener("auxclick",e=>{ if(e.button===1) e.preventDefault(); });
    canvas.addEventListener("wheel",e=>this._wheel(e),{passive:false});
    new ResizeObserver(()=>this.draw()).observe(canvas.parentElement);
  }
  _plotW(){ const mL=mLx(), mR=this.series.length>1?mLx():8; return Math.max(1,this.c.clientWidth-mL-mR); }
  _rect(){ return this.c.getBoundingClientRect(); }
  /* Desktop: left-drag select · middle-drag pan · Shift+wheel zoom.
     Phone: 1-finger pan · 2-finger pinch zoom. */
  _ptrDown(e){
    if(this.pts.length<2) return;
    const touch=e.pointerType==="touch"||e.pointerType==="pen";
    this._ptrs.set(e.pointerId,{x:e.clientX,y:e.clientY,button:e.button,touch});
    try{ this.c.setPointerCapture(e.pointerId); }catch(_){}
    if(touch && this._ptrs.size>=2){
      e.preventDefault();
      this._beginPinch();
      return;
    }
    if(this._gest && this._gest.type==="pinch") return;
    const mode = touch || e.button===1 ? "pan" : e.button===0 ? "sel" : null;
    if(!mode) return;
    if(mode==="pan") e.preventDefault();
    const [xs0,xe0]=this._bounds();
    const tSel0=this._xToTime(e.clientX-this._rect().left,true);
    if(mode==="sel" && tSel0==null) return;
    this._gest={type:mode, id:e.pointerId, x0:e.clientX, xs0, xe0, span0:xe0-xs0,
                tSel0, active:false, lastF:xs0, lastT:xe0};
  }
  _beginPinch(){
    const pts=[...this._ptrs.values()];
    if(pts.length<2) return;
    const [a,b]=pts;
    const dist=Math.hypot(a.x-b.x,a.y-b.y)||1;
    const midX=(a.x+b.x)/2-this._rect().left;
    const [xs0,xe0]=this._bounds();
    const anchor=this._xToTime(midX,true);
    this._setSel(null);
    this._dragging=true; this.setHover(null);
    this.c.classList.add("panning");
    this._gest={type:"pinch", dist0:dist, span0:xe0-xs0, xs0, xe0,
                anchor:anchor!=null?anchor:(xs0+xe0)/2, lastF:xs0, lastT:xe0};
  }
  _ptrMove(e){
    if(this._ptrs.has(e.pointerId))
      this._ptrs.set(e.pointerId,{...this._ptrs.get(e.pointerId),x:e.clientX,y:e.clientY});
    const g=this._gest;
    if(!g){
      if(e.pointerType==="mouse" && !this._dragging){
        this.setHover(this._xToTime(e.clientX-this._rect().left));
      }
      return;
    }
    if(g.type==="pinch"){
      e.preventDefault();
      const pts=[...this._ptrs.values()];
      if(pts.length<2) return;
      const [a,b]=pts;
      const dist=Math.hypot(a.x-b.x,a.y-b.y)||1;
      const factor=g.dist0/dist;                 // spread → zoom in
      const newSpan=g.span0*factor;
      const ratio=g.span0>0? (g.anchor-g.xs0)/g.span0 : 0.5;
      g.lastF=g.anchor-newSpan*ratio;
      g.lastT=g.lastF+newSpan;
      if(this.onZoom) this.onZoom(g.lastF,g.lastT,false);
      return;
    }
    if(e.pointerId!==g.id) return;
    const dx=e.clientX-g.x0;
    if(!g.active){
      if(Math.abs(dx)<4) return;
      g.active=true; this._dragging=true; this.setHover(null);
      if(g.type==="pan") this.c.classList.add("panning");
    }
    if(g.type==="sel"){
      const t=this._xToTime(e.clientX-this._rect().left,true);
      if(t!=null && g.tSel0!=null) this._setSel({t0:Math.min(g.tSel0,t), t1:Math.max(g.tSel0,t)});
    }else if(g.type==="pan"){
      const dt=dx/this._plotW()*g.span0;
      g.lastF=g.xs0-dt; g.lastT=g.xe0-dt;
      if(this.onPan) this.onPan(g.lastF,g.lastT,false);
    }
  }
  _ptrUp(e){
    this._ptrs.delete(e.pointerId);
    try{ this.c.releasePointerCapture(e.pointerId); }catch(_){}
    const g=this._gest;
    if(!g) return;
    if(g.type==="pinch"){
      if(this._ptrs.size>=2){ this._beginPinch(); return; }  // restart with remaining fingers
      this.c.classList.remove("panning");
      this._dragging=false; this._gest=null;
      if(this.onZoom) this.onZoom(g.lastF,g.lastT,true);
      return;
    }
    if(e.pointerId!==g.id) return;
    this.c.classList.remove("panning");
    const s=this.sel; this._dragging=false; this._gest=null; this._setSel(null);
    if(!g.active) return;
    if(g.type==="sel" && s && s.t1-s.t0>=30 && this.onSelect)
      this.onSelect(Math.round(s.t0),Math.round(s.t1));
    if(g.type==="pan" && this.onPan)
      this.onPan(g.lastF,g.lastT,true);
  }
  _wheel(e){
    if(!e.shiftKey || this.pts.length<2 || !this.onZoom) return;
    e.preventDefault();
    const [xs,xe]=this._bounds();
    const anchor=this._xToTime(e.clientX-this._rect().left,true);
    const a=anchor!=null?anchor:(xs+xe)/2;
    const factor=e.deltaY>0 ? 1.18 : 1/1.18;   // scroll down → zoom out
    const span=(xe-xs)*factor;
    const ratio=(xe-xs)>0 ? (a-xs)/(xe-xs) : 0.5;
    const f=a-span*ratio, t=f+span;
    this.onZoom(f,t,false);                     // pan camera only
    clearTimeout(this._zoomCommit);
    this._zoomCommit=setTimeout(()=>this.onZoom(f,t,true),160);  // reload buffer
  }
  _others(){ const out=[]; if(this.peer) out.push(this.peer);
    if(this.peers) for(const p of this.peers) if(p&&p!==this&&!out.includes(p)) out.push(p);
    return out; }
  _setSel(s){ this.sel=s; this._others().forEach(p=>p.sel=s);
    this.draw(); this._others().forEach(p=>p.draw()); }
  recolor(){ this.colors=this.series.map(s=>css(s.varName)); }
  /* x0/x1: force the time axis to span this window (else it fits the data) */
  setData(p,x0,x1){ this.pts=p||[]; this.x0=x0; this.x1=x1; this.hoverTime=null; this.draw(); }
  /* ranges: [[min,max], ...] per series; auto → ignore and autoscale each */
  setY(ranges,auto){ this.ranges=ranges; this.autoY=auto; this.draw(); }
  /* spans: [[startSec,endSec], ...] — shaded as "AC running" bands */
  setAc(spans){ this.acSpans=spans||[]; this.draw(); }
  /* t45u: [{spans:[[a,b],...], color:"#rrggbb"}] — highlight rules, drawn under the traces */
  setBands(list){ this.flBands=list||[]; this.draw(); }
  _bounds(){
    const xs=this.x0!=null?this.x0:(this.pts.length?this.pts[0][0]:0);
    const xe=this.x1!=null?this.x1:(this.pts.length?this.pts[this.pts.length-1][0]:1);
    return [xs,xe];
  }
  _xToTime(px,clamp){
    if(px==null || this.pts.length<2) return null;
    const [xs,xe]=this._bounds();
    const axN=1+Math.max(0,...this.series.map((s,i)=>(s.axis!=null?s.axis:(i===0?0:1))));
    const mL=mLx(), mR=axN>1?mLx():8, pw=this.c.clientWidth-mL-mR;
    let f=(px-mL)/pw;
    if(clamp) f=Math.max(0,Math.min(1,f));
    else if(f<0 || f>1) return null;
    return xs+f*(xe-xs);
  }
  /* set the shared hover time and redraw self + linked peer (one rAF) */
  setHover(t){
    this.hoverTime=t; this._others().forEach(p=>p.hoverTime=t);
    if(this._raf) return;
    this._raf=requestAnimationFrame(()=>{ this._raf=0;
      this.draw(); this._others().forEach(p=>p.draw()); });
  }
  draw(){
    const c=this.c, dpr=window.devicePixelRatio||1;
    const W=c.clientWidth, H=c.clientHeight; if(!W||!H) return;
    c.width=W*dpr; c.height=H*dpr;
    const g=c.getContext("2d"); g.scale(dpr,dpr); g.clearRect(0,0,W,H);
    g.font="600 "+FSZ("axis")+"px system-ui,sans-serif";
    const grid=css("--chart-grid"), lab=css("--chart-label"), muted=css("--muted");
    if(this.pts.length<2){ g.fillStyle=muted; g.textAlign="center";
      g.fillText("no data", W/2, H/2); return; }
    const [xs,xe]=this._bounds(), span=xe-xs;
    const steps=[1,5,15,30,60,300,900,1800,3600,10800,21600,43200,86400,172800,604800,1209600,2592000];
    const step=steps.find(s=>span/s<=6)||2592000;
    const dayKey=s=>{ const d=new Date(s*1000); return d.getFullYear()+"-"+d.getMonth()+"-"+d.getDate(); };
    const dateLine = step<86400 && dayKey(xs)!==dayKey(xe);
    const axisOf=(s,i)=> (s && s.axis!=null) ? s.axis : (i===0?0:1);
    const axisCount=1+Math.max(0, ...this.series.map((s,i)=>axisOf(s,i)));
    const twoAx=axisCount>1;
    const fa=FSZ("axis");
    const mL=mLx(), mR=twoAx?mLx():8, mT=6, mB=dateLine?Math.ceil(2*fa+6):Math.ceil(fa+7), pw=W-mL-mR, ph=H-mT-mB;
    const yr=[];
    for(let ax=0; ax<axisCount; ax++){
      const members=this.series.map((s,i)=>({s,i})).filter(o=>axisOf(o.s,o.i)===ax);
      const first=members[0] && this.ranges[members[0].i];
      if(!this.autoY && first && isFinite(first[0]) && isFinite(first[1]) && first[1]>first[0]){
        yr[ax]=[first[0], first[1]]; continue;
      }
      let lo=Infinity,hi=-Infinity;
      for(const {s} of members){
        for(const row of this.pts){
          const v=row[s.col]; if(!isFinite(v)) continue;
          if(v<lo)lo=v; if(v>hi)hi=v;
        }
      }
      if(!isFinite(lo)){ lo=0; hi=1; }
      if(lo===hi){ lo-=1; hi+=1; }
      const p=(hi-lo)*0.12; yr[ax]=[lo-p,hi+p];
    }
    const X=t=>mL+(t-xs)/((xe-xs)||1)*pw;
    const Yof=ax=>v=>mT+(1-(v-yr[ax][0])/(yr[ax][1]-yr[ax][0]))*ph;
    /* AC-on shading — behind the grid and the traces */
    if(this.acSpans.length){
      g.save(); g.fillStyle=css("--ac-band")||"rgba(90,169,230,.16)";
      for(const sp of this.acSpans){
        const a=Math.max(sp[0],xs), b=Math.min(sp[1],xe);
        if(b>a) g.fillRect(X(a),mT,X(b)-X(a),ph);
      }
      g.restore();
    }
    /* t45u: highlight-rule bands (filters.js) — same layer as the AC band */
    if(this.flBands && this.flBands.length){
      g.save();
      for(const bd of this.flBands){
        g.fillStyle=(window.RoomFilters?RoomFilters.fill(bd.color):"rgba(90,169,230,.16)");
        for(const sp of bd.spans){
          const a=Math.max(sp[0],xs), b=Math.min(sp[1],xe);
          if(b>a) g.fillRect(X(a),mT,X(b)-X(a),ph);
        }
      }
      g.restore();
    }
    g.textBaseline="middle";
    for(let k=0;k<=4;k++){ const y=mT+ph*k/4, f=k/4;
      g.strokeStyle=grid; g.beginPath(); g.moveTo(mL,y); g.lineTo(W-mR,y); g.stroke();
      g.textAlign="right"; g.fillStyle=twoAx?this.colors[0]:lab;
      g.fillText((yr[0][1]-(yr[0][1]-yr[0][0])*f).toFixed(1), mL-5, y);
      if(twoAx){ g.textAlign="left"; g.fillStyle=this.colors[1];
        g.fillText((yr[1][1]-(yr[1][1]-yr[1][0])*f).toFixed(1), W-mR+5, y); }
    }
    g.textAlign="center"; g.textBaseline="top";
    const md=d=>(d.getMonth()+1)+"/"+d.getDate();
    let prevDay=null;
    for(let t=Math.ceil(xs/step)*step;t<=xe;t+=step){ const x=X(t), d=new Date(t*1000);
      g.strokeStyle=grid; g.beginPath(); g.moveTo(x,mT); g.lineTo(x,mT+ph); g.stroke();
      g.fillStyle=lab;
      if(step>=86400){ g.fillText(md(d), x, mT+ph+3); }
      else{
        g.fillText(pad(d.getHours())+":"+pad(d.getMinutes()), x, mT+ph+3);
        const dk=dayKey(t);
        if(dateLine && dk!==prevDay) g.fillText(md(d), x, mT+ph+fa+4);
        prevDay=dk;
      }
    }
    const med=medDt(this.pts);
    g.save(); g.beginPath(); g.rect(mL,mT,pw,ph); g.clip();
    this.series.forEach((s,i)=>{
      const Y=Yof(axisOf(s,i));
      const dashed=s.dash && s.dash.length;
      g.strokeStyle=this.colors[i]; g.lineWidth=dashed?1.65:1.7;
      g.lineJoin="round"; g.lineCap=dashed?"butt":"round";
      g.setLineDash([]);
      /* Collect the polyline first. Path-length dashing looks sparse and
         jittery on a noisy nearly-horizontal series (wiggles eat the dash).
         Overlay dashes are therefore painted by x-position instead. */
      const poly=[];
      let pen=false;
      for(let j=0;j<this.pts.length;j++){ const row=this.pts[j];
        const v=row[s.col];
        if(!isFinite(v)){ pen=false; continue; }
        if(pen && (row[0]-this.pts[j-1][0]) > Math.max(3600, med*2.5)) pen=false;
        poly.push({x:X(row[0]), y:Y(v), gap:!pen});
        pen=true;
      }
      /* Light 5-point smooth on dashed overlays only, so setLineDash
         follows a stable path instead of breaking into ticks on noise. */
      const ys=poly.map(p=>p.y);
      if(dashed){
        const sm=ys.slice();
        for(let j=0;j<poly.length;j++){
          let acc=0,n=0, run=true;
          for(let k=j-2;k<=j+2;k++){
            if(k<0||k>=poly.length) continue;
            if(poly[k].gap && k!==j){ /* do not average across a data gap */ }
            if(k!==j && poly[k].gap) continue;
            if(k>j && poly[k].gap) break;
            acc+=ys[k]; n++;
          }
          if(n) sm[j]=acc/n;
        }
        for(let j=0;j<poly.length;j++) poly[j].y=sm[j];
      }
      g.setLineDash(dashed?s.dash:[]);
      g.beginPath(); let on=false;
      for(const p of poly){
        if(p.gap||!on){ g.moveTo(p.x,p.y); on=true; }
        else g.lineTo(p.x,p.y);
      }
      g.stroke(); g.setLineDash([]);
    });
    g.restore();
    if(this.sel){
      const a=X(clamp(this.sel.t0,xs,xe)), b=X(clamp(this.sel.t1,xs,xe));
      const line=css("--chart-axis");
      g.save();
      g.fillStyle=css("--sel-band")||"rgba(120,128,140,.2)"; g.fillRect(a,mT,b-a,ph);
      g.strokeStyle=line; g.lineWidth=1;
      g.beginPath(); g.moveTo(a,mT); g.lineTo(a,mT+ph);
      g.moveTo(b,mT); g.lineTo(b,mT+ph); g.stroke();
      const sp=Math.abs(this.sel.t1-this.sel.t0);
      const lbl = sp<3600 ? Math.round(sp/60)+" min"
                : sp<86400 ? (sp/3600).toFixed(sp%3600?1:0)+" h"
                : (sp/86400).toFixed(sp%86400?1:0)+" d";
      g.fillStyle=css("--chart-label"); g.font="600 "+fa+"px system-ui"; g.textBaseline="top";
      g.textAlign = (a+b)/2 < mL+pw/2 ? "left" : "right";
      g.fillText(" "+lbl+" ", clamp((a+b)/2,mL,W-mR), mT+2);
      g.restore();
    }
    const ht=this.hoverTime;
    if(ht!=null && ht>=xs && ht<=xe){
      let lo=0,hi=this.pts.length-1;
      while(hi-lo>1){ const m=(lo+hi)>>1; (this.pts[m][0]<ht)?lo=m:hi=m; }
      const q=(ht-this.pts[lo][0]<this.pts[hi][0]-ht)?this.pts[lo]:this.pts[hi];
      const x=X(q[0]), d=new Date(q[0]*1000);
      g.strokeStyle=css("--chart-axis"); g.beginPath(); g.moveTo(x,mT); g.lineTo(x,mT+ph); g.stroke();
      g.font=fa+"px system-ui";
      const tstr="  "+pad(d.getHours())+":"+pad(d.getMinutes());
      this.series.forEach((s,i)=>{
        const val=q[s.col]; if(!isFinite(val)) return;
        const yc=clamp(Yof(axisOf(s,i))(val),mT,mT+ph);
        g.fillStyle=this.colors[i]; g.beginPath(); g.arc(x,yc,3,0,7); g.fill();
        const txt=val.toFixed(1)+s.unit+tstr, tw=g.measureText(txt).width+10;
        const bx=clamp(x+8,mL,W-mR-tw), by=mT+1+i*Math.ceil(fa+8), bh=Math.ceil(fa+6);
        g.fillStyle=css("--panel"); g.strokeStyle=css("--line");
        g.fillRect(bx,by,tw,bh); g.strokeRect(bx,by,tw,bh);
        g.fillStyle=css("--ink"); g.textAlign="left"; g.textBaseline="middle";
        g.fillText(txt,bx+5,by+bh/2+.5);
      });
    }
  }
}
function medDt(p){ const d=[]; for(let i=1;i<p.length;i++) d.push(p[i][0]-p[i-1][0]);
  d.sort((a,b)=>a-b); return d[d.length>>1]||1; }

/* ---------------- app state ---------------- */
const SER_T={varName:"--temp",unit:"°C",col:1};
const SER_H={varName:"--hum", unit:"%", col:2};
const SER_F_OVERLAY={varName:"--feels",unit:"°C",col:3,axis:0,dash:[6,4]}; // denser than t32u [12,7]
const liveT=new Chart($("#cT"), [SER_T]);
const liveH=new Chart($("#cH"), [SER_H]);
const mixC =$("#cM")?new Chart($("#cM"), [SER_T,SER_H]):null;
function allCharts(){ return [liveT,liveH,mixC].filter(Boolean); }
let RF=null;   // t45u highlight rules (filters.js), mounted at init
allCharts().forEach(c=>{ c.peers=allCharts().filter(x=>x!==c); });
function redrawCharts(){ allCharts().forEach(c=>c.draw()); }
function readFlag(qKey, lsKey){
  const q=(()=>{ try{ return new URLSearchParams(location.search).get(qKey); }catch(e){ return null; } })();
  if(q==="1"||q==="on"||q==="true") return true;
  if(q==="0"||q==="off"||q==="false") return false;
  const v=LS.get(lsKey,"0");
  return v==="1"||v==="true";
}
let showFeels=readFlag("show","showFeels");
let plotFeels=readFlag("plot","plotFeels");
function applyFeelsMode(){
  document.body.dataset.showFeels = showFeels ? "1" : "0";
  document.body.dataset.plotFeels = plotFeels ? "1" : "0";
  const showChk=$("#showFeelsChk"); if(showChk) showChk.checked=showFeels;
  const plotChk=$("#plotFeelsChk"); if(plotChk) plotChk.checked=plotFeels;
  const bar=$("#tempNowbar") || document.querySelector(".nowbar");
  const cell=$("#feelsNowCell");
  if(cell){
    if(showFeels) cell.removeAttribute("hidden");
    else cell.setAttribute("hidden","");
  }
  if(bar){
    bar.classList.toggle("cols-3", !!showFeels);
    bar.classList.toggle("cols-2", !showFeels);
  }
  if(liveT) liveT.series = plotFeels ? [SER_T, SER_F_OVERLAY] : [SER_T];
  if(mixC) mixC.series = plotFeels ? [SER_T, SER_F_OVERLAY, SER_H] : [SER_T, SER_H];
  allCharts().forEach(c=>c.recolor());
  if(typeof applyY==="function") applyY();
  else redrawCharts();
}

/* left-drag on any plot → jump to that exact window (custom From/To) */
function selectRange(t0,t1){
  if(!(t1-t0>=30)) return;
  setParts("from",t0); setParts("to",t1);
  drawRange(t0,t1,"custom");
}
/* Visible window is [f,t]. Detail is fetched with a ±2× pad (min 2 h, cap
   14 d each side) and MERGED into a retained buffer so a pan does not drop
   the side we came from. A coarse all-time overview is loaded once and
   stitched into any gaps, so a fast pan past the detail pad shows a low-res
   line instead of a blank chart. Prefetch starts when the camera nears the
   detail edge, not only on pointer-up. */
let dataFirstTs=null, dataLastTs=null, bufFrom=null, bufTo=null, _viewSeq=0;
let overviewPts=null, detailPts=null, detailBucket=null;
let _histAbort=null, _prefetchTimer=null;
function dataHi(){
  const now=Math.round(Date.now()/1000)+serverTimeOffset;
  return dataLastTs!=null?Math.max(dataLastTs,now):now;
}
function dataLo(){ return dataFirstTs!=null?dataFirstTs:null; }
function clampViewWindow(f,t){
  let d=t-f; if(!(d>0)) return [f,t];
  const hi=dataHi(), lo=dataLo()!=null?dataLo():f;
  const minD=60, maxD=Math.max(minD,(hi-lo)||90*86400);
  if(d<minD){ const m=(f+t)/2; f=m-minD/2; t=m+minD/2; d=minD; }
  if(d>maxD){ const m=(f+t)/2; f=m-maxD/2; t=m+maxD/2; d=maxD; }
  if(t>hi){ t=hi; f=t-d; }
  if(f<lo){ f=lo; t=f+d; }
  if(t>hi) t=hi;
  return [f,t];
}
function stitchPts(){
  const det=detailPts||[], ov=overviewPts||[];
  if(!det.length) return ov.slice();
  if(!ov.length || bufFrom==null) return det.slice();
  const left=[], right=[];
  for(const p of ov){
    if(p[0]<bufFrom) left.push(p);
    else if(p[0]>bufTo) right.push(p);
  }
  return left.concat(det, right);
}
function applyCharts(f,t){
  const pts=(window.RoomShared?RoomShared.withFeels(stitchPts()):stitchPts());
  allCharts().forEach(c=>c.setData(pts,f,t));
  if(RF){ RF.setData(pts,true); RF.setWindow(f,t); }
  if(typeof applyY==="function") applyY();
  if(typeof scheduleChartCaps==="function") scheduleChartCaps(f,t);
}
function applyCamera(f,t){
  allCharts().forEach(c=>{ c.x0=f; c.x1=t; });
  if(typeof applyY==="function") applyY();
  else allCharts().forEach(c=>c.draw());
  if(typeof scheduleChartCaps==="function") scheduleChartCaps(f,t);
}
function detailCovers(bf,bt){
  if(bufFrom==null || bufTo==null || !detailPts || !detailPts.length) return false;
  return bufFrom<=bf+2 && bufTo>=bt-2;
}
function similarBucket(nb){
  if(detailBucket==null || nb==null) return false;
  return nb<=detailBucket*2 && nb>=detailBucket/2;
}
function fetchWindowFor(f,t,source){
  const d=Math.max(1,t-f), lo=dataLo(), hi=dataHi();
  let bf=f, bt=t;
  if(source!=="all"){
    const padS=Math.min(14*86400, Math.max(2*d, 2*3600));
    bf=f-padS; bt=t+padS;
    if(lo!=null && bf<lo) bf=lo;
    if(hi!=null && bt>hi) bt=hi;
  }
  const span=Math.max(1,bt-bf);
  const mul=Math.max(1, Math.ceil(span/d));
  const mx=Math.min(4000, maxXpts()*mul);
  const bucket=Math.max(1, Math.ceil(span/Math.max(1,mx)));
  return {bf,bt,mx,bucket,d};
}
function maybePrefetch(f,t){
  const {bf,bt,bucket,d}=fetchWindowFor(f,t,"custom");
  const near = !detailCovers(f,t) || (f-bufFrom < 0.4*d) || (bufTo-t < 0.4*d);
  if(!near) return;
  if(detailCovers(bf,bt) && similarBucket(bucket)) return;
  clearTimeout(_prefetchTimer);
  _prefetchTimer=setTimeout(()=>drawRange(f,t,"custom",null,{quiet:true}),100);
}
function setViewWindow(f,t,commit){
  const d=t-f; if(!(d>=30)) return;
  [f,t]=clampViewWindow(f,t);
  setParts("from",f); setParts("to",t);
  applyCamera(f,t);
  if(commit){
    clearTimeout(_prefetchTimer);
    drawRange(f,t,"custom",null,{quiet:true});
  }else{
    maybePrefetch(f,t);
  }
}
allCharts().forEach(c=>{ c.onSelect=selectRange; c.onPan=setViewWindow; c.onZoom=setViewWindow; });

/* ---------------- plot layout: side-by-side / stacked / combined ----------------
   Not persisted — always opens on the default (stacked) layout. */
let layout = "ud";
function applyLayout(){
  document.body.dataset.layout = layout;
  document.querySelectorAll("#laySel button").forEach(b=>
    b.classList.toggle("on", b.dataset.lay===layout));
  requestAnimationFrame(redrawCharts);
}
document.querySelectorAll("#laySel button").forEach(b=>{
  b.onclick=()=>{ layout = b.dataset.lay; applyLayout(); };
});

let sampleInterval=10, bytesPerRow=40, pollTimer=null, serverTimeOffset=0;
let timeSyncAttempted=false;   // browser→board clock fix at most once per page

const u2s=(v,u)=>clamp(Math.round((+v.value||1)*(+u.value)),1,86400);
function s2u(s,v,u){ let k=1; if(s%3600===0&&s>=3600)k=3600; else if(s%60===0&&s>=60)k=60;
  u.value=String(k); v.value=String(s/k); }

/* effective [from,to] currently shown */
function shownRange(){ return [fromEpoch(), toEpoch()]; }

/* small grey caption next to the big numbers: when this reading was taken
   (clock time, to the minute — e.g. "1:13 AM") */
let lastReadingTs=0;
function renderAgo(){
  if(window.RoomShared) RoomShared.setSampleTs(lastReadingTs);
  else{
    let s="";
    if(lastReadingTs){
      const d=new Date(lastReadingTs*1000);
      let h=d.getHours(); const ap=h<12?"AM":"PM"; h=h%12||12;
      s=h+":"+pad(d.getMinutes())+" "+ap;
    }
    const a=$("#tAgo"), b=$("#hAgo"), c=$("#fAgo");
    if(a) a.textContent=s; if(b) b.textContent=s; if(c) c.textContent=s;
  }
}
function paintFeelsNow(t,h){
  const at=window.RoomShared?RoomShared.apparentTemp(t,h):NaN;
  const txt=isFinite(at)?at.toFixed(1):"–";
  const fv=$("#fv"); if(fv) fv.textContent=txt;
  const side=$("#fvSide"); if(side) side.textContent=txt;
}

async function tick(){
  try{
    const cur=await api("/api/current");
    markOnline(true);
    if(cur.server_time){
      const nowSec=Math.round(Date.now()/1000);
      serverTimeOffset = cur.server_time - nowSec;
      // Fallback only: board has no RTC; chrony is primary. Try once per page
      // when skew is large; server refuses if NTP already locked.
      if(!timeSyncAttempted && Math.abs(serverTimeOffset) > 90){
        timeSyncAttempted=true;
        try{
          const tr=await api("/api/time",{method:"POST",
            headers:{"Content-Type":"application/json"},
            body:JSON.stringify({epoch:nowSec})});
          if(tr && tr.server_time!=null)
            serverTimeOffset = tr.applied ? 0 : (tr.server_time - Math.round(Date.now()/1000));
        }catch(e){}
      }
    }
    const r=cur.reading;
    if(r){ $("#tv").textContent=r.temp.toFixed(1); $("#hv").textContent=r.hum.toFixed(0);
      paintFeelsNow(r.temp, r.hum);
      lastReadingTs=r.ts; renderAgo(); }
    const stale = r && r.age_s>Math.max(60,sampleInterval*4);
    if(cur.error){
      $("#dot").className="warn"; $("#dot").title="sensor error: "+cur.error;
      $("#errmsg").textContent="⚠ sensor: "+cur.error;
    }else{
      $("#errmsg").textContent = stale ? "⚠ no fresh reading" : "";
    }
    if(cur.config){
      sampleInterval=cur.config.sample_interval_s;
      if(![$("#storeVal"),$("#storeUnit")].includes(document.activeElement)){
        s2u(cur.config.store_interval_s,$("#storeVal"),$("#storeUnit")); updateEst();
      }
      if(cur.config.ac_params && !acParamsLoaded){
        fillAcParams(cur.config.ac_params); acParamsLoaded=true;
      }
    }
  }catch(e){ markOnline(false); }
  clearTimeout(pollTimer);
  pollTimer=setTimeout(tick, clamp(sampleInterval,3,3600)*1000);
}
function markOnline(ok){
  const d=$("#dot"); d.className=ok?"ok":"err"; d.title=ok?"connected":"offline";
  document.title=(ok?"":"⚠ ")+pageTitle();
}
/* cap on points fetched per history query (server also honours &max=) */
const maxXpts=()=>clamp(parseInt($("#maxXpts").value,10)||1000,50,6000);
$("#maxXpts").onchange=()=>replotRange();

let dbBytes=0, dbRows=0;
async function refreshStats(){
  try{ const s=await api("/api/stats");
    bytesPerRow=s.bytes_per_row||40; dbRows=s.count||0;
    dbBytes=(s.data_bytes!=null)?s.data_bytes:(dbRows*bytesPerRow);
    if(s.first_ts!=null) dataFirstTs=s.first_ts;
    if(s.last_ts!=null) dataLastTs=s.last_ts;
    updateEst();
    if(window.RoomData) window.RoomData.refresh();
  }catch(e){}
}
function updateEst(){
  const s=u2s($("#storeVal"),$("#storeUnit"));
  const ps=bytesPerRow/s;
  $("#est").innerHTML="≈ <b>"+fmtBytes(ps*86400)+"</b> / day · <b>"+
    fmtBytes(ps*86400*30)+"</b> / month";
}
$("#storeVal").oninput=$("#storeUnit").onchange=updateEst;

/* Y-axis ranges: min/max fields are remembered. autoY_temp persists too
   (default on) so a custom 20–35 range is kept if the user turns auto off.
   When auto is on, temp and feels-like share one auto-fit range (union of
   both series, with padding) so Option B's two charts stay comparable. */
const YFIELDS=["#tYmin","#tYmax","#hYmin","#hYmax"];
function initY(){
  for(const id of YFIELDS) $(id).value = LS.get(id.slice(1), $(id).value);
  const autoEl=$("#autoY");
  if(autoEl){
    const saved=LS.get("autoY_temp","1");
    autoEl.checked = saved!=="0" && saved!=="false";
  }
}
function visiblePtsForY(){
  let f,t;
  try{ const r=shownRange(); f=r[0]; t=r[1]; }catch(e){ return []; }
  if(f==null||t==null||!(t>f)) return [];
  const raw=typeof stitchPts==="function"?stitchPts():[];
  const pts=window.RoomShared?RoomShared.withFeels(raw):raw;
  return typeof visibleSlice==="function"?visibleSlice(pts,f,t):pts;
}
function rangeOfCols(pts, cols, padFrac, minPad){
  let lo=Infinity, hi=-Infinity;
  for(const row of pts){
    for(const c of cols){
      const v=row[c];
      if(isFinite(v)){ if(v<lo)lo=v; if(v>hi)hi=v; }
    }
  }
  if(!isFinite(lo)) return null;
  if(lo===hi){ lo-=1; hi+=1; }
  const pad=Math.max((hi-lo)*padFrac, minPad||0);
  return [lo-pad, hi+pad];
}
function applyY(){
  const a=$("#autoY").checked;
  const tr=[+$("#tYmin").value,+$("#tYmax").value], hr=[+$("#hYmin").value,+$("#hYmax").value];
  let tRange=tr, hRange=hr, tAuto=a, hAuto=a;
  if(a){
    const pts=visiblePtsForY();
    const tCols=plotFeels?[1,3]:[1];
    const sh=rangeOfCols(pts, tCols, 0.14, 0.4);
    const hh=rangeOfCols(pts, [2], 0.12, 1);
    if(sh){ tRange=sh; tAuto=false; }
    if(hh){ hRange=hh; hAuto=false; }
  }
  const tPair=!!plotFeels;
  if(liveT) liveT.setY(tPair?[tRange,tRange]:[tRange], tAuto);
  if(liveH) liveH.setY([hRange], hAuto);
  if(mixC) mixC.setY(tPair?[tRange,tRange,hRange]:[tRange,hRange], tAuto&&hAuto);
  for(const id of YFIELDS) $(id).disabled=a;
}
$("#autoY").oninput = $("#autoY").onchange = ()=>{
  LS.set("autoY_temp", $("#autoY").checked?"1":"0");
  applyY();
};
YFIELDS.forEach(id=>{
  $(id).oninput = $(id).onchange = () => { LS.set(id.slice(1), $(id).value); applyY(); };
});

/* ---------------- AC-on detection overlay ----------------
   The server judges from the raw stored rows (never this plot's decimated view):
   a fast coordinated temp+humidity pull-down, then a sustained sawtooth, ending
   when the sawtooth dies and temperature climbs back. We just shade the runs and
   tally the hours. Default on.

   Fetch the full data extent once (and refresh at most every 3 min). Production
   /api/ac may full-rescan ~90 days when its 240 s cache goes stale (~12 s on
   this board); repeating that on every pan was a major stall. Caption stats
   stay on the visible [from,to] window; bands use the cached full set. */
let acEnabled = true; // Always on by default, user can turn it off temporarily
let acKey="", acAt=0;
let acBufIntervals=[];   // AC intervals (full extent, clipped at render)
let acAllIntervals=null, acAllAt=0, acAllPromise=null;
$("#acChk").checked = acEnabled;
function acStatsForWindow(intervals, f, t){
  const clipped=[];
  for(const sp of (intervals||[])){
    const s2=Math.max(sp[0], f), e2=Math.min(sp[1], t);
    if(e2-s2>60) clipped.push([s2,e2]);
  }
  const on_s=clipped.reduce((a,sp)=>a+(sp[1]-sp[0]),0);
  const win=t-f;
  return {intervals:clipped, on_s, ratio: win? on_s/win : 0};
}
/* Visible-window stats (checkbox-selected) plus AC tally, on the chart caption.
   Throttled to one paint per animation frame so a fast pan does not redo the
   O(n) pass or touch the DOM on every pointer event. */
const STAT_FIELDS=[
  {k:"min", labelKey:"minLbl", on:true},
  {k:"max", labelKey:"maxLbl", on:true},
  {k:"avg", labelKey:"avgLbl", on:true},
  {k:"std", labelKey:"stdLbl", on:false, tipKey:"stdTip"}
];
function defaultStatSel(){ const o={}; STAT_FIELDS.forEach(f=>o[f.k]=!!f.on); return o; }
function loadStatSel(key){
  const d=defaultStatSel();
  let raw=null;
  try{ raw=JSON.parse(LS.get(key,"null")); }catch(e){ raw=null; }
  if(raw && typeof raw==="object"){
    STAT_FIELDS.forEach(f=>{ if(typeof raw[f.k]==="boolean") d[f.k]=raw[f.k]; });
  }
  return d;
}
let statSel=loadStatSel("statSel_temp");
function fmtNum(v, digits){
  if(v==null || !isFinite(v)) return "—";
  const d=digits==null?1:digits;
  return d<=0 ? String(Math.round(v)) : Number(v).toFixed(d);
}
function statsOf(pts, col, t0, t1){
  let n=0,s=0,ss=0,lo=Infinity,hi=-Infinity,latest=null;
  const bounded=t0!=null && t1!=null;
  for(const r of pts){
    if(bounded && (r[0]<t0 || r[0]>t1)) continue;
    const v=r[col]; if(v==null || !isFinite(v)) continue;
    n++; s+=v; ss+=v*v; if(v<lo)lo=v; if(v>hi)hi=v; latest=v;
  }
  if(!n) return null;
  const avg=s/n;
  const std=n>=2 ? Math.sqrt(Math.max(0, (ss - s*s/n)/(n-1))) : 0;
  return {min:lo, max:hi, avg, std, n, latest, range:hi-lo};
}
function fmtChartStats(st, sel, digits, prefix){
  if(!st || !sel) return "";
  const bits=[];
  if(sel.min) bits.push(tr("minLbl")+" "+fmtNum(st.min, digits));
  if(sel.max) bits.push(tr("maxLbl")+" "+fmtNum(st.max, digits));
  if(sel.avg) bits.push(tr("avgLbl")+" "+fmtNum(st.avg, digits));
  if(sel.std) bits.push(tr("stdLbl")+" "+(st.n>=2?fmtNum(st.std, digits):"—"));
  if(!bits.length) return "";
  const body=bits.join(" · ");
  return prefix ? (prefix+" "+body) : body;
}
function joinCap(a,b){ return [a,b].filter(Boolean).join(" · "); }
function escCap(s){ return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;"); }
function fmtDetectTally(icon, hoursTxt, pct, n){
  if(!icon) return null;
  let text=hoursTxt+"h - "+pct+"%";
  if(n>1) text+=" - "+n+"x";
  return {icon, text};
}
function setCap(id, txt){ const el=$(id); if(el){ el.textContent=txt||""; } }
function setAccap(id, statsTxt, tally){
  const el=$(id); if(!el) return;
  const parts=[];
  if(statsTxt) parts.push('<span class="accap-stats">'+escCap(statsTxt)+'</span>');
  if(tally && tally.text){
    if(statsTxt) parts.push('<span class="accap-sep"> • </span>');
    parts.push('<span class="accap-tally">'+escCap(tally.icon)+" "+escCap(tally.text)+'</span>');
  }
  el.innerHTML=parts.join("");
}
function mountAboutModal(){
  const btn=$("#aboutBtn"), modal=$("#aboutModal");
  if(!btn||!modal) return;
  const open=v=>modal.classList.toggle("open", !!v);
  btn.addEventListener("click", ()=>open(true));
  try{ if(/[?&]about=1(?:&|$)/.test(location.search)) open(true); }catch(_){}
  const close=$("#aboutModalClose"), scrim=$("#aboutScrim");
  if(close) close.addEventListener("click", ()=>open(false));
  if(scrim) scrim.addEventListener("click", ()=>open(false));
  document.addEventListener("keydown", e=>{
    if(e.key==="Escape" && modal.classList.contains("open")) open(false);
  });

  try{
    if(/[?&]measure=1(?:&|$)/.test(location.search)){
      const pick=sel=>{
        const el=document.querySelector(sel);
        if(!el) return null;
        const r=el.getBoundingClientRect();
        const cs=getComputedStyle(el);
        return {sel,width:+r.width.toFixed(2),height:+r.height.toFixed(2),
          left:+r.left.toFixed(2),right:+r.right.toFixed(2),top:+r.top.toFixed(2),
          flex:cs.flex,minWidth:cs.minWidth};
      };
      const row=document.querySelector(".r.checks");
      const gear=document.querySelector("#acGear, #lampGear");
      const rr=row&&row.getBoundingClientRect();
      const gr=gear&&gear.getBoundingClientRect();
      const data={
        page:document.body.dataset.page||location.pathname,
        viewport:{w:innerWidth,h:innerHeight},
        checks:pick(".r.checks"),
        autoY:pick(".r.checks > label"),
        acRow:pick(".ac-row"),
        lampRow:pick(".lamp-row"),
        acGear:pick("#acGear"),
        lampGear:pick("#lampGear"),
        gapAfterGear:(rr&&gr)?+(rr.right-gr.right).toFixed(2):null,
        aboutDrawer:pick(".about-drawer"),
        aboutBtn:pick("#aboutBtn")
      };
      const pre=document.createElement("pre");
      pre.id="t28uMeasure";
      pre.textContent=JSON.stringify(data);
      pre.style.cssText="position:fixed;left:0;bottom:0;z-index:9999;max-height:40%;overflow:auto;background:#111;color:#0f0;font:11px/1.3 monospace;padding:6px;margin:0;white-space:pre-wrap;";
      document.body.appendChild(pre);
    }
  }catch(e){ console.error(e); }

}
function visibleSlice(pts,f,t){
  if(!pts||!pts.length) return [];
  let lo=0, hi=pts.length-1;
  while(lo<hi && pts[lo][0]<f) lo++;
  while(hi>lo && pts[hi][0]>t) hi--;
  if(pts[lo][0]>t || pts[hi][0]<f) return [];
  return pts.slice(lo, hi+1);
}
let _capRaf=0, _capF=null, _capT=null;
function scheduleChartCaps(f,t){
  if(f==null||t==null){ const r=shownRange(); f=r[0]; t=r[1]; }
  _capF=f; _capT=t;
  if(_capRaf) return;
  _capRaf=requestAnimationFrame(()=>{ _capRaf=0; paintChartCaps(_capF,_capT); });
}
function paintChartCaps(f,t){
  if(f==null||t==null||!(t>f)){
    setCap("#acCapT",""); setCap("#statCapH",""); setCap("#acCapM","");
    setCap("#feelsCap",""); setCap("#tfCap","");
    if(RF) RF.setWindow(null,null);
    return;
  }
  if(RF) RF.setWindow(f,t);
  const pts=visibleSlice(window.RoomShared?RoomShared.withFeels(stitchPts()):stitchPts(), f, t);
  const tSt=statsOf(pts,1,f,t), hSt=statsOf(pts,2,f,t), fSt=statsOf(pts,3,f,t);
  let acTally=null;
  if(acEnabled){
    // Show … until /api/ac (or its 3 min cache) has loaded; after that always
    // show the tally, including ❄ 0.0h - 0% when the window has no runs.
    if(acAllIntervals==null) acTally={icon:"❄", text:"…"};
    else{
      const r=acStatsForWindow(acBufIntervals, f, t);
      const h=(r.on_s/3600).toFixed(1), pct=Math.round(r.ratio*100), n=r.intervals.length;
      acTally=fmtDetectTally("❄", h, pct, n);
    }
  }
  setAccap("#acCapT", fmtChartStats(tSt, statSel, 1), acTally);
  setCap("#statCapH", fmtChartStats(hSt, statSel, 1));
  setCap("#feelsCap", fmtChartStats(fSt, statSel, 1));
  const mixStats=[fmtChartStats(tSt, statSel, 1, "T"), fmtChartStats(hSt, statSel, 1, "H")].filter(Boolean).join(" · ");
  setAccap("#acCapM", mixStats, acTally);
  const tfStats=[fmtChartStats(tSt, statSel, 1, "T"), fmtChartStats(fSt, statSel, 1, "F")].filter(Boolean).join(" · ");
  setAccap("#tfCap", tfStats, acTally);
}
function tr(k){ const d=I18N[lang]; return (d && d[k]!=null) ? d[k] : k; }
function mountStatChecks(){
  const el=$("#statChecks"); if(!el) return;
  el.innerHTML=STAT_FIELDS.map(f=>{
    const tip=f.tipKey?` title="${tr(f.tipKey).replace(/"/g,"&quot;")}"`:"";
    return `<label${tip}><input type="checkbox" data-stat="${f.k}"${statSel[f.k]?" checked":""}> <span data-i18n="${f.labelKey}">${tr(f.labelKey)}</span></label>`;
  }).join("");
  el.querySelectorAll("input[data-stat]").forEach(inp=>{
    inp.onchange=()=>{
      statSel[inp.dataset.stat]=inp.checked;
      try{ LS.set("statSel_temp", JSON.stringify(statSel)); }catch(e){}
      scheduleChartCaps();
    };
  });
}
async function loadAcAll(force){
  const lo=dataLo(), hi=dataHi();
  if(lo==null || hi==null || hi<=lo) return acAllIntervals||[];
  if(!force && acAllIntervals && (Date.now()-acAllAt)<180000) return acAllIntervals;
  if(acAllPromise) return acAllPromise;
  acAllPromise=(async()=>{
    try{
      const r=await api(`/api/ac?from=${Math.floor(lo)}&to=${Math.ceil(hi)}`);
      acAllIntervals=r.intervals||[];
      acAllAt=Date.now();
      return acAllIntervals;
    }finally{ acAllPromise=null; }
  })();
  return acAllPromise;
}
async function refreshAc(force){
  const [f,t]=shownRange();
  if(!acEnabled || f==null || t==null || t<=f){
    acBufIntervals=[];
    allCharts().forEach(c=>c.setAc([])); scheduleChartCaps(); return;
  }
  if(!force && acAllIntervals && (Date.now()-acAllAt)<180000){
    acBufIntervals=acAllIntervals;
    allCharts().forEach(c=>c.setAc(acBufIntervals));
    scheduleChartCaps(f,t);
    return;
  }
  try{
    const all=await loadAcAll(force);
    if(!acEnabled) return;
    acBufIntervals=all;
    allCharts().forEach(c=>c.setAc(acBufIntervals));
    scheduleChartCaps(f,t);
  }catch(e){ /* older server / transient — keep last overlay */ }
}
function applyAc(){ $("#acChk").checked=acEnabled; refreshAc(true); }
$("#acChk").onchange=()=>{ acEnabled=$("#acChk").checked;
  LS.set("ac",acEnabled?"1":"0"); refreshAc(true); };

function flash(sel){
  const b=$(sel); if(!b) return;
  if(!b._t) b.dataset.o=b.textContent;          // capture label only when not mid-flash
  b.textContent="✓"; b.classList.add("okflash");
  clearTimeout(b._t); b._t=setTimeout(()=>{
    b.textContent=b.dataset.o; b.classList.remove("okflash"); b._t=null; },1400);
}
/* one cadence knob now: the sensor is read at the same interval it is stored */
$("#storeApply").onclick=async()=>{
  try{
  const s=u2s($("#storeVal"),$("#storeUnit"));
  const res=await api("/api/config",{method:"POST",headers:{"Content-Type":"application/json"},
    body:JSON.stringify({store_interval_s:s, sample_interval_s:s})});
  s2u(res.config.store_interval_s,$("#storeVal"),$("#storeUnit"));
  sampleInterval=res.config.sample_interval_s;
  bytesPerRow=res.stats.bytes_per_row||bytesPerRow; updateEst(); refreshStats(); flash("#storeApply");
  const m=$("#rateMsg"); if(m) m.hidden=true;
  }catch(e){ if(window.RoomData) window.RoomData.rateError(e); }
};

let acParamsLoaded=false;
const AC_DEFAULTS={min_run_min:25,short_run_min:45,merge_gap_min:30,
  dT_fast:-0.55,dT_very_fast:-0.90,dAH_fast:-0.45,osc_on:0.12,prom_min:0.20,
  min_span:2.0,min_span_nosaw:3.0};
function fillAcParams(p){
  if(!p) return;
  $("#acMinRun").value=p.min_run_min??AC_DEFAULTS.min_run_min;
  $("#acShortRun").value=p.short_run_min??AC_DEFAULTS.short_run_min;
  $("#acMergeGap").value=p.merge_gap_min??AC_DEFAULTS.merge_gap_min;
  $("#acDTFast").value=p.dT_fast??AC_DEFAULTS.dT_fast;
  $("#acDTVery").value=p.dT_very_fast??AC_DEFAULTS.dT_very_fast;
  $("#acDAHFast").value=p.dAH_fast??AC_DEFAULTS.dAH_fast;
  $("#acOscOn").value=p.osc_on??AC_DEFAULTS.osc_on;
  $("#acProm").value=p.prom_min??AC_DEFAULTS.prom_min;
  $("#acMinSpan").value=p.min_span??AC_DEFAULTS.min_span;
  $("#acMinSpanNosaw").value=p.min_span_nosaw??AC_DEFAULTS.min_span_nosaw;
}
function readAcParams(){
  return {
    min_run_min:+$("#acMinRun").value,
    short_run_min:+$("#acShortRun").value,
    merge_gap_min:+$("#acMergeGap").value,
    dT_fast:+$("#acDTFast").value,
    dT_very_fast:+$("#acDTVery").value,
    dAH_fast:+$("#acDAHFast").value,
    osc_on:+$("#acOscOn").value,
    prom_min:+$("#acProm").value,
    min_span:+$("#acMinSpan").value,
    min_span_nosaw:+$("#acMinSpanNosaw").value,
  };
}
function setAcModal(open){
  $("#acModal").classList.toggle("open", !!open);
  if(open) $("#acMinRun").focus();
}
$("#acGear").onclick=e=>{ e.preventDefault(); e.stopPropagation(); setAcModal(true); };
$("#acModalClose").onclick=()=>setAcModal(false);
$("#acScrim").onclick=()=>setAcModal(false);
document.addEventListener("keydown",e=>{
  if(e.key==="Escape" && $("#acModal").classList.contains("open")) setAcModal(false);
});
$("#acApply").onclick=async()=>{
  try{
    const res=await api("/api/config",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({ac_params:readAcParams()})});
    fillAcParams(res.config&&res.config.ac_params);
    acKey=""; await refreshAc(true); flash("#acApply");
  }catch(e){ alert("AC params: "+e.message); }
};
$("#acReset").onclick=()=>{ fillAcParams(AC_DEFAULTS); };

/* quick windows — each plots [now-sec, now] from stored history */
const QUICK=[["1hr",3600],["6hr",21600],["1d",86400],["7d",604800],["1mon",2592000]];
/* which option is driving the current plot — mutually exclusive:
   "q<sec>" = a quick-window button · "all" = full dataset ·
   "custom" = the From/To box (only when edited by hand) */
let rangeSource="q21600";
function setRangeActive(){
  const r = rangeSource;
  $("#rangeBox").classList.toggle("active", r==="custom");   // only when set by hand
  document.querySelectorAll("#quick button[data-sec]").forEach(b=>
    b.classList.toggle("on", r==="q"+b.dataset.sec));
  $("#allBtn").classList.toggle("on", r==="all");
}

/* quick-window buttons + ALL, filling the #quick grid (3 per row) */
for(const [lab,val] of QUICK){
  const b=document.createElement("button"); b.className="sm"; b.textContent=lab;
  b.dataset.sec=val;
  b.onclick=()=>{ const now=Math.round(Date.now()/1000) + serverTimeOffset;
    const f=Math.round((now-val)), t=Math.round(now);
    setParts("from",f); setParts("to",t);
    drawRange(f,t,"q"+val,lab); };
  $("#quick").appendChild(b);
}
const allBtn=document.createElement("button");
allBtn.className="sm"; allBtn.id="allBtn"; allBtn.textContent="ALL";
allBtn.onclick=()=>plotAll();
$("#quick").appendChild(allBtn);
function mergeDetail(h){
  const pts=h.points||[];
  const nb=h.bucket_s||1, nf=h.from, nt=h.to;
  const similar=similarBucket(nb) && detailPts && detailPts.length && bufFrom!=null;
  const overlap=similar && nf<=bufTo+nb*2 && nt>=bufFrom-nb*2;
  if(overlap){
    const kept=[];
    for(const p of detailPts){ if(p[0]<nf || p[0]>nt) kept.push(p); }
    const merged=[];
    let i=0,j=0;
    while(i<kept.length || j<pts.length){
      if(j>=pts.length || (i<kept.length && kept[i][0]<pts[j][0])) merged.push(kept[i++]);
      else if(i<kept.length && j<pts.length && kept[i][0]===pts[j][0]){ merged.push(pts[j]); i++; j++; }
      else merged.push(pts[j++]);
    }
    detailPts=merged;
    bufFrom=Math.min(bufFrom,nf); bufTo=Math.max(bufTo,nt);
    detailBucket=Math.max(detailBucket,nb);
    if(detailPts.length>12000){
      const [vf,vt]=shownRange();
      const dd=Math.max(1,vt-vf), a=vf-4*dd, b=vt+4*dd;
      detailPts=detailPts.filter(p=>p[0]>=a && p[0]<=b);
      if(detailPts.length){ bufFrom=detailPts[0][0]; bufTo=detailPts[detailPts.length-1][0]; }
    }
  }else{
    detailPts=pts; bufFrom=nf; bufTo=nt; detailBucket=nb;
  }
}
async function ensureOverview(){
  const lo=dataLo(), hi=dataHi();
  if(lo==null||hi==null||hi<=lo) return;
  if(overviewPts && overviewPts.length) return;
  try{
    const h=await api(`/api/history?from=${lo}&to=${hi}&max=1500`);
    if(h && h.points){
      overviewPts=h.points;
      const [vf,vt]=shownRange();
      if(vf!=null && vt!=null && vt>vf) applyCharts(vf,vt);
    }
  }catch(e){}
}
async function drawRange(f,t,source,label,opts){
  if(f==null||t==null||t<=f){ $("#histInfo").textContent="pick a valid From/To"; return; }
  const quiet=opts&&opts.quiet;
  const {bf,bt,mx,bucket}=fetchWindowFor(f,t,source);
  if(source!=="all" && detailCovers(bf,bt) && similarBucket(bucket)){
    applyCharts(f,t);
    rangeSource=source; setRangeActive();
    if(!quiet) $("#histInfo").textContent=(label?label+" · ":"")+(detailPts?detailPts.length:0)+" pts";
    refreshAc();
    return;
  }
  const seq=++_viewSeq;
  if(_histAbort) try{ _histAbort.abort(); }catch(e){}
  _histAbort=(typeof AbortController!=="undefined")?new AbortController():null;
  if(!quiet) $("#histInfo").textContent="loading…";
  applyCharts(f,t);   // overview (if any) already fills gaps while detail loads
  try{
    const opt=_histAbort?{signal:_histAbort.signal}:undefined;
    const h=await api(`/api/history?from=${bf}&to=${bt}&max=${mx}`, opt);
    if(seq!==_viewSeq) return;
    mergeDetail(h);
    applyCharts(f,t);
    rangeSource=source; setRangeActive();
    $("#histInfo").textContent=(label?label+" · ":"")+h.points.length+" pts";
    refreshAc();
  }catch(e){
    if(e && e.name==="AbortError") return;
    if(!quiet) $("#histInfo").textContent="error: "+e.message;
  }
}
function plotCustom(){
  drawRange(fromEpoch(), toEpoch(), "custom");
}
async function plotAll(){
  $("#histInfo").textContent="loading…";
  try{
    const s=await api("/api/stats");
    if(!s.count || s.first_ts==null){ $("#histInfo").textContent="no stored data"; return; }
    const f=s.first_ts, t=s.last_ts;
    setParts("from",f); setParts("to",t);   // keep from/to in sync for export / delete
    drawRange(f,t,"all","all data");
  }catch(e){ $("#histInfo").textContent="error: "+e.message; }
}
/* re-run whatever option is active (e.g. after Max X pts changed) */
function replotRange(){
  if(rangeSource==="all") return plotAll();
  drawRange(fromEpoch(), toEpoch(), rangeSource||"custom");
}
$("#rangeApply").onclick=plotCustom;
const DTF=["#fromDate","#fromH","#fromM","#toDate","#toH","#toM"];
/* touching any From/To field makes the box the (only) highlighted option */
DTF.forEach(s=>{ $(s).oninput=()=>{ rangeSource="custom"; setRangeActive(); }; });
/* clamp the typed hour/minute, and re-plot: PC via Apply, phone on field change */
for(const [id,mx] of [["#fromH",23],["#toH",23],["#fromM",59],["#toM",59]]){
  $(id).addEventListener("change",()=>{ const el=$(id);
    if(el.value!=="") el.value=clamp(parseInt(el.value,10)||0,0,mx); });
}
DTF.forEach(s=>{ $(s).addEventListener("change",()=>{ if(isMobile()) plotCustom(); }); });
/* click the date field to open the native calendar (Edge/Chrome) */
for(const s of ["#fromDate","#toDate"]){
  const el=$(s); el.addEventListener("click",()=>{ try{ el.showPicker(); }catch(e){} });
}

/* export / delete / rate now live in the shared "Data & sensor" section (datatools.js).
   This host tells it where the data is. Delete is POSTed by datatools.js to /api/delete,
   which the 8081 dev proxy answers with 405. */
window.RoomDataHost={
  page:"temp", sim:false,
  shown:()=>shownRange(),
  all:()=>{ const lo=dataLo(), hi=dataHi(); return (lo!=null&&hi!=null)?[lo,hi]:null; },
  count:async(f,t)=>{
    if(f==null){ const s=await api("/api/stats"); const n=s.count||0;
      return {n, bytes:(s.data_bytes!=null)?s.data_bytes:n*(s.bytes_per_row||bytesPerRow||40)}; }
    const s=await api(`/api/stats?from=${Math.floor(f)}&to=${Math.ceil(t)}`);
    return {n:s.sel_count||0, bytes:s.sel_bytes_est||0};
  },
  exportRange:(f,t,fmt)=>{ window.location.href=`/api/export?from=${Math.floor(f)}&to=${Math.ceil(t)}&format=${fmt}`; },
  afterDelete:async()=>{ await refreshStats(); replotRange(); },
  info:()=>{
    const s=u2s($("#storeVal"),$("#storeUnit"));
    const iv = s%3600===0 ? [s/3600,"h"] : s%60===0 ? [s/60,"min"] : [s,"s"];
    const every = "every "+iv[0]+" "+iv[1];
    return (dbRows? dbRows.toLocaleString()+" rows · "+fmtBytes(dbBytes)+" · " : "")+every;
  }
};
if(window.RoomData) window.RoomData.refresh();

/* clock — always AM/PM, ignore locale */
function fmtClock(d){
  let h=d.getHours(); const ap=h<12?"AM":"PM"; h=h%12||12;
  return h+":"+pad(d.getMinutes())+":"+pad(d.getSeconds())+" "+ap;
}
setInterval(()=>{ $("#clock").textContent=fmtClock(new Date()); },1000);
$("#clock").textContent=fmtClock(new Date());

/* t45u: highlight rules — sensors on this page: temperature, humidity, feels-like */
if(window.RoomFilters){
  RF=RoomFilters.mount({
    page:"temp",
    vars:[
      {key:"temp",       col:1, unit:"°C",  names:{en:"Temperature"},     ex:"temp > 30"},
      {key:"hum",        col:2, unit:"%RH", names:{en:"Humidity"},     ex:"hum > 70"},
      {key:"feels_like", col:3, unit:"°C",  names:{en:"Feels like"}, aliases:["feel_like","feels"], ex:"feels_like > 28"}
    ],
    charts:[
      {key:"temp", names:{en:"Temperature"}, chart:liveT, capEl:"#acCapT",   vars:["temp","feels_like"]},
      {key:"hum",  names:{en:"Humidity"}, chart:liveH, capEl:"#statCapH", vars:["hum"]},
      mixC?{key:"mix", follows:["temp","hum"], chart:mixC, capEl:"#acCapM"}:null
    ].filter(Boolean),
    exA:"feels_like > 28 and hum > 60",
    exB:"x = temp - 0.5\nif x > 30 or (temp > 28 and hum > 70):\n    return true\nreturn false",
    exC:"if (temp > 30) { return true } else { return false }",
    examples:["20 < temp < 26","abs(feels_like - temp) > 2","hum > 60 and not temp < 24"]
  });
}
/* init */
applyDtStep();
applyTheme(); applyLang(); applyLayout(); initY(); applyFont();
applyFeelsMode();
applyAc();
if(typeof mountAboutModal==="function") mountAboutModal();
if(window.RoomShared) RoomShared.mountTimeDisplay();
function bindFeelToggle(sel, key, assign){
  const el=$(sel);
  if(!el) return;
  el.checked = key==="showFeels" ? showFeels : plotFeels;
  el.onchange=()=>{
    assign(el.checked);
    LS.set(key, el.checked?"1":"0");
    applyFeelsMode();
    if(typeof scheduleChartCaps==="function") scheduleChartCaps();
  };
}
bindFeelToggle("#showFeelsChk","showFeels", v=>{ showFeels=v; });
bindFeelToggle("#plotFeelsChk","plotFeels", v=>{ plotFeels=v; });
if(window.RoomShared) RoomShared.mountDesktopPreview();
const previewOn = window.RoomShared && RoomShared.isDesktopPreview && RoomShared.isDesktopPreview();
setPanel(previewOn ? "open" : (isMobile() ? "closed" : LS.get("panel","open")));
try{ if(/[?&]panel=1(?:&|$)/.test(location.search)) setPanel("open"); }catch(_){}
(async function boot(){
  await tick(); await refreshStats(); setInterval(refreshStats,30000);
  setTimeout(()=>ensureOverview(),400); // after 6 h query starts; does not block it
  const now=Math.round(Date.now()/1000) + serverTimeOffset;
  setParts("from",now-21600); setParts("to",now);
  $('#quick button[data-sec="21600"]').click();   // default view: last 6 h
})();
