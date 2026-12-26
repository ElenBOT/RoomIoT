/* t45u: unit tests for static/filters.js maths (run: node tests/test_filters.js) */
const assert=require("assert");
const F=require("../static/filters.js"), T=F._t;
let n=0; const ok=(name,fn)=>{ fn(); n++; console.log("ok - "+name); };

ok("parseBound: blank = default side, inf spellings, numbers, invalid", ()=>{
  assert.strictEqual(T.parseBound("","lo"),-Infinity);
  assert.strictEqual(T.parseBound("  ","hi"),Infinity);
  for(const s of ["inf","+inf","INF","∞","+∞"]) assert.strictEqual(T.parseBound(s,"hi"),Infinity);
  for(const s of ["-inf","-∞"]) assert.strictEqual(T.parseBound(s,"lo"),-Infinity);
  assert.strictEqual(T.parseBound("28","lo"),28);
  assert.strictEqual(T.parseBound("-3.5","lo"),-3.5);
  assert.strictEqual(T.parseBound(".5","hi"),0.5);
  assert.strictEqual(T.parseBound("1e3","hi"),1000);
  for(const s of ["abc","1,5","--1","1.2.3"]) assert.ok(Number.isNaN(T.parseBound(s,"lo")),s);
});

const mk=(vals,t0=0,dt=60)=>vals.map((v,i)=>[t0+i*dt,v]);
ok("spans: one run = one span, edges half a step out, bounds are strict", ()=>{
  const pts=mk([1,5,6,7,5,1]);                    // 5 is on the lower bound → excluded
  const sp=T.computeSpans(pts,1,5,Infinity);
  assert.deepStrictEqual(sp,[[2*60-30,3*60+30]]);
  assert.deepStrictEqual(T.computeSpans(pts,1,4,Infinity),[[60-30,4*60+30]]);
});
ok("spans: two runs → two spans; -inf..inf covers everything; lo>=hi empty", ()=>{
  const pts=mk([9,1,9,9,1,9]);
  assert.strictEqual(T.computeSpans(pts,1,5,Infinity).length,3);
  const all=T.computeSpans(pts,1,-Infinity,Infinity);
  assert.deepStrictEqual(all,[[-30,5*60+30]]);
  assert.deepStrictEqual(T.computeSpans(pts,1,5,5),[]);
  assert.deepStrictEqual(T.computeSpans([],1,0,1),[]);
});
ok("spans: a data gap is NOT bridged (outage never counts as 'in range')", ()=>{
  const a=mk([9,9,9,9],0,60), b=mk([9,9,9,9],7200,60);
  const sp=T.computeSpans(a.concat(b),1,5,Infinity);
  assert.strictEqual(sp.length,2);
  const on=sp.reduce((s,x)=>s+x[1]-x[0],0);
  assert.strictEqual(on,2*4*60);                  // 2 runs × 4 samples × 60 s, nothing for the gap
  assert.deepStrictEqual(sp[0],[-30,3*60+30]);
});
ok("spans: coarse→fine seam (stitched overview) is bridged", ()=>{
  const fine=mk([9,9,9,9],0,20), coarse=mk([9,9,9],80+600,600);
  assert.strictEqual(T.computeSpans(fine.concat(coarse),1,5,Infinity).length,1);
});
ok("spans: NaN/missing values break a run", ()=>{
  assert.strictEqual(T.computeSpans(mk([9,NaN,9]),1,5,Infinity).length,2);
});
ok("windowStats: clipped to window, % of window, count of overlapping spans", ()=>{
  const sp=[[0,100],[200,300],[500,600]];
  const s=T.windowStats(sp,50,250);               // 50 s + 50 s of 200 s, 2 segments
  assert.strictEqual(s.on_s,100); assert.strictEqual(s.ratio,0.5); assert.strictEqual(s.n,2);
  const z=T.windowStats(sp,300,500);
  assert.strictEqual(z.on_s,0); assert.strictEqual(z.n,0);
  assert.strictEqual(T.windowStats(sp,10,10).ratio,0);
});
ok("chipText: label+stats, label only, stats only, nothing at all", ()=>{
  const st={on_s:3600*5.3,ratio:0.224,n:3};
  const r=o=>Object.assign({label:"",showH:false,showP:false,showN:false},o);
  assert.strictEqual(T.chipText(r({label:"🥵",showH:true,showP:true}),st),"🥵 5.3h - 22%");
  assert.strictEqual(T.chipText(r({label:"🥵",showH:true,showP:true,showN:true}),st),"🥵 5.3h - 22% - 3x");
  assert.strictEqual(T.chipText(r({label:"🥵"}),st),"🥵");
  assert.strictEqual(T.chipText(r({showH:true}),st),"5.3h");
  assert.strictEqual(T.chipText(r({showN:true}),st),"3x");
  assert.strictEqual(T.chipText(r({}),st),"");
  assert.strictEqual(T.chipText(r({label:"   "}),st),"");
});
ok("seeded rules (t51u): named rules, duration written in the text, chart targets", ()=>{
  const [f,m,d]=T.seeds("temp");
  assert.strictEqual(f.name,"Feels too hot"); assert.strictEqual(f.expr,"MERGE_GAP = 10min\nduration(feels_like > 28) >= 10min");
  assert.strictEqual(f.label,"🥵"); assert.deepStrictEqual(f.targets,["temp","hum"]);
  assert.ok(f.showH&&f.showP&&!f.showN&&f.on);
  assert.ok(!m.on && /if duration\(muggy\) >= 5min:/.test(m.expr));
  assert.ok(!d.on && /delta\(temp, 1min\) < -0.5/.test(d.expr));
  assert.strictEqual(T.seeds("temp").length,3);
  const [e]=T.seeds("air");
  assert.strictEqual(e.name,"eCO₂ too high"); assert.strictEqual(e.expr,"MERGE_GAP = 5min\nduration(eco2 > 1000) >= 5min");
  assert.deepStrictEqual(e.targets,["eco2"]);
  assert.strictEqual(e.label,""); assert.ok(!e.showH&&!e.showP&&!e.showN&&e.on);
  assert.strictEqual(T.seeds("light").length,0);
  for(const r of T.seeds("temp").concat(T.seeds("air"))) assert.ok(!("minDur" in r) && !("gapMin" in r));
});
ok("t51u: the min-duration / merge-gap helpers are gone", ()=>{
  for(const k of ["refineSpans","ruleSpans","predSpans","sampleGaps","clampMin","DEF_MIN","DEF_GAP","AC_LANG_SRC","acLangRule"]) assert.ok(!(k in T), k);
  assert.deepStrictEqual(T.computeSpansPred(mk([9,9,1,9]),r=>r[1]>5),[[-30,90],[150,210]]);
});
console.log(n+" filter tests passed");
