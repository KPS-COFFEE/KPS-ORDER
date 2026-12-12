'use strict';
(()=>{
const $=q=>document.querySelector(q),all=q=>Array.from(document.querySelectorAll(q));
const safe=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const opts=(list,empty)=> (empty===undefined?'':'<option value="">'+safe(empty)+'</option>')+Object.entries(list).map(([v,t])=>'<option value="'+safe(v)+'">'+safe(t)+'</option>').join('');
const names={requested:'بانتظار الموافقة',approved:'معتمد',issued:'جاهز للاستلام',active:'على الطريق',completed:'مكتمل',cancelled:'ملغى',idle:'بلا أمر'};
const actions={amend:"تعديل واعتماد",replace:"استلام المفتاح وتسليم بديل",approve:'موافقة',issue:'تجهيز المفتاح',start:'استلام وبدء',finish:'إنهاء المهمة',arrive:'وصلت الفرع',depart:'غادرت الفرع',miss:'تعذر التوريد',request_return:'طلب تسليم المفتاح',return:'تأكيد استلام الإدارة',cancel:'إلغاء الأمر'};
const lines=['local','riyadh','east','selected'];
const C=$('#create').elements,F=$('#filters').elements,R=$('#routeForm').elements;
let data,csrf,lead,director,selection,reportSeq=0,workTab,report,picks=[],routePicks=[];
const dateAt=(t)=>new Date(t+10800000).toISOString();
const picture=c=>Number.isInteger(c.art)?'<img alt="" src="/assets/fleet-models/'+c.art+'.jpg">':'';
const plate=p=>window.KPSSaudiPlate.render(p,'ar',true);
const error=e=>{$('#msg').textContent=e.message;};
const buttons=(action,id)=>'<button type="button" data-act="'+action+'" data-id="'+id+'">'+actions[action]+'</button>';
async function api(path,{method='GET',body,format,key}={}){
 const headers={'X-KPS-Context':'work'};
 if(body){headers['Content-Type']='application/json';headers['X-CSRF-Token']=csrf;headers['Idempotency-Key']=key||crypto.randomUUID();}
 const res=await fetch(path,{method,headers,body:body?JSON.stringify(body):undefined,cache:'no-store'});
 if(!res.ok){let j={};try{j=await res.json();}catch{}throw Error(j.detail?.message||j.error?.message||'تعذر إتمام الإجراء. حدّث الصفحة وتحقق من تسجيل الدخول.');}
 return format?res.blob():res.json();
}
function formGuard(form,cb,id){
 form.onsubmit=async e=>{e.preventDefault();const b=form.querySelector('button:last-of-type[type=submit]')||form.lastElementChild;b.disabled=true;
 try{if(id)$(id).textContent='';await cb();}catch(e){if(id)$(id).textContent=e.message;else error(e);}finally{b.disabled=false;}};
}
function stopHistory(m){
 const next=m.stops.find(s=>s.state==='pending');
 const clock=value=>new Date(value).toLocaleTimeString('ar-SA',{timeZone:'Asia/Riyadh',hour:'2-digit',minute:'2-digit'});
 return m.stops.map(s=>{
   const parts=[s.name];
   if(s.arrived_at){
     parts.push('وصول '+clock(s.arrived_at));
     if(s.departed_at)parts.push('مغادرة '+clock(s.departed_at));
     else parts.push('عند الفرع');
     const end=s.departed_at?Date.parse(s.departed_at):Date.now();
     parts.push(Math.max(0,Math.floor((end-Date.parse(s.arrived_at))/60000))+' د');
   }else if(s.time)parts.push('وقت التسجيل '+clock(s.time));
   if(s.state==='done')parts.push('تمت الزيارة');
   if(s.state==='missed')parts.push('تعذر التوريد');
   if(s===next&&!s.arrived_at&&m.status==='active')parts.push('الفرع التالي');
   if(s.note)parts.push(s.note);
   return '<p>'+safe(parts.join(' · '))+'</p>';
 }).join('');
}
async function reload(){
 data=await api('/api/fleet-missions/workspace');lead=['owner','director','fleet_manager'].includes(data.role);director=['owner','director'].includes(data.role);
 const branches=$('#supervisorBranches');
 branches.hidden=!['supervisor_a','supervisor_b'].includes(data.role);
 if(!branches.hidden)branches.textContent='الفروع تحت إشرافك · '+data.branches.map(b=>b.branch_no+' '+b.name).join('، ');
 $('[data-tab=reports]').hidden=!lead;$('[data-tab=routes]').hidden=!director;
 $('#carCards').innerHTML=data.cars.map(c=>'<article>'+picture(c)+'<h3>'+safe(c.model||'سيارة')+'</h3>'+plate(c.plate)+'<p>'+safe(c.holder?'المفتاح مع '+c.holder:'المفتاح لدى الإدارة')+'</p>'+
   '<p>آخر قراءة للمهمات · '+safe(c.reference_km==null?'غير مسجلة':c.reference_km+' كم')+'</p>'+
   (data.can_correct_meter?(data.missions.some(m=>m.vehicle_id===c.vehicle_id&&m.status==='active')?'<small>مهمة جارية</small>':'<button type="button" data-meter="'+safe(c.vehicle_id)+'">تصحيح العداد</button>'):'')+
   '</article>').join('')||'لا توجد سيارات متاحة.';
 $('#orderCards').innerHTML=data.missions.map(m=>{
 const mine=m.employee_id===data.self,own=m.key_holder===m.employee_id,acts=[];
 if(lead&&!m.parent_id&&m.status==='approved')acts.push('amend');
 if(lead&&!m.parent_id&&m.status==='active')acts.push('replace');
 if(lead&&m.status==='requested')acts.push('approve');
 if(lead&&m.status==='approved'&&!own&&!m.parent_id)acts.push('issue');
 if(mine&&(m.status==='issued'||m.status==='approved'&&own&&(m.category==='permanent'||m.parent_id)))acts.push('start');
 if(mine&&m.status==='active'){const next=m.stops.find(s=>s.state==='pending');if(next)acts.push(next.arrived_at?'depart':'arrive','miss');else acts.push('finish');}
 if(m.status==='completed'&&own&&!m.parent_id&&!m.returned_at&&m.category!=='permanent'){
 if(mine&&!m.return_requested_at)acts.push('request_return');if(lead&&m.return_requested_at)acts.push('return');}
 if(['approved','requested'].includes(m.status)||lead&&m.status==='issued')acts.push('cancel');
 const minutes=m.started_at?Math.max(0,Math.floor(((m.ended_at?Date.parse(m.ended_at):Date.now())-Date.parse(m.started_at))/60000)):null;
 return '<article><small>أمر '+safe(m.id)+' · '+safe(m.status==='active'&&m.stops.some(s=>s.arrived_at&&s.state==='pending')?'عند الفرع':names[m.status])+'</small><h3>'+safe(data.kinds[m.kind])+'</h3><p>'+safe(m.display_name)+' · '+safe(m.destination)+'</p>'+plate(m.plate)+'<p>'+safe(new Date(m.scheduled_at).toLocaleString('ar-SA',{timeZone:'Asia/Riyadh',dateStyle:'short',timeStyle:'short'}))+'</p><small>المخطط '+m.planned_minutes+' د'+(minutes===null?'':' · الفعلي '+minutes+' د')+'</small>'+stopHistory(m)+'<div class="actions">'+acts.map(a=>buttons(a,m.id)).join('')+'</div></article>';
 }).join('')||'لا توجد أوامر حركة.';
}
function tab(name){
 workTab=name;all('main section').forEach(s=>s.hidden=s.id!==name);
 all('[data-tab]').forEach(b=>b.setAttribute('aria-current',String(b.dataset.tab===name)));
 if(name==='reports')loadReport().catch(error);
 if(name==='routes'){R.kind.innerHTML=opts(Object.fromEntries(lines.map(k=>[k,data.kinds[k]])));initRoute();}
}
function stopEditor(el,arr){
 const branch=Object.fromEntries(data.branches.map(b=>[b.id,b.name]));
 const draw=()=>{
 el.innerHTML='<label>أضف الفروع بترتيب المرور<select>'+opts(Object.fromEntries(Object.entries(branch).filter(([v])=>!arr.includes(v))),'اختر فرعًا')+'</select></label><ol>'+arr.map((v,i)=>'<li>'+safe(branch[v])+' <button type="button" data-remove="'+i+'">حذف</button></li>').join('')+'</ol>';
 el.querySelector('select').onchange=e=>{if(e.target.value)arr.push(e.target.value);draw();};
 el.querySelectorAll('[data-remove]').forEach(b=>b.onclick=()=>{arr.splice(+b.dataset.remove,1);draw();});};draw();
}
function initRoute(){routePicks=(data.routes.find(r=>r.kind===R.kind.value)?.stops||[]).map(s=>s.id);stopEditor($('#routeStops'),routePicks);}
function kinds(){
 const possible=new Set(data.cars.flatMap(c=>c.options[C.employee_id.value]||[]));
 C.kind.innerHTML=opts(Object.fromEntries(Object.entries(data.kinds).filter(([k])=>possible.has(k)&&(director||k!=='assignment'))));
 if(data.staff.find(p=>p.id===C.employee_id.value)?.profile==='supplier_bus'&&possible.has('bus'))C.kind.value='bus';
 if(data.staff.find(p=>p.id===C.employee_id.value)?.profile.startsWith('supervisor_')&&possible.has('supervision'))C.kind.value='supervision';
 cars();
}
function cars(){
 const user=data.staff.find(p=>p.id===C.employee_id.value),kind=C.kind.value;
 const available=data.cars.filter(c=>c.options[C.employee_id.value]?.includes(kind)).sort((a,b)=>Number(b.home_profile===user?.profile||b.category==='shared_camry')-Number(a.home_profile===user?.profile||a.category==='shared_camry'));
 C.vehicle_id.innerHTML=opts(Object.fromEntries(available.map(c=>[c.vehicle_id,(c.model||'مركبة')+' · '+c.plate+(c.holder?' · بعهدة '+c.holder:'')])));
 const route=lines.includes(kind);$('#destinationLabel').hidden=route||kind==='supervision';C.destination.required=!route&&kind!=='supervision';
 $('#destinationLabel span').textContent=({custody:'الفرع والعهدة واسم المستلم',transfer:'من فرع إلى فرع والمستلزمات',support:'الفرع وسبب المساندة',service:'الورشة ونوع الخدمة',other:'سبب المهمة (إلزامي)'})[kind]||'الوجهة أو الغرض';picks=[];
 const el=$('#chosenStops');if(kind==='selected'&&director)stopEditor(el,picks);
 else el.textContent=route?(data.routes.find(r=>r.kind===kind)?.stops.map(s=>s.name).join(' ← ')||'بانتظار تحديد فروع الخط من المدير العام'):'';
}
function updateFrequency(){
 const recurring=lead && C.frequency.value!=='once';
 $('#frequencyField').hidden=!lead;
 $('#occurrencesField').hidden=!recurring;
 C.occurrences.disabled=!recurring;
}
C.frequency.onchange=updateFrequency;
function durationLabel(minutes){
 const hours=Math.floor(minutes/60), quarter=(minutes%60)/15;
 const fractions=['','ربع ساعة','نصف ساعة','٤٥ دقيقة'];
 if(!hours)return fractions[quarter];
 const number=hours.toLocaleString('ar-SA');
 const whole=hours===1?'ساعة':hours===2?'ساعتان':number+(hours<=10?' ساعات':' ساعة');
 return whole+['',' وربع',' ونصف',' و٤٥ دقيقة'][quarter];
}
C.planned_minutes.add(new Option('اختر المدة','',true,true));
for(let minutes=15;minutes<=2880;minutes+=15){
 C.planned_minutes.add(new Option(durationLabel(minutes),String(minutes)));
}
function newOrder(){
 $('#create').reset();updateFrequency();$('#editorError').textContent='';
 C.employee_id.innerHTML=opts(Object.fromEntries(data.staff.map(u=>[u.id,u.display_name])));if(data.staff.some(s=>s.id===data.self))C.employee_id.value=data.self;
 C.time.value=dateAt(Date.now()).slice(0,16);kinds();$('#editor').showModal();
}
let submitKey;
$('#create').addEventListener('input',()=>submitKey=null);
formGuard($('#create'),async()=>{
 submitKey||=crypto.randomUUID();
 await api('/api/fleet-missions/orders',{method:'POST',key:submitKey,body:{employee_id:C.employee_id.value,vehicle_id:C.vehicle_id.value,kind:C.kind.value,
 destination:C.destination.value,planned_minutes:+C.planned_minutes.value,scheduled_at:C.time.value+':00+03:00',stops:picks,...(lead && C.frequency.value!=='once'?{frequency:C.frequency.value,occurrences:Number(C.occurrences.value)}:{})}});
 $('#editor').close();await reload();},'#editorError');
formGuard($('#routeForm'),async()=>{await api('/api/fleet-missions/routes/'+R.kind.value,{method:'PUT',body:{stops:routePicks}});await reload();$('#msg').textContent='حُفظت فروع الخط وترتيبها.';});
function correctMeter(id){
 const car=data.cars.find(c=>c.vehicle_id===id);
 if(!car||!data.can_correct_meter)return;
 selection={a:'correctMeter',car};
 $('#actionTitle').textContent='تصحيح العداد · '+car.plate;
 $('#actionError').textContent='';
 $('#actionFields').innerHTML='<p>القراءة السابقة · '+safe(car.reference_km==null?'غير مسجلة':car.reference_km+' كم')+'</p>'+
   '<label>القراءة الصحيحة (كم)<input type="number" inputmode="numeric" required min="0" max="10000000" name="km"></label>'+
   '<label>سبب التصحيح<textarea required maxlength="400" name="reason"></textarea></label>'+
   '<small>ستُعتمد القراءة للاستلام القادم دون تغيير المهمات السابقة.</small>';
 $('#act').showModal();
}
function action(a,id){
 const m=data.missions.find(v=>v.id===id);selection={a,m};const car=data.cars.find(c=>c.vehicle_id===m.vehicle_id);
 $('#actionTitle').textContent=actions[a]+' · أمر '+id;$('#actionError').textContent='';
 const meter=['start','finish'].includes(a);
 $('#actionFields').innerHTML=(meter?'<label>قراءة العداد (كم)<input type="number" name="km" min="0" max="10000000" required></label><label><span><input type="checkbox" name="broken"> العداد معطل</span></label><label>مستوى البنزين<select name="fuel" required>'+opts({0:'فارغ',25:'ربع',50:'نصف',75:'ثلاثة أرباع',100:'ممتلئ'},'اختر المستوى')+'</select></label>':'')+
 (a==='start'?'<label>فحص المركبة<select name="inspection" required>'+opts({'سليمة':'سليمة','ملاحظة':'توجد ملاحظة'},'اختر نتيجة الفحص')+'</select></label>':'')+
 (['arrive','depart','miss'].includes(a)?'<p>'+safe(m.stops.find(s=>s.state==='pending')?.name)+'</p>':'')+
 (['finish','start','depart','miss','cancel'].includes(a)?'<label>'+(m.kind==='supervision'&&a==='finish'?'تقرير نهاية اليوم والفروع التي زرتها':a==='depart'?'نتيجة التوريد':'الملاحظات / السبب')+'<textarea maxlength="400" name="note" '+(['depart','miss'].includes(a)||m.kind==='supervision'&&a==='finish'?'required':'')+'></textarea></label>':'');
 if(a==='replace'||a==='amend'){
 const people=Object.fromEntries(data.staff.map(s=>[s.id,s.display_name]));
 const fields=$('#actionFields');
 fields.innerHTML=(a==='amend'?'<label>الموظف<select name="employee_id">'+opts(people)+'</select></label><label>الوجهة<input required maxlength="350" name="destination"></label>':'')+
 '<label>السيارة<select required name="vehicle_id"></select></label>'+
 (a==='replace'?'<label>مدة الإسناد<select name="allocation_minutes">'+C.planned_minutes.innerHTML+'</select></label><label>عداد السيارة المستلمة<input required type="number" min="0" name="km"></label><label><input type="checkbox" name="broken">عدادها معطل</label><label>عداد البديلة<input required type="number" min="0" name="incoming_km"></label><label><input type="checkbox" name="incoming_broken">عداد البديلة معطل</label>':'')+
 '<label>سبب الإجراء<textarea name="note" required maxlength="400"></textarea></label>';
 const inputs=$('#actionForm').elements;
 const refresh=()=>{const employee=inputs.employee_id?.value||m.employee_id;inputs.vehicle_id.innerHTML=opts(Object.fromEntries(data.cars.filter(v=>v.options[employee]?.includes(m.kind)&&(a!=='replace'||v.vehicle_id!==m.vehicle_id&&(!v.key_holder||v.key_holder===employee))).map(v=>[v.vehicle_id,v.model+' · '+v.plate])),'اختر السيارة');};
 if(a==='amend'){inputs.employee_id.value=m.employee_id;inputs.employee_id.onchange=refresh;inputs.destination.value=m.destination;inputs.destination.readOnly=lines.includes(m.kind);}
 refresh();if(a==='amend')inputs.vehicle_id.value=m.vehicle_id;
 else{inputs.allocation_minutes.value='60';for(const [flag,km] of [['broken','km'],['incoming_broken','incoming_km']])inputs[flag].onchange=()=>{inputs[km].disabled=inputs[flag].checked;};}
 }
 const f=$('#actionForm').elements;
 if(a==='cancel')f.note.required=true;
 if(a==='finish'&&Date.now()>Date.parse(m.started_at)+60000*m.planned_minutes){f.note.required=true;f.note.placeholder='سبب تأخر العودة';}
 if(meter){f.broken.checked=Boolean(car?.broken_meter);const flip=()=>{f.km.required=!f.broken.checked;f.km.disabled=f.broken.checked;};f.broken.onchange=flip;flip();}
 if(a==='start')f.inspection.onchange=()=>{f.note.required=f.inspection.value==='ملاحظة';};
 $('#act').showModal();
}
formGuard($('#actionForm'),async()=>{
 const {a,m}=selection,f=$('#actionForm').elements;
 if(a==='correctMeter'){
   const {car}=selection,reason=f.reason.value.trim();
   if(!reason)throw Error('اكتب سبب التصحيح.');
   await api('/api/fleet-missions/cars/meter',{method:'POST',body:{
     vehicle_id:car.vehicle_id,expected_km:car.reference_km,km:Number(f.km.value),reason
   }});
   $('#act').close();
   await reload();
   return;
 }
 await api('/api/fleet-missions/orders/'+m.id,{method:'POST',body:{action:a,...(['amend','replace'].includes(a)?{expected_vehicle:m.vehicle_id,vehicle_id:f.vehicle_id.value,employee_id:f.employee_id?.value||'',destination:f.destination?.value||'',incoming_km:f.incoming_km?.value?Number(f.incoming_km.value):null,incoming_broken:!!f.incoming_broken?.checked,allocation_minutes:Number(f.allocation_minutes?.value||60)}:{}),km:f.km?.value?+f.km.value:null,broken:!!f.broken?.checked,
 fuel:f.fuel?+f.fuel.value:null,inspection:f.inspection?f.inspection.value+(f.note?.value?' · '+f.note.value:''):'',note:f.note?.value||'',stop_id:m.stops.find(s=>s.state==='pending')?.id||''}});
 $('#act').close();await reload();},'#actionError');
function filterUrl(fmt){const q=new URLSearchParams(new FormData($('#filters')));q.delete('group');q.set('fmt',fmt);return '/api/fleet-missions/reports/'+F.group.value+'?'+q;}
function choices(el,list){const old=el.value;el.innerHTML=opts(list,'الكل');if(Object.hasOwn(list,old))el.value=old;}
async function loadReport(){
 const seq=++reportSeq;const r=await api(filterUrl('json'));if(seq!==reportSeq)return;report=r;
 choices(F.employee,r.employees);choices(F.vehicle,r.vehicles);$('#asof').textContent='آخر قراءة '+new Date(r.as_of).toLocaleString('ar-SA',{timeZone:'Asia/Riyadh'});
 const measured=r.rows.filter(row=>!row.parent&&typeof row.distance==='number');
 $('#totals').innerHTML=[[r.rows.length,'السجلات'],[new Set(r.rows.flatMap(row=>row.vehicle_ids)).size,'السيارات'],[measured.reduce((n,row)=>n+row.distance,0),'كم مسجلة'],[r.rows.filter(row=>row.code==='active').length,'على الطريق']].map(([v,t])=>'<div><b>'+safe(v)+'</b>'+t+'</div>').join('');
 const keys=Object.keys(r.columns);
 $('#reportRows').innerHTML='<table><thead><tr><th>الشكل</th>'+keys.map(k=>'<th>'+safe(r.columns[k])+'</th>').join('')+'</tr></thead><tbody>'+r.rows.map(row=>'<tr><td>'+picture(row)+'</td>'+keys.map(k=>'<td>'+(k==='plate'?row.plate.split(' / ').map(p=>plate(p)).join(' '):safe(row[k]??'—'))+'</td>').join('')+'</tr>').join('')+'</tbody></table>'+(!r.rows.length?'<p>لا توجد حركة مطابقة لهذا الاختيار.</p>':'');
}
function resetFilters(){choices(F.employee,{});choices(F.vehicle,{});choices(F.kind,F.group.value==='delivery'?{}:data.kinds);F.kind.value='';F.kind.disabled=F.group.value==='delivery';choices(F.status,F.group.value==='delivery'?{active:'مفتوح',completed:'مكتمل'}:names);F.status.value='';}
async function download(mode){const fmt=mode==='share'?'pdf':mode,blob=await api(filterUrl(fmt),{format:fmt});const filename=report.title+'.'+fmt;
 if(mode==='share'&&navigator.canShare){const file=new File([blob],filename,{type:blob.type});if(navigator.canShare({files:[file]})){await navigator.share({files:[file],title:report.title});return;}}
 const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),15000);}
