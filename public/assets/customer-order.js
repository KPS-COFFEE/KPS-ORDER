/* Staff-entered orders reuse server pricing, coverage and immutable receipts. */
(() => {
  'use strict';
  window.KPSCustomerOrder={open:async function(ctx){
    const {api,mutation,tr,esc,money,modal,closeModal,user,branches,onCreated,complimentary=false}=ctx;
    const canApprove=user.role==='owner'||(user.effective_permissions||[]).includes('complimentary_approve');
    if(complimentary&&!canApprove)return window.KPSCustomerOrder.approved(ctx);
    const morning=Boolean(user.delivery_context),groupedMenu=['kps','enbishan'].includes(user.brand_id);
    let activeMenuCategory=null;
    const enbishan=user.brand_id==='enbishan'?window.KPSEnbishanMenu?.create(tr):null;
    let menuCategories=[];
    const kpsSections=new Map([
      ['✨ جديدنا',['new','✨ New Arrivals']],
      ['❄️ المشروبات الشتوية',['winter','❄️ Winter Drinks']],
      ['⭐ الأكثر مبيعاً',['best','⭐ Best Sellers']],
      ['☕ المشروبات',['coffee','☕ Drinks']],
      ['🍹 المنعشات',['refreshers','🍹 Refreshers']],
      ['🍪 السناكس والحلويات',['sweets','🍪 Snacks and Desserts']],
      ['🥤 الملحقات',['extras','🥤 Extras']],
      ['📦 بوكسات الضيافة',['boxes','📦 Sharing Boxes']],
      ['☕ الأكواب الحرارية',['thermal','☕ Thermal Mugs']],
    ]);
    const kpsKeys=new Map();
    function kpsCategories(items){
      // Match the storefront's catalog order, placing winter just after arrivals.
      const sections=[...new Set(items.map(p=>p.category).filter(Boolean))];
      const winter=sections.indexOf('❄️ المشروبات الشتوية');
      if(winter>=0){
        sections.splice(winter,1);
        sections.splice(sections.indexOf('✨ جديدنا')+1,0,'❄️ المشروبات الشتوية');
      }
      kpsKeys.clear();
      return [['all','كل المنيو','Full menu'],...sections.map((section,index)=>{
        const item=items.find(p=>p.category===section);
        const [key,english]=kpsSections.get(section)||['section-'+index,section];
        kpsKeys.set(section,key);
        return [key,section,item.category_en||item.translations?.en?.category||english];
      })];
    }
    if(enbishan)menuCategories=enbishan.sections.map(ar=>[ar,ar,({"ورق العنب والملفوف":"Grape leaves & cabbage","المحاشي":"Stuffed vegetables","المقليات":"Fried bites","عنبيشن":"Enbishan","البوكسات":"Boxes","المسخن":"Musakhan","الفتة والموهيتو":"Fattah & Mojito","النودلز":"Noodles","المخبوزات":"Bakery","المشروبات":"Drinks"})[ar]||ar]);
    function menuCategory(product){
      if(enbishan)return enbishan.section({...product,brand_id:'enbishan'})||tr('أصناف أخرى','Other items');
      if(user.brand_id==='kps')return kpsKeys.get(product.category);
      const normalize=value=>String(value||'').normalize('NFKC').toLowerCase().replace(/[\u064b-\u065f\u0670\u0640]/g,'').replace(/[أإآ]/g,'ا');
      const name=normalize(product.name),category=normalize(product.category),both=name+' '+category;
      if(user.brand_id==='enbishan'){
        if(/بوكس|\bbox(?:es)?\b|bundle/.test(both))return 'boxes';
        if(/موهيتو.*(?:مع|صحن)|mojito.*(?:with|plate)/.test(name))return 'mojito-meals';
        if(/ورق\s*عنب|grape\s*leav/.test(name))return 'grape';
        if(/فت[ةه]|fatt?ah/.test(name))return 'fattah';
        if(/محاشي|ملفوف|stuffed|cabbage/.test(category+' '+name))return 'mahashi';
        if(/مقليات|fried/.test(category))return 'fried';
        if(/مخبوزات|bakery/.test(category))return 'bakery';
        if(/مشروبات|beverage|drink/.test(category))return 'drinks';
        return 'other';
      }
      return 'other';
    }
    const current=(ctx.priorDelivery||complimentary&&canApprove)?{shifts:[]}:await api('/api/shifts/current');
    const covered=new Set(ctx.priorDelivery?ctx.priorBranchIds:(current.shifts||[]).filter(s=>s.user_id===user.id&&s.kind==='manager'&&s.status==='open').flatMap(s=>s.branch_ids||[]));
    const allowed=branches.filter(b=>(complimentary&&canApprove&&(user.role==='owner'||(user.branch_ids||[]).includes(b.id))||covered.has(b.id))&&(!morning||user.delivery_context.branch_ids.includes(b.id)));
    if(!allowed.length)throw new Error(tr('افتح شفت مدير توصيل أولًا.','Open your delivery manager shift first.'));
    let products=[],cart=[],review=null,sequence=0,lookupSequence=0,lookupTimer,selectedContactPhone=null;
    const input=(label,name,type='text',extra='')=>`<label>${esc(label)}<input name="${name}" type="${type}" ${extra}></label>`;
    modal(complimentary?tr('ضيافة / تعويض — توصيل','Hospitality / compensation — delivery'):(user.brand_id==='enbishan'?tr('عميل عنبيشن','Enbishan customer'):tr('طلب نيابة عن العميل','Order for a customer')),`<form class="form-columns${groupedMenu?' staff-order-kps-menu':''}${enbishan?' staff-order-enbishan-menu':''}" id="staff-order-form">
      <p class="notice full">${esc(tr('الفاتورة باسم مركز التوصيل. اختر فرع التجهيز وأدخل بيانات العميل. الدفع يسجل عند التحصيل الفعلي.','The receipt shows Delivery Center. Select the fulfillment branch and enter customer details. Payment is recorded when actually collected.'))}</p>
      <label>${esc(tr('فرع التجهيز','Fulfillment branch'))}<select name="branch_id">${allowed.map(b=>`<option value="${esc(b.id)}">${esc(b.name)}</option>`).join('')}</select></label>
      <label>${esc(tr('الدفع عند الاستلام','Payment on delivery'))}<select name="payment_method"><option value="cash">${esc(tr('كاش','Cash'))}</option><option value="card">${esc(tr('شبكة','Card'))}</option><option value="split">${esc(tr('كاش وشبكة','Cash and card'))}</option></select></label>
      ${input(tr('اسم العميل — قابل للتعديل','Customer name — editable'),'name','text','value="عميل" maxlength="100"')}${input(tr('رقم جوال العميل','Customer phone'),'phone','tel','required dir="ltr" maxlength="30"')}
      <section class="notice full" id="staff-customer-lookup" aria-live="polite">${esc(tr('أدخل الجوال كاملًا للبحث ضمن الفروع المصرح بها. لا يثبت البحث ملكية الرقم.','Enter the full mobile to search permitted branches. Lookup does not verify number ownership.'))}</section>
      ${input(tr('الحي','Neighborhood'),'neighborhood','text','required maxlength="120"')}${input(tr('العنوان ووصف المدخل','Address and entrance'),'address','text','required maxlength="500"')}
      <label class="full">${esc(tr('رابط دبوس جوجل ماب — أو أدخل الإحداثيات أدناه','Google Maps pin link — or enter coordinates below'))}<input name="map_url" ${user.brand_id==='enbishan'?'type="text" inputmode="url"':'type="url"'} dir="ltr" maxlength="2000"></label>
      ${input(tr('خط العرض','Latitude'),'lat','number','step="any" min="-90" max="90" dir="ltr"')}${input(tr('خط الطول','Longitude'),'lng','number','step="any" min="-180" max="180" dir="ltr"')}
      <fieldset class="full"><legend>${esc(tr('الأصناف','Items'))}</legend><p>${esc(tr('اضغط الصورة لإضافة حبة. أكمل النكهة أو اللون أو المقاس المطلوب أولًا.','Tap the photo to add one. Choose any required flavor, color or size first.'))}</p><div id="staff-menu-categories" class="staff-menu-categories" aria-label="${esc(tr('أقسام المنيو','Menu categories'))}"${groupedMenu?'':' hidden'}></div><div id="staff-menu" class="staff-menu-grid${groupedMenu?' staff-menu-kps-grid':''}"></div><div class="form-columns"><label${groupedMenu?' hidden':''}>${esc(tr('الصنف','Item'))}<select id="staff-product"></select></label>${input(tr('الكمية بنفس الخيارات','Quantity with these options'),'item_quantity','number','value="1" min="1" max="50" step="1"')}</div><p id="staff-selected-product" class="full staff-selected-product" aria-live="polite"></p><div id="staff-options" class="form-columns" tabindex="-1"></div>
      ${input(tr('ملاحظة الصنف','Item note'),'item_note','text','maxlength="300"')}<button type="button" id="staff-add" class="quiet">${esc(tr('إضافة للطلب','Add to order'))}</button><div id="staff-cart" aria-live="polite"></div></fieldset>
      <label class="full">${esc(tr('ملاحظات الطلب','Order notes'))}<textarea name="notes" maxlength="1000"></textarea></label>
      <div id="staff-review" class="full" aria-live="polite"></div><p class="form-error full" role="alert"></p><button type="submit" class="full">${esc(tr('مراجعة الإجمالي','Review total'))}</button></form>`,async(fd,form)=>{
      if(!cart.length)throw new Error(tr('أضف صنفًا واحدًا على الأقل.','Add at least one item.'));
      let location;
      if(fd.get('map_url').trim()){
        try{location=(await mutation('/api/location/parse-map-url',{url:user.brand_id==='enbishan'&&window.enbishanPinLink?window.enbishanPinLink(fd.get('map_url')):fd.get('map_url').trim()})).location;}
        catch(error){
          const lat=Number(fd.get('lat')),lng=Number(fd.get('lng'));
          if(!fd.get('lat').trim()||!fd.get('lng').trim()||!Number.isFinite(lat)||!Number.isFinite(lng)||Math.abs(lat)>90||Math.abs(lng)>180)throw error;
          if(!window.confirm(tr('تعذر قراءة الرابط. هل تؤكد استخدام الإحداثيات التي أدخلتها لموقع العميل؟','Could not read the link. Confirm using the coordinates you entered for the customer?')))throw error;
          location={lat,lng};
        }
      }
      else {
        if(!fd.get('lat').trim()||!fd.get('lng').trim())throw new Error(tr('أدخل رابط دبوس العميل أو إحداثياته.','Enter the customer pin link or coordinates.'));
        location={lat:Number(fd.get('lat')),lng:Number(fd.get('lng'))};
      }
      const phone=normalizedPhone(fd.get('phone'));
      if(!phone)throw new Error(tr('أدخل رقم جوال سعودي كاملًا.','Enter a complete Saudi mobile number.'));
      const body={brand_id:user.brand_id,branch_id:fd.get('branch_id'),service:'delivery',payment_method:fd.get('payment_method'),customer:{name:fd.get('name').trim()||'عميل',phone,neighborhood:fd.get('neighborhood'),address:fd.get('address'),location},notes:fd.get('notes'),items:cart.map(({label,...item})=>item)};
      if(complimentary){body.kind=fd.get('kind');body.reason=String(fd.get('reason')||'').trim();body.payment_method='cash';if(['compensation','completion'].includes(body.kind)){body.original_order_id=String(fd.get('original_order_id')||'').trim();body.original_invoice_number=String(fd.get('original_invoice_number')||'').trim();if(!body.original_order_id||!body.original_invoice_number)throw new Error(tr('أدخل معرف الطلب الأصلي ورقم فاتورته.','Enter the original order ID and invoice number.'));}if(!body.reason)throw new Error(tr('اكتب السبب باختصار.','Enter a short reason.'));}
      const key=JSON.stringify(body);
      if(!review||review.key!==key){
        const {quote}=await mutation(complimentary?'/api/orders/complimentary/quote':'/api/orders/delivery-center/quote',body);
        review={key,total:quote.total_halalas};
        form.querySelector('#staff-review').innerHTML=`<div class="notice"><p>${esc(tr('الأصناف','Subtotal'))}: <b>${esc(money(quote.subtotal_halalas))}</b></p><p>${esc(tr('التوصيل','Delivery'))}: <b>${esc(money(quote.delivery_fee_halalas))}</b></p><p>${esc(tr('الإجمالي','Total'))}: <b>${esc(money(quote.total_halalas))}</b></p><p>${esc(tr('راجع البيانات مع العميل ثم أكد الطلب.','Review with the customer, then confirm.'))}</p></div>`;
        if(complimentary){const kind=form.querySelector('[name=kind]');form.querySelector('#staff-review').textContent=kind.options[kind.selectedIndex].textContent;}
        form.querySelector('[type=submit]').textContent=complimentary?tr('اعتماد أمر التنفيذ','Authorize fulfillment'):tr('تأكيد وإنشاء الطلب','Confirm and create order');return;
      }
      const result=await mutation(complimentary?'/api/orders/complimentary/authorizations':'/api/orders/delivery-center',{...body,expected_total_halalas:review.total});
      closeModal();if(complimentary){await ctx.onAuthorized?.(result.authorization);return;}await onCreated(result.order.id);
    });
    const form=document.querySelector('#staff-order-form'),select=form.querySelector('#staff-product'),options=form.querySelector('#staff-options'),add=form.querySelector('#staff-add');
    if(ctx.priorDelivery){
      form.querySelector('p.notice').textContent=tr('طلب عنبيشن منفذ سابقًا. أضف الأصناف كما في المرجع الأصلي؛ الحفظ يثبت التسليم والتحصيل السابق ولا يرسل طلب تجهيز جديدًا.','Previously fulfilled Enbishan order. Enter the original items; saving records prior delivery and collection without a new preparation ticket.');
      form.elements.payment_method.closest('label').hidden=true;
    }
    if(morning){
      form.querySelector('p.notice').textContent=user.brand_id==='enbishan'?tr('طلب واتساب — عنبيشن ١، حفر الباطن. أدخل بيانات العميل وموقعه كما أرسلها. تسجيل الطلب لا يوثّق الجوال.','WhatsApp order — Enbishan 1, Hafar Al Batin. Enter customer details and location as received. This does not verify mobile ownership.'):tr('طلب واتساب — صباحي حفر الباطن، تجهيز فرع 2. يصل للمحضّر كطلب جديد بانتظار القبول. أدخل بيانات العميل وموقعه كما أرسلها؛ الجوال غير موثق بهذه العملية.','WhatsApp order — Hafar morning, prepared at Branch 2. It reaches the preparer as a new order awaiting acceptance. Enter the customer details and location as provided; this does not verify mobile ownership.');
      form.elements.branch_id.disabled=true;
      form.addEventListener('formdata',event=>event.formData.set('branch_id',allowed[0].id));
    }
    if(complimentary){
      form.querySelector('p.notice').textContent=tr('أمر تنفيذ معتمد من الإدارة. ينفذه مدير التوصيل مرة واحدة؛ لا مبالغ على العميل أو السائق. السبب ورابط الفاتورة للإدارة.','Authorize one fulfillment for the delivery manager. No customer or driver collection; reason and original invoice stay internal.');
      const payment=form.elements.payment_method;payment.value='cash';payment.closest('label').hidden=true;
      const label=document.createElement('label');label.textContent=tr('النوع','Type');const kinds=document.createElement('select');kinds.name='kind';
      for(const [value,ar,en] of [['hospitality','ضيافة','Hospitality'],['advertising','ضيافة إعلانية','Advertising hospitality'],['compensation','تعويض','Compensation'],['completion','استكمال طلب','Order completion']]){const option=document.createElement('option');option.value=value;option.textContent=tr(ar,en);kinds.append(option);}label.append(kinds);payment.closest('label').after(label);
      const original=document.createElement('div');original.className='full form-columns';original.innerHTML=input(tr('معرف الطلب الأصلي','Original order ID'),'original_order_id')+input(tr('رقم الفاتورة الأصلية','Original invoice number'),'original_invoice_number');label.after(original);const showOriginal=()=>{original.hidden=!['compensation','completion'].includes(kinds.value);for(const field of original.querySelectorAll('input'))field.required=!original.hidden;};kinds.addEventListener('change',showOriginal);showOriginal();
      const approvals=document.createElement('button');approvals.type='button';approvals.className='quiet full';approvals.textContent=tr('الأوامر المعتمدة / إلغاء أمر غير منفذ','Pending approvals / revoke unused order');approvals.onclick=()=>window.KPSCustomerOrder.approved(ctx).catch(fail);form.prepend(approvals);
      const reason=document.createElement('label');reason.className='full';reason.textContent=tr('سبب الأمر — للإدارة فقط ولا يطبع للعميل','Authorization reason — internal, never on customer receipt');const reasonInput=document.createElement('textarea');reasonInput.name='reason';reasonInput.required=true;reasonInput.maxLength=1000;reason.append(reasonInput);form.elements.notes.closest('label').before(reason);form.elements.notes.placeholder=tr('ملاحظة تجهيز للفرع أو العميل — اختياري','Preparation or customer note — optional');
    }
    const fail=e=>{form.querySelector('.form-error').textContent=e.message;};
    function invalidate(){review=null;form.querySelector('#staff-review').textContent='';form.querySelector('[type=submit]').textContent=tr('مراجعة الإجمالي','Review total');}
    form.addEventListener('input',invalidate);form.addEventListener('change',invalidate);
    const lookupBox=form.querySelector('#staff-customer-lookup');
    if(morning)lookupBox.textContent=tr('أدخل بيانات العميل من محادثة الواتساب. سجل العملاء السابق غير متاح بهذه الصلاحية.','Enter customer details from the WhatsApp conversation. Previous customer history is not available with this access.');
    function compactPhone(value){return String(value).replace(/[٠-٩]/g,d=>String('٠١٢٣٤٥٦٧٨٩'.indexOf(d))).replace(/[۰-۹]/g,d=>String('۰۱۲۳۴۵۶۷۸۹'.indexOf(d))).replace(/[\s()\-\u061c\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]/g,'');}
    function normalizedPhone(value){const phone=compactPhone(value);return /^0?5[0-9]{8}$/.test(phone)?'+966'+phone.replace(/^0/,''):/^\+?9665[0-9]{8}$/.test(phone)?'+'+phone.replace(/^\+/,''):/^009665[0-9]{8}$/.test(phone)?'+'+phone.slice(2):null;}
    const phoneInput=form.elements.phone;
    // Remove presentation characters without rewriting the country code while
    // the user edits, or moving the selection to the end of the field.
    phoneInput.addEventListener('input',()=>{
      const value=phoneInput.value,clean=compactPhone(value);
      if(value===clean)return;
      const start=compactPhone(value.slice(0,phoneInput.selectionStart)).length;
      const end=compactPhone(value.slice(0,phoneInput.selectionEnd)).length;
      const direction=phoneInput.selectionDirection;
      phoneInput.value=clean;phoneInput.setSelectionRange(start,end,direction);
    });
    // Clean before maxlength is applied, including WhatsApp's invisible markers.
    phoneInput.addEventListener('paste',event=>{
      if(!event.clipboardData)return;
      const text=compactPhone(event.clipboardData.getData('text'));
      const start=phoneInput.selectionStart,end=phoneInput.selectionEnd;
      if(phoneInput.value.length-(end-start)+text.length>phoneInput.maxLength)return;
      event.preventDefault();phoneInput.setRangeText(text,start,end,'end');
      phoneInput.dispatchEvent(new Event('input',{bubbles:true}));
    });
    async function lookupCustomer(){const seq=++lookupSequence,phone=normalizedPhone(form.elements.phone.value);if(!phone){lookupBox.textContent=tr('أدخل رقم جوال سعودي كاملًا.','Enter a complete Saudi mobile number.');return;}lookupBox.textContent=tr('جارٍ البحث…','Searching…');try{const data=await api('/api/orders/customer-lookup?'+new URLSearchParams({phone,branch_id:form.elements.branch_id.value}));if(seq!==lookupSequence||!form.isConnected)return;const contacts=data.contacts||[];lookupBox.innerHTML=`<p>${esc(contacts.length?data.ambiguous?tr('توجد بيانات متعددة؛ اختر البيانات المناسبة بعد تأكيدها مع العميل. لا يتم دمج الحسابات.','Multiple records found. Confirm with the customer and choose the appropriate details. Accounts are not merged.'):tr('بيانات مسجلة — اختر العنوان بعد تأكيده مع العميل.','Saved details — confirm the address with the customer before selecting.'):tr('رقم جديد؛ تحفظ بيانات العميل عند تأكيد أول طلب.','New number. Customer details are saved when the first order is confirmed.'))}</p><p class="small-text">${esc(tr('الجوال غير موثق بهذه العملية.','This operation does not verify mobile ownership.'))}</p>`;contacts.forEach(contact=>{const addresses=contact.addresses?.length?contact.addresses:[contact];addresses.forEach(address=>{const item={...contact,...address};const button=document.createElement('button');button.type='button';button.className='quiet customer-address-choice';button.textContent=[item.name,item.phone,item.neighborhood,item.address,item.location?`${item.location.lat}, ${item.location.lng}`:''].filter(Boolean).join(' · ');button.addEventListener('click',()=>{if(normalizedPhone(form.elements.phone.value)!==phone)return;selectedContactPhone=phone;for(const key of ['name','address','neighborhood'])form.elements[key].value=item[key]||'';form.elements.lat.value=item.location?.lat??'';form.elements.lng.value=item.location?.lng??'';form.elements.map_url.value='';invalidate();lookupBox.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b===button)));});lookupBox.append(button);});});}catch(e){if(seq===lookupSequence)lookupBox.textContent=e.message;}}
    function clearSelectedContact(){if(!selectedContactPhone)return;selectedContactPhone=null;for(const key of ['name','address','neighborhood','lat','lng','map_url'])form.elements[key].value='';invalidate();}
    if(!morning&&user.role!=='admin'){
      form.elements.phone.addEventListener('input',()=>{if(selectedContactPhone&&normalizedPhone(form.elements.phone.value)!==selectedContactPhone)clearSelectedContact();++lookupSequence;clearTimeout(lookupTimer);lookupBox.textContent=tr('أدخل الجوال كاملًا للبحث.','Enter the complete mobile to search.');lookupTimer=setTimeout(lookupCustomer,400);});
      form.elements.branch_id.addEventListener('change',()=>{clearSelectedContact();++lookupSequence;clearTimeout(lookupTimer);lookupCustomer();});
    }
    function productGroups(product){
      const groups=product?.option_groups||[];
      if(user.brand_id!=='enbishan')return groups;
      const rank=value=>{
        const name=String(value.name||value.name_en||'').trim();
        return /^(صغير|small)(?:$|\s|·)/i.test(name)?0:/^(وسط|متوسط|medium)(?:$|\s|·)/i.test(name)?1:/^(كبير|large)(?:$|\s|·)/i.test(name)?2:3;
      };
      return groups.map(group=>group.code==='SIZE'?{...group,values:[...(group.values||[])].sort((a,b)=>rank(a)-rank(b))}:group);
    }
    function fixedSingleSize(group){
      const values=group.values||[];
      return user.brand_id==='enbishan'&&group.code==='SIZE'&&values.length===1
        &&values[0].available!==false&&values[0].enabled!==false
        &&(/^(فردي|فردية|single)$/i.test(String(values[0].name||'').trim())
          ||/^single$/i.test(String(values[0].name_en||'').trim()));
    }
    function mahashiFamily(p){return enbishan?.mahashiIds.includes(p?.id)?products.filter(item=>enbishan.mahashiIds.includes(item.id)):[];}
    function displayProducts(){const family=products.filter(p=>enbishan?.mahashiIds.includes(p.id));const first=family.find(p=>p.id===enbishan.mahashiIds[0])||family[0];return products.filter(p=>!family.includes(p)||p===first);}
    function cardPrice(p){const family=mahashiFamily(p);return family.length?Math.min(...family.map(item=>item.price_halalas)):p.price_halalas;}
    function sizePicker(p){const family=mahashiFamily(p);if(family.length<2)return '';return `<fieldset class="staff-mahashi-sizes"><legend>${esc(tr('حجم محاشي مشكل','Mixed mahashi size'))}</legend>${[...family].sort((a,b)=>enbishan.mahashiIds.indexOf(b.id)-enbishan.mahashiIds.indexOf(a.id)).flatMap(item=>(productGroups(item).find(g=>g.code==='SIZE')?.values||[]).map(v=>{const prices=(item.variant_price_matrix||[]).filter(row=>row.options?.SIZE===(v.code||v.id));return `<button type="button" class="quiet" data-mahashi-product="${esc(item.id)}" data-mahashi-size="${esc(v.code||v.id)}" aria-pressed="false"${v.available===false||v.enabled===false?' disabled':''}>${esc(v.name)} · ${esc(money(prices.length?Math.min(...prices.map(row=>row.price_halalas)):item.price_halalas))}</button>`;})).join('')}</fieldset>`;}
    function selectedDescription(){if(!enbishan)return;const p=products.find(p=>p.id===select.value);if(!p)return;const i=productGroups(p).findIndex(g=>g.code==='SIZE');const chosen=options.querySelector(`[data-group="${i}"]:checked`);const size=productGroups(p)[i]?.values?.find(v=>(v.code||v.id)===chosen?.value);const summary=form.querySelector('#staff-selected-product');summary.textContent=tr('خيارات وملاحظات: ','Options and notes: ')+p.name+' — '+enbishan.describe({...p,brand_id:'enbishan'},size);if(size){const rows=(p.variant_price_matrix||[]).filter(row=>row.options?.SIZE===(size.code||size.id));if(rows.length)summary.textContent+=' · '+money(Math.min(...rows.map(row=>row.price_halalas)));}}
    function grapeOptions(group,index){
      if(!enbishan||group.code!=='FLAVOUR')return '';
      const values=group.values||[],pairs=values.filter(v=>v.code?.startsWith('pair-'));
      const mixed=values.find(v=>v.name==='مشكل');
      const singles=values.filter(v=>['دبس رمان','سبايسي','ليمون'].includes(v.name));
      if(pairs.length!==3||singles.length!==3||!mixed)return '';
      return `<fieldset data-grape-group="${index}"><legend>${esc(tr('نكهات ورق العنب','Grape leaf flavours'))}</legend>${values.map(v=>`<input type="checkbox" hidden data-group="${index}" value="${esc(v.code)}">`).join('')}${[...singles,mixed].map(v=>`<label><input type="checkbox" data-grape-pick="${index}" value="${esc(v.code)}"${v.available===false||v.enabled===false?' disabled':''}>${esc(tr(v.name,v.name_en||v.name))}</label>`).join('')}</fieldset>`;
    }
    options.addEventListener('change',event=>{
      const input=event.target;if(!input.matches('input[data-grape-pick]'))return;
      const index=input.dataset.grapePick,p=products.find(p=>p.id===select.value),group=productGroups(p)[Number(index)];
      const values=group.values||[],mixed=values.find(v=>v.name==='مشكل');
      const inputs=[...options.querySelectorAll(`[data-grape-pick="${index}"]`)];
      if(input.checked){
        if(input.value===mixed.code)inputs.forEach(other=>{if(other!==input)other.checked=false;});
        else inputs.find(other=>other.value===mixed.code).checked=false;
      }
      const picks=inputs.filter(other=>other.checked),names=picks.map(other=>values.find(v=>v.code===other.value).name);
      const match=values.find(v=>v.available!==false&&v.enabled!==false&&v.name.split(' + ').length===names.length&&v.name.split(' + ').every(name=>names.includes(name)));
      for(const hidden of options.querySelectorAll(`[data-group="${index}"]`))hidden.checked=hidden.value===match?.code;
      for(const other of inputs){const value=values.find(v=>v.code===other.value);other.disabled=value.available===false||value.enabled===false||(other.value!==mixed.code&&!other.checked&&picks.length===2);}
      selectedDescription();invalidate();
    });
    function drawOptions(){const p=products.find(p=>p.id===select.value);form.querySelector('#staff-selected-product').textContent=p?tr('خيارات وملاحظات: ','Options and notes: ')+p.name:'';options.innerHTML=sizePicker(p)+productGroups(p).map((g,i)=>grapeOptions(g,i)|| (fixedSingleSize(g)?`<input type="checkbox" hidden checked data-group="${i}" value="${esc(g.values[0].code||g.values[0].id)}">`:`<fieldset><legend>${esc(g.name)} · ${esc(tr('الاختيارات','Selections'))} ${g.min_select??(g.required===false?0:1)}–${g.max_select??1}</legend>${(g.values||[]).filter(v=>v.available!==false&&v.enabled!==false).map(v=>`<label><input type="checkbox" data-group="${i}" value="${esc(v.code||v.id)}">${esc(v.name)} ${enbishan&&g.code==='SIZE'?esc(money(Math.min(...(p.variant_price_matrix||[]).filter(row=>row.options?.SIZE===(v.code||v.id)).map(row=>row.price_halalas).concat((p.variant_price_matrix||[]).some(row=>row.options?.SIZE===(v.code||v.id))?[]:[p.price_halalas])))):''} ${Number(v.price_delta_halalas)?`(+${esc(money(v.price_delta_halalas))})`:''}</label>`).join('')}</fieldset>`)).join('');add.disabled=!p;if(mahashiFamily(p).length>1){const index=productGroups(p).findIndex(g=>g.code==='SIZE');for(const input of options.querySelectorAll(`[data-group="${index}"]`))input.closest('fieldset')?.setAttribute('hidden','');}selectedDescription();}
    options.addEventListener('click',event=>{const button=event.target.closest('[data-mahashi-product]');if(!button||button.disabled)return;const previous=select.value;select.value=button.dataset.mahashiProduct;if(previous!==select.value)drawOptions();const p=products.find(p=>p.id===select.value),index=productGroups(p).findIndex(g=>g.code==='SIZE');for(const input of options.querySelectorAll(`[data-group="${index}"]`))input.checked=input.value===button.dataset.mahashiSize;for(const other of options.querySelectorAll('[data-mahashi-product]'))other.setAttribute('aria-pressed',String(other.dataset.mahashiProduct===select.value&&other.dataset.mahashiSize===button.dataset.mahashiSize));selectedDescription();invalidate();});
    options.addEventListener('change',event=>{if(!enbishan||!event.target.matches('input[data-group]'))return;const input=event.target,p=products.find(p=>p.id===select.value),group=productGroups(p)[Number(input.dataset.group)];if((group.max_select??1)===1&&input.checked)for(const other of options.querySelectorAll(`[data-group="${input.dataset.group}"]`))if(other!==input)other.checked=false;const selectedChoices=[...options.querySelectorAll('input[data-group]:checked')].filter(i=>productGroups(p)[Number(i.dataset.group)]?.code.startsWith('CHOICE_'));for(const other of options.querySelectorAll('input[data-group]')){const g=productGroups(p)[Number(other.dataset.group)];if(g?.code.startsWith('CHOICE_'))other.disabled=!other.checked&&selectedChoices.some(i=>i.dataset.group!==other.dataset.group&&i.value===other.value);}selectedDescription();});
    function photoUrl(value){try{const url=new URL(value||'',location.origin);return value&&(url.protocol==='https:'||url.origin===location.origin)?url.href:null;}catch{return null;}}
    function drawMenu(){
      const displayed=displayProducts();let visibleProducts=displayed;if(enbishan)for(const p of displayed){const category=menuCategory(p);if(!menuCategories.some(([key])=>key===category))menuCategories.push([category,category,category]);}
      if(groupedMenu){
        if(user.brand_id==='kps')menuCategories=kpsCategories(displayed);
        const matches=(p,key)=>key==='all'||menuCategory(p)===key;
        const counts=new Map(menuCategories.map(([key])=>[key,displayed.filter(p=>matches(p,key)).length]));
        if(!counts.get(activeMenuCategory))activeMenuCategory=menuCategories.find(([key])=>counts.get(key))?.[0]||'all';
        const categories=form.querySelector('#staff-menu-categories');
        categories.innerHTML=menuCategories.filter(([key])=>counts.get(key)).map(([key,ar,en])=>`<button type="button" id="staff-menu-category-${key}" class="quiet${key===activeMenuCategory?' active':''}" data-menu-category="${key}" aria-pressed="${key===activeMenuCategory}" aria-controls="staff-menu"${counts.get(key)?'':' disabled'}>${esc(tr(ar,en))} <span>${counts.get(key)}</span></button>`).join('');
        visibleProducts=displayed.filter(p=>matches(p,activeMenuCategory));
        form.querySelector('#staff-menu').setAttribute('aria-labelledby','staff-menu-category-'+activeMenuCategory);
        if(!visibleProducts.some(p=>p.id===select.value)&&visibleProducts.length){select.value=visibleProducts[0].id;form.elements.item_note.value='';drawOptions();}
      }
      form.querySelector('#staff-menu').innerHTML=visibleProducts.map(p=>{const photo=photoUrl(enbishan?enbishan.cover({...p,brand_id:'enbishan'}).image_url:p.image_url);return `<article class="staff-menu-card"><button type="button" class="staff-menu-photo quiet" data-menu-add="${esc(p.id)}" aria-label="${esc(tr('إضافة حبة من ','Add one ')+p.name)}">${photo?`<img src="${esc(photo)}" alt="${esc(p.name)}" loading="lazy">`:`<span>${esc(p.name)}</span>`}</button><strong>${esc(p.name)}</strong>${enbishan?`<p class="staff-menu-description">${esc(enbishan.describe({...p,brand_id:'enbishan'}))}</p>`:''}<span>${enbishan&&(mahashiFamily(p).length>1||(productGroups(p).find(g=>g.code==='SIZE')?.values||[]).length>1)?esc(tr('يبدأ من ','From ')):''}${esc(money(cardPrice(p)))}</span><div class="staff-menu-quantity"><button type="button" class="quiet" data-menu-minus="${esc(p.id)}" aria-label="${esc(tr('إنقاص حبة من ','Remove one ')+p.name)}">−</button><output data-product-count="${esc(p.id)}" aria-live="polite">0</output><button type="button" class="quiet" data-menu-add="${esc(p.id)}" aria-label="${esc(tr('زيادة حبة من ','Increase one ')+p.name)}">+</button></div></article>`;}).join('');updateCounts();}
    function updateCounts(){for(const count of form.querySelectorAll('[data-product-count]'))count.textContent=String(cart.filter(item=>(item.product_id===count.dataset.productCount||(enbishan?.mahashiIds.includes(count.dataset.productCount)&&enbishan.mahashiIds.includes(item.product_id)))).reduce((sum,item)=>sum+item.quantity,0));}
    async function load(){const seq=++sequence;add.disabled=true;select.disabled=true;form.querySelector('#staff-menu').replaceChildren();form.querySelector('#staff-menu-categories').replaceChildren();try{const d=await api(`/api/catalog?brand_id=${encodeURIComponent(user.brand_id)}&branch_id=${encodeURIComponent(form.elements.branch_id.value)}&service=delivery`);if(seq!==sequence||!form.isConnected)return;products=d.products.filter(p=>p.available);if(user.brand_id==='kps')activeMenuCategory='all';select.innerHTML=products.map(p=>`<option value="${esc(p.id)}">${esc(p.name)} — ${esc(money(p.price_halalas))}</option>`).join('');drawOptions();drawMenu();}catch(e){if(seq===sequence)fail(e);}finally{if(seq===sequence)select.disabled=false;}}
    function drawCart(){form.querySelector('#staff-cart').innerHTML=cart.map((item,i)=>`<div class="actions"><span>${esc(item.label)} × ${item.quantity}${item.note?` · ${esc(item.note)}`:''}</span><button type="button" class="quiet" data-cart-minus="${i}" aria-label="${esc(tr('إنقاص ','Decrease ')+item.label)}">−</button><button type="button" class="quiet" data-cart-plus="${i}" aria-label="${esc(tr('زيادة ','Increase ')+item.label)}">+</button><button type="button" class="quiet" data-remove="${i}">${esc(tr('حذف','Remove'))}</button></div>`).join('');updateCounts();invalidate();}
    function selectedItem(quantity){const p=products.find(p=>p.id===select.value);if(!p)throw new Error(tr('اختر الصنف.','Select an item.'));if(!Number.isInteger(quantity)||quantity<1||quantity>50)throw new Error(tr('الكمية من 1 إلى 50.','Quantity must be 1–50.'));const choices={},labels=[];for(const [i,g] of productGroups(p).entries()){const selected=[...options.querySelectorAll(`[data-group="${i}"]:checked`)].map(x=>x.value);if(selected.length<(g.min_select??(g.required===false?0:1))||selected.length>(g.max_select??1)){options.focus();throw new Error(tr('راجع اختيارات ','Check selections for ')+g.name);}if(enbishan&&g.code.startsWith('CHOICE_')&&Object.entries(choices).some(([code,values])=>code.startsWith('CHOICE_')&&values.some(v=>selected.includes(v))))throw new Error(tr('اختر ٣ أنواع مختلفة من المحاشي.','Choose 3 different stuffed vegetables.'));choices[g.code||g.id]=selected;labels.push(...selected.map(code=>g.values.find(v=>(v.code||v.id)===code)?.name||code));}return {product_id:p.id,quantity,units:Array.from({length:quantity},()=>({options:structuredClone(choices)})),note:form.elements.item_note.value,label:p.name+(labels.length?' · '+labels.join(' / '):'')};}
    function sameVariant(a,b){return a.product_id===b.product_id&&a.note===b.note&&JSON.stringify(a.units[0].options)===JSON.stringify(b.units[0].options);}
    function changeQuantity(item,delta){const next=item.quantity+delta;if(next>50)throw new Error(tr('الكمية القصوى لنفس الاختيارات 50.','Maximum quantity for the same options is 50.'));if(next<=0){cart.splice(cart.indexOf(item),1);return;}const choices=item.units[0].options;item.quantity=next;item.units=Array.from({length:next},()=>({options:structuredClone(choices)}));}
    function addSelected(quantity){const candidate=selectedItem(quantity),existing=cart.find(item=>sameVariant(item,candidate));if(existing)changeQuantity(existing,quantity);else{if(cart.length>=50)throw new Error(tr('وصلت للحد الأقصى للأصناف.','Maximum item rows reached.'));cart.push(candidate);}drawCart();form.querySelector('.form-error').textContent='';}
    add.addEventListener('click',()=>{try{addSelected(Number(form.elements.item_quantity.value));}catch(e){fail(e);}});
    form.querySelector('#staff-menu').addEventListener('click',e=>{const button=e.target.closest('[data-menu-add],[data-menu-minus]');if(!button||select.disabled)return;try{const id=button.dataset.menuAdd||button.dataset.menuMinus;if(select.value!==id&&!(enbishan?.mahashiIds.includes(id)&&enbishan.mahashiIds.includes(select.value))){select.value=id;form.elements.item_note.value='';drawOptions();}if(button.dataset.menuAdd)addSelected(1);else{const candidate=selectedItem(1),existing=cart.find(item=>sameVariant(item,candidate));if(existing){changeQuantity(existing,-1);drawCart();}}}catch(error){fail(error);options.scrollIntoView({block:'nearest'});options.focus({preventScroll:true});}});
    form.querySelector('#staff-cart').addEventListener('click',e=>{const b=e.target.closest('[data-remove],[data-cart-minus],[data-cart-plus]');if(!b)return;try{if(b.dataset.remove!==undefined)cart.splice(Number(b.dataset.remove),1);else{const index=Number(b.dataset.cartPlus??b.dataset.cartMinus),item=cart[index];if(item)changeQuantity(item,b.dataset.cartPlus!==undefined?1:-1);}drawCart();form.querySelector('.form-error').textContent='';}catch(error){fail(error);}});
    form.querySelector('#staff-menu-categories').addEventListener('click',event=>{
      const button=event.target.closest('[data-menu-category]');if(!groupedMenu||!button||button.disabled||select.disabled)return;
      activeMenuCategory=button.dataset.menuCategory;drawMenu();
      form.querySelector('[data-menu-category="'+activeMenuCategory+'"]').focus({preventScroll:true});
      form.querySelector('#staff-menu').scrollTop=0;
    });
    select.addEventListener('change',()=>{form.elements.item_note.value='';drawOptions();if(groupedMenu){activeMenuCategory=menuCategory(products.find(p=>p.id===select.value)||{});drawMenu();}});form.elements.branch_id.addEventListener('change',load);await load();
  },approved:async function(ctx){
    const {api,mutation,tr,esc,modal,closeModal,branches,onCreated,user}=ctx;
    const canApprove=user.role==='owner'||(user.effective_permissions||[]).includes('complimentary_approve');
    const data=await api('/api/orders/complimentary/authorizations');
    const kinds={hospitality:tr('ضيافة','Hospitality'),advertising:tr('ضيافة إعلانية','Advertising hospitality'),compensation:tr('تعويض','Compensation'),completion:tr('استكمال طلب','Order completion')};
    const rows=data.authorizations||[];
    modal(tr('أوامر التنفيذ المعتمدة','Approved fulfillment orders'),`<div id="courtesy-approved"><p>${esc(tr('اختر الأمر المعتمد لإرساله للفرع. لا يلزم تحصيل مبلغ من العميل.','Choose an approved order to send to the branch. No customer collection is required.'))}</p>${rows.length?rows.map((row,index)=>`<section class="notice"><strong>${esc(kinds[row.payload.kind]||row.payload.kind)}</strong><p>${esc(branches.find(b=>b.id===row.branch_id)?.name||row.branch_id)} · ${esc(row.payload.customer.name)} · ${esc(row.payload.customer.phone)}</p><p>${esc(row.payload.customer.address||'')} · ${row.payload.items.reduce((n,item)=>n+item.quantity,0)} ${esc(tr('قطعة','items'))}</p>${user.role==='delivery_manager'?`<button type="button" data-courtesy-index="${index}">${esc(tr('تنفيذ الأمر المعتمد','Execute approved order'))}</button>`:''}${canApprove?`<button type="button" class="quiet" data-courtesy-revoke="${index}">${esc(tr('إلغاء الأمر غير المنفذ','Revoke unused approval'))}</button>`:''}</section>`).join(''):`<p>${esc(tr('لا توجد أوامر معتمدة بانتظار التنفيذ.','No approved orders awaiting execution.'))}</p>`}<p class="form-error" role="alert"></p></div>`);
    const panel=document.querySelector('#courtesy-approved');
    panel.addEventListener('click',async event=>{
      const revokeButton=event.target.closest('[data-courtesy-revoke]');
      if(revokeButton&&canApprove){
        const row=rows[Number(revokeButton.dataset.courtesyRevoke)];if(!row)return;
        modal(tr('إلغاء أمر غير منفذ','Revoke unused approval'),`<form><p>${esc(kinds[row.payload.kind])} · ${esc(row.payload.customer.name)}</p><label>${esc(tr('سبب الإلغاء','Revocation reason'))}<textarea name="reason" required minlength="5" maxlength="1000"></textarea></label><p class="form-error" role="alert"></p><button type="submit">${esc(tr('إلغاء مع حفظ السجل','Revoke and retain history'))}</button></form>`,async fd=>{await mutation('/api/orders/complimentary/authorizations/'+encodeURIComponent(row.id)+'/revoke',{reason:fd.get('reason')});await window.KPSCustomerOrder.approved(ctx);});return;
      }
      const button=event.target.closest('[data-courtesy-index]');if(!button||button.disabled)return;
      const row=rows[Number(button.dataset.courtesyIndex)];if(!row)return;
      button.disabled=true;
      try{
        const body={...row.payload,authorization_id:row.id,expected_total_halalas:0};
        const result=await mutation('/api/orders/complimentary',body);
        closeModal();await onCreated(result.order.id);
      }catch(error){panel.querySelector('.form-error').textContent=error.message;button.disabled=false;}
    });
  }};
})();
