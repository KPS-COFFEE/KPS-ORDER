/* Accounting reads the same scoped report contract used by PDF and XLSX. */
window.KPSAccounting={async open(ctx){
  const {api,mutation,tr,esc,money,heading,modal,closeModal,cents,user,lang}=ctx;
  const host=document.querySelector('#content');
  const scopedUrl=path=>{if(!ctx.brand)return path;const url=new URL(path,location.origin);url.searchParams.set('operations_brand',ctx.brand);return url.pathname+url.search;};
  const scopeLinks=()=>{if(!ctx.brand)return;for(const link of host.querySelectorAll('a[href^="/api/accounting/"]')){const url=new URL(link.href,location.origin);url.searchParams.set('operations_brand',ctx.brand);link.href=url.pathname+url.search;}};
  if(host.__accountingLinkObserver)host.__accountingLinkObserver.disconnect();
  if(ctx.brand){const observer=new MutationObserver(scopeLinks);observer.observe(host,{childList:true,subtree:true});host.__accountingLinkObserver=observer;}

  const session=host.accountingSession=Symbol();
  const options={...await api('/api/accounting/options'),accountingSession:session};
  if(!user||!host.isConnected||host.accountingSession!==options.accountingSession)return;
  const text=(ar,en)=>esc(tr(ar,en));
  const groups={complimentary:tr('الطلبات الصفرية والضيافة والتعويض والاستكمال والإلغاء والطباعة','Zero-value orders, hospitality, compensation, completion, cancellations and reprints'),driver_incentives:tr('استحقاق السائقين اليومي والشهري','Daily and monthly driver entitlement'),driver_incentive_details:tr('تفاصيل وأسباب الاستحقاق','Entitlement details and reasons'),daily:tr('إجمالي يوم التشغيل','Operational day totals'),branch:tr('حسب الفروع','By branch'),items:tr('حسب الأصناف','By item'),driver:tr('حسب السائق','By driver'),driver_daily:tr('عداد السائق اليومي','Daily driver counter'),deficits:tr('العجز والزيادة','Shortages and surpluses'),actions:tr('المرتجعات والإلغاءات والمعالجات','Refunds, cancellations and treatments')};
  groups.driver_statement=tr('كشف السواقين','Driver statements');
  const view=ctx.view||{};
  let tab=options.can_report?(view.tab||'settlements'):'cases',data=null,frozen=view.frozen||'',busy=false;
  if(tab==='matching')tab='settlements';
  const filters=Object.assign({start:options.today,end:options.today,group:ctx.initialStatement?'driver_statement':'daily',city:'',branch_ids:[],driver_ids:[],variance:'all',driver_id:'',product_id:'',subject_id:'',category:'',status:''},view.filters||{});view.filters=filters;
  if(ctx.initialStatement){tab='reports';filters.group='driver_statement';filters.driver_id='';filters.product_id='';}
  const opt=(rows,key='id',label='name',selected='')=>rows.map(r=>`<option value="${esc(r[key])}" ${Array.isArray(selected)?selected.includes(r[key])?'selected':'':selected===r[key]?'selected':''}>${esc(r[label])}</option>`).join('');
  const enumOptions=(obj,selected='')=>Object.entries(obj).map(([k,v])=>`<option value="${esc(k)}" ${k===selected?'selected':''}>${esc(v[lang==='en'?1:0])}</option>`).join('');
  const sections={
    settlements:['01','افتح الشفت لمراجعة وإقفال إجراءات السواقين','Open a shift to review and close driver procedures'],
    matching:['02','مراجعة تقفيلة المدير ومطابقتها ماليًا','Review and financially match manager closures'],
    reports:['03','المبيعات والتحصيل والفروقات','Sales, collections and variances'],
    cases:['04','تسجيل الملاحظات ومتابعة المعالجة','Record incidents and track follow-up'],
    months:['05','الرجوع إلى الكشوف الشهرية المعتمدة','View approved monthly statements'],
    policy:['06','تحديد صلاحية المتابعة والمسؤول عنها','Manage follow-up responsibility and access']
  };
  const button=(action,ar,en)=>{
    const section=sections[action];
    if(section)return `<button type="button" class="ac-section-card" data-ac="${action}" ${['reports','cases','matching','settlements'].includes(action)?`aria-pressed="${tab===action}"`:''}><span class="ac-section-mark" aria-hidden="true">${section[0]}</span><span class="ac-section-copy"><span class="ac-section-title">${text(ar,en)}</span><span class="ac-section-subtitle">${text(section[1],section[2])}</span></span><span class="ac-section-arrow" aria-hidden="true">‹</span></button>`;
    return `<button type="button" data-ac="${action}">${text(ar,en)}</button>`;
  };
  const field=(name,label,type='text',value='',extra='')=>`<label>${esc(label)}<input name="${name}" type="${type}" value="${esc(value)}" ${extra}></label>`;
  const select=(name,label,content,extra='')=>`<label>${esc(label)}<select name="${name}" ${extra}>${content}</select></label>`;
  const any=`<option value="">${text('الكل','All')}</option>`;
  heading(tr(ctx.initialStatement?'كشف السواقين':'المحاسبة والمتابعة',ctx.initialStatement?'Driver statements':'Accounting & follow-up'),tr('تقارير الفروع ومراجعة العجز ومتابعة الملاحظات','Branch reports, variance reviews and incident tracking'));
  function effectiveBranches(){return filters.branch_ids.length?filters.branch_ids:filters.city?options.branches.filter(b=>b.city===filters.city).map(b=>b.id):[];}
  function query(format='json'){
    const p=new URLSearchParams({start:filters.start,end:filters.end,branch_ids:effectiveBranches().join(','),lang,format});
    if(tab==='cases'){p.set('subject_id',filters.subject_id);p.set('category',filters.category);p.set('status',filters.status);}
    else{p.set('group',filters.group);p.set('driver_id',filters.driver_id);p.set('product_id',filters.group==='driver_statement'?'':filters.product_id);if(filters.group==='driver_statement'){p.set('driver_ids',filters.driver_ids.join(','));p.set('variance',filters.variance);}}
    return p;
  }
  function url(format='json'){
    if(frozen&&tab==='reports')return `/api/accounting/months/${encodeURIComponent(frozen)}?${new URLSearchParams({group:filters.group,driver_id:filters.driver_id,driver_ids:filters.group==='driver_statement'?filters.driver_ids.join(','):'',variance:filters.group==='driver_statement'?filters.variance:'all',format,lang})}`;
    return `/api/accounting/${tab==='cases'?'cases':'reports'}?${query(format)}`;
  }
  function shell(){
    host.innerHTML=`<section class="accounting${ctx.initialStatement?' ac-direct-statement':''}"><div class="ac-tabs">${options.can_report?button('settlements','شفتات مدير التوصيل','Delivery manager shifts')+button('reports','التقارير','Reports')+button('driver-statement','كشف السواقين','Driver statements'):''}${button('cases','ملاحظات ومخالفات المركبات والطلبات','Vehicle and order incidents')}${options.can_report?button('months','الأشهر المقفلة','Closed months'):''}${user.role==='owner'?button('policy','مسؤول متابعة الملاحظات','Incident follow-up authority'):''}</div><div id="ac-error" role="alert"></div><form id="ac-filters" class="panel ac-filters">${field('start',tr('من تاريخ تشغيلي','From operational date'),'date',filters.start,'required')}${field('end',tr('إلى تاريخ تشغيلي','To operational date'),'date',filters.end,'required')}${select('city',tr('المدينة','City'),any+[...new Set(options.branches.map(b=>b.city).filter(Boolean))].sort().map(city=>`<option value="${esc(city)}" ${filters.city===city?'selected':''}>${esc(city)}</option>`).join(''))}${select('branch_ids',tr('فروع التنفيذ — عدم التحديد يعني الكل','Fulfilment branches — none selected means all'),opt(options.branches.filter(b=>!filters.city||b.city===filters.city).map(b=>({...b,name:`${b.branch_no} · ${b.name}`})),'id','name',filters.branch_ids),'multiple')}${tab==='reports'?select('group',tr('التقرير','Report'),Object.entries(groups).map(([k,v])=>`<option value="${k}" ${filters.group===k?'selected':''}>${esc(v)}</option>`).join(''))+(filters.group==='driver_statement'?'':select('driver_id',tr('السائق','Driver'),any+opt(options.people.filter(p=>p.role==='driver'),'id','display_name',filters.driver_id)))+(filters.group==='driver_statement'?select('driver_ids',tr('اختر السائقين — بدون تحديد يعني الجميع','Select drivers — none means all'),opt(options.people.filter(p=>p.role==='driver'),'id','display_name',filters.driver_ids),'multiple size=5')+select('variance',tr('فلتر العجز','Shortage filter'),[['all','كل الأيام','All days'],['shortage_any','العجز فقط — معتمد وتحت المراجعة','Shortage only — approved and pending'],['shortage','أيام العجز المعتمد فقط','Approved shortage days'],['pending','عجز تحت المراجعة فقط','Shortage under review'],['outstanding','مبالغ لنا تحت المتابعة','Outstanding receivables']].map(([k,ar,en])=>`<option value="${k}" ${filters.variance===k?'selected':''}>${text(ar,en)}</option>`).join('')):select('product_id',tr('الصنف','Item'),any+opt(options.products,'id','name',filters.product_id))):select('subject_id',tr('الموظف المعني','Employee'),any+opt(options.people,'id','display_name',filters.subject_id))+select('category',tr('نوع الملاحظة','Incident type'),any+enumOptions(options.categories,filters.category))+select('status',tr('الحالة','Status'),any+enumOptions(options.states,filters.status))}<button type="submit">${text('تطبيق الفلاتر','Apply filters')}</button>${options.branches.some(b=>b.city==='حفر الباطن')?button('hafar-branches','كل فروع حفر الباطن','All Hafar Al-Batin branches'):''}${button('all-branches','كل الفروع','All branches')}${button('today','اليوم','Today')}${button('this-month','هذا الشهر','This month')}</form><div class="ac-actions">${tab==='reports'&&filters.group==='driver_statement'?button('print','طباعة الكشف','Print statement'):''}${button('pdf','تصدير PDF','Export PDF')}${button('xlsx','تصدير Excel','Export Excel')}${options.bank_matching_enabled&&options.can_review&&['owner','admin'].includes(user.role)?button('bank-matching','مطابقة دفعات الشبكة والبنك','Match POS batches and bank'):''}${options.can_review?button('new-case','تسجيل ملاحظة أو مخالفة','Record an incident'):''}${options.can_review&&tab==='reports'?button('close-month','إقفال شهر','Close a month'):''}</div><div id="ac-workspace"></div><p id="ac-description" class="ac-note"></p><div id="ac-results" aria-live="polite"></div></section>`;
    host.querySelector('[name=city]')?.addEventListener('change',async e=>{if(busy){e.target.value=filters.city;return;}const fd=new FormData(e.target.form);for(const k of Object.keys(filters))if(k==='driver_ids')filters[k]=fd.getAll(k);else if(k!=='branch_ids'&&fd.has(k))filters[k]=fd.get(k);filters.branch_ids=[];frozen='';shell();await guarded(load);});
    host.querySelector('[name=group]')?.addEventListener('change',async e=>{if(busy){e.target.value=filters.group;return;}const form=e.target.form,fd=new FormData(form),period=JSON.stringify([filters.start,filters.end,filters.branch_ids]);for(const key of Object.keys(filters)){if(key==='branch_ids'||key==='driver_ids'){if(form.elements.namedItem(key))filters[key]=fd.getAll(key);}else if(fd.has(key))filters[key]=fd.get(key);}if(filters.group==='driver_statement'){if(filters.driver_id&&!filters.driver_ids.length)filters.driver_ids=[filters.driver_id];filters.driver_id='';filters.product_id='';}if(period!==JSON.stringify([filters.start,filters.end,filters.branch_ids]))frozen='';shell();await guarded(load);});
    host.querySelector('#ac-filters').onsubmit=async e=>{e.preventDefault();if(busy)return;const fd=new FormData(e.target);const previous=JSON.stringify([filters.start,filters.end,filters.branch_ids]);for(const k of Object.keys(filters))if(k==='branch_ids'||k==='driver_ids')filters[k]=fd.getAll(k);else if(fd.has(k))filters[k]=fd.get(k);if(previous!==JSON.stringify([filters.start,filters.end,filters.branch_ids]))frozen='';await guarded(load);};
    host.querySelector('.accounting').onclick=async e=>{const b=e.target.closest('[data-ac]');if(!b)return;const branchForm=['hafar-branches','all-branches'].includes(b.dataset.ac)?host.querySelector('#ac-filters'):null;const branchDraft=branchForm?new FormData(branchForm):null;await guarded(async()=>{const a=b.dataset.ac;if(a==='driver-statement'){tab='reports';filters.group='driver_statement';filters.driver_id='';filters.product_id='';frozen='';shell();await load();}else if(a==='reports'||a==='cases'||a==='matching'||a==='settlements'){tab=a;frozen='';shell();await load();}else if(a==='hafar-branches'||a==='all-branches'){if(branchDraft){const fd=branchDraft;for(const k of Object.keys(filters))if(k==='driver_ids')filters[k]=fd.getAll(k);else if(k!=='branch_ids'&&fd.has(k))filters[k]=fd.get(k);}filters.city='';filters.branch_ids=a==='hafar-branches'?options.branches.filter(b=>b.city==='حفر الباطن').map(b=>b.id):[];if(a==='hafar-branches'&&!filters.branch_ids.length)throw new Error(tr('لا توجد فروع حفر الباطن ضمن صلاحياتك.','No Hafar Al-Batin branches within your permissions.'));frozen='';shell();await load();}else if(a==='today'||a==='this-month'){filters.start=a==='today'?options.today:options.today.slice(0,7)+'-01';filters.end=options.today;frozen='';shell();await load();}else if(a==='print')await printStatement();else if(a==='pdf'||a==='xlsx')await download(a);else if(a==='bank-matching')await window.KPSBankMatching.open({...ctx,start:filters.start,end:filters.end});else if(a==='new-case')newCase();else if(a==='review')review(b.dataset.id);else if(a==='detail')await detail(b.dataset.id);else if(a==='close-month')closeMonth();else if(a==='months')await showMonths();else if(a==='policy')policy();else if(a==='frozen'){frozen=b.dataset.id;tab='reports';shell();await load();}});};
    if(busy)syncBusyControls();
  }
  const busyDisabled=new WeakMap();
  function syncBusyControls(){
    host.querySelector('.accounting')?.setAttribute('aria-busy',String(busy));
    for(const control of host.querySelectorAll('[data-ac],#ac-filters input,#ac-filters select,#ac-filters textarea,#ac-filters button')){
      if(busy){if(!busyDisabled.has(control))busyDisabled.set(control,control.disabled);control.disabled=true;}
      else if(busyDisabled.has(control)){control.disabled=busyDisabled.get(control);busyDisabled.delete(control);}
    }
  }
  async function guarded(fn){if(busy)return;busy=true;syncBusyControls();try{const el=host.querySelector('#ac-error');if(el)el.textContent='';await fn();}catch(e){const el=host.querySelector('#ac-error');if(el)el.textContent=e.message;}finally{busy=false;syncBusyControls();view.tab=tab;view.frozen=frozen;}}
  async function loadMatching(){
    const result=await api('/api/accounting/manager-closures');
    if(!host.isConnected||tab!=='matching')return;
    host.querySelector('#ac-filters').hidden=true;host.querySelector('.ac-actions').hidden=true;
    host.querySelector('#ac-description').textContent=tr('التقفيلة معتمدة تشغيليًا. ثبّت مبلغ البنك واستلام الكاش ثم أكد المطابقة.','Closures are operationally approved. Verify bank and cash amounts, then confirm matching.');
    const rows=result.closures||[],status=r=>r.financial_status==='matched'?tr('معتمدة ماليًا — مطابقة','Financially approved — matched'):r.financial_status==='difference'?tr('فرق قيد المراجعة','Difference under review'):tr('بانتظار المطابقة المالية','Awaiting financial matching');
    host.querySelector('#ac-results').innerHTML=`<div class="ac-table"><table><thead><tr>${[tr('المدير / التقفيلة','Manager / closure'),tr('اليوم','Day'),tr('الشبكة المتوقعة','Expected bank'),tr('الكاش للتسليم','Cash to hand over'),tr('الحالة','Status'),tr('الإجراء','Action')].map(t=>`<th>${esc(t)}</th>`).join('')}</tr></thead><tbody>${rows.map(r=>`<tr><td>${esc(r.manager_name)}<br><small>${esc(r.label)}</small></td><td>${esc(r.day)}</td><td>${esc(money(r.expected_bank_halalas))}</td><td>${esc(money(r.expected_cash_halalas))}</td><td>${esc(status(r))}${r.note?`<br><small>${esc(r.note)}</small>`:''}${r.financial_status?`<br><small>${text('البنك المثبت','Verified bank')}: ${esc(money(r.bank_halalas))} · ${text('الكاش المثبت','Verified cash')}: ${esc(money(r.cash_halalas))}</small>`:''}</td><td>${options.can_review&&r.user_id!==user.id&&r.financial_status!=='matched'?`<button type="button" data-match-id="${esc(r.id)}">${text('تثبيت البنك والكاش','Verify bank and cash')}</button>`:''}</td></tr>`).join('')||`<tr><td colspan="6">${text('لا توجد تقفيلات ضمن نطاقك','No closures in your scope')}</td></tr>`}</tbody></table></div>`;
    host.querySelectorAll('[data-match-id]').forEach(b=>b.onclick=()=>{
      const r=rows.find(x=>x.id===b.dataset.matchId);
      modal(tr('مطابقة التقفيلة','Match closure'),`<form><p>${esc(r.manager_name)} · ${esc(r.label)}</p><p>${text('المتوقع: البنك','Expected: bank')} ${esc(money(r.expected_bank_halalas))} · ${text('الكاش','cash')} ${esc(money(r.expected_cash_halalas))}</p>${field('bank',tr('المبلغ المثبت من حساب البنك (ريال)','Verified bank amount (SAR)'),'number',r.bank_halalas==null?'':(r.bank_halalas/100).toFixed(2),'min="0" step="0.01" required')}${field('bank_reference',tr('مرجع كشف البنك — اكتب لا توجد عمليات إن كان صفرًا','Bank statement reference — no transactions if zero'),'text',r.bank_reference||'','required maxlength="200"')}${field('cash',tr('الكاش المستلم فعليًا (ريال)','Cash actually received (SAR)'),'number',r.cash_halalas==null?'':(r.cash_halalas/100).toFixed(2),'min="0" step="0.01" required')}${field('cash_reference',tr('مرجع استلام الكاش — اكتب لا يوجد كاش إن كان صفرًا','Cash receipt reference — no cash if zero'),'text',r.cash_reference||'','required maxlength="200"')}<label>${text('ملاحظة — مطلوبة عند وجود فرق','Note — required for a difference')}<textarea name="note" maxlength="2000">${esc(r.note||'')}</textarea></label><p class="form-error" role="alert"></p><button type="submit">${text('تأكيد المطابقة','Confirm matching')}</button></form>`,async(fd)=>{
        const bank=cents(fd.get('bank')),cash=cents(fd.get('cash')),note=String(fd.get('note')||'').trim();
        if((bank!==r.expected_bank_halalas||cash!==r.expected_cash_halalas)&&!note)throw new Error(tr('اكتب ملاحظة توضح الفرق.','Add a note explaining the difference.'));
        await mutation('/api/accounting/manager-closures/'+encodeURIComponent(r.id)+'/match',{bank_halalas:bank,cash_halalas:cash,bank_reference:fd.get('bank_reference'),cash_reference:fd.get('cash_reference'),note,expected_revision:r.revision});closeModal();await loadMatching();
      });
    });
  }
  async function loadDriverSettlements(){
    if(tab==='settlements'||tab==='matching'){
      const focus=view.openWorkShift;
      delete view.openWorkShift;
      if(focus){host.__managerFilters={search:'',status:'all'};}
      await loadManagerCards(focus);
      if(focus)Array.from(host.querySelectorAll('[data-manager-card]')).find(el=>el.dataset.managerCard===focus)?.scrollIntoView({block:'start'});
      return;
    }
    const result=await api('/api/accounting/driver-settlements?kind='+(tab==='matching'?'manager':'driver'));
    if(!host.isConnected||!['settlements','matching'].includes(tab))return;
    host.querySelector('#ac-filters').hidden=true;
    host.querySelector('.ac-actions').hidden=true;
    host.querySelector('#ac-description').textContent=tr('مرحلتان مستقلتان: اعتماد الموازنة، ثم تسجيل استلام الكاش عند وصوله ولو بعد أيام. المبلغ المنتظر لا يُحسب عجزًا بسبب التأخير.','Two separate stages: approve the balance, then record cash when it arrives, even days later. Waiting cash is not a shortage.');
    const rows=result.settlements||[];
    const states=settlementStates();
    const cols=[tr('السائق / الموازنة','Driver / balance'),tr('اليوم التشغيلي','Operational day'),tr('الشبكة المعتمدة','Approved card total'),tr('الكاش المطلوب','Cash due'),tr('المستلم فعليًا','Actually received'),tr('فرق الاستلام','Receipt difference'),tr('الحالة','Status'),tr('الإجراء','Action')];
    host.querySelector('#ac-results').innerHTML=`<div class="ac-table" tabindex="0"><table><thead><tr>${cols.map(c=>`<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${rows.map(r=>`<tr><td>${esc(r.driver_name)}<br><small>${esc(r.label)}</small></td><td>${esc(r.day)}</td><td>${esc(money(r.bank_halalas))}</td><td>${esc(money(r.cash_due_halalas))}</td><td>${r.cash_received_halalas===null?'—':esc(money(r.cash_received_halalas))}</td><td>${r.cash_difference_halalas===null?'—':esc(money(r.cash_difference_halalas))}</td><td>${esc(states[r.stage])}${r.stage==='balance_approved'?`<br><small>${text('مدة الانتظار بالأيام','Waiting days')}: ${esc(r.waiting_days)}</small>`:''}</td><td>${options.can_review&&r.user_id!==user.id&&r.stage!=='cash_received'?`<button type="button" data-driver-balance="${esc(r.id)}">${r.stage==='pending_balance'?text('مراجعة واعتماد الموازنة','Review and approve balance'):text('تعديل الموازنة مع السبب','Amend balance with reason')}</button>${r.stage==='balance_approved'?`<button type="button" data-driver-receipt="${esc(r.id)}">${text('استلام الكاش واعتماد التسوية','Receive cash and approve settlement')}</button>`:''}`:''}<button type="button" data-driver-history="${esc(r.id)}">${text('الأصل وسجل التعديلات','Original and history')}</button></td></tr>`).join('')||`<tr><td colspan="8">${text('لا توجد موازنات ضمن نطاقك','No driver balances in your scope')}</td></tr>`}</tbody></table></div>`;
    host.querySelectorAll('#ac-results tbody tr').forEach((tr,i)=>{
      const r=rows[i];if(!r)return;
      if(tab==='matching')tr.cells[0].append(document.createTextNode(' · '+ctx.tr('مدير التوصيل','Delivery manager')));
      if(r.due_on){const deadline=document.createElement('p');deadline.textContent=ctx.tr('آخر موعد للإقفال: ','Closure deadline: ')+r.due_on+(r.overdue?ctx.tr(' — متأخر',' — overdue'):'');if(r.overdue)deadline.className='ac-shortage';tr.cells[6].append(deadline);}
      const link=document.createElement('a');link.href='/api/accounting/driver-settlements/'+encodeURIComponent(r.id)+'/print';link.target='_blank';link.rel='noopener';link.textContent=ctx.tr('عرض التقفيلة كاملة','View complete closure');tr.cells[7].append(link);
    });
    bindSettlementActions(rows);
  }
  function settlementStates(){return {pending_balance:tr('بانتظار اعتماد الموازنة','Awaiting balance approval'),balance_approved:tr('الموازنة معتمدة — بانتظار الكاش','Balance approved — awaiting cash'),cash_pending_balance:tr('الكاش مستلم — بانتظار الموازنة','Cash received — awaiting balance'),cash_received:tr('تم استلام الكاش — مراجعة الموازنة معتمدة','Cash received — balance review approved')};}
  function bindSettlementActions(rows){
    host.querySelectorAll('[data-variance-confirm]').forEach(b=>b.onclick=()=>guarded(()=>openTreatments(rows.find(x=>x.id===b.dataset.varianceConfirm))));
    host.querySelectorAll('[data-deadline-extend]').forEach(b=>b.onclick=()=>modal(tr('تمديد مهلة الإقفال 48 ساعة','Extend closure deadline by 48 hours'),`<form class="ac-case-form"><p>${text('تمديد واحد للفروع الخارجية، مع حفظ المحاسب والسبب والموعد السابق والجديد.','One extension for external branches, recording accountant, reason, previous and new deadline.')}</p><label>${text('سبب التمديد','Extension reason')}<textarea name="note" required minlength="3" maxlength="2000"></textarea></label><button type="submit">${text('تأكيد التمديد','Confirm extension')}</button></form>`,async fd=>{await mutation('/api/accounting/driver-settlements/'+encodeURIComponent(b.dataset.deadlineExtend)+'/extend-deadline',{note:fd.get('note')});closeModal();await loadManagerCards();}));
    host.querySelectorAll('[data-driver-row] td').forEach(td=>{const headers=td.closest('table').querySelectorAll('thead th');td.dataset.label=headers[td.cellIndex]?.textContent||'';});
    const states=settlementStates();
    host.querySelectorAll('[data-driver-history]').forEach(b=>b.onclick=()=>{
      const r=rows.find(x=>x.id===b.dataset.driverHistory);
      let previousBank=r.original_bank_halalas,previousCash=r.original_cash_halalas,previousReceived=null;
      const entries=r.history.map(e=>{
        const changed=e.bank_halalas!==previousBank||e.cash_due_halalas!==previousCash;
        const actionType=e.action_type||(e.cash_received_halalas!==null&&previousReceived===null?'cash_receipt':previousReceived!==null&&e.cash_received_halalas!==previousReceived?'cash_receipt_correction':changed?'correction':'approval');
        const action=actionType==='cash_receipt_correction'?tr('تصحيح الكاش المستلم — المالك','Cash receipt corrected — owner'):actionType==='cash_receipt'?tr('تسجيل استلام الكاش الفعلي','Actual cash receipt'):actionType==='correction'?tr('تعديل المبالغ واعتمادها','Amounts corrected and approved'):tr('اعتماد المبالغ دون تعديل','Amounts approved unchanged');
        const kind=actionType==='cash_receipt'?'receipt':['correction','cash_receipt_correction'].includes(actionType)?'correction':'approval';
        const stamp=new Date(e.created_at);
        const locale=lang==='en'?'en-GB':'ar-SA-u-ca-gregory';
        const date=stamp.toLocaleDateString(locale,{timeZone:'Asia/Riyadh',year:'numeric',month:'2-digit',day:'2-digit'});
        const time=stamp.toLocaleTimeString(locale,{timeZone:'Asia/Riyadh',hour:'2-digit',minute:'2-digit',second:'2-digit'});
        const amountRow=(label,before,after)=>`<tr data-changed="${before!==after}"><th scope="row">${esc(label)}</th><td><bdi>${esc(money(before))}</bdi></td><td><bdi>${esc(money(after))}</bdi></td></tr>`;
        const html=`<li class="ac-history-event" data-action-kind="${kind}"><article><header class="ac-history-event-head"><h3>${esc(action)}</h3><span class="ac-history-kind">${text(kind==='receipt'?'استلام كاش':kind==='correction'?'تعديل':'اعتماد',kind==='receipt'?'Cash receipt':kind==='correction'?'Correction':'Approval')}</span></header><div class="ac-history-meta"><span>${text('المنفّذ','Performed by')}: <strong>${esc(e.actor_name||'—')}</strong></span><time datetime="${esc(e.created_at)}"><bdi>${esc(date)}</bdi> · <bdi>${esc(time)}</bdi></time></div><p class="ac-history-state">${esc(states[e.stage==='cash_received'&&e.balance_approved===false?'cash_pending_balance':e.stage])}</p><table class="ac-history-amounts"><caption>${text('مبالغ الموازنة','Balance amounts')}</caption><thead><tr><th scope="col">${text('البيان','Description')}</th><th scope="col">${text('قبل الإجراء','Before action')}</th><th scope="col">${text('بعد الإجراء','After action')}</th></tr></thead><tbody>${amountRow(tr('الشبكة','Card'),previousBank,e.bank_halalas)}${amountRow(tr('الكاش المطلوب','Cash due'),previousCash,e.cash_due_halalas)}${actionType==='cash_receipt_correction'?amountRow(tr('الكاش المستلم','Cash received'),previousReceived,e.cash_received_halalas):''}</tbody></table>${e.cash_received_halalas!==null?`<dl class="ac-history-receipt"><div class="ac-history-received"><dt>${text('الكاش المستلم المسجّل','Recorded cash received')}</dt><dd><bdi>${esc(money(e.cash_received_halalas))}</bdi></dd></div><div><dt>${text('تاريخ الاستلام','Receipt date')}</dt><dd><bdi>${esc(e.received_on||'—')}</bdi></dd></div><div><dt>${text('مرجع الاستلام','Receipt reference')}</dt><dd>${esc(e.receipt_reference||'—')}</dd></div></dl>`:''}${e.note?`<div class="ac-history-note"><strong>${text('الملاحظة / السبب','Note / reason')}</strong><p>${esc(e.note)}</p></div>`:''}</article></li>`;
        previousBank=e.bank_halalas;previousCash=e.cash_due_halalas;previousReceived=e.cash_received_halalas;return html;
      }).join('');
      modal(tr('أصل الموازنة وسجل الإجراءات','Original balance and action history'),`<section class="ac-settlement-history" dir="${lang==='en'?'ltr':'rtl'}"><header class="ac-history-context"><strong>${esc(r.driver_name)}</strong><span>${text('اليوم التشغيلي','Operational day')}: <bdi>${esc(r.day)}</bdi></span><small>${text('الأوقات بتوقيت الرياض · عرض السجل فقط','Times in Riyadh · Read-only history')}</small></header><dl class="ac-history-original"><div><dt>${r.original_amount_provenance==='accounting_allocation'?text('الإسناد المحاسبي الأصلي للشبكة','Original accounting card allocation'):text('أصل موازنة الشبكة','Original card balance')}</dt><dd><bdi>${esc(money(r.original_bank_halalas))}</bdi></dd></div><div><dt>${r.original_amount_provenance==='accounting_allocation'?text('الإسناد المحاسبي الأصلي للكاش','Original accounting cash allocation'):text('أصل الكاش المطلوب','Original cash due')}</dt><dd><bdi>${esc(money(r.original_cash_halalas))}</bdi></dd></div></dl>${r.shared_declaration_id?`<button type="button" data-action="shared-driver-case" data-id="${esc(r.id)}">${text('عرض إقرار السائق المشترك والاستلام الفعلي','View shared driver declaration and physical receipt')}</button>`:''}${entries?`<ol class="ac-history-timeline">${entries}</ol>`:`<p>${text('لم يعتمد بعد','No approval yet')}</p>`}</section>`);
    });
    host.querySelectorAll('[data-cash-correction-request]').forEach(b=>b.onclick=()=>{
      const r=rows.find(x=>x.id===b.dataset.cashCorrectionRequest);
      if(!options.can_review||!r.can_request_cash_correction)return;
      modal(tr('طلب تعديل إدخال الكاش','Request cash entry correction'),`<form class="ac-case-form"><p>${esc(r.driver_name)} · ${esc(r.day)}</p><p class="notice">${text('ترفع تذكرة للمالك بالمبلغ الصحيح والسبب. يتغير الكاش بعد اعتماده، ويُحفظ الإدخال السابق وسجل الطلب والقرار.','Submit a ticket to the owner with the correct amount and reason. Cash changes after approval; the original entry, request and decision remain recorded.')}</p><p>${text('الكاش المسجل','Recorded cash')}: <bdi>${esc(money(r.cash_received_halalas))}</bdi> · ${text('الشبكة','Card')}: <bdi>${esc(money(r.bank_halalas))}</bdi></p>${field('corrected_cash',tr('الكاش المستلم الصحيح (ريال)','Correct cash received (SAR)'),'number',(r.cash_received_halalas/100).toFixed(2),'min="0" max="1000000000" step="0.01" required')}<p id="cash-correction-preview" class="notice" aria-live="polite"></p><label>${text('سبب طلب التعديل','Reason for correction request')}<textarea name="note" required minlength="3" maxlength="2000"></textarea></label><p class="form-error" role="alert"></p><button type="submit">${text('رفع تذكرة للمالك','Submit ticket to owner')}</button></form>`,async fd=>{
        await mutation('/api/accounting/driver-settlements/'+encodeURIComponent(r.id)+'/cash-correction-requests',{expected_revision:r.revision,cash_received_halalas:cents(fd.get('corrected_cash')),note:fd.get('note')});
        closeModal();await loadManagerCards();
      });
      const form=document.querySelector('#modal-body form');
      const update=()=>{try{const cash=cents(form.elements.corrected_cash.value),total=cash+r.bank_halalas;form.querySelector('#cash-correction-preview').textContent=tr('الإجمالي بعد التصحيح: ','Total after correction: ')+money(total)+tr(' · صافي الفرق: ',' · Net difference: ')+money(total-r.system_total_halalas);}catch{form.querySelector('#cash-correction-preview').textContent='';}};
      form.elements.corrected_cash.addEventListener('input',update);update();
    });
    host.querySelectorAll('[data-cash-ticket-review]').forEach(b=>b.onclick=()=>{
      const r=rows.find(x=>x.id===b.dataset.reportId),ticket=r?.cash_correction_requests?.find(t=>t.id===b.dataset.cashTicketReview);
      if(user.role!=='owner'||!ticket||ticket.status!=='pending'||ticket.requested_by===user.id)return;
      const approve=b.dataset.decision==='approve';
      const title=approve?tr('اعتماد تعديل إدخال الكاش','Approve cash entry correction'):tr('رفض طلب تعديل الكاش','Reject cash correction request');
      modal(title,`<form class="ac-case-form"><p><strong>${esc(ticket.reference)}</strong> · ${esc(r.driver_name)} · ${esc(r.day)}</p><p>${text('رفع الطلب','Requested by')}: ${esc(ticket.requester_name)}</p><p>${text('الكاش المسجل','Recorded cash')}: <bdi>${esc(money(ticket.previous_cash_received_halalas))}</bdi> · ${text('الكاش المطلوب اعتماده','Requested cash')}: <bdi>${esc(money(ticket.cash_received_halalas))}</bdi></p><p>${text('سبب الطلب','Request reason')}: ${esc(ticket.reason)}</p>${approve?`<p class="notice">${text('الإجمالي بعد الاعتماد','Total after approval')}: <bdi>${esc(money(r.bank_halalas+ticket.cash_received_halalas))}</bdi> · ${text('صافي الفرق','Net difference')}: <bdi>${esc(money(r.bank_halalas+ticket.cash_received_halalas-r.system_total_halalas))}</bdi></p><label><input type="checkbox" name="confirmed" required> ${text('راجعت الطلب وأؤكد اعتماد مبلغ الكاش الصحيح','I reviewed the ticket and approve the correct cash amount')}</label>`:''}<label>${text('ملاحظة قرار المالك','Owner decision note')}<textarea name="note" required minlength="3" maxlength="2000"></textarea></label><p class="form-error" role="alert"></p><button type="submit">${esc(title)}</button></form>`,async fd=>{
        if(approve&&!fd.has('confirmed'))throw Error(tr('أكد مراجعة الطلب.','Confirm the ticket review.'));
        const body={note:fd.get('note')};if(approve)Object.assign(body,{expected_revision:r.revision,confirmed:true});
        await mutation('/api/accounting/driver-settlements/'+encodeURIComponent(r.id)+'/cash-correction-requests/'+encodeURIComponent(ticket.id)+'/'+(approve?'approve':'reject'),body);
        closeModal();await loadManagerCards();
      });
    });
    host.querySelectorAll('[data-driver-balance],[data-driver-receipt]').forEach(b=>b.onclick=()=>{
      const receipt=!!b.dataset.driverReceipt;
      const r=rows.find(x=>x.id===(b.dataset.driverReceipt||b.dataset.driverBalance));
      const today=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Riyadh',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
      const bag=r.countedBag;
      const exact=bag&&!r.cash_recorded&&receipt===!!r.balance_approved&&
        !bag.accounting_custody_review_required&&!bag.accounting_custody_difference_halalas&&
        !bag.accounting_custody_card_difference_halalas&&!bag.cash_difference_halalas&&
        Number.isSafeInteger(bag.card_halalas)&&bag.card_halalas===r.bank_halalas&&r.bank_halalas===r.system_bank_halalas&&
        bag.received_cash_halalas===r.cash_due_halalas&&r.cash_due_halalas===r.system_cash_halalas;
      const countedDay=bag?new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Riyadh',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date(bag.counted_at)):today;
      const title=receipt?tr('تسجيل استلام الكاش الفعلي','Record actual cash receipt'):tr('اعتماد موازنة السائق','Approve driver balance');
      modal(title,`<form class="ac-case-form"><p>${esc(r.driver_name)} · ${esc(r.day)}</p>${receipt?`<p class="notice">${text('وثّق النقد الذي تم استلامه فعليًا، سواء استلمته أنت أو المستلم المخوّل. أدخل مبلغ الكاش فقط مع مرجع الاستلام.','Document cash physically received by you or the authorized recipient. Enter only cash, with the receipt reference.')}</p><p>${text('الكاش المطلوب','Cash due')}: ${esc(money(r.cash_due_halalas))}</p>${field('cash_received',tr('الكاش المستلم فعليًا (ريال)','Cash actually received (SAR)'),'number',bag?(bag.received_cash_halalas/100).toFixed(2):'','min="0" max="1000000000" step="0.01" required')}${field('received_on',tr('تاريخ الاستلام الفعلي','Actual receipt date'),'date',countedDay,`max="${today}" required`)}${field('receipt_reference',tr('مرجع الاستلام','Receipt reference'),'text',bag?String(bag.count_id):'','required maxlength="200"')}`:`${field('bank',tr('موازنة الشبكة المعتمدة (ريال)','Approved card balance (SAR)'),'number',(r.bank_halalas/100).toFixed(2),'min="0" max="1000000000" step="0.01" required')}${field('cash_due',tr('الكاش المطلوب استلامه (ريال)','Cash due for receipt (SAR)'),'number',(r.cash_due_halalas/100).toFixed(2),'min="0" max="1000000000" step="0.01" required')}<p>${text('اعتماد هذه الخطوة لا يؤكد وصول الكاش.','This approval does not confirm receipt of cash.')}</p>`}${receipt?(bag?'<p>'+text('من جرد الكيس. تحقق من الاستلام وتاريخه قبل التأكيد.','From the bag count. Verify receipt and date before confirming.')+'</p>':''):`<label>${text('صورة موازنة الجهاز','Terminal slip')}<input type="file" accept="image/jpeg,image/png,image/webp" name="terminal_slip"></label><small>${text('أرفق صورة أو اكتب مرجع الإثبات في ملاحظة الاعتماد. لا ترفق بيانات بطاقات العملاء.','Attach a slip or enter its reference in the approval note. Exclude customer card data.')}</small>`}<section class="notice"><p>${text('المتوقع حسب النظام: الشبكة','System expected: card')}: ${esc(money(r.system_bank_halalas))} · ${text('الكاش','cash')}: ${esc(money(r.system_cash_halalas))}</p><p>${text('اختيار العميل لا يثبت وسيلة التحصيل. راجع الفعلي بالكاش والشبكة معًا؛ يُحسب العجز النهائي بعد استلام الكاش واعتماد الموازنة.','The customer selection does not establish actual payment. Reconcile actual cash and card together; final shortage is calculated after cash receipt and balance approval.')}</p></section><p id="settlement-change-preview" aria-live="polite"></p><label><span id="settlement-note-label">${text('ملاحظة الاعتماد','Approval note')}</span><textarea name="note" required minlength="3" maxlength="2000"></textarea></label><p class="form-error" role="alert"></p><button type="submit">${esc(title)}</button></form>`,async (fd,form)=>{
        const body={expected_revision:r.revision,note:String(fd.get('note')||'').trim()};
        if(receipt)Object.assign(body,{cash_received_halalas:cents(fd.get('cash_received')),received_on:fd.get('received_on'),receipt_reference:fd.get('receipt_reference')});
        else Object.assign(body,{bank_halalas:cents(fd.get('bank')),cash_due_halalas:cents(fd.get('cash_due'))});
        const unchanged=exact&&(receipt?
          body.cash_received_halalas===bag.received_cash_halalas&&body.received_on===countedDay&&body.receipt_reference===String(bag.count_id):
          body.bank_halalas===r.bank_halalas&&body.cash_due_halalas===r.cash_due_halalas);
        if(unchanged&&!body.note)body.note='تأكيد مطابق للجرد · '+bag.count_id;
        if(body.note.length<3)throw new Error(tr('اكتب سبب الفرق أو التعديل قبل الحفظ','Enter a reason before saving a difference or edit'));
        const slip=fd.get('terminal_slip');
        if(!receipt&&slip?.size){
          if(slip.size>1048576)throw new Error(tr('اختر صورة لا تتجاوز ١ ميجابايت.','Choose an image up to 1 MB.'));
          body.terminal_image=await new Promise((resolve,reject)=>{
            const reader=new FileReader();
            reader.onload=()=>resolve(reader.result.split(',')[1]);
            reader.onerror=()=>reject(new Error(tr('تعذرت قراءة الصورة','Cannot read image')));
            reader.readAsDataURL(slip);
          });
        }
        await mutation('/api/accounting/driver-settlements/'+encodeURIComponent(r.id)+(receipt?'/receive-cash':'/approve-balance'),body);
        // Keep the save form pending until history/edit handlers use the
        // authoritative post-save revision instead of the previous card rows.
        await loadDriverSettlements();
        if(form.isConnected&&document.querySelector('#modal-body form')===form){closeModal();resumeClosure(form);}
      });
      if(receipt){
        const form=document.querySelector('#modal-body form');
        const update=()=>{try{
          if(!form.elements.cash_received.value){form.querySelector('#settlement-change-preview').textContent='';return;}
          const cash=cents(form.elements.cash_received.value),total=cash+r.bank_halalas;
          form.querySelector('#settlement-change-preview').textContent=tr('إجمالي الكاش والشبكة: ','Cash plus card total: ')+money(total)+(r.balance_approved?tr(' · صافي الفرق: ',' · Net difference: ')+money(total-r.system_bank_halalas-r.system_cash_halalas)+tr(' · أي عجز أو فائض يحتاج تأكيد المحاسب بعد الحفظ.',' · Any shortage or surplus requires accountant confirmation after saving.'):tr(' · الشبكة بانتظار الاعتماد؛ هذه معاينة.',' · Card is awaiting approval; this is a preview.'));
        }catch{form.querySelector('#settlement-change-preview').textContent='';}};
        form.elements.cash_received.addEventListener('input',update);update();
      }else{
        const form=document.querySelector('#modal-body form');
        const update=()=>{try{
          const bank=cents(form.elements.bank.value),cash=cents(form.elements.cash_due.value),changed=bank!==r.bank_halalas||cash!==r.cash_due_halalas;
          form.querySelector('[type=submit]').textContent=changed?tr('حفظ التعديل واعتماد المبالغ','Save correction and approve amounts'):tr('اعتماد المبالغ دون تعديل','Approve amounts unchanged');
          form.querySelector('#settlement-note-label').textContent=changed?tr('سبب تعديل المبالغ','Reason for amount correction'):tr('ملاحظة الاعتماد','Approval note');
          form.querySelector('#settlement-change-preview').textContent=tr('إجمالي الشبكة والكاش المطلوب: ','Card plus cash due total: ')+money(bank+cash)+tr(' · فرق الإجمالي عن النظام: ',' · Total difference from system: ')+money(bank+cash-r.system_bank_halalas-r.system_cash_halalas)+tr(' — معاينة، بانتظار استلام النقد فعليًا.',' — Preview, pending actual cash receipt.');
        }catch{form.querySelector('#settlement-change-preview').textContent='';}};
        form.addEventListener('input',update);update();
      }
      if(!bag)return;
      const currentForm=document.querySelector('#modal-body form');
      const note=currentForm.elements.note;
      const explain=()=>{
        const f=currentForm.elements;
        let same=false;
        try{
          same=exact&&(receipt?
            f.cash_received.value!==''&&cents(f.cash_received.value)===bag.received_cash_halalas&&f.received_on.value===countedDay&&f.receipt_reference.value===String(bag.count_id):
            f.bank.value!==''&&f.cash_due.value!==''&&cents(f.bank.value)===r.bank_halalas&&cents(f.cash_due.value)===r.cash_due_halalas);
        }catch{}
        note.required=!same;
        currentForm.querySelector('#settlement-note-label').textContent=same?tr('ملاحظة اختيارية','Optional note'):
          tr('سبب الفرق أو التعديل (مطلوب)','Difference or edit reason (required)');
        if(same)currentForm.querySelector('[type=submit]').textContent=receipt?tr('تأكيد استلام النقد المطابق','Confirm matching cash receipt'):tr('تأكيد الموازنة المطابقة','Confirm matching balance');
        else if(receipt)currentForm.querySelector('[type=submit]').textContent=title;
      };
      if(exact){
        const proof=currentForm.querySelector('input[name=terminal_slip]')?.closest('label')?.nextElementSibling;
        if(proof)proof.textContent=tr('مرجع الجرد مرفق تلقائيًا عند التطابق. صورة الجهاز اختيارية.','Count reference attached on match. Slip optional.');
      }
      currentForm.addEventListener('input',explain);explain();
    });
  }

  const treatmentKindLabel=kind=>kind==='documented_channel_correction'?tr('تصحيح وسيلة دفع موثق','Documented payment method correction'):tr('مبلغ مستحق تحت المتابعة','Outstanding amount under follow-up');
  function treatmentContext(r,d){
    return `<p>${esc(r.driver_name)} · ${esc(r.day)}</p>${r.custody_bag_id?`<p class="notice">${text('مراجعة فرق عهدة الكيس بين استلام المدير وجرد المحاسبة. أصل استلام المدير وأصل جرد المحاسبة محفوظان؛ اعتماد المتابعة لا يعني تحصيل الفرق.','Review the bag custody difference between manager receipt and accounting count. Both originals remain preserved; approving follow-up does not collect the difference.')}</p>${d.original_received_halalas!=null&&d.count_received_halalas!=null?`<dl class="ac-history-original"><div><dt>${text('أصل استلام مدير التوصيل','Original manager receipt')}</dt><dd>${esc(money(d.original_received_halalas))}</dd></div><div><dt>${text('جرد المحاسبة الفعلي','Actual accounting count')}</dt><dd>${esc(money(d.count_received_halalas))}</dd></div></dl>`:''}`:''}<p>${text('فرق الكاش','Cash difference')}: <bdi>${esc(money(d.source.cash_variance_halalas))}</bdi> · ${text('فرق الشبكة','Card difference')}: <bdi>${esc(money(d.source.card_variance_halalas))}</bdi></p><p>${text('يبقى الأصل محفوظًا. المقترح وحده لا يحسم الفرق ولا ينشئ خصمًا أو قبضًا فعليًا.','The original remains unchanged. A proposal alone does not settle the difference or create a deduction or actual receipt.')}</p>`;
  }
  async function openTreatments(r){
    if(!r)return;
    const d=await api(r.custody_bag_id?'/api/cash-bags/'+encodeURIComponent(r.custody_bag_id)+'/custody-review':'/api/accounting/driver-settlements/'+encodeURIComponent(r.id)+'/treatments');
    if(!host.isConnected)return;
    const statuses={pending:tr('بانتظار اعتماد مستقل','Awaiting independent approval'),approved:tr('معالجة معتمدة','Approved treatment'),rejected:tr('أُعيدت / مرفوضة','Returned / rejected'),superseded:tr('استُبدلت بمعالجة مرتبطة — الأصل محفوظ','Superseded by a linked treatment — original preserved')};
    modal(tr('المحاسبة: معالجة الفرق بالأدلة','Accounting: treat the difference with evidence'),`<section class="ac-treatment-review">${treatmentContext(r,d)}${(d.treatments||[]).map(t=>{const v=t.payload||{};return `<article class="panel"><strong>${esc(treatmentKindLabel(v.kind))}</strong><p>${esc(statuses[t.status]||t.status)}</p><p>${text('أعدها','Prepared by')}: ${esc(t.requester_name||t.requested_by)}</p><p>${text('مرجع الإثبات','Evidence reference')}: ${esc(v.evidence_reference||'—')}</p><p>${text('السبب','Reason')}: ${esc(v.note||'—')}</p>${v.kind==='outstanding'?`<p>${text('الجهة المستحق عليها','Liable party')}: ${esc(v.liable_party_name)} · ${text('موعد المتابعة','Follow-up due')}: <bdi>${esc(v.due_on)}</bdi></p><p>${text('المتابع','Follow-up owner')}: ${esc((d.followup_users||[]).find(u=>u.id===v.followup_user_id)?.name||v.followup_user_id)}</p>`:''}${t.approval?`<p>${text('الاعتماد','Approval')}: ${esc(t.approval.approver_name||t.approval.approved_by||'—')} · ${esc(t.approval.note||'')} · ${text('مرجع اعتماد الإثبات','Approval evidence reference')}: ${esc(t.approval.evidence_reference||'—')}</p>`:''}${t.status==='approved'&&(v.kind==='outstanding'||v.followup_user_id)?`<button type="button" data-treatment-recovery="${esc(t.id)}">${text('ربط تحصيل لاحق أو سداد فعلي','Link later collection or actual settlement')}</button>`:''}${t.status==='pending'&&d.can_approve&&t.requested_by!==user.id?`<div class="ac-settlement-actions"><button type="button" data-treatment-review="${esc(t.id)}" data-decision="approve">${text('مراجعة واعتماد','Review and approve')}</button><button type="button" class="ac-secondary" data-treatment-review="${esc(t.id)}" data-decision="reject">${text('إرجاع مع السبب','Return with reason')}</button></div>`:''}</article>`;}).join('')||`<p>${text('لا توجد معالجة مقترحة لهذا الفرق.','No treatment has been proposed for this difference.')}</p>`}${d.can_propose?`<button type="button" data-treatment-propose>${d.supersession_source_id?text('المحاسبة: إعداد معالجة بديلة مرتبطة بالأصل','Accounting: prepare a linked superseding treatment'):text('المحاسبة: إعداد معالجة موثقة','Accounting: prepare a documented treatment')}</button>`:''}</section>`);
    document.querySelectorAll('[data-treatment-recovery]').forEach(b=>b.onclick=()=>openTreatmentRecovery(r,d,b.dataset.treatmentRecovery));
    document.querySelector('[data-treatment-propose]')?.addEventListener('click',()=>proposeTreatment(r,d));
    document.querySelectorAll('[data-treatment-review]').forEach(b=>b.onclick=()=>reviewTreatment(r,d,(d.treatments||[]).find(t=>t.id===b.dataset.treatmentReview),b.dataset.decision));
  }
  function openTreatmentRecovery(r,d,tid){
    const reportBase='/api/accounting/driver-settlements/'+encodeURIComponent(r.id)+'/treatments';
    const bagBase=r.custody_bag_id?'/api/cash-bags/'+encodeURIComponent(r.custody_bag_id)+'/custody-review':null;
    const pathFor=path=>bagBase&&path.startsWith(reportBase)?bagBase+path.slice(reportBase.length):path;
    return window.KPSFinancialTreatmentRecovery.open({rid:r.id,tid,api:path=>api(pathFor(path)),mutation:(path,body)=>mutation(pathFor(path),bagBase?{...body,expected_count_id:d.expected_count_id,expected_receipt_id:d.expected_receipt_id}:body),tr,esc,money,modal,closeModal,user,active:()=>host.isConnected,onChanged:async()=>{if(bagBase)await load();else await loadManagerCards();}});
  }
  function proposeTreatment(r,d){
    const corrections=d.channel_corrections||[],canCorrect=d.source.cash_variance_halalas!==0&&d.source.cash_variance_halalas+d.source.card_variance_halalas===0&&corrections.length>0;
    const prior=(d.treatments||[]).find(t=>t.id===d.supersession_source_id),correctionNeedsParty=!!(prior?.recoveries||[]).some(r=>r.status==='approved');
    modal(tr('إعداد معالجة الفرق','Prepare variance treatment'),`<form class="ac-case-form" data-treatment-form>${treatmentContext(r,d)}${select('kind',tr('المعالجة المطلوبة','Required treatment'),`${canCorrect?`<option value="documented_channel_correction">${esc(treatmentKindLabel('documented_channel_correction'))}</option>`:''}<option value="outstanding">${esc(treatmentKindLabel('outstanding'))}</option>`)}${d.supersession_source_id?`<p>${text('هذه معالجة بديلة للأصل المعتمد. لا تُحذف المعالجة السابقة أو أي مبالغ حُصلت أو سُددت فعلًا.','This supersedes an approved treatment. The earlier treatment and actual receipts or payments remain preserved.')}</p>${field('reversal_evidence_reference',tr('مرجع إثبات سبب استبدال المعالجة','Evidence reference supporting supersession'),'text','','required minlength="5" maxlength="2000"')}`:''}<div data-channel-correction-fields>${select('source_correction_ids',tr('مستندات تصحيح وسيلة الدفع المعتمدة','Approved canonical payment method correction documents'),corrections.map(c=>`<option value="${esc(c.id)}">${esc([c.order_id,c.collection_id,(c.source_method==='cash'?tr('كاش','Cash'):tr('شبكة','Card'))+' → '+(c.target_method==='cash'?tr('كاش','Cash'):tr('شبكة','Card')),money(c.amount_halalas),c.evidence_reference].filter(Boolean).join(' · '))}</option>`).join(''),'multiple required size="4"')}<p>${text('يلزم أن تطابق المستندات فرق الكاش والشبكة بالضبط؛ لا يكفي مرجع نصي لتغيير وسيلة الدفع.','The approved documents must exactly explain both channel differences; a text reference alone cannot change the tender method.')}</p></div>${field('evidence_reference',tr('مرجع المستند المثبت','Supporting document reference'),'text','','required minlength="5" maxlength="500"')}<label>${text('سبب المعالجة ونتيجة المراجعة','Treatment reason and review outcome')}<textarea name="note" required minlength="5" maxlength="2000"></textarea></label><div data-outstanding-fields>${select('liable_party_type',tr('نوع الجهة المستحق عليها — لا يُحمّل للسائق تلقائيًا','Liable party type — never assigned to the driver automatically'),[['customer','عميل','Customer'],['bank','بنك','Bank'],['provider','مزود خدمة','Service provider'],['merchant','المنشأة','Merchant'],['employee','موظف — اعتماد المالك مطلوب','Employee — owner approval required'],['other','جهة أخرى','Other']].map(([k,ar,en])=>`<option value="${k}">${text(ar,en)}</option>`).join(''))}${field('liable_party_name',tr('اسم الجهة المثبتة بالمستند','Documented liable party name'),'text','','required minlength="3" maxlength="200"')}${select('followup_user_id',tr('الموظف المسؤول عن المتابعة','Employee responsible for follow-up'),`<option value="">${text('اختر المسؤول','Select a responsible employee')}</option>`+opt(d.followup_users||[],'id','name'),'required')}${field('due_on',tr('موعد المتابعة','Follow-up due date'),'date','','required')}</div><p class="form-error" role="alert"></p><button type="submit">${text('إرسال للاعتماد المستقل','Submit for independent approval')}</button></form>`,async fd=>{
      const body={expected_revision:d.expected_revision,kind:fd.get('kind'),cash_variance_halalas:d.source.cash_variance_halalas,card_variance_halalas:d.source.card_variance_halalas,evidence_reference:fd.get('evidence_reference'),note:fd.get('note')};
      if(d.supersession_source_id)Object.assign(body,{supersedes_treatment_id:d.supersession_source_id,reversal_evidence_reference:fd.get('reversal_evidence_reference')});
      if(body.kind==='documented_channel_correction')body.source_correction_ids=fd.getAll('source_correction_ids');
      if(body.kind==='outstanding'||correctionNeedsParty)for(const k of ['liable_party_type','liable_party_name','followup_user_id','due_on'])body[k]=fd.get(k);
      if(r.custody_bag_id)Object.assign(body,{expected_count_id:d.expected_count_id,expected_receipt_id:d.expected_receipt_id});
      await mutation(r.custody_bag_id?'/api/cash-bags/'+encodeURIComponent(r.custody_bag_id)+'/custody-review':'/api/accounting/driver-settlements/'+encodeURIComponent(r.id)+'/treatments',body);
      closeModal();if(r.custody_bag_id)await load();else await loadManagerCards();await openTreatments(r);
    });
    const form=document.querySelector('[data-treatment-form]'),kind=form?.querySelector('[name=kind]');
    const update=()=>{const area=form.querySelector('[data-outstanding-fields]'),shown=kind.value==='outstanding'||correctionNeedsParty;area.hidden=!shown;area.querySelectorAll('input,select').forEach(el=>el.disabled=!shown);const docs=form.querySelector('[data-channel-correction-fields]');if(docs){docs.hidden=kind.value!=='documented_channel_correction';docs.querySelectorAll('select').forEach(el=>el.disabled=docs.hidden);}};
    if(kind){kind.onchange=update;update();}
  }
  function reviewTreatment(r,d,t,decision){
    if(!t||t.requested_by===user.id)return;
    const approve=decision==='approve',v=t.payload||{};
    const title=approve?tr('اعتماد معالجة الفرق','Approve variance treatment'):tr('إرجاع المعالجة مع السبب','Return treatment with reason');
    modal(title,`<form class="ac-case-form">${treatmentContext(r,d)}<p><strong>${esc(treatmentKindLabel(v.kind))}</strong></p><p>${text('مرجع المقترح','Proposal evidence')}: ${esc(v.evidence_reference)}</p><p>${text('السبب','Reason')}: ${esc(v.note)}</p>${approve?field('evidence_reference',tr('مرجع إثبات الاعتماد المستقل','Independent approval evidence reference'),'text','','required minlength="5" maxlength="500"'):''}<label>${text('سبب القرار','Decision reason')}<textarea name="note" required minlength="5" maxlength="2000"></textarea></label>${approve?`<label><input type="checkbox" name="confirmed" required> ${text('راجعت المستند والمبالغ وأعتمد المعالجة وفق صلاحيتي','I reviewed the evidence and amounts and approve this treatment within my authority')}</label>${(v.kind==='outstanding'||v.supersedes_treatment_id&&v.followup_user_id)&&user.role==='owner'?`<label><input type="checkbox" name="allow_period_approval_with_outstanding"> ${text('السماح باعتماد الفترة مع بقاء المبلغ المستحق ظاهرًا وتحت المتابعة','Allow period approval while the outstanding amount remains visible under follow-up')}</label>`:''}`:''}<p class="form-error" role="alert"></p><button type="submit">${esc(title)}</button></form>`,async fd=>{
      const body={expected_revision:d.expected_revision,note:fd.get('note')};
      if(approve){if(!fd.has('confirmed'))throw new Error(tr('أكد مراجعة الأدلة أولًا.','Confirm evidence review first.'));Object.assign(body,{confirmed:true,evidence_reference:fd.get('evidence_reference'),allow_period_approval_with_outstanding:fd.has('allow_period_approval_with_outstanding')});}
      if(r.custody_bag_id)Object.assign(body,{expected_count_id:d.expected_count_id,expected_receipt_id:d.expected_receipt_id});
      await mutation((r.custody_bag_id?'/api/cash-bags/'+encodeURIComponent(r.custody_bag_id)+'/custody-review':'/api/accounting/driver-settlements/'+encodeURIComponent(r.id)+'/treatments')+'/'+encodeURIComponent(t.id)+'/'+decision,body);
      closeModal();if(r.custody_bag_id)await load();else await loadManagerCards();await openTreatments(r);
    });
  }

  function settlementDriverRow(r,states){
    const complete=r.balance_approved&&r.cash_recorded;
    const actual=complete?r.bank_halalas+r.cash_received_halalas:null;
    const total=complete?actual:r.bank_halalas+r.cash_due_halalas;
    const system=r.system_total_halalas??(r.system_bank_halalas+r.system_cash_halalas);
    const net=r.net_difference_halalas??(r.surplus_halalas-r.shortage_halalas);
    const editable=options.can_review&&r.user_id!==user.id&&r.accounting_actions_available!==false;
    const mayAmend=editable&&(r.stage!=='cash_received'||r.variance_pending);
    const state=r.variance_pending?'difference':complete?'confirmed':'pending';
    const label=r.financial_state==='review_approved_outstanding'?tr('المراجعة معتمدة — مبلغ مستحق تحت المتابعة','Review approved — outstanding amount under follow-up'):r.variance_pending?tr('فرق تحت المراجعة — يتطلب معالجة موثقة','Difference under review — documented treatment required'):states[r.stage];
    return `<tr data-driver-row="${esc(r.id)}">
      <td><div class="ac-driver-heading"><strong>${esc(r.driver_name)} ${r.shift_no?'<bdi>D-'+esc(String(r.shift_no).padStart(6,'0'))+'</bdi>':''}<small>${driverTask(r)} · ${text('الطلبات المكتملة: ','Completed orders: ')}${r.completed_orders??'—'}</small></strong><div class="ac-driver-total"><span>${text(complete?'الإجمالي الفعلي':'إجمالي الموازنة',complete?'Actual total':'Balance total')}</span><strong>${esc(money(total))}</strong>${!complete?`<small>${text('بانتظار اكتمال المطابقة','Pending reconciliation')}</small>`:''}</div></div>
        <small class="ac-driver-deadline ${r.overdue?'ac-shortage':''}">${text('آخر موعد: ','Due: ')}${dateTime(r.due_at)} · ${r.overdue?text('متأخر','Overdue'):r.extension?text('ممدد 48 ساعة','Extended 48 hours'):text('ضمن المهلة','Within deadline')}</small>
        ${r.extension?`<small>${text('مدد بواسطة: ','Extended by: ')}${esc(r.extension.actor_name)} · ${esc(r.extension.details.reason)}</small>`:''}</td>
      <td>${esc(money(r.bank_halalas))}${editable?(r.terminal_proofs||[]).map(rev=>`<a target="_blank" rel="noopener" href="${esc(scopedUrl('/api/accounting/driver-settlements/'+encodeURIComponent(r.id)+'/terminal-slip/'+rev))}">${text('إثبات الموازنة','Terminal slip')} #${esc(rev)}</a>`).join(''):''}<small>${r.balance_approved?text('معتمدة','Approved'):text('بانتظار اعتماد الموازنة','Awaiting balance approval')}</small></td>
      <td>${esc(money(r.cash_due_halalas))}</td>
      <td>${r.cash_recorded?esc(money(r.cash_received_halalas)):'—'}</td>
      <td class="${complete&&r.shortage_halalas>0?'ac-shortage':''}">${complete?esc(money(r.channel_shortage_halalas??r.shortage_halalas)):'—'}</td>
      <td class="${complete&&r.surplus_halalas>0?'ac-positive':''}">${complete?esc(money(r.channel_surplus_halalas??r.surplus_halalas)):'—'}</td>
      <td><p class="ac-settlement-status" data-state="${state}">${esc(label)}</p>
        <small class="ac-settlement-detail">${text('الإجمالي حسب النظام: ','System total: ')}${esc(money(system))}${complete?` · ${text('صافي الفرق: ','Net difference: ')}${esc(money(net))} · ${text('فرق الكاش','Cash difference')}: ${r.cash_variance_halalas==null?text('غير موثق','Undocumented'):esc(money(r.cash_variance_halalas))} · ${text('فرق الشبكة','Card difference')}: ${r.bank_difference_halalas==null?text('غير موثق','Undocumented'):esc(money(r.bank_difference_halalas))}`:` · ${text('تُحسب الفروقات بعد توثيق الكاش واعتماد الشبكة','Differences are calculated after cash receipt and card approval')}`}</small>
        ${r.variance_confirmation?`<div class="ac-settlement-confirmation"><small>${text('مراجعة سابقة — لا تحسم الفرق: ','Earlier review — does not settle the difference: ')}${esc(r.variance_confirmation.actor_name)} · ${dateTime(r.variance_confirmation.created_at)}</small><small>${text('السبب: ','Reason: ')}${esc(r.variance_confirmation.details.reason||'—')}</small><small>${text('الإجراء المتخذ: ','Action taken: ')}${esc(r.variance_confirmation.details.action_taken)}</small></div>`:''}
        <div class="ac-settlement-actions">
          ${(r.variance_pending||r.financial_state==='review_approved_outstanding')&&editable?`<button type="button" data-variance-confirm="${esc(r.id)}">${text('المحاسبة: معالجة الفرق بالأدلة','Accounting: treat the difference with evidence')}</button>`:''}
          ${mayAmend&&(!r.balance_approved||!r.cash_recorded||r.variance_pending)?`<button type="button" ${r.balance_approved?'class="ac-secondary" ':''}data-driver-balance="${esc(r.id)}">${r.balance_approved?text('تعديل الموازنة مع السبب','Amend balance with reason'):text('اعتماد الموازنة','Approve balance')}</button>`:''}
          ${mayAmend&&!r.cash_recorded?`<button type="button" data-driver-receipt="${esc(r.id)}">${text('استلام الكاش','Receive cash')}</button>`:''}
          ${editable&&r.can_request_cash_correction?`<button type="button" class="ac-secondary" data-cash-correction-request="${esc(r.id)}">${text('طلب تعديل إدخال الكاش','Request cash entry correction')}</button>`:''}
        </div>
        ${r.outstanding_receivable_halalas>0?`<p class="ac-note">${text('مبلغ لنا مستحق تحت المتابعة','Receivable under follow-up')}: <bdi>${esc(money(r.outstanding_receivable_halalas))}</bdi></p>`:''}${r.outstanding_payable_halalas>0?`<p class="ac-note">${text('مبلغ علينا تحت المتابعة','Payable under follow-up')}: <bdi>${esc(money(r.outstanding_payable_halalas))}</bdi></p>`:''}
        ${r.bank_matching?`<p class="ac-note">${text('حالة الشبكة والبنك','Card and bank state')}: ${esc(({unconfigured:tr('غير مفعلة تشغيليًا — المطابقة البنكية غير موثقة','Not operationally enabled — bank matching undocumented'),matched:tr('مطابقة موثقة','Documented match'),pending:tr('المحاسبة: استكمل مطابقة دفعة الشبكة ووصول البنك','Accounting: complete batch and actual bank matching'),undocumented:tr('غير موثقة — يلزم استكمال مصادر الشبكة','Undocumented — card source evidence required'),no_card_operations:tr('لا توجد عمليات شبكة موثقة في هذه التقفيلة','No recorded card operations in this closure')})[r.bank_matching.state]||tr('غير موثقة','Undocumented'))}</p>`:''}
        ${cashCorrectionTickets(r)}
        <div class="ac-settlement-links">${options.can_report&&r.user_id&&r.day&&r.accounting_actions_available!==false?`<button type="button" class="ac-secondary" data-driver-file="${esc(r.id)}">${text('ملف السائق','Driver file')}</button>`:''}<button type="button" class="ac-secondary" data-driver-history="${esc(r.id)}">${text('الأصل والتعديلات','Original and changes')}</button>${r.accounting_actions_available!==false?`<a href="/api/accounting/driver-settlements/${encodeURIComponent(r.id)}/print" target="_blank" rel="noopener">${text('التقفيلة الأصلية','Original closure')}</a>`:''}${editable&&r.can_extend?`<button type="button" class="ac-secondary" data-deadline-extend="${esc(r.id)}">${text('تمديد 48 ساعة','Extend 48 hours')}</button>`:''}</div>
      </td></tr>`;
  }
  function driverTask(r){
    if(!r.balance_approved)return text('المحاسبة • مراجعة الموازنة','Accounting • balance');
    if(!r.cash_recorded)return text('المحاسبة • توثيق استلام النقد','Accounting • cash receipt');
    if(!r.period_approval_allowed)return text('المحاسبة • معالجة الموانع والفروق','Accounting • review exceptions');
    if(!r.financially_complete)return text('متابعة التسوية المستحقة','Follow up outstanding settlement');
    if(!r.overall_financially_complete)return text('تمت التسوية اليومية • البنك معلّق','Daily settlement complete • bank pending');
    return text('اكتملت تسوية السائق','Driver settled');
  }
  function cashCorrectionTickets(r){
    const states={pending:tr('بانتظار اعتماد المالك','Awaiting owner approval'),approved:tr('اعتمدها المالك','Approved by owner'),rejected:tr('مرفوضة','Rejected'),stale:tr('تحتاج طلبًا محدثًا','New request required')};
    return (r.cash_correction_requests||[]).map(t=>`<section class="ac-cash-ticket" data-cash-ticket="${esc(t.id)}"><header><strong><bdi>${esc(t.reference)}</bdi></strong><span>${esc(states[t.status]||t.status)}</span></header><small>${text('رفعها','Requested by')}: ${esc(t.requester_name)} · ${dateTime(t.created_at)}</small><p>${text('الكاش المسجل','Recorded cash')}: <bdi>${esc(money(t.previous_cash_received_halalas))}</bdi> · ${text('المطلوب','Requested')}: <bdi>${esc(money(t.cash_received_halalas))}</bdi></p><p>${text('السبب','Reason')}: ${esc(t.reason)}</p>${t.decision?`<small>${text('قرار المالك','Owner decision')}: ${esc(t.decision.actor_name)} · ${dateTime(t.decision.created_at)} · ${esc(t.decision.reason)}</small>`:''}${t.status==='pending'&&user.role==='owner'&&t.requested_by!==user.id?`<div class="ac-settlement-actions"><button type="button" data-cash-ticket-review="${esc(t.id)}" data-report-id="${esc(r.id)}" data-decision="approve">${text('اعتماد تعديل الكاش','Approve cash correction')}</button><button type="button" class="ac-secondary" data-cash-ticket-review="${esc(t.id)}" data-report-id="${esc(r.id)}" data-decision="reject">${text('رفض الطلب','Reject request')}</button></div>`:''}</section>`).join('');
  }
  function dateTime(value){return esc(new Date(value).toLocaleString(lang==='en'?'en-GB':'ar-SA',{timeZone:'Asia/Riyadh',calendar:'gregory',day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'}));}
  const weekStart=options.today&&Number.isFinite(Date.parse(options.today))?new Date(Date.parse(options.today)-6*86400000).toISOString().slice(0,10):'';
  if(view.dailyBrand!==ctx.brand){delete view.dailyRange;delete view.managerCardFocus;delete view.managerCardOffset;view.dailyBrand=ctx.brand;}
  host.__dailyRange=view.dailyRange||(!view.managerCardFocus&&options.today?{start:weekStart,end:options.today}:null);
  let managerCardOffset=view.managerCardOffset||0,managerCardFocus=view.managerCardFocus||'';
  const managerCardOpenIds=new Set(view.managerCardOpenIds||[]);
  const saveManagerCardView=()=>{Object.assign(view,{managerCardOffset,managerCardFocus,managerCardOpenIds:[...managerCardOpenIds]});};
  async function loadManagerCards(openId=''){
    if(host.accountingSession!==options.accountingSession)return;
    const previousCards=[...host.querySelectorAll('[data-manager-card]')];
    if(previousCards.length){for(const card of previousCards){if(card.open)managerCardOpenIds.add(card.dataset.managerCard);else managerCardOpenIds.delete(card.dataset.managerCard);}}
    const openCards=new Set(managerCardOpenIds);
    const position=window.scrollY;
    const tablePositions=new Map(previousCards.map(el=>[el.dataset.managerCard,el.querySelector('.ac-table')?.scrollLeft||0]));
    if(openId){
      managerCardFocus=openId;
      if(!host.querySelector('[data-manager-card]')||!previousCards.some(el=>el.dataset.managerCard===openId)){
        host.__dailyRange=null;managerCardOffset=0;
      }
    }
    saveManagerCardView();
    const range=host.__dailyRange;
    const requestId=Symbol();
    host.dailyRequest=requestId;
    const current=()=>host.isConnected&&host.accountingSession===options.accountingSession&&host.dailyRequest===requestId&&['settlements','matching'].includes(tab);
    const query=offset=>api('/api/accounting/manager-cards?'+new URLSearchParams({
      offset,page_size:20,focus_id:range?'':managerCardFocus,...(range||{})
    }));
    const result=await query(range?0:managerCardOffset);
    if(!current())return;
    if(range){
      const found=new Map();
      let page=result,offset=0;
      for(;;){
        for(const card of page.cards||[]){
          if(found.has(card.id))throw new Error(tr('تغيرت الشفتات أثناء التحميل. أعد عرض الفترة.','Shifts changed. Reload the period.'));
          found.set(card.id,card);
        }
        if(!page.has_more)break;
        if(!page.cards?.length)throw new Error(tr('تعذر إكمال الفترة.','Incomplete period.'));
        offset+=20;
        page=await query(offset);
        if(!current())return;
      }
      result.cards=[...found.values()].sort((a,b)=>Number(!!a.approved_day)-Number(!!b.approved_day));
      result.has_more=false;managerCardOffset=0;
    }
    if(!host.isConnected||!['settlements','matching'].includes(tab))return;
    host.querySelector('#ac-filters').hidden=true;host.querySelector('.ac-actions').hidden=true;
    host.querySelector('#ac-description').textContent=tr('افتح بطاقة مدير التوصيل وأكمل كل سائق لحاله. اعتمد ورقة الموازنة عند مراجعتها، والكاش عند وصوله للخزنة؛ كل واحدة بوقتها.','Open a delivery manager card and complete each driver independently. Approve the balance paper when reviewed, and cash when physically received.');
    const cards=result.cards||[],rows=cards.flatMap(c=>c.drivers),states=settlementStates();
    for(const c of cards){
      for(const r of c.drivers){
        // A shared bag is not an individual brand's receipt.
        const linked=(c.cash_bags||[]).filter(b=>b.count_id&&b.shift_ids?.length===1&&b.shift_ids[0]===r.shift_id);
        if(linked.length===1&&(c.cash_bags||[]).filter(b=>b.shift_ids?.includes(r.shift_id)).length===1&&!r.cash_recorded&&linked[0].counted_at&&Number.isSafeInteger(linked[0].received_cash_halalas)){
          r.countedBag=linked[0];
        }
      }
    }
host.querySelector('#ac-results').innerHTML=closeCenter(cards)+`<div class="ac-shift-filter"><label>${text('ابحث بالمدير أو تاريخ التشغيل أو رقم الشفت أو اسم السائق','Search manager, operating date or shift number')}<input type="search" data-manager-search></label><label>${text('حالة الشفت','Shift state')}<select data-manager-status><option value="all">${text('الكل','All')}</option><option value="pending">${text('يحتاج إجراء','Action needed')}</option><option value="approved">${text('المراجعة معتمدة','Review approved')}</option></select></label><p>${text('البحث ضمن النتائج المعروضة.','Search within these results.')} <strong data-visible-shifts></strong></p></div><div class="ac-shift-cards">`+cards.map(c=>`<details class="ac-manager-card panel" data-manager-card="${esc(c.id)}" ${c.id===openId||openCards.has(c.id)?'open':''}><summary><span class="ac-shift-identity"><small>${c.period==='morning'?text('الشفت الصباحي','Morning shift'):text('الشفت المسائي','Evening shift')} · <bdi>${esc(c.day)}</bdi></small><strong class="ac-manager-title"><span>${esc(c.manager_name)}</span>${Number.isInteger(c.distinct_driver_count)?`<span class="ac-driver-count" data-driver-count>${text('عدد السائقين','Drivers')} <bdi>${c.distinct_driver_count}</bdi></span>`:''}</strong><small>${text('فترة التشغيل','Operating period')}: <bdi>${c.opened_at?dateTime(c.opened_at):'—'}</bdi> — <bdi>${c.closed_at?dateTime(c.closed_at):'—'}</bdi>${c.shift_no?' · '+esc(c.shift_no):''}</small></span><span class="ac-shift-state" data-ready="${dailyDone(c)}">${dailyDone(c)?text('مكتمل محاسبيًا','Daily close complete'):c.approved_day?text('المراجعة معتمدة • التسوية معلقة','Review approved • settlement pending'):c.ready?text('جاهز لاعتماد الشفت','Ready for shift approval'):text('يحتاج إجراء','Action needed')}</span><span class="ac-shift-progress"><strong><bdi>${c.review_completed??0} / ${c.expected_driver_count??c.total}</bdi></strong><small>${text('مراجعات السائقين حسب الشفت','Driver reviews by shift')}</small><progress max="100" value="${c.completion_percent}" aria-label="${text('استكمال متطلبات المراجعة المحاسبية فقط','Accounting review requirements only')}"></progress></span><span class="ac-shift-open-label">${text('فتح الشفت وإجراءات السائقين','Open shift and driver actions')} <span aria-hidden="true">⌄</span></span>${!c.approved_day?managerCardNext(c):''}</summary>${c.approved_day?managerCardNext(c):''}${workSteps(c)}<div data-guide aria-live="polite"></div>${managerCardDrivers(c)}<details class="ac-shift-audit"><summary>${text('تفاصيل المتطلبات والموانع','Requirements and blockers')}</summary><p class="ac-shift-meta">${text('وقت الشفت','Shift time')}: ${c.opened_at?dateTime(c.opened_at):'—'} → ${c.closed_at?dateTime(c.closed_at):'—'} · ${text('النطاق','Scope')}: ${esc((c.branch_names||[]).join(' / ')||'—')}</p><div class="ac-card-metrics"><span>${text('شفتات السائقين','Driver shifts')}: ${c.expected_driver_count??c.total}</span><span>${text('المتبقي','Remaining')}: ${c.remaining_count??Math.max(0,c.total-(c.review_completed||0))}</span><span>${text('يحتاج مراجعة فرق','Variance review needed')}: ${c.review_needed_count??0}</span><span>${text('الموازنات المعتمدة','Approved balances')}: ${c.balance_completed} / ${c.expected_driver_count??c.total}</span><span>${text('الكاش المستلم','Cash received')}: ${c.cash_completed} / ${c.expected_driver_count??c.total}</span><span>${text('سائقون متأخرون','Overdue drivers')}: ${c.overdue_count??0}</span><span>${text('مستحقات التقفيلة المسواة — كاش وشبكة مسجلة','Closure obligations settled — cash and recorded card')}: ${c.completed??0} / ${c.expected_driver_count??c.total}</span>${c.outstanding_receivable_halalas>0?`<span>${text('مبالغ لنا باقية تحت المتابعة','Receivables still under follow-up')}: ${esc(money(c.outstanding_receivable_halalas))}</span>`:''}${c.outstanding_payable_halalas>0?`<span>${text('مبالغ علينا باقية تحت المتابعة','Payables still under follow-up')}: ${esc(money(c.outstanding_payable_halalas))}</span>`:''}</div>${c.operationally_closed===false?`<p class="notice ac-shortage">${text('تجاوز شفت المدير وقت نهايته وما زال مفتوحًا؛ مدير التوصيل مسؤول عن استكمال إجراءات النهاية. لم يقفل أو يعتمد ماليًا.','Manager shift passed its end time and remains open; the delivery manager must complete end-of-duty procedures. No financial close or approval was made.')}${c.manager_completion_due_at?' · '+dateTime(c.manager_completion_due_at):''}</p>`:c.financial_ledger_closed===false?`<p class="notice">${text('انتهت المناوبة تشغيليًا؛ بانتظار استكمال جرد الأكياس والإسناد المحاسبي. لم تعتمد ماليًا.','Duty ended operationally; bag counts and accounting allocation remain pending. Not financially approved.')}</p>`:''}${c.pending_driver_count?`<p class="ac-note">${text('تقفيلات سائقين بانتظار اكتمال السجلات: ','Driver closures awaiting complete records: ')}${c.pending_driver_count}</p>`:''}${managerCardBlockers(c)}</details>${c.manager_report_id?`<p><a href="/api/accounting/driver-settlements/${encodeURIComponent(c.manager_report_id)}/print" target="_blank" rel="noopener">${text('تقفيلة المدير المحفوظة','Saved manager closure')}</a></p>`:''}<p class="ac-note">${text('اعتماد المراجعة لا يثبت سداد المستحقات أو مطابقة البنك.','Review approval does not establish settlement of outstanding amounts or bank matching.')}</p>${c.due_on?`<p class="${c.overdue?'ac-shortage':'ac-note'}">${text('آخر موعد للإقفال: ','Closure deadline: ')}${dateTime(c.due_at)}${c.overdue?text(' — متأخر',' — overdue'):''}</p>`:''}<div class="ac-table" tabindex="0"><table><thead><tr>${[tr('السائق','Driver'),tr('الشبكة','Card'),tr('الكاش المطلوب','Cash due'),tr('الكاش المستلم','Cash received'),tr('العجز','Shortage'),tr('الفائض','Surplus'),tr('الحالة والإجراء','Status and action')].map(s=>`<th>${esc(s)}</th>`).join('')}</tr></thead><tbody>${c.drivers.map(r=>settlementDriverRow(r,states)).join('')}</tbody></table></div>${c.approved_day?dayLinks(c.approved_day.id):options.can_review?`<button type="button" data-day-approve="${esc(c.id)}" ${!c.ready?'disabled':''}>${text('اعتماد مراجعة الشفت وإصدار التقرير','Approve shift review and issue report')}</button><p>${text('يتاح بعد توثيق الموازنة والكاش واعتماد معالجة الفروق. المبلغ المستحق يبقى ظاهرًا تحت المتابعة.','Available after documented balance, cash and approved variance treatment. Outstanding amounts remain visible under follow-up.')}</p>`:''}</details>`).join('')+'</div>'+(!cards.length?`<p class="ac-empty-state">${text('لا توجد تقفيلات مديرين ضمن نطاقك','No manager closures in your scope')}</p>`:'');
    const picker=host.querySelector('[data-cc-period]');
    if(picker?.addEventListener)picker.addEventListener('submit',event=>{
      event.preventDefault();
      guarded(async()=>{
        const fd=new FormData(picker),start=fd.get('start'),end=fd.get('end');
        if(start>end||Date.parse(end)-Date.parse(start)>366*86400000)throw new Error(tr('تحقق من ترتيب التاريخين واختر فترة لا تتجاوز سنة.','Select a valid period up to one year.'));
        const previous=host.__dailyRange;
        host.__dailyRange={start,end};
        try{await loadManagerCards();}catch(err){host.__dailyRange=previous;throw err;}
        managerCardFocus='';view.dailyRange=host.__dailyRange;saveManagerCardView();
      });
    });
    host.querySelector('[data-cc-archive]')?.addEventListener?.('click',()=>guarded(async()=>{
      host.__dailyRange=null;managerCardFocus='';managerCardOffset=0;
      await loadManagerCards();
    }));
    if(managerCardOffset||result.has_more){
      host.querySelector('#ac-results').insertAdjacentHTML('beforeend',`<nav class="ac-card-pages" aria-label="${text('صفحات شفتات المحاسبة','Accounting shift pages')}"><button type="button" data-manager-page="previous" ${!managerCardOffset?'disabled':''}>${text('السابق','Previous')}</button><span>${text('صفحة','Page')} ${Math.floor(managerCardOffset/20)+1} · ${text('المعلق أولا ثم الأرشيف','Pending first, then archive')}</span><button type="button" data-manager-page="next" ${!result.has_more?'disabled':''}>${text('التالي','Next')}</button></nav>`);
      host.querySelectorAll('[data-manager-page]').forEach(button=>button.onclick=async()=>{managerCardFocus='';managerCardOffset=Math.max(0,managerCardOffset+(button.dataset.managerPage==='next'?20:-20));await loadManagerCards();host.querySelector('#ac-results').scrollIntoView({block:'start'});});
    }
    bindSettlementActions(rows);
    host.querySelectorAll('[data-driver-file]').forEach(b=>b.onclick=()=>guarded(async()=>{
      const r=rows.find(row=>row.id===b.dataset.driverFile);
      if(!r?.user_id||!r.day||!options.can_report)return;
      const q=new URLSearchParams({start:r.day,end:r.day,group:'driver_statement',driver_ids:r.user_id,lang,format:'json'});
      const file=await api('/api/accounting/reports?'+q);
      if(!b.isConnected||host.accountingSession!==options.accountingSession||document.querySelector('#modal[open]'))return;
      const entries=(file.settlements||[]).filter(e=>e.driver_id===r.user_id&&e.day===r.day);
      if(!entries.some(e=>e.id===r.id))throw new Error(tr('تعذر التحقق من ربط الشفت بملف السائق','Could not verify this shift in the driver file'));
      modal(tr('ملف السائق','Driver file')+' · '+r.driver_name+' · '+r.day,driverRecords(entries));
    }));
    bindManagerBagActions(cards);
    host.querySelectorAll('[data-manager-day-split]').forEach(button=>button.onclick=()=>guarded(async()=>{
      const id=button.dataset.managerDaySplit,path='/api/accounting/manager-cards/'+encodeURIComponent(id)+'/day-split';
      const preview=await api(path);
      const amount=(day,method)=>(day.collections||[]).find(row=>row.method===method)?.amount_halalas||0;
      const lines=preview.days.map(day=>`<tr><td><bdi>${esc(day.day)}</bdi></td><td>${esc(day.driver_duties)}</td><td>${esc(day.order_count)}</td><td>${esc(money(amount(day,'cash')))}</td><td>${esc(money(amount(day,'card')))}</td><td>${esc(day.bag_count)}</td></tr>`).join('');
      modal(tr('معاينة فصل التقفيلات','Preview closure separation'),`<form class="ac-case-form"><p>${text('ستظهر كل مناوبة في بطاقة مستقلة. تبقى الأكياس والإيصالات والمبالغ الأصلية محفوظة.','Each duty gets a separate card. Original bags, receipts and amounts are retained.')}</p><div class="ac-table"><table><thead><tr><th>${text('اليوم','Day')}</th><th>${text('شفتات السائقين','Driver duties')}</th><th>${text('الطلبات','Orders')}</th><th>${text('الكاش المحصل','Collected cash')}</th><th>${text('الشبكة المسجلة','Recorded card')}</th><th>${text('الأكياس','Bags')}</th></tr></thead><tbody>${lines}</tbody></table></div><label>${text('سبب التصحيح','Correction reason')}<textarea name="reason" required minlength="5" maxlength="2000"></textarea></label><label><input type="checkbox" name="confirmed" required> ${text('راجعت توزيع التقفيلات والمبالغ','I reviewed the closure and amount breakdown')}</label><button type="submit">${text('فصل التقفيلات','Separate closures')}</button></form>`,async fd=>{
        await mutation(path,{fingerprint:preview.fingerprint,reason:fd.get('reason'),confirmed:fd.get('confirmed')==='on'});
        closeModal();await loadManagerCards(id);
      });
    }));
    bindManagerFilters(cards);bindCenter(cards);bindClosureGuide(cards);
    for(const card of host.querySelectorAll('[data-manager-card]')){
      card.addEventListener('toggle',()=>{if(card.open)managerCardOpenIds.add(card.dataset.managerCard);else managerCardOpenIds.delete(card.dataset.managerCard);saveManagerCardView();});
      const table=card.querySelector('.ac-table');if(table)table.scrollLeft=tablePositions.get(card.dataset.managerCard)||0;
    }
    if(previousCards.length)window.scrollTo({top:position,behavior:'instant'});
    host.querySelectorAll('[data-day-approve]').forEach(b=>b.onclick=()=>{
      const card=cards.find(c=>c.id===b.dataset.dayApprove);
      const clean=card?.ready&&card.drivers.length>0&&card.drivers.every(r=>r.channels_matched&&r.cash_received_halalas===r.cash_due_halalas&&!r.variance_pending)&&
        !card.review_needed_count&&!card.custody_review_pending&&!card.outstanding_receivable_halalas&&!card.outstanding_payable_halalas;
      modal(tr('اعتماد تقفيلة اليوم','Approve day closure'),`<form class="ac-case-form"><p>${text('يحفظ تقريرًا ثابتًا باسم كل سائق، بالمبالغ والفروقات وسجل التعديلات.','Saves a fixed report per driver with amounts, variances and adjustment history.')}</p><p>${esc(card.manager_name)} · ${esc(card.day)} · ${esc(card.drivers.length)} ${text('سائق / شفت','driver shifts')}</p><label>${clean?text('ملاحظة اختيارية','Optional note'):text('ملاحظة الاعتماد','Approval note')}<textarea name="note" ${clean?'':'required'} minlength="3" maxlength="2000"></textarea></label><button type="submit">${text('اعتماد وإصدار التقرير','Approve and issue report')}</button></form>`,async fd=>{await mutation('/api/accounting/manager-cards/'+encodeURIComponent(b.dataset.dayApprove)+'/approve-day',{note:String(fd.get('note')||'').trim()||(clean?'اعتماد مراجعة الشفت وإصدار التقرير':'')});closeModal();await loadManagerCards(b.dataset.dayApprove);});
    });
  }
  // Reuse the permitted controls. Only the accountant submits each form.
  function bindClosureGuide(cards){
    if(!options.can_review)return;
    for(const panel of host.querySelectorAll('[data-manager-card]')){
      const card=cards.find(c=>c.id===panel.dataset.managerCard);
      if(!card||dailyDone(card)||card.operationally_closed===false)continue;
      const slot=panel.querySelector('[data-guide]');
      if(!slot?.append)continue;
      // A peer's unresolved exception must not hide another driver's counted bag.
      const eligible=Array.from(panel.querySelectorAll('.ac-pending-driver [data-ac-driver-allocate]')).find(el=>
        el.closest('[data-inline-bag]')&&!el.closest('[data-inline-bag]').querySelector('[data-manager-bag-custody]'));
      if(eligible&&!card.approved_day){
        const next=document.createElement('button');
        next.type='button';next.className='ac-guide-button';next.dataset.manualReview='true';
        next.textContent=tr('متابعة تسوية السائق','Review driver settlement')+' · '+eligible.closest('.ac-pending-driver').querySelector('strong').textContent;
        next.onclick=()=>{if(panel.isConnected&&!busy)eligible.click();};
        slot.append(next);
        continue;
      }
      const stop=card.custody_review_pending||card.review_needed_count||
        card.drivers.some(r=>r.variance_pending)||card.cash_bags?.some(b=>b.accounting_custody_review_required);
      const followUp=card.approved_day&&(card.outstanding_receivable_halalas||card.outstanding_payable_halalas);
      if((stop&&!card.ready)||followUp){
        const pending=card.drivers.find(r=>r.variance_pending||r.financial_state==='review_approved_outstanding');
        const action=panel.querySelector('[data-manager-bag-custody]:enabled')||
          Array.from(panel.querySelectorAll('[data-variance-confirm]:enabled')).find(el=>el.dataset.varianceConfirm===pending?.id);
        if(action){
          const link=document.createElement('button');
          link.type='button';
          link.className='ac-guide-button';
          link.dataset.manualReview='true';
          link.textContent=[tr('مراجعة ومتابعة','Review and follow up'),action.dataset.varianceConfirm?pending?.driver_name:action.closest('[data-inline-bag]')?.querySelector('strong')?.textContent,action.textContent].filter(Boolean).join(' · ');
          link.onclick=()=>{if(panel.isConnected&&host.accountingSession===options.accountingSession)action.click();};
          slot.append(link);
          continue;
        }
        slot.textContent=tr('راجع الفروقات الموضحة. يمكن تسوية بقية السائقين من بطاقاتهم.','Review flagged differences. Other drivers can be settled individually.');
        continue;
      }
      if(card.approved_day)continue;
      let target=panel.querySelector('[data-manager-bag-count]:enabled'),name='';
      if(target)name=card.cash_bags.find(b=>b.id===target.dataset.managerBagCount)?.driver_name;
      else if(card.financial_ledger_closed!==false&&!card.cash_bags?.some(b=>!b.count_id)){
        for(const row of panel.querySelectorAll('[data-driver-row]')){
          const r=card.drivers.find(d=>d.id===row.dataset.driverRow);
          if(!r)continue;
          if(!r.balance_approved)target=row.querySelector('[data-driver-balance]:enabled');
          else if(!r.cash_recorded&&r.countedBag)target=row.querySelector('[data-driver-receipt]:enabled');
          if(target){name=r.driver_name;break;}
        }
        if(!target&&card.ready)target=panel.querySelector('[data-day-approve]:enabled');
      }
      if(!target)continue;
      const button=document.createElement('button');
      button.type='button';
      button.className='ac-guide-button';
      button.textContent=[tr('متابعة التقفيلة','Continue closure'),name,target.textContent].filter(Boolean).join(' · ');
      button.onclick=()=>{
        if(host.accountingSession!==options.accountingSession||!panel.isConnected||panel.hidden||!panel.open||target.disabled||document.querySelector('#modal[open]'))return;
        target.click();
        const form=document.querySelector('#modal[open] #modal-body form');
        if(!form)return;
        const info=document.createElement('p');
        info.className='notice';
        info.textContent=[ctx.brand,card.manager_name,card.day,card.shift_no,
          target.hasAttribute('data-day-approve')?tr('راجع الشفت قبل الاعتماد النهائي','Review this shift before approval'):
          tr('بعد الحفظ تفتح الخطوة التالية فقط. أغلق النافذة للتوقف.','Saving opens the next step for review. Close to pause.')].filter(Boolean).join(' · ');
        form.prepend(info);
        form.dataset.guideShift=card.id;
      };
      slot.append(button);
    }
  }
  function resumeClosure(form){
    const id=form?.dataset.guideShift;
    if(!id||host.accountingSession!==options.accountingSession||document.querySelector('#modal[open]')||document.querySelector('#modal-body form')!==form)return;
    const panel=Array.from(host.querySelectorAll('[data-manager-card]')).find(el=>el.dataset.managerCard===id);
    if(!panel?.open||panel.hidden)return;
    const slot=panel.querySelector('[data-guide]');
    if(!slot)return;
    slot.scrollIntoView({block:'center'});
    // Leave the final approval as a separate explicit action on the card.
    if(!panel.querySelector('[data-day-approve]:enabled'))slot.querySelector('button:not([data-manual-review])')?.click();
  }
  function dailyDone(c){return c.daily_complete??!!c.final_complete;}
  function workTags(c){
    const tags = [];
    if(c.bank_pending_count)tags.push('bank');
    if(dailyDone(c))return [...tags,'done'];
    tags.push('open');
    if(!c.approved_day&&(c.overdue||(c.due_at&&Date.parse(c.due_at)<Date.now())))tags.push('late');
    if(c.cash_bags?.some(b=>!b.count_id))tags.push('bags');
    if((c.operationally_closed!==false&&c.financial_ledger_closed===false)||c.pending_drivers?.some(d=>d.responsible==='accounting')||
       c.balance_completed<c.total||c.cash_completed<c.total)tags.push('allocate');
    if(c.review_needed_count||c.custody_review_pending||c.outstanding_receivable_halalas||c.outstanding_payable_halalas||
       c.cash_bags?.some(b=>b.accounting_custody_review_required))tags.push('variance');
    if(c.ready&&!c.approved_day)tags.push('approval');
    return tags;
  }
  function closeCenter(cards){
    const tags=[['late','متأخر','Overdue'],['open','غير مكتمل','Incomplete'],['bags','بانتظار الجرد','Bag counts'],['allocate','الإسناد والموازنة','Allocation & balance'],['variance','فروق وذمم','Variances & dues'],['approval','بانتظار الاعتماد','Awaiting approval'],['done','مكتمل محاسبيًا','Daily close complete'],['bank','مطابقة البنك','Bank matching']];
    const pending=cards.filter(c=>!dailyDone(c)&&!c.approved_day&&c.operationally_closed!==false&&!c.pending_drivers?.some(d=>d.responsible==='delivery_manager'))
      .sort((a,b)=>Number(!!b.overdue)-Number(!!a.overdue)||String(a.day).localeCompare(String(b.day)));
    const next=pending[0];
    return `<section class="cc-panel"><h2>${text('المطلوب الآن','Tasks at a glance')}</h2>
      <form class="cc-period" data-cc-period>
        <label>${text('من يوم تشغيل','From')}<input type="date" name="start" required value="${esc(host.__dailyRange?.start||options.today||'')}"></label>
        <label>${text('إلى يوم تشغيل','Through')}<input type="date" name="end" required value="${esc(host.__dailyRange?.end||options.today||'')}"></label>
        <button type="submit">${text('عرض الفترة','Apply dates')}</button>
        <button type="button" class="ac-secondary" data-cc-archive>${text('تصفح الأرشيف','Browse archive')}</button>
      </form>
      <strong>${host.__dailyRange?text('كل شفتات الفترة','All shifts in period'):text('شفتات صفحة الأرشيف','Archive page')} · ${cards.length}</strong>
      ${next?`<div class="cc-next"><strong>${esc(next.manager_name)} · ${next.period==='morning'?text('صباحي','Morning'):text('مسائي','Evening')} · <bdi>${esc(next.day)}</bdi></strong>
      ${managerCardNext(next)}<button type="button" data-cc-next="${esc(next.id)}">${text('فتح الشفت','Open shift')}</button></div>`:''}
      <p>${text('قد يظهر الشفت في أكثر من حالة. مطابقة البنك مستقلة عن الإقفال اليومي.','Statuses can overlap. Bank matching is independent of daily close.')}</p>
      <button type="button" class="ac-secondary" aria-expanded="false" data-cc-history>${text('المراجعات والذمم المعلقة لكل الفترات','Review and balance backlog • all dates')}</button>
      <div class="cc-history" data-cc-list hidden></div>
      <div class="cc-tiles">${tags.map(([key,ar,en])=>`<button type="button" aria-pressed="false" data-cc-tag="${key}"><b>${cards.filter(c=>workTags(c).includes(key)).length}</b><span>${text(ar,en)}</span></button>`).join('')}</div></section>`;
  }
  function workSteps(c){
    const expected=c.expected_driver_count??c.total;
    const bags=c.cash_bags||[], list=[
      [tr('جرد الأكياس','Bag counts'),bags.filter(b=>b.count_id).length,bags.length],
      [tr('تقارير السائقين','Driver reports'),c.drivers.length,expected],
      [tr('الموازنة','Balance'),c.balance_completed,expected],
      [tr('استلام الكاش','Cash received'),c.cash_completed,expected],
      [tr('التسوية اليومية','Daily settlement'),c.drivers.filter(r=>r.financially_complete).length,expected]];
    const manager=options.can_review&&ctx.openSharedManagerClosure&&c.operationally_closed&&c.financial_ledger_closed===false&&!(c.pending_drivers||[]).length&&bags.every(b=>b.count_id);
    const bank=options.bank_matching_enabled&&options.can_review&&['owner','admin'].includes(user.role);
    return `<div class="cc-steps">${list.map(([label,n,total])=>`<span>${esc(label)} <bdi>${total?String(n??0)+' / '+total:'—'}</bdi></span>`).join('')}</div>
      ${manager?`<button type="button" data-cc-manager="${esc(c.id)}">${text('استكمال إسناد المدير','Complete manager allocation')}</button>`:''}
      ${c.bank_pending_count?bank?`<button type="button" data-cc-bank="${esc(c.day)}">${text('مطابقة دفعات البنك','Match bank batches')} · ${c.bank_pending_count}</button>`:`<p>${text('مطابقة البنك معلقة. راجع التهيئة والصلاحيات.','Bank evidence pending. Check configuration and access.')}</p>`:''}`;
  }
  function bindHistory(){
    const button=host.querySelector('[data-cc-history]');
    if(!button)return;
    button.onclick=()=>guarded(async()=>{
      const area=host.querySelector('[data-cc-list]');
      if(!area.hidden){area.hidden=true;button.setAttribute('aria-expanded','false');return;}
      const inbox=await api('/api/accounting/work-inbox');
      if(!area.isConnected)return;
      const shifts=inbox.shifts||[], dues=inbox.outstanding||[];
      const render=(title,rows)=>`<h3>${title} · ${rows.length}</h3>${rows.map(r=>`<button type="button" class="ac-secondary" data-cc-jump="${esc(r.id)}"><bdi>${esc(r.day)}</bdi> · ${esc(r.manager||r.driver)} ${r.shift_no?'#'+esc(r.shift_no):''}</button>`).join('')}`;
      area.innerHTML=render(text('شفتات تنتظر اعتماد المراجعة','Awaiting review approval'),shifts)+render(text('ذمم قيد المتابعة','Outstanding balances'),dues);
      area.hidden=false;button.setAttribute('aria-expanded','true');
      area.querySelectorAll('[data-cc-jump]').forEach(b=>b.onclick=()=>guarded(async()=>{
        view.openWorkShift=b.dataset.ccJump;await loadDriverSettlements();
      }));
    });
  }
  function bindCenter(cards){
    bindHistory();
    host.querySelectorAll('[data-cc-next]').forEach(button=>button.onclick=()=>{
      const card=Array.from(host.querySelectorAll('[data-manager-card]')).find(el=>el.dataset.managerCard===button.dataset.ccNext);
      if(!card)return;
      host.querySelectorAll('[data-cc-tag]').forEach(el=>el.setAttribute('aria-pressed','false'));
      host.querySelector('[data-manager-search]').value='';
      const status=host.querySelector('[data-manager-status]');
      status.value='all';status.dispatchEvent(new Event('change'));
      card.open=true;card.querySelector('summary').focus({preventScroll:true});card.scrollIntoView({block:'start'});
    });
    host.querySelectorAll('[data-cc-tag]').forEach(b=>b.onclick=()=>{
      const on=b.getAttribute('aria-pressed')!=='true';
      host.querySelectorAll('[data-cc-tag]').forEach(el=>el.setAttribute('aria-pressed',String(on&&el===b)));
      const status=host.querySelector('[data-manager-status]');
      status.value='all'; status.dispatchEvent(new Event('change'));
    });
    host.querySelectorAll('[data-cc-bank]').forEach(b=>b.onclick=()=>guarded(()=>window.KPSBankMatching.open({...ctx,start:b.dataset.ccBank,end:b.dataset.ccBank})));
    host.querySelectorAll('[data-cc-manager]').forEach(b=>b.onclick=()=>guarded(()=>ctx.openSharedManagerClosure(b.dataset.ccManager)));
  }
  function missingStatements(){
    const rows=data.unfinished||[];
    if(!rows.length)return '';
    return `<section class="cc-panel"><h2>${text('شفتات خارج الإجمالي بانتظار التقرير','Shifts excluded pending reports')} · ${rows.length}</h2>
      <p>${text('الأرقام المالية أدناه تخص التقارير الصادرة فقط. الشفتات التالية لم تدخل الإجمالي أو تصنيف العجز.','Totals cover issued reports only. These shifts are excluded from amounts and variance filters.')}</p>
      ${rows.map(r=>`<div class="cc-record"><strong>${esc(r.driver)}</strong><bdi>${esc(r.day)} · D-${esc(String(r.shift_no).padStart(6,'0'))}</bdi><span>${text('طلبات مكتملة','Delivered')} · ${esc(r.completed_orders)}</span><button type="button" data-cc-focus="${esc(r.manager_shift_id)}">${text('فتح شفت المدير','Open manager shift')} ${esc(r.manager_no)}</button></div>`).join('')}</section>`;
  }
  function bindManagerFilters(cards){
    const search=host.querySelector('[data-manager-search]'),status=host.querySelector('[data-manager-status]');
    if(!search?.addEventListener||!status?.addEventListener)return;
    const saved=host.__managerFilters||{search:'',status:'all'};
    search.value=saved.search;status.value=saved.status;
    const apply=()=>{
      const term=search.value.trim().toLocaleLowerCase(),state=status.value;
      host.__managerFilters={search:search.value,status:state};
      let visible=0;
      for(const element of host.querySelectorAll('[data-manager-card]')){
        const card=cards.find(c=>c.id===element.dataset.managerCard);
        const tag=host.querySelector('[data-cc-tag][aria-pressed="true"]')?.dataset?.ccTag;
        const show=!!card&&(!tag||workTags(card).includes(tag))&&[card.manager_name,card.day,card.shift_no,...(card.branch_names||[]),...[...(card.drivers||[]),...(card.pending_drivers||[])].flatMap(d=>[d.driver_name,d.shift_no])].join(' ').toLocaleLowerCase().includes(term)&&(state==='all'||(state==='approved'?!!card.approved_day:!dailyDone(card)));
        element.hidden=!show;if(show)visible++;
      }
      host.querySelector('[data-visible-shifts]').textContent=tr('الظاهر: ','Visible: ')+visible+' / '+cards.length;
    };
    search.addEventListener('input',apply);status.addEventListener('change',apply);apply();
  }
  function managerCardDrivers(card){
    const bags=card.cash_bags||[];
    const pending=(card.pending_drivers||[]).filter(d=>!card.drivers.some(r=>r.shift_id===d.id));
    const content=pending.map(driver=>{
      const mine=bags.filter(b=>(b.shift_ids||[b.anchor_shift_id]).includes(driver.id));
      return `<article class="ac-pending-driver" data-pending-driver="${esc(driver.id)}"><header><strong>${esc(driver.driver_name)} ${driver.shift_no?'<bdi> D-'+esc(String(driver.shift_no).padStart(6,'0'))+'</bdi>':''}</strong><span>${driver.responsible==='accounting'?text('بانتظار المحاسبة','Awaiting accounting'):text('بانتظار مدير التوصيل','Awaiting delivery manager')}</span></header><small class="${driver.overdue?'ac-shortage':'ac-note'}">${driver.due_at?text('آخر موعد: ','Due: ')+dateTime(driver.due_at)+' · '+(driver.overdue?text('متأخر','Overdue'):text('ضمن المهلة','Within deadline')):text('موعد النهاية غير موثق؛ يلزم مراجعة سجل الشفت','End time undocumented; review the shift record')}</small>${mine.map(managerBagCard).join('')}${!mine.length?`<p>${driver.responsible==='accounting'?(Array.isArray(card.cash_bags)?text('راجع الإقرار. لم يظهر كيس مرتبط بهذه الوردية ضمن صلاحياتك.','Review the declaration. No bag linked to this shift is visible in your scope.'):text('تفاصيل جرد الكيس غير متاحة لهذه البطاقة.','Bag evidence is unavailable for this card.')):text('ينهي مدير التوصيل إجراءات السائق أولا؛ لا يوجد إقفال محاسبي جاهز.','The delivery manager must finish the driver procedures first; no accounting closure is ready.')}</p>`:''}${options.can_review&&ctx.openSharedDriverClosure&&driver.responsible==='accounting'&&!mine.length&&Array.isArray(card.cash_bags)?`<button type="button" data-ac-driver-allocate="${esc(driver.id)}">${text('استكمال إجراءات السائق','Complete driver procedures')}</button>`:''}</article>`;
    }).join('');
    const pendingIds=new Set(pending.map(d=>d.id));
    const remaining=bags.filter(b=>!(b.shift_ids||[b.anchor_shift_id]).some(id=>pendingIds.has(id)));
    return `<section class="ac-shift-drivers">${card.can_split_manager_days?`<button type="button" class="ac-secondary" data-manager-day-split="${esc(card.id)}">${text('معاينة فصل التقفيلات','Preview closure separation')}</button>`:''}<h3>${text('السائقون في فترة هذا الشفت','Drivers in this shift period')}</h3>${content}${remaining.map(managerBagCard).join('')}</section>`;
  }
  function managerBagCard(b){
    return `<article class="ac-inline-bag" data-inline-bag="${esc(b.id)}"><div><strong>${esc(b.driver_name)}</strong><small>${text('الكيس','Bag')}: <bdi>${esc(b.reference)}</bdi></small><small>${text('مكان الكيس','Bag location')}: ${esc(b.destination==='manager_vault'?tr('خزنة مدير التوصيل','Delivery manager vault'):b.branch_name||'—')}</small></div><div><small>${text('المعلن','Declared')}: ${esc(money(b.declared_cash_halalas))}</small><strong>${b.count_id?text('المعدود فعليا','Actually counted')+': '+esc(money(b.received_cash_halalas)):text('لم يسجل استلام المحاسبة','Accounting receipt not recorded')}</strong>${b.count_id?`<small>${text('جرده','Counted by')} ${esc(b.counted_by_name||'—')}${b.counted_at?' · '+dateTime(b.counted_at):''}</small>`:''}</div><div>${!options.can_review?'':!b.count_id?(b.ready_to_count?`<button type="button" data-manager-bag-count="${esc(b.id)}">${text('سحب وجرد كيس السائق','Collect and count driver bag')}</button>`:`<small>${text('بانتظار استلام مدير التوصيل للكيس','Awaiting delivery manager bag receipt')}</small>`):`${(b.accounting_custody_difference_halalas||b.accounting_custody_card_difference_halalas)?`<button type="button" data-manager-bag-custody="${esc(b.id)}">${text('معالجة فرق جرد الكيس','Treat bag count difference')}</button>`:''}${ctx.openSharedDriverClosure?`<button type="button" class="ac-secondary" data-ac-driver-allocate="${esc(b.anchor_shift_id)}">${text('الإسناد والمطابقة','Attribution and reconciliation')}</button>`:''}`}</div></article>`;
  }
  function bindManagerBagActions(cards){
    const bags=cards.flatMap(card=>card.cash_bags||[]);
    host.querySelectorAll('[data-manager-bag-count]').forEach(button=>button.onclick=()=>{managerCardOpenIds.add(button.closest('[data-manager-card]').dataset.managerCard);saveManagerCardView();countWorkspaceBag(bags.find(b=>b.id===button.dataset.managerBagCount));});
    host.querySelectorAll('[data-manager-bag-custody]').forEach(button=>button.onclick=()=>{const bag=bags.find(b=>b.id===button.dataset.managerBagCustody);if(bag)return guarded(()=>openTreatments({id:bag.id,custody_bag_id:bag.id,driver_name:bag.driver_name,day:bag.shift_date}));});
    host.querySelectorAll('[data-ac-driver-allocate]').forEach(button=>button.onclick=()=>guarded(()=>{
      const open=button.closest('[data-inline-bag]')&&ctx.openCountedDriver||ctx.openSharedDriverClosure;
      return open(button.dataset.acDriverAllocate);
    }));
  }
  function managerCardNext(card){
    let next;
    if(dailyDone(card))next=card.bank_pending_count?tr('اكتمل الإقفال اليومي. تبقى مطابقة البنك للمراجعة المستقلة.','Daily close complete. Bank matching remains open.'):tr('اكتملت إجراءات الإقفال اليومي.','Daily close complete.');else if(card.approved_day)next=tr('المراجعة معتمدة؛ تابع المبالغ المستحقة ومطابقة البنك إن وجدت.','Review approved; follow outstanding amounts and bank matching where applicable.');
    else if(card.operationally_closed===false)next=tr('مدير التوصيل يستكمل إجراءات نهاية شفته وشفتات السائقين؛ لا تعتبر المناوبة منتهية تلقائيا.','The delivery manager completes end-of-duty procedures for the manager and drivers; the duty is not ended automatically.');
    else if(card.financial_ledger_closed===false||card.pending_drivers?.some(driver=>driver.responsible==='accounting')){
      const bags=card.cash_bags||[];
      const counted=bags.filter(b=>b.count_id).length;
      next=bags.length
        ?tr(`تم جرد ${counted} من ${bags.length} أكياس. اتبع الإجراء الموضح لكل كيس، ثم استكمل الإسناد والمطابقة.`,`Counted ${counted} of ${bags.length} bags. Follow each bag’s current action and complete attribution and reconciliation.`)
        :tr('راجع حالة الإقرار والإسناد في بطاقة السائق.','Review the declaration and allocation status on the driver card.');
    }
    else if(card.pending_drivers?.length)next=tr('مدير التوصيل يستكمل تقفيلات السائقين الموضحة أدناه.','The delivery manager completes the driver closures listed below.');
    else if(card.expected_driver_count===0)next=tr('لا توجد شفتات سائقين مرتبطة. راجع سجل التشغيل قبل الإقفال.','No driver shifts linked. Verify the duty record.');
    else if(card.cash_bags?.some(b=>!b.count_id))next=tr('استكمل جرد الأكياس المتبقية.','Count the remaining bags.');
    else if(card.custody_review_pending||card.cash_bags?.some(b=>b.accounting_custody_review_required))next=tr('راجع فرق جرد الكيس قبل الاعتماد.','Review the bag discrepancy.');
    else if(card.review_needed_count)next=tr('افتح معالجة الفرق، وحدد المسؤول عن المتابعة واطلب الاعتماد المستقل.','Open variance treatment, assign a follow-up owner and request independent approval.');
    else if(card.balance_completed<card.total)next=tr('راجع موازنة الشبكة والكاش واعتمد المبالغ بالأدلة.','Review card and cash balances and approve amounts from evidence.');
    else if(card.cash_completed<card.total)next=tr('وثق النقد المستلم فعليا لكل سائق؛ اترك غير المستلم بانتظار الاستلام.','Record actually received cash per driver; leave unreceived cash pending.');
    else if(card.ready)next=tr('اعتمد مراجعة تقفيلة اليوم وأصدر التقرير من هذه البطاقة.','Approve the day closure review and issue the report from this card.');
    else next=tr('راجع المتطلبات والموانع الموضحة أدناه قبل الاعتماد.','Review the requirements and blockers below before approval.');
    return `<p class="ac-next-action"><strong>${text('الخطوة التالية','Next step')}:</strong> ${esc(next)}</p>`;
  }
  function managerCardBlockers(card){
    const reasons={manager_shift_open:['إنهاء شفت مدير التوصيل المتجاوز لموعد النهاية واستكمال تقفيلات سائقيه','Complete the overdue manager shift and its driver closures'],driver_accounting_pending:['انتهت مناوبة السائق؛ راجع استلام وجرد كيسه ثم استكمل الإسناد المحاسبي لإصدار التقفيلة المالية','Driver duty ended; review bag receipt/count and complete accounting allocation to issue the financial closure'],driver_accounting_records_pending:['استكمال السجلات المالية للسواقين المنتهية مناوباتهم بعد مراجعة الاستلام والجرد والإسناد','Complete financial records for drivers whose duties ended after receipt/count and allocation review'],financial_integrity_pending:['تفاصيل التقفيلة أو أدلتها لا تطابق الإجماليات؛ راجع الأصل','Closure details or evidence do not match totals; review the original'],manager_allocation_pending:['استكمال جرد الأكياس والإسناد المحاسبي','Complete bag counts and accounting allocation'],driver_records_pending:['استكمال تقفيلات السواقين الناقصة','Complete missing driver closures'],balance_approval_pending:['مراجعة واعتماد الموازنات','Review and approve balances'],cash_receipt_pending:['توثيق استلام الكاش بعد وصوله فعليا','Record cash receipt after physical delivery'],variance_treatment_pending:['معالجة فروق الكاش والشبكة بالأدلة واعتمادها','Document and approve cash/card variance treatments'],driver_shift_open:['إنهاء شفت السائق وإرسال تقفيلته','End the driver shift and send its closure'],driver_report_missing:['مراجعة تقفيلة السائق الناقصة واستكمال إرسالها','Review and complete the missing driver closure submission']};
    const items=(card.blockers||[]).map(b=>`<li>${esc(tr(...(reasons[b.reason]||[b.message||b.reason,b.message||b.reason])))} — ${b.responsible==='delivery_manager'?text('المسؤول: مدير التوصيل','Responsible: delivery manager'):text('المسؤول: المحاسبة','Responsible: accounting')}</li>`);
    for(const driver of card.pending_drivers||[])items.push(`<li>${esc(driver.driver_name)}: ${esc(tr(...(reasons[driver.reason]||[driver.reason,driver.reason])))} — ${driver.responsible==='accounting'?text('المسؤول: المحاسبة','Responsible: accounting'):text('المسؤول: مدير التوصيل','Responsible: delivery manager')}</li>`);
    return items.length?`<div class="ac-card-blockers" role="note"><strong>${text('سبب تعذر الإقفال والإجراء المطلوب','Closure blockers and required actions')}</strong><ul>${items.join('')}</ul></div>`:'';
  }
  function dayLinks(id){return `<div class="ac-day-report"><strong>${text('مراجعة تقفيلة اليوم معتمدة — التقرير محفوظ','Day closure review approved — report saved')}</strong> <a href="/api/accounting/days/${encodeURIComponent(id)}?format=pdf&lang=${lang}" target="_blank" rel="noopener">PDF</a> <a href="/api/accounting/days/${encodeURIComponent(id)}?format=xlsx&lang=${lang}">Excel</a></div>`;}

  async function loadCashBagQueue(){
    const area=host.querySelector('#ac-workspace');
    if(!area)return;
    const helpOpen=area.querySelector('.ac-workspace-help')?.open??view.workspaceHelpOpen??false;
    area.innerHTML=`<details class="ac-workspace-help" ${helpOpen?'open':''}><summary>${text('دليل الإقفال وأكياس خارج البطاقات','Closure guide and bags outside cards')}</summary><section class="ac-workflow"><h2>${text('إجراءات المحاسبة في مكان واحد','Accounting work in one place')}</h2><ol><li><strong>${text('استلام الكيس وجرده','Collect and count the bag')}</strong><span>${text('سجل النقد الذي سحبته وعددته فعليا فقط','Record only cash physically collected and counted')}</span></li><li><strong>${text('إسناد المبالغ بالأدلة','Attribute amounts from evidence')}</strong><span>${text('حفظ الأصل والمراجعة المستقلة حسب الصلاحية','Preserve originals and independent review within permissions')}</span></li><li><strong>${text('المطابقة ومعالجة الفروق','Reconcile and treat differences')}</strong><span>${text('مراجعة الكاش والشبكة دون تحميل السائق تلقائيا','Review cash and card without automatic driver liability')}</span></li><li><strong>${text('الاعتماد وإصدار التقرير','Approve and issue the report')}</strong><span>${text('يتاح بعد اكتمال المتطلبات؛ مطابقة البنك مستقلة','Available when requirements are complete; bank matching is separate')}</span></li></ol><p class="ac-note">${text('فتح التقفيلة أو انتهاء الشفت لا يعني استلام الكيس. النقد غير المستلم يبقى بانتظار الاستلام ولا يسجل عجزا بسبب التأخير.','Opening a closure or ending a shift does not receive its bag. Unreceived cash stays pending and does not become a shortage because of delay.')}</p><div class="ac-workflow-actions">${options.can_review&&ctx.openSharedAccounting?`<button type="button" data-ac-allocation>${text('التقفيلات بانتظار الإسناد','Closures awaiting attribution')}</button>`:''}<button type="button" data-ac-refresh-work>${text('تحديث الإجراءات','Refresh work queue')}</button></div><div class="ac-bag-queue" aria-live="polite"></div></section></details>`;
    area.querySelector('.ac-workspace-help').addEventListener('toggle',event=>{view.workspaceHelpOpen=event.target.open;});
    area.querySelector('[data-ac-refresh-work]').onclick=()=>guarded(load);
    area.querySelector('[data-ac-allocation]')?.addEventListener('click',()=>guarded(()=>ctx.openSharedAccounting()));
    if(!options.can_review)return;
    const box=area.querySelector('.ac-bag-queue');
    try{
      const response=await api('/api/cash-bags');
      if(!area.isConnected||!['settlements','matching'].includes(tab))return;
      const bags=response.bags,needsBagWork=b=>!b.count_id||!!((b.accounting_custody_difference_halalas||b.accounting_custody_card_difference_halalas)&&!b.custody_review?.financially_complete),pending=bags.filter(needsBagWork);
      box.innerHTML=`<header><h3>${text('أكياس السائقين والاستلام الفعلي','Driver bags and actual receipt')}</h3><strong>${pending.length} ${text('أكياس تحتاج متابعة ضمن القائمة','bags needing action in this list')}</strong></header><div class="ac-bag-filters"><label>${text('ابحث باسم السائق أو مرجع الكيس','Search driver or bag reference')}<input type="search" data-ac-bag-search></label><label>${text('حالة الكيس','Bag state')}<select data-ac-bag-state><option value="pending">${text('بانتظار الاستلام أو المعالجة','Awaiting collection or treatment')}</option><option value="counted">${text('تم الجرد','Counted')}</option><option value="all">${text('الكل','All')}</option></select></label></div><div data-ac-bag-list></div>`;
      box.querySelector('[data-ac-bag-search]').value=view.bagSearch||'';box.querySelector('[data-ac-bag-state]').value=view.bagState||'pending';
      let shownBags=view.shownBags||20;
      const render=()=>{
        const term=box.querySelector('[data-ac-bag-search]').value.trim().toLocaleLowerCase(),status=box.querySelector('[data-ac-bag-state]').value;
        const rows=bags.filter(b=>(status==='all'||(status==='counted'?!!b.count_id:needsBagWork(b)))&&[b.driver_name,b.reference,b.branch_name,b.shift_date].join(' ').toLocaleLowerCase().includes(term));
        box.querySelector('[data-ac-bag-list]').innerHTML=rows.slice(0,shownBags).map(b=>`<article class="ac-bag-row"><div><strong>${esc(b.driver_name)}</strong><small>${esc(b.shift_date||'—')} · ${esc(b.reference)}</small><small>${text('مكان الكيس','Bag location')}: ${esc(b.destination==='manager_vault'?tr('خزنة مدير التوصيل','Delivery manager vault'):b.branch_name||'—')}</small></div><dl><div><dt>${text('الكاش المعلن','Declared cash')}</dt><dd>${esc(money(b.declared_cash_halalas))}</dd></div><div><dt>${text('المستلم بعد الجرد','Actually counted')}</dt><dd>${b.count_id?esc(money(b.received_cash_halalas)):'—'}</dd></div>${b.count_id?`<div><dt>${text('فرق الجرد عن المعلن','Count minus declaration')}</dt><dd class="${b.cash_difference_halalas?'ac-shortage':''}">${esc(money(b.cash_difference_halalas??(b.received_cash_halalas-b.declared_cash_halalas)))}</dd></div>`:''}</dl><div>${b.count_id?`${(b.accounting_custody_difference_halalas||b.accounting_custody_card_difference_halalas)?`<p class="ac-shortage">${text('فرق بين استلام المدير وجرد المحاسبة','Difference between manager receipt and accounting count')}: ${esc(money(b.accounting_custody_difference_halalas??0))} · ${text('فرق موازنة الشبكة','Card slip difference')}: ${esc(money(b.accounting_custody_card_difference_halalas??0))}</p><small>${b.custody_review?.financial_state==='review_approved_outstanding'?text('المراجعة معتمدة؛ المبلغ باق تحت المتابعة','Review approved; amount remains outstanding'):text('بانتظار معالجة مستقلة موثقة','Awaiting documented independent treatment')}</small><button type="button" data-ac-bag-custody="${esc(b.id)}">${text('مراجعة فرق عهدة الكيس','Review bag custody difference')}</button>`:''}<span>${text('تم الجرد','Counted')} · ${esc(b.counted_by_name||'—')}</span>${b.counted_at?`<small>${dateTime(b.counted_at)}</small>`:''}${ctx.openSharedDriverClosure?`<button type="button" data-ac-bag-allocate="${esc(b.anchor_shift_id)}">${text('مراجعة الإسناد والمطابقة','Review attribution and reconciliation')}</button>`:''}`:b.ready_to_count?`<button type="button" data-ac-bag-count="${esc(b.id)}">${text('سحب وجرد الكيس','Collect and count bag')}</button>`:`<span>${text('المسؤول: مدير التوصيل — بانتظار استلامه للكيس','Responsible: delivery manager — awaiting bag receipt')}</span>`}</div></article>`).join('')||`<p>${text('لا توجد أكياس تطابق الفلاتر','No bags match these filters')}</p>`;
        if(rows.length>shownBags){box.querySelector('[data-ac-bag-list]').insertAdjacentHTML('beforeend',`<button type="button" data-ac-more-bags>${text('عرض المزيد من الأكياس','Show more bags')} (${shownBags} / ${rows.length})</button>`);box.querySelector('[data-ac-more-bags]').onclick=()=>{shownBags+=20;view.shownBags=shownBags;render();};}
        box.querySelectorAll('[data-ac-bag-count]').forEach(button=>button.onclick=()=>countWorkspaceBag(bags.find(b=>b.id===button.dataset.acBagCount)));
        box.querySelectorAll('[data-ac-bag-custody]').forEach(button=>button.onclick=()=>{const bag=bags.find(b=>b.id===button.dataset.acBagCustody);return guarded(()=>openTreatments({id:bag.id,custody_bag_id:bag.id,driver_name:bag.driver_name,day:bag.shift_date}));});
        box.querySelectorAll('[data-ac-bag-allocate]').forEach(button=>button.onclick=()=>guarded(()=>ctx.openSharedDriverClosure(button.dataset.acBagAllocate)));
      };
      box.querySelector('[data-ac-bag-search]').oninput=()=>{view.bagSearch=box.querySelector('[data-ac-bag-search]').value;shownBags=view.shownBags=20;render();};box.querySelector('[data-ac-bag-state]').onchange=()=>{view.bagState=box.querySelector('[data-ac-bag-state]').value;shownBags=view.shownBags=20;render();};render();
    }catch(error){box.innerHTML=`<p role="alert">${text('تعذر تحميل الأكياس؛ حدث الإجراءات قبل تسجيل أي استلام.','Could not load bags; refresh the queue before recording receipt.')} ${esc(error.message)}</p>`;}
  }
  function countWorkspaceBag(bag){
    if(!bag||bag.count_id||!bag.ready_to_count)return;
    modal(tr('سحب وجرد كيس السائق','Collect and count driver bag'),`<form class="ac-case-form"><p><strong>${esc(bag.driver_name)}</strong> · ${esc(bag.reference)}</p><p class="notice">${text('اسحب الكيس وعد النقد فعليا ثم سجل المبلغ. لا تسجل المبلغ المعلن كاستلام دون عد. الجرد لا يعتمد التسوية أو مطابقة البنك.','Collect the bag and physically count cash before recording the amount. Do not copy declared cash without counting. Counting does not approve settlement or bank matching.')}</p>${field('cash',tr('الكاش المعدود فعليا (ريال)','Actual counted cash (SAR)'),'number','','min="0" step="0.01" required')}${field('card',tr('موازنة الشبكة داخل الكيس (ريال)','Card settlement inside the bag (SAR)'),'number','','min="0" step="0.01" required')}${field('reference',tr('مرجع الاستلام والجرد','Collection and count reference'),'text','','required maxlength="200"')}<label>${text('ملاحظات الجرد والفروقات','Count notes and differences')}<textarea name="note" maxlength="2000"></textarea></label><label><input type="checkbox" name="confirmed" required> ${text('سحبت الكيس واستلمت وعددت النقد فعليا','I collected the bag and physically received and counted the cash')}</label><p class="form-error" role="alert"></p><button type="submit">${text('توثيق الاستلام والجرد','Record actual collection and count')}</button></form>`,async (fd,form)=>{
      if(!fd.has('confirmed'))throw new Error(tr('أكد الاستلام والعد الفعلي أولا.','Confirm actual collection and count first.'));
      await mutation('/api/cash-bags/'+encodeURIComponent(bag.id)+'/count',{received_cash_halalas:cents(fd.get('cash')),card_halalas:cents(fd.get('card')),reference:fd.get('reference'),note:fd.get('note')||'',confirmed:true});
      if(form&&(host.accountingSession!==options.accountingSession||document.querySelector("#modal-body form")!==form))return;
      closeModal();await load();
      if(form&&ctx.openCountedDriver&&bag.anchor_shift_id&&host.accountingSession===options.accountingSession&&
         document.querySelector('#modal-body form')===form&&!document.querySelector('#modal[open]')){
        const saved=Array.from(host.querySelectorAll('[data-inline-bag]')).find(el=>el.dataset.inlineBag===bag.id);
        const action=saved?.querySelector('[data-manager-bag-custody]')||saved?.querySelector('[data-ac-driver-allocate]');
        if(action){action.click();return;}
        // A count outside a manager card may precede duty end. Do not replace a newer dialog.
        if(!saved)return;
      }
      if(form)resumeClosure(form);
    });
  }

  async function load(){
    if(tab==='settlements'||tab==='matching'){await Promise.all([loadDriverSettlements(),loadCashBagQueue()]);return;}
    host.querySelector('#ac-workspace').innerHTML='';
    data=await api(url());if(frozen&&data.period){filters.start=data.period.start;filters.end=data.period.end;filters.branch_ids=data.branches.map(b=>b.id);const form=host.querySelector('#ac-filters');form.elements.start.value=filters.start;form.elements.end.value=filters.end;for(const o of form.elements.branch_ids.options)o.selected=filters.branch_ids.includes(o.value);}if(!host.querySelector('#ac-results'))return;
    host.querySelector('#ac-description').textContent=tab==='reports'?(frozen?tr('كشف شهر مقفل محفوظ. ','Saved closed-month statement. '):'')+data.definitions:tr('المحاسب يسجل؛ مدير التوصيل يتابع. المبلغ تقديري ولا يعني خصمًا أو إثبات مسؤولية.','The accountant records; the delivery manager follows up. An amount does not establish liability or create a deduction.');
    if(tab==='cases'){renderCases();return;}
    if(data.group==='driver_statement'){renderDriverStatement();return;}
    const columns=data.columns;
    const reportValue=(r,c)=>c.key==='authorized_at'&&r[c.key]&&r[c.key]!=='—'?new Date(r[c.key]).toLocaleString(lang==='en'?'en-GB':'ar-SA',{timeZone:'Asia/Riyadh'}):c.money?(typeof r[c.key]==='string'?r[c.key]:money(r[c.key]||0)):r[c.key]??'—';
    const cell=(r,c)=>`<td class="${['notes','reason','action','treatment'].includes(c.key)?'ac-text ':''}${c.key.includes('shortage')&&r[c.key]>0?'ac-shortage':''}">${esc(reportValue(r,c))}</td>`;
    host.querySelector('#ac-results').innerHTML=`<div class="ac-table" tabindex="0" role="region" aria-label="${text('جدول التقرير؛ يمكن التمرير أفقيًا','Report table; scroll horizontally')}"><table><thead><tr>${columns.map(c=>`<th scope="col">${esc(c.label)}</th>`).join('')}<th>${text('الإجراء','Action')}</th></tr></thead><tbody>${data.rows.map(r=>`<tr>${columns.map(c=>cell(r,c)).join('')}<td>${!frozen&&filters.group==='deficits'&&options.can_review&&!r.review_id?`<button data-ac="review" data-id="${esc(r.id)}">${text('مراجعة واعتماد','Review and approve')}</button>`:''}</td></tr>`).join('')}</tbody><tfoot><tr>${columns.map((c,i)=>i===0?`<th>${text('الإجمالي','Total')}</th>`:cell(data.totals,c)).join('')}<td></td></tr></tfoot></table></div>${!data.rows.length?`<p>${text('لا توجد حركات ضمن الفلاتر المحددة','No activity matches these filters')}</p>`:''}`;
  }
  function driverRecords(entries){
    const amount=v=>Number.isSafeInteger(v)?esc(money(v)):'—';
    return entries.map(e=>{
      const shift=e.shift_no!=null?'D-'+String(e.shift_no).padStart(6,'0'):e.shift_id||e.id;
      const status=e.variance_pending?tr('فرق تحت المراجعة','Variance pending'):
        !e.balance_approved?tr('بانتظار الموازنة','Balance pending'):
        !e.cash_recorded?tr('بانتظار استلام النقد','Receipt pending'):
        e.financially_complete&&e.period_approval_allowed?tr('تسوية السائق مكتملة','Driver settled'):
        e.financial_state==='review_approved_outstanding'?tr('مبلغ تحت المتابعة','Outstanding amount'):
        e.financially_complete===false?tr('تسوية السائق تحتاج مراجعة','Driver settlement needs review'):
        e.daily_approval_id?tr('مراجعة الشفت معتمدة','Shift review approved'):
        Object.hasOwn(e,'daily_approval_id')?tr('بانتظار اعتماد الشفت','Shift approval pending'):tr('راجع حالة اليوم في الكشف','See daily review status');
      return `<article class="panel" data-file-entry="${esc(e.id)}">
        <strong><bdi>${esc(shift)}</bdi> · ${esc(status)}</strong>
        <p>${text('الشبكة المعتمدة','Approved card')} ${amount(e.balance_approved?e.bank_halalas:null)} · ${text('الكاش المطلوب','Cash due')} ${amount(e.cash_due_halalas)} · ${text('المستلم','Received')} ${amount(e.cash_recorded?e.cash_received_halalas:null)}</p>
        ${e.outstanding_receivable_halalas>0?`<p>${text('لنا تحت المتابعة','Receivable')} ${amount(e.outstanding_receivable_halalas)}</p>`:''}
        ${e.outstanding_payable_halalas>0?`<p>${text('علينا تحت المتابعة','Payable')} ${amount(e.outstanding_payable_halalas)}</p>`:''}
        ${e.daily_approval_id?`<small>${text('مرجع الاعتماد','Approval reference')} <bdi>${esc(e.daily_approval_id)}</bdi></small><br>`:''}
        <a target="_blank" rel="noopener" href="${esc(scopedUrl('/api/accounting/driver-settlements/'+encodeURIComponent(e.id)+'/print'))}">${text('تقفيلة الشفت والفواتير المحفوظة','Saved shift closure and invoices')}</a></article>`;
    }).join('');
  }
  function renderDriverStatement(){
    const value=(r,k)=>esc(money(r[k]||0));
    const summaries=data.drivers||[];
    const totalKeys=['completed_orders','system_total','bank','cash_due','cash_received','pending_cash','shortage','pending_shortage','surplus','pending_surplus','outstanding_receivable_halalas','outstanding_payable_halalas'];
    const labels={completed_orders:tr('الطلبات المسلمة','Delivered orders'),system_total:tr('المطلوب حسب النظام','System amount due'),bank:tr('الشبكة المسجلة المعتمدة','Approved recorded card'),cash_due:tr('الكاش المطلوب','Cash due'),pending_cash:tr('كاش بانتظار الاستلام','Cash awaiting receipt'),pending_surplus:tr('فائض تحت المراجعة','Surplus under review'),outstanding_payable_halalas:tr('مبالغ واجبة الرد','Outstanding payables'),shortage:tr('العجز المعتمد','Approved shortage'),pending_shortage:tr('عجز تحت المراجعة','Shortage under review'),surplus:tr('الفائض — مستقل عن العجز','Surplus — separate from shortage'),outstanding_receivable_halalas:tr('مبالغ لنا تحت المتابعة','Outstanding receivables'),cash_received:tr('الكاش المستلم','Cash received')};
    const metrics=r=>`<dl class="ac-statement-metrics">${totalKeys.map(k=>`<div><dt>${esc(labels[k])}</dt><dd class="${k.includes('shortage')?'ac-shortage':''}"><bdi>${k==='completed_orders'?esc(r[k]||0):value(r,k)}</bdi></dd></div>`).join('')}</dl>`;
    const columns=data.columns.filter(c=>!['driver','notes','incident_notes','traffic_notes','adjustments','shift_references','branch_names'].includes(c.key));
    host.querySelector('#ac-results').innerHTML=missingStatements()+`<section class="ac-statement-total panel"><h2>${text('إجمالي السائقين حسب الفلاتر','Selected driver totals')}</h2>${metrics(data.totals||{})}</section>${summaries.map(driver=>{
      const entries=data.rows.filter(r=>r.driver_id===driver.driver_id);
      return `<section class="panel ac-driver-statement" data-statement-driver="${esc(driver.driver_id)}"><h2>${esc(driver.driver)}</h2>${metrics(driver)}<div class="ac-table" tabindex="0"><table><thead><tr>${columns.map(c=>`<th scope="col">${esc(c.label)}</th>`).join('')}<th>${text('التفاصيل','Details')}</th></tr></thead><tbody>${entries.map(r=>`<tr>${columns.map(c=>`<td data-label="${esc(c.label)}">${esc(c.money?(typeof r[c.key]==='number'?money(r[c.key]):r[c.key]??'—'):r[c.key]??'—')}</td>`).join('')}<td data-label="${text('التفاصيل','Details')}">${driverRecords((data.settlements||[]).filter(e=>e.driver_id===r.driver_id&&e.day===r.day))}<details><summary>${text('الشفتات والملاحظات والإجراءات','Shifts, notes and actions')}</summary><p>${esc(r.branch_names||'')}</p><p>${esc(r.manager||'')}</p><p><bdi>${esc(r.shift_references||'')}</bdi></p>${['notes','incident_notes','traffic_notes','adjustments'].map(k=>r[k]?`<p class="ac-text">${esc(r[k])}</p>`:'').join('')}</details></td></tr>`).join('')}</tbody><tfoot><tr>${columns.map((c,i)=>i===0?`<th>${text('إجمالي السائق','Driver total')}</th>`:`<td data-label="${esc(c.label)}">${typeof driver[c.key]==='number'?esc(c.money?money(driver[c.key]):driver[c.key]):'—'}</td>`).join('')}<td></td></tr></tfoot></table></div></section>`;
    }).join('')}${!summaries.length?`<p>${text('لا توجد أيام مطابقة للفلاتر؛ لا يعني ذلك وجود عجز صفري في كشوف غير معتمدة.','No matching days; unapproved statements are not certified as zero shortage.')}</p>`:''}`;
    host.querySelectorAll('[data-cc-focus]').forEach(b=>b.onclick=()=>guarded(async()=>{
      view.openWorkShift=b.dataset.ccFocus;tab='settlements';shell();await loadDriverSettlements();
    }));
  }
  async function printStatement(){
    const preview=window.open('about:blank','_blank');if(!preview)throw new Error(tr('اسمح بفتح نافذة الطباعة.','Allow the print window.'));
    preview.document.title=tr('جار تجهيز كشف السواقين','Preparing driver statement');
    try{const r=await fetch(url('pdf'),{credentials:'same-origin',headers:ctx.brand?{'X-Operations-Brand':ctx.brand}:{}});if(!r.ok)throw new Error(tr('تعذر تجهيز الطباعة؛ أعد المحاولة.','Could not prepare printing; retry.'));const href=URL.createObjectURL(await r.blob());preview.location.replace(href);setTimeout(()=>URL.revokeObjectURL(href),60000);}catch(e){preview.close();throw e;}
  }
  async function download(format){
    const r=await fetch(url(format),{credentials:'same-origin',headers:ctx.brand?{'X-Operations-Brand':ctx.brand}:{}});if(!r.ok){let d={};try{d=await r.json();}catch{}throw new Error(d.detail?.message||tr('تعذر التصدير','Export failed'));}const blob=await r.blob(),href=URL.createObjectURL(blob),a=document.createElement('a');a.href=href;a.download=`accounting-${tab==='cases'?'cases':filters.group}-${filters.start}.${format}`;a.click();setTimeout(()=>URL.revokeObjectURL(href),1000);
  }
  function review(id){if((data?.rows||[]).some(r=>r.id===id&&r.settlement_revision)){tab='settlements';frozen='';shell();return loadManagerCards();}modal(tr('اعتماد مراجعة العجز أو الفائض','Approve variance review'),`<form class="ac-case-form"><p>${text('يسجل اعتماد المحاسبة فقط؛ لا ينشئ خصمًا من الراتب.','Records accounting review only; does not deduct payroll.')}</p><label>${text('نتيجة المراجعة والإجراء المتخذ','Review outcome and action taken')}<textarea name="note" required minlength="3" maxlength="2000"></textarea></label><button type="submit">${text('اعتماد','Approve')}</button></form>`,async fd=>{await mutation(`/api/accounting/reviews/${encodeURIComponent(id)}`,{note:fd.get('note')});closeModal();await load();});}
  function newCase(){modal(tr('ملاحظة أو مخالفة','New incident'),`<form class="ac-case-form">${select('branch_id',tr('الفرع','Branch'),opt(options.branches),'required')}${select('subject_id',tr('السائق أو مدير التوصيل المعني','Driver or delivery manager concerned'),opt(options.people,'id','display_name'),'required')}${select('category',tr('النوع','Type'),enumOptions(options.categories),'required')}${field('occurred_on',tr('تاريخ الواقعة','Incident date'),'date',options.today,'required')}${field('vehicle_plate',tr('لوحة المركبة','Vehicle plate'))}${field('amount',tr('مبلغ تقديري بالريال','Estimated amount in SAR'),'number','0','min="0" step="0.01" required')}${field('order_id',tr('معرف الطلب المرتبط — اختياري','Related order ID — optional'))}<label>${text('تفاصيل الواقعة','Incident details')}<textarea name="note" required minlength="3" maxlength="2000"></textarea></label><p>${text('يمكن إرفاق الصور بعد حفظ الملاحظة. المسؤولية تبقى قيد المراجعة.','Attach evidence after saving. Responsibility remains under review.')}</p><button type="submit">${text('حفظ','Save')}</button></form>`,async fd=>{const body=Object.fromEntries(fd);body.amount_halalas=cents(body.amount);delete body.amount;body.order_id=body.order_id||null;const r=await mutation('/api/accounting/cases',body);closeModal();tab='cases';frozen='';shell();await load();await detail(r.id);});}
  function renderCases(){host.querySelector('#ac-results').innerHTML=`<div class="ac-table" tabindex="0"><table><thead><tr>${[tr('الرقم','Number'),tr('التاريخ','Date'),tr('الفرع','Branch'),tr('الموظف','Employee'),tr('النوع','Type'),tr('المركبة','Vehicle'),tr('المبلغ التقديري','Estimated amount'),tr('الحالة','Status'),tr('المسؤولية','Responsibility'),tr('التفاصيل والإجراء','Details and action')].map(x=>`<th>${esc(x)}</th>`).join('')}</tr></thead><tbody>${data.rows.map(r=>`<tr><td>${esc(r.case_no)}</td><td>${esc(r.occurred_on)}</td><td>${esc(r.branch)}</td><td>${esc(r.subject)}</td><td>${esc(options.categories[r.category]?.[lang==='en'?1:0]||r.category)}</td><td>${esc(r.vehicle_plate||'—')}</td><td>${esc(money(r.amount_halalas))}</td><td>${esc(options.states[r.status]?.[lang==='en'?1:0])}</td><td>${esc(options.responsibilities[r.responsibility]?.[lang==='en'?1:0])}</td><td><button data-ac="detail" data-id="${esc(r.id)}">${text('عرض ومتابعة','View and follow up')}</button></td></tr>`).join('')}</tbody></table></div>${!data.rows.length?`<p>${text('لا توجد ملاحظات في هذه الفترة','No incidents in this period')}</p>`:''}`;}
  async function detail(id){
    const d=await api(`/api/accounting/cases/${encodeURIComponent(id)}`),r=d.case;
    modal(tr('ملاحظة رقم ','Incident #')+r.case_no,`<div class="ac-case-history"><p>${esc(r.description)}</p><p>${esc(r.action)}</p></div>${d.events.map(e=>`<div class="ac-case-history"><strong>${esc(e.actor)} · ${esc(new Date(e.created_at).toLocaleString(lang==='en'?'en-GB':'ar-SA',{timeZone:'Asia/Riyadh'}))}</strong><p>${esc(e.details.note||tr('إضافة مرفق','Attachment added'))}</p></div>`).join('')}<div class="ac-files">${d.files.map(f=>`<a href="${esc(scopedUrl(`/api/accounting/cases/${encodeURIComponent(id)}/files/${encodeURIComponent(f.id)}`))}" target="_blank" rel="noopener"><img alt="${text('مرفق إثبات','Evidence attachment')}" src="${esc(scopedUrl(`/api/accounting/cases/${encodeURIComponent(id)}/files/${encodeURIComponent(f.id)}`))}"></a>`).join('')}</div>${options.can_review||d.can_follow?`<label>${text('إرفاق صورة — حتى 5 MB','Attach image — up to 5 MB')}<input id="ac-upload" type="file" accept="image/jpeg,image/png,image/webp"></label><p id="ac-upload-error" role="alert"></p>`:''}${d.can_follow?`<form class="ac-case-form">${select('status',tr('الحالة','Status'),enumOptions(options.states,r.status))}${select('responsibility',tr('المسؤولية','Responsibility'),enumOptions(options.responsibilities,r.responsibility))}<label>${text('الإجراء وسبب القرار','Action and reason')}<textarea name="note" required minlength="3" maxlength="2000"></textarea></label><button type="submit">${text('حفظ المتابعة','Save follow-up')}</button></form>`:''}`,async fd=>{await mutation(`/api/accounting/cases/${encodeURIComponent(id)}/followup`,{version:r.version,status:fd.get('status'),responsibility:fd.get('responsibility'),note:fd.get('note')});closeModal();await load();});
    const input=document.querySelector('#ac-upload');if(input)input.onchange=async()=>{if(!input.files[0])return;input.disabled=true;try{const file=input.files[0];if(file.size>5*1024*1024)throw new Error(tr('الحد الأقصى 5 MB','Maximum 5 MB'));const fd=new FormData();fd.set('file',file);const response=await fetch(`/api/accounting/cases/${encodeURIComponent(id)}/files`,{method:'POST',credentials:'same-origin',headers:{'X-CSRF-Token':ctx.csrf,'Idempotency-Key':crypto.randomUUID(),...(ctx.brand?{'X-Operations-Brand':ctx.brand}:{})},body:fd});if(!response.ok){const e=await response.json();throw new Error(e.detail?.message||tr('تعذر رفع المرفق','Upload failed'));}closeModal();await detail(id);}catch(e){document.querySelector('#ac-upload-error').textContent=e.message;input.disabled=false;}};
  }
  function policy(){modal(tr('صلاحية متابعة الملاحظات','Incident follow-up access'),`<form class="ac-case-form"><label><input type="checkbox" name="enabled" ${options.manager_followup?'checked':''}>${text('مدير التوصيل مسؤول المتابعة حاليًا','Delivery manager follows up incidents')}</label><p>${text('يمكن منح موظف إداري صلاحية متابعة ملاحظات المحاسبة والمركبات من إدارة الموظفين.','You can delegate incident follow-up to an administrator through staff permissions.')}</p><label>${text('سبب التعديل','Reason')}<textarea name="reason" minlength="3" maxlength="1000" required></textarea></label>${field('password',tr('كلمة مرور المالك لتأكيد التعديل','Owner password to confirm'),'password','','required autocomplete="current-password"')}<button type="submit">${text('حفظ','Save')}</button></form>`,async fd=>{await mutation('/api/identity/step-up',{password:fd.get('password')});await mutation('/api/accounting/followup-policy',{enabled:fd.get('enabled')==='on',reason:fd.get('reason')});options.manager_followup=fd.get('enabled')==='on';closeModal();});}
  function closeMonth(month=filters.start.slice(0,7),scope=effectiveBranches()){modal(tr('إقفال كشف الشهر','Close monthly statement'),`<form class="ac-case-form">${field('month',tr('الشهر','Month'),'month',month,'required')}<p>${text('الفروع','Branches')}: ${esc(options.branches.filter(b=>!scope.length||scope.includes(b.id)).map(b=>b.name).join('، '))}</p><p>${text('يحفظ نسخة ثابتة لجميع التقارير للفروع المحددة. يلزم إقفال الشفتات ومراجعة العجز والزيادة أولًا.','Saves a fixed copy of all reports for selected branches. Shifts and variance reviews must be complete first.')}</p><label>${text('ملاحظة الاعتماد','Approval note')}<textarea name="note" required minlength="3" maxlength="2000"></textarea></label><button type="submit">${text('اعتماد إقفال الشهر','Confirm month closure')}</button></form>`,async fd=>{const r=await mutation('/api/accounting/months',{month:fd.get('month'),note:fd.get('note'),branch_ids:scope.join(',')});closeModal();frozen=r.id;await load();});}
  async function showMonths(){const d=await api('/api/accounting/months');host.querySelector('#ac-results').innerHTML=`<h2>${text('الأشهر المقفلة','Closed months')}</h2>${d.rows.map(r=>`<article class="panel"><strong>${esc(r.month.slice(0,7))}</strong><p>${esc(r.reason)}</p><p>${esc(r.branch_ids.map(id=>options.branches.find(b=>b.id===id)?.name||'—').join('، '))}</p><button data-ac="frozen" data-id="${esc(r.id)}">${text('فتح الكشف المحفوظ','Open saved statement')}</button></article>`).join('')||text('لا توجد أشهر مقفلة','No closed months')}`;}
  view.openWorkItem=async(kind,id,branchIds,bag)=>{
    if(kind==='bag-review' && options.can_review)return openTreatments({id,custody_bag_id:id,driver_name:bag.driver_name,day:bag.shift_date});
    if(kind==='month' && options.can_review)return closeMonth(id,branchIds);
    if(kind==='incident')return detail(id);
    if(kind==='bank' && options.bank_matching_enabled && options.can_review)
      return window.KPSBankMatching.open({...ctx,start:id||options.today,end:id||options.today});
  };
  shell();await guarded(load);
}};

