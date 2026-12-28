const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const test = require('node:test');
const read = file => fs.readFileSync('public/'+file,'utf8');
const ctx = {window:{}};
vm.runInNewContext(read('assets/enbishan-pin.js'),ctx);
const normalize = ctx.window.enbishanPinLink;
test('Enbishan accepts shared map pins without changing their destination',()=>{
  for(const field of ['q','query','destination']){
    const base='https://maps.google.com/?'+field+'=';
    for(const separator of [', ', ',%20','%2C+', '، ', '%2c%20']){
      assert.equal(normalize('الموقع '+base+'28.42'+separator+'45.97 عبر واتساب'),base+'28.42,45.97');
    }
  }
  for(const raw of ['https://maps.app.goo.gl/abc123','https://www.google.com/maps/@28.42,45.97,16z','https://maps.app.goo.gl/one https://maps.app.goo.gl/two','https://example.org/?q=28.42,45.97'])assert.equal(normalize(raw),raw);
});
test('central manager sends the selected Enbishan scope only for Enbishan',async()=>{
  const js=read('ops.js'),start=js.indexOf('async function nearestBranches(id)');
  const code=js.slice(start,js.indexOf('modal(',start))+'}';
  for(const brand_id of ['kps','enbishan'])for(const central_operations of [true,false]){
    const o={id:'test',brand_id,customer_location:{lat:28,lng:45},items:[{product_id:'p'}]};
    let call;
    await vm.runInNewContext(code+';nearestBranches("test")',{state:{orders:[o],user:{central_operations}},mutation:(...args)=>{call=args;}});
    assert.equal(call[0],'/api/operations/nearest-branches');
    assert.equal(call[1].location,o.customer_location);
    assert.equal(call[1].product_ids[0],'p');
    assert.equal(call[3].brand,central_operations&&brand_id==='enbishan'?'enbishan':undefined);
  }
});
