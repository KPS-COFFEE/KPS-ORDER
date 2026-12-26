from datetime import datetime
import pytest
from app.enbishan_sale_terms import sale_terms as resolve_terms
from functools import partial
sale_terms = partial(resolve_terms, registered_cr="1234567890", registered_vat="300000000001003")

SELLER = dict(entity_id='sami', cr='1234567890', legal_name='Test', address='Test',
              vat_number='300000000001003', vat_enabled=True)
ORDER = dict(brand_id='enbishan', service='delivery', delivery_status='delivered',
             payment_status='paid', total_halalas=1000, snapshot={'receipt_profile': {'entity_id': 'reem'}},
             completed_at=datetime.fromisoformat('2026-12-31T20:59:59+00:00'))


def test_sami_supply_date_boundary():
    before = sale_terms(ORDER, SELLER)
    assert not before['vat_enabled'] and 'vat_number' not in before
    assert before['entity_id'] == 'sami' and ORDER['snapshot']['receipt_profile']['entity_id'] == 'reem'
    after = sale_terms(dict(ORDER, completed_at=datetime.fromisoformat('2026-12-31T21:00:00+00:00')), SELLER)
    assert after['vat_enabled'] and after['vat_number'] == SELLER['vat_number']


@pytest.mark.parametrize('change', [dict(brand_id='kps'), dict(service='pickup'), dict(completed_at=None),
    dict(payment_status='unpaid'), dict(delivery_status='pending'), dict(test_void={}),
    dict(snapshot={'legacy_invoice': True}), dict(snapshot={'complimentary': True}),
    dict(snapshot={'tax_halalas': 130}), dict(total_halalas=0)])
def test_out_of_scope(change):
    with pytest.raises(ValueError):
        sale_terms({**ORDER, **change}, SELLER)


def test_wrong_registration_rejected():
    after = dict(ORDER, completed_at=datetime.fromisoformat('2027-01-01T12:00:00+03:00'))
    with pytest.raises(ValueError):
        sale_terms(after, dict(SELLER, vat_number='300000000000003'))
    with pytest.raises(ValueError):
        sale_terms(ORDER, dict(SELLER, cr='0000000000'))
