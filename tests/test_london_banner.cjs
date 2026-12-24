const {test}=require('node:test');const assert=require('node:assert/strict');const vm=require('node:vm');const fs=require('node:fs');
function context(){class E{constructor(){this.children=[];this.style={};this.attrs={};this.listeners={};}append(...c){this.children.push(...c)}replaceChildren(...c){this.children=c}setAttribute(k,v){this.attrs[k]=v}addEventListener(k,v){this.listeners[k]=v}}
const ctx={document:{documentElement:{lang:'ar'},createElement:()=>new E()},window:{}};vm.runInNewContext(fs.readFileSync('public/assets/kps-gift-creative.js','utf8'),ctx);return {...ctx,host:new E()}}
test('campaign uses canonical product dialog and never submits orders directly',()=>{const c=context(),calls=[],p={id:'kps-london-cake-combo',price_halalas:1550};const args={brandId:'kps',banner:{id:'kps-london-cake-20261114'},products:[p],openProduct:x=>calls.push(x)};assert.equal(c.window.KPSGiftCreative.render(c.host,args),true);const [img,light,button]=c.host.children[0].children;assert.equal(button.type,'button');assert.equal(light.attrs['aria-hidden'],'true');assert.equal(img.src,'/assets/london-cake-banner.webp');button.listeners.click();assert.deepEqual(calls,[p]);});
test('another brand or absent catalog item cannot expose this promotion',()=>{for(const [brandId,products] of [['enbishan',[{id:'kps-london-cake-combo'}]],['kps',[]]]){const c=context();assert.equal(c.window.KPSGiftCreative.render(c.host,{brandId,products,banner:{id:'kps-london-cake-20261114'},openProduct(){throw Error('unexpected')}}),false);assert.equal(c.host.children.length,0)}});
test('existing coffee and cookie creative stays functional',()=>{const c=context();assert.equal(c.window.KPSGiftCreative.render(c.host,{brandId:'kps',banner:{title:'البدايات الحلوة… لها هدية من كبز 🎁'}}),true);assert.equal(c.host.className,'kps-gift-host')});

test('Cloud Cake opens its own dialog only from the overlaid CTA',()=>{
  const c=context(), calls=[], p={id:'product_759ead0e448d462eb2533eefd623be45',price_halalas:1600};
  const args={brandId:'kps',banner:{destination:{kind:'product',id:p.id},desktop_image_url:'/api/banner-assets/cloud'},products:[p],openProduct:x=>calls.push(x)};
  assert.equal(c.window.KPSGiftCreative.render(c.host,args),true);
  assert.equal(c.host.children[0].children.length,2);
  const [image,button]=c.host.children[0].children;
  assert.equal(image.src,'/api/banner-assets/cloud');
  assert.equal(image.listeners.click,undefined);button.listeners.click();assert.deepEqual(calls,[p]);
  assert.equal(c.window.KPSGiftCreative.render(c.host,{...args,brandId:'enbishan'}),false);
});
