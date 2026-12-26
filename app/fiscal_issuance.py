"""Transactional invoice issuance with separately recorded applicability.

Phase 2 cannot be selected as an enabled mode without a real signing/reporting
implementation. This module never treats a five-tag QR as Phase 2 compliance.
"""
from datetime import datetime, timezone
from uuid import uuid4
from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from typing import Literal
from . import auth, db, fiscal

router = APIRouter(prefix='/api/fiscal')


def supported_brand(brand_id):
    if brand_id == 'kps':
        return True
    from . import multibrand
    if brand_id == 'enbishan' and multibrand.enabled():
        multibrand.isolation_guard()
        return True
    return False


def policy(conn, brand_id):
    row = conn.execute('SELECT id,decision FROM fiscal_policy_decisions WHERE brand_id=%s ORDER BY created_at DESC,id DESC LIMIT 1', (brand_id,)).fetchone()
    return row or {'id': None, 'decision': {'enabled': False, 'phase': 'unconfirmed'}}


def status(conn, brand_id):
    p = policy(conn, brand_id)
    d = p['decision']
    verified = d.get('phase') == 'phase1' and bool(d.get('evidence_reference'))
    owner_requested = d.get('issuance_mode') == 'owner_requested' and d.get('phase') == 'unconfirmed'
    enabled = supported_brand(brand_id) and d.get('enabled') is True and (verified or owner_requested)
    return {'issuance_enabled': enabled, 'official_issuance_enabled': enabled and verified, 'phase': d.get('phase', 'unconfirmed'),
            'policy_id': p['id'], 'phase2_supported': False,
            'remaining_requirements': ([] if verified else ['phase_applicability_unconfirmed']) + ([] if enabled else ['owner_activation']),
            'phase2_gaps': ['UBL_XML', 'hash_chain', 'onboarded_CSID_and_private_key',
                            'cryptographic_stamp_and_QR_tags_6_to_9', 'reporting_and_recovery']}


class PolicyDecision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    issuance_mode: Literal['verified_phase1', 'owner_requested'] = 'verified_phase1'
    enabled: StrictBool = False
    phase: Literal['unconfirmed', 'phase1', 'phase2'] = 'unconfirmed'
    evidence_reference: str = Field(default='', max_length=1000)
    reason: str = Field(min_length=1, max_length=1000)
    expected_policy_id: str | None = None


@router.get('/policy')
def read_policy(user=Depends(fiscal.owner)):
    with db.tx() as conn:
        return {**status(conn,user['brand_id']), 'decision':policy(conn,user['brand_id'])['decision']}


@router.post('/policy')
def configure(body: PolicyDecision, user=Depends(fiscal.owner), idem: str | None=Header(None, alias='Idempotency-Key')):
    if not supported_brand(user['brand_id']):
        raise db.error(403, 'FISCAL_SELLER_SCOPE', 'هذه الهوية الضريبية خاصة بكبز.')
    if not body.reason.strip():
        raise db.error(422,'FISCAL_POLICY_REASON','يلزم سبب واضح للقرار.')
    owner_requested = body.issuance_mode == 'owner_requested' and body.phase == 'unconfirmed'
    verified_phase1 = body.issuance_mode == 'verified_phase1' and body.phase == 'phase1' and bool(body.evidence_reference.strip())
    if body.enabled and not (verified_phase1 or owner_requested):
        raise db.error(409, 'FISCAL_ISSUANCE_DISABLED', 'يلزم إثبات انطباق المرحلة الأولى؛ المرحلة الثانية غير مهيأة.')
    with db.tx() as conn:
        conn.execute('SELECT id FROM brands WHERE id=%s FOR UPDATE', (user['brand_id'],))
        def perform():
            if policy(conn,user['brand_id'])['id'] != body.expected_policy_id:
                raise db.error(409, 'FISCAL_POLICY_CONFLICT', 'تغير إعداد الإصدار؛ حدّث الصفحة.')
            pid = db.new_id('fpolicy_')
            conn.execute('INSERT INTO fiscal_policy_decisions(id,brand_id,actor_id,decision) VALUES(%s,%s,%s,%s)',
                         (pid,user['brand_id'],user['id'],db.json(body.model_dump())))
            db.audit(conn,user['id'],'fiscal.policy_decided','brand',user['brand_id'],body.model_dump())
            return status(conn,user['brand_id'])
        return db.idempotent(conn,user['id'],idem,'fiscal.policy',body.model_dump(),perform)


