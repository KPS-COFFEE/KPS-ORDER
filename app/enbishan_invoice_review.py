"""Read-only coverage of the full Enbishan delivery ledger, including split tenders."""
import logging
from collections import Counter

LOG = logging.getLogger('kps_order')

# Aggregate each source separately. Joining tender legs directly to invoices
# would multiply invoice values for split payments.
RECORDS = """
WITH sales AS MATERIALIZED (
 SELECT id, created_at, completed_at, test_void, delivery_status, payment_status,
        total_halalas, snapshot->'receipt_profile' seller,
        coalesce(snapshot->>'complimentary','false') NOT IN ('false','') free,
        snapshot->>'legacy_invoice' legacy
 FROM orders WHERE brand_id='enbishan' AND service='delivery'
), paid AS (
 SELECT e.order_id, sum(e.amount_halalas) amount
 FROM effective_collections e JOIN sales s ON s.id=e.order_id GROUP BY e.order_id
), records AS (
 SELECT s.*,
 CASE
 WHEN s.test_void IS NOT NULL OR s.free THEN 'excluded'
 WHEN s.delivery_status IS DISTINCT FROM 'delivered' OR s.payment_status IS DISTINCT FROM 'paid'
      THEN 'other_status'
 WHEN i.order_id IS NOT NULL AND f.order_id IS NOT NULL THEN 'conflict'
 WHEN i.order_id IS NOT NULL THEN 'imported'
 WHEN s.legacy IS NOT NULL THEN 'legacy_review'
 WHEN f.order_id IS NOT NULL THEN 'issued'
 WHEN EXISTS(SELECT 1 FROM refunds r WHERE r.order_id=s.id) THEN 'refund_review'
 WHEN p.amount IS DISTINCT FROM s.total_halalas OR s.total_halalas<=0 THEN 'collection_review'
 ELSE 'missing' END AS outcome
 FROM sales s LEFT JOIN paid p ON p.order_id=s.id
 LEFT JOIN legacy_invoice_imports i ON i.order_id=s.id AND i.brand_id='enbishan'
 LEFT JOIN fiscal_documents f ON f.order_id=s.id AND f.kind='invoice'
)
"""
COVERAGE = RECORDS + """
SELECT outcome,
 CASE WHEN seller->>'entity_id' IN ('reem','sami') THEN seller->>'entity_id' ELSE 'other' END AS entity,
 count(*) AS orders, min((created_at AT TIME ZONE 'Asia/Riyadh')::date) AS first_day,
 max((created_at AT TIME ZONE 'Asia/Riyadh')::date) AS last_day,
 sum(total_halalas)::bigint AS halalas
 FROM records GROUP BY 1,2 ORDER BY 1,2
"""


def coverage(conn):
    return conn.execute(COVERAGE).fetchall()


def review():
    """Operational counts only. No buyer data, IDs, invoice numbers or credentials."""
    from . import db, fiscal_issuance

    with db.tx() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        conn.execute("SET LOCAL statement_timeout='6s'")
        conn.execute("SET LOCAL lock_timeout='500ms'")
        if not conn.execute("SELECT pg_try_advisory_xact_lock(8261226) AS ok").fetchone()['ok']:
            return
        active = fiscal_issuance.status(conn, 'enbishan')['issuance_enabled']
        rows = coverage(conn)
    counts = Counter()
    for row in rows:
        counts[row['outcome']] += row['orders']
        if row['outcome'] != 'missing':
            LOG.warning('enbishan_invoice_review state=%s seller=%s count=%s first=%s last=%s halalas=%s',
                        row['outcome'], row['entity'], row['orders'], row['first_day'], row['last_day'], row['halalas'])
        else:
            LOG.warning('enbishan_invoice_review seller=%s missing=%s first=%s last=%s halalas=%s',
                     row['entity'], row['orders'], row['first_day'], row['last_day'], row['halalas'])
    LOG.warning('enbishan_invoice_review enabled=%s orders=%s counts=%s', active,
             sum(counts.values()), dict(counts))


def inspect_release():
    """Optional bounded read, scoped to one reviewed source revision."""
    import os
    from .runtime_revision import revision

    try:
        target = os.getenv('ENBISHAN_REVIEW_REVISION')
        if target and target == revision() and target == os.getenv('RENDER_GIT_COMMIT'):
            review()
    except Exception as exc:
        LOG.error('enbishan_invoice_review unavailable=%s', type(exc).__name__)
