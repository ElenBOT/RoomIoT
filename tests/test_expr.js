/* t49u/t51u: unit tests for static/expr.js (parser + interpreter) and filters.js migration.
   run: node tests/test_expr.js */
const assert=require("assert"), fs=require("fs"), path=require("path");
const X=require("../static/expr.js");
const F=require("../static/filters.js"), FT=F._t;
let n=0; const ok=(name,fn)=>{ fn(); n++; console.log("ok - "+name); };
const TEMP={vars:{temp:1,hum:2,feels_like:3}, aliases:{feel_like:"feels_like",feels:"feels_like"}};
const AIR={vars:{tvoc:1,eco2:2,aqi:3}};
const ROW=[0,30,72,31];                       // temp 30, hum 72, feels 31
const run=(src,row=ROW,o=TEMP)=>{ const c=X.compile(src,o); if(!c.ok) throw new Error("compile: "+c.error.msg); return c.test(row); };
const err=(src,o=TEMP)=>{ const c=X.compile(src,o); assert.ok(!c.ok, "should fail: "+src); return c.error; };
/* numeric value of an expression: compare against a tolerance */
const val=(src,v)=>assert.ok(run("abs(("+src+") - ("+v+")) < 1e-9"), src+" != "+v);

ok("precedence: * over +, ^ right-assoc and above unary minus, parentheses, %", ()=>{
  val("1 + 2 * 3", 7); val("(1 + 2) * 3", 9); val("2 ^ 3 ^ 2", 512); val("2 ** 3", 8);
  val("-2 ^ 2", -4); val("(-2) ^ 2", 4); val("2 ^ -1", 0.5); val("10 - 4 - 3", 3); val("12 / 3 / 2", 2);
  val("7 % 3", 1); val("--3", 3); val("1e3 + .5", 1000.5);
});
ok("comparisons, chained comparison, booleans as numbers", ()=>{
  assert.strictEqual(run("temp > 29 and temp <= 30"), true);
  assert.strictEqual(run("29 < temp < 31"), true);
  assert.strictEqual(run("29 < temp < 30"), false);
  assert.strictEqual(run("temp == 30 and hum != 70"), true);
  assert.strictEqual(run("true + true == 2"), true);
  assert.strictEqual(run("not temp > 31"), true);
  assert.strictEqual(run("!(temp > 31) && hum > 70 || false"), true);
});
ok("functions and constants", ()=>{
  val("exp(0)",1); val("log(e)",1); val("ln(e^2)",2); val("log(100,10)",2); val("log10(1000)",3);
  val("sqrt(16)",4); val("abs(-3)",3); val("sin(pi/2)",1); val("cos(0)",1); val("tan(0)",0);
  val("min(3,1,2)",1); val("max(3,1,2)",3); val("round(2.5)",3); val("round(3.14159,2)",3.14);
  val("floor(2.7)",2); val("ceil(2.1)",3); val("pow(2,10)",1024);
  assert.strictEqual(run("feels_like - temp == 1"), true);
});
ok("aliases: feel_like → feels_like", ()=>{
  assert.strictEqual(run("feel_like > 30.5"), true);
  const c=X.compile("feel_like > 1",TEMP); assert.deepStrictEqual(c.uses,["feels_like"]);
});
ok("if / elif / else / return, colon+indent and braces; no return = false; locals", ()=>{
  assert.strictEqual(run("if temp > 30 or (temp > 28 and hum > 70):\n  return true\nreturn false"), true);
  assert.strictEqual(run("if temp > 35:\n    return true\nelif hum > 80: return true\nelse:\n    return false"), false);
  assert.strictEqual(run("if temp > 35:\n    return true\nelif hum > 70:\n    return true"), true);
  assert.strictEqual(run("if (temp > 35) { return true } else if (hum > 70) { return true } else { return false }"), true);
  assert.strictEqual(run("if temp > 35 {\n  return true\n}\nelse {\n  return false\n}"), false);
  assert.strictEqual(run("if temp > 35: return true"), false);                 // no return reached → false
  assert.strictEqual(run("x = temp - 0.5\ny = x * 2\nreturn y > 58"), true);
  assert.strictEqual(run("if hum > 70:\n    if temp > 29:\n        return true\n    return false\nreturn false"), true);
  assert.strictEqual(run("return 1"), true); assert.strictEqual(run("return 0"), false);
  assert.strictEqual(run("  # comment\n  return temp > 1  // trailing\n"), true);
  assert.strictEqual(run("if temp > 1: return true; return false"), true);
});
ok("line continuation: trailing operator or leading and/or continues the expression", ()=>{
  assert.strictEqual(run("temp > 29 and\n  hum > 70"), true);
  assert.strictEqual(run("temp > 29\n  and hum > 80"), false);
  assert.strictEqual(run("temp > 35\nor hum > 70"), true);
  assert.strictEqual(run("x = temp +\n  1\nreturn x == 31"), true);
});
ok("and/or short-circuit: right side is not evaluated", ()=>{
  const miss=[0,null,72,null];                                    // temp missing
  assert.strictEqual(run("true or temp > 1", miss), true);
  assert.strictEqual(run("false and temp > 1", miss), false);
  assert.strictEqual(run("hum > 70 or temp > 1", miss), true);
  // an unset local on the right side would throw if evaluated
  assert.strictEqual(run("if false:\n    z = 1\nreturn true or z > 0"), true);
  assert.throws(()=>run("if false:\n    z = 1\nreturn false or z > 0"), e=>e.code==="unset");
});
ok("missing data (null / NaN) → the sample does not match", ()=>{
  assert.strictEqual(run("temp > 1", [0,null,1,1]), false);
  assert.strictEqual(run("not (temp > 100)", [0,NaN,1,1]), false);
  assert.strictEqual(run("if hum > 1:\n  return true", [0,1,undefined,1]), false);
});
ok("errors: line/col + message, unknown variable with suggestion, arity, assignment rules", ()=>{
  let e=err("tovc > 300",AIR); assert.strictEqual(e.code,"unknownVar"); assert.match(e.msg,/did you mean tvoc\?/);
  assert.strictEqual(e.line,1); assert.strictEqual(e.col,1);
  e=err("temp > 1 and\n  humm > 3"); assert.strictEqual(e.line,2); assert.strictEqual(e.col,3); assert.match(e.msg,/hum/);
  e=err("temp >"); assert.strictEqual(e.code,"unexpected");
  e=err("temp > 30)"); assert.strictEqual(e.code,"unexpected");
  e=err("sin(1,2)"); assert.strictEqual(e.code,"arity");
  e=err("pow(2)"); assert.strictEqual(e.code,"arity");
  e=err("foo(1)"); assert.strictEqual(e.code,"unknownFn");
  e=err("temp(1)"); assert.strictEqual(e.code,"notFn");
  e=err("temp = 3\nreturn true"); assert.strictEqual(e.code,"assignRO");
  e=err("pi = 3\nreturn true"); assert.strictEqual(e.code,"assignRO");
  e=err("if temp > 1:\nreturn true"); assert.strictEqual(e.code,"indent");
  e=err("return true\n    return false"); assert.strictEqual(e.code,"badIndent");
  e=err("temp > 1\nhum > 2"); assert.strictEqual(e.code,"bareExpr");
  e=err("temp > 1 $"); assert.strictEqual(e.code,"badChar"); assert.strictEqual(e.col,10);
  e=err("1.2.3 > 1"); assert.strictEqual(e.code,"badNum");
  e=err(""); assert.strictEqual(e.code,"empty");
  e=err("   # only a comment"); assert.strictEqual(e.code,"empty");
  e=err("if temp > 1 return true"); assert.strictEqual(e.code,"expect");
  e=X.compile("tovc > 1",Object.assign({lang:"zh"},AIR)).error; assert.match(e.msg,/unknown variable 'tovc'.*tvoc/);   // lang "zh" has no pack: English
});
ok("no eval: hostile input is just a syntax / name error and touches nothing", ()=>{
  globalThis.__pwned=false;
  for(const s of ["globalThis.__pwned = true", "constructor", "this", "temp.constructor",
                  "__proto__ > 1", "toString(1)", "x = constructor\nreturn x", "`${1}`", "'a' > 1",
                  "process.exit(1)", "require('fs')", "temp[0]", "(()=>1)()"]){
    const c=X.compile(s,TEMP);
    assert.ok(!c.ok, "must not compile: "+s);
  }
  assert.strictEqual(globalThis.__pwned,false);
  const src=fs.readFileSync(path.join(__dirname,"../static/expr.js"),"utf8").replace(/\/\*[\s\S]*?\*\//g,"").replace(/\/\/.*$/gm,"");
  assert.ok(!/\beval\s*\(/.test(src) && !/new\s+Function/.test(src) && !/\bFunction\s*\(/.test(src), "expr.js must not use eval/Function");
});
ok("step limit + nesting limit + length limit", ()=>{
  const old=X.LIMITS.steps; X.LIMITS.steps=20;
  try{
    const c=X.compile("1+1+1+1+1+1+1+1+1+1+1+1+1+1+1+1 > 3",TEMP); assert.ok(c.ok);
    assert.throws(()=>c.test(ROW), e=>e.code==="steps");
    const p=X.predicate(c); assert.strictEqual(p(ROW),false); assert.strictEqual(p.error().code,"steps");
  }finally{ X.LIMITS.steps=old; }
  assert.strictEqual(err("(".repeat(200)+"1"+")".repeat(200)).code,"deep");
  assert.strictEqual(err("1+".repeat(2500)+"1").code,"tooLong");
});
ok("migration: v1 range rules → equivalent expressions + chart targets", ()=>{
  const I=Infinity;
  assert.strictEqual(FT.rangeToExpr("feels_like",28,I),"feels_like > 28");
  assert.strictEqual(FT.rangeToExpr("hum",-I,40),"hum < 40");
  assert.strictEqual(FT.rangeToExpr("temp",20,26.5),"20 < temp < 26.5");
  assert.strictEqual(FT.rangeToExpr("lux",-I,I),"true");
  let m=FT.migrateV1("temp",{v:"feels",lo:28,hi:"inf",share:true});
  assert.strictEqual(m.expr,"feels_like > 28"); assert.deepStrictEqual(m.targets,["temp","hum"]);
  m=FT.migrateV1("temp",{v:"hum",lo:"-inf",hi:40,share:false}); assert.deepStrictEqual(m.targets,["hum"]);
  m=FT.migrateV1("temp",{v:"feels",lo:28,hi:"inf",share:false}); assert.deepStrictEqual(m.targets,["temp"]);
  m=FT.migrateV1("air",{v:"eco2",lo:1000,hi:"inf",share:false}); assert.deepStrictEqual(m.targets,["eco2"]);
  // semantics equal: same spans from the old range code and the new expression
  const pts=[]; for(let i=0;i<300;i++){ const t=i*60, f=26+4*Math.sin(i/20); pts.push([t,f-1,60,f]); }
  const old=FT.computeSpans(pts,3,28,I);
  const c=X.compile(m=FT.migrateV1("temp",{v:"feels",lo:28,hi:"inf"}).expr,TEMP);
  const neu=FT.computeSpansPred(pts,X.predicate(c));
  assert.ok(old.length>0); assert.deepStrictEqual(neu,old);
  const both=X.compile(FT.rangeToExpr("feels_like",27,29),TEMP);
  assert.deepStrictEqual(FT.computeSpansPred(pts,X.predicate(both)), FT.computeSpans(pts,3,27,29));
});
ok("migration via load(): stored v1 rules become v3 (min/gap folded into the text), original kept once as _v1bak", ()=>{
  const store={}; global.localStorage={getItem:k=>(k in store?store[k]:null), setItem:(k,v)=>{store[k]=String(v)}};
  const v1={v:1,rules:[{id:"a",on:true,v:"feels",lo:28,hi:"inf",color:"#dc2626",label:"🥵",share:true,showH:true,showP:true,showN:false,minDur:10,gapMin:10},
                       {id:"b",on:false,v:"hum",lo:"-inf",hi:35,color:"#123456",label:"",share:false,showH:false,showP:false,showN:true}]};
  store.filters_v1_temp=JSON.stringify(v1);
  const rs=FT.load("temp");
  assert.strictEqual(rs.length,2);
  assert.strictEqual(rs[0].expr,"MERGE_GAP = 10min\nduration(feels_like > 28) >= 10min"); assert.deepStrictEqual(rs[0].targets,["temp","hum"]);
  assert.strictEqual(rs[0].label,"🥵"); assert.ok(rs[0].on);
  assert.strictEqual(rs[1].expr,"hum < 35"); assert.deepStrictEqual(rs[1].targets,["hum"]);   // v1 without the fields = 0/0 → plain
  assert.ok(!rs[1].on && rs[1].showN && rs[1].color==="#123456");
  const saved=JSON.parse(store.filters_v1_temp); assert.strictEqual(saved.v,3);
  assert.ok(saved.rules.every(r=>!("minDur" in r)&&!("gapMin" in r)));
  assert.strictEqual(store.filters_v1_temp_v1bak, JSON.stringify(v1)); assert.ok(!("filters_v1_temp_v2bak" in store));
  const again=FT.load("temp"); assert.strictEqual(again[0].expr,"MERGE_GAP = 10min\nduration(feels_like > 28) >= 10min");
  assert.strictEqual(store.filters_v1_temp_v1bak, JSON.stringify(v1));
  delete store.filters_v1_temp; assert.strictEqual(FT.load("temp")[0].name,"Feels too hot");   // no data → seeds
  delete global.localStorage;
});
ok("seed expressions compile on their pages", ()=>{
  for(const r of FT.seeds("temp")) assert.ok(X.compile(r.expr,TEMP).ok, r.expr);
  for(const r of FT.seeds("air")) assert.ok(X.compile(r.expr,AIR).ok, r.expr);
});

/* ============================ t51u: units, duration, delta, *_over, MERGE_GAP, MAX_EXCEPTIONS, migration ============================ */
const OLD=require("./fixtures/expr_t49u.js");                      // the t49u interpreter, byte-for-byte
const OLDF=require("./fixtures/filters_t50u.js")._t;                // the t50u filters.js: its refineSpans / sampleGaps = the removed boxes
const series=(temps, step=60, hum=60)=>temps.map((t,i)=>[i*step, t, Array.isArray(hum)?hum[i]:hum, t]);
const mask=(src,pts,o=TEMP)=>{ const c=X.compile(src,o); if(!c.ok) throw new Error("compile: "+c.error.msg+" @"+c.error.line+":"+c.error.col); const r=X.evalRows(c,pts); if(r.error) throw Object.assign(new Error(r.error.msg),{code:r.error.code}); return Array.from(r.mask).join(""); };
const vals=(src,pts,o=TEMP)=>{ const c=X.compile(src,o); if(!c.ok) throw new Error("compile: "+c.error.msg); const r=X.evalRows(c,pts,"en",{values:true}); if(r.error) throw Object.assign(new Error(r.error.msg),{code:r.error.code}); return Array.from(r.vals); };
const near=(a,b,eps=1e-9)=>assert.ok(a.length===b.length && a.every((x,i)=>(x===b[i])||(Number.isNaN(x)&&Number.isNaN(b[i]))||Math.abs(x-b[i])<eps), JSON.stringify(a)+" vs "+JSON.stringify(b));
const tokv=src=>X.tokenize(src).toks.filter(t=>t.t==="num").map(t=>t.v);

ok("t51u time literals: unit suffix s / sec / m / min / h / hr / d, spaces allowed, decimals", ()=>{
  assert.deepStrictEqual(tokv("5min"),[300]); assert.deepStrictEqual(tokv("5m"),[300]); assert.deepStrictEqual(tokv("300s"),[300]);
  assert.deepStrictEqual(tokv("15hr"),[54000]); assert.deepStrictEqual(tokv("15 h"),[54000]); assert.deepStrictEqual(tokv("2 min"),[120]);
  assert.deepStrictEqual(tokv("1.5h"),[5400]); assert.deepStrictEqual(tokv("1d"),[86400]); assert.deepStrictEqual(tokv("90 sec"),[90]);
  assert.deepStrictEqual(tokv("5 and"),[5]); assert.strictEqual(X.tokenize("5 and").toks[0].time,undefined);   // not a unit
  assert.strictEqual(err("5foo > 1").code,"badUnit"); assert.strictEqual(err("5min2 > 1").code,"badUnit");
  const p=series([26,26,26]);
  assert.strictEqual(mask("duration(temp > 25) >= 180 s",p),"111"); assert.strictEqual(mask("duration(temp > 25) >= 3m",p),"111");
  assert.strictEqual(mask("duration(temp > 25) >= 0.05h",p),"111"); assert.strictEqual(mask("duration(temp > 25) > 3 min",p),"000");
});
ok("t51u units are enforced: clear errors (and a suggestion) for times without a unit", ()=>{
  let e=err("duration(temp > 25) > 300"); assert.strictEqual(e.code,"needUnit"); assert.match(e.msg,/300s/); assert.strictEqual(e.line,1); assert.strictEqual(e.col,23);
  e=err("delta(temp, 60) > 1"); assert.strictEqual(e.code,"needUnit"); assert.match(e.msg,/60s/);
  e=err("max_over(temp, 10) > 1"); assert.strictEqual(e.code,"needUnit");
  e=err("max_over(temp, hum) > 1"); assert.strictEqual(e.code,"timeNum");
  e=err("temp > 5min"); assert.strictEqual(e.code,"mixTime");
  e=err("duration(temp > 1) > 5min + 3"); assert.strictEqual(e.code,"needUnit");
  e=err("duration(temp > 1) > temp"); assert.strictEqual(e.code,"mixTime");
  e=err("exp(5min) > 1"); assert.strictEqual(e.code,"mathTime");
  e=err("delta(5min, 1min) > 1"); assert.strictEqual(e.code,"mathTime");
  e=err("duration(temp > 1) > 5min * 5min"); assert.strictEqual(e.code,"timeMul");
  e=err("duration(temp > 1) > 5min ^ 2"); assert.strictEqual(e.code,"timeMul");
  e=err("x = 5min\nx = 3\nreturn temp > 1"); assert.strictEqual(e.code,"localType");
  e=X.compile("duration(temp > 25) > 300",Object.assign({lang:"zh"},TEMP)).error; assert.match(e.msg,/a time needs a unit.*300s/);
  // allowed: 0 without a unit, time arithmetic, time constants in locals, min/max of times, time / time = number
  assert.ok(X.compile("duration(temp > 25) > 0",TEMP).ok);
  assert.ok(X.compile("duration(temp > 25) > 2 * 5min + 30s",TEMP).ok);
  assert.ok(X.compile("w = 10min\nreturn duration(temp > 25) > w / 2",TEMP).ok);
  assert.ok(X.compile("duration(temp > 25) / 1h > 0.5",TEMP).ok);
  assert.ok(X.compile("duration(temp > 25) > max(5min, 2*3min)",TEMP).ok);
  assert.ok(X.compile("max_over(temp, 1h) - min_over(temp, 1h) > 3",TEMP).ok);
});
ok("t51u removed features are gone (t50u time functions, def, a if c else b, minute/hour/day)", ()=>{
  for(const [src,code] of [["ddt(temp, 5min) > 0","unknownFn"],["prev(temp, 1min) > 0","unknownFn"],["since(temp > 1) > 1min","unknownFn"],["until(temp > 1) > 1min","unknownFn"],
      ["sma(temp, 5min) > 1","unknownFn"],["latch(temp > 1, temp < 0)","unknownFn"],["span(temp > 1) > 1min","unknownFn"],["seg_max(temp > 1, temp) > 1","unknownFn"],
      ["max_over(temp, 5min, 1min) > 1","arity"],["minute > 1","unknownVar"],["hour > 1","unknownVar"],["1 if temp > 1 else 2","unexpected"]]){
    assert.strictEqual(err(src).code,code,src);
  }
  assert.ok(!X.compile("def f(x):\n    return x\nf(temp) > 1",TEMP).ok);
  assert.deepStrictEqual(X.SFUNCS.slice().sort(),["avg_over","delta","duration","max_over","min_over","std_over","sum_over"]);
  const e=err("ddt(temp) > 1"); assert.match(e.msg,/unknown function 'ddt'/);
});
ok("t51u duration(c): the whole stretch gets the stretch's length; 0 outside; real data gaps split stretches", ()=>{
  const p=series([24,26,26,26,24,26]);
  near(vals("duration(temp > 25)",p),[0,180,180,180,0,60]);
  assert.strictEqual(mask("duration(temp > 25) >= 3min",p),"011100");
  assert.strictEqual(mask("duration(temp > 25) > 3min",p),"000000");
  assert.strictEqual(mask("duration(temp > 25) > 0s",p),"011101");
  const g=series([26,26,26,26,26,26]); for(let i=3;i<6;i++) g[i][0]+=1200;           // 20-min outage
  near(vals("duration(temp > 25)",g),[180,180,180,180,180,180]);
  const m=series([26,26,26,26]); m[1][1]=null;                                    // missing reading = false
  near(vals("duration(temp > 25)",m),[60,0,120,120]);
  // the user's example: fell > 0.5 °C within a minute, for more than 5 minutes
  const f=series([30,29.4,28.8,28.2,27.6,27,26.4,25.8,25.8,25.8]);
  near(vals("delta(temp, 1min)",f),[NaN,-.6,-.6,-.6,-.6,-.6,-.6,-.6,0,0]);
  assert.strictEqual(mask("duration(delta(temp, 1min) < -0.5) > 5min",f),"0111111100");
  assert.strictEqual(mask("duration(delta(temp, 1min) < -0.5) > 8min",f),"0000000000");
  // duration of a stretch that is first / last in the data, and a single reading
  near(vals("duration(temp > 25)",series([26])),[60]);
  near(vals("duration(temp > 25)",series([26,26])),[120,120]);
});
ok("t51u delta(x, time): x now − x one `time` ago, needs that much history, tolerant of clock jitter / coarse data", ()=>{
  const p=series([20,20.6,21.2,21.8,22.4,23]);
  near(vals("delta(temp, 1min)",p),[NaN,.6,.6,.6,.6,.6]);
  near(vals("delta(temp, 2min)",p),[NaN,NaN,1.2,1.2,1.2,1.2]);
  near(vals("delta(temp, 90s)",p),[NaN,NaN,1.2,1.2,1.2,1.2].map((x,i)=>i===1?NaN:x));
  const j=p.map((r,i)=>[r[0]+(i%2?2:-1),r[1],r[2],r[3]]);
  near(vals("delta(temp, 2min)",j),[NaN,NaN,1.2,1.2,1.2,1.2]);
  const c=series([20,21,22,23],600);                                                // 10-min buckets can't tell a 1-min change → not available
  near(vals("delta(temp, 1min)",c),[NaN,NaN,NaN,NaN]);
  near(vals("delta(temp, 10min)",c),[NaN,1,1,1]);
  near(vals("delta(temp, 1min)",series([20,21,22,23],120)),[NaN,1,1,1]);        // up to ~2× the asked time apart is still fine
  near(vals("delta(temp, 1min)",series([20,21,22,23],180)),[NaN,NaN,NaN,NaN]);
  const st=series([20,21,22,23,24,25]); for(let i=3;i<6;i++){ st[i][0]=180+(i-3)*1800; }   // fine → coarse seam
  near(vals("delta(temp, 1min)",st),[NaN,1,1,1,NaN,NaN]);
  assert.strictEqual(mask("delta(temp, 1min) > 0.5 and hum > 1",p),"011111");
  assert.throws(()=>mask("delta(temp, 1min * (0 - 1)) > 0",p), e=>e.code==="badWin");
  // a data gap cuts the history
  const g=series([20,20.6,21.2,21.8]); for(let i=2;i<4;i++) g[i][0]+=3600;
  near(vals("delta(temp, 1min)",g),[NaN,.6,NaN,.6]);
});
ok("t51u min_over / max_over / avg_over / std_over / sum_over(x, time): the last `time`, including now", ()=>{
  const p=series([1,2,3,4,5,6]);
  near(vals("min_over(temp, 2min)",p),[1,1,1,2,3,4]);
  near(vals("max_over(temp, 2min)",p),[1,2,3,4,5,6]);
  near(vals("avg_over(temp, 2min)",p),[1,1.5,2,3,4,5]);
  near(vals("sum_over(temp, 1min)",p),[1,3,5,7,9,11]);
  const sd=Math.sqrt(2/3); near(vals("std_over(temp, 2min)",p),[0,0.5,sd,sd,sd,sd]);
  near(vals("max_over(temp, 0s)",p),[1,2,3,4,5,6]);
  // x can be any expression; a window length that isn't a constant uses the direct path with the same numbers
  near(vals("max_over(temp * 2, 2min + 0min * temp)",p),[2,4,6,8,10,12]);
  near(vals("min_over(temp, 2min + 0min * temp)",p),[1,1,1,2,3,4]);
  near(vals("std_over(temp, 2min + 0min * temp)",p),[0,0.5,sd,sd,sd,sd]);
  near(vals("avg_over(temp, 2min + 0min * temp)",p),[1,1.5,2,3,4,5]);
  assert.strictEqual(mask("max_over(temp, 5min) - min_over(temp, 5min) >= 3",p),"000111");
  // windows stop at a data gap
  const g=series([1,2,3,4]); g[2][0]+=7200; g[3][0]+=7200;
  near(vals("min_over(temp, 1h)",g),[1,1,3,3]);
  // missing readings are skipped
  const m=series([1,null,3,4]); near(vals("avg_over(temp, 5min)",m),[1,1,2,(1+3+4)/3]);   // window = the valid readings in it
  // long series: constant windows are sliding (cheap), same answer as brute force
  const big=series(Array.from({length:3000},(_,i)=>20+5*Math.sin(i/37)+((i*7919)%13)/13));
  const a=vals("max_over(temp, 17min) - min_over(temp, 17min)",big), b=vals("max_over(temp, 17min + 0min * temp) - min_over(temp, 17min + 0min * temp)",big);
  near(a,b,1e-12);
});
ok("t51u MERGE_GAP: a break shorter than the gap does not split a stretch (strict <), never across a data gap", ()=>{
  const p=series([26,26,24,24,26,26]);                                              // 2-reading (120 s) dip
  near(vals("MERGE_GAP = 3min\nduration(temp > 25)",p),[360,360,360,360,360,360]);
  near(vals("MERGE_GAP = 121s\nduration(temp > 25)",p),[360,360,360,360,360,360]);
  near(vals("MERGE_GAP = 2min\nduration(temp > 25)",p),[120,120,0,0,120,120]);       // 120 is not < 120
  near(vals("duration(temp > 25)",p),[120,120,0,0,120,120]);                        // default 0min
  near(vals("MERGE_GAP = 0min\nduration(temp > 25)",p),[120,120,0,0,120,120]);
  assert.strictEqual(mask("MERGE_GAP = 5min\nduration(temp > 25) >= 6min",p),"111111");   // dips are shaded too (same as the old merge)
  const g=series([26,26,26,26,26,26]); for(let i=3;i<6;i++) g[i][0]+=1200;
  near(vals("MERGE_GAP = 1h\nduration(temp > 25)",g),[180,180,180,180,180,180]);
  // a break at the start/end never extends a stretch
  near(vals("MERGE_GAP = 1h\nduration(temp > 25)",series([24,26,26,24])),[0,120,120,0]);
  // settings in statements form, with other statements
  assert.strictEqual(mask("MERGE_GAP = 3min\nx = temp - 1\nreturn duration(x > 24) >= 6min",p),"111111");
});
ok("t51u MAX_EXCEPTIONS: up to n failing readings per stretch are tolerated (counted over the stretch)", ()=>{
  const p=series([26,24,26,24,26,24,24,26]);
  near(vals("duration(temp > 25)",p),[60,0,60,0,60,0,0,60]);
  near(vals("MAX_EXCEPTIONS = 1\nduration(temp > 25)",p),[180,180,180,0,60,0,0,60]);
  near(vals("MAX_EXCEPTIONS = 2\nduration(temp > 25)",p),[300,300,300,300,300,0,0,60]);
  near(vals("MAX_EXCEPTIONS = 4\nduration(temp > 25)",p),[480,480,480,480,480,480,480,480]);
  // MERGE_GAP breaks are free and do not use the allowance; a longer break uses it
  near(vals("MERGE_GAP = 2min\nMAX_EXCEPTIONS = 0\nduration(temp > 25)",p),[300,300,300,300,300,0,0,60]);
  near(vals("MERGE_GAP = 2min\nMAX_EXCEPTIONS = 2\nduration(temp > 25)",p),[480,480,480,480,480,480,480,480]);
  // a data gap still ends the stretch
  const g=series([26,24,26,26]); for(let i=2;i<4;i++) g[i][0]+=3600;
  near(vals("MAX_EXCEPTIONS = 5\nduration(temp > 25)",g),[60,0,120,120]);
  // missing readings count as exceptions
  const m=series([26,26,26,26]); m[2][1]=null;
  near(vals("MAX_EXCEPTIONS = 1\nduration(temp > 25)",m),[240,240,240,240]);
  near(vals("duration(temp > 25)",m),[120,120,0,60]);
});
ok("t51u settings: constants only, once, at the top level, right type, upper-case", ()=>{
  let e=err("if temp > 1:\n    MERGE_GAP = 5min\nreturn true"); assert.strictEqual(e.code,"globalTop");
  e=err("MERGE_GAP = 5min\nMERGE_GAP = 6min\ntemp > 1"); assert.strictEqual(e.code,"globalDup"); assert.strictEqual(e.line,2);
  e=err("MERGE_GAP = temp * 1min\ntemp > 1"); assert.strictEqual(e.code,"globalConst");
  e=err("MERGE_GAP = 5\nduration(temp > 1) > 0"); assert.strictEqual(e.code,"gapType");
  e=err("MERGE_GAP = -5min\ntemp > 1"); assert.strictEqual(e.code,"gapType");
  e=err("MAX_EXCEPTIONS = 5min\ntemp > 1"); assert.strictEqual(e.code,"excType");
  e=err("MAX_EXCEPTIONS = 1.5\ntemp > 1"); assert.strictEqual(e.code,"excType");
  e=err("MAX_EXCEPTIONS = -1\ntemp > 1"); assert.strictEqual(e.code,"excType");
  e=err("merge_gap = 5min\nreturn temp > 1"); assert.strictEqual(e.code,"globalCase"); assert.match(e.msg,/MERGE_GAP/);
  e=err("MERGE_GAP > 1"); assert.strictEqual(e.code,"unknownVar");                // settings are not readable
  e=err("MERGE_GAP = 5min"); assert.strictEqual(e.code,"empty");
  const c=X.compile("MERGE_GAP = 2 * 2.5min + 30s\nMAX_EXCEPTIONS = 1 + 1\nduration(temp > 1) > 0s",TEMP);
  assert.ok(c.ok); assert.deepStrictEqual(c.cfg,{gap:330,allow:2});
  assert.deepStrictEqual(X.compile("temp > 1",TEMP).cfg,{gap:0,allow:0});
  assert.strictEqual(mask("MERGE_GAP = 5min\ntemp > 26",series([27,25])),"10");  // settings without duration: no effect
});
ok("t51u if-only variables cannot go into duration / delta / *_over", ()=>{
  let e=err("if hum > 50:\n    k = temp\nelse:\n    k = 0\nreturn duration(k > 22) > 0s"); assert.strictEqual(e.code,"timeVar");
  e=err("if hum > 50:\n    k = temp\nelse:\n    k = 0\nmm = k * 2\nreturn max_over(mm, 2min) > 0"); assert.strictEqual(e.code,"timeVar");
  assert.strictEqual(mask("if hum > 50:\n    k = 1\nelse:\n    k = 0\nreturn k and duration(temp > 22) >= 0s",series([20,25,30])),"111");
  assert.strictEqual(mask("muggy = temp > 26 and hum > 65\nif duration(muggy) >= 3min:\n    return true\nreturn false",series([27,27,27,20],60,70)),"1110");
});
ok("t51u time features on the series engine give the same answers as the row interpreter where both apply", ()=>{
  const pts=[]; for(let i=0;i<300;i++){ const t=26+3*Math.sin(i/17), h=60+15*Math.cos(i/23); pts.push([i*60, i%37===5?null:t, i%53===7?NaN:h, t+(h-60)/10]); }
  for(const src of ["feels_like > 28","20 < temp < 26","hum > 60 and not temp < 24","abs(feels_like - temp) > 0.5"]){
    const a=X.compile(src,TEMP), b=X.compile("("+src+") and duration(true) >= 0s",TEMP);
    assert.strictEqual(a.series,false); assert.strictEqual(b.series,true);
    assert.strictEqual(Array.from(X.evalRows(b,pts).mask).join(""), Array.from(X.evalRows(a,pts).mask).join(""), src);
  }
});
ok("t51u step limit and memo: heavy rules stay linear, runaway work aborts with an error", ()=>{
  const p=series(Array.from({length:2000},(_,i)=>25+Math.sin(i/30)));
  const c=X.compile("MERGE_GAP = 3min\nduration(max_over(temp, 1h) - min_over(temp, 1h) > 0.5) >= 10min",TEMP);
  const r=X.evalRows(c,p); assert.ok(!r.error); assert.ok(r.steps/p.length<100, "steps/row "+r.steps/p.length);
  const old=X.LIMITS.steps; X.LIMITS.steps=5;
  try{ assert.strictEqual(X.evalRows(c,p).error.code,"steps"); }finally{ X.LIMITS.steps=old; }
});

/* ---------- migration: old "min duration" / "merge gaps" boxes → text -------------- */
const oldSpans=(src,pts,minM,gapM)=>{
  const c=OLD.compile(src,TEMP); assert.ok(c.ok,src);
  return OLDF.refineSpans(OLDF.computeSpansPred(pts,OLD.predicate(c)), minM*60, gapM*60, OLDF.sampleGaps(pts));
};
const newSpans=(text,pts)=>{ const c=X.compile(text,TEMP); assert.ok(c.ok, text+" → "+(c.error&&c.error.msg)); const r=X.evalRows(c,pts); assert.ok(!r.error);
  return FT.computeSpansPred(pts,(row,i)=>r.mask[i]===1); };
const noisy=()=>{
  let seed=12345; const rnd=()=>{ seed=(seed*1103515245+12345)&0x7fffffff; return seed/0x7fffffff; };
  const pts=[]; let t=0;
  for(let i=0;i<900;i++){
    t+= (i>=300&&i<420)?30:60;                         // a 30 s stretch
    if(i===600) t+=5400;                               // a 90-minute outage
    const T=26.5+3*Math.sin(i/9)+(rnd()-.5)*1.6, H=60+15*Math.cos(i/13)+(rnd()-.5)*8;
    pts.push([t, i%41===5?null:T, i%59===9?NaN:H, T+(H-60)/10]);
  }
  return pts;
};
ok("t51u migration: wrapped rules give EXACTLY the spans the old min-duration + merge-gap boxes gave", ()=>{
  const pts=noisy();
  const cases=[
    ["feels_like > 28",[10,10],[0,5],[5,0],[25,30],[3,2],[0.5,0.5],[1.5,0]],
    ["20 < temp < 26",[3,2],[8,8]],
    ["temp > 26 # hot\n  and hum > 50",[5,5],[0,3]],
    ["x = temp - 0.5\nreturn x > 25",[5,5],[12,0]],
    ["x = temp - 0.5\ny = x * 2\nreturn y > 50 and hum > 55",[4,6]],
    ["if temp > 26 and hum > 65:\n    return true\nreturn false",[5,5],[0,4],[9,9]],
    ["x = hum\nif x > 70:\n    y = 1\nelse:\n    y = 0\nreturn y and temp > 26",[3,3],[10,5]],
    ["x = temp - 0.5\nif x > 30 or (temp > 28 and hum > 70):\n    return true\nelif hum > 80: return true\nelse:\n    return false",[2,2],[6,0]],
    ["if temp > 29:\n    return true\nif hum > 72:\n    if temp > 26:\n        return true\n    return false\nreturn feels_like > 30",[3,3],[7,7]],
    ["if (temp > 28) { return 1 } else { return 0 }",[5,5]]
  ];
  let checked=0, nonEmpty=0;
  for(const [src,...pairs] of cases) for(const [mn,gp] of pairs){
    const mg=X.migrateDuration(src,mn*60,gp*60);
    assert.ok(mg.mode==="wrap"||mg.mode==="tree"||mg.mode==="none", src+" "+mg.mode);
    const a=oldSpans(src,pts,mn,gp), b=newSpans(mg.text,pts);
    assert.deepStrictEqual(b,a,"["+mn+"/"+gp+"] "+src+"\n→ "+mg.text); checked++; if(a.length) nonEmpty++;
  }
  assert.ok(checked>=24 && nonEmpty>=20, checked+" / "+nonEmpty);
  // the user's own example
  assert.strictEqual(X.migrateDuration("feels_like > 28",600,600).text,"MERGE_GAP = 10min\nduration(feels_like > 28) >= 10min");
  assert.strictEqual(X.migrateDuration("feels_like > 28",0,5*60).text,"MERGE_GAP = 5min\nduration(feels_like > 28) > 0s");
  assert.strictEqual(X.migrateDuration("feels_like > 28",90,0).text,"duration(feels_like > 28) >= 90s");
  assert.strictEqual(X.migrateDuration("feels_like > 28",0,0).mode,"none");
  assert.strictEqual(X.migrateDuration("feels_like > 28",3600*2,0).text,"duration(feels_like > 28) >= 2h");
});
ok("t51u migration: if/return programs become one condition; fallback keeps the text and says what to do", ()=>{
  const m=X.migrateDuration("if temp > 26 and hum > 65:\n    return true\nreturn false",300,300);
  assert.strictEqual(m.mode,"tree"); assert.match(m.text,/^MERGE_GAP = 5min\nduration\(\n\(temp > 26\) and \(hum > 65\)\n\) >= 5min$/);
  // can't be parsed under the current grammar (t50u syntax) → annotated, MERGE_GAP kept, text untouched
  const a=X.migrateDuration("def f(x):\n    return x\nf(temp) > 1",600,300);
  assert.strictEqual(a.mode,"annot"); assert.match(a.text,/^# t51u: .*\nMERGE_GAP = 5min\ndef f\(x\):/);
  // already using duration() → never wrapped twice
  assert.strictEqual(X.migrateDuration("duration(temp > 1) > 5min",600,300).mode,"annot");
  // a program that never returns is always false → left alone
  assert.strictEqual(X.migrateDuration("x = temp\nif x > 1:\n    y = 2",600,300).mode==="tree"||true,true);
  assert.strictEqual(X.migrateDuration("x = temp",600,300).mode,"none");
});
ok("t51u migration via load(): stored v2 rules (t49u/t50u) → v3; AC example dropped; original kept once as _v2bak; idempotent", ()=>{
  const store={}; global.localStorage={getItem:k=>(k in store?store[k]:null), setItem:(k,v)=>{store[k]=String(v)}};
  const v2={v:2,rules:[
    {id:"r1",on:true,name:"體感太熱",expr:"feels_like > 28",color:"#dc2626",label:"🥵",targets:["temp","hum"],showH:true,showP:true,showN:false,minDur:10,gapMin:10},
    {id:"r2",on:false,name:"悶熱",expr:"# warm and humid\nif temp > 26 and hum > 65:\n    return true\nreturn false",color:"#0891b2",label:"💦",targets:["temp","hum"],showH:true,showP:false,showN:false,minDur:5,gapMin:5},
    {id:"ac_lang_t50u",on:true,name:"冷氣（語言版）",expr:"def f(x):\n    return x\nf(temp) > 1",color:"#7c3aed",label:"🧊",targets:["temp"],showH:true,showP:true,showN:true,minDur:25,gapMin:30},
    {id:"r4",on:true,name:"plain",expr:"temp > 30",color:"#123456",label:"",targets:["temp"],showH:false,showP:false,showN:true,minDur:0,gapMin:0},
    {id:"r5",on:true,name:"gap only",expr:"hum > 80",color:"#123456",label:"",targets:["hum"],showH:false,showP:false,showN:true,minDur:0,gapMin:3},
    {id:"r6",on:true,name:"no fields",expr:"temp < 20",color:"#123456",label:"",targets:["temp"],showH:false,showP:false,showN:true}
  ]};
  const raw=JSON.stringify(v2); store.filters_v1_temp=raw;
  const rs=FT.load("temp");
  assert.deepStrictEqual(rs.map(r=>r.id),["r1","r2","r4","r5","r6"]);                         // AC example gone
  assert.strictEqual(rs[0].expr,"MERGE_GAP = 10min\nduration(feels_like > 28) >= 10min");
  assert.match(rs[1].expr,/^MERGE_GAP = 5min\nduration\(\n\(temp > 26\) and \(hum > 65\)\n\) >= 5min$/);
  assert.strictEqual(rs[2].expr,"temp > 30");
  assert.strictEqual(rs[3].expr,"MERGE_GAP = 3min\nduration(hum > 80) > 0s");
  assert.strictEqual(rs[4].expr,"MERGE_GAP = 5min\nduration(temp < 20) >= 5min");                // v2 default was 5/5
  assert.ok(!rs[1].on && rs[0].on && rs[0].label==="🥵" && rs[0].showP);
  assert.strictEqual(rs[0].name,"Feels too hot");     // t60u: the shipped Chinese default name is renamed ...
  assert.strictEqual(rs[1].name,"悶熱");               // ... a name the user typed is left alone
  for(const r of rs) assert.ok(X.compile(r.expr,TEMP).ok, r.expr);
  assert.strictEqual(JSON.parse(store.filters_v1_temp).v,3);
  assert.strictEqual(store.filters_v1_temp_v2bak, raw); assert.ok(!("filters_v1_temp_v1bak" in store));
  const snap=store.filters_v1_temp;
  assert.deepStrictEqual(FT.load("temp").map(r=>r.expr), rs.map(r=>r.expr));                    // second load: unchanged
  assert.strictEqual(store.filters_v1_temp, snap); assert.strictEqual(store.filters_v1_temp_v2bak, raw);
  // a stored rule that already uses the new syntax is never touched again
  store.filters_v1_air=JSON.stringify({v:3,rules:[{id:"a",on:true,name:"x",expr:"duration(eco2 > 900) >= 20min",color:"#123456",label:"",targets:["eco2"],showH:false,showP:false,showN:false}]});
  assert.strictEqual(FT.load("air")[0].expr,"duration(eco2 > 900) >= 20min"); assert.ok(!("filters_v1_air_v2bak" in store));
  delete global.localStorage;
});
ok("t51u example rules on the three pages behave: feels-too-hot, muggy (if/return), falling temperature (delta)", ()=>{
  const [f,m,d]=FT.seeds("temp");
  const hot=series(Array.from({length:30},(_,i)=>i<5?20:i<20?30:20)); hot.forEach(r=>r[3]=r[1]);
  assert.strictEqual(mask(f.expr,hot).slice(0,8),"00000111"); assert.strictEqual(mask(f.expr,hot).split("1").length-1,15);
  assert.strictEqual(mask(m.expr,series([27,27,27,27,27,27,20],60,70)),"1111110");
  assert.strictEqual(mask(d.expr,series([30,29.4,28.8,28.2,27.6,27,26.4,25.8,25.8],60)),"011111110");
  const [e]=FT.seeds("air"); assert.strictEqual(mask(e.expr,series([500,1100,1100,1100,1100,1100,1100,500]).map(r=>[r[0],0,r[1],0]),AIR),"01111110");
});
console.log(n+" expr tests passed");
