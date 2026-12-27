/* jsdom check of the combined Communication section.
   Run: NODE_PATH=... python3 tests/test_hardware.py Hardware.test_ui_jsdom
   or:  node tests/test_hardware_ui.js <payload.json> */
const fs=require("fs"), path=require("path"), assert=require("assert");
const {JSDOM,VirtualConsole}=require("jsdom");
const root=path.resolve(__dirname,"..");
const data=JSON.parse(fs.readFileSync(process.argv[2],"utf8"));
const errors=[], puts=[];
let failPower=false;
const vc=new VirtualConsole(); vc.on("jsdomError",e=>errors.push(e.message));
const dom=new JSDOM(fs.readFileSync(path.join(root,"static/sensors.html"),"utf8"),
  {url:"http://localhost/sensors.html?id=aht20",runScripts:"outside-only",virtualConsole:vc});
const w=dom.window, d=w.document;
w.fetch=async(url,opt={})=>{
 if(opt.method==="PUT"){
   const b=JSON.parse(opt.body); puts.push({url,b});
   const s=data.drivers.find(x=>url.includes("/"+x.id+"/"));
   if(("hardware" in b||"pins" in b)&&s.enabled)
     return {ok:false,status:409,json:async()=>({ok:false,error:"Turn off the sensor before editing hardware & wiring."})};
   if("enabled" in b){
     if(failPower) return {ok:false,status:400,json:async()=>({ok:false,error:"dependent sensor is enabled"})};
     s.enabled=b.enabled;
     s.status=!b.enabled?"disabled":(s.status_detail&&s.status_detail.status==="disconnected"?"disconnected":"working");
   }
   if("hardware" in b){ if(b.hardware===null) s.hardware=Object.assign({},s.hardware_defaults); else Object.assign(s.hardware,b.hardware); }
   if("pins" in b) s.pins=JSON.parse(JSON.stringify(b.pins===null?s.pins_defaults:b.pins));
   return {ok:true,status:200,json:async()=>({ok:true,sensord:{reloaded:"hardware" in b},warnings:[]})};
 }
 return {ok:true,status:200,json:async()=>JSON.parse(JSON.stringify(data))};
};
w.eval(fs.readFileSync(path.join(root,"static/sensors.js"),"utf8"));
const tick=()=>new Promise(r=>setTimeout(r,30));
const $=s=>d.querySelector(s);
const rows=()=>Array.from(d.querySelectorAll("#sdPins tbody tr"));
const pin=(i,k)=>d.querySelector('#sdPins input[data-pin="'+i+':'+k+'"]');
function input(e,v){ e.value=v; e.dispatchEvent(new w.Event("input",{bubbles:true})); }
const set=(k,v)=>input($("#sdHw-"+k),v);
async function save(){ await $("#sdHwSave").onclick(); await tick(); }

