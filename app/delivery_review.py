"""Vehicle issue inbox, scoped operational approvals and owner reconciliation."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from . import auth, db, driver_checks, fleet, fleet_management

router = APIRouter(prefix="/api/driver-checks/review", tags=["delivery-review"])


def flag_missing_receipt(c, shift, log):
    c.execute(
        """INSERT INTO delivery_vehicle_cases(id,brand_id,driver_id,vehicle_id,shift_id,category,message)
        SELECT %s,brand_id,%s,id,%s,'fuel',%s FROM fleet_vehicles WHERE brand_id=%s AND plate_key=%s
        ON CONFLICT DO NOTHING""",
        (
            db.new_id("dvi_"),
            shift["user_id"],
            shift["id"],
            "تنبيه آلي لمطابقة فاتورة أو مبلغ مفقود / Missing amount or receipt",
            shift["brand_id"],
            fleet_management.plate(log.get("vehicle")),
        ),
    )


def require_reviewer(c, user):
    if user["role"] == "owner":
        return
    if (
        user["role"] == "admin"
        and not user.get("_morning_manager_context")
        and "vehicle_maintenance_manage" not in (user.get("permission_denials") or [])
        and c.execute(
            "SELECT 1 FROM delivery_vehicle_reviewers WHERE brand_id=%s AND actor_id=%s",
            (user["brand_id"], user["id"]),
        ).fetchone()
    ):
        return
    raise db.error(
        403, "REVIEW_FORBIDDEN", "الاعتماد للمالك ومسؤول مراجعة السيارات المكلّف فقط."
    )


def stale():
    raise db.error(
        409,
        "REVIEW_STALE",
        "تغيّر السجل أو سبق اعتماده. حدّث القائمة وتحقق من البيانات. / Refresh and check the latest record.",
    )


class Issue(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    shift_id: str | None = Field(None, max_length=128)
    vehicle_id: str = Field(min_length=1, max_length=128)
    category: Literal["meter", "fuel", "other"]
    message: str = Field(min_length=3, max_length=700, pattern=r"^[^\x00]+$")


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    case_id: str | None = None
    shift_id: str | None = None
    vehicle_id: str
    driver_id: str
    version: str
    action: Literal["correct", "meter", "review", "reject"]
    reason: str = Field(min_length=3, max_length=500, pattern=r"^[^\x00]+$")
    meter: StrictInt | None = Field(None, ge=0, le=9999999)
    correction: fleet.Correction | None = None


def scope(user, alias):
    if user["role"] == "driver":
        return "q.driver_id=%s", [user["id"]]
    if fleet.unrestricted_owner(user):
        return "true", []
    return (
        f"jsonb_array_length({alias}.branch_ids)>0 AND {alias}.branch_ids <@ %s::jsonb",
        [db.json(user.get("branch_ids") or [])],
    )


def assigned(c, user):
    return c.execute(
        """SELECT v.id vehicle_id,v.plate FROM users d JOIN fleet_vehicles v ON v.brand_id=d.brand_id
        AND v.plate_key=regexp_replace(upper(d.vehicle->>'plate'),'[[:space:]]','','g')
        WHERE d.id=%s AND d.brand_id=%s AND d.active AND d.role='driver'""",
        (user["id"], user["brand_id"]),
    ).fetchone()


def version(r):
    return db.digest(
        [
            r[k]
            for k in (
                "driver_id",
                "shift_id",
                "vehicle_id",
                "status",
                "revision",
                "metrics",
                "card_revision",
                "last_review",
                "log_version",
            )
        ]
    )


def records(c, user, lo, hi, single=None):
    clauses, args = fleet.scoped(user)
    if user["role"] == "driver":
        clauses.append("s.user_id=%s")
        args.append(user["id"])
    if single:
        clauses += ["s.id=%s", "v.id=%s", "s.user_id=%s"]
        args.extend(single)
    else:
        clauses.append("""(s.reporting_operational_date BETWEEN %s AND %s OR s.status IN ('open','closing') OR EXISTS(
          SELECT 1 FROM delivery_vehicle_cases q WHERE q.shift_id=s.id AND q.vehicle_id=v.id AND q.decision_id IS NULL))""")
        args.extend([lo, hi])
    sql = (
        """SELECT s.user_id driver_id,s.id shift_id,u.display_name driver_name,v.id vehicle_id,v.plate,
        v.details->>'tank_liters' AS capacity,s.status,s.reporting_operational_date AS day,l.revision,l.multi_vehicle,l.segment_no,
        md5(s.vehicle_log::text) log_version,coalesce(v.details->>'management_revision','0') card_revision,
        coalesce(correction.after_metrics,l.metrics) metrics,
        (SELECT count(*) FROM effective_driver_tasks t WHERE t.shift_id=s.id AND t.status='delivered') deliveries,
        (SELECT z.id FROM delivery_vehicle_decisions z WHERE z.shift_id=s.id AND z.vehicle_id=v.id AND z.action IN ('review','correct')
          ORDER BY z.created_at DESC LIMIT 1) last_review,
        CASE WHEN NOT l.multi_vehicle THEN s.vehicle_log->'refuels' END AS receipts
        """
        + fleet.BASE
        + " WHERE "
        + " AND ".join(clauses)
        + " ORDER BY day DESC,l.received_at DESC"
    )
    rows = c.execute(sql, args).fetchall()
    for r in rows:
        r["version"] = version(r)
        r["metrics"] = summary(r["metrics"])
        receipts = r.pop("receipts") or []
        r["fills"] = len(receipts)
        amounts = [t.get("amount_halalas") for t in receipts]
        if amounts and all(a is not None for a in amounts):
            total = sum(amounts)
            r["amount"] = total / 100
            liters = Decimal(str(r["metrics"].get("liters") or 0))
            r["metrics"]["fuel_alert"] = not 150 * liters <= total <= 265 * liters
        elif amounts:
            r["metrics"]["fuel_alert"] = True
        if user["role"] == "driver":
            r["metrics"].pop("notes", None)
    return rows


def summary(m):
    return {
        k: m.get(k)
        for k in (
            "start_odometer",
            "end_odometer",
            "liters",
            "full_start",
            "full_end",
            "notes",
            "actual_distance",
        )
    }


def cases(c, user, lo, hi):
    condition, params = scope(user, "d")
    if user["role"] != "driver" and not fleet.unrestricted_owner(user):
        condition += " AND (q.shift_id IS NULL OR (s.branch_ids <@ %s::jsonb AND jsonb_array_length(s.branch_ids)>0))"
        params.append(db.json(user.get("branch_ids") or []))
    return c.execute(
        """SELECT q.*,d.display_name driver_name,v.plate,z.action,z.actor_name,z.reason,z.created_at decided_at,
        md5(v.details::text) card_version FROM delivery_vehicle_cases q JOIN users d ON d.id=q.driver_id
        JOIN fleet_vehicles v ON v.id=q.vehicle_id AND v.brand_id=q.brand_id LEFT JOIN shifts s ON s.id=q.shift_id
        LEFT JOIN delivery_vehicle_decisions z ON z.id=q.decision_id
        WHERE q.brand_id=%s AND (q.decision_id IS NULL OR (q.created_at AT TIME ZONE 'Asia/Riyadh')::date BETWEEN %s AND %s)
        AND """
        + condition
        + " ORDER BY q.decision_id IS NULL DESC,q.created_at DESC",
        [user["brand_id"], lo, hi, *params],
    ).fetchall()


@router.get("/inbox")
def inbox(
    start: date | None = None, end: date | None = None, user=Depends(auth.current_user)
):
    today = datetime.now(timezone(timedelta(hours=3))).date()
    lo, hi = start or today.replace(day=1), end or today
    if hi < lo or (hi - lo).days > 62:
        raise db.error(422, "REVIEW_RANGE", "اختر فترة لا تتجاوز 63 يومًا.")
    with db.tx() as c:
        if user["role"] != "driver":
            require_reviewer(c, user)
        elif not auth.has_permission(user, "shifts_view"):
            stale()
        return {
            "rows": records(c, user, lo, hi),
            "unassigned": [] if user["role"]=="driver" else missing_vehicle(c,user),
            "cases": cases(c, user, lo, hi),
            "start": lo,
            "end": hi,
            "assigned": assigned(c, user) if user["role"] == "driver" else None,
            "history": history(c, user, lo, hi)
            if fleet.unrestricted_owner(user)
            else [],
        }


@router.post("/issues")
def issue(body: Issue, request: Request, user=Depends(auth.require_roles("driver"))):
    with db.tx() as c:

        def save():
            if not auth.has_permission(user, "shifts_view"):
                stale()
            if body.shift_id:
                if not records(
                    c, user, None, None, (body.shift_id, body.vehicle_id, user["id"])
                ):
                    stale()
            elif (assigned(c, user) or {}).get("vehicle_id") != body.vehicle_id:
                stale()
            rid = db.new_id("dvi_")
            if not c.execute(
                """INSERT INTO delivery_vehicle_cases(id,brand_id,driver_id,vehicle_id,shift_id,category,message)
                VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
                (
                    rid,
                    user["brand_id"],
                    user["id"],
                    body.vehicle_id,
                    body.shift_id,
                    body.category,
                    body.message,
                ),
            ).fetchone():
                raise db.error(
                    409,
                    "CASE_PENDING",
                    "يوجد بلاغ مفتوح لنفس المشكلة. / Already pending.",
                )
            db.audit(
                c, user["id"], "vehicle.issue", "vehicle_case", rid, body.model_dump()
            )
            return {"id": rid}

        return db.idempotent(
            c,
            user["id"],
            request.headers.get("Idempotency-Key"),
            "delivery.issue:" + user["brand_id"],
            body.model_dump(),
            save,
        )


