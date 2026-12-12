const fs=require('fs'),vm=require('vm'),assert=require('node:assert/strict');
const source=fs.readFileSync('public/ops.js','utf8');
const helper=source.slice(source.indexOf('  function driverOfferCards'),source.indexOf('  async function tasks()'));
for(const language of ['ar','en']){
 const ctx={state:{},tr:(a,b)=>language==='ar'?a:b,esc:String,num:String,dataItem:(k,v)=>`${k}: ${v}`};
 vm.createContext(ctx);vm.runInContext(helper,ctx);
 const d={today:'2026-10-15',eligible:8,rows:[{day:'2026-10-15',eligible:3},{day:'2026-10-14',eligible:5}],expected_halalas:99999};
 const page=ctx.driverHomeSummary({status:'open',available:true},[],d);
 assert.ok(page.includes('3')&&page.includes('8'));assert.ok(!page.includes('99999'));
 assert.ok(ctx.driverHomeSummary(null,[],d).includes(language==='ar'?'غير متاح':'Unavailable'));
 assert.ok(ctx.driverHomeSummary({status:'open'},[{}],d).includes(language==='ar'?'مشغول':'Busy'));
 assert.equal(ctx.driverOfferCards([]),'');
 const offer=ctx.driverOfferCards([{id:'one',order_no:2,branch:'B',customer_phone:'SECRET'}]);
 assert.ok(!offer.includes('SECRET'));assert.ok(offer.includes('dispatch-accept')&&offer.includes('dispatch-decline'));
}
console.log('PASS: AR/EN driver availability, canonical day/month counts, private offer projection, disabled empty inbox.');

const test=require('node:test');
test('slow or failed counts do not block tasks or cross access scopes',async()=>{
 let panel={isConnected:true},scope='driver1',now=0,calls=0,resolve;
 const ctx={state:{page:'tasks'},tr:a=>a,esc:String,num:String,dataItem:(k,v)=>k+v,
   pageLoadScope:()=>scope,$:()=>panel,Date:{now:()=>now}};
 vm.createContext(ctx);vm.runInContext(helper,ctx);
 const shift={id:'s',status:'open'};
 const read=()=>{calls++;return new Promise(done=>{resolve=done;});};
 function poll(silent=true,reader=read){
   const entry=ctx.driverCountEntry({silent},shift,panel);
   panel.isConnected=false;
   panel={isConnected:true,innerHTML:ctx.driverHomeSummary(shift,[],entry.data)};
   ctx.attachDriverCounts(entry,shift,[],reader);
   return panel;
 }
 const old=poll(false);
 assert.match(old.innerHTML,/…/);
 poll();assert.equal(calls,1);
 resolve({today:'A',eligible:27,rows:[{day:'A',eligible:9}]});
 await new Promise(setImmediate);
 assert.match(panel.innerHTML,/27/);assert.match(panel.innerHTML,/9/);
 assert.doesNotMatch(old.innerHTML,/27/);
 for(now=15000;now<60000;now+=15000)assert.match(poll().innerHTML,/27/);
 assert.equal(calls,1);
 poll();assert.equal(calls,2);
 scope='driver2';resolve({eligible:88,rows:[]});
 await new Promise(setImmediate);
 assert.doesNotMatch(panel.innerHTML,/88/);
 poll(true,async()=>{throw new Error('timeout');});
 await new Promise(setImmediate);
 assert.match(panel.innerHTML,/غير متاح مؤقتًا/);
 assert.doesNotMatch(panel.innerHTML,/27|88/);
 poll(false);assert.equal(calls,3);
 shift.id='new';poll();assert.equal(calls,4);
});
