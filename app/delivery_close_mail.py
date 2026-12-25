"""One post-commit export per brand/manager shift, independent of cashier requests."""
import asyncio
import csv
import hashlib
import io
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage

from . import db, email_delivery

BRANDS = {'kps': 'كبز', 'enbishan': 'عنبيشن'}
LOG = logging.getLogger('kps_order')


def cell(v):
    if isinstance(v, str) and v.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + v
    return v


def report_files(s, docs):
    files = {}
    shift = s['shift']
    names = s.get('display_users', {})
    branches = s.get('display_branches', {})
    def table(name, header, rows):
        out = io.StringIO(newline='')
        writer = csv.writer(out)
        writer.writerow(['البراند', 'يوم التشغيل', 'شفت المدير', *header.split('|')])
        for row in rows:
            writer.writerow([cell(v) for v in (shift['brand_id'], s['operational_date'], shift['id'], *row)])
        files[name] = out.getvalue().encode('utf-8-sig')

    orders, items, movements, drivers, invoices, tasks = [], [], [], [], [], []
    for o in s['orders']:
        saved = o.get('snapshot') or {}
        bid = o.get('branch_id')
        b = branches.get(bid, {})
        orders.append([o['id'], saved.get('order_reference') or o.get('order_no'), bid,
                       b.get('branch_no'), b.get('name'), b.get('city'), o.get('created_at'),
                       o.get('completed_at'), o.get('delivery_status'), o.get('payment_status'),
                       int(bool(o.get('fulfilled_in_report'))), int(bool(o.get('test_void'))),
                       o.get('subtotal_halalas'), saved.get('discount_halalas'),
                       o.get('delivery_fee_halalas'), o.get('total_halalas')])
        for i, item in enumerate(saved.get('items') or [], 1):
            opts = []
            for unit in item.get('units') or []:
                opts.append(' / '.join(str(choice.get('name') or choice.get('code') or '')
                    for group in (unit.get('option_snapshot') or {}).values()
                    for choice in group.get('choices', [])))
            items.append([o['id'], bid, i, item.get('product_id') or item.get('source_id'),
                          item.get('name'), item.get('quantity'), item.get('line_total_halalas'),
                          ' | '.join(opts), int(bool(o.get('fulfilled_in_report')))])
    for kind in ('collections', 'refunds'):
        for r in s[kind]:
            movements.append([r['id'], r.get('order_id'), r.get('shift_id'), kind, r.get('record_kind'),
                              r.get('method'), r.get('amount_halalas'), r.get('created_at'),
                              str(r.get('line_quantities') or '')])
    for r in s.get('tasks', []):
        tasks.append([r.get('order_id'), r.get('shift_id'), r.get('driver_id'),
                      names.get(r.get('driver_id')), r.get('status'), r.get('delivered_at')])
    for r in [*s.get('driver_reports', []), dict(shift_id=shift['id'], user_id=shift['user_id'],
                                                closure=shift.get('submission'), summary=s['summary'])]:
        sub, totals = r.get('closure') or {}, r.get('summary') or {}
        drivers.append([r['shift_id'], 'مدير' if r['shift_id']==shift['id'] else 'سائق',
                        r.get('user_id'), names.get(r.get('user_id')), totals.get('completed_orders'),
                        totals.get('cash_collected_halalas'), totals.get('card_collected_halalas'),
                        totals.get('cash_refunded_halalas'), totals.get('card_refunded_halalas'),
                        totals.get('net_collections_halalas'), sub.get('expected_halalas'),
                        sub.get('counted_halalas'), sub.get('handover_halalas'), sub.get('difference_halalas'),
                        sub.get('terminal_total_halalas'), sub.get('card_difference_halalas')])
    for d in docs:
        invoices.append([d['order_id'], d['number'], d['kind'], d['created_at'], d['discount'],
                         d['tax'], d['total'], d['original_number']])
    for d in s.get('legacy_invoice_imports', []):
        invoices.append([d['order_id'], d.get('invoice_reference'), 'legacy', d.get('invoice_issued_at'),
                         None, d.get('tax_halalas'), d.get('total_halalas'), None])
    table('orders','معرف الطلب|رقم الطلب|معرف الفرع|رقم الفرع|الفرع|المدينة|الإنشاء|الإتمام|التوصيل|الدفع|منفذ|اختبار ملغى|قبل الخصم|الخصم|التوصيل بالهللات|الإجمالي', orders)
    table('items','معرف الطلب|الفرع|السطر|معرف الصنف|الصنف|الكمية|إجمالي السطر|الخيارات|منفذ',items)
    table('payments','مرجع الحركة|معرف الطلب|الشفت|الحركة|نوع السجل|طريقة الدفع|المبلغ|الوقت|كميات المرتجع',movements)
    table('tasks','معرف الطلب|الشفت|معرف السائق|السائق|الحالة|وقت التوصيل',tasks)
    table('shifts','الشفت|الدور|المعرف|الاسم|المنفذ|النقد|الشبكة|رد نقدي|رد شبكة|صافي التحصيل|المتوقع|المعدود|المسلم|فرق النقد|الجهاز|فرق الشبكة',drivers)
    table('invoices','معرف الطلب|المستند|النوع|الوقت|الخصم|الضريبة|الإجمالي|المستند الأصلي',invoices)
    return files