def original(conn, order_id):
    row = conn.execute("SELECT document FROM fiscal_documents WHERE order_id=%s AND kind='invoice'", (order_id,)).fetchone()
    return row['document'] if row else None


def issue_sale(conn, order_id, actor, *, required=False):
    # All entry paths lock the canonical sale, including distinct retry keys.
    order = conn.execute('SELECT * FROM orders WHERE id=%s FOR UPDATE', (order_id,)).fetchone()
    if order['snapshot'].get('legacy_invoice'):
        if required:raise db.error(409,'FISCAL_EXTERNAL_SOURCE_INVOICE','هذه فاتورة مصدر ساباد مستوردة؛ لا تُصدر فاتورة ضريبية ثانية لها.')
        return None
    if order['snapshot'].get('complimentary'):
        if required:raise db.error(409,'COMPLIMENTARY_NOT_SALE','طلب تجهيز ضيافة أو تعويض؛ ليس فاتورة بيع.')
        return None
    existing = original(conn, order_id)
    if existing: return existing
    if not supported_brand(order['brand_id']) or order['service'] != 'delivery':
        if required: raise db.error(409,'FISCAL_SALE_SCOPE','هذا الإصدار مخصص لمبيعات توصيل كبز.')
        return None
    conn.execute('SELECT id FROM brands WHERE id=%s FOR SHARE', (order['brand_id'],))
    p = policy(conn,order['brand_id'])
    if not status(conn,order['brand_id'])['issuance_enabled']:
        if required: raise db.error(409,'FISCAL_ISSUANCE_DISABLED','الإصدار معطل حتى توثيق المرحلة النظامية واعتماد التفعيل.')
        return None
    if order['brand_id']=='enbishan' and p['decision'].get('reem_delivery'):
        from .enbishan_reconcile import eligible
        if not eligible(conn, order):
            if required:
                raise db.error(409,'ENB_SALE_REVIEW','يلزم مطابقة البائع والتسليم والتحصيل أولاً.')
            return None
    from .order_financial_treatments import effective_total,price_credit_rows
    source_credits=price_credit_rows(conn,[order_id])
    issue_order=order
    if source_credits:
        from .order_amendments import balance
        revised=effective_total(conn,order);credit=order['total_halalas']-revised
        issue_order={**order,'total_halalas':revised,'discount_halalas':int(order.get('discount_halalas') or 0)+credit,
            'payment_status':'paid' if balance(conn,order)==revised else order['payment_status']}
    if order['preparation_status'] in ('cancelled','rejected') or order['delivery_status'] == 'cancelled':
        raise db.error(409,'FISCAL_CANCELLED_ORDER','لا يمكن إصدار فاتورة جديدة لطلب ملغى.')
    if conn.execute("SELECT 1 FROM order_amendments WHERE order_id=%s AND status IN ('requested','branch_confirmed','offered') AND expires_at>now()",(order_id,)).fetchone():
        raise db.error(409,'FISCAL_PENDING_AMENDMENT','أكمل تعديل الطلب قبل إصدار الفاتورة.')
    early = p['decision'].get('issuance_mode') == 'owner_requested'
    if not early and (issue_order['payment_status'] != 'paid' or order['delivery_status'] != 'delivered'):
        raise db.error(409,'FISCAL_SALE_NOT_COMPLETE','يلزم إتمام التسليم والتحصيل قبل إصدار فاتورة البيع.')
    if conn.execute('SELECT 1 FROM refunds WHERE order_id=%s AND amendment_id IS NULL LIMIT 1',(order_id,)).fetchone():
        raise db.error(409,'FISCAL_HISTORICAL_REVIEW','لا يمكن إصدار أصل جديد لطلب له مرتجعات تاريخية.')
    n = conn.execute("SELECT nextval('fiscal_document_number_seq') n").fetchone()['n']
    from . import print_translations
    order['print_labels_en'] = print_translations.for_order(conn,order)
    issue_order['print_labels_en']=order['print_labels_en']
    try:
        number_prefix = 'ENB-' if order['brand_id'] == 'enbishan' else 'KPS-'
        reference = order['snapshot'].get('order_reference')
        # Branch counters are scoped by brand, but the invoice PK is global.
        # Keep the commercial order reference intact and give Reem's Enbishan
        # invoices their own namespace in the existing document sequence.
        separate = order['brand_id'] == 'enbishan' and p['decision'].get('reem_delivery')
        number = 'ENB-INV-' + str(n) if separate else (reference or number_prefix + str(n))
        doc = fiscal.build(issue_order,number,datetime.now(timezone.utc),
                           seller=order['snapshot'].get('receipt_profile') if order['brand_id']=='enbishan' else None)
    except ValueError as exc:
        raise db.error(409,'FISCAL_TOTAL_MISMATCH','مبالغ الطلب غير متطابقة؛ لم يتم الإصدار.') from exc
    if separate:
        doc['source_order_reference'] = reference
    doc.update(status='issued', uuid=str(uuid4()), policy_id=p['id'], supply_at=str(order.get('completed_at') or doc['issued_at']),
               applicability_status=p['decision'].get('phase', 'unconfirmed'),
               issuance_mode=p['decision'].get('issuance_mode', 'verified_phase1'),
               zatca_integrated=False, payment_status=issue_order['payment_status'],
               preparation_status=order['preparation_status'],
               issued_before_collection=issue_order['payment_status'] != 'paid')
    if source_credits:doc.update(original_order_total_halalas=order['total_halalas'],source_price_treatment_ids=[r['details']['treatment_id'] for r in source_credits])
    conn.execute("INSERT INTO fiscal_documents(number,order_id,kind,policy_id,document) VALUES(%s,%s,'invoice',%s,%s)",
                 (doc['number'],order_id,p['id'],db.json(doc)))
    db.audit(conn,actor['id'],'fiscal.invoice_issued','order',order_id,{'number':doc['number'],'uuid':doc['uuid']})
    return doc