C.employee_id.onchange=kinds;C.kind.onchange=cars;R.kind.onchange=initRoute;
$('#newOrder').onclick=()=>{submitKey=null;newOrder();};
document.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;
 if(b.dataset.meter)correctMeter(b.dataset.meter);
 if(b.hasAttribute('data-close'))b.closest('dialog').close();if(b.dataset.tab)tab(b.dataset.tab);if(b.dataset.act)action(b.dataset.act,+b.dataset.id);if(b.dataset.export)download(b.dataset.export).catch(error);});
$('#filters').onchange=e=>{if([F.group,F.day].includes(e.target))resetFilters();if(F.day.value)loadReport().catch(error);};
(async()=>{const s=await api('/api/session');csrf=s.csrf_token;
 if(s.user?.role==='fleet_employee'){
   $('#backToOps').hidden=true;
   const logout=$('#fleetLogout');
   logout.hidden=false;
   logout.onclick=async()=>{try{await api('/api/auth/logout',{method:'POST',body:{}});location.replace('/ops');}catch(e){error(e);}};
 }
 let refreshing=false;
 setInterval(async()=>{
   if(!lead||workTab!=='orders'||document.hidden||document.querySelector('dialog[open]')||refreshing)return;
   refreshing=true;try{await reload();}catch(e){error(e);}finally{refreshing=false;}
 },30000);
 await reload();$('#msg').textContent='';$('#content').hidden=false;
 F.day.value=dateAt(Date.now()-86400000).slice(0,10);resetFilters();tab(lead?'reports':'orders');})().catch(error);
})();