def receipt_data(s):
    # Use precisely the evidence already selected for this brand's email.
    from . import operating_reports as op
    manager=s['shift']
    brand=manager['brand_id']
    period=manager.get('period')
    if period not in ('morning','evening'):
        period='unknown'
    tasks={}
    for t in s['tasks']:
        if t['status']=='delivered':
            if t['order_id'] in tasks and tasks[t['order_id']]!=t['shift_id']:
                raise ValueError('ambiguous_delivery')
            tasks[t['order_id']]=t['shift_id']
    drivers={}
    for d in s['driver_reports']:
        drivers.setdefault(d['user_id'],set()).add(d['shift_id'])
    rows=[]
    branch_rows=[]
    cases=[]
    for uid,shifts in drivers.items():
        orders=[o for o in s['orders'] if o['fulfilled_in_report'] and tasks.get(o['id']) in shifts]
        branch_rows.extend((brand,o,o.get('name') or 'غير مسند') for o in orders)
        moves={k:[m for m in s[k] if m['shift_id'] in shifts] for k in ('collections','refunds')}
        snap=dict(orders=orders,**moves)
        goods=op.project_driver(manager,snap)
        network,cash=op.collection_channels(snap)
        name=s['display_users'][uid]
        cases.extend(dict(case,driver=name) for case in goods['cases'])
        rows.append(dict(name=name,period=period,closed=True,brands=goods['brands'],net=goods['net'],
                         city=' / '.join(sorted({o['city'] for o in orders if o.get('city')})) or '—',
                         network=network,cash=cash))
    summary=s['summary']
    if (len(branch_rows)!=summary['completed_orders'] or len({o['id'] for _,o,_ in branch_rows})!=len(branch_rows)
            or sum(r['net'] for r in rows)!=summary['net_collections_halalas']
            or any(sum(r[k] for r in rows)!=summary[m+'_collected_halalas']-summary[m+'_refunded_halalas']
                   for k,m in [('network','card'),('cash','cash')])):
        raise ValueError('receipt_scope')
    return dict(receipt_brand=brand,scope='shift',day=str(s['operational_date']),filename=f"delivery-{brand}-{manager['shift_no']}.pdf",
                manager=f"{BRANDS[brand]} · {manager['display_name']} · {manager['shift_no']}",
                rows=rows,driver_count=len(drivers),net=summary['net_collections_halalas'],
                branch_sales=op.branch_sales(branch_rows),cases=cases,count=len(branch_rows),
                accounting=dict(percent=0,approved=False),receipt_note=(
                'طلبات محصلة فقط دون مستندات بيع • للمراجعة' if s.get('operational_only')
                else 'تقرير علامة واحدة حسب إقفال مدير التوصيل • قنوات التحصيل تخص هذا الإقفال فقط'))


