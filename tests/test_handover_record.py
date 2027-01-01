"""Fixed manifest, refusal cases and no automatic live assignment."""
from datetime import date
from app.handover_record import AMOUNTS, CONTROL, pending


def test_attested_manifest():
    assert list(AMOUNTS.values()) == [2200,2300,2250,2650]
    assert sum(AMOUNTS.values()) == 9400 and CONTROL not in AMOUNTS
    assert set(AMOUNTS)=={f'HFR2-270101-{n}' for n in range(2782,2786)}


def test_no_overwriting_completed_or_changed_orders():
    order=dict(brand_id='kps',service='delivery',total_halalas=2200,
               payment_status='unpaid',delivery_status='unassigned',
               preparation_status='accepted',snapshot={})
    assert pending(order,2200)
    for patch in [dict(brand_id='enbishan'),dict(payment_status='paid'),
                  dict(delivery_status='assigned'),dict(delivery_status='delivered'),
                  dict(total_halalas=2300),dict(service='pickup'),
                  dict(snapshot={'complimentary':True}),dict(test_void=True),
                  dict(preparation_status='cancelled'),dict(delivery_operational_date=date(2026,12,31))]:
        assert not pending({**order,**patch},2200)
