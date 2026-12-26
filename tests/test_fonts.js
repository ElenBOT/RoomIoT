/* t48u: fonts.js logic (presets, migration, clamping, custom detection) with a minimal DOM stub. */
const fs=require("fs"), vm=require("vm"), assert=require("assert");
const src=fs.readFileSync(__dirname+"/../static/fonts.js","utf8");
const DEF={head:16,nav:13,big:34,label:13,card:13,axis:11,side:13,ctl:13,small:12};
function run(store){
  const props={};
  const style={setProperty:(k,v)=>{props[k]=v},removeProperty:k=>{delete props[k]}};
  const win={dispatchEvent(){},addEventListener(){}};
  const doc={documentElement:{style}, readyState:"loading", addEventListener(){}, querySelector:()=>null, createElement:()=>({})};
  const ctx={window:win,document:doc,
    getComputedStyle:()=>({getPropertyValue:k=>{ const n=k.replace("--fs-",""); return props[k]||(DEF[n]+"px"); }}),
    localStorage:{getItem:k=>(k in store?store[k]:null),setItem:(k,v)=>{store[k]=String(v)}},
    matchMedia:()=>({addEventListener(){}}), addEventListener(){}, location:{search:""}, Event:function(){}, setTimeout, clearTimeout, console};
  win.window=win; vm.createContext(ctx); Object.assign(ctx,{window:win}); 
  vm.runInContext(src,Object.assign(ctx,{}),{});
  return {RF:win.RoomFonts, props, store};
}
let t=run({}); assert.equal(t.RF.name(),"M"); assert.deepEqual(t.props,{});            // default: nothing overridden
t=run({font:"1.3"}); assert.equal(t.RF.name(),"XL"); assert.equal(t.store.fontCfg,'{"m":"p","p":"XL"}'); // migration
assert.equal(t.RF.px("big"),44); assert.equal(t.RF.px("axis"),14.5);
t=run({font:"0.85"}); assert.equal(t.RF.name(),"S"); assert.equal(t.RF.px("nav"),11);
t=run({fontCfg:JSON.stringify({m:"c",px:{big:999,axis:1,card:"x"}})});             // clamp + invalid
assert.equal(t.RF.px("big"),72); assert.equal(t.RF.px("axis"),8); assert.equal(t.RF.px("card"),13); assert.equal(t.RF.name(),"custom");
t=run({fontCfg:"{bad"}); assert.equal(t.RF.name(),"M");                            // bad json -> default preset
t=run({}); t.RF.setPreset("L"); assert.equal(t.RF.name(),"L"); assert.equal(t.RF.px("big"),39);
t.RF.setRole("axis",16); assert.equal(t.RF.name(),"custom"); assert.equal(t.RF.px("axis"),16); assert.equal(t.RF.px("big"),39);
t.RF.setRole("axis",100); assert.equal(t.RF.px("axis"),20);                        // clamp to role max
t.RF.reset(); assert.equal(t.RF.name(),"M"); assert.equal(t.RF.px("axis"),11);
t.RF.setRole("axis",11); t.RF.setRole("big",34);                                    // custom that equals defaults reads as M
assert.equal(t.RF.name(),"M");
console.log("fonts tests passed");