def compose(row, docs, address):
    s = row['snapshot']
    brand, sid = row['brand_id'], row['shift_id']
    shift = s['shift']
    status = shift['status']
    if status == 'submitted' and row.get('wid') and row.get('ended') and s.get('workday') == row['wid']:
        status = 'closed'  # accepted operational close, never a financial mutation
    if (shift['brand_id'], shift['id'], status, shift['kind']) != (brand, sid, 'closed', 'manager'):
        raise ValueError('scope')
    sender = email_delivery.normalize_email(os.environ['EMAIL_FROM'])
    key = hashlib.sha256((brand+':'+row.get('wid',sid)).encode()).hexdigest()[:32]
    msg = EmailMessage()
    msg['From'], msg['To'] = sender, address
    msg['Message-ID'] = f"<delivery-close-{key}@{sender.split('@')[1]}>"
    msg['Subject'] = f"إقفال التوصيل | {BRANDS[brand]} | {s['operational_date']} | {shift.get('shift_no') or sid}"
    totals = s['summary']
    msg.set_content(f"""تقرير إقفال التشغيل للتوصيل • {BRANDS[brand]}
تاريخ التشغيل {s['operational_date']}
من {shift.get('opened_at')} إلى {shift.get('closed_at')}
مرجع الإقفال {row.get('wid',sid)}
مرجع الشفت {sid}
عدد فواتير البيع {s.get('invoice_count',len(docs))}
إجمالي فواتير البيع بالهللات {s.get('invoice_total','—')}
هذا التقرير للتشغيل ولا يمثل اعتماد الجرد المالي.
عدد الطلبات المنفذة {totals.get('completed_orders')}
صافي التحصيل بالهللات {totals.get('net_collections_halalas')}

جميع المبالغ بالهللات. الخانة الفارغة تعني أن القيمة غير مسجلة.
تُحتسب المبيعات للصفوف المنفذة فقط. الإجمالي في صف المدير يشمل السائقين.
التحصيلات والمرتجعات حركات مستقلة. إلغاء الاختبار لا يمثل ردًا نقديًا.
ملف الفواتير يعرض المستندات المسجلة حتى الإقفال. رقم الطلب يختلف عن رقم الفاتورة.
استخدم معرف الطلب لربط الأصناف وحركات الدفع والتوصيل بالفروع.""")
    files = report_files(s, docs)
    if 'invoice_count' in s:
        exported = list(csv.reader(io.StringIO(files['invoices'].decode('utf-8-sig'))))[1:]
        sales = [r for r in exported if r[5] in ('invoice','legacy')]
        if len(sales)!=s['invoice_count'] or sum(int(r[9]) for r in sales)!=s['invoice_total']:
            raise ValueError('invoice_mismatch')
    if s.get('operational_only'):
        if docs or exported or s['invoice_count'] != 0 or not s['operational_total']:
            raise ValueError('invoice_mismatch')
        msg.replace_header('Subject',str(msg['Subject'])+' | طلبات محصلة للمراجعة دون مستندات بيع')
        msg.set_content(msg.get_content() + '\nتقرير تشغيلي فقط. لا توجد فواتير بيع مرتبطة. لا تعتمد الطلبات كفواتير ولا ترحلها.\n'
                        + f"إجمالي الطلبات المحصلة بالهللات {s['operational_total']}\n")
        del files['invoices']
    elif s.get('invoice_count') == 0 and not docs:
        msg.replace_header('Subject',str(msg['Subject'])+' | بدون فواتير بيع')
        del files['invoices']
    for name, data in files.items():
        msg.add_attachment(data, maintype='text', subtype='csv', filename=f'{brand}-{key[:10]}-{name}.csv',
                           params={'charset':'utf-8'})
    if s.get('driver_reports') and shift.get('shift_no') and 'workday' in s:
        try:
            from . import operating_reports as op
            report=receipt_data(s)
            pdf=op.make_pdf(report)
            msg.add_attachment(pdf,maintype='application',subtype='pdf',filename=report['filename'])
        except Exception as exc:
            # A presentation failure must never block or replay the CSV export.
            LOG.error('delivery_pdf_failed brand=%s shift=%s reason=%s',brand,shift['shift_no'],type(exc).__name__)
    return msg