def reset_card(c, user, b):
    driver = c.execute(
        "SELECT * FROM users WHERE id=%s AND active AND role='driver' AND brand_id=%s",
        (b.driver_id, user["brand_id"]),
    ).fetchone()
    card = c.execute(
        "SELECT *,md5(details::text) card_version FROM fleet_vehicles WHERE id=%s AND brand_id=%s FOR UPDATE",
        (b.vehicle_id, user["brand_id"]),
    ).fetchone()
    if (
        not card
        or not driver
        or not fleet_management.driver_scope(user, driver)
        or card["card_version"] != b.version
        or fleet_management.plate(driver["vehicle"]) != card["plate_key"]
    ):
        stale()
    drivers = c.execute(
        "SELECT * FROM users WHERE brand_id=%s AND role='driver'", (user["brand_id"],)
    ).fetchall()
    if not fleet_management.car_scope(c, user, card, drivers):
        stale()
    if c.execute(
        """SELECT 1 FROM fleet_operating_segments l JOIN shifts s ON s.id=l.shift_id JOIN fleet_vehicles v ON v.id=l.vehicle_id
      WHERE v.plate_key=%s AND s.status!='closed' AND l.returned_at IS NULL""",
        (card["plate_key"],),
    ).fetchone():
        stale()
    old = card["details"].get("odometer_km")
    now = c.execute("SELECT now() n").fetchone()["n"].isoformat()
    checkpoint = dict(
        odometer_km=b.meter,
        recorded_by=user["id"],
        recorded_at=now,
        observed_at=now,
        reason=b.reason,
        source=b.case_id,
        driver_id=b.driver_id,
        previous_odometer_km=old,
    )
    patch = {
        "odometer_km": b.meter,
        "odometer_checkpoint": checkpoint,
        "management_revision": int(card["details"].get("management_revision", 0)) + 1,
    }
    c.execute(
        "UPDATE fleet_vehicles SET details=details||%s WHERE id=%s",
        (db.json(patch), b.vehicle_id),
    )
    c.execute(
        "UPDATE users SET vehicle=vehicle||%s,updated_at=now() WHERE id=%s",
        (db.json({"odometer_km": b.meter}), b.driver_id),
    )
    db.audit(c, user["id"], "fleet.odometer", "vehicle", b.vehicle_id, checkpoint)
    return {"odometer_km": old}


