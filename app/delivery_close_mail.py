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


def compose(row, docs, address):
    s = row['snapshot']
    brand, sid = row['brand_id'], row['shift_id']
    shift = s['shift']
    if (shift['brand_id'], shift['id'], shift['status'], shift['kind']) != (brand, sid, 'closed', 'manager'):
        raise ValueError('scope')
    sender = email_delivery.normalize_email(os.environ['EMAIL_FROM'])
    key = hashlib.sha256((brand+':'+sid).encode()).hexdigest()[:32]
    msg = EmailMessage()
    msg['From'], msg['To'] = sender, address
    msg['Message-ID'] = f"<delivery-close-{key}@{sender.split('@')[1]}>"
    msg['Subject'] = f"إقفال التوصيل | {BRANDS[brand]} | {s['operational_date']} | {shift.get('shift_no') or sid}"
    totals = s['summary']
    msg.set_content(f"""تقرير شفت مدير التوصيل المعتمد • {BRANDS[brand]}
تاريخ التشغيل {s['operational_date']}
من {shift.get('opened_at')} إلى {shift.get('closed_at')}
مرجع الشفت {sid}
عدد الطلبات المنفذة {totals.get('completed_orders')}
صافي التحصيل بالهللات {totals.get('net_collections_halalas')}

جميع المبالغ بالهللات. الخانة الفارغة تعني أن القيمة غير مسجلة.
تُحتسب المبيعات للصفوف المنفذة فقط. الإجمالي في صف المدير يشمل السائقين.
التحصيلات والمرتجعات حركات مستقلة. إلغاء الاختبار لا يمثل ردًا نقديًا.
ملف الفواتير يعرض المستندات المسجلة حتى الإقفال. رقم الطلب يختلف عن رقم الفاتورة.
استخدم معرف الطلب لربط الأصناف وحركات الدفع والتوصيل بالفروع.""")
    for name, data in report_files(s, docs).items():
        msg.add_attachment(data, maintype='text', subtype='csv', filename=f'{brand}-{key[:10]}-{name}.csv',
                           params={'charset':'utf-8'})
    return msg


def prepare(brand, address):
    with db.tx() as c:
        if not c.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0)) ok",
                         ('delivery-close:'+brand,)).fetchone()['ok']:
            return
        c.execute("""INSERT INTO delivery_close_mail(brand_id,shift_id,report_id)
            SELECT r.brand_id,r.shift_id,r.id FROM closure_reports r
            WHERE r.brand_id=%s AND r.kind='manager' AND r.snapshot->'shift'->>'status'='closed'
            AND r.created_at >= (SELECT applied_at FROM schema_migrations
                WHERE version='20261224_delivery_close_mail.sql')
            AND NOT EXISTS (SELECT 1 FROM delivery_close_mail m
                WHERE m.brand_id=r.brand_id AND m.shift_id=r.shift_id)
            ORDER BY r.created_at,r.id ON CONFLICT DO NOTHING""", (brand,))
        stale = c.execute("""UPDATE delivery_close_mail SET state='uncertain',updated_at=now()
            WHERE brand_id=%s AND state='sending' AND updated_at<now()-interval '10 minutes'""",(brand,))
        if stale.rowcount:
            LOG.error('delivery_close_uncertain brand=%s', brand)
        row = c.execute("""SELECT m.*,r.snapshot,r.created_at FROM delivery_close_mail m
            JOIN closure_reports r ON r.id=m.report_id AND r.brand_id=m.brand_id AND r.shift_id=m.shift_id
            JOIN brands b ON b.id=m.brand_id AND b.active
            WHERE m.brand_id=%s AND m.state='pending' AND m.due_at<=now() AND r.kind='manager'
            ORDER BY r.created_at LIMIT 1 FOR UPDATE OF m SKIP LOCKED""",(brand,)).fetchone()
        if not row:
            return
        s = row['snapshot']
        ids = {o['id'] for o in s['orders']}
        ids.update(x['order_id'] for k in ('collections','refunds') for x in s[k] if x.get('order_id'))
        docs = c.execute("""SELECT f.number,f.order_id,f.kind,f.created_at,f.original_number,
            f.document->>'tax_halalas' tax,f.document->>'total_halalas' total,
            f.document->>'discount_halalas' discount FROM fiscal_documents f
            JOIN orders o ON o.id=f.order_id WHERE o.brand_id=%s AND f.order_id=ANY(%s)
            AND f.created_at<=%s ORDER BY f.created_at,f.number""",(brand,list(ids),row['created_at'])).fetchall()
        msg = compose(row, docs, address)
        c.execute("""UPDATE delivery_close_mail SET state='sending',attempts=attempts+1,updated_at=now()
                     WHERE report_id=%s""",(row['report_id'],))
        return row['report_id'], msg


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
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPResponseException):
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
    print('delivery_close_mail',brand,state,flush=True)


async def poll_loop():
    while True:
        for brand in BRANDS:
            try:
                await asyncio.to_thread(tick,brand)
            except Exception as exc:
                LOG.error('delivery_close_failed brand=%s reason=%s',brand,type(exc).__name__)
        await asyncio.sleep(60)