# Queue references only. The existing (brand_id, shift_id) key also protects
# deliveries made by the previous release during rolling deploys.
QUEUE = """
WITH legs AS (
 SELECT w.id wid,l.brand_id,s.id sid,s.shift_no,
   coalesce(s.reporting_operational_date,s.delivery_operational_date,
      ((s.opened_at AT TIME ZONE 'Asia/Riyadh')-interval '4 hours')::date) opday,
   CASE WHEN s.status='closed' AND s.approved_by IS NOT NULL THEN s.closed_at
        WHEN s.status='submitted' AND s.staffing_ended_at IS NOT NULL
          THEN coalesce(v.created_at,receipt.created_at) END ended
 FROM central_workdays w JOIN central_workday_legs l ON l.workday_id=w.id
 JOIN shifts s ON s.id=l.shift_id AND s.brand_id=l.brand_id AND s.kind='manager'
 LEFT JOIN manager_vault_closures v ON v.workday_id=w.id
     AND v.id=s.submission->>'vault_closure_id'
 LEFT JOIN shared_manager_closure_declarations dec ON dec.workday_id=w.id
     AND dec.id=s.submission->>'shared_manager_declaration_id'
 LEFT JOIN shared_manager_closure_receipts receipt ON receipt.declaration_id=dec.id
     AND receipt.id=s.submission->>'physical_receipt_id'
 WHERE w.kind='manager'
 UNION ALL
 -- The limited morning service is explicitly outside central workdays.
 -- Its own approved shift is the entire scope; never infer a peer by date.
 SELECT 'solo:'||s.id,s.brand_id,s.id,s.shift_no,
        coalesce(s.reporting_operational_date,s.delivery_operational_date,
          ((s.opened_at AT TIME ZONE 'Asia/Riyadh')-interval '4 hours')::date),s.closed_at
 FROM shifts s WHERE s.kind='manager' AND s.status='closed' AND s.approved_by IS NOT NULL
 AND s.delivery_window_snapshot->>'period'='morning'
 AND NOT EXISTS (SELECT 1 FROM central_workday_legs l WHERE l.shift_id=s.id)
), periods AS (
 SELECT wid,max(ended) ended,max(opday) opday,max(shift_no) seq,count(*) n
 FROM legs GROUP BY wid HAVING count(*)=count(ended) AND min(opday)=max(opday)
 AND count(*)=count(DISTINCT brand_id)
), latest_joint AS (
 SELECT wid FROM periods WHERE n=2 ORDER BY opday DESC,ended DESC,seq DESC LIMIT 1
)
INSERT INTO delivery_close_mail(brand_id,shift_id,report_id)
SELECT l.brand_id,l.sid,'workday:'||l.wid||':'||l.brand_id
FROM periods p JOIN legs l USING(wid)
WHERE (p.ended >= (SELECT applied_at FROM schema_migrations
 WHERE version='20261224_delivery_close_mail.sql')
 OR (p.wid IN (SELECT wid FROM latest_joint)
     AND p.opday >= (now() AT TIME ZONE 'Asia/Riyadh')::date-2))
 AND l.brand_id IN ('kps','enbishan')
 AND NOT EXISTS (SELECT 1 FROM delivery_close_mail old
 WHERE old.brand_id=l.brand_id AND old.shift_id=l.sid)
ORDER BY l.wid,l.brand_id ON CONFLICT DO NOTHING
"""


def enqueue():
    with db.tx() as c:
        if c.execute("SELECT pg_try_advisory_xact_lock(hashtextextended('delivery-mail-workdays',0)) ok").fetchone()['ok']:
            c.execute(QUEUE)


