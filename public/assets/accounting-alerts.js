'use strict';
(() => {
  // Only canonical scoped read endpoints supply tasks. Opening this inbox never
  // receives a bag, acknowledges a discrepancy, posts money or closes a period.
  function accountingOnly(user, can) {
    return user?.role === 'admin'
      && ['accounting_reports', 'accounting_review'].some(can)
      && !['orders_cancel_after_print', 'orders_cancel_collected', 'delivery_assign',
        'orders_print', 'shifts_approve', 'support_manage'].some(can);
  }
  async function refresh(host, {api, can, user, tr, esc, isCurrent = () => true}) {
    const brands = user.operations_brands?.length ? user.operations_brands : [{id:user.brand_id, name:user.brand_id}];
    const sources = [];
    for (const brand of brands) {
      if (can('accounting_reports')) sources.push([brand, 'work', '/api/accounting/work-inbox']);
      if (can('accounting_review')) {
        sources.push([brand, 'cases', '/api/order-financial-cases'], [brand, 'floats', '/api/driver-floats']);
      }
    }
    if (user.central_operations && can('accounting_review')) {
      sources.push([null, 'bags', '/api/cash-bags?pending_only=true'],
        [null, 'drivers', '/api/shared-driver-closures'], [null, 'managers', '/api/shared-manager-closures']);
    }
    const results = await Promise.allSettled(sources.map(([brand,,path]) => api(path, brand?.id)));
    if (!isCurrent()) return;
    const groups = new Map(), bank = [], failures = [];
    // The delivery day rolls over at 04:00 Riyadh (UTC+3).
    const serverDay = results.find((r,i)=>sources[i][1]==='work' && r.status==='fulfilled' && r.value.today)?.value.today;
    const today = serverDay || new Date(Date.now()-3600000).toISOString().slice(0,10);
    const badge = n => `<bdi class="aw-count">${esc(n)}</bdi>`;
    const accessible = (title,n) => `aria-label="${esc(title)} (${esc(n)})"`;
    const line = (title,n) => `<span>${esc(title)}</span>${badge(n)}`;
    const card = (kind,title,rows) => `<section class="aw-card aw-${kind}"><h3>${esc(title)}</h3>${rows.join('')}</section>`;
    const subtitle = title => `<p class="aw-note">${esc(title)}</p>`;
    const names = {work:['الشفتات والموازنات والبنك','Shifts, balances and bank'],cases:['معالجات الطلبات','Order cases'],
      floats:['العهد','Floats'],bags:['الأكياس','Bags'],drivers:['تقفيلات السائقين','Driver closures'],managers:['تقفيلات المديرين','Manager closures']};
    for (const [i,result] of results.entries()) {
      const [brand,key] = sources[i], label = brand?.name || brand?.id || tr('الأعمال المشتركة','Shared work');
      const groupKey=brand ? 'brand:'+brand.id : 'shared';
      if(!groups.has(groupKey)) groups.set(groupKey,{label,rows:[],kind:brand?'brand':'shared'});
      const group=groups.get(groupKey);
      const list=group.rows;
      if (result.status === 'rejected') { failures.push(label+' · '+tr(...names[key])); continue; }
      const d = result.value;
      const target = (action,id='') => `data-action="accounting-work" data-work="${esc(action)}" data-brand="${esc(brand?.id||'')}" data-id="${esc(id)}"`;
      const counted = (action,title,count) => {
        if (count) list.push(`<button class="quiet" ${target(action)} ${accessible(title,count)}>${line(title,count)}</button>`);
      };
      const choices = (action,title,rows,describe,description=title) => {
        if (!rows.length) return;
        list.push(`<details data-group="${esc((brand?.id||'')+'|'+title)}"><summary ${accessible(description,rows.length)}>${line(title,rows.length)}</summary><ul class="ac-work-list">${rows.map(row =>
          `<li><button class="quiet" ${target(action,row.id)}>${esc(describe(row))}</button></li>`).join('')}</ul></details>`);
      };
      if (key === 'work') {
        const describe = r => [r.day,r.manager,'#'+(r.shift_no||r.id)].join(' · ');
        const pending = tr('شفتات وموازنات تحتاج استكمال أو اعتماد','Closures needing completion or approval');
        const current=d.shifts.filter(r=>r.day===today);
        if(current.length) choices('shift',tr('شفتات اليوم المعلّقة','Today’s shifts'),current,describe,tr('اليوم','Today’s shifts')+' · '+pending);
        else group.clear=`<p class="aw-clear">${esc(tr('لا شفتات معلّقة لليوم','No pending shifts today'))}</p>`;
        choices('shift',tr('شفتات سابقة معلّقة','Earlier shifts'),d.shifts.filter(r=>r.day && r.day<today),describe,tr('سابقًا','Earlier shifts')+' · '+pending);
        choices('shift',tr('شفتات أخرى','Other shifts'),d.shifts.filter(r=>!r.day || !(r.day<=today)),describe,tr('أخرى','Other shifts')+' · '+pending);
        choices('shift',tr('ذمم باقية للتحصيل أو السداد','Outstanding receivables or payables'),d.outstanding,
          r => [r.driver,r.day,r.due].filter(Boolean).join(' · '));
        choices('incident',tr('ملاحظات مفتوحة للمتابعة','Open incidents for follow-up'),d.incidents,
          r => [r.occurred_on,'#'+r.case_no].join(' · '));
        const months=[];
        for(const row of d.months) {
          const month=row.month.slice(0,7);
          months.push(`<button class="quiet" ${target('month',month)} data-branches="${esc(JSON.stringify(row.branch_ids))}">${esc(tr('مراجعة وإقفال الشهر','Review and close month'))} · ${esc(month)}</button>`);
        }
        if(months.length) list.push(`<details data-group="${esc(groupKey)}|months"><summary>${line(tr('إقفال الأشهر','Month-end close'),months.length)}</summary>${months.join('')}</details>`);
        const labels={receipts:['إثباتات وصول بنك تنتظر قرارًا مستقلًا','Bank receipts awaiting independent review'],collection:['تحصيلات شبكة تحتاج إسنادًا لدفعة','Card collections awaiting allocation'],
          refund:['مرتجعات شبكة تحتاج إسنادًا لدفعة','Card refunds awaiting allocation'],
          batches:['دفعات تنتظر اعتمادًا أو وصول البنك','Batches awaiting approval or bank receipt'],
          lines:['حركات بنك تنتظر المراجعة','Bank lines awaiting review']};
        const bankRows=[];
        for(const [kind,row] of Object.entries(d.bank||{})) {
          if(row.count) bankRows.push(`<button class="quiet" ${target('bank',row.oldest_day||'')}>${line(tr(...labels[kind]),row.count)}</button>`);
        }
        if(bankRows.length) bank.push(`<div class="aw-bank-group"><strong>${esc(label)}</strong>${bankRows.join('')}</div>`);
      } else if (key === 'cases') {
        choices('order',tr('طلبات تحتاج معالجة مالية أو استرداد','Orders needing financial treatment or refund'),
          d.cases.filter(r=>r.financial_case && r.financial_case.status!=='resolved'),r=>r.order_no||r.id);
      } else if (key === 'floats') {
        counted('float',tr('عهد تنتظر قرار المحاسبة','Driver floats awaiting accounting decision'),d.requests.filter(r=>r.approved==null).length);
      } else if (key === 'bags') {
        const bagLabel=r=>[r.shift_date,r.driver_name,r.reference||r.id].filter(Boolean).join(' · ');
        choices('bag-count',tr('أكياس تنتظر السحب والجرد','Bags awaiting physical collection and count'),
          d.bags.filter(r=>!r.count_id&&r.ready_to_count),bagLabel);
        choices('bags',tr('أكياس بانتظار استلام مدير التوصيل','Bags awaiting manager receipt'),
          d.bags.filter(r=>!r.count_id&&!r.ready_to_count),bagLabel);
        choices('bag-review',tr('فروق جرد تحتاج معالجة أو متابعة','Custody differences needing follow-up'),
          d.bags.filter(r=>r.count_id),bagLabel);
      } else {
        const waiting=d.workdays.filter(r=>!r.allocation);
        const allocated=d.workdays.filter(r=>r.allocation && !r.receipt_accounting_review?.financially_complete);
        counted('shared',tr(...names[key])+' · '+tr('بانتظار التوزيع','Awaiting allocation'),waiting.length);
        counted('shared',tr(...names[key])+' · '+tr('متابعة بعد التوزيع','Follow-up after allocation'),allocated.length);
      }
    }
    const work = [...groups.values()].filter(g=>g.rows.length || g.clear);
    const heading = tr('شغلي المحاسبي','My accounting work');
    const hasActions = work.some(g=>g.rows.length) || bank.length>0;
    const cards=work.map(g=>card(g.kind,g.label,g.clear?[g.clear,...g.rows]:g.rows));
    if(bank.length) cards.push(card('bank',tr('مطابقة البنك','Bank matching'),[
      subtitle(tr('لا تمنع إقفال الشفت. الأرقام تمثّل أعدادًا وليست مبالغ.','Separate from daily close. Counts, not amounts.')),...bank]));
    const html = `<section class="aw-inbox" aria-label="${esc(heading)}">
      <header><strong>${esc(heading)}</strong><span>${esc(tr('يوم التشغيل','Business day'))} <bdi>${esc(today)}</bdi></span></header>
      ${failures.length?`<p class="aw-error" role="status">${esc(tr('تعذر التحقق من','Could not verify'))} ${esc(failures.join('، '))}</p>`:''}
      ${cards.length&&(hasActions||failures.length)?`<div class="aw-grid">${cards.join('')}</div>`:''}
      ${!hasActions&&!failures.length?`<p>${esc(tr('لا توجد إجراءات محاسبية معلقة في المصادر المعروضة.','No pending accounting actions in the displayed sources.'))}</p>`:''}</section>`;
    if (host.dataset.workHtml !== html) {
      const opened = new Set([...host.querySelectorAll('details[open]')].map(el=>el.dataset.group));
      host.innerHTML = html;
      host.dataset.workHtml = html;
      for (const el of host.querySelectorAll('details')) el.open = opened.has(el.dataset.group);
    }
    host.hidden = false;
  }
  window.KPSAccountingAlerts = {accountingOnly, refresh};
})();

