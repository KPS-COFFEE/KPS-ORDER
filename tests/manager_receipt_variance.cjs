const {strict:assert}=require('node:assert'),fs=require('node:fs');
const src=fs.readFileSync('public/ops.js','utf8');
const state={user:{role:'delivery_manager'}},tr=(a,b)=>a,money=n=>String(n/100);
const block=src.slice(src.indexOf('  function receiptOutcome('),src.indexOf('  function shiftOrderCounts('));
const {receiptOutcome:compare,closureOutcome:label,receiptPanel:panel,ledgerCard,liveReceipt}=new Function('state','tr','money','dataItem','notice','cents',block+';return {receiptOutcome,closureOutcome,receiptPanel,ledgerCard,liveReceipt}')(state,tr,money,(k,v)=>k+' '+v,x=>x,v=>{if(!v)throw Error();return Number(v)*100});
assert.equal(compare(14500,27100,8600,46500),'عجز 135');
assert.equal(compare(1000,2500,1000,2000),'فائض 5');
assert.equal(compare(0,0,0,0),'متوافق');
assert.equal(compare(1500,1500,1000,2000),'اختلاف طريقة الدفع');
for(const v of [undefined,null,NaN,'',false,'0'])assert.doesNotMatch(compare(0,v,0,0),/متوافق/);
const vals={cash:1500,card:2000,expectedCash:1500,expectedCard:2000,retained:500};
assert.doesNotMatch(panel(vals),/متوافق/);
assert.match(panel({...vals,received:1000}),/متوافق/);
assert.match(panel({...vals,received:900}),/عجز 1/);
assert.doesNotMatch(panel({...vals,received:900}),/متوافق/);
assert.doesNotMatch(panel({...vals,received:1000,review:true}),/متوافق/);
assert.doesNotMatch(panel({...vals,cash:500,received:1000}),/متوافق/);
const sub={expected_halalas:1500,expected_card_halalas:2000,actual_handover_halalas:1000,retained_halalas:500,counted_halalas:1500,terminal_total_halalas:2000};
const shift=submission=>label({status:'closed',kind:'driver',submission});
assert.equal(shift(sub),'متوافق');
assert.doesNotMatch(shift({}),/متوافق/);
assert.doesNotMatch(shift({...sub,financial_review_required:true}),/متوافق/);
assert.equal(shift({...sub,terminal_total_halalas:1600}),'عجز 4');
assert.equal(shift({...sub,terminal_total_halalas:2400}),'فائض 4');
assert.equal(ledgerCard({shift:{external_enbishan:{card_halalas:300}},collections:[{method:'card',amount_halalas:500}],refunds:[{method:'card',amount_halalas:100}]}),700);
{
 const target={},received={value:''};let update;
 const form={querySelector:()=>target,elements:{namedItem:n=>n==='received'?received:null},addEventListener:(n,f)=>{update=f}};
 liveReceipt(form,vals);
 for(const [input,result] of [['9',/عجز 1/],['10',/متوافق/],['11',/فائض 1/],['',/بانتظار الاستلام/]]){
   received.value=input;update();assert.match(target.innerHTML,result);
 }
}
state.user.role='driver';assert.equal(shift(sub),'');liveReceipt({},{});
console.log('Receipt variance tests passed');
