/* t60u: static/i18n.js — English only, stale settings ignored, tables stay pack-ready */
const assert=require("assert");
global.localStorage={_s:{},getItem(k){return k in this._s?this._s[k]:null},setItem(k,v){this._s[k]=String(v)}};
const I=require("../static/i18n.js");
let n=0; const ok=(name,f)=>{ f(); n++; console.log("ok - "+name); };
ok("only EN is listed and lang() answers en", ()=>{
  assert.deepStrictEqual(I.languages(),[{code:"en",label:"EN"}]);
  assert.strictEqual(I.lang(),"en");
});
ok("a stale 'zh' (or garbage) in localStorage does not switch the UI", ()=>{
  for(const v of ["zh","zh-TW","fr","","null"]){ localStorage.setItem("lang",v); assert.strictEqual(I.lang(),"en",v); }
});
ok("t(): English table, {vars}, functions, key fallback", ()=>{
  const T={en:{a:"Hello {n}", b:(o)=>"B"+o.x}};
  assert.strictEqual(I.t(T,"a",{n:"x"}),"Hello x");
  assert.strictEqual(I.t(T,"b",{x:1}),"B1");
  assert.strictEqual(I.t(T,"missing"),"missing");
  assert.strictEqual(I.t({xx:{a:"A"}},"a"),"a");        // a language without a pack never leaks through
});
ok("every page module keeps an en table and no other language", ()=>{
  const fs=require("fs"), path=require("path"), dir=path.join(__dirname,"..","static");
  for(const f of ["common.js","home.js","temp.js","ir-ac.js","page.js","pagewiz.js","sensors.js","datatools.js","filters.js","expr.js","fonts.js","shared-ui.js"]){
    const s=fs.readFileSync(path.join(dir,f),"utf8");
    assert.ok(!/\bzh\s*:/.test(s), f+" still has a zh table");
    assert.ok(!/===\s*"zh"/.test(s), f+" still branches on zh");
  }
});
console.log(n+" i18n tests passed");
