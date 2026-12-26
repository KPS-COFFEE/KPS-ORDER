'use strict';
(() => {
 const $=s=>document.querySelector(s), form=$('#hours-filters');
 let initialDate=true,requestController=null,destroyed=false;
 let accessController=null,accessPromise=null,accessGeneration=0,accessUserId=null,accessFingerprint=null;
 let lang=localStorage.getItem('kps-hours-language')==='en'?'en':'ar',report=null,requestVersion=0;
 const labels={title:['ساعات السائقين','Driver working hours'],back:['التشغيل','Operations'],period:['الفترة','Period'],day:['يوم التشغيل','Operational day'],week:['أسبوع','Week'],month:['شهر','Month'],date:['تاريخ يوم التشغيل','Operational date'],driver:['السائق','Driver'],branch:['الفرع','Branch'],all:['الجميع','All'],show:['عرض التقرير','Show report'],excel:['تصدير Excel','Export Excel'],pdf:['تصدير PDF','Export PDF'],shift:['إجمالي ساعات الشفتات','Total shift hours'],actual:['إجمالي ساعات العمل الفعلي','Actual working hours'],delivery:['إجمالي ساعات التوصيل','Delivery trip hours'],waiting:['إجمالي ساعات الجاهزية والانتظار','Ready and waiting hours'],break:['ساعات الاستراحات','Break hours'],trips:['الرحلات','Trips'],orders:['الطلبات','Orders'],details:['تفاصيل الرحلات من الفرع إلى الفرع','Branch-to-branch trip details'],pending:['بانتظار تأكيد العودة','Awaiting return confirmation'],empty:['لا توجد سجلات ضمن الفترة والنطاق المختارين.','No records within the selected period and scope.'],loading:['جاري تحميل التقرير…','Loading report…'],error:['تعذر تحميل التقرير. تحقق من الجلسة والصلاحيات وأعد المحاولة.','Unable to load report. Check your session and permissions, then retry.'],policy:['الانتظار أثناء الجاهزية عمل فعلي. الرحلات بانتظار تأكيد العودة لا تدخل في إجمالي التوصيل المعتمد. هذه الساعات لا تغير الرواتب أو المستحقات.','Ready waiting counts as actual work. Trips awaiting return confirmation are excluded from approved delivery totals. Hours do not change payroll or entitlements.'],other:['أعمال فعلية أخرى مثبتة','Other evidenced work'],open:['مفتوح','Open'],closed:['مغلق','Closed'],hour:['ساعة','h'],unclassified:['وقت عمل غير مصنف — لا توجد أدلة رحلات تاريخية كافية','Unclassified work — insufficient historic trip evidence'],unavailable:['غير متاح','Unavailable']};
 Object.assign(labels,{
 submitted:['بانتظار اعتماد التقفيلة','Awaiting closure approval'], closing:['قيد التقفيلة','Closing'],
 shift:['مدة الشفت','Shift duration'], actual:['وقت العمل المتاح بعد الاستراحات','Available work after breaks'],
 order_work:['الوقت الفعلي لتوصيل الطلبات المكتملة','Time delivering completed orders'],
 remaining:['باقي وقت الشفت','Remaining shift time'], active_delivery:['طلبات جارٍ توصيلها','Orders currently being delivered'],
 utilization:['نسبة وقت التوصيل من الشفت','Completed delivery time / shift'],
 policy:['وقت التوصيل المكتمل من استلام السائق للطلب إلى تسليمه للعميل؛ الطلبات المتزامنة تُحسب مرة واحدة. الجاري توصيله منفصل. باقي الشفت لا يعني استراحة أو تقصيرًا؛ قد يشمل الجاهزية والاستراحات وأوقاتًا غير موثقة. لا أثر على الرواتب.','Completed delivery time runs from driver pickup to customer delivery. Overlapping orders count once. Active deliveries are separate. Remaining shift time may include readiness, breaks or unrecorded activity; it is not a measure of poor performance. No payroll changes.'],
 evidence:['تفاصيل احتساب الساعات والرحلات','Hours and trip evidence details'],
 incomplete:['طلبات مكتملة ينقصها توقيت موثوق؛ لم يُخمن وقتها','Completed orders with missing timing; no duration invented'],
 hour:['ساعة','h'],minute:['دقيقة','min'],
 delivery:['رحلات مكتملة من الفرع إلى الفرع','Completed branch-to-branch trips']
 });
 Object.assign(labels,{
 recorded_duty:['مدة الدوام المحددة غير متوفرة؛ المقارنة تستخدم مدة الشفت المسجلة','Configured duty duration is unavailable; comparison uses recorded shift duration'],
 actual:['ساعات التوصيل الفعلية المكتملة','Completed delivery work hours'], duty:['مدة الدوام','Duty hours'], remaining:['باقي الدوام — يشمل الاستراحات','Other duty time — includes breaks'], utilization:['نسبة التوصيل المكتمل من الدوام','Completed delivery work / duty'],
 active_work:['عمل جارٍ من قبول الطلب حتى العودة','Active work from acceptance until return'], recorded:['موثق بالقبول والعودة','Acceptance and return recorded'], in_progress:['رحلة جارية — وقتها منفصل حتى العودة','Work in progress — separate until return'], needs_review:['سجل ناقص — يحتاج مراجعة، وليس غيابًا','Incomplete evidence — needs review, not absence'],
 missing_acceptance_timing:['بعض أوقات قبول الطلبات مفقودة؛ لم يُخمن وقت البداية','Some acceptance timestamps are missing; no start invented'],
 invalid_return_timing:['توقيت العودة أو فرعها غير موثق بشكل صحيح','Return timing or branch is invalid'], missing_return_evidence:['طلبات سابقة دون رحلة عودة موثقة؛ الإجمالي غير مكتمل','Earlier orders lack recorded return trips; total is incomplete'],
 incomplete_physical_scope:['لا تتوفر أدلة الرحلة كاملة ضمن النطاق المسموح؛ يحتاج السجل مراجعة','Complete physical trip evidence is unavailable within the allowed scope; review required'],
 work_outside_configured_duty:['يمتد عمل الرحلة خارج مدة الدوام المحددة؛ راجع التوقيت دون اعتباره غيابًا','Trip work extends outside configured duty; review timing without treating it as absence'],
 work_outside_shift_evidence:['توقيت الرحلة يتجاوز الشفت المسجل؛ راجع السجل دون خصم وقت الرحلة','Trip timing extends outside recorded shift; review without removing trip work'],
 accepted:['قبول أول طلب','First task acceptance'], work_end:['العودة الفعلية للفرع المحدد','Confirmed return to selected branch'], work_details:['فترات العمل من القبول إلى العودة','Acceptance-to-return work intervals'],
 policy:['يُجمع وقت العمل من قبول أول طلب حتى تأكيد العودة للفرع المحدد، ويشمل انتظار التجهيز والاستلام والتسليم والعودة. تداخل الطلبات والرحلات يُحسب مرة واحدة. الرحلة الجارية منفصلة، ونقص التوقيت يظهر للمراجعة دون تخمين أو اعتباره غيابًا. مدة الدوام المحددة تُستخدم للمقارنة عند توفرها؛ وإلا مدة الشفت المسجلة. الباقي ليس استراحة أو تقصيرًا تلقائيًا. لا أثر تلقائي على الرواتب. تقارير البراندات لا تُجمع كساعات حضور.','Work sums from first acceptance to confirmed branch return, including preparation, pickup, delivery and return. Overlapping orders and trips count once. Active work is separate. Missing timing needs review, never an invented absence. Comparison uses configured duty duration when available, otherwise recorded shift duration. Remaining time is not automatically a break or poor performance. No automatic payroll impact. Brand reports are not additive attendance.'],
 completed_evidence:['سجل الطلبات المكتملة','Completed order history'],
 pickup:['استلام الطلب','Pickup'],delivered:['تسليم العميل','Customer delivery'],
 actual_return:['عودة مؤكدة','Confirmed return'],destination_intent:['الوجهة المعلنة — ليست إثبات وصول','Declared destination — not arrival evidence'],
 no_promise:['الالتزام بموعد التسليم غير قابل للتقييم: لا يوجد موعد وعد مسجل. انقطاع GPS لا يخفض التقييم.','Punctuality is unavailable: no recorded promised delivery time. GPS gaps do not reduce performance.'],
 timed_orders:['طلبات بتوقيت موثق','Orders with recorded timing']
 });
 const t=k=>(labels[k]||[k,k])[lang==='ar'?0:1], esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const hours=s=>{if(s==null||!Number.isFinite(Number(s)))return t('unavailable');const minutes=Math.floor(Math.max(0,Number(s||0))/60),h=Math.floor(minutes/60),m=minutes%60;return count(h)+' '+t('hour')+(m?' '+count(m)+' '+t('minute'):'');};
 const percent=n=>n==null||!Number.isFinite(Number(n))?t('unavailable'):new Intl.NumberFormat(lang==='ar'?'ar-SA':'en-GB',{maximumFractionDigits:1}).format(Number(n||0))+'%';
 const count=n=>new Intl.NumberFormat(lang==='ar'?'ar-SA':'en-GB').format(n||0);
 const date=v=>v?new Intl.DateTimeFormat(lang==='ar'?'ar-SA-u-ca-gregory':'en-GB',{timeZone:'Asia/Riyadh',dateStyle:'short',timeStyle:'short'}).format(new Date(v)):'—';
 function localDate(d){return [d.getUTCFullYear(),String(d.getUTCMonth()+1).padStart(2,'0'),String(d.getUTCDate()).padStart(2,'0')].join('-');}
 function range(){let start=new Date(form.elements.date.value+'T00:00:00Z'),end=new Date(start);if(form.elements.period.value==='week')end.setUTCDate(end.getUTCDate()+6);if(form.elements.period.value==='month'){start.setUTCDate(1);end=new Date(Date.UTC(start.getUTCFullYear(),start.getUTCMonth()+1,0));}return {start:localDate(start),end:localDate(end)};}
 function query(){return new URLSearchParams({...range(),...(form.elements.driver_id.value?{driver_id:form.elements.driver_id.value}:{}),...(form.elements.branch_id.value?{branch_id:form.elements.branch_id.value}:{})});}
 function translate(){document.documentElement.lang=lang;document.documentElement.dir=lang==='ar'?'rtl':'ltr';document.querySelectorAll('[data-i18n]').forEach(e=>e.textContent=t(e.dataset.i18n));$('#hours-language').textContent=lang==='ar'?'English':'العربية';if(report)render();}
 function metric(label,value){return `<span>${esc(t(label))}<strong>${esc(value)}</strong></span>`;}
 function completedHistory(d,branchName){const p=d.performance;if(!p)return '';return `<details class="hours-completed"><summary>${esc(t('completed_evidence'))} (${esc(count(p.completed_order_count))})</summary><p>${esc(t('timed_orders'))}: ${esc(count(p.timed_order_count))}</p><p class="notice">${esc(t('no_promise'))}</p>${(d.completed_orders||[]).map(o=>`<div class="hours-trip"><strong>${esc(o.order_id)}</strong><p>${esc(t('pickup'))}: ${esc(date(o.picked_up_at))} · ${esc(t('delivered'))}: ${esc(date(o.delivered_at))}</p><p>${esc(t('order_work'))}: ${o.delivery_seconds==null?esc(t('unavailable')):esc(hours(o.delivery_seconds))}</p><p>${esc(t('actual_return'))}: ${o.returned_at?esc(branchName(o.return_branch_id))+' · '+esc(date(o.returned_at)):esc(t('unavailable'))}</p>${o.next_destination?`<p>${esc(t('destination_intent'))}: ${esc(o.next_destination.kind==='external_enbishan'?'Enbishan':branchName(o.next_destination.branch_id))} · ${esc(date(o.next_destination.declared_at))}</p>`:''}</div>`).join('')||`<p>${esc(t('empty'))}</p>`}</details>`;}
 function workValue(seconds,review){return review&&!(Number(seconds)>0)?t('unavailable'):hours(seconds);}
 function render(){const m=report.totals||{};$('#hours-kpis').innerHTML=[['actual','actual_seconds'],['duty','duty_seconds'],['remaining','non_delivery_seconds'],['utilization','work_utilization_percent']].map(([l,k])=>`<article class="panel"><h2>${esc(t(l))}</h2><strong>${esc(l==='utilization'?percent(m[k]):l==='actual'?workValue(m[k],m.drivers_needing_review):hours(m[k]))}</strong></article>`).join('');$('#hours-other').textContent=[Number(m.active_work_seconds||0)?t('active_work')+': '+hours(m.active_work_seconds):'',Number(m.drivers_needing_review||0)?t('needs_review')+': '+count(m.drivers_needing_review):'',Number(m.active_delivery_seconds||0)?t('active_delivery')+': '+hours(m.active_delivery_seconds):'',Number(m.missing_order_timing_count||0)?count(m.missing_order_timing_count)+' — '+t('incomplete'):'',].filter(Boolean).join(' · ');
 $('#hours-day-note').textContent=(lang==='ar'?'بداية يوم التشغيل: ':'Operational day starts: ')+(report.operational_day_start||t('unavailable'))+' · Asia/Riyadh · '+report.start+' → '+report.end+(report.calculated_at?' · '+date(report.calculated_at):'');
 const branchName=id=>[...(report.work_branches||[]),...(report.branches||[])].find(b=>String(b.id)===String(id))?.name||id||'—';
 $('#hours-drivers').innerHTML=(report.drivers||[]).map(d=>`<article class="panel hours-driver"><header class="hours-driver-head"><h2>${esc(d.name||d.driver_name)}</h2><span class="pill">${esc(t(d.shift_status)||d.shift_status||'—')}</span><span>${esc(t('orders'))}: <b>${esc(count(d.order_count))}</b></span></header><div class="hours-metrics hours-primary">${metric('actual',workValue(d.actual_seconds,d.work_review_required))}${metric('duty',hours(d.duty_seconds))}${metric('remaining',hours(d.non_delivery_seconds))}${metric('utilization',percent(d.work_utilization_percent))}</div>${d.duty_basis==='recorded_shift'?`<p class="notice">${esc(t('recorded_duty'))}</p>`:''}<p class="notice ${d.work_review_required?'warn':''}">${esc(t(d.work_clock_status||'needs_review'))}</p>${(d.work_review_reasons||[]).map(r=>`<p class="notice warn">${esc(t(r))}</p>`).join('')}${d.active_work_seconds?`<p class="notice">${esc(t('active_work'))}: <strong>${esc(hours(d.active_work_seconds))}</strong></p>`:''}<details><summary>${esc(t('work_details'))}</summary>${(d.work_trip_evidence||[]).map(w=>`<div class="hours-trip"><p>${esc(t('accepted'))}: ${esc(date(w.accepted_at))}</p><p>${esc(t('work_end'))}: ${w.returned_at?esc(branchName(w.return_branch_id))+' · '+esc(date(w.returned_at)):esc(t('pending'))}</p><p>${esc(t(w.status==='returned'?'recorded':w.status))}: ${w.duration_seconds==null?'—':esc(hours(w.duration_seconds))}</p></div>`).join('')}</details>${d.active_delivery_seconds?`<p class="notice">${esc(t('active_delivery'))}: <strong>${esc(hours(d.active_delivery_seconds))}</strong></p>`:''}${d.missing_order_timing_count?`<p class="notice warn">${esc(count(d.missing_order_timing_count))} — ${esc(t('incomplete'))}</p>`:''}<details><summary>${esc(t('evidence'))}</summary><div class="hours-metrics">${metric('shift',hours(d.shift_seconds))}${metric('delivery',hours(d.delivery_seconds))}${metric('waiting',hours(d.waiting_seconds))}${metric('break',hours(d.break_seconds))}${metric('trips',count(d.trip_count))}${d.unclassified_seconds?metric('unclassified',hours(d.unclassified_seconds)):''}</div><h3>${esc(t('details'))}</h3>${(d.trips||[]).map(r=>`<div class="hours-trip"><strong>${esc(branchName(r.departure_branch_id))} → ${esc(branchName(r.return_branch_id))}</strong><p>${esc(date(r.departed_at))} → ${esc(date(r.returned_at))}</p><p>${esc(t('orders'))}: ${esc(count(r.order_count))} · ${r.returned_at?esc(hours(r.period_seconds??r.duration_seconds)):`<span class="hours-pending">${esc(t('pending'))}</span>`}</p></div>`).join('')||`<p>${esc(t('empty'))}</p>`}</details>${completedHistory(d,branchName)}</article>`).join('')||`<p>${esc(t('empty'))}</p>`;
 }
 function options(select,rows){const current=select.value;select.innerHTML=`<option value="">${esc(t('all'))}</option>`+rows.map(r=>`<option value="${esc(r.id)}">${esc(r.name||r.driver_name||r.id)}</option>`).join('');select.value=current;}
 function currentPeriod(){if(!report?.operational_date)return true;const selected=range();return selected.start<=report.operational_date&&report.operational_date<=selected.end;}
 function maskWork(){document.documentElement.setAttribute('data-hours-access-pending','');}
 function clearReport(){
  report=null;
  for(const id of ['hours-kpis','hours-drivers'])$('#'+id).replaceChildren();
  for(const id of ['hours-other','hours-day-note'])$('#'+id).textContent='';
  for(const kind of ['xlsx','pdf']){const a=$('#hours-'+kind);a.hidden=true;a.removeAttribute('href');}
 }
 let accessExpiry;
 function revokeAccess(){
  if(destroyed)return;
  destroyed=true;requestVersion++;accessGeneration++;
  requestController?.abort();accessController?.abort();requestController=accessController=null;
  clearInterval(timer);clearInterval(accessTimer);clearTimeout(accessExpiry);
  clearReport();accessUserId=accessFingerprint=null;
  document.body.replaceChildren();
  location.replace('/ops');
 }
 async function checkAccess(){
  if(destroyed||document.visibilityState!=='visible'||!navigator.onLine)return false;
  if(accessPromise)return accessPromise;
  const started=Date.now(),generation=++accessGeneration,controller=new AbortController();accessController=controller;
  const timeout=setTimeout(()=>controller.abort(),5000);
  accessPromise=(async()=>{
   try{
    const response=await fetch('/api/session',{signal:controller.signal,credentials:'same-origin',cache:'no-store',headers:{'X-KPS-Context':'work'}});
    if(destroyed||generation!==accessGeneration||controller.signal.aborted)return false;
    if([401,403].includes(response.status)){revokeAccess();return false;}
    if(!response.ok)throw new Error('HTTP '+response.status);
    const session=await response.json();
    if(destroyed||generation!==accessGeneration||controller.signal.aborted)return false;
    const user=session.user;
    if(!user||user.active===false||!session.csrf_token||session.reauthentication_required||user.role==='customer'||
       (user.role!=='owner'&&!user.effective_permissions?.includes('driver_hours_reports'))||
       (accessUserId&&accessUserId!==user.id)){revokeAccess();return false;}
    const nextFingerprint=JSON.stringify([user.id,user.role,user.brand_id,user.branch_ids,user.effective_permissions,user.central_operations]);
    if(accessFingerprint&&accessFingerprint!==nextFingerprint){
     requestVersion++;requestController?.abort();requestController=null;clearReport();
     options(form.elements.driver_id,[]);options(form.elements.branch_id,[]);
     void load(true);
    }
    const remaining=8000-(Date.now()-started);
    if(remaining<=0){maskWork();return false;}
    clearTimeout(accessExpiry);accessExpiry=setTimeout(maskWork,remaining);
    accessUserId=user.id;accessFingerprint=nextFingerprint;
    document.documentElement.removeAttribute('data-hours-access-pending');
    return true;
   }catch(error){
    if(!destroyed&&generation===accessGeneration)maskWork();
    return false;
   }finally{
    clearTimeout(timeout);
    if(accessController===controller){accessController=null;accessPromise=null;}
   }
  })();
  return accessPromise;
 }
 function pauseAccessChecks(){
  maskWork();clearTimeout(accessExpiry);accessGeneration++;accessController?.abort();accessController=null;accessPromise=null;
  requestVersion++;requestController?.abort();requestController=null;
 }
 async function resumeAccessChecks(){
  if(destroyed)return;
  maskWork();
  if(document.visibilityState!=='visible'||!navigator.onLine){pauseAccessChecks();return;}
  if(await checkAccess())void load(true);
 }
 async function load(automatic=false){
  if(destroyed||(automatic&&(requestController||document.visibilityState!=='visible'||!navigator.onLine||!currentPeriod())))return;
  const version=++requestVersion;requestController?.abort();const controller=new AbortController();requestController=controller;
  $('#hours-status').textContent=t('loading');$('#hours-xlsx').hidden=$('#hours-pdf').hidden=true;
  try{const q=query(),response=await fetch('/api/driver-work-hours/report?'+q,{signal:controller.signal,credentials:'same-origin',cache:'no-store',headers:{'X-KPS-Context':'work'}});
   if([401,403].includes(response.status)){revokeAccess();return;}
   if(!response.ok)throw new Error('HTTP '+response.status);const next=await response.json();if(destroyed||version!==requestVersion)return;
   if(initialDate&&next.operational_date&&next.operational_date!==form.elements.date.value){initialDate=false;form.elements.date.value=next.operational_date;requestController=null;return load();}
   initialDate=false;report=next;options(form.elements.driver_id,report.options?.drivers||(report.drivers||[]).map(d=>({id:d.driver_id,name:d.name||d.driver_name})));options(form.elements.branch_id,report.branches||[]);render();$('#hours-status').textContent='';
   for(const kind of ['xlsx','pdf']){const a=$('#hours-'+kind);a.href='/api/driver-work-hours/export.'+kind+'?'+q+'&lang='+lang;a.hidden=false;}
  }catch(e){if(destroyed||version!==requestVersion||e.name==='AbortError')return;clearReport();$('#hours-status').textContent=t('error');}
  finally{if(requestController===controller)requestController=null;}
 }
 form.elements.date.value=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Riyadh',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
 form.addEventListener('submit',e=>{e.preventDefault();initialDate=false;load();});form.addEventListener('change',()=>{initialDate=false;load();});$('#hours-language').addEventListener('click',()=>{lang=lang==='ar'?'en':'ar';localStorage.setItem('kps-hours-language',lang);translate();load();});translate();maskWork();
 const timer=setInterval(()=>load(true),60000);
 const accessTimer=setInterval(()=>{void checkAccess();},5000);
 void checkAccess().then(allowed=>{if(allowed)void load(true);});
 document.addEventListener('visibilitychange',resumeAccessChecks);window.addEventListener('online',resumeAccessChecks);window.addEventListener('offline',pauseAccessChecks);
 window.addEventListener('pagehide',()=>{destroyed=true;pauseAccessChecks();clearInterval(timer);clearInterval(accessTimer);document.removeEventListener('visibilitychange',resumeAccessChecks);window.removeEventListener('online',resumeAccessChecks);window.removeEventListener('offline',pauseAccessChecks);});
 window.addEventListener('pageshow',e=>{if(e.persisted)location.reload();});
})();

