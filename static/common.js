/* Shared Room IoT frontend helpers (op0-roomiot, port 8080).
   Chart interaction code is reused from the Temp/Moist page:
   left-drag select, middle-drag / one-finger pan, Shift+wheel zoom, two-finger pinch. */
(function(global){
"use strict";
try{ if(document.documentElement){ document.documentElement.lang="en"; } }catch(e){}
const $ = s => document.querySelector(s);
const clamp = (v,a,b) => Math.max(a,Math.min(b,v));
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const pad = n => String(n).padStart(2,"0");
const LS = { get:(k,d)=>{try{return localStorage.getItem(k)??d}catch(e){return d}},
             set:(k,v)=>{try{localStorage.setItem(k,v)}catch(e){}},
             getJSON:(k,d)=>{try{const v=localStorage.getItem(k);return v?JSON.parse(v):d}catch(e){return d}},
             setJSON:(k,v)=>{try{localStorage.setItem(k,JSON.stringify(v))}catch(e){}} };
const isMobile = () => matchMedia("(max-width:760px)").matches;

function fmtVal(s,v){
  if(s && typeof s.fmt==="function") return s.fmt(v);
  const d = (s && s.digits!=null) ? s.digits : 1;
  return Number(v).toFixed(d);
}
function fmtTick(s,v){
  if(s && typeof s.tickFmt==="function") return s.tickFmt(v);
  return fmtVal(s,v);
}

function fmtClock(d){
  let h=d.getHours(); const ap=h<12?"AM":"PM"; h=h%12||12;
  return h+":"+pad(d.getMinutes())+":"+pad(d.getSeconds())+" "+ap;
}
function fmtClockMin(d){
  let h=d.getHours(); const ap=h<12?"AM":"PM"; h=h%12||12;
  return h+":"+pad(d.getMinutes())+" "+ap;
}
function fmtDateTime(ts){
  const d=new Date(ts*1000);
  return (d.getMonth()+1)+"/"+d.getDate()+" "+fmtClockMin(d);
}

const FSZ=k=>(window.RoomFonts?window.RoomFonts.px(k):(k==="axis"?11:13));
class Chart{
  constructor(canvas, series){
    this.c=canvas; this.series=series;
    this.colors=series.map(s=>s.color||css(s.varName));   // t53u: literal colour for user pages
    this.ranges=series.map(()=>null); this.autoY=true;
    this.pts=[]; this.hoverTime=null; this.peer=null; this._raf=0; this.acSpans=[];
    this.bandVar="--ac-band"; this.threshY=null; this.onThresh=null; this._plotBox=null;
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
  _marginX(){
    if(this._mL!=null) return {mL:this._mL, mR:this._mR};
    const twoAx=this.series.length>1;
    const k=Math.max(1,FSZ("axis")/11), m=Math.round(42*k);
    return {mL:m, mR:twoAx?m:8};
  }
  _plotW(){ const {mL,mR}=this._marginX(); return Math.max(1,this.c.clientWidth-mL-mR); }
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
    if(!touch && e.button===0 && this.threshY!=null && this._nearThresh(e)){
      e.preventDefault();
      this._setSel(null); this.setHover(null);
      this._dragging=true; this.c.style.cursor="ns-resize";
      const v=this._clientYToVal(e.clientY);
      this._gest={type:"thresh", id:e.pointerId, lastV:v};
      if(v!=null){ this.threshY=v; this.draw(); if(this.onThresh) this.onThresh(v,false); }
      return;
    }
    const mode = touch || e.button===1 ? "pan" : e.button===0 ? "sel" : null;
    if(!mode) return;
    if(mode==="pan") e.preventDefault();
    const [xs0,xe0]=this._bounds();
    const tSel0=this._xToTime(e.clientX-this._rect().left,true);
    if(mode==="sel" && tSel0==null) return;
    this._gest={type:mode, id:e.pointerId, x0:e.clientX, xs0, xe0, span0:xe0-xs0,
                tSel0, active:false, lastF:xs0, lastT:xe0};
  }
  _plotYBox(){
    const b=this._plotBox, yr=this.yr && this.yr[0];
    if(!b || !yr || !(yr[1]>yr[0])) return null;
    return {mT:b.mT, ph:b.ph, y0:yr[0], y1:yr[1]};
  }
  _clientYToVal(clientY){
    const box=this._plotYBox(); if(!box) return null;
    const py=clientY-this._rect().top;
    const f=1-(py-box.mT)/box.ph;
    return box.y0 + f*(box.y1-box.y0);
  }
  _nearThresh(e){
    const box=this._plotYBox(); if(!box || this.threshY==null) return false;
    const py=e.clientY-this._rect().top;
    const y=box.mT+(1-(this.threshY-box.y0)/(box.y1-box.y0))*box.ph;
    return Math.abs(py-y)<=8 && py>=box.mT-10 && py<=box.mT+box.ph+10;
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
        if(this.threshY!=null && this._nearThresh(e)) this.c.style.cursor="ns-resize";
        else this.c.style.cursor="";
        this.setHover(this._xToTime(e.clientX-this._rect().left));
      }
      return;
    }
    if(g.type==="thresh"){
      e.preventDefault();
      const v=this._clientYToVal(e.clientY);
      if(v==null) return;
      const lo=this.series[0]&&this.series[0].yFloor!=null?this.series[0].yFloor:0;
      g.lastV=Math.max(lo, v);
      this.threshY=g.lastV; this.draw();
      if(this.onThresh) this.onThresh(g.lastV,false);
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
    if(g.type==="thresh"){
      if(e.pointerId!==g.id) return;
      this._dragging=false; this._gest=null;
      this.c.style.cursor="";
      if(this.onThresh && g.lastV!=null) this.onThresh(g.lastV,true);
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
  _setSel(s){ this.sel=s; if(this.peer) this.peer.sel=s;
    this.draw(); if(this.peer) this.peer.draw(); }
  recolor(){ this.colors=this.series.map(s=>s.color||css(s.varName)); }
  /* x0/x1: force the time axis to span this window (else it fits the data) */
  setData(p,x0,x1){ this.pts=p||[]; this.x0=x0; this.x1=x1; this.hoverTime=null; this.draw(); }
  /* ranges: [[min,max], ...] per series; auto → ignore and autoscale each */
  setY(ranges,auto){ this.ranges=ranges; this.autoY=auto; this.draw(); }
  /* spans: [[startSec,endSec], ...] — shaded as "on" bands (AC or lamp) */
  setAc(spans){ this.acSpans=spans||[]; this.draw(); }
  /* t45u: [{spans:[[a,b],...], color:"#rrggbb"}] — highlight rules, drawn under the traces */
  setBands(list){ this.flBands=list||[]; this.draw(); }
  /* horizontal threshold line in series-0 units; null hides it */
  setThresh(v){ this.threshY=(v==null||!isFinite(+v))?null:+v; this.draw(); }
  _bounds(){
    const xs=this.x0!=null?this.x0:(this.pts.length?this.pts[0][0]:0);
    const xe=this.x1!=null?this.x1:(this.pts.length?this.pts[this.pts.length-1][0]:1);
    return [xs,xe];
  }
  _xToTime(px,clamp){
    if(px==null || this.pts.length<2) return null;
    const [xs,xe]=this._bounds();
    const {mL,mR}=this._marginX(), pw=this.c.clientWidth-mL-mR;
    let f=(px-mL)/pw;
    if(clamp) f=Math.max(0,Math.min(1,f));
    else if(f<0 || f>1) return null;
    return xs+f*(xe-xs);
  }
  /* set the shared hover time and redraw self + linked peer (one rAF) */
  setHover(t){
    this.hoverTime=t; if(this.peer) this.peer.hoverTime=t;
    if(this._raf) return;
    this._raf=requestAnimationFrame(()=>{ this._raf=0;
      this.draw(); if(this.peer) this.peer.draw(); });
  }
  draw(){
    const c=this.c, dpr=window.devicePixelRatio||1;
    const W=c.clientWidth, H=c.clientHeight; if(!W||!H) return;
    c.width=W*dpr; c.height=H*dpr;
    const g=c.getContext("2d"); g.scale(dpr,dpr); g.clearRect(0,0,W,H);
    const fa=FSZ("axis");
    g.font="600 "+fa+"px system-ui,sans-serif";
    const grid=css("--chart-grid"), lab=css("--chart-label"), muted=css("--muted");
    if(this.pts.length<2){ this.yr=null; g.fillStyle=muted; g.textAlign="center";
      g.fillText("no data", W/2, H/2); return; }
    const [xs,xe]=this._bounds(), span=xe-xs;
    const steps=[1,5,15,30,60,300,900,1800,3600,10800,21600,43200,86400,172800,604800,1209600,2592000];
    const step=steps.find(s=>span/s<=6)||2592000;
    const dayKey=s=>{ const d=new Date(s*1000); return d.getFullYear()+"-"+d.getMonth()+"-"+d.getDate(); };
    const dateLine = step<86400 && dayKey(xs)!==dayKey(xe);
    const twoAx=this.series.length>1;
    const mT=6, mB=dateLine?Math.ceil(2*fa+6):Math.ceil(fa+7), ph=H-mT-mB;
    const yr=this.series.map((s,i)=>{
      const r=this.ranges[i];
      const have=r && isFinite(r[0]) && isFinite(r[1]) && r[1]>r[0];
      if(!this.autoY && have) return [r[0],r[1]];
      let lo=Infinity,hi=-Infinity;
      const x0=this.x0, x1=this.x1;
      for(const row of this.pts){
        if(x0!=null && row[0]<x0) continue;
        if(x1!=null && row[0]>x1) continue;
        const v=row[s.col]; if(v<lo)lo=v; if(v>hi)hi=v;
      }
      if(!isFinite(lo)){ lo=0; hi=1; }
      if(lo===hi){ lo-=1; hi+=1; }
      const p=(hi-lo)*0.12;
      let y0=lo-p, y1=hi+p;
      if(s.yFloor!=null && isFinite(s.yFloor)){
        y0=Math.max(s.yFloor, y0);
        if(y1<=y0) y1=y0+Math.max(1,p||1);
      }
      return [y0,y1];
    });
    this.yr=yr;
    const tickList=(s,range)=>{
      const lo=range[0], hi=range[1], span=(hi-lo)||1;
      const inRange=v=>v>=lo-span*1e-6 && v<=hi+span*1e-6;
      if(s.yTicks && s.yTicks.length){
        const special=s.yTicks.map(v => typeof v==="number" ? {v} : v).filter(tk=>inRange(tk.v));
        if(this.autoY) return special.length?special:[{v:lo,numeric:true},{v:hi,numeric:true}];
        const ticks=special.slice();
        const near=v=>ticks.some(tk=>Math.abs(tk.v-v)<span*0.04);
        if(!near(lo)) ticks.push({v:lo, numeric:true});
        if(!near(hi)) ticks.push({v:hi, numeric:true});
        ticks.sort((a,b)=>a.v-b.v);
        return ticks;
      }
      return [0,1,2,3,4].map(k => ({v: hi-(hi-lo)*(k/4)}));
    };
    const ticks0=tickList(this.series[0], yr[0]);
    const labelOf=(s,tk)=>{
      if(tk.label!=null) return tk.label;
      if(tk.numeric){
        const d=s.digits!=null?s.digits:1;
        return Number(tk.v).toFixed(d);
      }
      return fmtTick(s, tk.v);
    };
    let need=28;
    ticks0.forEach(tk=>{ need=Math.max(need, g.measureText(labelOf(this.series[0], tk)).width); });
    if(twoAx){
      tickList(this.series[1], yr[1]).forEach(tk=>{
        need=Math.max(need, g.measureText(labelOf(this.series[1], tk)).width);
      });
    }
    const m0=Math.round(42*Math.max(1,fa/11));
    const mL=Math.max(m0, Math.ceil(need+10));
    const mR=twoAx?Math.max(m0, Math.ceil(need+10)):8;
    this._mL=mL; this._mR=mR;
    const pw=Math.max(1,W-mL-mR);
    this._plotBox={mT, ph, mL, mR, pw};
    const X=t=>mL+(t-xs)/((xe-xs)||1)*pw;
    const Yof=i=>v=>mT+(1-(v-yr[i][0])/(yr[i][1]-yr[i][0]))*ph;
    /* On-interval shading — behind the grid and the traces */
    if(this.acSpans.length){
      g.save(); g.fillStyle=css(this.bandVar||"--ac-band")||"rgba(90,169,230,.16)";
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
    const paintTicks=(s, ticks, color, side)=>{
      const Y=Yof(side);
      ticks.forEach(tk=>{
        const y=Y(tk.v);
        if(y<mT-0.5 || y>mT+ph+0.5) return;
        g.strokeStyle=grid; g.beginPath(); g.moveTo(mL,y); g.lineTo(W-mR,y); g.stroke();
        g.fillStyle=color;
        g.textAlign=side===0?"right":"left";
        const lx=side===0?mL-5:W-mR+5;
        g.fillText(labelOf(s, tk), lx, y);
      });
    };
    paintTicks(this.series[0], ticks0, twoAx?this.colors[0]:lab, 0);
    if(twoAx) paintTicks(this.series[1], tickList(this.series[1], yr[1]), this.colors[1], 1);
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
      const Y=Yof(i);
      if(s.kind==="bar"){   // t61u: bar charts (user pages)
        const n=this.pts.length, bw=Math.max(1, (pw/Math.max(1,n))*0.8), y0=mT+ph;
        g.fillStyle=this.colors[i]; g.globalAlpha=0.85;
        for(const row of this.pts){ const v=row[s.col]; if(v==null||!isFinite(v)) continue; const x=X(row[0]), y=Y(v); g.fillRect(x-bw/2, Math.min(y,y0), bw, Math.abs(y0-y)); }
        g.globalAlpha=1; return;
      }
      if(s.kind==="area"){  // t61u: filled area under the line
        g.fillStyle=this.colors[i]; g.globalAlpha=0.18; g.beginPath(); let open=false, lx=0;
        for(const row of this.pts){ const v=row[s.col]; if(v==null||!isFinite(v)){ if(open){ g.lineTo(lx,mT+ph); g.closePath(); open=false; } continue; }
          const x=X(row[0]), y=Y(v); if(!open){ g.moveTo(x,mT+ph); open=true; } g.lineTo(x,y); lx=x; }
        if(open){ g.lineTo(lx,mT+ph); g.closePath(); } g.fill(); g.globalAlpha=1;
      }
      g.strokeStyle=this.colors[i]; g.lineWidth=1.7; g.beginPath(); let pen=false;
      for(let j=0;j<this.pts.length;j++){ const row=this.pts[j];
        if(pen && (row[0]-this.pts[j-1][0]) > Math.max(3600, med*2.5)) pen=false;
        const x=X(row[0]), y=Y(row[s.col]);
        if(pen) { g.lineTo(x,y); } else { g.moveTo(x,y); g.lineTo(x+0.5, y); pen=true; } }
      g.stroke();
    });
    g.restore();
    if(this.threshY!=null && yr[0] && yr[0][1]>yr[0][0]){
      const y=Yof(0)(this.threshY);
      if(y>=mT-0.5 && y<=mT+ph+0.5){
        g.save();
        g.strokeStyle=css("--lamp-line")||css("--accent")||"#c99712";
        g.lineWidth=1.2; g.setLineDash([5,4]);
        g.beginPath(); g.moveTo(mL,y); g.lineTo(W-mR,y); g.stroke();
        g.setLineDash([]);
        const s0=this.series[0];
        const unit=(s0&&s0.unit)?s0.unit:" ";
        const label=Math.round(this.threshY)+unit;
        g.font="600 "+Math.max(8,fa-1)+"px system-ui,sans-serif";
        g.fillStyle=css("--lamp-line")||css("--accent");
        g.textAlign="right"; g.textBaseline="bottom";
        g.fillText(label, W-mR-2, y-2);
        g.restore();
      }
    }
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
        const yc=clamp(Yof(i)(q[s.col]),mT,mT+ph);
        g.fillStyle=this.colors[i]; g.beginPath(); g.arc(x,yc,3,0,7); g.fill();
        const txt=fmtVal(s,q[s.col])+s.unit+tstr, tw=g.measureText(txt).width+10;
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


/* ---------------- i18n ---------------- */
const I18N = {
  en:{
    title:"Room IoT",
    navTemp:"Temp & Humidity", navIr:"AC Remote", navLight:"Light", navAir:"Air Quality",
    demoBadge:"Demo data",
    sensorNote:"AHT20",
    viewset:"View setting", plotset:"Plot setting",
    fromLbl:"From", toLbl:"To", apply:"Apply",
    autoY:"auto-scale Y", maxXlbl:"Max X pts", layoutLbl:"Layout",
    display:"Display", fontLbl:"Text size", desktopPreview:"Desktop preview (1920px)",
    sensorInfo:"Sensor", aboutRange:"Statistic",
    aboutBtn:"About", aboutTitle:"About the sensor",
    tempChip:"AHT20", luxChip:"BH1750", airChip:"ENS160",
    tempAbout:'The AHT20 is a digital temperature and humidity sensor on a 20–30 cm lead, away from the heat of the board. Humidity is measured with a capacitive polymer element (typical accuracy ±2% RH, 0–100% RH); temperature with an on-chip band-gap sensor (typical accuracy ±0.3 °C, −40 to +85 °C). Readings are sent over I²C with a CRC-8 check; resolution is about 0.01 °C and 0.024% RH. Feels-like temperature is the Australian Bureau of Meteorology Apparent Temperature for still indoor air (no wind): it reads a little higher when the air is humid, and a little lower when it is dry.',
    luxAbout:'The BH1750 is a digital ambient-light sensor. A photodiode with a spectral response close to the human eye (peak around 560 nm) reports illuminance in lux. The standard range is 1–65,535 lx, typically within about ±20%. A high-resolution reading takes about 120 ms.',
    airAbout:'The ENS160 is a metal-oxide (MOX) multi-element gas sensor. Four sensing elements respond to a range of volatile organic compounds. From those signals it estimates TVOC (0–65,000 ppb), an equivalent CO₂ value (eCO₂, 400–65,000 ppm) for ventilation-style scales, and an AQI-UBA score from 1 (excellent) to 5 (unhealthy). eCO₂ is inferred from VOCs and hydrogen — it is not a NDIR measurement of actual CO₂. After first use, readings settle over about an hour. After later power-ons, allow about three minutes to warm up. Typical immediate response (T63) is about 1 second. A short hint appears above the readings while the sensor is warming up or still in initial start-up, and it disappears once the validity flag returns to Normal.',
    minLbl:"Min", maxLbl:"Max", avgLbl:"Avg",
    stdLbl:"Std",
    stdTip:"Sample standard deviation (n−1) over the visible-window points.",
    statHint:"Checked items appear at the top-right of each chart.",
    luxNow:"Illuminance", luxLevel:"Level", luxPlot:"Illuminance (lx)",
    luxChip:"BH1750",
    luxInfo:"16-bit ambient light sensor. Nominal range 1–65535 lx. Resolution: H-Res 1 lx (120 ms typ.), H-Res Mode 2 0.5 lx, L-Res 4 lx (16 ms typ.). With MTreg adjustment the datasheet quotes down to 0.11 lx and up to 100000 lx. Accuracy typ. ±20%. Human-readable levels below are derived (not from the IC): dark <10, dim 10–100, indoor 100–500, bright 500–10,000, daylight ≥10,000 lx.",
    lvl_dark:"Dark", lvl_dim:"Dim", lvl_indoor:"Indoor", lvl_bright:"Bright", lvl_daylight:"Daylight",
    aqiNow:"AQI-UBA", tvocNow:"TVOC", eco2Now:"eCO₂",
    aqiPlot:"AQI-UBA", tvocPlot:"TVOC (ppb)", eco2Plot:"eCO₂ (ppm)",
    airChip:"ENS160",
    airInfo:"ScioSense ENS160 metal-oxide multi-gas sensor. Outputs: AQI-UBA 1–5 (Excellent, Good, Moderate, Poor, Unhealthy), TVOC 0–65,000 ppb, eCO₂ 400–65,000 ppm CO₂-equivalent. Validity flag (DEVICE_STATUS bits 2–3): 0 Normal, 1 Warm-up (first 3 min after power-on), 2 Initial start-up (first hour after first-ever power-on), 3 Invalid output. A short hint above the readings covers flags 1–3 and clears on Normal. Temperature and humidity compensation uses the temperature and humidity of the AHT21 on the same combo board (sensord writes them to TEMP_IN / RH_IN before every reading; the chip defaults to 25°C / 50% RH if none is written).",
    aqi1:"Excellent", aqi2:"Good", aqi3:"Moderate", aqi4:"Poor", aqi5:"Unhealthy",
    airHintWarmup:"Sensor warming up — readings may be inaccurate (~{t} left)",
    airHintWarmupNoT:"Sensor warming up — readings may be inaccurate",
    airHintStart:"Initial start-up — readings stabilising",
    airHintInvalid:"Sensor output invalid — readings may be wrong",
    simWarmup:"Simulate warm-up",
    remainSec:"{n}s", remainMin:"{n} min",
    irState:"AC power", irLast:"Last command", irWhen:"Last time",
    irOn:"Power on", irOff:"Power off",
    irChip:"IR emitter (simulation)",
    irBanner:"Simulation only — these buttons change a local demo state in this browser. Nothing is sent to the device, and no infrared is transmitted.",
    irPlot:"AC state (demo)",
    irLog:"Command history",
    irReset:"Reset simulation",
    irSrcDemo:"demo schedule", irSrcUser:"you (this browser)",
    irOnLbl:"On", irOffLbl:"Off",
    irNone:"—",
    luxYlbl:"Lux lx", tvocYlbl:"TVOC ppb", eco2Ylbl:"eCO₂ ppm", aqiYlbl:"AQI-UBA", irYlbl:"AC",
    lampState:"Lamp", lampOnLbl:"On", lampOffLbl:"Off",
    lampDetect:"detect lamp on",
    lampParams:"Lamp detect params",
    lampParamsHint:"Tune the lux threshold; Apply rescans the series.",
    lampThr:"Lamp on ≥",
    lampOffBelow:"off below",
    lampMinDur:"min duration", lampMinUnit:"min",
    lampHelpThr:"Default 100 lx sits above ordinary indoor daylight (room interior, not the windowsill). A sensor by a window can see 300–800 lx at noon — raise the threshold then. Lower it if you also want daylight counted as “on”.",
    lampHelpOff:"Lamp turns off below this value (default 80% of the on threshold). Lowering it adds hysteresis so values near the threshold do not chatter.",
    lampHelpMin:"Ignore runs shorter than this, and merge off-gaps shorter than this, so brief shadows or flicker do not count.",
    lampReset:"Defaults",
    lampHrs:"Lamp on"
  }
};

if(global.RoomShared) RoomShared.mergeI18n(I18N);
global.I18N=I18N;
/* the language comes from i18n.js (only "en" ships); I18N holds one table per language */
let lang = (global.RoomI18n?RoomI18n.lang():"en"); if(!I18N[lang]) lang="en";
function tr(k){ const d=I18N[lang]; return (d && d[k]!=null) ? d[k] : k; }
function applyLang(){
  const d=I18N[lang];
  document.querySelectorAll("[data-i18n]").forEach(el=>{
    const k=el.dataset.i18n; if(d[k]!=null) el.textContent=d[k];
  });
  const sel=$("#langSel"); if(sel) sel.value=lang;
  document.documentElement.lang = lang;
  document.title = d.title + (document.body.dataset.pageTitle ? " — "+tr(document.body.dataset.pageTitle) : "");
  const gear=$("#lampGear");
  if(gear && d.lampParams){ gear.title=d.lampParams; gear.setAttribute("aria-label", d.lampParams); }
  if(typeof global._refreshStatChecks==="function") global._refreshStatChecks();
  if(typeof global._onLang==="function") global._onLang();
  if(global.RoomShared) global.RoomShared.applyTimeMode();
}
function applyTheme(){
  const th = LS.get("theme","light");
  document.documentElement.dataset.theme = th;
  const btn=$("#themeBtn"); if(btn) btn.textContent = th==="dark" ? "☀️" : "🌙";
  if(typeof global._onTheme==="function") global._onTheme();
}
/* t48u: sizes are handled by fonts.js (CSS custom properties); charts redraw on "roomfonts". */
function applyFont(){ if(typeof global._onFont==="function") global._onFont(); }
addEventListener("roomfonts",()=>applyFont());
function setPanel(state){
  document.body.dataset.panel = state;
  if(!isMobile()) LS.set("panel", state);
  if(typeof global._onPanel==="function") global._onPanel();
}
function tickClock(){
  const el=$("#clock"); if(el) el.textContent=fmtClock(new Date());
}

function bootChrome(){
  applyTheme(); applyLang(); applyFont(); tickClock();
  setInterval(tickClock, 1000);
  const themeBtn=$("#themeBtn");
  if(themeBtn) themeBtn.onclick=()=>{
    LS.set("theme", (LS.get("theme","light")==="dark")?"light":"dark");
    applyTheme();
  };
  const langSel=$("#langSel");
  if(langSel) langSel.onchange=e=>{ LS.set("lang",e.target.value); lang=(global.RoomI18n?RoomI18n.lang():"en"); applyLang(); };
  const panelBtn=$("#panelBtn");
  if(panelBtn) panelBtn.onclick=()=> setPanel(document.body.dataset.panel==="open"?"closed":"open");
  const backdrop=$("#backdrop");
  if(backdrop) backdrop.onclick=()=> setPanel("closed");
  if(global.RoomShared) global.RoomShared.mountDesktopPreview();
  const previewOn = global.RoomShared && RoomShared.isDesktopPreview && RoomShared.isDesktopPreview();
  setPanel(previewOn ? "open" : (isMobile() ? "closed" : LS.get("panel","open")));
  try{ if(/[?&]panel=1(?:&|$)/.test(location.search)) setPanel("open"); }catch(_){}
  matchMedia("(max-width:760px)").addEventListener("change", e=>{
    const preview = global.RoomShared && RoomShared.isDesktopPreview && RoomShared.isDesktopPreview();
    setPanel(preview ? "open" : (e.matches ? "closed" : LS.get("panel","open")));
    applyDtStep();
  });
  applyDtStep();
  if(global.RoomShared) global.RoomShared.mountTimeDisplay();
}

function applyDtStep(){
  const s = isMobile() ? "10" : "1";
  const a=$("#fromM"), b=$("#toM");
  if(a) a.step=s; if(b) b.step=s;
}

/* ---------------- time range fields ---------------- */
function partsEpoch(w){
  const dv = $("#"+w+"Date").value;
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
  if(isMobile()){ d.setSeconds(0,0); d.setMinutes(Math.round(d.getMinutes()/10)*10); }
  $("#"+w+"Date").value = d.getFullYear()+"-"+pad(d.getMonth()+1)+"-"+pad(d.getDate());
  $("#"+w+"H").value = d.getHours();
  $("#"+w+"M").value = pad(d.getMinutes());
}

/* ---------------- deterministic demo series ---------------- */
function u01(seed){
  let x = (Math.imul((seed|0) ^ 0x9e3779b9, 0x21f0aaad));
  x = Math.imul(x ^ (x >>> 15), 0x735a2d97);
  return ((x ^ (x >>> 15)) >>> 0) / 4294967296;
}
function valueNoise(t, period, salt){
  const p = t/period;
  const i = Math.floor(p);
  const f = p - i;
  const s = f*f*(3-2*f);
  return u01(i*1103515245 + salt)* (1-s) + u01((i+1)*1103515245 + salt)*s;
}
function hourLocal(t){
  const d=new Date(t*1000);
  return d.getHours()+d.getMinutes()/60+d.getSeconds()/3600;
}

function luxLevelKey(lx){
  if(lx<10) return "dark";
  if(lx<100) return "dim";
  if(lx<500) return "indoor";
  if(lx<10000) return "bright";
  return "daylight";
}
function daySeed(t){
  const d=new Date(t*1000);
  return d.getFullYear()*10000+(d.getMonth()+1)*100+d.getDate();
}
/* Indoor BH1750, typical room interior (not on the windowsill).
   Daylight peaks ~50–90 lx so the default 100 lx lamp threshold stays above it.
   Evening lamp is a clear step to ~200–300 lx. */
function sampleDaylightLx(t){
  const h=hourLocal(t);
  const dawn=6.0, dusk=18.0;
  let day=0;
  if(h>=dawn && h<dusk){
    const x=(h-dawn)/(dusk-dawn);
    const elev=Math.sin(Math.PI*x);
    const peak=52 + 22*valueNoise(t, 3*86400, 40);   // daily peak ~52–74
    const cloud=0.58 + 0.42*valueNoise(t, 1500, 41); // 0.58–1.00
    day=4 + peak*Math.pow(elev,1.15)*cloud;
    day += Math.max(0, valueNoise(t, 2400, 42)-0.78)*40; // rare +0–9
  }else if(h>=dusk && h<19.0){
    const k=(19.0-h)/1.0;
    day=4*k*k;
  }else if(h>=5.3 && h<dawn){
    const k=(h-5.3)/0.7;
    day=4*k*k;
  }
  return day;
}
function sampleLampLx(t){
  const seed=daySeed(t);
  const h=hourLocal(t);
  let lx=0;
  const evStart=18.15 + 0.55*u01(seed*17+1); // ~18:09–18:42
  const evEnd=22.15 + 1.05*u01(seed*17+2);   // ~22:09–23:18
  if(h>=evStart && h<evEnd){
    lx=210 + 90*u01(seed*17+3);              // 210–300 lx plateau
    if(u01(seed*17+4)>0.48){
      const g0=evStart+1.0+1.6*u01(seed*17+5);
      const g1=g0+(12+22*u01(seed*17+6))/60; // 12–34 min off
      if(h>=g0 && h<g1) lx=0;
    }
  }
  // Night wake-up / bathroom, ~40% of nights, 7–20 min
  if(u01(seed*17+7)>0.60){
    const n0=1.5+2.6*u01(seed*17+8);
    const n1=n0+(7+13*u01(seed*17+9))/60;
    if(h>=n0 && h<n1) lx=140+50*u01(seed*17+10);
  }
  return lx;
}
function sampleLux(t){
  let lx=sampleDaylightLx(t)+sampleLampLx(t);
  // occasional 1-sample shadow / flicker (person walking past)
  if(u01(Math.floor(t/60)*31+19)>0.993) lx*=0.30+0.25*u01(Math.floor(t/60)+21);
  const jitter=(valueNoise(t, 90, 18)-0.5)*Math.max(1.2, lx*0.03);
  return clamp(Math.round(lx+jitter), 0, 65535);
}
/* Simple threshold detector with hysteresis and a minimum duration.
   On at lux >= onThr, off at lux < offThr, drop runs shorter than minS. */
function detectLampRuns(pts, col, onThr, offThr, minS){
  col=col==null?1:col;
  onThr=+onThr; offThr=+offThr; minS=+minS||0;
  if(!(onThr>0) || pts.length<2) return [];
  if(!(offThr<onThr)) offThr=onThr*0.8;
  const runs=[];
  let on=false, start=null, lastT=pts[0][0];
  const close=(end)=>{
    if(start!=null && end-start>=minS) runs.push([start, end]);
    start=null;
  };
  for(const row of pts){
    const t=row[0], v=row[col];
    lastT=t;
    if(!on){
      if(v>=onThr){ on=true; start=t; }
    }else if(v<offThr){
      close(t); on=false;
    }
  }
  if(on) close(lastT);
  // Bridge off-dips shorter than minS (1-sample shadows should not split a run).
  if(runs.length>1 && minS>0){
    const merged=[runs[0].slice()];
    for(let i=1;i<runs.length;i++){
      if(runs[i][0]-merged[merged.length-1][1] < minS)
        merged[merged.length-1][1]=runs[i][1];
      else merged.push(runs[i].slice());
    }
    return merged;
  }
  return runs;
}
function lampStatsForWindow(intervals, f, t){
  const clipped=[];
  for(const sp of (intervals||[])){
    const s2=Math.max(sp[0], f), e2=Math.min(sp[1], t);
    if(e2>s2) clipped.push([s2,e2]);
  }
  const on_s=clipped.reduce((a,sp)=>a+(sp[1]-sp[0]),0);
  const win=t-f;
  return {intervals:clipped, on_s, ratio: win? on_s/win : 0};
}

function aqiFromTvoc(tvoc){
  // Approximate demo mapping so AQI stays consistent with TVOC.
  // Official UBA Table 6 breakpoints were not fully extractable from the PDF as text.
  if(tvoc<70) return 1;
  if(tvoc<200) return 2;
  if(tvoc<600) return 3;
  if(tvoc<1500) return 4;
  return 5;
}
function sampleAir(t){
  const h=hourLocal(t);
  const dow=new Date(t*1000).getDay(); // 0 Sun
  const weekend = (dow===0||dow===6);
  let activity = 0.15 + 0.1*valueNoise(t, 7200, 21);
  if(h>=7.5 && h<=8.5) activity += (weekend?0.4:0.9);
  if(h>=11.5 && h<=13.5) activity += (weekend?0.5:0.7);
  if(h>=18 && h<=21.5) activity += 0.6 + 0.8*valueNoise(t, 1800, 22); // evening / cooking
  if(h>=21.5 && h<=23) activity += 0.25;
  if(h>=1 && h<=6) activity *= 0.4;
  const tvoc = clamp(Math.round(50 + activity*900 + (valueNoise(t, 600, 23)-0.5)*80), 0, 65000);
  const eco2 = clamp(Math.round(420 + activity*900 + (valueNoise(t, 600, 24)-0.5)*60), 400, 65000);
  const aqi = aqiFromTvoc(tvoc);
  // History starts 8 days ago: mark the first hour of the series as initial start-up,
  // and the first 3 minutes as warm-up, then Normal. Current time is always Normal.
  return {tvoc, eco2, aqi};
}
function sampleValidity(t, t0){
  const age=t-t0;
  if(age<180) return 1; // warm-up first 3 min of the series
  if(age<3600) return 2;      // initial start-up first hour (demo of the flag)
  return 0;
}


function buildSeries(days, step, rowFn){
  const now = Math.floor(Date.now()/1000);
  const t1 = now - (now % step);
  const t0 = t1 - days*86400;
  const pts=[];
  for(let t=t0;t<=t1;t+=step) pts.push(rowFn(t, t0, t1));
  return {pts, t0, t1, step};
}

function decimate(pts, max){
  if(!pts || pts.length<=max) return pts||[];
  const out=[], n=pts.length, step=(n-1)/Math.max(1,max-1);
  for(let i=0;i<max;i++) out.push(pts[Math.min(n-1, Math.round(i*step))]);
  if(out[out.length-1]!==pts[n-1]) out[out.length-1]=pts[n-1];
  return out;
}
function slicePts(pts, a, b){
  if(!pts.length) return [];
  // binary search
  let lo=0, hi=pts.length-1;
  while(lo<hi && pts[lo][0]<a) lo++;
  while(hi>lo && pts[hi][0]>b) hi--;
  // include one point of context
  lo=Math.max(0,lo-1); hi=Math.min(pts.length-1,hi+1);
  return pts.slice(lo, hi+1);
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
function throttleRaf(fn){
  let id=0, latest=null;
  return function(){
    latest=arguments;
    if(id) return;
    id=requestAnimationFrame(()=>{ id=0; fn.apply(null, latest); });
  };
}
const STAT_FIELDS=[
  {k:"min", labelKey:"minLbl", on:true},
  {k:"max", labelKey:"maxLbl", on:true},
  {k:"avg", labelKey:"avgLbl", on:true},
  {k:"std", labelKey:"stdLbl", on:false, tipKey:"stdTip"}
];
function defaultStatSel(){
  const o={}; STAT_FIELDS.forEach(f=>o[f.k]=!!f.on); return o;
}
function loadStatSel(key){
  const d=defaultStatSel();
  const raw=LS.getJSON(key, null);
  if(raw && typeof raw==="object"){
    STAT_FIELDS.forEach(f=>{ if(typeof raw[f.k]==="boolean") d[f.k]=raw[f.k]; });
  }
  return d;
}
function fmtNum(v, digits){
  if(v==null || !isFinite(v)) return "—";
  const d=digits==null?1:digits;
  return d<=0 ? String(Math.round(v)) : Number(v).toFixed(d);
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
function joinCap(statsTxt, detectTxt){
  return [statsTxt, detectTxt].filter(Boolean).join(" · ");
}
function escCap(s){ return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;"); }
function fmtDetectTally(icon, hoursTxt, pct, n){
  if(!icon) return null;
  let text=hoursTxt+"h - "+pct+"%";
  if(n>1) text+=" - "+n+"x";
  return {icon, text};
}
function setCap(id, txt){
  const el=typeof id==="string"?$(id):id;
  if(el) el.textContent=txt||"";
}
function setAccap(id, statsTxt, tally){
  const el=typeof id==="string"?$(id):id;
  if(!el) return;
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
function mountStatChecks(opts){
  const el=$(opts.boxId||"#statChecks");
  const key=opts.storageKey||"statSel";
  let sel=loadStatSel(key);
  function paint(){
    if(!el) return;
    el.innerHTML=STAT_FIELDS.map(f=>{
      const tip=f.tipKey?` title="${tr(f.tipKey).replace(/"/g,"&quot;")}"`:"";
      return `<label${tip}><input type="checkbox" data-stat="${f.k}"${sel[f.k]?" checked":""}> <span data-i18n="${f.labelKey}">${tr(f.labelKey)}</span></label>`;
    }).join("");
    el.querySelectorAll("input[data-stat]").forEach(inp=>{
      inp.onchange=()=>{
        sel[inp.dataset.stat]=inp.checked;
        LS.setJSON(key, sel);
        if(opts.onChange) opts.onChange(sel);
      };
    });
  }
  paint();
  global._refreshStatChecks=()=>{
    paint();
  };
  return { get:()=>sel, paint };
}

/* ---------------- history / pan / zoom controller ---------------- */
function mountHistory(opts){
  const charts = opts.charts; // Chart instances, already constructed
  const allPts = opts.points;
  const getMaxX = opts.getMaxX || (()=>2000);
  const onView = opts.onView || (()=>{});
  const fireView = throttleRaf((f,t)=>onView(f,t, visiblePts(f,t)));
  const nowS0=Math.round(Date.now()/1000);   // t79u: a real page may start with no stored point yet
  let dataFirstTs = allPts.length?allPts[0][0]:nowS0-3600, dataLastTs = allPts.length?allPts[allPts.length-1][0]:nowS0;
  let rangeSource = "q21600";
  let bufFrom=null, bufTo=null;

  function dataHi(){ const now=Math.round(Date.now()/1000); return Math.max(dataLastTs, now); }
  function dataLo(){ return dataFirstTs; }
  function clampViewWindow(f,t){
    let d=t-f; if(!(d>0)) return [f,t];
    const hi=dataHi(), lo=dataLo();
    const minD=60, maxD=Math.max(minD,(hi-lo)||90*86400);
    if(d<minD){ const m=(f+t)/2; f=m-minD/2; t=m+minD/2; d=minD; }
    if(d>maxD){ const m=(f+t)/2; f=m-maxD/2; t=m+maxD/2; d=maxD; }
    if(t>hi){ t=hi; f=t-d; }
    if(f<lo){ f=lo; t=f+d; }
    if(t>hi) t=hi;
    return [f,t];
  }
  function applyCamera(f,t){
    charts.forEach(c=>{ c.x0=f; c.x1=t; c.draw(); });
  }
  function visiblePts(f,t){
    return slicePts(allPts, f, t);
  }
  function drawRange(f,t,source,label,opt){
    if(f==null||t==null||t<=f){ const h=$("#histInfo"); if(h) h.textContent="pick a valid From/To"; return; }
    if(source!=="all") [f,t]=clampViewWindow(f,t);
    const quiet=opt&&opt.quiet;
    const d=t-f, lo=dataLo(), hi=dataHi();
    let bf=f, bt=t;
    if(source!=="all"){
      bf=f-d; bt=t+d;
      if(lo!=null && bf<lo) bf=lo;
      if(hi!=null && bt>hi) bt=hi;
    }
    bufFrom=bf; bufTo=bt;
    const raw=slicePts(allPts, bf, bt);
    const pts=decimate(raw, getMaxX());
    charts.forEach(c=>c.setData(pts, f, t));
    rangeSource=source; setRangeActive();
    const info=$("#histInfo");
    if(info && !quiet){
      info.textContent=(label?label+" · ":"")+pts.length+" pts";
    }
    fireView(f,t);
  }
  function setViewWindow(f,t,commit){
    const d=t-f; if(!(d>=30)) return;
    [f,t]=clampViewWindow(f,t);
    setParts("from",f); setParts("to",t);
    if(!commit){ applyCamera(f,t); fireView(f,t); return; }
    drawRange(f,t,"custom",null,{quiet:true});
  }
  function selectRange(t0,t1){
    if(!(t1-t0>=30)) return;
    setParts("from",t0); setParts("to",t1);
    drawRange(t0,t1,"custom");
  }
  function setRangeActive(){
    const r=rangeSource;
    const box=$("#rangeBox"); if(box) box.classList.toggle("active", r==="custom");
    document.querySelectorAll("#quick button[data-sec]").forEach(b=>
      b.classList.toggle("on", r==="q"+b.dataset.sec));
    const all=$("#allBtn"); if(all) all.classList.toggle("on", r==="all");
  }
  function plotCustom(){ drawRange(fromEpoch(), toEpoch(), "custom"); }
  function plotAll(){
    const f=dataLo(), tt=dataLastTs;
    setParts("from",f); setParts("to",tt);
    drawRange(f,tt,"all","ALL");
  }

  charts.forEach(c=>{
    c.onSelect=selectRange;
    c.onPan=setViewWindow;
    c.onZoom=setViewWindow;
  });
  if(charts.length>=2){
    const group=charts.slice();
    group.forEach(c=>{
      c.setHover=function(t){
        group.forEach(x=>{ x.hoverTime=t; });
        if(this._raf) return;
        this._raf=requestAnimationFrame(()=>{ this._raf=0; group.forEach(x=>x.draw()); });
      };
      c._setSel=function(s){
        group.forEach(x=>{ x.sel=s; });
        group.forEach(x=>x.draw());
      };
    });
  }

  const QUICK=[["1hr",3600],["6hr",21600],["1d",86400],["7d",604800],["1mon",2592000]];
  const qel=$("#quick");
  if(qel){
    qel.innerHTML="";
    for(const [lab,val] of QUICK){
      const b=document.createElement("button"); b.type="button"; b.className="sm"; b.textContent=lab;
      b.dataset.sec=val;
      b.onclick=()=>{
        const now=Math.round(Date.now()/1000);
        const f=Math.round(now-val), tnow=Math.round(now);
        setParts("from",f); setParts("to",tnow);
        drawRange(f,tnow,"q"+val,lab);
      };
      qel.appendChild(b);
    }
    const allBtn=document.createElement("button");
    allBtn.type="button"; allBtn.className="sm"; allBtn.id="allBtn"; allBtn.textContent="ALL";
    allBtn.onclick=()=>plotAll();
    qel.appendChild(allBtn);
  }
  const apply=$("#rangeApply"); if(apply) apply.onclick=plotCustom;
  const DTF=["#fromDate","#fromH","#fromM","#toDate","#toH","#toM"];
  DTF.forEach(s=>{ const el=$(s); if(!el) return;
    el.oninput=()=>{ rangeSource="custom"; setRangeActive(); };
    el.addEventListener("change",()=>{ if(isMobile()) plotCustom(); });
  });
  for(const [id,mx] of [["#fromH",23],["#toH",23],["#fromM",59],["#toM",59]]){
    const el=$(id); if(!el) continue;
    el.addEventListener("change",()=>{ if(el.value!=="") el.value=clamp(parseInt(el.value,10)||0,0,mx); });
  }
  for(const s of ["#fromDate","#toDate"]){
    const el=$(s); if(!el) continue;
    el.addEventListener("click",()=>{ try{ el.showPicker(); }catch(e){} });
  }

  // default 6hr
  const now=Math.round(Date.now()/1000);
  setParts("from", now-21600); setParts("to", now);
  drawRange(now-21600, now, "q21600", "6hr");

  return {
    drawRange, setViewWindow, selectRange, plotAll, plotCustom,
    refresh(){
      dataLastTs = allPts[allPts.length-1][0];
      const f=fromEpoch(), tt=toEpoch();
      if(f!=null && tt!=null) drawRange(f,tt,rangeSource,null,{quiet:true});
    },
    redraw(){ charts.forEach(c=>c.draw()); },
    recolor(){ charts.forEach(c=>{ c.recolor(); c.draw(); }); },
    dataLo, dataHi,
    points: allPts,
    charts
  };
}

function appendLive(allPts, step, rowFn, realOnly){
  const now=Math.floor(Date.now()/1000);
  const t1=now-(now%step);
  const last=allPts.length?allPts[allPts.length-1][0]:(realOnly?t1-8*86400:t1-step);
  const t0 = allPts.length? allPts[0][0] : t1-8*86400;
  for(let t=last+step;t<=t1;t+=step){ const r=rowFn(t,t0,t1); if(realOnly && r[1]==null) continue; allPts.push(r); }
}

/* ---------------- page boots ---------------- */
function fmtYNum(v, digits){
  if(!isFinite(v)) return "–";
  const d=digits==null?1:digits;
  if(d===0) return String(Math.round(v));
  return Number(v).toFixed(d);
}
/* Y-axis controls, same behaviour as the Temp/Moist page:
   one auto-scale checkbox (disables the min/max fields), per-series min/max
   applied immediately, values remembered in localStorage. autoY is also
   remembered per page because these sensors have no single standard window. */
function mountYControls(opts){
  const box=$("#autoY");
  const series=opts.series||[];
  const autoKey=opts.autoKey;
  const defAuto=opts.defaultAuto!==false;
  let auto=LS.get(autoKey, defAuto?"1":"0")==="1";
  if(box) box.checked=auto;
  series.forEach(s=>{
    const minEl=$(s.minId), maxEl=$(s.maxId);
    if(minEl) minEl.value=LS.get(s.minId.replace(/^#/,""), String(s.defMin));
    if(maxEl) maxEl.value=LS.get(s.maxId.replace(/^#/,""), String(s.defMax));
  });
  function readRange(s){
    const lo=+$(s.minId).value, hi=+$(s.maxId).value;
    return (isFinite(lo) && isFinite(hi) && hi>lo) ? [lo,hi] : [s.defMin,s.defMax];
  }
  function apply(){
    auto=box?!!box.checked:auto;
    if(autoKey) LS.set(autoKey, auto?"1":"0");
    series.forEach(s=>{
      const minEl=$(s.minId), maxEl=$(s.maxId);
      if(minEl) minEl.disabled=auto;
      if(maxEl) maxEl.disabled=auto;
    });
    const byChart=new Map();
    series.forEach(s=>{
      if(!byChart.has(s.chart)) byChart.set(s.chart, []);
      byChart.get(s.chart)[s.axisIndex||0]=readRange(s);
    });
    byChart.forEach((ranges, chart)=>{ chart.setY(ranges, auto); });
    if(opts.mixChart){
      const a=series.find(s=>s.role==="tvoc"), b=series.find(s=>s.role==="eco2");
      if(a&&b) opts.mixChart.setY([readRange(a), readRange(b)], auto);
    }
  }
  function updateYReadout(){ /* Y min/max boxes are enough; no live range text */ }
  if(box) box.oninput=box.onchange=apply;
  series.forEach(s=>{
    [s.minId,s.maxId].forEach(id=>{
      const el=$(id); if(!el) return;
      el.oninput=el.onchange=()=>{ LS.set(id.replace(/^#/,""), el.value); apply(); };
    });
  });
  apply();
  return { apply, updateYReadout, isAuto:()=>auto };
}

/* t47u: register the Data & sensor host for the simulated pages (no storage, so Delete stays disabled). */
function registerSimHost(page, pts, cols, shownFn){
  const inR=(f,t)=>pts.filter(r=>r[0]>=f && r[0]<=t);
  window.RoomDataHost={
    page, sim:!isRealPage(),
    shown:()=>{ const r=shownFn(); return (r && isFinite(r[0]) && isFinite(r[1])) ? r : [fromEpoch(), toEpoch()]; },
    all:()=>pts.length?[pts[0][0], pts[pts.length-1][0]]:null,
    count:(f,t)=>Promise.resolve({n: f==null ? pts.length : inR(f,t).length}),
    exportRange:(f,t,fmt)=>{
      const RD=window.RoomData; if(!RD) return;
      const rows=inR(f,t);
      RD.download(page+"_"+RD.stamp(f,t)+"."+fmt, RD.buildTable(rows, cols, fmt), fmt==="csv"?"text/csv":"text/plain");
    },
    afterDelete:()=>{},
    info:()=>null
  };
  if(window.RoomData) window.RoomData.refresh();
}
/* t59u: simulated values come from the sensor definition (sensors/<id>.json, its read
   script runs on the 8081 server). DEF_SRC is filled by preparePage() before boot. If the
   server could not be reached and the script is the unchanged built-in one, the identical
   browser copy (sampleLux / sampleAir) is used; otherwise the last value is held. */
const DEF_SRC={id:null, via:"mirror", last:{}};
function isRealPage(){ const S=global.RoomSensors; return !!(S && DEF_SRC.id && S.isRealDef && S.isRealDef(DEF_SRC.id)); }
function pageStep(page){ const S=global.RoomSensors; return isRealPage()?S.stepOf(DEF_SRC.id):(global.RoomNav?RoomNav.simStep(page):60); }
/* t79u: a real definition shows only what sensord stored: no browser copy, no held value */
function dropEmpty(pts){ for(let i=pts.length-1;i>=0;i--) if(pts[i][1]==null) pts.splice(i,1); }
function defVal(key, t, mirror){
  const S=global.RoomSensors, id=DEF_SRC.id;
  if(isRealPage()){ const v=S.value(id, key, t); return v==null?null:v; }
  if(S && id){ const v=S.value(id, key, t); if(v!==undefined && v!==null){ DEF_SRC.last[key]=v; return v; }
    if(!S.mirrorOk(id)) return DEF_SRC.last[key]!=null?DEF_SRC.last[key]:0; }
  return mirror();
}
function markDefSource(){
  const S=global.RoomSensors, id=DEF_SRC.id; if(!id) return;
  const b=document.querySelector(".nowbar");
  const t=isRealPage()?"Measured: "+id+" C plugin in sensord → stored history (data/sensord/history.db)"
    :DEF_SRC.via==="definition"
    ?"Simulated: produced by the script in sensors/"+id+".json"
    :DEF_SRC.via==="mirror"?"Simulated: server unavailable, using the identical built-in browser copy"
    :"Simulated: server unavailable (script changed, no browser copy)";
  if(b){ b.title=t; b.dataset.defSrc=DEF_SRC.via; }
  document.body.dataset.defSrc=DEF_SRC.via; document.body.dataset.defId=id;
}
function bootLight(){
  const STEP=pageStep("light"), DAYS=8;   // t79u: real = the sensor's sampling interval
  const REAL=isRealPage();
  const row = (t)=>[t, defVal("lux", t, ()=>sampleLux(t))];
  const {pts, t0, step} = buildSeries(DAYS, STEP, row);
  if(REAL) dropEmpty(pts);

  const cLux=new Chart($("#cLux"), [{varName:"--lux", unit:" lx", col:1, digits:0, yFloor:0}]);
  registerSimHost("light", pts, [{name:"lux", col:1}], ()=>[cLux.x0, cLux.x1]);
  cLux.bandVar="--lamp-band";
  let yCtl=null;
  let statCtl=null;
  let lampEnabled = LS.get("lightLampOn","1")==="1";
  let lampRuns=[];
  let viewFrom=null, viewTo=null;

  const LAMP_DEFAULTS={T:100, off:80, minS:180};
  let lampApplied={T:LAMP_DEFAULTS.T, off:LAMP_DEFAULTS.off, minS:LAMP_DEFAULTS.minS};
  function sanitizeLamp(T, off, minMin){
    T=clamp(parseFloat(T)||LAMP_DEFAULTS.T, 1, 20000);
    off=parseFloat(off);
    if(!isFinite(off)) off=T*0.8;
    off=clamp(off, 0, T-0.5);
    minMin=clamp(parseFloat(minMin), 0, 60);
    if(!isFinite(minMin)) minMin=LAMP_DEFAULTS.minS/60;
    return {T, off, minS:Math.round(minMin*60)};
  }
  function readLampFields(){
    return sanitizeLamp(
      ($("#lampThr")||{}).value,
      ($("#lampOff")||{}).value,
      ($("#lampMin")||{}).value
    );
  }
  function fillLampFields(p){
    const tEl=$("#lampThr"), oEl=$("#lampOff"), mEl=$("#lampMin"), cEl=$("#lampChk");
    if(tEl) tEl.value=String(Math.round(p.T));
    if(oEl) oEl.value=String(Math.round(p.off));
    if(mEl) mEl.value=String(Math.round(p.minS/60));
    if(cEl) cEl.checked=lampEnabled;
  }
  function loadLampFromStorage(){
    const T=clamp(parseFloat(LS.get("lightLampThr","100"))||100, 1, 20000);
    const offDef=String(Math.round(T*0.8));
    const off=clamp(parseFloat(LS.get("lightLampOff",offDef))||+offDef, 0, T-0.5);
    const minMin=clamp(parseFloat(LS.get("lightLampMin","3"))||3, 0, 60);
    lampApplied=sanitizeLamp(T, off, minMin);
    fillLampFields(lampApplied);
  }
  function persistLampParams(){
    LS.set("lightLampThr", String(Math.round(lampApplied.T)));
    LS.set("lightLampOff", String(Math.round(lampApplied.off)));
    LS.set("lightLampMin", String(Math.round(lampApplied.minS/60)));
    LS.set("lightLampOn", lampEnabled?"1":"0");
  }
  function recomputeLamp(render){
    if(!lampEnabled){
      lampRuns=[];
      cLux.setAc([]); cLux.setThresh(null);
    }else{
      const {T,off,minS}=lampApplied;
      lampRuns=detectLampRuns(pts, 1, T, off, minS);
      cLux.setThresh(T);
      cLux.setAc(lampRuns);
    }
    if(render!==false && viewFrom!=null) renderLampView(viewFrom, viewTo);
  }
  function flash(sel){
    const b=$(sel); if(!b) return;
    if(!b._t) b.dataset.o=b.textContent;
    b.textContent="✓"; b.classList.add("okflash");
    clearTimeout(b._t); b._t=setTimeout(()=>{
      b.textContent=b.dataset.o; b.classList.remove("okflash"); b._t=null;
    },1400);
  }
  function setLampModal(open){
    const modal=$("#lampModal"); if(!modal) return;
    modal.classList.toggle("open", !!open);
    if(open){ const t=$("#lampThr"); if(t) t.focus(); }
  }
  function lampDetectTally(f,t){
    if(!lampEnabled) return null;
    const st=lampStatsForWindow(lampRuns, f, t) || {intervals:[], on_s:0, ratio:0};
    const h=(st.on_s/3600).toFixed(1), pct=Math.round(st.ratio*100), n=(st.intervals||[]).length;
    return fmtDetectTally("💡", h, pct, n);
  }
  function renderLampView(f,t){
    viewFrom=f; viewTo=t;
    const lux=statsOf(pts,1,f,t);
    const statsTxt=statCtl?fmtChartStats(lux, statCtl.get(), 0):"";
    setAccap("#lampCap", statsTxt, lampDetectTally(f,t));
    const last=pts[pts.length-1];
    const lampEl=$("#lampVal");
    if(lampEl){
      if(!lampEnabled) lampEl.textContent="–";
      else{
        const onNow=last && lampRuns.some(sp=> last[0]>=sp[0] && last[0]<=sp[1]);
        lampEl.textContent=onNow?tr("lampOnLbl"):tr("lampOffLbl");
      }
    }
  }

  loadLampFromStorage();
  statCtl=mountStatChecks({
    storageKey:"statSel_light",
    onChange:()=>{ if(viewFrom!=null) renderLampView(viewFrom, viewTo); }
  });
  const RF=global.RoomFilters?global.RoomFilters.mount({
    page:"light",
    vars:[{key:"lux", col:1, unit:"lx", names:{en:"Illuminance"}, ex:"lux > 300"}],
    charts:[{key:"lux", names:{en:"Lux"}, chart:cLux, capEl:"#lampCap", vars:["lux"]}],
    exA:"lux > 300 and lux < 1000",
    exB:"if lux < 10:\n    return true\nreturn false",
    exC:"if (lux > 500) { return true } else { return false }",
    examples:["50 < lux < 300","log10(lux + 1) > 2"]
  }):null;
  const hist=mountHistory({
    charts:[cLux],
    points:pts,
    getMaxX:()=>clamp(parseInt(($("#maxXpts")||{value:2000}).value,10)||2000,50,6000),
    onView(f,t,view){
      if(RF){ RF.setData(pts); RF.setWindow(f,t); }
      renderLampView(f,t);
    }
  });
  yCtl=mountYControls({
    autoKey:"lightAutoY", defaultAuto:true,
    series:[{chart:cLux, minId:"#lightYmin", maxId:"#lightYmax", defMin:0, defMax:2000,
             labelKey:"luxYlbl", unit:"lx", digits:0}]
  });
  recomputeLamp(true);
  cLux.onThresh=(v,commit)=>{
    const frac=lampApplied.T>0? lampApplied.off/lampApplied.T : 0.8;
    const T=Math.round(clamp(v,1,20000));
    let off=Math.round(T*frac);
    if(!(off<T)) off=Math.max(0, T-1);
    const next=sanitizeLamp(T, off, lampApplied.minS/60);
    fillLampFields(next);
    if(commit){ lampApplied=next; persistLampParams(); recomputeLamp(true); }
    else { cLux.threshY=next.T; /* line already follows; don't rescan until release */ }
  };
  const chk=$("#lampChk");
  if(chk) chk.onchange=()=>{ lampEnabled=!!chk.checked; persistLampParams(); recomputeLamp(true); };
  const gear=$("#lampGear");
  if(gear) gear.onclick=e=>{ e.preventDefault(); e.stopPropagation(); setLampModal(true); };
  const closeBtn=$("#lampModalClose"), scrim=$("#lampScrim");
  if(closeBtn) closeBtn.onclick=()=>setLampModal(false);
  if(scrim) scrim.onclick=()=>setLampModal(false);
  document.addEventListener("keydown",e=>{
    const modal=$("#lampModal");
    if(e.key==="Escape" && modal && modal.classList.contains("open")) setLampModal(false);
  });
  const applyBtn=$("#lampApply");
  if(applyBtn) applyBtn.onclick=()=>{
    lampApplied=readLampFields();
    fillLampFields(lampApplied);
    persistLampParams();
    recomputeLamp(true);
    flash("#lampApply");
  };
  const resetBtn=$("#lampReset");
  if(resetBtn) resetBtn.onclick=()=>fillLampFields(LAMP_DEFAULTS);

  function renderNow(){
    const before=pts.length;
    appendLive(pts, step, row, REAL);
    const last=pts[pts.length-1];
    if(!last){ $("#luxVal").textContent="–"; const l0=$("#luxLvl"); if(l0) l0.textContent=""; return; }
    const lx=last[1];
    $("#luxVal").textContent=lx.toFixed(0);
    const key=luxLevelKey(lx);
    const lvl=$("#luxLvl");
    if(lvl) lvl.textContent=tr("lvl_"+key);
    if(global.RoomShared) global.RoomShared.setSampleTs(last[0]);
    if(pts.length!==before) recomputeLamp(false);
    if(viewFrom!=null) renderLampView(viewFrom, viewTo);
  }
  renderNow();
  setInterval(()=>{ renderNow(); hist.refresh(); }, 15000);
  const maxX=$("#maxXpts"); if(maxX) maxX.onchange=()=>hist.refresh();
  global._onTheme=()=>hist.recolor();
  global._onFont=()=>hist.redraw();
  global._onPanel=()=>requestAnimationFrame(()=>hist.redraw());
  global._onLang=()=>{ renderNow(); hist.refresh(); };
}

function bootAir(){
  const STEP=pageStep("air"), DAYS=8;     // t79u: real = the sensor's sampling interval
  const REAL=isRealPage();
  let mir=null, mirT=null;
  const m=(t,k)=>{ if(mirT!==t){ mir=sampleAir(t); mirT=t; } return mir[k]; };
  const row=(t,t0)=>{
    return [t, defVal("tvoc", t, ()=>m(t,"tvoc")), defVal("eco2", t, ()=>m(t,"eco2")), defVal("aqi", t, ()=>m(t,"aqi")),
      REAL?defVal("validity", t, ()=>0):sampleValidity(t,t0)];
  };
  const {pts, t0, step}=buildSeries(DAYS, STEP, row);
  if(REAL) dropEmpty(pts);

  const cTvoc=new Chart($("#cTVOC"), [{varName:"--tvoc", unit:" ppb", col:1, digits:0}]);
  const cEco2=new Chart($("#cECO2"), [{varName:"--eco2", unit:" ppm", col:2, digits:0}]);
  const cAqi=new Chart($("#cAQI"),  [{varName:"--aqi",  unit:"",     col:3, digits:0,
    yTicks:[1,2,3,4,5],
    tickFmt:v=>String(Math.round(v)),
    fmt:v=>{ const n=clamp(Math.round(v),1,5); return n+" "+tr("aqi"+n); }}]);
  const cMix=new Chart($("#cMix"), [
    {varName:"--tvoc", unit:" ppb", col:1, digits:0},
    {varName:"--eco2", unit:" ppm", col:2, digits:0}
  ]);
  const charts=[cTvoc,cEco2,cAqi,cMix];
  registerSimHost("air", pts, [{name:"tvoc_ppb",col:1},{name:"eco2_ppm",col:2},{name:"aqi_uba",col:3}], ()=>[cEco2.x0, cEco2.x1]);
  // peers: tvoc <-> eco2 for hover; mix independent enough — link all first three
  cTvoc.peer=cEco2; cEco2.peer=cAqi; cAqi.peer=cTvoc;
  let yCtl=null;
  let lastView=null;
  let statCtl=null;
  function paintAirCaps(){
    if(!lastView) return;
    const {f,t,view}=lastView;
    const sel=statCtl?statCtl.get():defaultStatSel();
    const s1=statsOf(view,1,f,t), s2=statsOf(view,2,f,t), s3=statsOf(view,3,f,t);
    setCap("#tvocCap", fmtChartStats(s1, sel, 0));
    setCap("#eco2Cap", fmtChartStats(s2, sel, 0));
    setCap("#aqiCap",  fmtChartStats(s3, sel, 0));
    const mix=joinCap(fmtChartStats(s1, sel, 0, "TVOC"), fmtChartStats(s2, sel, 0, "eCO₂"));
    setCap("#mixCap", mix);
  }
  statCtl=mountStatChecks({
    storageKey:"statSel_air",
    onChange:()=>paintAirCaps()
  });

  const RF=global.RoomFilters?global.RoomFilters.mount({
    page:"air",
    vars:[
      {key:"tvoc", col:1, unit:"ppb", names:{en:"TVOC"}, ex:"tvoc > 500"},
      {key:"eco2", col:2, unit:"ppm", names:{en:"eCO₂"}, ex:"eco2 > 1000"},
      {key:"aqi",  col:3, unit:"",    names:{en:"AQI-UBA"}, ex:"aqi >= 4"}
    ],
    charts:[
      {key:"tvoc", names:{en:"TVOC"},       chart:cTvoc, capEl:"#tvocCap", vars:["tvoc"]},
      {key:"eco2", names:{en:"eCO₂"},       chart:cEco2, capEl:"#eco2Cap", vars:["eco2"]},
      {key:"aqi",  names:{en:"AQI-UBA"}, chart:cAqi,  capEl:"#aqiCap",  vars:["aqi"]},
      {key:"mix",  follows:["tvoc","eco2"],            chart:cMix,  capEl:"#mixCap"}
    ],
    exA:"eco2 > 1000 or tvoc > 500",
    exB:"if aqi >= 4:\n    return true\nelif eco2 > 1200 and tvoc > 300:\n    return true\nreturn false",
    exC:"if (eco2 > 1000) { return true } else { return false }",
    examples:["eco2 > 800 and aqi >= 3","max(tvoc / 500, eco2 / 1000) > 1"]
  }):null;
  const hist=mountHistory({
    charts, points:pts,
    getMaxX:()=>clamp(parseInt(($("#maxXpts")||{value:2000}).value,10)||2000,50,6000),
    onView(f,t,view){
      if(RF){ RF.setData(pts); RF.setWindow(f,t); }
      lastView={f,t,view};
      paintAirCaps();
    }
  });
  yCtl=mountYControls({
    autoKey:"airAutoY", defaultAuto:true, mixChart:cMix,
    series:[
      {chart:cTvoc, role:"tvoc", minId:"#tvocYmin", maxId:"#tvocYmax", defMin:0, defMax:1000,
       labelKey:"tvocYlbl", unit:"ppb", digits:0},
      {chart:cEco2, role:"eco2", minId:"#eco2Ymin", maxId:"#eco2Ymax", defMin:400, defMax:2000,
       labelKey:"eco2Ylbl", unit:"ppm", digits:0},
      {chart:cAqi,  role:"aqi",  minId:"#aqiYmin",  maxId:"#aqiYmax",  defMin:1, defMax:5,
       labelKey:"aqiYlbl", unit:"", digits:0}
    ]
  });

  let layout="ud";
  function applyLayout(){
    document.body.dataset.layout=layout;
    document.querySelectorAll("#laySel button").forEach(b=>b.classList.toggle("on", b.dataset.lay===layout));
    requestAnimationFrame(()=>hist.redraw());
  }
  document.querySelectorAll("#laySel button").forEach(b=>{
    b.onclick=()=>{ layout=b.dataset.lay; applyLayout(); };
  });
  applyLayout();

  const SIM_MS=10000, SIM_DISPLAY_S=120; // 10 s wall clock maps to a 2 min display countdown
  let simUntil=0, simTimer=null, lastRawVal=0;
  function fmtHintRemain(s){
    s=Math.max(0, Math.ceil(s));
    if(s<60) return tr("remainSec").replace("{n}", String(s));
    return tr("remainMin").replace("{n}", String(Math.max(1, Math.round(s/60))));
  }
  function simRemainS(){
    const left=Math.max(0, simUntil-Date.now());
    return left<=0 ? 0 : (left/SIM_MS)*SIM_DISPLAY_S;
  }
  function effectiveVal(raw){
    return (Date.now()<simUntil) ? 1 : (raw|0);
  }
  function hintText(val){
    if(val===1){
      if(Date.now()<simUntil){
        return tr("airHintWarmup").replace("{t}", fmtHintRemain(simRemainS()));
      }
      return tr("airHintWarmupNoT");
    }
    if(val===2) return tr("airHintStart");
    if(val===3) return tr("airHintInvalid");
    return "";
  }
  function paintHint(raw){
    const el=$("#airStabilityHint"); if(!el) return;
    const v=effectiveVal(raw);
    const txt=hintText(v);
    if(!txt){
      el.hidden=true;
      el.textContent="";
      el.classList.remove("is-invalid");
      return;
    }
    el.hidden=false;
    el.textContent=txt;
    el.classList.toggle("is-invalid", v===3);
  }
  function startWarmupSim(){
    simUntil=Date.now()+SIM_MS;
    if(simTimer) clearInterval(simTimer);
    const tick=()=>{
      if(Date.now()>=simUntil){
        clearInterval(simTimer); simTimer=null; simUntil=0;
      }
      paintHint(lastRawVal);
    };
    simTimer=setInterval(tick, 200);
    tick();
  }
  function renderNow(){
    appendLive(pts, step, row, REAL);
    const last=pts[pts.length-1];
    if(!last){ for(const s of ["#aqiVal","#tvocVal","#eco2Val"]){ const e=$(s); if(e) e.textContent="–"; } const al=$("#aqiLbl"); if(al) al.textContent=""; return; }
    const [ts,tvoc,eco2,aqi,val]=last;
    lastRawVal=val|0;
    $("#aqiVal").textContent=String(aqi);
    $("#aqiLbl").textContent=tr("aqi"+aqi);
    const aqiEl=$("#aqiVal");
    const cols=["","#15803d","#2f7fd1","#d9880a","#e0663d","#c0392b"];
    if(aqiEl) aqiEl.style.color=cols[aqi]||"";
    $("#tvocVal").textContent=String(tvoc);
    $("#eco2Val").textContent=String(eco2);
    paintHint(lastRawVal);
    if(global.RoomShared) global.RoomShared.setSampleTs(ts);
  }
  const simBtn=$("#simWarmupBtn");
  if(simBtn){ if(REAL) simBtn.hidden=true; else simBtn.onclick=()=>startWarmupSim(); }
  renderNow();
  setInterval(()=>{ renderNow(); hist.refresh(); }, 15000);
  const maxX=$("#maxXpts"); if(maxX) maxX.onchange=()=>hist.refresh();
  global._onTheme=()=>hist.recolor();
  global._onFont=()=>hist.redraw();
  global._onPanel=()=>requestAnimationFrame(()=>hist.redraw());
  global._onLang=()=>{ renderNow(); hist.refresh(); };
}


document.addEventListener("DOMContentLoaded", ()=>{
  const page=document.body && document.body.dataset.page;
  if(!page) return;
  bootChrome();
  mountAboutModal();
  if(page==="light"||page==="air"){
    const S=global.RoomSensors;
    const go=()=>{ markDefSource(); if(page==="light") bootLight(); else bootAir(); };
    if(!S){ go(); return; }
    S.preparePage(page).then(r=>{ DEF_SRC.id=r.id; DEF_SRC.via=r.ok?"definition":r.via; go(); })
      .catch(()=>{ DEF_SRC.id=DEF_SRC.id||(page==="light"?"bh1750":"ens160"); go(); });
  }
});

global.setPanel = setPanel;
  global.isMobile = isMobile;
  global.RoomIoT = { Chart, LS, I18N, tr, applyLang, applyTheme, bootChrome, setPanel, isMobile,
    /* t52u: the Home page shows the same demo numbers as the Light / Air pages */
    demo:{ sampleLux, sampleAir, luxLevelKey, valueNoise } };
})(window);
