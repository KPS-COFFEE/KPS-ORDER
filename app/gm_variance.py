"""Separate, encrypted exception notices. Never change a shift, printout or settlement."""
import hashlib
import logging
from decimal import Decimal

# Pin the verified mailbox observed on the designated administrator's record.
# A rename, revoked permission, new address or ambiguous identity fails closed.
MAILBOX = '5bab75926aa4d9a7504e64df9322c67b897620500407ab471a5ef6300685af7b'
PREFIX = 'gm-variance:'


def money(v):
    return f'{Decimal(v)/100:,.2f}'


def difference(value):
    if value == 0:
        return 'متساوٍ'
    return ('عجز ' if value < 0 else 'فائض ') + money(abs(value))


def findings(action, data):
    """Return only observable discrepancies. All inputs are integer halalas."""
    if action == 'cash_bag.counted':
        cash, card = data['declared_cash_halalas'], data['declared_card_halalas']
        received = data['received_halalas'] if data['destination']=='manager_vault' else None
        counted, recorded = data['received_cash_halalas'], data['card_halalas']
        due = sum(s['expected_halalas'] + s['expected_card_halalas']
                  for s in data['expected_snapshot']) - data['retained_halalas']
        if (cash,card)==(counted,recorded) and received in (None,cash) and cash+card==due:
            return []
        rows = ['مراجعة جرد الكيس قبل الاعتماد', 'المتوقع بعد استبعاد العهدة المحتفظ بها '+money(due),
                f'إقرار السائق • كاش {money(cash)}، شبكة {money(card)} • {difference(cash+card-due)}']
        if received is not None:
            rows.append(f'استلام المدير {money(received)} • مقارنة بالإقرار {difference(received-cash)}')
        rows.append(f'جرد المحاسب • كاش {money(counted)}، شبكة {money(recorded)} • {difference(counted+recorded-due)}')
        if counted==card and recorded==cash and card!=cash:
            rows.append('انعكست خانتا الكاش والشبكة بالكامل. راجع الإدخال قبل إثبات أي فرق.')
        elif (cash,card)!=(counted,recorded):
            rows.append('تغيّر توزيع المبالغ بين الإقرار والجرد. يلزم التحقق من المستندات.')
        return rows
    if action.startswith('accounting.driver_settlement.'):
        before, after = data['before'], data['after']
        correction = action.endswith('cash_corrected') or (
            before['balance_approved'] and (before['bank_halalas'],before['cash_due_halalas']) !=
            (after['bank_halalas'],after['cash_due_halalas']))
        if not correction and not after['reconciliation_complete']:
            return []
        lines = []
        if correction:
            lines.append('تصحيح محاسبي مسجل')
            for field,label in [('bank_halalas','الشبكة'),('cash_due_halalas','الكاش المطلوب'),
                                ('cash_received_halalas','الكاش المستلم')]:
                if before[field]!=after[field] and None not in (before[field],after[field]):
                    lines.append(f'{label} من {money(before[field])} إلى {money(after[field])}')
        if after['reconciliation_complete']:
            total = after['net_difference_halalas']
            if not total and not correction:
                return []
            if not lines:
                lines.append('فرق الموازنة بعد استلام الكاش')
            lines.extend(['المطلوب '+money(after['system_total_halalas']),
                          'الشبكة المعتمدة '+money(after['bank_halalas']),
                          'الكاش المستلم '+money(after['cash_received_halalas']),
                          'فرق الإجمالي • '+difference(total)])
        return lines
    if action=='shift.submit':
        delta=data['difference_halalas']+(data.get('card_difference_halalas') or 0)
        return ['فرق أولي عند إقرار الشفت',difference(delta)] if delta else []
    delta=data['receipt_difference_halalas']
    return ['اختلاف الاستلام عن التسليم المعلن',difference(delta),
            'المستلم '+money(data['received_halalas'])] if delta else []


def recipient(c, shifts):
    from . import auth, multibrand
    candidates=c.execute("""SELECT u.* FROM users u JOIN brands b ON b.id=u.brand_id
        WHERE b.active AND u.active AND u.role='admin' AND u.brand_id='kps'
        AND u.email_verified_at IS NOT NULL AND u.display_name=%s""",('محمد عبدالسميع',)).fetchall()
    if len(candidates)!=1 or not shifts:
        return None
    user=candidates[0]
    address=(user.get('email') or '').strip().casefold()
    if hashlib.sha256(address.encode()).hexdigest()!=MAILBOX:
        return None
    for shift in shifts:
        scope=multibrand.project(c,user,shift['brand_id'])
        if (not scope or not auth.has_permission(scope,'accounting_reports')
                or not auth.has_permission(scope,'accounting_review')
                or not set(shift['branch_ids']) <= set(scope.get('branch_ids') or [])):
            return None
    return user['id'],address