def remaining_invoice(conn, source):
    """Net claim/VAT after immutable linked notes; no payment is inferred."""
    rows = conn.execute("SELECT kind,document FROM fiscal_documents WHERE original_number=%s ORDER BY created_at,number", (source['number'],)).fetchall()
    gross, tax = source['total_halalas'], source['tax_halalas']
    for row in rows:
        sign = 1 if row['kind'] == 'debit_note' else -1
        gross += sign * row['document']['total_halalas']
        tax += sign * row['document']['tax_halalas']
    if gross < 0 or tax < 0 or tax > gross:
        raise db.error(409, 'FISCAL_NOTE_BALANCE', 'راجع مبالغ إشعارات الفاتورة قبل المعالجة.')
    return {**source, 'total_halalas':gross, 'tax_halalas':tax, 'net_halalas':gross-tax}


def correction_for_amendment(conn, order, actor, amendment_id, quote, reason):
    """Issue the approved price delta while retaining the original sale verbatim.

    The caller owns the order lock and records the matching revision in the same
    transaction. This creates a claim correction, never a receipt or cash refund.
    """
    source = original(conn, order['id'])
    if not source:
        return None
    snapshot = quote.get('snapshot', quote)
    existing = conn.execute("SELECT document FROM fiscal_documents WHERE order_id=%s AND document->>'amendment_id'=%s", (order['id'], amendment_id)).fetchone()
    if existing:
        if existing['document'].get('after_snapshot') != snapshot:
            raise db.error(409, 'FISCAL_AMENDMENT_CONFLICT', 'مستند التصحيح يخص التغيير المعتمد فقط؛ يلزم اعتماد جديد.')
        return existing['document']
    if not status(conn, order['brand_id'])['issuance_enabled']:
        raise db.error(409, 'FISCAL_CREDIT_DISABLED', 'أعد إتاحة إصدار مستند التصحيح قبل اعتماد تعديل الفاتورة.')
    before, after = order['total_halalas'], snapshot['total_halalas']
    current = remaining_invoice(conn, source)
    # Previous refunds/price credits require settlement first. Never increase a
    # claim by silently reversing an independently approved financial treatment.
    if current['total_halalas'] != before:
        raise db.error(409, 'FISCAL_AMENDMENT_SETTLEMENT', 'أكمل تسوية الإشعارات السابقة قبل تعديل الفاتورة.')
    delta = after - before
    tax_delta = fiscal.inclusive_tax(after) - current['tax_halalas']
    kind = 'debit_note' if delta >= 0 else 'credit_note'
    amount, tax = abs(delta), abs(tax_delta)
    if (delta > 0 and tax_delta < 0) or (delta < 0 and tax_delta > 0) or tax > amount:
        raise db.error(409, 'FISCAL_TOTAL_MISMATCH', 'مبالغ ضريبة التصحيح غير متطابقة.')
    n = conn.execute("SELECT nextval('fiscal_document_number_seq') n").fetchone()['n']
    prefix = 'ENB-' if order['brand_id']=='enbishan' else 'KPS-'
    number = prefix + ('DN-' if kind=='debit_note' else 'CN-') + str(n)
    doc = {**source, 'kind':kind, 'number':number, 'original_number':source['number'],
        'uuid':str(uuid4()), 'original_uuid':source['uuid'], 'refund_id':None,
        'issued_at':datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z'),
        'reason':reason, 'credit_reason':'approved_order_amendment', 'amendment_id':amendment_id,
        'source_revision':order.get('amendment_revision',0)+1,
        'before_total_halalas':before, 'after_total_halalas':after,
        'after_items':snapshot['items'], 'after_snapshot':snapshot,
        'total_halalas':amount, 'tax_halalas':tax, 'net_halalas':amount-tax,
        'subtotal_halalas':amount, 'discount_halalas':0, 'delivery_fee_halalas':0,
        'items':[{'name':reason, 'quantity':1, 'line_total_halalas':amount, 'units':[]}],
        'no_money_posted':True, 'payment_status':'unpaid'}
    doc['qr_text'] = fiscal.encode_qr(doc)
    conn.execute("INSERT INTO fiscal_documents(number,order_id,kind,original_number,policy_id,document) VALUES(%s,%s,%s,%s,%s,%s)",
        (number,order['id'],kind,source['number'],source['policy_id'],db.json(doc)))
    db.audit(conn,actor['id'],'fiscal.amendment_correction_issued','order',order['id'],
        {'number':number, 'amendment_id':amendment_id, 'before_total_halalas':before,
         'after_total_halalas':after, 'no_money_posted':True})
    return doc


