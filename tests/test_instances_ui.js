/* jsdom check of the two-pane + Add sensor catalog, no color picker, driver label and the Module pin column.
   Run: NODE_PATH=<dir with jsdom> node tests/test_instances_ui.js <payload.json> <pool.json> */
const fs=require("fs"), path=require("path"), assert=require("assert");
const {JSDOM,VirtualConsole}=require("jsdom");
const root=path.resolve(__dirname,"..");
const data=JSON.parse(fs.readFileSync(process.argv[2],"utf8"));
const pool=JSON.parse(fs.readFileSync(process.argv[3],"utf8"));
const errors=[], posts=[], puts=[];
const vc=new VirtualConsole(); vc.on("jsdomError",e=>errors.push(e.message));
const dom=new JSDOM(fs.readFileSync(path.join(root,"static/sensors.html"),"utf8"),
  {url:"http://localhost/sensors.html?id=bh1750",runScripts:"outside-only",virtualConsole:vc});
const w=dom.window, d=w.document;
const resp=(code,j)=>({ok:code<400,status:code,json:async()=>j});
let autoN=0;
w.fetch=async(url,opt={})=>{
  const method=opt.method||"GET";
  if(url.startsWith("/hub/driver-pool")) return resp(200,pool);
  if(url==="/hub/drivers"&&method==="POST"){
    const b=JSON.parse(opt.body); posts.push(b);
    const drv=data.drivers.find(x=>x.id===b.driver_id)||data.drivers.find(x=>x.driver_id===b.driver_id);
    let inst;
    if(drv) inst=JSON.parse(JSON.stringify(drv));
    else {
      inst=JSON.parse(JSON.stringify(data.drivers[0]));
      Object.assign(inst,{driver_id:b.driver_id, model:b.driver_id.toUpperCase(), pins:[], pins_defaults:[],
        hardware:{transport:"mqtt",topic:"roomiot/sensors/dht11"},
        hardware_defaults:{transport:"mqtt",topic:"roomiot/sensors/dht11"},
        supported_transports:["mqtt","gpio"], driver_transport:"mqtt", warnings:[],
        sampling_info:{transport:"mqtt",mqtt:true,interval_s:60,interval_source:"driver_default",interval_editable:false,timeout_s:180,timeout_editable:true,last_interval_s:null}});
    }
    let id=b.id;
    if(!id){
      const used=new Set(data.drivers.map(x=>x.id));
      id=b.driver_id;
      if(used.has(id)){ let n=2; while(used.has(b.driver_id+"_"+n)) n++; id=b.driver_id+"_"+n; }
    }
    Object.assign(inst,{id,driver_id:b.driver_id,enabled:false,status:"disabled"});
    data.drivers.push(inst);
    autoN++;
    return resp(201,{ok:true,created:id});
  }
  if(method==="PUT"){ puts.push({url,b:JSON.parse(opt.body)}); return resp(200,{ok:true,sensord:{reloaded:true}}); }
  if(url.startsWith("/hub/drivers")) return resp(200,data);
  return resp(200,{ok:true});
};
const wait=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{
  for(const f of ["i18n.js","shared-ui.js","common.js","sensors-client.js","derive.js","about-help.js","sensors.js"]){
    try{ w.eval(fs.readFileSync(path.join(root,"static",f),"utf8")); }catch(e){ errors.push(f+": "+e.message); }
  }
  d.dispatchEvent(new w.Event("DOMContentLoaded"));
  await wait(300);
  const $=s=>d.querySelector(s);
  assert.ok($("#sdAddBtn"), "add button");
  assert.strictEqual($("#sdAddBtn").textContent,"+ Add sensor");
  assert.strictEqual($("#sdColor"), null, "no color picker in General");
  assert.strictEqual(d.querySelector('input[type="color"]'), null, "no color input anywhere");
  assert.strictEqual($("#sdDriverId"), null, "no Driver row in General");
  assert.ok(!$("#sdId").readOnly, "Sensor ID editable");
  assert.strictEqual($("#sdHw h2").textContent, "2. Communication");

  $("#sdAddBtn").click(); await wait(200);
  assert.ok(!$("#sdAddModal").hidden, "catalog open");
  assert.strictEqual($("#sdAddId"), null, "no upfront Sensor ID form");
  assert.strictEqual($("#sdAddName"), null, "no upfront name form");
  assert.strictEqual($("#sdAddColor"), null, "no color in add catalog");
  const cats=[...d.querySelectorAll("#sdCatList .sd-cat-btn .sd-cat-name")].map(x=>x.textContent);
  assert.deepStrictEqual(cats, ["Temperature","Light intensity","Air quality","Virtual"]);
  const models=()=>[...d.querySelectorAll("#sdCatDrivers .sd-drv-card")].map(x=>x.dataset.driver);
  assert.deepStrictEqual(models(), ["aht20","aht21","dht11"], "temperature drivers "+models());
  const clickCat=k=>d.querySelector('#sdCatList .sd-cat-btn[data-cat="'+k+'"]').click();
  clickCat("light"); assert.deepStrictEqual(models(), ["bh1750"]);
  clickCat("air"); assert.deepStrictEqual(models(), ["ens160"]);
  clickCat("virtual"); assert.deepStrictEqual(models(), ["virtual"]);
  clickCat("temperature");
  const dht=d.querySelector('.sd-drv-card[data-driver="dht11"]');
  assert.ok(dht.textContent.includes("DHT11"));
  assert.ok(dht.querySelector(".sd-drv-badge").textContent.includes("MQTT"), "default protocol badge");
  dht.click(); await wait(300);
  assert.deepStrictEqual(posts, [{driver_id:"dht11"}], "creates with driver only, no id/name/color");
  assert.ok($("#sdAddModal").hidden, "catalog closed");
  assert.strictEqual($("#sdPanel").dataset.id, "dht11", "new instance selected");
  assert.ok($("#sdPowerBtn") && !$("#sdPowerBtn").classList.contains("is-on"), "starts off");
  assert.strictEqual($("#sdHwProtocol").value, "mqtt");
  assert.ok($("#sdHw-topic"), "mqtt topic field");
  assert.strictEqual($("#sdHw-url"), null, "no endpoint URL field");
  assert.strictEqual($("#sdMqttPayload"), null, "no payload preview");
  assert.ok($("#sdTimeout") && !$("#sdTimeout").readOnly, "mqtt timeout editable");
  assert.ok($("#sdInterval").readOnly, "mqtt interval read-only");
  assert.strictEqual($("#sdPins"), null, "no wiring table for mqtt");
  assert.ok(!$("#sdHw-topic").disabled, "communication editable while off");

  // second click on an existing driver gets the next id from the mock (bh1750 -> bh1750_2)
  $("#sdAddBtn").click(); await wait(200);
  clickCat("light");
  d.querySelector('.sd-drv-card[data-driver="bh1750"]').click(); await wait(300);
  assert.strictEqual($("#sdPanel").dataset.id, "bh1750_2");
  assert.strictEqual($("#sdHwProtocol").value, "i2c");
  const heads=[...d.querySelectorAll("#sdPins th")].map(x=>x.textContent);
  assert.ok(heads.includes("Module pin"), "Module pin header: "+heads.join("|"));
  assert.ok($("#sdPins"), "wiring shown for i2c");

  assert.deepStrictEqual(errors.filter(e=>!e.includes("matchMedia")), [], "js errors");
  console.log("OK instances ui");
  process.exit(0);
})().catch(e=>{ console.error(e && e.stack || e); console.error(errors); process.exit(1); });
