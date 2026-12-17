"""Plausibility guards for delivery readings. Never infer a financial shortage."""

from decimal import Decimal

from . import db


def jump(old, new):
    if old is not None and new - old > 1000:
        raise db.error(
            422,
            "METER_JUMP",
            "قفزة تتجاوز 1000 كم. تحقق من الأرقام أو ارفع بلاغ العداد لمسؤول السيارات. / Check reading or report a meter issue.",
        )


def fuel(liters, halalas, capacity=None):
    # Broad input checks, not a fuel tariff or accounting valuation.
    limit = Decimal(str(capacity or 100))
    if liters > limit or (
        halalas is not None
        and (not liters or not 150 * liters <= halalas <= 265 * liters)
    ):
        raise db.error(
            422,
            "FUEL_INPUT_REVIEW",
            "راجع اللترات والمبلغ مقابل الفاتورة وسعة الخزان أو ارفع بلاغ الوقود. / Check litres, amount and receipt or report an issue.",
        )


def movement(c, sid, log, end):
    start = (log.get("start") or {}).get("odometer_km")
    if start is None:
        return
    jump((log.get("odometer_checkpoint") or {}).get("odometer_km", start), end)
    if (
        end == start
        and not log.get("previous_segments")
        and not log.get("odometer_adjusted")
        and c.execute(
            "SELECT 1 FROM effective_driver_tasks WHERE shift_id=%s AND status='delivered' LIMIT 1",
            (sid,),
        ).fetchone()
    ):
        raise db.error(
            422,
            "METER_UNCHANGED",
            "العداد لم يتحرك مع وجود توصيلات. تحقق من القراءة أو ارفع بلاغًا لمسؤول السيارات. / No mileage for deliveries. Report a meter issue.",
        )