def collect(c, row):
    brand, sid = row['brand_id'], row['shift_id']
    shifts = c.execute("""SELECT s.id,s.user_id,s.kind,s.shift_no,s.opened_at,
        s.status,s.closed_at,s.submission,s.staffing_ended_at,u.display_name,s.delivery_window_snapshot->>'period' period
        FROM shifts s JOIN users u ON u.id=s.user_id
        WHERE (s.id=%s OR (s.manager_shift_id=%s AND s.kind='driver'))
        AND s.brand_id=%s ORDER BY s.id""",(sid,sid,brand)).fetchall()
    manager = next(x for x in shifts if x['id']==sid and x['kind']=='manager')
    if any(x['status']!='closed' and not x['staffing_ended_at'] for x in shifts):
        raise ValueError('unfinished_driver')
    ids = [x['id'] for x in shifts]
    tasks = c.execute("""SELECT t.order_id,t.shift_id,t.driver_id,t.status,t.delivered_at
        FROM effective_driver_tasks t JOIN orders o ON o.id=t.order_id
        WHERE t.shift_id=ANY(%s) AND o.brand_id=%s ORDER BY t.created_at,t.id""",(ids,brand)).fetchall()
    moves = {}
    for key in ('collections','refunds'):
        sql = ("SELECT e.* FROM effective_collections e " if key=='collections'
               else "SELECT e.* FROM refunds e ")
        moves[key] = c.execute(sql+"""JOIN orders o ON o.id=e.order_id
            WHERE e.shift_id=ANY(%s) AND o.brand_id=%s ORDER BY e.created_at,e.id""",(ids,brand)).fetchall()
    fulfilled = {r['order_id'] for r in tasks if r['status']=='delivered'}
    keys = sorted({x['order_id'] for x in tasks+moves['collections']+moves['refunds']})
    orders = c.execute("""SELECT o.id,o.order_no,o.branch_id,o.created_at,o.completed_at,
        o.delivery_status,o.payment_status,o.subtotal_halalas,o.delivery_fee_halalas,
        o.total_halalas,o.snapshot,o.test_void,b.name,b.city,b.branch_no
        FROM orders o JOIN branches b ON b.id=o.branch_id AND b.brand_id=o.brand_id
        WHERE o.id=ANY(%s) AND o.brand_id=%s ORDER BY o.id""",(keys,brand)).fetchall()
    if len(orders)!=len(keys):
        raise ValueError('branch_scope')
    for o in orders:
        o['fulfilled_in_report']=o['id'] in fulfilled and not o['test_void']
    sales = [o for o in orders if o['fulfilled_in_report']]
    sale_ids = [o['id'] for o in sales]
    legacy = c.execute("""SELECT i.order_id,i.invoice_reference,i.invoice_issued_at,
        i.tax_halalas,i.total_halalas FROM legacy_invoice_imports i
        JOIN orders o ON o.id=i.order_id WHERE i.ledger_shift_id=ANY(%s)
        AND o.brand_id=%s AND i.order_id=ANY(%s)""",(ids,brand,sale_ids)).fetchall()
    docs = c.execute("""SELECT f.number,f.order_id,f.kind,f.created_at,f.original_number,
        f.document->>'tax_halalas' tax,f.document->>'total_halalas' total,
        f.document->>'discount_halalas' discount FROM fiscal_documents f
        JOIN orders o ON o.id=f.order_id WHERE o.brand_id=%s AND
        (f.order_id=ANY(%s) OR f.refund_id=ANY(%s))
        AND (f.kind='invoice' OR f.refund_id=ANY(%s) OR
        (f.refund_id IS NULL AND f.created_at<=%s))
        ORDER BY f.created_at,f.number""",(brand,sale_ids,
        [r['id'] for r in moves['refunds']],[r['id'] for r in moves['refunds']],row['ended'])).fetchall()
    operational_total = 0
    try:
        count, gross = reconcile(sales,docs,legacy)
    except ValueError as error:
        if str(error) != 'invoice_mismatch':
            raise
        LOG.warning('delivery_close_review brand=%s shift=%s sales=%s invoices=%s legacy=%s credits=%s',
                    brand,manager['shift_no'],len(sales),sum(d['kind']=='invoice' for d in docs),
                    len(legacy),sum(d['kind']=='credit_note' for d in docs))
        # No substitute documents. Only independently reconciled receipts may
        # go out as operational data when no fiscal sales exist for this shift.
        operational_total = paid_orders_only(sales,docs,legacy,moves)
        count, gross = 0, 0
    def totals(scope):
        def amount(key,method):
            return sum(r['amount_halalas'] for r in moves[key] if r['shift_id'] in scope and r['method']==method)
        cash,card = (amount('collections',m) for m in ('cash','card'))
        rc,rd = (amount('refunds',m) for m in ('cash','card'))
        return dict(completed_orders=len({t['order_id'] for t in tasks if t['shift_id'] in scope
            and t['status']=='delivered' and t['order_id'] in sale_ids}),
            cash_collected_halalas=cash,card_collected_halalas=card,
            cash_refunded_halalas=rc,card_refunded_halalas=rd,net_collections_halalas=cash+card-rc-rd)
    summary=totals(ids)
    if manager['status']=='closed':
        approved=c.execute("SELECT snapshot->'summary' totals FROM closure_reports "
            "WHERE shift_id=%s AND brand_id=%s AND kind='manager' ORDER BY created_at DESC LIMIT 1",
            (sid,brand)).fetchone()
        if not approved or any(approved['totals'].get(k)!=summary[k]
                for k in ('completed_orders','net_collections_halalas')):
            raise ValueError('collection_scope')
    if operational_total and operational_total != summary['net_collections_halalas']:
        raise ValueError('collection_scope')
    if summary['completed_orders']!=len(sales) or (not count and not operational_total and moves['collections']):
        raise ValueError('collection_scope')
    row['snapshot']=dict(shift=dict(manager,brand_id=brand,closed_at=row['ended']),
        workday=row['wid'],operational_date=str(row['opday']),summary=summary,
        operational_only=bool(operational_total),operational_total=operational_total,
        invoice_count=count,invoice_total=gross,orders=orders,tasks=tasks,
        legacy_invoice_imports=legacy,display_users={x['user_id']:x['display_name'] for x in shifts},
        display_branches={o['branch_id']:o for o in orders},
        driver_reports=[dict(shift_id=x['id'],user_id=x['user_id'],summary=totals([x['id']]),
            closure=x['submission']) for x in shifts if x['kind']=='driver'],**moves)
    return docs


