"""Confirm one physical close for grouped or legacy morning manager ledgers."""
from fastapi import APIRouter, Depends, Request
from pydantic import Field, StrictBool
from . import auth, db, multibrand, operations as ops, central_workdays as days
from . import morning_manager_context as morning
from .central_operations import enabled
from .manager_day_split import digest

router = APIRouter()
PATH = '/workdays/{sid}/morning-vault'


class Confirmation(ops.OperationBody):
    confirmed: StrictBool
    revision: str = Field(min_length=1, max_length=128)
    note: str = Field(default='', max_length=2000)


def deny():
    raise db.error(403, 'MORNING_VAULT_SCOPE', 'تأكد من صلاحية المدير على مناوبتي الصباح.')


def pair(c, user, sid, *, lock=False):
    context = morning.enabled(user) or {}
    if not enabled() and not lock:
        return []
    if (not enabled() or user['role'] != 'delivery_manager' or context.get('shift_id') != sid
            or context.get('bootstrap') or not auth.has_permission(user, 'shifts_close')):
        deny()
    rows = c.execute("""
        SELECT s.* FROM shifts s JOIN shifts origin
          ON origin.user_id=s.user_id AND origin.delivery_operational_date=s.delivery_operational_date
        WHERE origin.id=%s AND s.user_id=%s AND s.kind='manager'
          AND s.brand_id IN ('kps','enbishan') AND s.status IN ('open','closing','submitted')
          AND s.delivery_window_snapshot->>'period'='morning'
        ORDER BY s.id""" + (' FOR UPDATE OF s' if lock else ''), (sid,user['id'])).fetchall()
    if len(rows) == 1 and rows[0]['id'] == sid and not lock:
        return []
    if (len(rows) != 2 or {s['brand_id'] for s in rows} != {'kps','enbishan'}
            or not any(s['id']==sid and s['brand_id']==user['brand_id'] for s in rows)):
        deny()
    actor = c.execute("SELECT * FROM users WHERE id=%s AND active AND role='delivery_manager'",
                      (user['id'],)).fetchone()
    if not actor:
        deny()
    legs = []
    for s in rows:
        principal = multibrand.project(c, actor, s['brand_id'])
        if not principal:
            deny()
        scoped = morning.resolve(c, principal, shift_id=s['id'])
        ops.shift_access(c, scoped, s)
        if not auth.has_permission(scoped, 'shifts_close'):
            deny()
        legs.append((scoped, s))
    return legs


def inspect_bags(c, legs, user):
    ids = [s['id'] for _,s in legs]
    children = c.execute("""
        SELECT s.id,s.manager_shift_id,s.status,s.staffing_ended_at,s.submission,
               b.id bag_id,b.reference,b.destination,r.id receipt,r.received_by,r.manager_shift_ids
        FROM shifts s
        LEFT JOIN central_workday_legs l ON l.shift_id=s.id
        LEFT JOIN shared_driver_closure_declarations d
          ON d.workday_id=l.workday_id AND d.id=s.submission->>'shared_declaration_id'
        LEFT JOIN shared_driver_closure_receipts r ON r.declaration_id=d.id
        LEFT JOIN driver_cash_bags b ON b.declaration_id=d.id AND b.workday_id=d.workday_id
        WHERE s.manager_shift_id=ANY(%s) AND s.kind='driver' ORDER BY s.id
    """, (ids,)).fetchall()
    bags = {}
    parents = {}
    for row in children:
        if row['status']=='closed' and not row['receipt']:
            continue
        if (row['status'] not in ('submitted','closed') or not row['staffing_ended_at']
                or not row['receipt'] or row['received_by'] != user['id']
                or set(row['manager_shift_ids']) != set(ids)
                or not row['bag_id'] or row['destination'] != 'manager_vault'
                or (row['status']=='submitted' and
                    (row['submission'] or {}).get('physical_receipt_id') != row['receipt'])):
            raise db.error(409,'MORNING_VAULT_PENDING','راجع تقفيلات السائقين المعلقة وربط الأكياس. لا تكرر الاستلام المحفوظ.')
        bags[row['bag_id']] = row['reference']
        parents.setdefault(row['bag_id'], []).append(row['manager_shift_id'])
    if any(sorted(pair_ids) != sorted(ids) for pair_ids in parents.values()):
        raise db.error(409,'MORNING_VAULT_PAIR','راجع ارتباط الكيس بالشفتين قبل الإنهاء.')
    return {'revision':digest([ids, sorted(bags), [(x['id'],x['receipt']) for x in children]]),
            'bags':[bags[k] for k in sorted(bags)],
            'shifts':[{'brand':s['brand_id'],'shift_no':s['shift_no']} for _,s in legs]}


@router.get(PATH)
def preview(sid:str, user=Depends(auth.current_user)):
    with db.tx() as c:
        legs = pair(c,user,sid)
        if not legs:
            return {'paired':False}
        if all(s.get('staffing_ended_at') and (s.get('submission') or {}).get('vault_closure_id') for _,s in legs):
            return {'paired':True,'ended':True}
        return {'paired':True, **inspect_bags(c,legs,user)}


@router.post(PATH)
def finish(sid:str, body:Confirmation, request:Request, user=Depends(auth.current_user)):
    from .cash_bags import VaultClose, record_vault
    from .driver_work_hours import guard_shift_completion
    from .driver_breaks import guard
    if not body.confirmed:
        raise db.error(422,'VAULT_CLOSE_CONFIRMATION','أكد حفظ الأكياس في الخزنة.')
    with db.tx() as c:
        days.lock_lanes(c)
        legs = pair(c,user,sid,lock=True)
        def perform():
            if not any(s['id']==sid and s['status']=='closing' for _,s in legs):
                raise db.error(409,'MORNING_START_CLOSE','ابدأ الإقفال أولًا.')
            if any(s['status'] not in ('open','closing') or s.get('staffing_ended_at')
                   or s.get('manager_admission_ended_at') for _,s in legs):
                raise db.error(409,'VAULT_SHIFT_STATE','تغيرت حالة المناوبة. حدّث الصفحة.')
            current = inspect_bags(c,legs,user)
            if body.revision != current['revision']:
                raise db.error(409,'MORNING_VAULT_CHANGED','تغيرت الأكياس. راجعها قبل التأكيد.')
            for _,s in legs:
                guard_shift_completion(c,s)
                guard(c,s['id'])
            anchor = next(s['id'] for _,s in legs if s['brand_id']=='kps')
            day = days.association(c,anchor)
            if day:
                if (day['user_id'] != user['id'] or day['kind'] != 'manager'
                        or any((days.association(c,s['id']) or {}).get('id') != day['id'] for _,s in legs)):
                    deny()
            else:
                if any(days.association(c,s['id']) for _,s in legs):
                    deny()
                day = {'id':ops.uid(),'anchor_shift_id':anchor,'user_id':user['id'],'kind':'manager'}
                c.execute("INSERT INTO central_workdays(id,user_id,kind,anchor_shift_id,created_by) VALUES(%s,%s,'manager',%s,%s)",
                          (day['id'],user['id'],anchor,user['id']))
                for _,s in legs:
                    c.execute('INSERT INTO central_workday_legs(workday_id,brand_id,shift_id) VALUES(%s,%s,%s)',
                              (day['id'],s['brand_id'],s['id']))
            return record_vault(c,user,day,legs,VaultClose(confirmed=True,note=body.note))
        return db.idempotent(c,user['id'],request.headers.get('Idempotency-Key',''),
                             'morning.vault:'+body.revision,body.model_dump(),perform)