setTimeout(()=>{console.error("UI test timed out"); process.exit(1);},10000).unref();
(async()=>{
 d.dispatchEvent(new w.Event("DOMContentLoaded")); await tick();
 const sensor=data.drivers.find(x=>x.id==="aht20");
 const defaults=JSON.parse(JSON.stringify(sensor.pins_defaults));
 assert.equal($("#sdHw h2").textContent,"2. Communication");
 assert.equal($("#sdWiring"),null);
 assert(!Array.from(d.querySelectorAll("#sdPanel h2")).some(h=>/^\d+\. (Hardware|Wiring)$/.test(h.textContent)));
 assert($("#sdHw #sdHw-bus")&&$("#sdHw #sdHw-addr")&&$("#sdHw #sdPins"));
 assert.equal($("#sdHw-wiring_note"),null);
 assert(!$("#sdHw").textContent.includes("Wiring note"));
 assert($("#sdHwPinNote").textContent.includes("Device Tree overlay"));
 assert.equal($("#sdHw-bus").value,"1");
 assert.equal($("#sdHw-addr").value,"0x38");
 assert.equal(rows().length,defaults.length);
 assert.equal(pin(2,"gpio").value,"PA18");

 const controls=()=>Array.from(d.querySelectorAll("#sdHwEditor input, #sdHwEditor button"));
 const locked=expected=>{
   assert(controls().length>0);
   for(const c of controls()) if(c.id!=="sdHwCancel") assert.equal(c.disabled,expected,c.id||c.dataset.pin||c.textContent);
   if(expected) assert.equal($("#sdHwCancel").disabled,true,"Cancel disabled while on");
   assert.equal($("#sdHw").classList.contains("sd-sec-locked"),expected,"locked heading class");
   assert.equal($("#sdHwLock"),null,"no lock warning text");
 };
 const power=()=>$("#sdSettings .sd-card-head #sdPowerBtn");
 assert(power());
 assert.equal(power().previousElementSibling.textContent,"1. General");
 assert(power().querySelector("svg"));
 assert.equal(power().getAttribute("aria-pressed"),"true");
 locked(true);
 $("#sdPinAdd").click(); $("#sdHwReset").click();
 assert.equal(rows().length,defaults.length);
 set("bus","0"); await save(); assert.equal(puts.length,0);
 $("#sdCancelBtn").click();

 failPower=true;
 await power().onclick(); await tick();
 assert.equal(sensor.enabled,true); locked(true);
 assert($("#sdSaveMsg").textContent.includes("dependent sensor"));
 failPower=false; puts.length=0;

 input($("#sdName"),"Unsaved name");
 await power().onclick(); await tick();
 assert.deepEqual(puts[0].b,{enabled:false});
 assert.equal(power().getAttribute("aria-pressed"),"false");
 assert.equal($("#sdPill").textContent,"Disabled");
 assert.equal($("#sdName").value,"Unsaved name");
 locked(false);
 $("#sdCancelBtn").click();
 set("bus","2");
 await power().onclick(); await tick();
 assert.equal(sensor.enabled,false);
 assert($("#sdSaveMsg").textContent.includes("Save or cancel"));
 $("#sdCancelBtn").click();
 puts.length=0;

 set("bus","32");
 assert($("#sdHwMessages .sd-hw-error")); assert($("#sdSaveBtn").disabled); assert($("#sdHwSave").disabled);
 await save(); assert.equal(puts.length,0);
 set("bus","0");
 assert($("#sdHwMessages").textContent.includes("Same I2C bus and address as")); assert(!$("#sdHwSave").disabled);
 set("bus","9"); assert($("#sdHwMessages").textContent.includes("/dev/i2c-9 does not exist"));
 set("addr","zz"); assert($("#sdHwMessages .sd-hw-error"));
 set("addr","0x78"); assert($("#sdHwMessages .sd-hw-error"));
 set("addr","0x39"); assert($("#sdHwMessages").textContent.includes("fixed address"));
 set("bus","1"); set("addr","0x38");

 input(pin(2,"header_pin"),"abc");
 assert($("#sdPinsMessages .sd-hw-error")); assert($("#sdHwSave").disabled);
 await save(); assert.equal(puts.length,0);
 input(pin(2,"header_pin"),"5");
 input(pin(2,"gpio"),"PA11");
 input(pin(2,"signal"),"SCL");
 input(pin(2,"note"),"SCL wire");
 $("#sdPinAdd").click();
 assert.equal(rows().length,defaults.length+1);
 assert($("#sdHwSave").disabled);
 input(pin(defaults.length,"signal"),"INT");
 input(pin(defaults.length,"note"),"not connected");
 rows()[1].querySelector("button").click();
 assert.equal(rows().length,defaults.length);
 assert(!$("#sdHwSave").disabled);
 await save();
 assert.equal(puts.length,1);
 assert.deepEqual(Object.keys(puts[0].b),["pins"]);
 assert.deepEqual(puts[0].b.pins[1],{header_pin:5,gpio:"PA11",signal:"SCL",bus_fn:"SCL wire"});
 assert.equal(pin(1,"gpio").value,"PA11");
 assert($("#sdHwSaveMsg").textContent.includes("Saved"));

 $("#sdCancelBtn").click();
 assert.equal(pin(1,"gpio").value,"PA11");
 set("bus","0"); await save();
 assert.deepEqual(puts[1].b,{hardware:{bus:0}});

 $("#sdHwReset").click();
 assert.equal($("#sdHw-bus").value,"1");
 assert.equal($("#sdHw-addr").value,"0x38");
 assert.equal(pin(2,"gpio").value,"PA18");
 await save();
 assert.deepEqual(puts[2].b,{hardware:null,pins:null});
 assert.deepEqual(sensor.pins,defaults);

 input(pin(0,"note"),"changed");
 $("#sdCancelBtn").click();
 assert.equal(pin(0,"note").value,defaults[0].wire);

 sensor.status="disconnected";
 sensor.status_detail={status:"disconnected",sensor_error:"AHT20 did not ACK at 0x38"};
 await power().onclick(); await tick();
 assert.equal(sensor.enabled,true); locked(true);
 assert.equal($("#sdPill").textContent,"Disconnected");
 assert.equal($("#sdStatusReason").textContent,"AHT20 did not ACK at 0x38");
 assert.equal($("#sdStatusReason").hidden,false);
 await power().onclick(); await tick();
 sensor.status="working"; sensor.status_detail={status:"working"};
 await power().onclick(); await tick();
 assert.equal($("#sdPill").textContent,"Working");
 assert.equal($("#sdStatusReason").hidden,true);

 // protocol switcher
 assert.equal($("#sdHwProtocol").value,"i2c");
 assert.deepEqual(Array.from($("#sdHwProtocol").options).map(o=>o.value),["i2c","spi","uart","gpio","mqtt","virtual"]);
 assert($("#sdHwProtocol").disabled,"protocol locked while on");
 const proto=v=>{ const s=$("#sdHwProtocol"); s.value=v; s.dispatchEvent(new w.Event("change")); };
 await power().onclick(); await tick();
 assert(!$("#sdHwProtocol").disabled);
 proto("mqtt"); await tick();
 assert.equal($("#sdHwProtocol").value,"mqtt");
 assert($("#sdHw-topic"),"mqtt topic field");
 assert.equal($("#sdHw-topic").value,"roomiot/sensors/aht20","topic auto-populated");
 assert.equal($("#sdHw-bus"),null);
 assert.equal($("#sdPins"),null,"wiring hidden for mqtt");
 assert(!$("#sdHwMessages").textContent.includes("natively supports"),"mqtt supported by every driver");
 assert.equal($("#sdMqttPayload"),null,"no payload preview");
 input($("#sdHw-topic"),"bad/+/topic");
 assert($("#sdHwMessages .sd-hw-error"),"wildcard topic rejected");
 input($("#sdHw-topic"),"roomiot/sensors/aht20");
 assert(!$("#sdHwMessages .sd-hw-error"));
 puts.length=0;
 await save();
 assert.equal(puts.length,1);
 assert.equal(puts[0].b.hardware.transport,"mqtt");
 sensor.sampling_info={transport:"mqtt",mqtt:true,interval_s:60,interval_source:"driver_default",interval_editable:false,timeout_s:180,timeout_editable:true,last_interval_s:null};
 await tick(); await tick();
 assert.equal(sensor.hardware.transport,"mqtt");
 assert($("#sdTimeout") && !$("#sdTimeout").disabled && !$("#sdTimeout").readOnly,"timeout editable for mqtt");
 assert($("#sdInterval").disabled && $("#sdInterval").readOnly,"interval read-only for mqtt");
 assert($("#sdLastInterval"),"last interval shown");
 assert.equal($("#sdTimeout").value,"180");
 input($("#sdTimeout"),"90"); puts.length=0; await save();
 assert.deepEqual(puts[0]&&puts[0].b.sampling,{timeout_s:90},"timeout saved in sampling: "+JSON.stringify(puts));
 proto("spi"); await tick();

 assert($("#sdHw-spi_bus")&&$("#sdHw-cs")&&$("#sdHw-speed_khz"),"spi fields");
 assert($("#sdPins"),"wiring shown for spi");
 proto("uart"); await tick();
 assert($("#sdHw-device")&&$("#sdHw-baud"),"uart fields"); assert($("#sdPins"));
 proto("gpio"); await tick();
 assert($("#sdHw-pin"),"gpio field"); assert($("#sdPins"));
 proto("virtual"); await tick();
 assert($("#sdHw-mode"),"virtual fields"); assert.equal($("#sdPins"),null,"wiring hidden for virtual");
 proto("i2c"); await tick();
 assert($("#sdHw-bus")&&$("#sdPins"),"back to i2c");
 assert.equal($("#sdHw-bus").value,"1");
 $("#sdCancelBtn").click();
 for(const id of ["aht21","bh1750","ens160"]){
   $("#sdCancelBtn").click();
   await d.querySelector('.sd-li[data-id="'+id+'"]').onclick(); await tick();
   assert($("#sdHw #sdHw-bus"));
   assert.equal(rows().length,data.drivers.find(x=>x.id===id).pins.length);
   assert($("#sdHw-bus").disabled);
   await power().onclick(); await tick();
   assert(!$("#sdHw-bus").disabled);
   if(id!=="aht21"){set("addr","0x40"); assert($("#sdHwMessages").textContent.includes("not a supported address"));}
 }

 assert.deepEqual(errors,[]);
 console.log("UI checks passed");
 w.close(); process.exit(0);
})().catch(e=>{console.error(e);process.exit(1);});