@router.post("/decisions")
def decide(body: Decision, request: Request, user=Depends(auth.current_user)):
    with db.tx() as c:
        require_reviewer(c, user)
        return db.idempotent(
            c,
            user["id"],
            request.headers.get("Idempotency-Key"),
            "delivery.review:" + user["brand_id"],
            body.model_dump(mode="json"),
            lambda: apply(c, user, body),
        )


def apply(c, user, b):
    if b.driver_id == user["id"]:
        stale()
    sid, vid, did = b.shift_id, b.vehicle_id, b.driver_id
    if b.action == "meter":
        c.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
            ("operations:" + user["brand_id"],),
        )
        driver_checks.lock_fleet(c, user)
    if sid:
        c.execute(
            "SELECT id FROM shifts WHERE id=%s AND brand_id=%s FOR UPDATE",
            (sid, user["brand_id"]),
        )
    if b.case_id:
        q = c.execute(
            "SELECT * FROM delivery_vehicle_cases WHERE id=%s AND brand_id=%s AND decision_id IS NULL FOR UPDATE",
            (b.case_id, user["brand_id"]),
        ).fetchone()
        if not q or (q["shift_id"], q["vehicle_id"], q["driver_id"]) != (sid, vid, did):
            stale()
        if not any(x["id"] == b.case_id for x in cases(c, user, date.min, date.min)):
            stale()
    elif not sid or b.action == "reject":
        stale()
    before = {}
    if sid:
        found = records(c, user, None, None, (sid, vid, did))
        if len(found) != 1 or found[0]["version"] != b.version:
            stale()
        r = found[0]
        before = r["metrics"]
    after = before
    if b.action == "correct":
        if not sid or not b.correction or b.correction.reason != b.reason:
            stale()
        row = fleet.log_access(c, user, vid, sid, True)
        if all(
            (
                Decimal(str(before.get(k) or 0)) == b.correction.liters
                if k == "liters"
                else before.get(k) == getattr(b.correction, k)
            )
            for k in (
                "start_odometer",
                "end_odometer",
                "liters",
                "full_start",
                "full_end",
            )
        ):
            stale()
        result = fleet.correct_locked(c, user, vid, sid, row, b.correction, vehicle_review=True)
        after = summary(result["metrics"])
    elif b.action == "meter":
        if b.meter is None or not b.case_id or q["category"] != "meter":
            stale()
        if sid:
            d, s, v = driver_checks.target(c, user, did, allow_closing=True)
            if s["id"] != sid or v["id"] != vid:
                stale()
            before = {
                "odometer_km": driver_checks.shift_vehicle.odometer_floor(
                    s["vehicle_log"]
                )
            }
            driver_checks.save_odometer(
                c,
                user,
                d,
                s,
                v,
                b.meter,
                b.reason,
                b.case_id or "review",
                c.execute("SELECT now() n").fetchone()["n"].isoformat(),
            )
        else:
            before = reset_card(c, user, b)
        after = {"odometer_km": b.meter}
    elif b.action == "review" and (
        not sid or r["status"] not in ("submitted", "closed") or (r["last_review"] and not b.case_id)
    ):
        stale()
    rid = db.new_id("dvr_")
    c.execute(
        """INSERT INTO delivery_vehicle_decisions(id,brand_id,driver_id,vehicle_id,shift_id,actor_id,actor_name,case_id,action,reason,original,approved)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            rid,
            user["brand_id"],
            did,
            vid,
            sid,
            user["id"],
            user["display_name"],
            b.case_id,
            b.action,
            b.reason,
            db.json(before),
            db.json(after),
        ),
    )
    if b.case_id:
        c.execute(
            "UPDATE delivery_vehicle_cases SET decision_id=%s WHERE id=%s",
            (rid, b.case_id),
        )
    db.audit(
        c,
        user["id"],
        "vehicle.review",
        "shift" if sid else "vehicle",
        sid or vid,
        {"decision_id": rid, "action": b.action, "reason": b.reason},
    )
    return {"id": rid}


def history(c, user, lo, hi):
    # Canonical edit events include legacy changes. Do not count their linked approvals twice.
    events = c.execute(
        """SELECT a.action,a.created_at,a.actor_id,u.display_name actor_name,v.plate,a.details,
        coalesce(d.display_name,dr.display_name) driver_name
        FROM audit_events a LEFT JOIN users u ON u.id=a.actor_id
        JOIN fleet_vehicles v ON v.id=CASE WHEN a.action='vehicle_log.correct' THEN a.details->>'vehicle_id' ELSE a.entity_id END
        LEFT JOIN shifts s ON s.id=a.entity_id AND a.action='vehicle_log.correct'
        LEFT JOIN users d ON d.id=s.user_id
        LEFT JOIN users dr ON dr.id=a.details->>'driver_id'
        WHERE a.action IN ('fleet.odometer','vehicle_log.correct','fleet.tank') AND v.brand_id=%s
        AND a.created_at >= (%s::date::timestamp AT TIME ZONE 'Asia/Riyadh')
        AND a.created_at < ((%s::date+1)::timestamp AT TIME ZONE 'Asia/Riyadh')""",
        (user["brand_id"], lo, hi),
    ).fetchall()
    for e in events:
        data = e.pop("details")
        e["reason"] = data.get("reason")
        if e["action"] == "fleet.tank":
            e["original"] = {"capacity": data.get("old_capacity")}
            e["approved"] = {"capacity": data["new_capacity"]}
            continue
        if e["action"] == "fleet.odometer" and not data.get("reason"):
            e["action"] = "reading"
        e["original"] = (
            summary(data["before"])
            if "before" in data
            else {"odometer_km": data.get("previous_odometer_km")}
        )
        e["approved"] = (
            summary(data["after"])
            if "after" in data
            else {"odometer_km": data.get("odometer_km")}
        )
    events += c.execute(
        """SELECT z.action,z.created_at,z.actor_id,z.actor_name,v.plate,d.display_name driver_name,z.reason,z.original,z.approved
        FROM delivery_vehicle_decisions z JOIN users d ON d.id=z.driver_id JOIN fleet_vehicles v ON v.id=z.vehicle_id
        WHERE z.brand_id=%s AND z.action IN ('review','reject') AND (z.created_at AT TIME ZONE 'Asia/Riyadh')::date BETWEEN %s AND %s""",
        (user["brand_id"], lo, hi),
    ).fetchall()
    events += c.execute("""SELECT 'review' AS action,a.created_at,a.actor_id,u.display_name actor_name,
         'دون إسناد' AS plate,d.display_name driver_name,a.details->>'reason' reason,
         jsonb_build_object('odometer_km',n.details->'reading') AS original,
         jsonb_build_object('odometer_km',n.details->'reading') AS approved
         FROM audit_events a JOIN audit_events n ON n.id=a.entity_id AND n.action='vehicle.unassigned_meter'
         JOIN shifts s ON s.id=n.entity_id JOIN users d ON d.id=s.user_id JOIN users u ON u.id=a.actor_id
         WHERE a.action='vehicle.notice_checked' AND s.brand_id=%s
         AND (a.created_at AT TIME ZONE 'Asia/Riyadh')::date BETWEEN %s AND %s""",
         (user["brand_id"],lo,hi)).fetchall()
    return sorted(events, key=lambda e: e["created_at"], reverse=True)


@router.get("/pending")
def pending(user=Depends(auth.current_user)):
    with db.tx() as c:
        if user["role"] == "admin":
            if not c.execute(
                "SELECT 1 FROM delivery_vehicle_reviewers WHERE brand_id=%s AND actor_id=%s",
                (user["brand_id"], user["id"]),
            ).fetchone():
                return {"enabled": False}
        require_reviewer(c, user)
        condition, args = scope(user, "d")
        if not fleet.unrestricted_owner(user):
            condition += " AND (q.shift_id IS NULL OR (s.branch_ids <@ %s::jsonb AND jsonb_array_length(s.branch_ids)>0))"
            args.append(db.json(user.get("branch_ids") or []))
        n = c.execute(
            "SELECT count(*) n FROM delivery_vehicle_cases q JOIN users d ON d.id=q.driver_id LEFT JOIN shifts s ON s.id=q.shift_id WHERE q.brand_id=%s AND q.decision_id IS NULL AND "
            + condition,
            [user["brand_id"], *args],
        ).fetchone()["n"]
        return {"enabled": True, "pending": n + missing_vehicle(c,user,count=True)}


class Tank(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    vehicle_id: str
    revision: StrictInt = Field(ge=0)
    liters: StrictInt = Field(ge=1, le=100)
    source: str = Field(min_length=3, max_length=300, pattern=r"^[^\x00]+$")


@router.post("/tank")
def tank(body: Tank, request: Request, user=Depends(auth.current_user)):
    with db.tx() as c:
        require_reviewer(c, user)

        def save():
            v = c.execute(
                "SELECT * FROM fleet_vehicles WHERE id=%s AND brand_id=%s FOR UPDATE",
                (body.vehicle_id, user["brand_id"]),
            ).fetchone()
            drivers = c.execute(
                "SELECT * FROM users WHERE brand_id=%s AND role='driver'",
                (user["brand_id"],),
            ).fetchall()
            if (
                not v
                or not fleet_management.car_scope(c, user, v, drivers)
                or int(v["details"].get("management_revision", 0)) != body.revision
            ):
                stale()
            before = v["details"].get("tank_liters")
            if before == body.liters:
                stale()
            c.execute(
                "UPDATE fleet_vehicles SET details=details||%s WHERE id=%s",
                (
                    db.json(
                        {
                            "tank_liters": body.liters,
                            "management_revision": body.revision + 1,
                        }
                    ),
                    body.vehicle_id,
                ),
            )
            db.audit(
                c,
                user["id"],
                "fleet.tank",
                "vehicle",
                body.vehicle_id,
                {
                    "reason": body.source,
                    "old_capacity": before,
                    "new_capacity": body.liters,
                },
            )
            return {"vehicle_id": body.vehicle_id, "liters": body.liters}

        return db.idempotent(
            c,
            user["id"],
            request.headers.get("Idempotency-Key"),
            "delivery.tank:" + user["brand_id"],
            body.model_dump(),
            save,
        )


def missing_vehicle(c, user, *, count=False, notice_id=None):
    """A shift with no fleet foreign key still needs a scoped review."""
    condition, args = scope(user, "d")
    if not fleet.unrestricted_owner(user):
        condition += " AND s.branch_ids <@ %s::jsonb AND jsonb_array_length(s.branch_ids)>0"
        args.append(db.json(user.get("branch_ids") or []))
    if notice_id:
        condition += " AND a.id=%s"
        args.append(notice_id)
    fields = "count(*) n" if count else """a.id,a.created_at,a.details->>'message' message,
        s.id shift_id,d.display_name driver_name,s.reporting_operational_date AS day"""
    result = c.execute("SELECT " + fields + """
        FROM audit_events a JOIN shifts s ON s.id=a.entity_id JOIN users d ON d.id=s.user_id
        WHERE a.action='vehicle.unassigned_meter' AND a.entity_type='shift' AND s.brand_id=%s
        AND NOT EXISTS (SELECT 1 FROM audit_events done WHERE done.action='vehicle.notice_checked'
                         AND done.entity_id=a.id AND done.entity_type='meter_notice')
        AND """ + condition + ("" if count else " ORDER BY a.created_at DESC"),
        [user["brand_id"], *args])
    return result.fetchone()["n"] if count else result.fetchall()


class NoticeCheck(BaseModel):
    model_config = ConfigDict(extra="forbid",str_strip_whitespace=True)
    notice_id: str = Field(min_length=1,max_length=128)
    reason: str = Field(min_length=3,max_length=500,pattern=r"^[^\x00]+$")


@router.post("/notice-check")
def check_notice(body: NoticeCheck, request: Request, user=Depends(auth.current_user)):
    with db.tx() as c:
        require_reviewer(c,user)
        def save():
            c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",("vehicle-notice:"+body.notice_id,))
            rows=missing_vehicle(c,user,notice_id=body.notice_id)
            if not rows:
                stale()
            db.audit(c,user["id"],"vehicle.notice_checked","meter_notice",body.notice_id,
                     {"reason":body.reason,"shift_id":rows[0]["shift_id"]})
            return {"checked":True}
        return db.idempotent(c,user["id"],request.headers.get("Idempotency-Key"),
                             "vehicle.notice:"+user["brand_id"],body.model_dump(),save)
