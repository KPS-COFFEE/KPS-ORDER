"""Scoped accounting read models over canonical cash, refund and closure records.

Reviews and month snapshots never post cash, edit invoices or deduct payroll.
Delivery reports follow the owning manager shift day. Actual event times stay immutable.
Non-delivery records retain their transaction-time reporting policy.
"""
import calendar
import hashlib
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request, Query, Response, UploadFile, File
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictBool
from . import auth, db, service_hours
from .operations import safe

router=APIRouter(prefix='/api/accounting',tags=['accounting'])
TZ=ZoneInfo('Asia/Riyadh')
READ='accounting_reports'
REVIEW='accounting_review'
FOLLOW='accounting_cases_followup'
KINDS={'order':('مخالفة طلب','Order incident'),'traffic':('مخالفة مرورية','Traffic violation'),'fault':('عطل','Fault'),'damage':('تلفيات','Damage'),'other':('أخرى','Other')}
STATES={'open':('مفتوح','Open'),'in_progress':('قيد المتابعة','In progress'),'resolved':('مغلق','Resolved')}
RESP={'pending':('لم تحدد المسؤولية','Responsibility pending'),'confirmed':('مسؤولية مثبتة','Responsibility confirmed'),'not_responsible':('غير مسؤول','Not responsible')}

def fail(code,message,status=422):raise db.error(status,code,message)
def access(user=Depends(auth.current_user)):
    if user['role']=='driver' or not auth.has_permission(user,READ):fail('ACCOUNTING_FORBIDDEN','صلاحية المحاسبة غير متاحة.',403)
    return user

def case_access(user=Depends(auth.current_user)):
    if not (auth.has_permission(user,READ) or auth.has_permission(user,REVIEW) or auth.has_permission(user,FOLLOW) or user['role']=='delivery_manager'):
        fail('ACCOUNTING_FORBIDDEN','صلاحية متابعة الملاحظات غير متاحة.',403)
    return user

def branches(c,u,selected=''):
    rows=c.execute('SELECT id,name,branch_no,city FROM branches WHERE brand_id=%s ORDER BY branch_no',(u['brand_id'],)).fetchall()
    allowed={r['id'] for r in rows if (u['role']=='owner' and not u.get('home_brand_id')) or r['id'] in u.get('branch_ids',[])}
    requested=set(filter(None,selected.split(','))) if selected else allowed
    if not requested or not requested<=allowed:fail('BRANCH_SCOPE','الفروع خارج نطاق الحساب.',403)
    from .catalog import normalize_city
    return [{**r,'city':normalize_city(r.get('city',''))} for r in rows if r['id'] in requested]

def person(c,u,identifier,bids):
    r=c.execute("SELECT id,display_name,role,branch_ids FROM users WHERE id=%s AND brand_id=%s AND role IN ('driver','delivery_manager')",(identifier,u['brand_id'])).fetchone()
    if not r or not set(r['branch_ids'])&set(bids):fail('PERSON_SCOPE','الموظف خارج النطاق.',404)
    return r

def period(start,end):
    today=service_hours.delivery_operational_date()
    try:lo=date.fromisoformat(start) if start else today;hi=date.fromisoformat(end) if end else lo
    except ValueError:fail('DATE_INVALID','التاريخ غير صالح.')
    if hi<lo or (hi-lo).days>366:fail('PERIOD_INVALID','اختر فترة لا تتجاوز سنة.')
    return lo,hi,datetime.combine(lo,time(4),TZ),datetime.combine(hi+timedelta(days=1),time(4),TZ)

def opday(value):return service_hours.delivery_operational_date(value).isoformat()
def in_period(value,lo,hi):return bool(value and lo<=value<hi)
def new_row(label):
    return dict(label=label,orders=0,correct=0,processed=0,cancelled=0,gross=0,cash=0,card=0,refund_cash=0,refund_card=0,refunds=0,price_credits=0,sales_refunds=0,sales_price_credits=0,total=0,net_sales=0,notes='')

