import pytest
from fastapi import HTTPException
from app import admin, catalog, cloud_cake, db


@pytest.mark.postgres
def test_cloud_cake_scope_and_coffee(database):
    with db.tx() as conn:
        cloud_cake.apply(conn)
        p = conn.execute('SELECT * FROM products WHERE id=%s', (cloud_cake.PRODUCT,)).fetchone()
        assert p['category'] == '✨ جديدنا' and p['price_halalas'] == 1600
        ad = conn.execute('SELECT * FROM banners WHERE id=%s', (cloud_cake.BANNER,)).fetchone()
        assert ad['cities'] == cloud_cake.CITIES and ad['destination']['id'] == p['id']
        conn.execute('UPDATE banners SET active=true WHERE id=%s', (cloud_cake.BANNER,))
        conn.execute("UPDATE app_settings SET settings=jsonb_set(settings,'{storefront_advertising}',%s) "
                     "WHERE brand_id='kps'", (db.json({'version': 2, 'advertising_enabled': True}),))
        for b in conn.execute("SELECT * FROM branches WHERE brand_id='kps'").fetchall():
            expected = catalog.normalize_city(b['city']) in {'حفر الباطن', 'القيصومة', 'الذيبية'}
            ids = {row['id'] for row in admin.active_banners(conn, 'kps', b['id'])}
            assert (cloud_cake.BANNER in ids) == expected
            assert catalog.product_availability(p, b, service='delivery')[0] == expected
        units = [{'options': {'COFFEE_TYPE': v}} for v in ['HOT', 'ICED']]
        item = catalog.OrderItem(product_id=p['id'], quantity=2, units=units)
        assert catalog._price_units(p, item)[0] == 3200
        with pytest.raises(HTTPException):
            catalog._price_units(p, catalog.OrderItem(product_id=p['id'], quantity=1))