def credit_before_refund(conn, order, actor, refund_id, amount, reason, *, amendment_id=None):
    # Caller holds the order row lock. Deferred FK requires the matching refund
    # to be persisted in this same transaction; rollback removes both effects.
    source = original(conn,order['id'])
    if not source: return None  # Historical/unactivated operational sale.
    conn.execute('SELECT id FROM brands WHERE id=%s FOR SHARE', (order['brand_id'],))
    if amendment_id:
        correction = conn.execute("SELECT document FROM fiscal_documents WHERE order_id=%s AND kind='credit_note' AND document->>'amendment_id'=%s", (order['id'],amendment_id)).fetchone()
        if not correction:
            raise db.error(409,'FISCAL_ISSUED_ADJUSTMENT','يلزم إشعار التصحيح المعتمد قبل رد فرق التعديل.')
        refunded = conn.execute('SELECT coalesce(sum(amount_halalas),0) n FROM refunds WHERE order_id=%s AND amendment_id=%s', (order['id'],amendment_id)).fetchone()['n']
        if refunded + amount > correction['document']['total_halalas']:
            raise db.error(409,'FISCAL_CREDIT_EXCEEDS_ORIGINAL','رد فرق التعديل يتجاوز الإشعار المعتمد.')
        return correction['document']
    if not status(conn,order['brand_id'])['issuance_enabled']:
        raise db.error(409,'FISCAL_CREDIT_DISABLED','تعذر إصدار الإشعار الدائن؛ لم يسجل الاسترداد.')
    source = remaining_invoice(conn, source)
    prior = 0
    n = conn.execute("SELECT nextval('fiscal_document_number_seq') n").fetchone()['n']
    try: doc = fiscal.credit(source,amount,prior,('ENB-CN-' if order['brand_id']=='enbishan' else 'KPS-CN-')+str(n),datetime.now(timezone.utc),refund_id,reason)
    except ValueError as exc:
        raise db.error(409,'FISCAL_CREDIT_EXCEEDS_ORIGINAL','مبلغ المرتجع يتجاوز المتبقي من الفاتورة.') from exc
    doc.update(uuid=str(uuid4()), original_uuid=source['uuid'])
    conn.execute("INSERT INTO fiscal_documents(number,order_id,kind,original_number,refund_id,policy_id,document) VALUES(%s,%s,'credit_note',%s,%s,%s,%s)",
                 (doc['number'],order['id'],source['number'],refund_id,source['policy_id'],db.json(doc)))
    db.audit(conn,actor['id'],'fiscal.credit_issued','order',order['id'],{'number':doc['number'],'refund_id':refund_id,'original_number':source['number']})
    return doc