def build(c,u,start='',end='',branch_ids='',driver_id='',product_id='',group='daily',lang='ar',*,order_projection=False,reference_search='',item_projection=False):
    ds,de,lo,hi=period(start,end);bs=branches(c,u,branch_ids);bids=[b['id'] for b in bs];bn={b['id']:b['name'] for b in bs}
    # The owner dashboard authorizes historical drivers against effective tasks
    # in these execution branches before requesting this private projection.
    # Existing report endpoints retain their current-person scope policy.
    if driver_id and not (order_projection or item_projection):person(c,u,driver_id,bids)
    if group=='driver_statement':
        if product_id:fail('STATEMENT_FILTER','كشف السائق يشمل التقفيلة كاملة؛ أزل فلتر الصنف.')
        from .accounting_statements import statement
        return statement(c,u,ds,de,bids,bs,driver_id,lang)
    if group=='complimentary':
        return complimentary_report(c,u,ds,de,lo,hi,bids,bs,driver_id,product_id,lang)
    if group in ('driver_incentives','driver_incentive_details'):
        from .driver_incentives import report_data
        if product_id:fail('INCENTIVE_FILTER','استحقاق السائق يحسب على مستوى الطلب؛ أزل فلتر الصنف.')
        data=report_data(c,u,ds,de,driver_id,bids)
        states={'eligible':('مستحق','Eligible'),'excluded':('مستبعد بسبب السائق','Excluded: driver responsibility'),'pending_review':('بانتظار تحديد المسؤولية','Responsibility pending'),'awaiting_approval':('بانتظار اعتماد الشفت','Awaiting shift approval'),'incomplete':('غير مكتمل','Incomplete')}
        responsibilities={'driver':('السائق','Driver'),'customer':('الزبون','Customer'),'branch':('الفرع','Branch')}
        result=data['rows']
        if group=='driver_incentive_details':
            names={r['id']:r['display_name'] for r in c.execute('SELECT id,display_name FROM users WHERE brand_id=%s',(u['brand_id'],)).fetchall()}
            result=[{**e,'label':e['order_reference'],'driver':e['driver_name'],'review':states[e['state']][lang=='en'],
              'responsibility':responsibilities.get(e['responsibility'],('—','—'))[lang=='en'],
              'reason':e['reason'] or '—','actor':names.get(e['decided_by'],'—')} for e in data['entries']]
        return safe({'rows':result,'group':group,'period':{'start':ds,'end':de,'timezone':'Asia/Riyadh'},'branches':bs,
          'definitions':data['definitions'] if lang=='ar' else 'Entitlement follows shift approval. Customer/branch-caused cancellations or refunds count; driver-caused ones do not. Each order counts once. Daily tiers have no financial rates yet.',
          'generated_at':datetime.now(TZ)})
    if product_id and not c.execute('SELECT 1 FROM products WHERE id=%s AND brand_id=%s',(product_id,u['brand_id'])).fetchone():fail('PRODUCT_SCOPE','الصنف غير متاح.',404)
    # Fetch qualifying orders once. Lateral task selection prevents split payment,
    # transfers, refunds or multiple tasks from multiplying order/item counts.
    # Resolve one effective task before joining money. The manager owns the
    # reporting day; crossing midnight/04:00 never reassigns an open duty.
    owner_day="CASE WHEN o.service='delivery' THEN COALESCE(manager_shift.reporting_operational_date,task_shift.reporting_operational_date,registered_manager.reporting_operational_date) END"
    reporting_day=f"COALESCE(source.operational_date,{owner_day})"
    # Refunds may belong to a later duty. Select by their owning duty as well
    # as actual time; the original order's day is not rewritten by a refund.
    movement_day="(SELECT COALESCE(m.reporting_operational_date,s.reporting_operational_date) FROM shifts s LEFT JOIN shifts m ON m.id=s.manager_shift_id AND m.kind='manager' AND m.brand_id=s.brand_id WHERE s.id=x.shift_id AND s.kind IN ('driver','manager') AND s.brand_id=o.brand_id)"
    # The dashboard needs only the frozen reference and complimentary value;
    # avoid loading every product/customer snapshot for a three-month overview.
    snapshot_sql=("jsonb_build_object('order_reference',o.snapshot->'order_reference') || "
                  "CASE WHEN o.snapshot ? 'complimentary' THEN jsonb_build_object('complimentary',o.snapshot->'complimentary') ELSE '{}'::jsonb END") if order_projection else 'o.snapshot'
    if item_projection:
        snapshot_sql="jsonb_build_object('order_reference',o.snapshot->'order_reference','items',o.snapshot->'items') || CASE WHEN o.snapshot ? 'complimentary' THEN jsonb_build_object('complimentary',o.snapshot->'complimentary') ELSE '{}'::jsonb END"
    q=f"""SELECT o.id,o.order_no,o.branch_id,o.created_at,o.completed_at,o.preparation_status,
      o.total_halalas,{snapshot_sql} snapshot,o.test_void,o.payment_status,o.delivery_status,t.driver_id,u.display_name driver_name,
      source.operational_date source_operational_date,source.ledger_shift_id source_ledger_shift_id,
      {reporting_day} reporting_day
      FROM orders o LEFT JOIN LATERAL (SELECT driver_id,shift_id FROM effective_driver_tasks WHERE order_id=o.id
      ORDER BY (status='delivered') DESC,created_at DESC,id DESC LIMIT 1) t ON true
      LEFT JOIN shifts task_shift ON task_shift.id=t.shift_id AND task_shift.brand_id=o.brand_id
      LEFT JOIN shifts manager_shift ON manager_shift.id=task_shift.manager_shift_id AND manager_shift.kind='manager' AND manager_shift.brand_id=o.brand_id
      LEFT JOIN LATERAL (SELECT e.details->>'manager_shift_id' manager_shift_id FROM order_events e
        WHERE e.order_id=o.id AND e.event_type='preparation.accepted' AND e.details->>'manager_shift_id' IS NOT NULL
        ORDER BY e.created_at DESC,e.id DESC LIMIT 1) acceptance ON t.shift_id IS NULL
      LEFT JOIN shifts registered_manager ON registered_manager.id=COALESCE(acceptance.manager_shift_id,o.snapshot->>'manager_shift_id')
        AND registered_manager.kind='manager' AND registered_manager.brand_id=o.brand_id
      LEFT JOIN users u ON u.id=t.driver_id LEFT JOIN legacy_invoice_imports source ON source.order_id=o.id
      WHERE o.brand_id=%s AND o.branch_id=ANY(%s)
      AND ({reporting_day} BETWEEN %s AND %s
      OR ({reporting_day} IS NULL AND (o.created_at>=%s AND o.created_at<%s OR o.completed_at>=%s AND o.completed_at<%s
      OR EXISTS(SELECT 1 FROM effective_collections x WHERE x.order_id=o.id AND x.created_at>=%s AND x.created_at<%s)))
      OR EXISTS(SELECT 1 FROM effective_collections x WHERE x.order_id=o.id AND o.service='delivery' AND {movement_day} BETWEEN %s AND %s)
      OR EXISTS(SELECT 1 FROM refunds x WHERE x.order_id=o.id AND (x.created_at>=%s AND x.created_at<%s OR o.service='delivery' AND {movement_day} BETWEEN %s AND %s))
      OR EXISTS(SELECT 1 FROM audit_events a WHERE a.entity_type='order' AND a.entity_id=o.id
          AND a.action='accounting.order_financial_treatment.approved' AND a.details->>'kind'='price_correction'
          AND a.created_at>=%s AND a.created_at<%s))"""
    args=[u['brand_id'],bids,ds,de,lo,hi,lo,hi,lo,hi,ds,de,lo,hi,ds,de,lo,hi]
    if item_projection and u.get('_morning_manager_context'):
        from .morning_manager_context import order_filter
        clause, scoped_args = order_filter(u)
        q += ' AND (' + clause + ')'
        args.extend(scoped_args)
    if driver_id:q+=' AND t.driver_id=%s';args.append(driver_id)
    if product_id:q+=" AND EXISTS(SELECT 1 FROM jsonb_array_elements(o.snapshot->'items') x WHERE x->>'product_id'=%s)";args.append(product_id)
    if reference_search:
        q+=" AND (strpos(lower(COALESCE(o.snapshot->>'order_reference','')),lower(%s))>0 OR strpos(o.order_no::text,%s)>0 OR strpos(lower(o.id),lower(%s))>0)"
        args.extend([reference_search]*3)
    if group!='items' and not order_projection:q+=" AND NOT (o.snapshot ? 'complimentary')"
    if group!='actions':q+=" AND o.test_void IS NULL"
    candidates=c.execute(q,args).fetchall()
    # Hospitality/compensation are visible operational orders on the dashboard;
    # commercial finance still uses precisely the normal report population.
    orders=[o for o in candidates if 'complimentary' not in o['snapshot']] if (order_projection or item_projection) else candidates
    ids=[o['id'] for o in orders];order_by_id={o['id']:o for o in orders}
    allocated_ids=[o['id'] for o in orders if o['reporting_day'] and ds<=o['reporting_day']<=de]
    # Read actual timestamps unchanged, with a separate reporting-only day.
    # No upper clock cutoff may discard a late collection on the same duty.
    payment_day="CASE WHEN o.service='delivery' THEN COALESCE(m.reporting_operational_date,s.reporting_operational_date) END"
    cols=[] if item_projection else c.execute(f"SELECT x.*,{payment_day} movement_day FROM effective_collections x JOIN orders o ON o.id=x.order_id LEFT JOIN shifts s ON s.id=x.shift_id AND s.kind IN ('driver','manager') AND s.brand_id=o.brand_id LEFT JOIN shifts m ON m.id=s.manager_shift_id AND m.kind='manager' AND m.brand_id=s.brand_id WHERE x.order_id=ANY(%s) AND (x.created_at<%s OR {payment_day} BETWEEN %s AND %s OR x.order_id=ANY(%s)) ORDER BY x.created_at,x.id",(ids,hi,ds,de,allocated_ids)).fetchall()
    refs=c.execute(f"SELECT x.*,u.display_name actor_name,{payment_day} movement_day FROM refunds x JOIN orders o ON o.id=x.order_id JOIN users u ON u.id=x.authorized_by LEFT JOIN shifts s ON s.id=x.shift_id AND s.kind IN ('driver','manager') AND s.brand_id=o.brand_id LEFT JOIN shifts m ON m.id=s.manager_shift_id AND m.kind='manager' AND m.brand_id=s.brand_id WHERE x.order_id=ANY(%s) AND (x.created_at<%s OR {payment_day} BETWEEN %s AND %s) ORDER BY x.created_at,x.id",(ids,hi,ds,de)).fetchall()
    from .refund_line_values import with_allocated_quantities
    if not order_projection:refs=with_allocated_quantities(c,refs)
    tickets=[] if item_projection else c.execute('SELECT DISTINCT order_id FROM support_tickets WHERE order_id=ANY(%s) AND created_at<%s' if order_projection else 'SELECT t.*,u.display_name actor_name FROM support_tickets t JOIN users u ON u.id=t.created_by WHERE order_id=ANY(%s) AND t.created_at<%s',(ids,hi)).fetchall()
    events=(c.execute("SELECT details FROM order_events WHERE order_id=ANY(%s) AND event_type='order.refund'",
                      (list({r['order_id'] for r in refs}),)).fetchall() if item_projection else []) if (order_projection or item_projection) else c.execute('SELECT e.*,u.display_name actor_name FROM order_events e LEFT JOIN users u ON u.id=e.actor_id WHERE order_id=ANY(%s) AND e.created_at<%s ORDER BY e.created_at,e.id',(ids,hi)).fetchall()
    from .order_financial_treatments import price_credit_rows
    credits=[r for r in price_credit_rows(c,ids) if r['created_at']<hi]
    paid=defaultdict(int);refunded=defaultdict(int);treated={t['order_id'] for t in tickets}|{r['order_id'] for r in credits}
    for x in cols:
        order=order_by_id[x['order_id']]
        imported=bool(order['source_operational_date'] and order['source_ledger_shift_id']==x['shift_id'])
        if imported or not x.get('movement_day') or x['movement_day']<=de:paid[x['order_id']]+=x['amount_halalas']
    for x in refs:
        if x.get('movement_day') and x['movement_day']>de:continue
        if x.get('amendment_id'):paid[x['order_id']]-=x['amount_halalas']
        else:refunded[x['order_id']]+=x['amount_halalas'];treated.add(x['order_id'])
    from .item_sales import new_item,add_line
    rows={};items={};om={o['id']:o for o in orders};projected={};ambiguous_item_returns=set()
    def commercial_fulfilled(order):
        return bool(order['completed_at'] or order['source_operational_date']) and order['preparation_status'] not in ('cancelled','rejected') and order['delivery_status']!='cancelled'
    def day_boundary(day):
        return datetime.combine(day,time(4),TZ) if day else None
    def source_day_boundary(o):
        # An allocation key, never a replacement for stored event timestamps.
        return day_boundary(o.get('reporting_day') or o['source_operational_date'])
    def movement_boundary(record, order, collection=False):
        if record.get('shift_id')==order.get('source_ledger_shift_id') and order['source_operational_date']:
            return day_boundary(order['source_operational_date'])
        return day_boundary(record.get('movement_day')) or (source_day_boundary(order) if collection else None) or record['created_at']
    if group=='items':
        products=c.execute('SELECT id,name FROM products WHERE brand_id=%s ORDER BY name,id',(u['brand_id'],)).fetchall()
        items={p['id']:new_item(p['id'],p['name']) for p in products if not product_id or p['id']==product_id}
    def bucket(o,at):
        d=opday(at)
        key=d if group=='daily' else o['branch_id'] if group=='branch' else (o['driver_id'] or 'unassigned') if group=='driver' else (o['driver_id'] or 'unassigned',d)
        label=d if group=='daily' else bn[o['branch_id']] if group=='branch' else o['driver_name'] or ('بدون سائق' if lang=='ar' else 'No driver')
        if group=='driver_daily':label=(o['driver_name'] or '—')+' / '+d
        if key not in rows:rows[key]={**new_row(label),'day':d,'driver_id':o['driver_id']}
        return rows[key]
    def accumulate(o,at,**values):
        # One set of financial postings feeds every accounting grouping and the
        # owner detail projection. No second dashboard revenue formula exists.
        targets=[bucket(o,at)]
        if order_projection:
            detail=projected.setdefault(o['id'],{'totals':new_row(''),'days':{}})
            day=opday(at)
            targets.extend([detail['totals'],detail['days'].setdefault(day,new_row(day))])
        for target in targets:
            for key,value in values.items():target[key]+=value
    for o in orders:
        reported_creation=source_day_boundary(o) or o['created_at']
        reported_completion=(source_day_boundary(o) or o['completed_at']) if o['completed_at'] or o['source_operational_date'] else None
        if in_period(reported_creation,lo,hi):
            accumulate(o,reported_creation,orders=1,cancelled=int(o['preparation_status'] in ('cancelled','rejected')))
        if in_period(reported_completion,lo,hi) and (group!='items' or (o['preparation_status'] not in ('cancelled','rejected') and o['delivery_status']!='cancelled')):
            correct=paid[o['id']]>=o['total_halalas'] and not refunded[o['id']] and o['preparation_status'] not in ('cancelled','rejected') and o['id'] not in treated
            accumulate(o,reported_completion,gross=o['total_halalas'],correct=int(correct),processed=int(not correct))
            if order_projection:continue
            seen=set()
            for x in o['snapshot'].get('items',[]):
                pid=x['product_id']
                if product_id and pid!=product_id:continue
                if pid not in items:items[pid]=new_item(pid,x.get('name') or pid)
                it=items[pid];sold=add_line(it,x,o)
                if sold and pid not in seen:it['correct']+=int(correct);it['processed']+=int(not correct);seen.add(pid)
    for x in cols:
        o=om[x['order_id']]
        reported_collection=movement_boundary(x,o,collection=True)
        if in_period(reported_collection,lo,hi):accumulate(o,reported_collection,**{x['method']:x['amount_halalas']})
    from .financial_totals import sales_adjustment_at
    for x in refs:
        order=om[x['order_id']]
        completion=(source_day_boundary(order) or order['completed_at']) if order['completed_at'] or order['source_operational_date'] else None
        reported_refund=movement_boundary(x,order)
        recognized=sales_adjustment_at(completion,reported_refund)
        if not x.get('amendment_id') and in_period(recognized,lo,hi):
            accumulate(order,recognized,sales_refunds=x['amount_halalas'])
        if not in_period(reported_refund,lo,hi):continue
        accumulate(order,reported_refund,refunds=x['amount_halalas'],**{'refund_'+x['method']:x['amount_halalas']})
        if order_projection or (item_projection and not commercial_fulfilled(order)):continue
        for pid,qty in x['line_quantities'].items():
            if item_projection:
                original=[line for line in order['snapshot'].get('items',[]) if line['product_id']==pid]
                paid_lines=[line for line in original if not line.get('is_gift') and int(line.get('line_total_halalas',0))>0 and order['total_halalas']>0]
                if not paid_lines:continue
                if len(paid_lines)!=len(original):
                    ambiguous_item_returns.add((order['id'],pid))
                    continue
            if product_id and pid!=product_id:continue
            if pid not in items:
                name=next((i.get('name',pid) for i in om[x['order_id']]['snapshot'].get('items',[]) if i['product_id']==pid),pid)
                items[pid]=new_item(pid,name)
            items[pid]['returned_quantity']+=qty
    for credit in credits:
        order=om[credit['order_id']]
        completion=(source_day_boundary(order) or order['completed_at']) if order['completed_at'] or order['source_operational_date'] else None
        recognized=sales_adjustment_at(completion,credit['created_at'])
        if in_period(recognized,lo,hi):accumulate(order,recognized,sales_price_credits=credit['credit_halalas'])
        if in_period(credit['created_at'],lo,hi):accumulate(order,credit['created_at'],price_credits=credit['credit_halalas'])
        if order_projection or (item_projection and not commercial_fulfilled(order)):continue
        if in_period(credit['created_at'],lo,hi) and credit['details'].get('source')=='delivery_partial_return':
            order=om[credit['order_id']]
            for line in credit['details']['lines']:
                original=order['snapshot']['items'][line['line_index']];pid=original['product_id']
                if item_projection and (original.get('is_gift') or int(original.get('line_total_halalas',0))==0 or order['total_halalas']==0):continue
                if product_id and pid!=product_id:continue
                if pid not in items:items[pid]=new_item(pid,original.get('name') or pid)
                items[pid]['returned_quantity']+=line['quantity']
    from .financial_totals import net_sales
    financial_rows=list(rows.values())
    if order_projection:
        financial_rows.extend(row for detail in projected.values() for row in [detail['totals'],*detail['days'].values()])
    for b in financial_rows:
        b['total']=b['cash']+b['card']-b['refunds']
        b['net_sales']=net_sales(b['gross'],b['sales_refunds'])-b['sales_price_credits']
    if order_projection:
        from .complimentary import accounting_values
        details=[]
        for order in candidates:
            creation=source_day_boundary(order) or order['created_at']
            counted=in_period(creation,lo,hi)
            posting=projected.get(order['id'])
            if not counted and not posting:continue
            cancelled=order['preparation_status'] in ('cancelled','rejected') or order['delivery_status']=='cancelled'
            status='cancelled' if cancelled else 'completed' if order['completed_at'] or order['source_operational_date'] else 'active'
            complimentary='complimentary' in order['snapshot']
            value=accounting_values(order)['amount'] if complimentary else 0
            details.append({key:order[key] for key in ('id','order_no','branch_id','created_at','completed_at','driver_id','driver_name','preparation_status','delivery_status','payment_status')} | {
                'reference':str(order['snapshot'].get('order_reference') or order['order_no']),
                'operational_date':opday(creation),'status':status,'value_halalas':order['total_halalas'],
                'is_complimentary':complimentary,'complimentary_value_halalas':value if type(value) is int else None,
                'record_kind':'order' if counted else 'movement',
                '_accounting':posting['totals'] if posting else new_row(''),
                '_accounting_days':posting['days'] if posting else {},
            })
        # This private read model deliberately omits item/event/deficit and
        # closure review expansion. The endpoint requests closure status once
        # for its selected branches after all brand projections are assembled.
        return {'orders':details,'branches':bs,'period':{'start':ds,'end':de,'from':lo,'until':hi}}
    if group=='daily':
        for n in range((de-ds).days+1):
            day=(ds+timedelta(days=n)).isoformat()
            rows.setdefault(day,{**new_row(day),'day':day})
    if item_projection:
        # Private owner projection reuses the item ledger without expanding
        # driver deficits or actions. An unallocated refund never invents units.
        from .refund_line_values import unallocated_prior_ids
        period_refs=[r for r in refs if commercial_fulfilled(om[r['order_id']]) and in_period(movement_boundary(r,om[r['order_id']]),lo,hi)]
        unresolved=unallocated_prior_ids(period_refs,events)
        return {'rows':list(items.values()),'unallocated_refund_count':len(unresolved)+len(ambiguous_item_returns)}
    deficits=deficit_rows(c,u,lo,hi,bids,driver_id,lang)
    if group=='daily':
        for d in deficits:
            if d['day'] in rows:
                rows[d['day']]['notes']+=(d['driver']+' '+(('عجز' if d['shortage'] else 'فائض') if lang=='ar' else ('Shortage' if d['shortage'] else 'Surplus'))+f" {max(d['shortage'],d['surplus'])/100:.2f}; ")
    if group=='items':result=list(items.values())
    else:result=sorted(rows.values(),key=lambda x:(str(x.get('driver_id','')),x['label']))
    if group=='driver_daily':
        counts=defaultdict(int)
        for b in result:counts[b['driver_id']]+=b['correct'];b['cumulative']=counts[b['driver_id']]
    actions=[]
    for credit in credits:
        if not in_period(credit['created_at'],lo,hi):continue
        order=om[credit['order_id']]
        actions.append({'label':str(order['snapshot'].get('order_reference') or order['order_no']),
            'day':opday(credit['created_at']),'kind':'تصحيح قيمة فاتورة / Invoice price credit',
            'amount':credit['credit_halalas'],'method':'لا تحصيل أو صرف / No cash movement',
            'reason':credit['reason'],'actor':credit.get('actor_name') or credit['actor_id'],
            'action':'مستند مرتبط بالأصل — دون تغيير التحصيل / Linked document; receipts unchanged',
            'order_id':order['id']})
    for r in refs:
        o=om[r['order_id']];reported_refund=movement_boundary(r,o)
        if in_period(reported_refund,lo,hi):
            test_void=r.get('record_kind')=='test_void'
            actions.append({'label':str(o['snapshot'].get('order_reference') or o['order_no']),'day':opday(reported_refund),'occurred_at':r['created_at'],'kind':'إلغاء تجريبي / Test void' if test_void else 'مرتجع / Refund','amount':r['amount_halalas'],'method':r['method'],'reason':r['reason'],'actor':r['actor_name'],'action':'عكس تسجيل تجريبي — لا صرف نقدي / Test correction — no cash disbursed' if test_void else 'تم تسجيل رد المبلغ / Refund recorded','order_id':o['id']})
    for o in orders:
        if not o.get('test_void') and o['preparation_status'] in ('cancelled','rejected') and in_period(source_day_boundary(o) or o['created_at'],lo,hi):
            ev=[e for e in events if e['order_id']==o['id']]
            relevant=[e for e in ev if any(w in str(e['details'])+e['event_type'] for w in ('cancel','reject'))]
            last=(relevant or ev or [{}])[-1]
            actions.append({'label':str(o['snapshot'].get('order_reference') or o['order_no']),'day':opday(source_day_boundary(o) or o['created_at']),'occurred_at':last.get('created_at') or o['created_at'],'kind':'ملغي / Cancelled','amount':o['total_halalas'],'method':'—','reason':last.get('details',{}).get('reason','—'),'actor':last.get('actor_name') or '—','action':('مبلغ محصل ينتظر الرد / Collected balance awaiting refund' if paid[o['id']]>refunded[o['id']] else 'لا يوجد رصيد مسترد معلق / No remaining refund balance'),'order_id':o['id']})
    for t in tickets:
        if not in_period(t['created_at'],lo,hi):continue
        o=om[t['order_id']];actions.append({'label':str(o['snapshot'].get('order_reference') or o['order_no']),'day':opday(t['created_at']),'kind':'معالجة / Treatment','amount':0,'method':'—','reason':t['note'],'actor':t['actor_name'],'action':t['status']+' / '+t['resolution'],'order_id':o['id']})
    if group=='actions':result=actions
    if group=='deficits':result=deficits
    from .aggregate_driver_closure import pending_financial_rows
    pending_shared=pending_financial_rows(c,brand_id=u['brand_id'],branch_ids=bids,before=hi)
    return safe({'pending_shared_closures':pending_shared,'financial_completion_blocked':bool(pending_shared),'rows':result,'group':group,'branch_basis':'execution','period':{'start':ds,'end':de,'from':lo,'until':hi,'timezone':'Asia/Riyadh','basis':'manager_shift','start_time':None},'branches':bs,
      'definitions':('طلبات التوصيل ومبيعاتها وتحصيلها حسب اليوم التشغيلي لشفت مدير التوصيل، ولو تجاوزت الساعة 04:00 أو منتصف الليل. المرتجع يتبع يوم الشفت المنفذ له. أوقات الحركات الفعلية محفوظة دون تغيير. الطلبات دون شفت توصيل حسب وقت الحركة. لا يعكس رد دفعة طلب غير مكتمل مبيعات؛ أثر المرتجع أو تصحيح السعر على المبيعات لا يسبق الإكمال. الطلبات والإلغاءات تتبع يوم شفت التوصيل عند ارتباطها به، وإلا تاريخ الإنشاء. الصحيح مكتمل ومحصّل بلا مرتجع أو معالجة. مبالغ فلتر الصنف تخص الطلبات المحتوية عليه، وتقرير الأصناف يفصل قيمة الصنف. صافي التحصيل قد يختلف عن صافي المبيعات. العجز حسب تقفيلة السائق كاملة ولا يوزّع افتراضيًا على الفروع.' if lang=='ar' else 'Delivery orders, sales and receipts follow the owning manager shift day, including after 04:00 or midnight. Refunds follow their processing shift. Actual event timestamps are unchanged. Records without a delivery shift retain transaction-time reporting. Repaying a never-completed order does not reverse sales; a refund or price credit affects sales no earlier than completion. Orders and cancellations follow their delivery shift day when assigned, otherwise creation time. Correct means completed and fully collected without refund or treatment. Product-filtered payment totals cover containing orders; item sales show item values. Net receipts can differ from net sales. A shortage belongs to the full driver closure and is not allocated to branches.')+(
        (' جميع أصناف البراند ظاهرة حتى بلا مبيعات؛ الكمية المباعة منفصلة عن الهدايا والضيافة والإعلان والتعويض وبقية الأصناف الصفرية. الفروع المختارة هي فروع تنفيذ الطلب.' if lang=='ar' else ' All brand items appear, including items without sales. Sold quantities exclude gifts, hospitality, advertising, compensation and other zero-value items. Selected branches are order fulfilment branches.') if group=='items' else '')+(' فواتير ساباد المستوردة تُنسب ليوم التشغيل الأصلي الموثق؛ تاريخ التسجيل ليس وقت التسليم أو التحصيل الفعلي.' if lang=='ar' else ' Imported Sabad invoices are allocated to their documented original operational day; recording timestamps are not actual delivery or collection times.'),
      'generated_at':datetime.now(TZ)})

