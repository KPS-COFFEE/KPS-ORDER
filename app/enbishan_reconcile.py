"""Owner-controlled Enbishan delivery issuance. No changes to orders or payments."""
from psycopg.errors import UniqueViolation
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from . import db, fiscal, fiscal_issuance as ledger, invoice_profiles
from .enbishan_invoice_review import RECORDS, coverage

router = APIRouter(prefix='/api/fiscal/policy/enbishan')
BRAND = 'enbishan'


def owner(user=Depends(fiscal.owner)):
    if user['brand_id'] != BRAND or not ledger.supported_brand(BRAND):
        raise db.error(403, 'ENB_OWNER', 'اختر عنبيشن من إعدادات المالك.')
    return user


def reem(profile):
    return bool(profile and profile.get('vat_enabled') is True and
                all(profile.get(k) == fiscal.SELLER[k] for k in
                    ('entity_id', 'legal_name', 'vat_number', 'address')))


def eligible(c, order):
    if (order['brand_id'] != BRAND or order['service'] != 'delivery'
            or order['delivery_status'] != 'delivered' or order['payment_status'] != 'paid'
            or not order['completed_at'] or order['test_void'] is not None
            or order['preparation_status'] in ('cancelled', 'rejected')
            or order['total_halalas'] <= 0 or order['snapshot'].get('legacy_invoice')
            or order['snapshot'].get('complimentary')
            or not reem(order['snapshot'].get('receipt_profile'))):
        return False
    from .order_duplicates import review
    from .order_financial_treatments import price_credit_rows
    if review(c, order)['status'] == 'pending' or price_credit_rows(c, [order['id']]):
        return False
    return c.execute("""SELECT
        NOT EXISTS (SELECT 1 FROM legacy_invoice_imports WHERE order_id=%s)
        AND NOT EXISTS (SELECT 1 FROM refunds WHERE order_id=%s)
        AND (SELECT sum(amount_halalas) FROM effective_collections WHERE order_id=%s)=%s AS ok""",
        (order['id'], order['id'], order['id'], order['total_halalas'])).fetchone()['ok'] is True


class Activation(ledger.PolicyDecision):
    reem_delivery: bool = True


class Expected(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_policy_id: str | None


def check_profile(c):
    config = invoice_profiles.settings(c, BRAND)
    entity = config['entities'].get('reem', {})
    if not reem(dict(entity, entity_id='reem')) or 'reem' not in config['assignments'].values():
        raise db.error(409, 'ENB_SELLER', 'راجع ملف مؤسسة ريم في عنبيشن.')


@router.get('')
def summary(user=Depends(owner)):
    with db.tx() as c:
        state = ledger.status(c, BRAND)
        rows = coverage(c)
        return dict(state, active=state['issuance_enabled'] and
                    bool(ledger.policy(c, BRAND)['decision'].get('reem_delivery')),
                    rows=rows)


@router.post('/activate')
def activate(body: Expected, user=Depends(owner), idem: str | None=Header(None, alias='Idempotency-Key')):
    with db.tx() as c:
        check_profile(c)
        existing = ledger.policy(c, BRAND)['decision']
        if existing.get('enabled') or existing.get('phase') != 'unconfirmed':
            raise db.error(409, 'ENB_POLICY', 'راجع قرار الإصدار الحالي أولاً.')
    return ledger.configure(Activation(enabled=True, issuance_mode='owner_requested',
        expected_policy_id=body.expected_policy_id,
        reason='اعتماد المالك لمؤسسة ريم بائعاً ومصدراً لتوصيل عنبيشن عند التسليم والتحصيل فقط'),
        user, idem)


class Batch(Expected):
    after: str = Field(default='', max_length=200)


@router.post('/batch')
def batch(body: Batch, user=Depends(owner), idem: str | None=Header(None, alias='Idempotency-Key')):
    with db.tx() as c:
        def perform():
            c.execute("SET LOCAL lock_timeout='1s'")
            c.execute("SELECT id FROM brands WHERE id='enbishan' FOR SHARE")
            p = ledger.policy(c, BRAND)
            if (not p['decision'].get('reem_delivery') or p['id'] != body.expected_policy_id
                    or not ledger.status(c, BRAND)['issuance_enabled']):
                raise db.error(409, 'ENB_POLICY', 'تحديث قرار الإصدار مطلوب.')
            candidates = c.execute(RECORDS + """
                SELECT id FROM records WHERE outcome='missing' AND id>%s ORDER BY id LIMIT 25""",
                (body.after,)).fetchall()
            count = total = skipped = 0
            for row in candidates:
                oid = row['id']
                order = c.execute("SELECT * FROM orders WHERE id=%s AND brand_id='enbishan' FOR UPDATE",
                                  (oid,)).fetchone()
                if not order or ledger.original(c, oid) or not eligible(c, order):
                    skipped += 1
                    continue
                try:
                    with c.transaction():
                        doc = ledger.issue_sale(c, oid, user, required=True)
                        if doc['total_halalas'] != order['total_halalas'] or not reem(doc['seller']):
                            raise ValueError('Invoice mismatch')
                except UniqueViolation as exc:
                    if exc.diag.table_name != "fiscal_documents":
                        raise
                    skipped += 1
                    continue
                except HTTPException as exc:
                    if exc.status_code != 409:
                        raise
                    skipped += 1
                    continue
                count += 1
                total += doc['total_halalas']
            return dict(issued=count, halalas=total, skipped=skipped,
                        after=candidates[-1]['id'] if len(candidates)==25 else '')
        return db.idempotent(c, user['id'], idem, 'enbishan.delivery.batch', body.model_dump(), perform)