def evidence(c, event):
    action, key, data = event['action'],event['entity_id'],event['details']
    if action=='cash_bag.counted':
        data=c.execute("""SELECT b.workday_id,b.declared_cash_halalas,b.declared_card_halalas,
            b.destination,d.expected_snapshot,d.retained_halalas,r.received_halalas,
            n.received_cash_halalas,n.card_halalas FROM driver_cash_bags b
            JOIN shared_driver_closure_declarations d ON d.id=b.declaration_id
            JOIN driver_cash_bag_counts n ON n.bag_id=b.id
            LEFT JOIN shared_driver_closure_receipts r ON r.declaration_id=d.id
            WHERE b.id=%s AND n.id=%s""",(key,data['count_id'])).fetchone()
        key=data['workday_id']
    query='SELECT shift_id FROM central_workday_legs WHERE workday_id=%s'
    if event['entity_type']=='report':
        query='SELECT shift_id FROM closure_reports WHERE id=%s'
    elif action=='shift.submit':
        query='SELECT id FROM shifts WHERE id=%s'
    elif action=='custody.confirm':
        query='SELECT from_shift_id FROM custody_transfers WHERE id=%s AND closure'
    lines=findings(action,data)
    if not lines:
        return [],[]
    shifts=c.execute("""SELECT s.brand_id,s.shift_no,s.kind,s.branch_ids,s.delivery_operational_date,
        u.display_name,m.shift_no manager_no FROM shifts s JOIN users u ON u.id=s.user_id
        LEFT JOIN shifts m ON m.id=s.manager_shift_id WHERE s.id IN ("""+query+
        ") AND s.kind IN ('driver','manager') ORDER BY s.brand_id",(key,)).fetchall()
    return shifts,lines


def authorized(c, mail):
    row=c.execute("""SELECT a.*,q.recipient_id FROM gm_variance_queue q
        JOIN audit_events a ON a.id=q.audit_id WHERE q.mail_id=%s""",(mail['id'],)).fetchone()
    if not row or mail['dedupe_key']!=PREFIX+row['id']:
        return False
    shifts,_=evidence(c,row)
    return recipient(c,shifts)==(row['recipient_id'],mail['recipient'])


def process_once():
    from . import db,email_delivery
    if not email_delivery.configuration()['configured']:
        return
    with db.tx() as c:
        events=c.execute("""SELECT a.* FROM gm_variance_queue q JOIN audit_events a ON a.id=q.audit_id
            WHERE q.processed_at IS NULL AND q.next_try<=now()
            ORDER BY q.next_try,q.audit_id LIMIT 20 FOR UPDATE OF q SKIP LOCKED""").fetchall()
        for event in events:
            try:
                with c.transaction():
                    shifts,lines=evidence(c,event)
                    uid=mid=None
                    if shifts:
                        uid,address=recipient(c,shifts) or (None,None)
                        if not address:
                            raise ValueError('recipient unavailable')
                        refs=[' • '.join([s['brand_id'],str(s['delivery_operational_date'] or '—'),
                              s['display_name'],'شفت '+str(s['shift_no']),
                              'شفت المدير '+str(s['manager_no'] or s['shift_no'])]) for s in shifts]
                        body={'subject':lines[0]+' | '+str(shifts[0]['shift_no']),
                              'text':'\n'.join(refs+lines+['المبالغ بالريال. للمراجعة فقط، ولا يثبت الفرق مسؤولية موظف.'])}
                        mid=email_delivery.enqueue_mail(c,brand_id='kps',recipient=address,
                            kind='manager_notification',payload=body,dedupe_key=PREFIX+event['id'])
                        if not mid:
                            raise RuntimeError('outbox unavailable')
                    c.execute('UPDATE gm_variance_queue SET processed_at=now(),recipient_id=%s,mail_id=%s WHERE audit_id=%s',
                              (uid,mid,event['id']))
            except Exception:
                logging.getLogger('kps_order').warning('variance_event_retry_pending')
                c.execute("UPDATE gm_variance_queue SET next_try=now()+interval '10 minutes' WHERE audit_id=%s",
                          (event['id'],))