def deficit_rows(c,u,lo,hi,bids,driver_id,lang):
    rows=c.execute("SELECT r.*,v.id review_id,v.note review_note,v.created_at reviewed_at,u.display_name driver_name,coalesce(manager.reporting_operational_date,s.reporting_operational_date,s.delivery_operational_date,(s.opened_at AT TIME ZONE 'Asia/Riyadh'-interval '4 hours')::date) accounting_day FROM closure_reports r JOIN shifts s ON s.id=r.shift_id LEFT JOIN shifts manager ON manager.id=s.manager_shift_id AND manager.kind='manager' AND manager.brand_id=s.brand_id JOIN users u ON u.id=s.user_id LEFT JOIN accounting_reviews v ON v.report_id=r.id WHERE r.brand_id=%s AND r.kind='driver' AND coalesce(manager.reporting_operational_date,s.reporting_operational_date,s.delivery_operational_date,(s.opened_at AT TIME ZONE 'Asia/Riyadh'-interval '4 hours')::date)>=%s AND coalesce(manager.reporting_operational_date,s.reporting_operational_date,s.delivery_operational_date,(s.opened_at AT TIME ZONE 'Asia/Riyadh'-interval '4 hours')::date)<%s ORDER BY accounting_day,r.created_at,r.id",(u['brand_id'],lo.date(),hi.date())).fetchall()
    latest={e['report_id']:e for e in c.execute('SELECT DISTINCT ON(report_id) * FROM driver_accounting_settlements WHERE report_id=ANY(%s) ORDER BY report_id,revision DESC',([r['id'] for r in rows],)).fetchall()}
    output=[]
    for r in rows:
        subject=r['snapshot']['shift']['user_id']
        if not set(r['branch_ids'])&set(bids) or ((u['role']!='owner' or u.get('home_brand_id')) and not set(r['branch_ids'])<=set(u.get('branch_ids',[]))) or driver_id and subject!=driver_id:continue
        sub=r['snapshot']['shift'].get('submission') or {};difference=int(sub.get('difference_halalas',0))
        event=latest.get(r['id'])
        if event:
            from .financial_treatments import reviewed_values
            values=reviewed_values(c,r,event,user=u)
            shortage,surplus=values['shortage_halalas'],values['surplus_halalas']
            confirmation=variance_confirmation(c,r['id'],event['revision'])
            treatment=values.get('financial_treatment')
            r['review_id']=treatment['id'] if treatment and values['period_approval_allowed'] else None
            r['review_note']=treatment['payload']['note'] if treatment else confirmation['details']['reason'] if confirmation else event['note']
        else:shortage,surplus=max(0,-difference),max(0,difference)
        if not shortage and not surplus:continue
        s=r['snapshot']['summary'];output.append({'id':r['id'],'label':r['snapshot'].get('closure_label') or r['id'],'day':r['accounting_day'].isoformat(),'review_id':r['review_id'],'settlement_revision':event['revision'] if event else None,'driver':r['driver_name'],'driver_id':r['user_id'],'orders':s.get('completed_orders',0),'cash':s.get('cash_collected_halalas',0),'card':s.get('card_collected_halalas',0),'total':s.get('net_collections_halalas',0),'shortage':shortage,'surplus':surplus,'approved_shortage':shortage if r['review_id'] else 0,'review':('معتمد / Reviewed' if r['review_id'] else 'بانتظار المحاسبة / Pending accounting'),'notes':r['review_note'] or sub.get('notes','')})
    return output


def complimentary_report(c,u,ds,de,lo,hi,bids,bs,driver_id,product_id,lang):
    from .complimentary import accounting_values
    if u['role'] not in {'owner','admin'}:
        fail('ACCOUNTING_FORBIDDEN','التفاصيل المالية للطلبات المجانية متاحة للمحاسبة فقط.',403)
    en=lang=='en'
    rows=c.execute("""SELECT o.*,b.name branch_name,creator.display_name creator_name,approver.display_name authorized_name,
      t.driver_id,driver.display_name driver_name,e.details cancel_details,e.created_at cancelled_at
      FROM orders o JOIN branches b ON b.id=o.branch_id
      LEFT JOIN users creator ON creator.id=o.snapshot->>'created_by_staff_id'
      LEFT JOIN users approver ON approver.id=o.snapshot->'complimentary'->>'authorized_by'
      LEFT JOIN LATERAL (SELECT driver_id FROM effective_driver_tasks WHERE order_id=o.id ORDER BY created_at DESC,id DESC LIMIT 1) t ON true
      LEFT JOIN users driver ON driver.id=t.driver_id
      LEFT JOIN LATERAL (SELECT details,created_at FROM order_events WHERE order_id=o.id
         AND event_type IN ('preparation.cancelled','task.cancelled') ORDER BY created_at DESC,id DESC LIMIT 1) e ON true
      WHERE o.brand_id=%s AND o.branch_id=ANY(%s)
        AND (o.snapshot ? 'complimentary' OR o.total_halalas=0 OR o.preparation_status IN ('cancelled','rejected') OR o.delivery_status='cancelled')
        AND ((o.created_at>=%s AND o.created_at<%s) OR (e.created_at>=%s AND e.created_at<%s))
      ORDER BY o.created_at DESC,o.id""",(u['brand_id'],bids,lo,hi,lo,hi)).fetchall()
    output=[]
    for o in rows:
        if driver_id and o['driver_id']!=driver_id:continue
        if product_id and not any(i.get('product_id')==product_id for i in o['snapshot'].get('items',[])):continue
        output.append(dict(day=opday(o['created_at']),label=str(o['snapshot'].get('order_reference') or o['order_no']),
            branch=o['branch_name'],driver=o['driver_name'] or '—',**accounting_values(o,lang),
            authorized_name=o.get('authorized_name'),
            actor=o['creator_name'] or (o['cancel_details'] or {}).get('actor_name','—'),
            action=o['delivery_status'] if o['preparation_status'] not in ('cancelled','rejected') else o['preparation_status'],
            notes=' / '.join(str(i['quantity'])+' × '+i['name'] for i in o['snapshot'].get('items',[]))))
    if not driver_id and not product_id:
        reprints=c.execute("""SELECT j.*,o.order_no,o.snapshot,u.display_name actor_name,b.name branch_name
          FROM branch_print_jobs j JOIN orders o ON o.id=j.order_id JOIN users u ON u.id=j.requested_by JOIN branches b ON b.id=j.branch_id
          WHERE j.brand_id=%s AND j.branch_id=ANY(%s) AND o.branch_id=ANY(%s)
          AND j.created_at>=%s AND j.created_at<%s AND length(trim(j.reprint_reason))>0 ORDER BY j.created_at DESC""",(u['brand_id'],bids,bids,lo,hi)).fetchall()
        for p in reprints:
            output.append(dict(day=opday(p['created_at']),label=str(p['snapshot'].get('order_reference') or p['order_no']),
                branch=p['branch_name'],driver='—',kind='Reprint' if en else 'إعادة طباعة',amount=0,delivery_value=0,payable=0,
                reason=p['reprint_reason'],actor=p['actor_name'],action=p['status'],notes='No new order or charge' if en else 'بدون طلب أو مبلغ إضافي'))
    return safe({'rows':output,'group':'complimentary','branches':bs,'period':{'start':ds,'end':de,'timezone':'Asia/Riyadh'},
        'definitions':'Historical item and delivery reference values are separate from net payable, not sales or actual product costs. Missing reasons or values require review; no current-menu repricing. Reprints add no order or charge.' if en else 'قيمة الأصناف والتوصيل المرجعية وقت الطلب منفصلة عن الصافي المطلوب؛ ليست مبيعات أو تكلفة الأصناف الفعلية. السبب أو القيمة غير الموثقة تحتاج مراجعة، دون تسعير من المنيو الحالي. إعادة الطباعة لا تضيف طلبًا أو مبلغًا.',
        'generated_at':datetime.now(TZ)})

@router.get('/options')
def options(user=Depends(case_access)):
    from . import order_financial_treatments,manual_bank_matching
    with db.tx() as c:
        bs=branches(c,user);bids={b['id'] for b in bs}
        people=c.execute("SELECT id,display_name,role,branch_ids,vehicle FROM users WHERE brand_id=%s AND role IN ('driver','delivery_manager') ORDER BY display_name",(user['brand_id'],)).fetchall()
        return {'source_treatments_enabled':order_financial_treatments.enabled(),'bank_matching_enabled':manual_bank_matching.enabled(),'branches':bs,'people':[p for p in people if set(p['branch_ids'])&bids],'products':c.execute('SELECT id,name FROM products WHERE brand_id=%s ORDER BY name',(user['brand_id'],)).fetchall(),'today':service_hours.delivery_operational_date(),'can_review':auth.has_permission(user,REVIEW),'can_report':auth.has_permission(user,READ),'can_follow':can_follow(c,user),'categories':KINDS,'states':STATES,'responsibilities':RESP,'manager_followup':(c.execute('SELECT settings FROM app_settings WHERE brand_id=%s',(user['brand_id'],)).fetchone() or {}).get('settings',{}).get('accounting_manager_followup',True)}

Group=Literal['daily','branch','items','driver','driver_daily','driver_incentives','driver_incentive_details','deficits','actions','complimentary','driver_statement']
@router.get('/reports')
def reports(start:str='',end:str='',branch_ids:str='',driver_id:str='',product_id:str='',group:Group='daily',lang:Literal['ar','en']='ar',format:Literal['json','pdf','xlsx']='json',driver_ids:str='',variance:Literal['all','shortage','shortage_any','pending','outstanding']='all',user=Depends(access)):
    with db.tx() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        data=build(c,user,start,end,branch_ids,driver_id,product_id,group,lang)
        if driver_ids or variance!='all':
            if group!='driver_statement':fail('STATEMENT_FILTER','اختيار عدة سائقين والعجز متاح في كشف السائق.')
            from .accounting_statements import filter_statement
            data=filter_statement(data,driver_ids,variance)
    return export(data,format,lang)