def paid_orders_only(sales,docs,legacy,moves):
    if docs or legacy or not sales or moves['refunds']:
        raise ValueError('invoice_mismatch')
    expected = {}
    for o in sales:
        if (o['id'] in expected or o['total_halalas'] <= 0 or o['test_void']
                or o['payment_status'] != 'paid' or o['delivery_status'] != 'delivered'
                or o['snapshot'].get('complimentary') or not o['snapshot'].get('items')):
            raise ValueError('invoice_mismatch')
        expected[o['id']] = o['total_halalas']
    paid, seen = {}, set()
    for r in moves['collections']:
        if not r['id'] or r['id'] in seen or r['method'] not in ('cash','card') or r['amount_halalas']<=0:
            raise ValueError('collection_scope')
        seen.add(r['id'])
        paid[r['order_id']] = paid.get(r['order_id'],0) + r['amount_halalas']
    if paid != expected:
        raise ValueError('collection_scope')
    return sum(paid.values())


def reconcile(sales,docs,legacy):
    expected={o['id']:o['total_halalas'] for o in sales if not o['snapshot'].get('complimentary')}
    invoices=[(f['order_id'],int(f['total'])) for f in docs if f['kind']=='invoice']
    invoices.extend((r['order_id'],r['total_halalas']) for r in legacy)
    if len(invoices)!=len(expected) or dict(invoices)!=expected:
        raise ValueError('invoice_mismatch')
    if any(not o['snapshot'].get('items') for o in sales):
        raise ValueError('missing_items')
    return len(invoices),sum(expected.values())


