"""Synthetic ledger checks. No changes to shared application tables."""
import pytest
from app import enbishan_invoice_review as audit


def test_review_is_opt_in_for_exact_release(monkeypatch):
    called = []
    monkeypatch.setattr(audit, 'review', lambda: called.append(1))
    monkeypatch.setenv('RENDER_GIT_COMMIT', 'a' * 40)
    monkeypatch.setenv('RUNTIME_REVISION', 'a' * 40)
    monkeypatch.delenv('ENBISHAN_REVIEW_REVISION', raising=False)
    audit.inspect_release()
    monkeypatch.setenv('ENBISHAN_REVIEW_REVISION', 'b' * 40)
    audit.inspect_release()
    assert called == []
    monkeypatch.setenv('ENBISHAN_REVIEW_REVISION', 'a' * 40)
    audit.inspect_release()
    assert called == [1]


@pytest.mark.postgres
def test_all_history_isolated_and_tenders_count_once(database):
    from app import db
    with db.tx() as c:
        c.execute("""CREATE TEMP TABLE orders(
            id text primary key, brand_id text default 'enbishan', service text default 'delivery',
            created_at timestamptz default '2026-10-01', completed_at timestamptz,
            test_void jsonb, delivery_status text default 'delivered',
            payment_status text default 'paid', total_halalas bigint default 1000,
            snapshot jsonb default '{"receipt_profile":{"entity_id":"reem"}}') ON COMMIT DROP""")
        c.execute("CREATE TEMP TABLE effective_collections(order_id text, amount_halalas bigint) ON COMMIT DROP")
        c.execute("CREATE TEMP TABLE legacy_invoice_imports(order_id text, brand_id text, total_halalas bigint) ON COMMIT DROP")
        c.execute("CREATE TEMP TABLE refunds(order_id text) ON COMMIT DROP")
        c.execute("CREATE TEMP TABLE fiscal_documents(order_id text, kind text) ON COMMIT DROP")
        c.execute("INSERT INTO orders(id) SELECT n::text FROM generate_series(1,11) n")
        c.execute("UPDATE orders SET brand_id='kps' WHERE id='1'")
        c.execute("UPDATE orders SET service='pickup' WHERE id='2'")
        c.execute("UPDATE orders SET test_void='{}' WHERE id='3'")
        c.execute("""UPDATE orders SET snapshot='{"complimentary":true}' WHERE id='4'""")
        c.execute("UPDATE orders SET payment_status='unpaid' WHERE id='5'")
        c.execute("INSERT INTO fiscal_documents VALUES ('6','invoice'),('7','invoice')")
        c.execute("INSERT INTO legacy_invoice_imports VALUES ('7','enbishan'),('8','enbishan')")
        c.execute("INSERT INTO refunds VALUES ('9')")
        c.execute("INSERT INTO effective_collections VALUES ('10',999),('11',450),('11',550),('1',1000)")
        rows = audit.coverage(c)
        assert rows == audit.coverage(c)
        assert sum(r['orders'] for r in rows) == 9
        assert [r['halalas'] for r in rows if r['outcome']=='missing'] == [1000]
        assert {r['outcome'] for r in rows} == {
            'missing','other_status','issued','imported','excluded',
            'conflict','refund_review','collection_review'}
        assert c.execute('SELECT count(*) n FROM fiscal_documents').fetchone()['n'] == 2


@pytest.mark.postgres
def test_schema_compatibility_with_migrated_database(database):
    from app import db
    with db.tx() as c:
        c.execute('SET TRANSACTION READ ONLY')
        assert isinstance(audit.coverage(c), list)
