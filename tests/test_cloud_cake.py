import pytest
from fastapi import HTTPException
from app import catalog, cloud_cake, db


@pytest.mark.postgres
def test_cloud_cake_scope_and_coffee(database):
    with db.tx() as conn:
        cloud_cake.apply(conn)
        p = conn.execute('SELECT * FROM products WHERE id=%s', (cloud_cake.PRODUCT,)).fetchone()
        assert p['category'] == '✨ جديدنا' and p['price_halalas'] == 1600
        ad = conn.execute('SELECT * FROM banners WHERE id=%s', (cloud_cake.BANNER,)).fetchone()
        assert ad['cities'] == cloud_cake.CITIES and ad['destination']['id'] == p['id']
        for b in conn.execute("SELECT * FROM branches WHERE brand_id='kps'").fetchall():
            expected = catalog.normalize_city(b['city']) in {'حفر الباطن', 'القيصومة', 'الذيبية'}
            assert catalog.product_availability(p, b, service='delivery')[0] == expected
        units = [{'options': {'COFFEE_TYPE': v}} for v in ['HOT', 'ICED']]
        item = catalog.OrderItem(product_id=p['id'], quantity=2, units=units)
        assert catalog._price_units(p, item)[0] == 3200
        with pytest.raises(HTTPException):
            catalog._price_units(p, catalog.OrderItem(product_id=p['id'], quantity=1))
