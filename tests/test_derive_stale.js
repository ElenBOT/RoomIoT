/* t92u: cross-sensor derived readings — time alignment + staleness protection (derive.js, datasrc.js),
   and the Sensors page helpers (sensors.js). Run: node tests/test_derive_stale.js */
const assert=require("assert");
global.localStorage={_s:{},getItem(k){return k in this._s?this._s[k]:null},setItem(k,v){this._s[k]=String(v)}};
const D=require("../static/derive.js");
require("../static/nav.js");
const S=require("../static/sensors-client.js");
const RS=require("../static/datasrc.js");
const P=require("../static/sensors.js");
const tests=[]; const ok=(n,f)=>tests.push([n,f]);

ok("grammar: functions, commas and the same results as mathexpr.py", ()=>{
  assert.strictEqual(+D.evaluate("apparent_temp(temp, hum)",{temp:30,hum:60}).toFixed(4), 34.3729);
  assert.strictEqual(D.evaluate("round(dew_point(temp, hum), 1)",{temp:30,hum:60}), 21.4);
  assert.strictEqual(+D.evaluate("magnus_rh(hum, 35.12, 29.68)",{hum:46.01}).toFixed(3), 62.544);
  assert.strictEqual(D.evaluate("clamp(x, 0, 10) + min(1, 2, 3) - max(1, 5) + abs(-2) + sqrt(4)",{x:42}), 10);
  assert.strictEqual(D.evaluate("round(2.5) + round(-2.5)",{}), 0);           // half away from zero, like Python side
  assert.strictEqual(D.evaluate("t / 0",{t:1}), null);
  assert.strictEqual(D.evaluate("log(-1)",{}), null);
  assert.strictEqual(D.evaluate("t + 1",{t:null}), null);
  for(const bad of ["__proto__", "foo(1)", "round", "temp[0]", "a ? b : c", "x ** 2", "constructor.constructor('x')()"]){
    const p=D.parse(bad); assert.ok(!p.ok, "should reject "+bad);
  }
  const p=D.parse("aht21.temp - temp"); assert.ok(p.ok); assert.deepStrictEqual(p.refs,["aht21.temp","temp"]);
  assert.deepStrictEqual(D.parse("aht20.temp - aht21.temp").refs,["temp","aht21.temp"]);   // alias
  assert.ok(!D.parse("dew_point(temp, hum)",{allowed:["temp"],alias:false}).ok);           // per-sensor: only own raw keys
});
ok("maxSkew = max(180, 2 × largest interval)", ()=>{
  assert.strictEqual(D.maxSkew([60,60]),180); assert.strictEqual(D.maxSkew([60,300]),600); assert.strictEqual(D.maxSkew([]),180);
});
ok("alignCombine: fresh pair computes the difference; a stale sensor gives null (never a bogus diff)", ()=>{
  const p=D.parse("aht21.temp - temp");
  const t0=1797000000;
  const series={"aht21.temp":[[t0,35],[t0+60,35.5]], "temp":[[t0,30],[t0+60,30.2],[t0+3600,31]]};
  const out=D.alignCombine(p, series, [t0, t0+60, t0+120, t0+3600], 180);
  assert.strictEqual(out[0],5); assert.strictEqual(+out[1].toFixed(2),5.3);
  assert.strictEqual(+out[2].toFixed(2),5.3);           // 60 s after both samples: still within max_skew
  assert.strictEqual(out[3],null);                      // aht21's last sample is 3540 s old → no value
  const pairSkew=D.alignCombine(p, {"aht21.temp":[[t0,35]], "temp":[[t0+170,30]]}, [t0+170], 120);
  assert.strictEqual(pairSkew[0],null);                 // samples 170 s apart > tolerance 120 → null
});
ok("liveCheck: names the stale sensor and refuses mismatched timestamps", ()=>{
  const p=D.parse("aht21.temp - temp"), so=r=>r.indexOf(".")>0?r.split(".")[0]:"aht20", now=1797000000;
  let c=D.liveCheck(p,{"aht21.temp":{v:37,ts:now-30},"temp":{v:30,ts:now-20}},180,now,so);
  assert.strictEqual(c.value,7); assert.strictEqual(c.note,null);
  c=D.liveCheck(p,{"aht21.temp":{v:37,ts:now-30},"temp":{v:30,ts:now-900}},180,now,so);
  assert.strictEqual(c.value,null); assert.deepStrictEqual(c.stale,["aht20"]); assert.strictEqual(c.note,"stale: aht20");
  c=D.liveCheck(p,{"aht21.temp":{v:37,ts:now-30},"temp":{v:null,ts:now-10}},180,now,so);
  assert.deepStrictEqual(c.stale,["aht20"]);
  c=D.liveCheck(p,{"aht21.temp":{v:37,ts:now+60},"temp":{v:30,ts:now-120}},150,now,so);   // clock jump: both "fresh" but 180 s apart > 150
  assert.strictEqual(c.value,null); assert.ok(/mismatch/.test(c.note));
});
ok("datasrc.build: the AHT21 page diff is a gap (null) once the AHT21 stops reporting", async()=>{
  S.setDefs([{id:"aht20",name:"AHT20",model:"AHT20",kind:"sensor",device_type:"temp_hum",mode:"real",sampling:{interval_s:60},values:[{key:"temp"},{key:"hum"},{key:"feels_like"}]},
             {id:"aht21",name:"AHT21",model:"AHT21",kind:"sensor",device_type:"temp_hum",mode:"real",sampling:{interval_s:60},values:[{key:"temp",decimals:1},{key:"hum",decimals:1},{key:"feels_like",decimals:1}]}]);
  const t0=1797000000-1797000000%60, stop=t0+1800, end=t0+3600;
  global.fetch=async(url)=>{
    const u=new URL(url,"http://x");
    if(u.pathname==="/api/history"){ const pts=[]; for(let t=t0;t<=end;t+=60) if(t>=+u.searchParams.get("from")&&t<=+u.searchParams.get("to")) pts.push([t,30,60]); return {ok:true,status:200,json:async()=>({points:pts})}; }
    const m=/\/hub\/sensors\/([^/]+)\/series/.exec(u.pathname);
    if(m){ const a=+u.searchParams.get("from"), b=+u.searchParams.get("to"), rows=[]; for(let t=t0;t<=stop;t+=60) if(t>=a&&t<=b) rows.push([t,36,45,40]);
      return {ok:true,status:200,json:async()=>({ok:true,keys:["temp","hum","feels_like"],rows})}; }
    return {ok:false,status:404,json:async()=>({})};
  };
  const der=[{key:"=dtemp",label:"Temp diff vs AHT20",unit:"°C",decimals:1,expr:"aht21.temp - temp"}];
  const res=await RS.build(["=dtemp"], t0, end, {max:3600, derived:der});
  const at=t=>{ const r=res.rows.find(x=>x[0]===t); return r?r[1]:undefined; };
  assert.strictEqual(at(t0),6); assert.strictEqual(at(stop),6);
  assert.strictEqual(at(stop+120),6);                    // last AHT21 sample 120 s old: within max_skew (180 s)
  assert.ok(at(stop+240)==null);                         // 240 s old → gap
  assert.ok(at(end)==null);
  assert.strictEqual(res.derived["=dtemp"].max_skew_s,180);
  assert.deepStrictEqual(res.derived["=dtemp"].sensors,["aht21","aht20"]);
  assert.strictEqual(RS.sensorOf("temp"),"aht20"); assert.strictEqual(RS.sensorOf("aht21.hum"),"aht21");
});
ok("sensors.js helpers: live rows, summary, string values", ()=>{
  const d={readings:[{key:"temp",label:"Temperature",unit:"°C",digits:1},{key:"hum",label:"Humidity",unit:"%RH",digits:1}],
    derived:[{key:"feels_like",label:"Feels like",unit:"°C",digits:1,expr:"apparent_temp(temp, hum)"}],
    computed:{temp:{value:30.48,ts:100},hum:{value:59.58,ts:100},feels_like:{value:35,ts:100}}, live:{ts:100,values:{temp:30.48,hum:59.58}}};
  const rows=P.liveRows(d,130);
  assert.deepStrictEqual(rows.map(r=>[r.key,r.kind,r.age]),[["temp","raw",30],["hum","raw",30],["feels_like","derived",30]]);
  assert.strictEqual(P.summary(d),"30.5 °C · 59.6 %RH");
  assert.strictEqual(P.ago(75),"1m 15s ago");
  // t93u: derive(raw) output may hold strings: shown as-is, numbers formatted
  assert.strictEqual(P.fmtVal("Good",1),"Good");
  assert.strictEqual(P.fmtVal(34.817,1),"34.8");
  assert.strictEqual(P.showDict({feels_like:34.82, air_quality:"Good", x:null}),'{"feels_like": 34.82, "air_quality": "Good", "x": None}');
  const d2={readings:[{key:"aqi",label:"AQI",unit:"",digits:0}], derived:[{key:"air_quality",label:"Air quality",unit:"",type:"text"}],
    computed:{aqi:{value:2,ts:100},air_quality:{value:"Good",ts:100,type:"text"}}, live:{ts:100,values:{aqi:2}}};
  assert.deepStrictEqual(P.liveRows(d2,110).map(r=>[r.key,r.value]),[["aqi",2],["air_quality","Good"]]);
});
(async()=>{ let n=0; for(const [name,f] of tests){ try{ await f(); n++; }catch(e){ console.error("FAIL", name, "\n", e); process.exit(1); } }
  console.log(n+" derive/staleness tests passed"); })();
