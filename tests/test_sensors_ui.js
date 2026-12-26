/* t59u: front-end logic for sensor definitions (sensors-client.js, sensors.js, datasrc.js, home.js). */
const assert=require("assert");
const fs=require("fs"), path=require("path");
global.localStorage={_s:{},getItem(k){return k in this._s?this._s[k]:null},setItem(k,v){this._s[k]=String(v)}};
require("../static/nav.js");
const N=globalThis.RoomNav;
const S=require("../static/sensors-client.js");
const P=require("../static/sensors.js");
const RS=require("../static/datasrc.js");
let n=0; const tests=[];
const ok=(name,f)=>tests.push([name,f]);
const DEFS=[
  {id:"dht11",name:"DHT11",model:"DHT11",kind:"sensor",device_type:"temp_hum",mode:"real",builtin:true,script_builtin:true,sampling:{interval_s:60},values:[{key:"temp"},{key:"hum"}]},
  {id:"bh1750",name:"BH",model:"BH1750FVI",kind:"sensor",device_type:"light",mode:"simulated",builtin:true,script_builtin:true,sampling:{interval_s:60},values:[{key:"lux",decimals:0}]},
  {id:"ens160",name:"ENS",model:"ENS160",kind:"sensor",device_type:"air",mode:"simulated",builtin:true,script_builtin:false,sampling:{interval_s:60},values:[{key:"eco2"},{key:"tvoc"},{key:"aqi"}]},
  {id:"desk",name:"Desk",model:"SIM",kind:"sensor",device_type:"generic",mode:"simulated",builtin:false,sampling:{interval_s:120},values:[{key:"v",label:"V",unit:"u",decimals:2,color:"#123456"}]},
  {id:"probe",name:"Probe",model:"I2C",kind:"sensor",device_type:"generic",mode:"dry_run",builtin:false,sampling:{interval_s:60},values:[{key:"x"}]},
];
/* fake /hub/sensors/<id>/series: value = t/60 (lux) so the source is obvious */
let calls=[];
function fakeFetch(fail){
  return async (url)=>{
    calls.push(url);
    if(fail) throw new Error("offline");
    const u=new URL(url,"http://x"); const m=/\/hub\/sensors\/([^/]+)\/series/.exec(u.pathname);
    if(!m) return {ok:false,status:404,json:async()=>({ok:false})};
    const from=+u.searchParams.get("from"), to=+u.searchParams.get("to"), step=+u.searchParams.get("step");
    const id=m[1], d=DEFS.find(x=>x.id===id); const keys=d.values.map(v=>v.key);
    const rows=[]; for(let t=Math.ceil(from/step)*step;t<=to;t+=step) rows.push([t].concat(keys.map((k,i)=>t/60+i)));
    return {ok:true,status:200,json:async()=>({ok:true,keys,rows,step})};
  };
}

