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


def route(c, user, shift, log, phase, reference, reading, *, unchanged=False):
    """Only divert meter plausibility checks on shifts with a designated reviewer."""
    if not shift or not c.execute(
        "SELECT 1 FROM delivery_vehicle_reviewers WHERE brand_id=%s LIMIT 1",
        (shift['brand_id'],),
    ).fetchone():
        return False
    from .fleet_management import plate
    key = plate(log.get('vehicle') or {})
    reason = ('انخفاض العداد' if reading < reference else
              'قفزة فوق 1000 كم' if reference and reading-reference > 1000 else
              'ثبات العداد مع توصيلات' if unchanged else
              'لا توجد لوحة مسندة' if not key and phase in ('فتح','إقفال') else '')
    if not reason:
        return True
    message = f'تنبيه آلي · {phase} · {reason} · المرجع {reference} كم · المدخل {reading} كم'
    sid, brand = shift['id'], shift['brand_id']
    vehicle = c.execute(
        "SELECT id FROM fleet_vehicles WHERE brand_id=%s AND plate_key=%s",
        (brand, key),
    ).fetchone() if key else None
    if vehicle:
        c.execute("""INSERT INTO delivery_vehicle_cases AS q
            (id,brand_id,driver_id,vehicle_id,shift_id,category,message)
            VALUES (%s,%s,%s,%s,%s,'meter',%s)
            ON CONFLICT (brand_id,driver_id,vehicle_id,(coalesce(shift_id,'')),category)
            WHERE decision_id IS NULL DO UPDATE SET message=q.message || ' • ' || EXCLUDED.message""",
            (db.new_id('dvi_'),brand,shift['user_id'],vehicle['id'],sid,message))
    db.audit(c,user['id'],'vehicle.meter_notice' if vehicle else 'vehicle.unassigned_meter',
             'shift',sid,{'message':message,'phase':phase,'reference':reference,'reading':reading})
    return True
