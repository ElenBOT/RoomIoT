/* t59u helper for tests/test_sensors.py: evaluate the original browser demo generators
   from static/common.js (extracted by name) for the times given on argv. TZ comes from env. */
const fs=require("fs"), path=require("path"), vm=require("vm");
const src=fs.readFileSync(path.join(__dirname,"..","static","common.js"),"utf8");
const names=["u01","valueNoise","hourLocal","daySeed","sampleDaylightLx","sampleLampLx","sampleLux","aqiFromTvoc","sampleAir"];
let code="const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));\n";
for(const n of names){
  const i=src.indexOf("function "+n+"(");
  if(i<0) throw new Error("missing "+n);
  let depth=0, j=src.indexOf("{",i);
  for(let k=j;k<src.length;k++){ if(src[k]==="{") depth++; else if(src[k]==="}"){ depth--; if(depth===0){ code+=src.slice(i,k+1)+"\n"; break; } } }
}
const ctx={}; vm.createContext(ctx); vm.runInContext(code+"this.sampleLux=sampleLux; this.sampleAir=sampleAir;",ctx);
const [from,to,step]=process.argv.slice(2).map(Number);
const out=[];
for(let t=from;t<=to;t+=step){ const a=ctx.sampleAir(t); out.push([t, ctx.sampleLux(t), a.eco2, a.tvoc, a.aqi]); }
process.stdout.write(JSON.stringify(out));