def export(data,format,lang):
    if format=='json':
        from .accounting_export import contract
        return contract(data,lang)
    from .accounting_export import render
    return Response(render(data,format,lang),media_type='application/pdf' if format=='pdf' else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':f'attachment; filename="accounting-{data["group"]}.{format}"','Cache-Control':'no-store'})

class Note(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    note:str=Field(min_length=3,max_length=2000)

@router.post('/reviews/{report_id}')
def review(report_id:str,body:Note,request:Request,user=Depends(auth.require_permission(REVIEW))):
    with db.tx() as c:
        r=c.execute("SELECT * FROM closure_reports WHERE id=%s AND brand_id=%s AND kind='driver' FOR UPDATE",(report_id,user['brand_id'])).fetchone()
        if not r or ((user['role']!='owner' or user.get('home_brand_id')) and not set(r['branch_ids'])<=set(user.get('branch_ids',[]))):fail('REPORT_SCOPE','التقفيلة غير متاحة.',404)
        if c.execute('SELECT 1 FROM driver_accounting_settlements WHERE report_id=%s',(report_id,)).fetchone():
            fail('USE_VARIANCE_CONFIRMATION','اعتمد فرق التسوية من إجراء تأكيد العجز أو الفائض بعد مراجعة التحصيل.',409)
        from .order_financial_cases import guard_financial_closure
        guard_financial_closure(c,shift_id=r['shift_id'])
        def perform():
            if c.execute('SELECT 1 FROM accounting_reviews WHERE report_id=%s',(report_id,)).fetchone():fail('ALREADY_REVIEWED','تم اعتماد المراجعة سابقًا.',409)
            row=c.execute('INSERT INTO accounting_reviews(id,brand_id,report_id,reviewer_id,note) VALUES(%s,%s,%s,%s,%s) RETURNING *',(db.new_id('acr_'),user['brand_id'],report_id,user['id'],body.note)).fetchone()
            db.audit(c,user['id'],'accounting.review','report',report_id,{'note':body.note,'no_payroll_deduction':True});return safe(row)
        return db.idempotent(c,user['id'],request.headers.get('Idempotency-Key'),'accounting.review:'+report_id,body.model_dump(),perform)

def can_follow(c,u):
    settings=c.execute('SELECT settings FROM app_settings WHERE brand_id=%s',(u['brand_id'],)).fetchone()
    manager_default=(settings or {}).get('settings',{}).get('accounting_manager_followup',True)
    return auth.has_permission(u,FOLLOW) and (u['role']!='delivery_manager' or manager_default)

def case_row(c,u,identifier,lock=False):
    row=c.execute('SELECT * FROM accounting_cases WHERE id=%s AND brand_id=%s'+(' FOR UPDATE' if lock else ''),(identifier,u['brand_id'])).fetchone()
    if not row or row['branch_id'] not in [b['id'] for b in branches(c,u)]:fail('CASE_SCOPE','الملاحظة غير متاحة.',404)
    if u['role']=='delivery_manager' and not can_follow(c,u):fail('FOLLOW_FORBIDDEN','صلاحية المتابعة مسحوبة.',403)
    return row

class CaseBody(Note):
    branch_id:str
    subject_id:str
    order_id:str|None=None
    vehicle_report_id:str|None=None
    category:Literal['order','traffic','fault','damage','other']
    occurred_on:date
    vehicle_plate:str=Field(default='',max_length=40)
    amount_halalas:StrictInt=Field(default=0,ge=0,le=100000000)

@router.post('/cases')
def create_case(body:CaseBody,request:Request,user=Depends(auth.require_permission(REVIEW))):
    with db.tx() as c:
        bids=[x['id'] for x in branches(c,user,body.branch_id)];p=person(c,user,body.subject_id,bids)
        if body.occurred_on>datetime.now(TZ).date():fail('DATE_INVALID','تاريخ الواقعة لا يكون في المستقبل.')
        if body.order_id and not c.execute('SELECT 1 FROM orders WHERE id=%s AND brand_id=%s AND branch_id=%s',(body.order_id,user['brand_id'],body.branch_id)).fetchone():fail('ORDER_SCOPE','الطلب خارج النطاق.',404)
        if body.vehicle_report_id and not c.execute('SELECT 1 FROM vehicle_reports WHERE id=%s AND brand_id=%s AND branch_id=%s AND driver_id=%s',(body.vehicle_report_id,user['brand_id'],body.branch_id,p['id'])).fetchone():fail('VEHICLE_SCOPE','بلاغ المركبة خارج النطاق.',404)
        def perform():
            row=c.execute('INSERT INTO accounting_cases(id,brand_id,branch_id,subject_id,order_id,vehicle_report_id,category,occurred_on,vehicle_plate,description,amount_halalas,created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *',(db.new_id('acc_'),user['brand_id'],body.branch_id,body.subject_id,body.order_id,body.vehicle_report_id,body.category,body.occurred_on,body.vehicle_plate,body.note,body.amount_halalas,user['id'])).fetchone()
            case_event(c,user,row,{'event':'created','note':body.note});return safe(row)
        return db.idempotent(c,user['id'],request.headers.get('Idempotency-Key'),'accounting.case.create',safe(body.model_dump()),perform)

def case_event(c,u,row,details):
    c.execute('INSERT INTO accounting_case_events(id,case_id,actor_id,details) VALUES(%s,%s,%s,%s)',(db.new_id('ace_'),row['id'],u['id'],db.json(details)))
    db.audit(c,u['id'],'accounting.case','case',row['id'],details)

class CaseUpdate(Note):
    version:StrictInt=Field(ge=1)
    status:Literal['open','in_progress','resolved']
    responsibility:Literal['pending','confirmed','not_responsible']

@router.post('/cases/{identifier}/followup')
def followup(identifier:str,body:CaseUpdate,request:Request,user=Depends(case_access)):
    with db.tx() as c:
        row=case_row(c,user,identifier,True)
        if not can_follow(c,user):fail('FOLLOW_FORBIDDEN','المتابعة لمسؤولها المخول فقط.',403)
        def perform():
            if row['version']!=body.version:fail('CASE_CHANGED','حدّث الملاحظة قبل الحفظ.',409)
            updated=c.execute('UPDATE accounting_cases SET status=%s,responsibility=%s,action=%s,version=version+1,updated_at=now() WHERE id=%s RETURNING *',(body.status,body.responsibility,body.note,identifier)).fetchone()
            case_event(c,user,row,body.model_dump());return safe(updated)
        return db.idempotent(c,user['id'],request.headers.get('Idempotency-Key'),'accounting.case.followup:'+identifier,body.model_dump(),perform)

@router.get('/cases')
def cases(start:str='',end:str='',branch_ids:str='',subject_id:str='',status:str='',category:str='',lang:Literal['ar','en']='ar',format:Literal['json','pdf','xlsx']='json',user=Depends(case_access)):
    ds,de,_,_=period(start,end)
    with db.tx() as c:
        bids=[x['id'] for x in branches(c,user,branch_ids)]
        if user['role']=='delivery_manager' and not can_follow(c,user):fail('FOLLOW_FORBIDDEN','صلاحية المتابعة مسحوبة.',403)
        rows=c.execute('SELECT a.*,u.display_name subject,b.name branch FROM accounting_cases a JOIN users u ON u.id=a.subject_id JOIN branches b ON b.id=a.branch_id WHERE a.brand_id=%s AND a.branch_id=ANY(%s) AND occurred_on BETWEEN %s AND %s ORDER BY occurred_on DESC,case_no DESC',(user['brand_id'],bids,ds,de)).fetchall()
        rows=[r for r in rows if (not subject_id or r['subject_id']==subject_id) and (not status or r['status']==status) and (not category or r['category']==category)]
        if format=='json':return safe({'rows':rows,'can_follow':can_follow(c,user)})
        values=[dict(label=str(r['case_no']),day=r['occurred_on'],branch=r['branch'],driver=r['subject'],kind=KINDS[r['category']][lang=='en'],vehicle=r['vehicle_plate'],amount=r['amount_halalas'],review=STATES[r['status']][lang=='en'],responsibility=RESP[r['responsibility']][lang=='en'],reason=r['description'],action=r['action']) for r in rows]
        return export(safe({'rows':values,'group':'cases','period':{'start':ds,'end':de},'definitions':'المبلغ تقديري وليس خصمًا أو إثبات مسؤولية. / Estimated amounts do not create deductions or establish liability.'}),format,lang)

@router.get('/cases/{identifier}')
def detail(identifier:str,user=Depends(case_access)):
    with db.tx() as c:
        row=case_row(c,user,identifier)
        events=c.execute('SELECT e.details,e.created_at,u.display_name actor FROM accounting_case_events e JOIN users u ON u.id=e.actor_id WHERE case_id=%s ORDER BY e.created_at,e.id',(identifier,)).fetchall()
        files=c.execute('SELECT id,content_type,created_at FROM accounting_case_files WHERE case_id=%s ORDER BY created_at',(identifier,)).fetchall()
        return safe({'case':row,'events':events,'files':files,'can_follow':can_follow(c,user)})

@router.post('/cases/{identifier}/files')
async def upload(identifier:str,request:Request,file:UploadFile=File(...),user=Depends(case_access)):
    import io
    from PIL import Image,ImageOps
    data=await file.read(5*1024*1024+1)
    if len(data)>5*1024*1024 or not data:fail('FILE_SIZE','الحد الأقصى 5 MB.')
    try:
        im=Image.open(io.BytesIO(data))
        if im.format not in ('JPEG','PNG','WEBP'):fail('IMAGE_INVALID','الصيغ المسموحة JPEG وPNG وWebP.')
        im.verify();im=Image.open(io.BytesIO(data))
        if im.width*im.height>25000000:fail('IMAGE_SIZE','الصورة كبيرة جدًا.')
        im=ImageOps.exif_transpose(im).convert('RGB');out=io.BytesIO();im.save(out,'JPEG',quality=90);data=out.getvalue()
    except (OSError,ValueError,Image.DecompressionBombError):fail('IMAGE_INVALID','أرفق صورة مستند بصيغة JPEG أو PNG أو WebP.')
    with db.tx() as c:
        row=case_row(c,user,identifier,True)
        if not (auth.has_permission(user,REVIEW) or can_follow(c,user)):fail('UPLOAD_FORBIDDEN','غير مخول بالإرفاق.',403)
        digest=hashlib.sha256(data).hexdigest()
        def perform():
            fid=db.new_id('acf_');c.execute('INSERT INTO accounting_case_files(id,case_id,uploader_id,content_type,data,sha256) VALUES(%s,%s,%s,%s,%s,%s)',(fid,identifier,user['id'],'image/jpeg',data,digest));case_event(c,user,row,{'event':'attachment','file_id':fid});return {'id':fid}
        return db.idempotent(c,user['id'],request.headers.get('Idempotency-Key'),'accounting.file:'+identifier,{'sha256':digest},perform)

@router.get('/cases/{identifier}/files/{fid}')
def download(identifier:str,fid:str,user=Depends(case_access)):
    with db.tx() as c:
        case_row(c,user,identifier);r=c.execute('SELECT * FROM accounting_case_files WHERE id=%s AND case_id=%s',(fid,identifier)).fetchone()
        if not r:fail('FILE_NOT_FOUND','المرفق غير موجود.',404)
        return Response(bytes(r['data']),media_type=r['content_type'],headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})

class FollowSettings(BaseModel):
    enabled:bool
    reason:str=Field(min_length=3,max_length=1000)

@router.post('/followup-policy')
def policy(body:FollowSettings,user=Depends(auth.require_roles('owner'))):
    with db.tx() as c:
        auth.require_owner_step_up(c,user)
        c.execute("UPDATE app_settings SET settings=jsonb_set(settings,'{accounting_manager_followup}',%s) WHERE brand_id=%s",(db.json(body.enabled),user['brand_id']))
        db.audit(c,user['id'],'accounting.followup_policy','brand',user['brand_id'],body.model_dump());return {'enabled':body.enabled}

class MonthBody(Note):
    month:str=Field(pattern=r'^\d{4}-\d{2}$')
    branch_ids:str=''

@router.post('/months')
def close_month(body:MonthBody,request:Request,user=Depends(auth.require_permission(REVIEW))):
    try:ds=date.fromisoformat(body.month+'-01')
    except ValueError:fail('MONTH_INVALID','الشهر غير صالح.')
    de=ds.replace(day=calendar.monthrange(ds.year,ds.month)[1])
    if de>=service_hours.delivery_operational_date():fail('MONTH_OPEN','لا يقفل الشهر قبل انتهاء آخر يوم تشغيلي.',409)
    with db.tx() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        bs=branches(c,user,body.branch_ids);bids=sorted(b['id'] for b in bs);h=hashlib.sha256(','.join(bids).encode()).hexdigest()
        _,_,lo,hi=period(ds.isoformat(),de.isoformat())
        from .order_financial_cases import guard_financial_closure
        guard_financial_closure(c,brand_id=user['brand_id'],branch_ids=bids,before=hi)
        if c.execute("SELECT 1 FROM shifts WHERE brand_id=%s AND status<>'closed' AND opened_at<%s AND coalesce(submitted_at,now())>=%s AND branch_ids ?| %s",(user['brand_id'],hi,lo,bids)).fetchone():fail('OPEN_SHIFTS','توجد شفتات غير مقفلة في الشهر.',409)
        if c.execute("SELECT 1 FROM closure_reports r WHERE r.brand_id=%s AND r.kind='manager' AND r.created_at>=%s AND r.created_at<%s AND r.branch_ids ?| %s AND r.snapshot->'shift'->'submission'->>'operational_approved'='true' AND NOT EXISTS(SELECT 1 FROM manager_financial_matches m WHERE m.report_id=r.id AND m.status='matched') AND NOT EXISTS(SELECT 1 FROM driver_accounting_settlements d WHERE d.report_id=r.id AND d.stage='cash_received' AND d.balance_approved) AND NOT EXISTS(SELECT 1 FROM accounting_daily_closures a WHERE a.manager_shift_id=r.shift_id) LIMIT 1",(user['brand_id'],lo,hi,bids)).fetchone():
            fail('PENDING_MANAGER_MATCHES','ثبّت البنك والكاش لتقفيلات المدير قبل إقفال الشهر.',409)
        from .accounting_statements import source_rows,histories
        # Validate every duty in the operational period, including those
        # missing from the financial reports. Do not rewrite old snapshots.
        if c.execute("""SELECT 1 FROM shifts m
              JOIN shifts s ON s.manager_shift_id=m.id AND s.kind='driver'
              WHERE m.brand_id=%s AND m.kind='manager' AND s.branch_ids ?| %s
              AND coalesce(m.reporting_operational_date,m.delivery_operational_date,
                  (m.opened_at AT TIME ZONE 'Asia/Riyadh'-interval '4 hours')::date) BETWEEN %s AND %s
              AND (m.status<>'closed' OR s.status<>'closed' OR
                NOT EXISTS(SELECT 1 FROM closure_reports r WHERE r.shift_id=s.id AND r.kind='driver' AND r.brand_id=m.brand_id)
                OR NOT EXISTS(SELECT 1 FROM accounting_daily_closures a WHERE a.manager_shift_id=m.id AND a.brand_id=m.brand_id))
              LIMIT 1""",(user['brand_id'],bids,ds,de)).fetchone():
            fail('INCOMPLETE_DAILY_REVIEW','أكمل تقفيلات السائقين واعتماد كل شفت مدير ضمن الشهر.',409)
        driver_reports=source_rows(c,user,bids,ds,de);driver_events=histories(c,user,driver_reports)
        if any(driver_settlement_values(r['snapshot'],driver_events[r['id']][-1] if driver_events[r['id']] else None)['stage']!='cash_received' for r in driver_reports):
            fail('PENDING_SETTLEMENTS','أكمل تسويات السائقين قبل إقفال الشهر.',409)
        from .financial_integrity import require_verified
        for report in driver_reports:
            require_verified(report['snapshot'])
            entries=driver_events[report['id']]
            from .financial_treatments import reviewed_values
            values=reviewed_values(c,report,entries[-1] if entries else None,user=user)
            if not values['period_approval_allowed']:
                fail('FINANCIAL_TREATMENT_REQUIRED','يلزم إكمال المطابقة أو اعتماد معالجة مستقلة؛ الذمة المتبقية لا تصبح سدادًا.',409)
            if not values.get('overall_financially_complete'):
                fail('FINAL_EVIDENCE_PENDING','أكمل تسوية المستحقات وفروق العهدة ومطابقة البنك قبل إقفال الشهر.',409)
        for report in c.execute("SELECT * FROM closure_reports WHERE brand_id=%s AND kind='manager' AND created_at>=%s AND created_at<%s AND branch_ids ?| %s",(user['brand_id'],lo,hi,bids)).fetchall():
            require_verified(report['snapshot'])
            latest=c.execute('SELECT * FROM driver_accounting_settlements WHERE report_id=%s ORDER BY revision DESC LIMIT 1',(report['id'],)).fetchone()
            if latest:
                from .financial_treatments import reviewed_values
                if not reviewed_values(c,report,latest,user=user)['period_approval_allowed']:
                    fail('FINANCIAL_TREATMENT_REQUIRED','فرق تقفيلة المدير يحتاج معالجة مستقلة قبل إقفال الشهر.',409)
        from .driver_incentives import report_data
        entitlements=report_data(c,user,ds,de,branch_ids=bids)
        if entitlements['pending_review'] or entitlements['awaiting_approval'] or any(r['incomplete'] for r in entitlements['rows']):fail('PENDING_INCENTIVES','راجع أسباب الطلبات الملغية والمرتجعة واعتمادات الشفتات قبل إقفال الشهر.',409)
        deficits=deficit_rows(c,user,lo,hi,bids,'','ar')
        if any(r['review'].startswith('بانتظار') for r in deficits):fail('PENDING_REVIEWS','اعتمد مراجعات العجز والفائض قبل إقفال الشهر.',409)
        def perform():
            if c.execute('SELECT 1 FROM accounting_months WHERE brand_id=%s AND month=%s AND scope_hash=%s',(user['brand_id'],ds,h)).fetchone():fail('MONTH_CLOSED','هذا النطاق مقفل مسبقًا.',409)
            snapshot={g:build(c,user,ds.isoformat(),de.isoformat(),','.join(bids),group=g) for g in ('daily','branch','items','driver','driver_daily','driver_incentives','driver_incentive_details','deficits','actions','driver_statement')}
            mid=db.new_id('acm_');c.execute('INSERT INTO accounting_months(id,brand_id,month,branch_ids,scope_hash,snapshot,closed_by,reason) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',(mid,user['brand_id'],ds,db.json(bids),h,db.json(snapshot),user['id'],body.note));db.audit(c,user['id'],'accounting.month.closed','accounting_month',mid,{'month':body.month,'branches':bids,'reason':body.note});return {'id':mid}
        return db.idempotent(c,user['id'],request.headers.get('Idempotency-Key'),'accounting.month',body.model_dump(),perform)

@router.get('/months')
def months(user=Depends(access)):
    with db.tx() as c:
        bids={b['id'] for b in branches(c,user)}
        return safe({'rows':[r for r in c.execute('SELECT id,month,branch_ids,reason,created_at FROM accounting_months WHERE brand_id=%s ORDER BY month DESC',(user['brand_id'],)).fetchall() if set(r['branch_ids'])<=bids]})

@router.get('/months/{identifier}')
def month(identifier:str,group:Group='driver_daily',driver_id:str='',format:Literal['json','pdf','xlsx']='json',lang:Literal['ar','en']='ar',driver_ids:str='',variance:Literal['all','shortage','shortage_any','pending','outstanding']='all',user=Depends(access)):
    with db.tx() as c:
        r=c.execute('SELECT * FROM accounting_months WHERE id=%s AND brand_id=%s',(identifier,user['brand_id'])).fetchone()
        if not r or not set(r['branch_ids'])<={b['id'] for b in branches(c,user)}:fail('MONTH_SCOPE','الكشف غير متاح.',404)
        if group not in r['snapshot']:fail('SNAPSHOT_GROUP_UNAVAILABLE','هذا التقرير غير موجود في الكشف التاريخي المقفل.',409)
        data=r['snapshot'][group];data['frozen']=True;data['closed_at']=r['created_at'].isoformat()
        if driver_id and group=='driver_statement':
            for key in ('rows','drivers','settlements','adjustment_history','incidents'):
                data[key]=[row for row in data.get(key,[]) if row['driver_id']==driver_id]
        if driver_ids or variance!='all':
            if group!='driver_statement':fail('STATEMENT_FILTER','اختيار عدة سائقين والعجز متاح في كشف السائق.')
            from .accounting_statements import filter_statement
            data=filter_statement(data,driver_ids,variance)
        return export(data,format,lang)


class FinancialMatch(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    bank_halalas:StrictInt=Field(ge=0,le=100000000000)
    cash_halalas:StrictInt=Field(ge=0,le=100000000000)
    bank_reference:str=Field(min_length=1,max_length=200)
    cash_reference:str=Field(min_length=1,max_length=200)
    note:str=Field(default='',max_length=2000)
    expected_revision:StrictInt=Field(ge=0)


def matching_expected(snapshot):
    summary=snapshot.get('summary') or {}
    submission=summary.get('submission') or (snapshot.get('shift') or {}).get('submission') or {}
    return (int(summary.get('card_collected_halalas') or 0)-int(summary.get('card_refunded_halalas') or 0),
            int(submission.get('handover_halalas',0)))


def matching_report_scope(user,row):
    if not row or row['brand_id']!=user['brand_id'] or row['kind']!='manager':
        fail('REPORT_SCOPE','التقفيلة غير متاحة.',404)
    if (user['role']!='owner' or user.get('home_brand_id')) and not set(row['branch_ids'])<=set(user.get('branch_ids',[])):
        fail('REPORT_SCOPE','التقفيلة غير متاحة.',404)
    if row['user_id']==user['id']:fail('SELF_MATCH','المطابقة المالية من حساب محاسب مستقل.',403)


@router.get('/manager-closures')
def manager_closures(user=Depends(access)):
    with db.tx() as c:
        rows=c.execute("""SELECT r.id,r.brand_id,r.branch_ids,r.user_id,r.kind,r.snapshot,r.created_at,
          u.display_name manager_name,m.revision,m.status financial_status,m.bank_halalas,m.cash_halalas,
          m.bank_reference,m.cash_reference,m.note,m.created_at matched_at,s.reporting_operational_date accounting_day
          FROM closure_reports r JOIN users u ON u.id=r.user_id JOIN shifts s ON s.id=r.shift_id
          LEFT JOIN LATERAL (SELECT * FROM manager_financial_matches WHERE report_id=r.id ORDER BY revision DESC LIMIT 1) m ON true
          WHERE r.brand_id=%s AND r.kind='manager'
          ORDER BY CASE WHEN m.status='matched' THEN 1 ELSE 0 END,r.created_at DESC LIMIT 500""",(user['brand_id'],)).fetchall()
        result=[]
        for r in rows:
            if (user['role']!='owner' or user.get('home_brand_id')) and not set(r['branch_ids'])<=set(user.get('branch_ids',[])):continue
            snap=r.pop('snapshot');bank,cash=matching_expected(snap)
            r.update(expected_bank_halalas=bank,expected_cash_halalas=cash,
                     label=snap.get('closure_label') or snap.get('shift',{}).get('closure_label') or snap.get('reference') or r['id'],day=r['accounting_day'] or snap.get('operational_date'),original_operational_date=snap.get('operational_date'),revision=r['revision'] or 0)
            result.append(r)
        return safe({'closures':result})


@router.post('/manager-closures/{report_id}/match')
def match_manager_closure(report_id:str,body:FinancialMatch,request:Request,user=Depends(auth.require_permission(REVIEW))):
    with db.tx() as c:
        r=c.execute("SELECT * FROM closure_reports WHERE id=%s AND brand_id=%s FOR UPDATE",(report_id,user['brand_id'])).fetchone()
        matching_report_scope(user,r)
        from .order_financial_cases import guard_financial_closure
        guard_financial_closure(c,shift_id=r['shift_id'])
        def perform():
            previous=c.execute('SELECT * FROM manager_financial_matches WHERE report_id=%s ORDER BY revision DESC LIMIT 1',(report_id,)).fetchone()
            revision=previous['revision'] if previous else 0
            if previous and previous['status']=='matched':fail('ALREADY_MATCHED','تمت المطابقة المالية سابقًا.',409)
            if revision!=body.expected_revision:fail('MATCH_CHANGED','حدثت مراجعة أحدث؛ حدّث القائمة.',409)
            from .financial_integrity import require_verified
            require_verified(r['snapshot'])
            bank,cash=matching_expected(r['snapshot'])
            matched=body.bank_halalas==bank and body.cash_halalas==cash
            if not matched and not body.note:fail('DIFFERENCE_NOTE','اكتب ملاحظة توضح فرق البنك أو الكاش.')
            row=c.execute("""INSERT INTO manager_financial_matches
              (id,report_id,brand_id,revision,expected_bank_halalas,expected_cash_halalas,bank_halalas,cash_halalas,bank_reference,cash_reference,note,status,reviewer_id)
              VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
              (db.new_id('mfm_'),report_id,user['brand_id'],revision+1,bank,cash,body.bank_halalas,body.cash_halalas,body.bank_reference,body.cash_reference,body.note,'matched' if matched else 'difference',user['id'])).fetchone()
            db.audit(c,user['id'],'accounting.manager_match','report',report_id,{'match_id':row['id'],'status':row['status'],'revision':revision+1})
            return safe(row)
        return db.idempotent(c,user['id'],request.headers.get('Idempotency-Key'),'accounting.manager_match:'+report_id,body.model_dump(),perform)


class DriverBalanceApproval(Note):
    terminal_image: str | None = Field(default=None,max_length=1400000)
    expected_revision: StrictInt = Field(ge=0)
    bank_halalas: StrictInt = Field(ge=0, le=100000000000)
    cash_due_halalas: StrictInt = Field(ge=0, le=100000000000)


class DriverCashReceipt(Note):
    expected_revision: StrictInt = Field(ge=0)
    cash_received_halalas: StrictInt = Field(ge=0, le=100000000000)
    received_on: date
    receipt_reference: str = Field(min_length=1, max_length=200)


class DriverCashReceiptCorrection(Note):
    expected_revision: StrictInt = Field(ge=1)
    cash_received_halalas: StrictInt = Field(ge=0, le=100000000000)
    confirmed: StrictBool


def driver_settlement_values(snapshot, latest=None):
    from .financial_integrity import inspect_snapshot
    integrity=inspect_snapshot(snapshot)
    sub = (snapshot.get('shift') or {}).get('submission') or {}
    summary = snapshot.get('summary') or {}
    submitted = sub.get('driver_original_submission') or sub
    net_card = int(summary.get('card_collected_halalas', 0))-int(summary.get('card_refunded_halalas', 0))
    original_bank = int(submitted.get('terminal_total_halalas', net_card) or 0)
    original_cash = int(submitted.get('handover_halalas') or 0)
    approved = bool(latest and latest.get('balance_approved',True))
    cash_due = latest['cash_due_halalas'] if latest else int(sub.get('supplemental_cash_due_halalas', sub.get('handover_halalas')) or 0)
    received = latest['cash_received_halalas'] if latest else None
    stage = ('cash_received' if approved else 'cash_pending_balance') if received is not None else ('balance_approved' if approved else 'pending_balance')
    expected_cash = int(sub.get('expected_halalas',original_cash-int(sub.get('difference_halalas',0))) or 0)-int(sub.get('retained_halalas',0) or 0)
    expected_bank = int(sub.get('expected_card_halalas',net_card if 'card_collected_halalas' in summary else original_bank) or 0)
    bank = latest['bank_halalas'] if latest else int(sub.get('terminal_total_halalas',net_card) or 0)
    cash_difference = received-expected_cash if received is not None else None
    bank_difference = bank-expected_bank if approved else None
    reconciliation_complete = approved and received is not None
    net_difference = cash_difference+bank_difference if reconciliation_complete else None
    # Net is informational: opposite cash/card differences never cancel evidence.
    has_channel_variance = bool(reconciliation_complete and (cash_difference or bank_difference))
    channels_matched = reconciliation_complete and not has_channel_variance
    return dict(integrity=integrity,financial_approval_allowed=integrity['verified'],original_bank_halalas=original_bank, original_cash_halalas=original_cash,
                original_amount_provenance=sub.get('provenance','driver_submission'),shared_declaration_id=sub.get('shared_declaration_id'),shared_receipt_id=sub.get('shared_receipt_id'),
                system_bank_halalas=expected_bank,system_cash_halalas=expected_cash,
                bank_halalas=bank,balance_approved=approved,cash_recorded=received is not None,
                cash_due_halalas=cash_due, cash_received_halalas=received,
                cash_difference_halalas=received-cash_due if received is not None else None,
                cash_variance_halalas=cash_difference,bank_difference_halalas=bank_difference,
                reconciliation_complete=reconciliation_complete,net_difference_halalas=net_difference,
                has_channel_variance=has_channel_variance,channels_matched=channels_matched,
                channel_shortage_halalas=sum(max(0,-v) for v in (cash_difference,bank_difference)) if reconciliation_complete else None,
                channel_surplus_halalas=sum(max(0,v) for v in (cash_difference,bank_difference)) if reconciliation_complete else None,
                system_total_halalas=expected_cash+expected_bank,
                actual_total_halalas=received+bank if reconciliation_complete else None,
                shortage_halalas=max(0,-net_difference) if reconciliation_complete else 0,
                surplus_halalas=max(0,net_difference) if reconciliation_complete else 0,
                pending_cash_halalas=cash_due if received is None else 0,
                stage=stage, revision=latest['revision'] if latest else 0)


def settlement_action(snapshot, previous, event):
    before=driver_settlement_values(snapshot,previous)
    after=driver_settlement_values(snapshot,event)
    if not before['cash_recorded'] and after['cash_recorded']:
        return 'cash_receipt'
    if before['cash_recorded'] and before['cash_received_halalas']!=after['cash_received_halalas']:
        return 'cash_receipt_correction'
    if any(before[key]!=after[key] for key in ('bank_halalas','cash_due_halalas')):
        return 'correction'
    return 'approval'


def variance_confirmation(c, report_id, revision):
    return c.execute("""SELECT a.*,u.display_name actor_name FROM audit_events a JOIN users u ON u.id=a.actor_id
      WHERE a.action='accounting.variance_confirmed' AND a.entity_type='report' AND a.entity_id=%s
      AND a.details->>'settlement_revision'=%s ORDER BY a.created_at,a.id LIMIT 1""",
      (report_id,str(revision))).fetchone()


def driver_settlement_scope(c, user, report_id, *, lock=True):
    # Writers serialize on the parent; reading ticket history only needs the same scope checks.
    query = "SELECT * FROM closure_reports WHERE id=%s AND brand_id=%s AND kind IN ('driver','manager')"
    row = c.execute(query + (" FOR UPDATE" if lock else ""),
                    (report_id, user['brand_id'])).fetchone()
    if not row or ((user['role'] != 'owner' or user.get('home_brand_id')) and not set(row['branch_ids']) <= set(user.get('branch_ids', []))):
        fail('REPORT_SCOPE', 'التقفيلة غير متاحة.', 404)
    if row['user_id'] == user['id']:
        fail('SELF_SETTLEMENT', 'اعتماد التسوية من حساب محاسب مستقل.', 403)
    if row['kind']=='driver':
        shift = c.execute('SELECT manager_shift_id FROM shifts WHERE id=%s', (row['shift_id'],)).fetchone()
        manager = c.execute("SELECT id FROM shifts WHERE id=%s AND kind='manager' AND (status='closed' OR to_jsonb(shifts)->>'staffing_ended_at' IS NOT NULL)",
                            (shift['manager_shift_id'],)).fetchone()
        if not manager:
            fail('MANAGER_CLOSURE_REQUIRED', 'تنتقل الموازنة للمحاسب بعد إنهاء مناوبة مدير التوصيل تشغيليًا.', 409)
    return row


@router.get('/driver-settlements/{report_id}/print')
def settlement_original_report(report_id:str,user=Depends(access)):
    with db.tx() as c:
        row=driver_settlement_scope(c,user,report_id)
        from .reporting import make_v5_print_html, corrected_snapshot
        return Response(make_v5_print_html(corrected_snapshot(c,row['snapshot'])),media_type='text/html',headers={'Cache-Control':'no-store'})


@router.get('/driver-settlements')
def driver_settlements(kind:Literal['driver','manager']='driver',user=Depends(access)):
    with db.tx() as c:
        # No date restriction: cash from an older operational day remains visible.
        rows = c.execute("""SELECT r.*,u.display_name driver_name,
          s.manager_shift_id,manager_user.display_name manager_name,
          coalesce(manager.reporting_operational_date,s.reporting_operational_date,s.delivery_operational_date,(s.opened_at AT TIME ZONE 'Asia/Riyadh'-interval '4 hours')::date) accounting_day
          FROM closure_reports r JOIN users u ON u.id=r.user_id JOIN shifts s ON s.id=r.shift_id
          LEFT JOIN shifts manager ON manager.id=s.manager_shift_id
          LEFT JOIN users manager_user ON manager_user.id=manager.user_id
          WHERE r.brand_id=%s AND r.kind=%s AND (r.kind='manager' OR manager.status='closed' OR to_jsonb(manager)->>'staffing_ended_at' IS NOT NULL)
          ORDER BY r.created_at DESC,r.id""", (user['brand_id'],kind)).fetchall()
        events = c.execute("""SELECT e.*,u.display_name actor_name FROM driver_accounting_settlements e
          JOIN users u ON u.id=e.actor_id WHERE e.brand_id=%s ORDER BY e.report_id,e.revision""", (user['brand_id'],)).fetchall()
        history = defaultdict(list)
        for event in events: history[event['report_id']].append(event)
        result = []
        for row in rows:
            if (user['role'] != 'owner' or user.get('home_brand_id')) and not set(row['branch_ids']) <= set(user.get('branch_ids', [])): continue
            changes = history[row['id']]
            changes=[dict(event,action_type=settlement_action(row['snapshot'],changes[index-1] if index else None,event))
                     for index,event in enumerate(changes)]
            latest = changes[-1] if changes else None
            if row['kind']=='manager' and not latest:
                legacy=c.execute("SELECT * FROM manager_financial_matches WHERE report_id=%s AND status='matched' ORDER BY revision DESC LIMIT 1",(row['id'],)).fetchone()
                if legacy:
                    latest=dict(stage='cash_received',revision=0,bank_halalas=legacy['bank_halalas'],cash_due_halalas=legacy['expected_cash_halalas'],cash_received_halalas=legacy['cash_halalas'],received_on=legacy['created_at'].date())
            approved = next((e for e in changes if e['stage'] == 'balance_approved'), None)
            from .catalog import normalize_city
            local = any(normalize_city(b['city']) == 'حفر الباطن' for b in c.execute(
                'SELECT city FROM branches WHERE id=ANY(%s)', (row['branch_ids'],)).fetchall())
            due_on = row['accounting_day'] + timedelta(days=1) if local else None
            from .financial_treatments import reviewed_values
            values=reviewed_values(c,row,latest,user=user)
            confirmation=variance_confirmation(c,row['id'],values['revision'])
            variance_pending=bool(values['has_channel_variance'] and not values['period_approval_allowed'])
            result.append(dict(id=row['id'], user_id=row['user_id'], driver_name=row['driver_name'],kind=row['kind'],
                branch_ids=row['branch_ids'], day=row['accounting_day'],manager_shift_id=row['manager_shift_id'],manager_name=row['manager_name'],
                label=row['snapshot'].get('closure_label') or row['id'],
                due_on=due_on, overdue=bool(due_on and datetime.now(TZ).date()>due_on and driver_settlement_values(row['snapshot'],latest)['stage']!='cash_received'),
                waiting_days=max(0, (datetime.now(TZ).date()-approved['created_at'].astimezone(TZ).date()).days) if approved and not latest.get('received_on') else 0,
                history=changes,variance_confirmation=confirmation,variance_pending=variance_pending,
                cash_correction_requests=cash_correction_requests(c,user,row['id']) if row['kind']=='driver' and row['user_id']!=user['id'] else [],
                can_request_cash_correction=can_request_cash_correction(c,user,row['id']), **values))
        result.sort(key=lambda r: r['stage'] == 'cash_received')
        return safe({'settlements': result})


def verify_count_confirmation(c, row, previous, body, receipt):
    """A generated audit note is valid only for this driver's unique, unchanged count."""
    prefix = 'تأكيد مطابق للجرد · '
    if not body.note.startswith(prefix):
        return
    values = driver_settlement_values(row['snapshot'], previous)
    bags = c.execute("""SELECT b.driver_id,b.declared_cash_halalas,b.declared_card_halalas,
        n.id,n.created_at,n.received_cash_halalas,n.card_halalas,r.received_halalas AS custody_cash
        FROM central_workday_legs leg JOIN driver_cash_bags b ON b.workday_id=leg.workday_id
        LEFT JOIN driver_cash_bag_counts n ON n.bag_id=b.id
        LEFT JOIN shared_driver_closure_receipts r ON r.declaration_id=b.declaration_id
        WHERE leg.shift_id=%s AND NOT EXISTS (SELECT 1 FROM shared_driver_closure_returns t
          WHERE t.declaration_id=b.declaration_id)
        AND NOT EXISTS (SELECT 1 FROM central_workday_legs other
          WHERE other.workday_id=leg.workday_id AND other.shift_id<>leg.shift_id)""",
        (row['shift_id'],)).fetchall()
    bag = bags[0] if len(bags)==1 else None
    if (row['kind']!='driver' or not bag or not bag['id'] or bag['driver_id']!=row['user_id']
            or body.note!=prefix+str(bag['id']) or values['cash_recorded']
            or values['balance_approved']!=receipt
            or not (bag['received_cash_halalas']==bag['declared_cash_halalas']==values['cash_due_halalas']==values['system_cash_halalas'])
            or not (bag['card_halalas']==bag['declared_card_halalas']==values['bank_halalas']==values['system_bank_halalas'])
            or bag['custody_cash'] not in (None,bag['received_cash_halalas'])
            or (receipt and (body.cash_received_halalas!=bag['received_cash_halalas']
                or body.receipt_reference!=str(bag['id']) or body.received_on!=bag['created_at'].astimezone(TZ).date()))
            or (not receipt and (body.bank_halalas!=bag['card_halalas'] or body.cash_due_halalas!=bag['received_cash_halalas']))):
        fail('COUNT_CONFIRMATION_CHANGED','تعذر تأكيد التطابق. حدّث الشفت وراجع الجرد واكتب سبب أي فرق.',409)


def save_driver_settlement(c, user, report_id, body, receipt=False):
    row = driver_settlement_scope(c, user, report_id)
    from .cash_bag_custody import require_report_receipt
    require_report_receipt(c,row)
    if not receipt:
        from .financial_integrity import require_verified
        require_verified(row['snapshot'])
    if row['kind']=='manager' and c.execute("SELECT 1 FROM manager_financial_matches WHERE report_id=%s AND status='matched'",(report_id,)).fetchone():
        fail('SETTLEMENT_FINAL','التقفيلة معتمدة ماليًا مسبقًا.',409)
    previous = c.execute('SELECT * FROM driver_accounting_settlements WHERE report_id=%s ORDER BY revision DESC LIMIT 1', (report_id,)).fetchone()
    revision = previous['revision'] if previous else 0
    from .financial_treatments import approved as approved_treatment
    if approved_treatment(c,report_id,revision):
        fail('SETTLEMENT_FINAL','المعالجة مستقلة ومعتمدة؛ أي تغيير لاحق يحتاج معالجة جديدة مرتبطة بالأصل.',409)
    if previous and previous['cash_received_halalas'] is not None and previous.get('balance_approved',True):
        prior_values=driver_settlement_values(row['snapshot'],previous)
        manager_shift_id=(row['shift_id'] if row['kind']=='manager' else
            c.execute('SELECT manager_shift_id FROM shifts WHERE id=%s',(row['shift_id'],)).fetchone()['manager_shift_id'])
        day_approved=c.execute('SELECT 1 FROM accounting_daily_closures WHERE manager_shift_id=%s',(manager_shift_id,)).fetchone()
        # The counted receipt is fixed. Only a still-unconfirmed discrepancy can
        # have its reviewed bank/cash-due values corrected before day approval.
        if (receipt or not prior_values['has_channel_variance'] or day_approved
                or variance_confirmation(c,report_id,previous['revision'])
        or approved_treatment(c,report_id,previous['revision'])):
            fail('SETTLEMENT_FINAL', 'تم اعتماد استلام الكاش والتسوية نهائيًا.', 409)
    if revision != body.expected_revision: fail('SETTLEMENT_CHANGED', 'حدثت مراجعة أحدث؛ حدّث القائمة.', 409)
    verify_count_confirmation(c,row,previous,body,receipt)
    if receipt:
        if previous and previous['cash_received_halalas'] is not None:fail('CASH_ALREADY_RECEIVED','تم تسجيل استلام الكاش سابقًا.',409)
        # Actual receipt date is independent of operational day and approval time.
        shift = c.execute('SELECT opened_at FROM shifts WHERE id=%s', (row['shift_id'],)).fetchone()
        if body.received_on > datetime.now(TZ).date() or body.received_on < shift['opened_at'].astimezone(TZ).date():
            fail('RECEIPT_DATE', 'تاريخ الاستلام يجب أن يكون بين بداية الشفت واليوم.')
        values=driver_settlement_values(row['snapshot'],previous)
        bank, due = values['bank_halalas'], values['cash_due_halalas']
    else: bank, due = body.bank_halalas, body.cash_due_halalas
    approved=bool(not receipt or previous and previous.get('balance_approved',True))
    received=body.cash_received_halalas if receipt else previous['cash_received_halalas'] if previous else None
    received_on=body.received_on if receipt else previous['received_on'] if previous else None
    reference=body.receipt_reference if receipt else previous['receipt_reference'] if previous else None
    event = c.execute("""INSERT INTO driver_accounting_settlements
      (id,report_id,brand_id,revision,stage,bank_halalas,cash_due_halalas,cash_received_halalas,received_on,receipt_reference,note,actor_id,balance_approved)
      VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
      (db.new_id('das_'),report_id,user['brand_id'],revision+1,'cash_received' if received is not None else 'balance_approved',
       bank,due,received,received_on,reference,body.note,user['id'],approved)).fetchone()
    action_type=settlement_action(row['snapshot'],previous,event)
    before=driver_settlement_values(row['snapshot'],previous)
    after=driver_settlement_values(row['snapshot'],event)
    db.audit(c,user['id'],'accounting.driver_settlement.'+event['stage'],'report',report_id,
             {'event_id':event['id'],'revision':event['revision'],'reason':body.note,'action_type':action_type,
              'before':before,'after':after})
    return safe(dict(event,action_type=action_type,before=before,after=after))


def terminal_slip(encoded):
    import base64, binascii, io
    from PIL import Image, ImageOps
    try:
        raw=base64.b64decode(encoded,validate=True)
        with Image.open(io.BytesIO(raw)) as im:
            if im.format not in ('JPEG','PNG','WEBP') or im.width*im.height>12000000:
                raise ValueError
            out=io.BytesIO()
            clean=ImageOps.exif_transpose(im).convert('RGB')
            clean.thumbnail((1800,1800))
            clean.info.clear()
            clean.save(out,'JPEG',quality=86)
            if out.tell()>1048576:raise ValueError
            return out.getvalue()
    except (OSError,ValueError,binascii.Error,Image.DecompressionBombError):
        fail('INVALID_SLIP','تعذر قراءة صورة الموازنة. اختر صورة أصغر وواضحة.')


@router.get('/driver-settlements/{report_id}/terminal-slip/{revision}')
def terminal_evidence(report_id:str,revision:int,user=Depends(access)):
    if not auth.has_permission(user,REVIEW):fail('ACCOUNTING_FORBIDDEN','يلزم تصريح المراجعة.',403)
    with db.tx() as c:
        driver_settlement_scope(c,user,report_id,lock=False)
        proof=c.execute('SELECT jpeg FROM accounting_terminal_evidence WHERE report_id=%s AND revision=%s AND brand_id=%s',
                        (report_id,revision,user['brand_id'])).fetchone()
        if not proof:fail('NOT_FOUND','لا يوجد مرفق.',404)
        return Response(bytes(proof['jpeg']),media_type='image/jpeg',headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})


@router.post('/driver-settlements/{report_id}/approve-balance')
def approve_driver_balance(report_id:str,body:DriverBalanceApproval,request:Request,user=Depends(access)):
    if not auth.has_permission(user, REVIEW): fail('ACCOUNTING_FORBIDDEN','صلاحية الاعتماد غير متاحة.',403)
    with db.tx() as c:
        row=driver_settlement_scope(c,user,report_id)
        from .order_financial_cases import guard_financial_closure
        guard_financial_closure(c,shift_id=row['shift_id'])
        payload=body.model_dump(exclude={'terminal_image'})
        if body.terminal_image:
            payload['slip_digest']=hashlib.sha256(body.terminal_image.encode()).hexdigest()
        def perform():
            slip=terminal_slip(body.terminal_image) if body.terminal_image else None
            event=save_driver_settlement(c,user,report_id,body)
            if slip:
                c.execute('INSERT INTO accounting_terminal_evidence(report_id,revision,brand_id,recorded_by,jpeg) VALUES (%s,%s,%s,%s,%s)',
                          (report_id,event['revision'],user['brand_id'],user['id'],slip))
            return event
        return db.idempotent(c,user['id'],request.headers.get('Idempotency-Key'),'accounting.driver_balance:'+report_id,
            payload,perform)


@router.post('/driver-settlements/{report_id}/receive-cash')
def receive_driver_cash(report_id:str,body:DriverCashReceipt,request:Request,user=Depends(access)):
    if not auth.has_permission(user, REVIEW): fail('ACCOUNTING_FORBIDDEN','صلاحية الاعتماد غير متاحة.',403)
    with db.tx() as c:
        return db.idempotent(c,user['id'],request.headers.get('Idempotency-Key'),'accounting.driver_receipt:'+report_id,
            body.model_dump(mode='json'),lambda:save_driver_settlement(c,user,report_id,body,receipt=True))


class DriverCashCorrectionRequest(Note):
    expected_revision: StrictInt = Field(ge=1)
    cash_received_halalas: StrictInt = Field(ge=0,le=100000000000)


class DriverCashCorrectionApproval(Note):
    expected_revision: StrictInt = Field(ge=1)
    confirmed: StrictBool


def cash_correction_requests(c,user,report_id):
    # Audit events are the append-only ticket ledger. Scope is checked before
    # querying so saved tickets never expose another brand or branch.
    driver_settlement_scope(c,user,report_id,lock=False)
    events=c.execute("""SELECT a.*,u.display_name actor_name FROM audit_events a
      JOIN users u ON u.id=a.actor_id WHERE a.entity_type='report' AND a.entity_id=%s
      AND a.action IN ('accounting.cash_correction.requested','accounting.cash_correction.approved','accounting.cash_correction.rejected')
      ORDER BY a.created_at,a.id""",(report_id,)).fetchall()
    latest=c.execute('SELECT revision FROM driver_accounting_settlements WHERE report_id=%s ORDER BY revision DESC LIMIT 1',(report_id,)).fetchone()
    decisions={e['details']['ticket_id']:e for e in events if e['action']!='accounting.cash_correction.requested'}
    result=[]
    for e in events:
        if e['action']!='accounting.cash_correction.requested':continue
        d=e['details'];decision=decisions.get(d['ticket_id'])
        status=('approved' if decision['action'].endswith('.approved') else 'rejected') if decision else (
            'pending' if latest and latest['revision']==d['expected_revision'] else 'stale')
        result.append(dict(id=d['ticket_id'],reference=d['reference'],status=status,report_id=report_id,
            expected_revision=d['expected_revision'],cash_received_halalas=d['cash_received_halalas'],
            previous_cash_received_halalas=d['previous_cash_received_halalas'],reason=d['reason'],
            requested_by=e['actor_id'],requester_name=e['actor_name'],created_at=e['created_at'],
            decision=dict(actor_name=decision['actor_name'],created_at=decision['created_at'],reason=decision['details']['reason']) if decision else None))
    return safe(result)


def protected_shift_months(shift):
    # A reporting correction must never reopen an already frozen original month.
    original = shift['delivery_operational_date'] or (shift['opened_at'].astimezone(TZ)-timedelta(hours=16)).date()
    corrected = shift['reporting_operational_date'] or original
    return sorted({original.replace(day=1), corrected.replace(day=1)})


def can_request_cash_correction(c,user,report_id):
    if not auth.has_permission(user,REVIEW):return False
    row=c.execute("SELECT * FROM closure_reports WHERE id=%s AND brand_id=%s AND kind='driver'",(report_id,user['brand_id'])).fetchone()
    if not row or row['user_id']==user['id'] or ((user['role']!='owner' or user.get('home_brand_id')) and not set(row['branch_ids'])<=set(user.get('branch_ids',[]))):return False
    previous=c.execute('SELECT * FROM driver_accounting_settlements WHERE report_id=%s ORDER BY revision DESC LIMIT 1',(report_id,)).fetchone()
    if not previous or not driver_settlement_values(row['snapshot'],previous)['reconciliation_complete']:return False
    if any(t['status']=='pending' for t in cash_correction_requests(c,user,report_id)):return False
    shift=c.execute('SELECT manager_shift_id,opened_at,delivery_operational_date,reporting_operational_date FROM shifts WHERE id=%s',(row['shift_id'],)).fetchone()
    months=protected_shift_months(shift)
    from .financial_treatments import approved as approved_treatment
    return not (c.execute('SELECT 1 FROM accounting_daily_closures WHERE manager_shift_id=%s',(shift['manager_shift_id'],)).fetchone()
        or c.execute('SELECT 1 FROM accounting_months WHERE brand_id=%s AND month=ANY(%s) AND branch_ids ?| %s',(user['brand_id'],months,row['branch_ids'])).fetchone()
        or variance_confirmation(c,report_id,previous['revision'])
        or approved_treatment(c,report_id,previous['revision']))


def validate_cash_correction(c,user,row,report_id,body):
    from .financial_treatments import approved as approved_treatment
    previous=c.execute('SELECT * FROM driver_accounting_settlements WHERE report_id=%s ORDER BY revision DESC LIMIT 1',(report_id,)).fetchone()
    if not previous or previous['cash_received_halalas'] is None:
        fail('CASH_NOT_RECEIVED','لم يسجل استلام الكاش لهذه التقفيلة.',409)
    if previous['revision']!=body.expected_revision:fail('SETTLEMENT_CHANGED','حدثت مراجعة أحدث؛ حدّث القائمة.',409)
    before=driver_settlement_values(row['snapshot'],previous)
    if not before['reconciliation_complete']:fail('RECONCILIATION_REQUIRED','أكمل اعتماد الموازنة قبل تصحيح الاستلام.',409)
    shift=c.execute('SELECT manager_shift_id,opened_at,delivery_operational_date,reporting_operational_date FROM shifts WHERE id=%s',(row['shift_id'],)).fetchone()
    months=protected_shift_months(shift)
    if (c.execute('SELECT 1 FROM accounting_daily_closures WHERE manager_shift_id=%s',(shift['manager_shift_id'],)).fetchone()
            or c.execute('SELECT 1 FROM accounting_months WHERE brand_id=%s AND month=ANY(%s) AND branch_ids ?| %s',
                (user['brand_id'],months,row['branch_ids'])).fetchone()
            or variance_confirmation(c,report_id,previous['revision'])
        or approved_treatment(c,report_id,previous['revision'])):
        fail('SETTLEMENT_FINAL','التقفيلة أو فرقها مثبت نهائيًا؛ لا يمكن تعديل سجل الاستلام.',409)
    # Frozen financial periods require a separate adjustment; an unfrozen
    # balanced entry may still contain a receipt typing error.
    if body.cash_received_halalas==previous['cash_received_halalas']:fail('NO_CHANGE','مبلغ الاستلام لم يتغير.',409)
    return previous,before


def apply_cash_correction(c,user,row,report_id,body,ticket):
    previous,before=validate_cash_correction(c,user,row,report_id,body)
    event=c.execute("""INSERT INTO driver_accounting_settlements
      (id,report_id,brand_id,revision,stage,bank_halalas,cash_due_halalas,cash_received_halalas,received_on,receipt_reference,note,actor_id,balance_approved)
      VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
      (db.new_id('das_'),report_id,user['brand_id'],previous['revision']+1,'cash_received',
       previous['bank_halalas'],previous['cash_due_halalas'],body.cash_received_halalas,
       previous['received_on'],previous['receipt_reference'],body.note,user['id'],previous['balance_approved'])).fetchone()
    after=driver_settlement_values(row['snapshot'],event)
    db.audit(c,user['id'],'accounting.driver_settlement.cash_corrected','report',report_id,
        {'event_id':event['id'],'previous_event_id':previous['id'],'revision':event['revision'],
         'action_type':'cash_receipt_correction','reason':body.note,'before':before,'after':after,
         'no_cash_movement':True,'no_payroll_deduction':True,
         'ticket_id':ticket['id'],'ticket_reference':ticket['reference'],'request_reason':ticket['reason']})
    return safe(dict(event,action_type='cash_receipt_correction',before=before,after=after))


@router.post('/driver-settlements/{report_id}/correct-cash-receipt')
def correct_driver_cash_receipt(report_id:str,body:DriverCashReceiptCorrection,request:Request,user=Depends(access)):
    if user['role']!='owner':fail('OWNER_REQUIRED','تصحيح الكاش المستلم يتطلب موافقة المالك.',403)
    with db.tx() as c:driver_settlement_scope(c,user,report_id)
    fail('TICKET_REQUIRED','افتح تذكرة تصحيح الاستلام أولًا ثم اعتمدها من حساب المالك.',409)


@router.get('/driver-settlements/{report_id}/cash-correction-requests')
def list_cash_correction_requests(report_id:str,user=Depends(access)):
    with db.tx() as c:return {'requests':cash_correction_requests(c,user,report_id)}


@router.post('/driver-settlements/{report_id}/cash-correction-requests')
def request_cash_correction(report_id:str,body:DriverCashCorrectionRequest,request:Request,user=Depends(access)):
    if not auth.has_permission(user,REVIEW):fail('ACCOUNTING_FORBIDDEN','صلاحية طلب التصحيح غير متاحة.',403)
    with db.tx() as c:
        row=driver_settlement_scope(c,user,report_id)
        if row['kind']!='driver':fail('REPORT_SCOPE','التذكرة متاحة لتقفيلة السائق فقط.',404)
        def perform():
            previous,_=validate_cash_correction(c,user,row,report_id,body)
            if any(t['status']=='pending' for t in cash_correction_requests(c,user,report_id)):
                fail('TICKET_PENDING','توجد تذكرة تصحيح معلقة لهذه المراجعة.',409)
            identifier=db.new_id('ccr_');reference='CCR-'+identifier.removeprefix('ccr_')[:12].upper()
            db.audit(c,user['id'],'accounting.cash_correction.requested','report',report_id,
                dict(ticket_id=identifier,reference=reference,expected_revision=body.expected_revision,
                     cash_received_halalas=body.cash_received_halalas,previous_cash_received_halalas=previous['cash_received_halalas'],reason=body.note))
            return next(t for t in cash_correction_requests(c,user,report_id) if t['id']==identifier)
        return db.idempotent(c,user['id'],request.headers.get('Idempotency-Key'),'accounting.cash_correction.request:'+report_id,body.model_dump(),perform)


def cash_correction_ticket(c,user,report_id,identifier):
    ticket=next((t for t in cash_correction_requests(c,user,report_id) if t['id']==identifier),None)
    if not ticket:fail('TICKET_SCOPE','تذكرة التصحيح غير متاحة.',404)
    return ticket


@router.post('/driver-settlements/{report_id}/cash-correction-requests/{identifier}/approve')
def approve_cash_correction(report_id:str,identifier:str,body:DriverCashCorrectionApproval,request:Request,user=Depends(access)):
    if user['role']!='owner':fail('OWNER_REQUIRED','اعتماد تذكرة التصحيح متاح للمالك فقط.',403)
    if not body.confirmed:fail('CONFIRMATION_REQUIRED','أكد مراجعة تذكرة تصحيح الاستلام.')
    with db.tx() as c:
        row=driver_settlement_scope(c,user,report_id)
        ticket=cash_correction_ticket(c,user,report_id,identifier)
        if ticket['requested_by']==user['id']:fail('SELF_APPROVAL','اعتماد التذكرة من مالك مستقل عن مقدمها.',403)
        def perform():
            if ticket['status']!='pending':fail('TICKET_NOT_PENDING','التذكرة معتمدة أو مرفوضة أو تغيرت مراجعتها.',409)
            if body.expected_revision!=ticket['expected_revision']:fail('SETTLEMENT_CHANGED','حدثت مراجعة أحدث؛ حدّث القائمة.',409)
            correction=DriverCashReceiptCorrection(expected_revision=body.expected_revision,
                cash_received_halalas=ticket['cash_received_halalas'],confirmed=True,note=body.note)
            result=apply_cash_correction(c,user,row,report_id,correction,ticket)
            db.audit(c,user['id'],'accounting.cash_correction.approved','report',report_id,
                dict(ticket_id=identifier,reason=body.note,event_id=result['id'],revision=result['revision']))
            return dict(ticket=cash_correction_ticket(c,user,report_id,identifier),settlement=result)
        return db.idempotent(c,user['id'],request.headers.get('Idempotency-Key'),'accounting.cash_correction.approve:'+identifier,body.model_dump(),perform)


@router.post('/driver-settlements/{report_id}/cash-correction-requests/{identifier}/reject')
def reject_cash_correction(report_id:str,identifier:str,body:Note,request:Request,user=Depends(access)):
    if user['role']!='owner':fail('OWNER_REQUIRED','رفض تذكرة التصحيح متاح للمالك فقط.',403)
    with db.tx() as c:
        driver_settlement_scope(c,user,report_id)
        ticket=cash_correction_ticket(c,user,report_id,identifier)
        def perform():
            if ticket['status']!='pending':fail('TICKET_NOT_PENDING','التذكرة معتمدة أو مرفوضة أو تغيرت مراجعتها.',409)
            db.audit(c,user['id'],'accounting.cash_correction.rejected','report',report_id,dict(ticket_id=identifier,reason=body.note))
            return cash_correction_ticket(c,user,report_id,identifier)
        return db.idempotent(c,user['id'],request.headers.get('Idempotency-Key'),'accounting.cash_correction.reject:'+identifier,body.model_dump(),perform)


class DriverVarianceConfirmation(Note):
    expected_revision: StrictInt = Field(ge=1)
    confirmed: StrictBool
    action_taken: str = Field(min_length=3,max_length=1000)


@router.post('/driver-settlements/{report_id}/confirm-variance')
def confirm_driver_variance(report_id:str,body:DriverVarianceConfirmation,request:Request,user=Depends(access)):
    if not auth.has_permission(user,REVIEW):fail('ACCOUNTING_FORBIDDEN','صلاحية الاعتماد غير متاحة.',403)
    if not body.confirmed:fail('CONFIRMATION_REQUIRED','أكد مراجعة العجز أو الفائض والإجراء المتخذ.')
    with db.tx() as c:
        driver_settlement_scope(c,user,report_id)
        fail('FINANCIAL_TREATMENT_REQUIRED','الملاحظة لا تسوي الفرق؛ قدم معالجة موثقة أو ذمة بمتابع وموعد لاعتماد مستقل.',409)


@router.get('/manager-cards')
def accounting_manager_cards(offset:int=Query(0,ge=0),page_size:int=Query(20,ge=1,le=50),focus_id:str=Query('',max_length=150),user=Depends(access),start:str='',end:str=''):
    from .accounting_statements import manager_cards
    with db.tx() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        bids=[b['id'] for b in branches(c,user)]
        day_range=None
        if start or end:
            if not start or not end or focus_id:
                fail('SHIFT_RANGE','حدد بداية الفترة ونهايتها دون طلب شفت خارجها.')
            day_range=period(start,end)[:2]
        result=manager_cards(c,user,bids,page_size=page_size,offset=offset,day_range=day_range)
        if focus_id and not any(card['id']==focus_id for card in result['cards']):
            result['cards'].extend(manager_cards(c,user,bids,manager_shift_ids=[focus_id])['cards'])
        from . import multibrand
        if user['role']=='owner' and result['cards'] and multibrand.enabled():
            ids=[card['id'] for card in result['cards']]
            eligible={r['anchor_shift_id'] for r in c.execute("""SELECT w.anchor_shift_id
                FROM central_workdays w JOIN manager_vault_closures vault ON vault.workday_id=w.id
                JOIN shifts child ON child.manager_shift_id=w.anchor_shift_id
                WHERE w.anchor_shift_id=ANY(%s) AND child.kind='driver'
                  AND NOT EXISTS (SELECT 1 FROM manager_day_splits d WHERE d.source_shift_id=w.anchor_shift_id)
                GROUP BY w.anchor_shift_id
                HAVING count(DISTINCT ((child.opened_at AT TIME ZONE 'Asia/Riyadh')-interval '4 hours')::date)>1
            """,(ids,)).fetchall()}
            for card in result['cards']:
                card['can_split_manager_days']=card['id'] in eligible
        from . import cash_bags, central_operations
        if result['cards'] and central_operations.enabled() and cash_bags.accounting(user):
            by_manager = {card['id']: [] for card in result['cards']}
            for bag in cash_bags.authorized_bags(c, user, manager_ids=list(by_manager)):
                for manager_id in bag['manager_shift_ids']:
                    if manager_id in by_manager:
                        by_manager[manager_id].append(bag)
            for card in result['cards']:
                card['cash_bags'] = by_manager[card['id']]
                if any(not bag.get('count_id') or bag.get('accounting_custody_review_required')
                       for bag in card['cash_bags']):
                    card['daily_complete']=False
                    card['ready']=False
        reports={driver['id']:driver for card in result['cards'] for driver in card['drivers']}
        if reports:
            for proof in c.execute('SELECT report_id,revision FROM accounting_terminal_evidence WHERE brand_id=%s AND report_id=ANY(%s)',(user['brand_id'],list(reports))).fetchall():
                reports[proof['report_id']].setdefault('terminal_proofs',[]).append(proof['revision'])
        return result


class ManagerDaySplit(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    fingerprint:str=Field(pattern=r'^[a-f0-9]{64}$')
    reason:str=Field(min_length=5,max_length=2000,pattern=r'^[^\x00]+$')
    confirmed:StrictBool


@router.get('/manager-cards/{manager_shift_id}/day-split')
def preview_manager_day_split(manager_shift_id:str,response:Response,user=Depends(auth.require_roles('owner'))):
    from . import central_workdays as days, manager_day_split
    response.headers['Cache-Control']='no-store'
    days.require_enabled(user,REVIEW,existing_sid=manager_shift_id)
    with db.tx() as c:
        days.lock_lanes(c)
        try:preview=manager_day_split.plan(c,user,manager_shift_id)
        except ValueError as exc:raise db.error(409,'MANAGER_DAY_SPLIT_BLOCKED',
            'تعذر فصل التقفيلات بأمان. راجع السجل الأصلي والتسويات المسجلة.') from exc
        return safe({'fingerprint':preview['fingerprint'],'validation':preview['validation'],
                     'days':[{'day':day,'driver_duties':len(preview['day_membership'][day]),**totals}
                             for day,totals in preview['validation']['days'].items()]})


@router.post('/manager-cards/{manager_shift_id}/day-split')
def apply_manager_day_split(manager_shift_id:str,body:ManagerDaySplit,request:Request,user=Depends(auth.require_roles('owner'))):
    from . import central_workdays as days, manager_day_split
    if not body.confirmed:fail('CONFIRMATION_REQUIRED','أكد مراجعة بيانات الفصل.')
    days.require_enabled(user,REVIEW,existing_sid=manager_shift_id)
    with db.tx() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        days.lock_lanes(c)
        days.authorized(c,user,manager_shift_id)
        def perform():
            try:return safe(manager_day_split.apply(c,user,manager_shift_id,body.fingerprint,body.reason))
            except ValueError as exc:raise db.error(409,'MANAGER_DAY_SPLIT_STALE',
                'تغيرت بيانات التقفيلة أو أصبحت غير مؤهلة. أعد فتح المعاينة.') from exc
        return db.idempotent(c,user['id'],request.headers.get('Idempotency-Key'),
            'accounting.manager_day_split:'+manager_shift_id,body.model_dump(),perform)


@router.post('/driver-settlements/{report_id}/extend-deadline')
def extend_accounting_deadline(report_id:str,body:Note,request:Request,user=Depends(access)):
    if not auth.has_permission(user,REVIEW):fail('ACCOUNTING_FORBIDDEN','صلاحية الاعتماد غير متاحة.',403)
    from .accounting_statements import extend_deadline
    with db.tx() as c:
        return db.idempotent(c,user['id'],request.headers.get('Idempotency-Key'),'accounting.deadline:'+report_id,
            body.model_dump(),lambda:extend_deadline(c,user,report_id,body.note))


@router.post('/manager-cards/{manager_shift_id}/approve-day')
def approve_accounting_day(manager_shift_id:str,body:Note,request:Request,user=Depends(access)):
    if not auth.has_permission(user,REVIEW):fail('ACCOUNTING_FORBIDDEN','صلاحية الاعتماد غير متاحة.',403)
    from .accounting_statements import approve_day
    with db.tx() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        def perform():
            from . import cash_bags,central_operations
            if central_operations.enabled() and cash_bags.accounting(user):
                bags=cash_bags.authorized_bags(c,user,manager_ids=[manager_shift_id])
                if any(not bag.get('count_id') or bag.get('accounting_custody_review_required') for bag in bags):
                    fail('BAG_REVIEW_PENDING','استكمل جرد الأكياس ومعالجة فروق العهدة قبل الاعتماد.',409)
            return approve_day(c,user,manager_shift_id,body.note)
        return db.idempotent(c,user['id'],request.headers.get('Idempotency-Key'),'accounting.day:'+manager_shift_id,
            body.model_dump(),perform)


@router.get('/days/{identifier}')
def accounting_day_report(identifier:str,format:Literal['json','pdf','xlsx']='json',lang:Literal['ar','en']='ar',user=Depends(access)):
    with db.tx() as c:
        row=c.execute('SELECT * FROM accounting_daily_closures WHERE id=%s AND brand_id=%s',(identifier,user['brand_id'])).fetchone()
        if not row or not set(row['branch_ids'])<={b['id'] for b in branches(c,user)}:fail('DAY_SCOPE','الكشف غير متاح.',404)
        data=row['snapshot'];data.update(frozen=True,closed_at=row['created_at'].isoformat(),approved_by=row['approved_by'],approval_note=row['note'])
        return export(data,format,lang)


@router.get('/work-inbox')
def work_inbox(response: Response, user=Depends(access)):
    """All eligible shifts, without loading the full accounting cards during polling."""
    from .accounting_statements import manager_scope
    from . import manual_bank_matching
    response.headers['Cache-Control'] = 'no-store'
    with db.tx() as c:
        today = service_hours.delivery_operational_date()
        bids = [row['id'] for row in branches(c, user)]
        scope, args = manager_scope(user, bids)
        shifts = c.execute("""
            SELECT m.id, m.shift_no, u.display_name AS manager,
                coalesce(m.reporting_operational_date, m.delivery_operational_date,
                    (m.opened_at AT TIME ZONE 'Asia/Riyadh' - interval '4 hours')::date) AS day
            """ + scope + """
            AND NOT EXISTS (SELECT 1 FROM accounting_daily_closures a
                            WHERE a.brand_id=m.brand_id AND a.manager_shift_id=m.id)
            ORDER BY day, m.opened_at, m.id
        """, args).fetchall()
        bank = None
        if manual_bank_matching.enabled() and user['role'] in ('owner','admin') and auth.has_permission(user, REVIEW):
            bank = manual_bank_matching.pending_work(c, user, bids)
        incidents = c.execute("""
            SELECT id, case_no, occurred_on FROM accounting_cases
            WHERE brand_id=%s AND branch_id=ANY(%s) AND status IN ('open','in_progress')
            ORDER BY occurred_on, case_no
        """, (user['brand_id'], bids)).fetchall()
        # A month is due for branches with activity and no approved statement covering that branch.
        months = c.execute("""
            WITH active AS (
                SELECT DISTINCT date_trunc('month',coalesce(m.reporting_operational_date,
                    m.delivery_operational_date,(m.opened_at AT TIME ZONE 'Asia/Riyadh' - interval '4 hours')::date))::date AS month,
                    leg.branch_id FROM shifts m CROSS JOIN LATERAL jsonb_array_elements_text(m.branch_ids) leg(branch_id)
                WHERE m.kind='manager' AND m.brand_id=%s AND leg.branch_id=ANY(%s)
            )
            SELECT month, array_agg(branch_id ORDER BY branch_id) AS branch_ids FROM active
            WHERE month < date_trunc('month',%s::date)::date AND NOT EXISTS (
                SELECT 1 FROM accounting_months a WHERE a.brand_id=%s AND a.month=active.month
                    AND a.branch_ids ? active.branch_id)
            GROUP BY month ORDER BY month
        """, (user['brand_id'], bids, today, user['brand_id'])).fetchall() if auth.has_permission(user, REVIEW) else []
        from .accounting_statements import outstanding_work
        return safe({'today': today, 'shifts': shifts, 'bank': bank, 'incidents': incidents, 'months': months,
                     'outstanding': outstanding_work(c, user, bids)})

