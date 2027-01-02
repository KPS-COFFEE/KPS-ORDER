"""Regression coverage for implausible delivery entries and reviewer boundaries."""

from decimal import Decimal

import pytest
from fastapi import HTTPException

from app import delivery_meter, delivery_review


@pytest.mark.parametrize(
    "litres,paid", [("78.75", 4200), ("50", 5000), ("7", 2000), ("500", 110000)]
)
def test_receipt_mismatch(litres, paid):
    with pytest.raises(HTTPException) as exc:
        delivery_meter.fuel(Decimal(litres), paid)
    assert exc.value.detail["code"] == "FUEL_INPUT_REVIEW"


def test_price_and_capacity():
    delivery_meter.fuel(Decimal("22.39"), 5000)
    with pytest.raises(HTTPException):
        delivery_meter.fuel(Decimal("50"), 11000, 40)


@pytest.mark.parametrize(
    "start,end", [(278041, 2778042), (489729, 4897729), (9489729, 9789729)]
)
def test_invalid_jump(start, end):
    with pytest.raises(HTTPException) as exc:
        delivery_meter.jump(start, end)
    assert exc.value.detail["code"] == "METER_JUMP"


class Rows:
    def __init__(self, hit):
        self.hit = hit

    def execute(self, query, args):
        self.query = query
        self.args = args
        return self

    def fetchone(self):
        return self.hit


def test_zero_checked_against_deliveries():
    log = {"start": {"odometer_km": 6559899}}
    delivery_meter.movement(Rows(None), "s", log, 6559899)
    delivery_meter.movement(Rows(True), "s", log, 6559910)
    with pytest.raises(HTTPException) as exc:
        delivery_meter.movement(Rows(True), "s", log, 6559899)
    assert exc.value.detail["code"] == "METER_UNCHANGED"


def test_explicit_assignment_and_revocation():
    a = dict(role="admin", id="a", brand_id="one", display_name="فوزي")
    c = Rows(True)
    delivery_review.require_reviewer(c, a)
    assert c.args == ("one", "a")
    for user, grant in [
        (a, None),
        (dict(a, role="driver"), True),
        (dict(a, permission_denials=["vehicle_maintenance_manage"]), True),
    ]:
        with pytest.raises(HTTPException) as exc:
            delivery_review.require_reviewer(Rows(grant), user)
        assert exc.value.status_code == 403


def test_changed_card_or_shift_invalidates_review():
    row = dict(
        driver_id="d",
        shift_id="s",
        vehicle_id="v",
        status="closed",
        revision=1,
        metrics={},
        card_revision=1,
        last_review=None,
        log_version="initial",
    )
    for k in row:
        assert delivery_review.version(row) != delivery_review.version(
            {**row, k: "changed"}
        )