@router.get('/orders/{order_id}/documents')
def documents(order_id: str, user=Depends(auth.current_user)):
    from .orders import scoped_order
    with db.tx() as conn:
        order = scoped_order(conn,order_id,user)
        rows = conn.execute('SELECT document FROM fiscal_documents WHERE order_id=%s ORDER BY created_at,number',(order_id,)).fetchall()
        return {'documents':[r['document'] for r in rows], 'orders':[fiscal.print_order(r['document'],order) for r in rows]}


@router.post('/orders/{order_id}/print')
def print_invoice(order_id: str, user=Depends(auth.require_roles('owner','admin','delivery_manager','delivery_staff','branch_manager','driver')), idem: str | None=Header(None, alias='Idempotency-Key')):
    from .orders import scoped_order
    from . import invoice_profiles, print_translations
    with db.tx() as conn:
        order = scoped_order(conn,order_id,user,lock=True)
        # Viewing history must not silently issue a new financial document.
        # This check precedes idempotent replay, so revoking print authority
        # cannot be bypassed by a previously used request key.
        if user['role']=='admin' and not auth.has_permission(user,'orders_print') and not original(conn,order_id):
            raise db.error(403,'FISCAL_READ_ONLY','صلاحية الاطلاع تعرض الفاتورة الصادرة فقط؛ إصدار فاتورة جديدة يحتاج صلاحية الطباعة.')
        from .order_duplicates import guard as duplicate_guard
        duplicate_guard(conn, order)
        def perform():
            existing = original(conn,order_id)
            if existing:
                return {'number':existing['number']}
            if supported_brand(order['brand_id']) and order['service']=='delivery' and status(conn,order['brand_id'])['issuance_enabled']:
                if (order['brand_id']=='enbishan' and policy(conn,'enbishan')['decision'].get('reem_delivery')
                        and (order['delivery_status']!='delivered' or order['payment_status']!='paid')):
                    return {'number':None}
                doc = issue_sale(conn,order_id,user,required=True)
                return {'number':doc['number']}
            return {'number':None}
        db.idempotent(conn,user['id'],idem,'fiscal.print',{'order_id':order_id},perform)
        doc = original(conn,order_id)
        if doc:
            printed = fiscal.print_order(doc,order)
            # Collection and operational status are live annotations, never fabricated payment.
            printed.update(payment_status=order['payment_status'],payment_method=order['payment_method'],preparation_status=order['preparation_status'])
            return {'order':{**order,**printed}}
        order['print_labels_en']=print_translations.for_order(conn,order)
        order['receipt_qr']=invoice_profiles.ordinary_qr(order)
        return {'order':order}


