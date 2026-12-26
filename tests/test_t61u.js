/* t61u: derived page readings (t92u: pinout / GPIO chip editor removed) (parser, datasrc columns, wizard, chart options). */
const assert=require("assert");
global.localStorage={_s:{},getItem(k){return k in this._s?this._s[k]:null},setItem(k,v){this._s[k]=String(v)}};
require("../static/nav.js");
const N=globalThis.RoomNav;
const D=require("../static/derive.js");
const RS=require("../static/datasrc.js");
const W=require("../static/pagewiz.js");
let n=0; const tests=[]; const ok=(name,f)=>tests.push([name,f]);
ok("derive: arithmetic, precedence, unary minus, aliases, null + /0, errors", ()=>{
  const p=D.parse("aht20.temp - bme.temp*2"); assert.ok(p.ok); assert.deepStrictEqual(p.refs,["temp","bme.temp"]);
  assert.strictEqual(p.fn({temp:25,"bme.temp":10}),5);
  assert.strictEqual(D.parse("-(temp-1)/2").fn({temp:5}),-2);
  assert.strictEqual(D.parse("temp-hum").refs.length,2);
  assert.strictEqual(D.parse("temp/(hum-hum)").fn({temp:1,hum:3}),null);
  assert.strictEqual(D.parse("temp+lux").fn({temp:1,lux:null}),null);
  for(const bad of ["","temp +","(temp","3*4","temp ** 2","temp; x","__import__"]) assert.ok(!D.parse(bad).ok, bad);
});
ok("datasrc: derived columns from real + simulated readings, marked, CSV/JSON describe them", async ()=>{
  const res=await RS.build(["temp","=diff"],0,120,{fetchReal:async()=>[[0,20,50],[60,22,55],[120,null,60]],
    derived:[{key:"=diff",label:"Diff",unit:"°C",decimals:1,expr:"aht20.temp - 0.5*hum/10"}]});
  assert.deepStrictEqual(res.keys,["temp","=diff"]);
  assert.deepStrictEqual(res.rows.map(r=>r[2]),[17.5,19.3,19]);   // t92u: at 120 temp is missing, its 60 s old sample is still within max_skew (180 s)
  assert.ok(!res.simulated["=diff"]);
  assert.ok(RS.colName("=diff")==="calc_diff" && RS.colName("=page.diff")==="calc_page_diff");
  const csv=RS.toCSV(res,{from:0,to:120,pages:["P"]});
  assert.ok(csv.includes("# derived: calc_diff = aht20.temp - 0.5*hum/10 (°C)") && csv.includes(",calc_diff"), csv);
  const js=JSON.parse(RS.toJSON(res,{from:0,to:120})); const col=js.meta.columns.find(c=>c.key==="=diff");
  assert.ok(col.derived && col.unit==="°C" && js.rows[0].calc_diff===17.5);
  const sim=await RS.build(["=x"],0,600,{derived:[{key:"=x",expr:"lux*2"}]});
  assert.ok(sim.simulated["=x"] && sim.keys.length===1);   // t92u: no measured lux here → no rows (never filled-in values)
  assert.deepStrictEqual(RS.dedupe([{value:"=p.a"},{value:"hum"},{value:"temp"}]),["temp","hum","=p.a"]);
});
ok("wizard: derived readings join the values, keys follow labels, chart type and range round-trip", ()=>{
  const st=W.blank(); st.name="Diff page";
  st.derived.push({label:"Temp minus feels",unit:"°C",decimals:1,color:"#112233",expr:"aht20.temp - aht20.feels_like"});
  st.derived[0].key=W.derivedKey(st.derived[0].label, st.derived, st.derived[0]);
  assert.strictEqual(st.derived[0].key,"=temp_minus_feels");
  W.prune(st); assert.ok(st.values.includes("=temp_minus_feels"));
  assert.strictEqual(W.checkStep(st,2),null);
  st.charts[0].type="bar"; st.charts[0].range="1d"; st.charts[0].series.push({value:"=temp_minus_feels",color:"#112233"});
  st.tiles=["=temp_minus_feels"];
  assert.strictEqual(W.checkStep(st,5),null);
  const dev=W.toDevice(st,[]);
  assert.strictEqual(dev.source.kind,"real");
  assert.deepStrictEqual([dev.layout.charts[0].type,dev.layout.charts[0].range],["bar","1d"]);
  assert.strictEqual(dev.layout.derived[0].expr,"aht20.temp - aht20.feels_like");
  const back=W.fromDevice(dev); assert.strictEqual(back.derived[0].key,"=temp_minus_feels"); assert.strictEqual(back.charts[0].type,"bar");
  st.derived[0].expr="nosuch.x + 1"; assert.strictEqual(W.checkStep(st,2),"er_derived");
  st.derived[0].expr="temp +"; assert.strictEqual(W.checkStep(st,2),"er_derived");
  st.charts[0].type="pie"; st.derived[0].expr="temp"; assert.strictEqual(W.checkStep(st,4),"er_series");
  assert.strictEqual(W.derivedKey("x",[{key:"=x"}],null),"=x_2");
});
ok("static files: derive.js before datasrc.js and sensors.js, chart kinds in common.js", ()=>{
  const fs=require("fs"), path=require("path"), rd=f=>fs.readFileSync(path.join(__dirname,"..","static",f),"utf8");
  for(const f of ["page.html","home.html"]){ const h=rd(f); assert.ok(h.indexOf("derive.js")>0 && h.indexOf("derive.js")<h.indexOf("datasrc.js"), f); }
  const s=rd("sensors.html"); assert.ok(s.indexOf("derive.js")>0 && s.indexOf("derive.js")<s.indexOf("sensors.js\""));
  const c=rd("common.js"); assert.ok(c.includes('s.kind==="bar"') && c.includes('s.kind==="area"'));
});
(async()=>{ for(const [name,f] of tests){ await f(); n++; console.log("ok - "+name); } console.log(n+" t61u tests passed"); })().catch(e=>{ console.error(e); process.exit(1); });
