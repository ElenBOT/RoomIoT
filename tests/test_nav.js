/* t52u: nav.js (registry → top bar, collapse rules) */
const assert=require("assert");
global.localStorage={_s:{},getItem(k){return k in this._s?this._s[k]:null},setItem(k,v){this._s[k]=String(v)}};
require("../static/nav.js");
const N=globalThis.RoomNav;
let n=0; const ok=(name,f)=>{ f(); n++; console.log("ok - "+name); };
const reg=()=>JSON.parse(JSON.stringify(N.DEFAULT));

ok("items: Home first, then visible devices with a page, by order", ()=>{
  assert.deepStrictEqual(N.items(reg()).map(x=>x.id),["home","temp","ac","light","air"]);
  const r=reg(); r.devices[2].nav.visible=false; r.devices[0].nav.order=10; r.devices[4].nav.visible=true;
  assert.deepStrictEqual(N.items(r).map(x=>x.id),["home","ac","air","temp"]);   // rf433 has no page → never in the bar
});
ok("labels: user name wins, else the English type name; a stale non-English language setting is ignored", ()=>{
  const r=reg();
  assert.strictEqual(N.label(r.devices[0],"en"),"Temp & Humidity");
  assert.strictEqual(N.label({type:"home"}),"Home");
  r.devices[0].name="1F temp"; assert.strictEqual(N.label(r.devices[0]),"1F temp");
  localStorage.setItem("lang","zh"); assert.strictEqual(N.label(reg().devices[1]),"AC Remote");   // only EN ships
});
ok("active page: file + ?dev= (instances of one template are told apart)", ()=>{
  const cur=N.current({pathname:"/index.html",search:"?dev=temp2&theme=dark"});
  assert.deepStrictEqual(cur,{file:"index.html",dev:"temp2"});
  assert.ok(N.isActive({page:"index.html?dev=temp2"},cur)); assert.ok(!N.isActive({page:"index.html"},cur));
  assert.ok(N.isActive({page:"home.html"},N.current({pathname:"/",search:""})));   // "/" is Home
  assert.ok(N.isActive({page:"index.html"},N.current({pathname:"/index.html",search:"?theme=dark"})));
  const r=reg(); r.devices.push({id:"temp2",type:"temp_hum",name:"2F",page:"index.html?dev=temp2",nav:{visible:true,order:6},source:{kind:"simulated"}});
  assert.strictEqual(N.deviceFor(r,cur).id,"temp2");
  assert.strictEqual(N.deviceFor(r,N.current({pathname:"/light.html",search:""})).id,"light");
  assert.strictEqual(N.deviceFor(r,N.current({pathname:"/home.html",search:""})),null);
  assert.deepStrictEqual(N.splitPage("ir-ac.html?dev=ac2"),{file:"ir-ac.html",dev:"ac2"});
});
ok("phone: up to 4 device tabs all show; more than 4 → 3 tabs + More", ()=>{
  assert.deepStrictEqual(N.splitPhone(0),{shown:0,more:false});
  assert.deepStrictEqual(N.splitPhone(4),{shown:4,more:false});
  assert.deepStrictEqual(N.splitPhone(5),{shown:3,more:true});
  assert.deepStrictEqual(N.splitPhone(12),{shown:3,more:true});
});
ok("desktop: as many as fit; the active tab always stays; order kept; More counted", ()=>{
  const w=[60,100,90,70,80];
  assert.deepStrictEqual(N.splitDesktop(w,500,60,6,1),{visible:[0,1,2,3,4],more:false});
  assert.deepStrictEqual(N.splitDesktop(w,424,60,6,-1),{visible:[0,1,2,3,4],more:false});   // exactly fits
  assert.deepStrictEqual(N.splitDesktop(w,420,60,6,-1),{visible:[0,1,2,3],more:true});
  assert.deepStrictEqual(N.splitDesktop(w,300,60,6,3),{visible:[0,3],more:true});
  assert.deepStrictEqual(N.splitDesktop(w,330,60,6,4),{visible:[0,1,4],more:true});
  assert.deepStrictEqual(N.splitDesktop(w,330,60,6,-1),{visible:[0,1,2],more:true});
  assert.deepStrictEqual(N.splitDesktop(w,10,60,6,2),{visible:[0,2],more:true});          // never hides Home or the page you are on
  const big=Array.from({length:20},()=>80); big[0]=60;
  const s=N.splitDesktop(big,1000,60,6,15); assert.ok(s.visible.includes(15)&&s.visible.includes(0));
  assert.ok(s.visible.reduce((a,i)=>a+big[i]+6,60)<=1000+6);
});
ok("setReg: caches the registry for the next page load and ignores invalid ones", ()=>{
  const r=reg(); r.devices[0].name="客廳";
  N.setReg(r); assert.strictEqual(N.registry().devices[0].name,"客廳");
  assert.strictEqual(JSON.parse(localStorage.getItem("hubRegistry_v1")).devices[0].name,"客廳");
  N.setReg({devices:[{id:"x",type:"toaster"}]}); assert.strictEqual(N.registry().devices[0].name,"客廳");
});
ok("type tables agree with the page templates", ()=>{
  assert.deepStrictEqual(N.TYPE_TEMPLATE,{temp_hum:"index.html",light:"light.html",air:"air.html",ir_ac:"ir-ac.html",rf433:null,custom:"page.html"});
  for(const d of N.DEFAULT.devices) assert.strictEqual(d.page, N.TYPE_TEMPLATE[d.type]);
});
ok("every page loads nav.js + nav.css right after its nav; Home page exists", ()=>{
  const fs=require("fs"), path=require("path"), dir=path.join(__dirname,"..","static");
  for(const f of ["home.html","index.html","light.html","air.html","ir-ac.html","page.html"]){
    const s=fs.readFileSync(path.join(dir,f),"utf8");
    assert.ok(/<\/nav>\s*<script src="nav\.js"><\/script>/.test(s), f+" nav.js");
    assert.ok(s.includes('href="nav.css"'), f+" nav.css");
  }
  const h=fs.readFileSync(path.join(dir,"home.html"),"utf8");
  for(const id of ["gridSensors","gridCtl","gridPages","addPageBtn","dlOpen","navList","gridSys","navSave"]) assert.ok(h.includes('id="'+id+'"'), id);
  assert.ok(!h.includes('id="addType"'), "the old Add device row is gone");
  assert.ok(!h.includes('id="sampBox"') && !h.includes('id="secSamp"'), "t93u: no Sampling rates section on Home");
  const js=["home.js","nav.js","pagewiz.js","page.js","datasrc.js"].map(f=>fs.readFileSync(path.join(dir,f),"utf8")).join("\n");
  assert.ok(!/\.innerHTML\s*=|insertAdjacentHTML|\beval\(|new Function\(/.test(js), "no innerHTML / eval");
});
/* ---------------- t53u ---------------- */
ok("t53u: Home icon is a line-art SVG, no emoji anywhere in the nav / Home list code", ()=>{
  const fs=require("fs"), path=require("path"), dir=path.join(__dirname,"..","static");
  const nav=fs.readFileSync(path.join(dir,"nav.js"),"utf8");
  assert.ok(nav.includes("function homeIcon()") && nav.includes('createElementNS(NS,"svg")'));
  assert.ok(!nav.includes('el("span","nav-ic","🏠")'));
  const home=fs.readFileSync(path.join(dir,"home.js"),"utf8");
  const rowFn=home.slice(home.indexOf("function row("), home.indexOf("function renderCards("));
  assert.ok(!/TYPE_ICON|d\.icon|spark/.test(rowFn), "list rows carry no emoji icon or sparkline");
  assert.ok(!/[\u{1F300}-\u{1FAFF}\u2600-\u27BF]/u.test(rowFn));
});
ok("t57u: the real sensor is labelled AHT20 (t88u), with no leftover page label", ()=>{
  const t=N.DEFAULT.devices.find(d=>d.id==="temp");
  assert.strictEqual(t.source.model,"AHT20"); assert.strictEqual(t.source.page_label, undefined);
  assert.deepStrictEqual(N.DEFAULT.devices.map(d=>d.source.model),["AHT20","IR LED (dry-run)","BH1750","ENS160","RF 433MHz"]);
  const fs=require("fs"), path=require("path"), dir=path.join(__dirname,"..","static");
  for(const f of ["index.html","temp.js","common.js","nav.js","page.js"]){      // t88u: the DHT11 is gone from the pages
    const txt=fs.readFileSync(path.join(dir,f),"utf8");
    assert.ok(!txt.includes("DHT11"), f+" still mentions DHT11");
  }
  const idx=fs.readFileSync(path.join(dir,"index.html"),"utf8");
  assert.ok(idx.includes('data-i18n="tempChip">AHT20</span>'));
});
ok("t53u: value catalogue — units/colours/sources; custom pages are valid registry entries", ()=>{
  assert.deepStrictEqual(Object.keys(N.VALUES),["temp","hum","feels_like","lux","eco2","tvoc","aqi"]);
  for(const [k,v] of Object.entries(N.VALUES)){ assert.ok(/^#[0-9a-f]{6}$/.test(v.color),k); assert.ok(["temp","light","air"].includes(v.src)); }
  const r=reg(); r.devices.push({id:"bed",type:"custom",name:"Bed",page:"page.html?id=bed",nav:{visible:true,order:6},source:{kind:"real"},layout:{values:["temp"],tiles:["temp"],charts:[]}});
  N.setReg(r); assert.ok(N.registry().devices.some(d=>d.id==="bed"));
  assert.deepStrictEqual(N.items(N.registry()).map(x=>x.id).slice(-1),["bed"]);
});
ok("t53u: simStep reads the cached dev settings, clamps to 30–3600, default 60", ()=>{
  assert.strictEqual(N.simStep("light"),60);
  localStorage.setItem("hubSettings_v1",JSON.stringify({sampling:{light:{interval_s:120},air:{interval_s:5}}}));
  assert.strictEqual(N.simStep("light"),120); assert.strictEqual(N.simStep("air"),60);
  localStorage.setItem("hubSettings_v1","garbage"); assert.strictEqual(N.simStep("light"),60);
});
ok("t53u wizard: ids, step checks, device output", ()=>{
  const W=require("../static/pagewiz.js");
  assert.strictEqual(W.newPageId("Bedroom overview",[]),"bedroom-overview");
  assert.strictEqual(W.newPageId("臥室總覽",[{id:"page"}]),"page-2");
  assert.strictEqual(W.newPageId("9 lives",[]),"page");
  const st=W.blank(); st.name="";
  assert.strictEqual(W.checkStep(st,1),"er_name"); st.name="Bed";
  assert.strictEqual(W.checkStep(st,1),null);
  st.values=[]; assert.strictEqual(W.checkStep(st,2),"er_values");
  st.values=["temp","lux"]; W.prune(st);
  assert.deepStrictEqual(st.tiles,["temp","temp"]);           // hum tile fell back to a chosen value
  assert.deepStrictEqual(st.charts[0].series.map(s=>s.value),["temp"]);
  st.charts[0].series.push({value:"lux",color:"#zzzzzz"}); assert.strictEqual(W.checkStep(st,4),"er_color");
  st.charts[0].series[1].color="#C48A16"; assert.strictEqual(W.checkStep(st,5),null);
  st.tiles=[]; st.charts=[]; assert.strictEqual(W.checkStep(st,4),"er_empty");
  st.tiles=["lux"]; const d=W.toDevice(st,N.DEFAULT.devices);
  assert.strictEqual(d.id,"bed"); assert.strictEqual(d.page,"page.html?id=bed"); assert.strictEqual(d.type,"custom");
  assert.strictEqual(d.source.kind,"real"); assert.strictEqual(d.nav.order,6);
  const back=W.fromDevice(d); assert.deepStrictEqual(back.values,["temp","lux"]);
  st.values=["lux"]; W.prune(st); assert.strictEqual(W.toDevice(st,[]).source.kind,"simulated");
  { const b=W.blank(); b.values=["lux"]; W.prune(b); assert.deepStrictEqual(b.charts[0].series.map(x=>x.value),["lux"]); }   // t60u: no empty chart after the values change
});
ok("t58u: row subtext drops a repeated model / default name (RF 433MHz)", ()=>{
  const H=require("../static/home.js");
  assert.strictEqual(H.sameLabel("RF 433MHz","RF 433 MHz"), true);
  assert.strictEqual(H.sameLabel("DHT11","溫濕度"), false);
  assert.strictEqual(H.sameLabel("","RF 433MHz"), false);
  // empty user name → type label equals model → fallback
  assert.strictEqual(H.rowSubtext("RF 433MHz","","RF 433MHz","規劃中"),"規劃中");
  assert.strictEqual(H.rowSubtext("RF 433MHz","RF 433 MHz","RF 433 MHz","Planned"),"Planned");
  assert.strictEqual(H.rowSubtext("DHT11","","溫濕度","實體"),"溫濕度");
  assert.strictEqual(H.rowSubtext("DHT11","客廳","","實體"),"客廳");
  assert.strictEqual(H.rowSubtext("IR LED (dry-run)","","冷氣遙控","未接線"),"冷氣遙控");
  assert.strictEqual(H.kindFallback("planned"),"st_planned");
});
ok("t58u: dateStr / localInput are unambiguous YYYY-MM-DD (not MM/DD/YYYY)", ()=>{
  const H=require("../static/home.js");
  // 2026-12-03 19:23 Asia/Taipei = 2026-12-03T11:23:00Z
  const t=Date.parse("2026-12-03T19:23:00+08:00")/1000;
  const ds=H.dateStr(t);
  assert.ok(/^2026-12-03 19:23$/.test(ds), ds);
  assert.ok(!/^\d{2}\/\d{2}\/\d{4}/.test(ds));
  assert.strictEqual(H.localInput(t),"2026-12-03T19:23");
});
ok("t60u: pages are lang=en with no zh-Hant tag left; generated page keeps title+edit on one row", ()=>{
  const fs=require("fs"), path=require("path"), dir=path.join(__dirname,"..","static");
  for(const f of ["common.js","temp.js","ir-ac.js","home.html","index.html","light.html","air.html","ir-ac.html","page.html"]){
    const txt=fs.readFileSync(path.join(dir,f),"utf8");
    assert.ok(!/zh-Hant/.test(txt), f+" still has a zh-Hant tag");
    if(f.endsWith(".html")) assert.ok(/<html lang="en"/.test(txt), f+" is not lang=en");
  }
  const css=fs.readFileSync(path.join(dir,"page.css"),"utf8");
  assert.ok(css.includes(".pg-head-row") && css.includes("-webkit-line-clamp:2") && css.includes('data-n="2"'));
  const h=fs.readFileSync(path.join(dir,"page.html"),"utf8");
  const head=h.slice(h.indexOf('class="pg-head"'), h.indexOf("pg-bar"));
  assert.ok(head.indexOf("pg-title") < head.indexOf("pg-edit"));
  assert.ok(head.indexOf("pg-head-row") < head.indexOf("pg-title"));
  assert.ok(head.indexOf("pg-edit") < head.indexOf("pg-sub") || head.lastIndexOf("pg-sub")>0);
  // edit lives in the title row, sub is a sibling below the row
  const row=head.slice(head.indexOf("pg-head-row"), head.indexOf("pg-sub"));
  assert.ok(row.includes("pg-title") && row.includes("pg-edit") && !row.includes('id="pgSub"'));
});

(async()=>{
  const RS=require("../static/datasrc.js");
  assert.deepStrictEqual(RS.dedupe([{page:"bed",value:"lux"},{page:"temp",value:"temp"},{page:"light",value:"lux"},{page:"x",value:"bogus"}]),["temp","lux"]);
  assert.deepStrictEqual(RS.gridTimes(100,400,120),[120,240,360]);
  assert.strictEqual(RS.gridTimes(0,1e9,60,10).length,10);
  assert.deepStrictEqual(RS.parseExport("timestamp_utc,epoch_s,temp_c,humidity_pct\n2026-01-01T00:00:00Z,1767225600,25.1,60\n,bad\n"),[[1767225600,25.1,60]]);
  globalThis.RoomIoT={demo:{sampleLux:t=>t%1000, sampleAir:t=>({eco2:500,tvoc:100,aqi:2})}};
  globalThis.RoomShared={apparentTemp:(t,h)=>t+1};
  const res=await RS.build(["temp","feels_like","lux","aqi"],0,180,{raw:true,fetchReal:async()=>[[60,25,50],[120,25.5,51]]});
  assert.deepStrictEqual(res.rows,[[60,25,26,60,2],[120,25.5,26.5,120,2]]);
  assert.deepStrictEqual(res.simulated,{lux:true,aqi:true});
  const csv=RS.toCSV(res,{from:0,to:180,pages:["a"]}).split("\n");
  assert.ok(csv[1].startsWith("# SIMULATED") && csv[1].includes("lux_lx_sim") && csv[1].includes("aqi_sim"));
  assert.ok(csv.includes("timestamp_utc,epoch_s,temp_c,feels_like_c,lux_lx_sim,aqi_sim"));
  assert.ok(csv.includes("1970-01-01T00:01:00Z,60,25.0,26.0,60,2"));
  const j=JSON.parse(RS.toJSON(res,{from:0,to:180}));
  assert.deepStrictEqual(j.meta.columns.map(c=>[c.name,c.simulated]),[["temp_c",false],["feels_like_c",false],["lux_lx_sim",true],["aqi_sim",true]]);
  const sim=await RS.build(["lux"],0,600,{raw:true});        // simulated only → grid at the demo rate (60 s default)
  assert.strictEqual(sim.rows.length,11); assert.strictEqual(sim.step,60);
  const few=await RS.build(["lux"],0,86400,{max:100});        // charts: thinned to ≤ max points
  assert.ok(few.rows.length<=101);
  console.log("ok - t53u download: dedupe, grid, export parsing, CSV/JSON mark simulated columns");
  console.log((n+1)+" nav tests passed");
})().catch(e=>{ console.error(e); process.exit(1); });