def credit_on_cancellation(conn, order, actor, reason):
    source = original(conn,order['id'])
    if not source: return
    source = remaining_invoice(conn, source)
    prior = 0
    amount = source['total_halalas']-prior
    if amount <= 0: return
    n = conn.execute("SELECT nextval('fiscal_document_number_seq') n").fetchone()['n']
    doc = fiscal.credit(source,amount,prior,('ENB-CN-' if order['brand_id']=='enbishan' else 'KPS-CN-')+str(n),datetime.now(timezone.utc),None,reason)
    doc.update(uuid=str(uuid4()),original_uuid=source['uuid'],credit_reason='order_cancelled',payment_status='unpaid')
    conn.execute("INSERT INTO fiscal_documents(number,order_id,kind,original_number,policy_id,document) VALUES(%s,%s,'credit_note',%s,%s,%s)",(doc['number'],order['id'],source['number'],source['policy_id'],db.json(doc)))
    db.audit(conn,actor['id'],'fiscal.cancellation_credit_issued','order',order['id'],{'number':doc['number'],'original_number':source['number']})


def credit_for_price_correction(conn,order,actor,treatment_id,amount,reason,*,evidence_reference,external_credit_reference=None):
    """Credit the price claim without inventing a refund or changing the sale."""
    source=original(conn,order['id'])
    if order['snapshot'].get('legacy_invoice'):
        if not external_credit_reference:raise db.error(409,'FISCAL_EXTERNAL_CREDIT_REQUIRED','يلزم مرجع إشعار المصدر الخارجي.')
        return dict(kind='external_price_credit_reference',reference=external_credit_reference,
            treatment_id=treatment_id,order_id=order['id'],amount_halalas=amount,no_money_posted=True,externally_verified_by=actor['id'])
    if not source:
        return dict(kind='operational_price_adjustment',reference=treatment_id,order_id=order['id'],
            original_total_halalas=order['total_halalas'],amount_halalas=amount,evidence_reference=evidence_reference,
            fiscal_status='no_issued_invoice',no_money_posted=True)
    if not status(conn,order['brand_id'])['issuance_enabled']:
        raise db.error(409,'FISCAL_CREDIT_DISABLED','أعد إتاحة إصدار الإشعار الدائن وفق السياسة المعتمدة قبل اعتماد تصحيح السعر.')
    source = remaining_invoice(conn, source)
    prior = 0
    n=conn.execute("SELECT nextval('fiscal_document_number_seq') n").fetchone()['n']
    try:doc=fiscal.credit(source,amount,prior,('ENB-CN-' if order['brand_id']=='enbishan' else 'KPS-CN-')+str(n),datetime.now(timezone.utc),None,reason)
    except ValueError as exc:raise db.error(409,'FISCAL_CREDIT_EXCEEDS_ORIGINAL','الإشعار يتجاوز المتبقي من الأصل؛ راجع الإشعارات السابقة.') from exc
    doc.update(uuid=str(uuid4()),original_uuid=source['uuid'],credit_reason='approved_price_correction',
        treatment_id=treatment_id,evidence_reference=evidence_reference,no_money_posted=True,payment_status='unpaid')
    conn.execute("INSERT INTO fiscal_documents(number,order_id,kind,original_number,policy_id,document) VALUES(%s,%s,'credit_note',%s,%s,%s)",
        (doc['number'],order['id'],source['number'],source['policy_id'],db.json(doc)))
    db.audit(conn,actor['id'],'fiscal.price_credit_issued','order',order['id'],dict(number=doc['number'],treatment_id=treatment_id,original_number=source['number'],no_money_posted=True))
    return doc