ok("catalog: user simulated definitions add '<id>.<key>' values; dry-run and built-ins do not", ()=>{
  S.setDefs(DEFS);
  assert.ok(N.VALUES["desk.v"]); assert.strictEqual(N.VALUES["desk.v"].src,"desk"); assert.strictEqual(N.VALUES["desk.v"].digits,2);
  assert.ok(!N.VALUES["probe.x"]); assert.ok(!N.VALUES["bh1750.lux"]);
  assert.deepStrictEqual(Object.keys(N.VALUES).slice(0,7),["temp","hum","feels_like","lux","eco2","tvoc","aqi"]);
  S.setDefs(DEFS.filter(d=>d.id!=="desk")); assert.ok(!N.VALUES["desk.v"]);    // removed again
  S.setDefs(DEFS);
});
ok("mapKey / defForDevice / mirror rule", ()=>{
  assert.deepStrictEqual(S.mapKey("lux"),{def:"bh1750",key:"lux"});
  assert.deepStrictEqual(S.mapKey("aqi"),{def:"ens160",key:"aqi"});
  assert.deepStrictEqual(S.mapKey("desk.v"),{def:"desk",key:"v"});
  assert.strictEqual(S.mapKey("temp"),null);
  assert.strictEqual(S.defForDevice({id:"light"}),"bh1750");
  assert.strictEqual(S.defForDevice({id:"lux2",sensor:"bh-2"}),"bh-2");
  assert.ok(S.mirrorOk("bh1750"));            // unchanged built-in script → browser copy allowed
  assert.ok(!S.mirrorOk("ens160"));           // script edited → no browser copy
  assert.ok(!S.mirrorOk("desk"));
  assert.strictEqual(N.simStep("desk"),120);  // nav reads the definition's own rate
});
ok("series fetch fills the table; lookups floor to the step; chunks above 30000 points", async()=>{
  calls=[]; global.fetch=fakeFetch(false);
  await S.fetchSeries("bh1750", 6000, 9600, 60);
  assert.strictEqual(S.value("bh1750","lux",6000),100);
  assert.strictEqual(S.value("bh1750","lux",6059),100);
  assert.strictEqual(S.value("bh1750","lux",9600),160);
  assert.strictEqual(S.value("bh1750","nope",6000),undefined);
  const before=calls.length; await S.fetchSeries("bh1750", 6000, 9600, 60); assert.strictEqual(calls.length,before);   // cached
  calls=[]; await S.fetchSeries("desk", 0, 120*70000, 120); assert.strictEqual(calls.length,3);
  await assert.rejects(()=>S.fetchSeries("desk",0,60*300000,60));
});
ok("datasrc: simulated values come from the definition table", async()=>{
  global.fetch=fakeFetch(false);
  globalThis.RoomIoT={demo:{sampleLux:()=>-1, sampleAir:()=>({eco2:-1,tvoc:-1,aqi:-1})}};
  const res=await RS.build(["lux","desk.v"], 3600, 3600+600, {});
  assert.strictEqual(res.rows[0][0],3600);
  assert.strictEqual(res.rows[0][1],60);                // t/60 from the fake definition, not the demo (-1)
  assert.ok(res.simulated["desk.v"]);
  assert.strictEqual(RS.colName("desk.v"),"desk_v_sim");
  const csv=RS.toCSV(res,{from:3600,to:4200,pages:["x"]});
  assert.ok(csv.includes("sensors/bh1750.json BH1750FVI"));
  assert.ok(csv.includes("sensors/desk.json SIM"));
  const js=JSON.parse(RS.toJSON(res,{from:3600,to:4200}));
  assert.strictEqual(js.meta.columns[1].sensor,"desk");
});
ok("datasrc: server down → unchanged built-in uses the browser copy; changed/user scripts give no value", async()=>{
  for(const k of Object.keys(S._tables)) delete S._tables[k];
  global.fetch=fakeFetch(true);
  globalThis.RoomIoT={demo:{sampleLux:()=>42.4, sampleAir:()=>({eco2:500,tvoc:80,aqi:2})}};
  const res=await RS.build(["lux","eco2","desk.v"], 7200, 7200+120, {});
  assert.strictEqual(res.rows[0][1],42);
  assert.strictEqual(res.rows[0][2],null);                // ens160 script changed → no mirror
  assert.strictEqual(res.rows[0][3],null);
  assert.ok(res.defFailed && res.defFailed.length===3);
});
ok("sensors page (t92u/t93u): helpers exported, no C editor, one derive(raw) box", ()=>{
  assert.strictEqual(typeof P.liveRows,"function"); assert.strictEqual(typeof P.showDict,"function");
  for(const gone of ["gpioNum","switchProto","toDoc","homeDevice","gutter"]) assert.ok(!(gone in P), gone);
  const src=require("fs").readFileSync(require("path").join(__dirname,"..","static","sensors.js"),"utf8");
  assert.ok(!/[\u3000-\u9fff\uff00-\uffef]/.test(src), "CJK in sensors.js");
  assert.ok(!/startup\(|acquire\(/.test(src), "no C editor");
  assert.strictEqual((src.match(/el\("textarea"/g)||[]).length, 1, "only the derive(raw) box");
});
ok("static files: sensors page wired, no emoji, Home links, scripts in order, lang tag", ()=>{
  const dir=path.join(__dirname,"..","static"), rd=f=>fs.readFileSync(path.join(dir,f),"utf8");
  const html=rd("sensors.html");
  assert.ok(html.indexOf("sensors-client.js")<html.indexOf("sensors.js\""));
  assert.ok(html.includes('data-page="sensors"'));
  for(const f of ["light.html","air.html","page.html","home.html"]){ const h=rd(f); assert.ok(h.includes("sensors-client.js"),f);
    const i=h.indexOf("sensors-client.js"); assert.ok(i<h.indexOf("common.js")||f==="home.html"||f==="page.html",f); if(h.includes("datasrc.js")) assert.ok(i<h.indexOf("datasrc.js"),f); }
  assert.ok(rd("home.html").includes('id="sensDefsBtn"') && !rd("home.html").includes('id="addSensorBtn"'));   // t92u: new hardware = driver folder
  assert.ok(!rd("home.js").includes('sensors.html?new=1'));
  const emoji=/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}]/u;
  for(const f of ["sensors.html","sensors.js","sensors.css","sensors-client.js"]) assert.ok(!emoji.test(rd(f).replace(/<button[^>]*id="themeBtn"[^>]*>[^<]*<\/button>/,"")), "emoji in "+f);   // shared header theme toggle is site-wide
  assert.ok(!/innerHTML/.test(rd("sensors.js")) && !/\beval\(/.test(rd("sensors.js")));
  assert.ok(!rd("sensors.html").includes("zh-Hant"));
});
ok("home: current simulated values from /hub/sensors/values, browser copy only as fallback", ()=>{
  const H=require("../static/home.js");
  globalThis.window=globalThis; window.RoomSensors=S;
  globalThis.RoomIoT={demo:{sampleLux:()=>5, luxLevelKey:()=>"dim", sampleAir:()=>({eco2:1,tvoc:2,aqi:3}), valueNoise:()=>0.5}, tr:k=>k};
  H._setDefVals({bh1750:{t:0,values:{lux:321}},ens160:{t:0,values:{eco2:700,tvoc:90,aqi:2}}});
  assert.strictEqual(H.demoNow({id:"light",type:"light"},0).main,"321 lx");
  assert.ok(H.demoNow({id:"air",type:"air"},0).main.includes("700"));
  H._setDefVals({});
  assert.strictEqual(H.demoNow({id:"light",type:"light"},0).main,"5 lx");       // unchanged built-in: browser copy
  assert.strictEqual(H.demoNow({id:"air",type:"air"},0),null);                 // changed script, no server value
  delete globalThis.window;
});
(async()=>{ for(const [name,f] of tests){ await f(); n++; console.log("ok - "+name); } console.log(n+" sensor ui tests passed"); })().catch(e=>{ console.error(e); process.exit(1); });