def prepare(brand,address):
    with db.tx() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        stale=c.execute("""UPDATE delivery_close_mail SET state='uncertain',updated_at=now()
            WHERE brand_id=%s AND state='sending' AND updated_at<now()-interval '10 minutes'""",(brand,))
        if stale.rowcount:
            LOG.error('delivery_close_uncertain brand=%s',brand)
        row=c.execute("""SELECT m.*,coalesce(l.workday_id,'solo:'||m.shift_id) wid,s.shift_no,
            coalesce(s.reporting_operational_date,s.delivery_operational_date,
            ((s.opened_at AT TIME ZONE 'Asia/Riyadh')-interval '4 hours')::date) opday,
            coalesce(s.closed_at,s.staffing_ended_at) ended
            FROM delivery_close_mail m LEFT JOIN central_workday_legs l
            ON l.shift_id=m.shift_id AND l.brand_id=m.brand_id
            JOIN shifts s ON s.id=m.shift_id AND s.brand_id=m.brand_id
            JOIN brands b ON b.id=m.brand_id AND b.active
            WHERE m.brand_id=%s AND m.state='pending' AND m.due_at<=now()
            AND m.report_id='workday:'||coalesce(l.workday_id,'solo:'||m.shift_id)||':'||m.brand_id
            AND (l.workday_id IS NOT NULL OR (s.status='closed' AND s.approved_by IS NOT NULL
                 AND s.delivery_window_snapshot->>'period'='morning'))
            AND s.status IN ('submitted','closed')
            ORDER BY m.due_at,s.shift_no DESC LIMIT 1 FOR UPDATE OF m SKIP LOCKED""",(brand,)).fetchone()
        if not row:
            return
        try:
            docs=collect(c,row)
            msg=compose(row,docs,address)
        except (ValueError,KeyError,TypeError) as exc:
            LOG.error('delivery_close_blocked brand=%s shift=%s reason=%s',brand,row['shift_no'],
                      str(exc) if type(exc) is ValueError and str(exc) in
                      ('unfinished_driver','branch_scope','invoice_mismatch','missing_items','collection_scope') else 'invalid_data')
            c.execute("""UPDATE delivery_close_mail SET due_at=now()+interval '5 minutes',
                updated_at=now() WHERE report_id=%s""",(row['report_id'],))
            return
        c.execute("""UPDATE delivery_close_mail SET state='sending',attempts=attempts+1,updated_at=now()
                     WHERE report_id=%s""",(row['report_id'],))
        print('delivery_close_validated',brand,row['wid'],row['shift_no'],row['opday'],
              row['snapshot']['invoice_count'],row['snapshot']['invoice_total'],flush=True)
        return row['report_id'],msg


def deliver(msg):
    # Retry only failures known to precede acceptance. No blind replay after DATA.
    started = False
    accepted = False
    try:
        with smtplib.SMTP_SSL(os.environ['SMTP_HOST'],465,timeout=20,context=ssl.create_default_context()) as smtp:
            smtp.login(os.environ['SMTP_USERNAME'], os.environ['SMTP_PASSWORD'])
            started = True
            smtp.send_message(msg)
            accepted = True
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError, smtplib.SMTPSenderRefused):
        return 'accepted' if accepted else 'pending'
    except Exception:
        return 'accepted' if accepted else ('uncertain' if started else 'pending')
    return 'accepted'


def tick(brand):
    config = email_delivery.configuration()
    if not config['configured'] or config['provider']!='smtp_ssl' or os.getenv('SMTP_PORT','465')!='465':
        raise RuntimeError('delivery_close_smtp_configuration')
    address = email_delivery.normalize_email(os.environ['DELIVERY_CLOSE_EMAIL'])
    job = prepare(brand, address)
    if not job:
        return
    rid, msg = job
    state = deliver(msg)
    with db.tx() as c:
        c.execute("""UPDATE delivery_close_mail SET state=%s,updated_at=now(),
            due_at=now()+least(attempts,12)*interval '5 minutes'
            WHERE report_id=%s AND state='sending'""",(state,rid))
    if state!='accepted':
        LOG.error('delivery_close_smtp brand=%s state=%s',brand,state)
    print('delivery_close_mail',brand,state,flush=True)


async def poll_loop():
    while True:
        try:
            await asyncio.to_thread(enqueue)
        except Exception as exc:
            LOG.error('delivery_enqueue_failed reason=%s',type(exc).__name__)
        for brand in BRANDS:
            try:
                await asyncio.to_thread(tick,brand)
            except Exception as exc:
                LOG.error('delivery_close_failed brand=%s reason=%s',brand,type(exc).__name__)
        await asyncio.sleep(60)


