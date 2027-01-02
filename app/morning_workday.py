"""Pair approved morning duties without replacing a live shift or its money."""
import logging

from fastapi import HTTPException

from . import central_operations, central_workdays as days, db, multibrand, operations as ops
from . import morning_manager_context as morning, service_hours, auth


def live(row):
    return (row['status'] == 'open' and not row.get('staffing_ended_at')
            and not row.get('manager_admission_ended_at')
            and (row.get('delivery_window_snapshot') or {}).get('period') == 'morning')


def group(c, rows, anchor, actor):
    # Both brand lanes and the shift rows are locked by the caller.
    if (len(rows) != 2 or {s['brand_id'] for s in rows} != {'kps', 'enbishan'}
            or anchor['id'] not in {s['id'] for s in rows}
            or any(not live(s) or s['user_id'] != anchor['user_id'] or s['kind'] != anchor['kind']
                   or s['delivery_operational_date'] != anchor['delivery_operational_date'] for s in rows)):
        raise db.error(409, 'MORNING_PAIR_STATE', 'تحقق من الفرعين وحالة المناوبة.')
    existing = [days.association(c, s['id']) for s in rows]
    if any(existing):
        if all(existing) and existing[0]['id'] == existing[1]['id']:
            return existing[0]['id']
        raise db.error(409, 'MORNING_PAIR_CONFLICT', 'توجد وردية أخرى مرتبطة بالشفت.')
    key = ops.uid()
    c.execute('INSERT INTO central_workdays(id,user_id,kind,anchor_shift_id,created_by) VALUES(%s,%s,%s,%s,%s)',
              (key, anchor['user_id'], anchor['kind'], anchor['id'], actor))
    for s in rows:
        c.execute('INSERT INTO central_workday_legs(workday_id,brand_id,shift_id) VALUES(%s,%s,%s)',
                  (key, s['brand_id'], s['id']))
    db.audit(c, actor, 'central.workday.open', 'central_workday', key,
             {'anchor_shift_id': anchor['id'], 'legs': [s['id'] for s in rows], 'period': 'morning'})
    return key


def complete_driver(c, root, actor):
    if (not central_operations.enabled() or root['kind'] != 'driver' or not live(root)
            or not (root.get('vehicle_log') or {}).get('start')
            or root['vehicle_log'].get('receipt_trial') or days.association(c, root['id'])):
        return False
    parent = days.association(c, root['manager_shift_id'])
    if not parent or parent['kind'] != 'manager':
        return False
    rows = c.execute('SELECT s.* FROM central_workday_legs l JOIN shifts s ON s.id=l.shift_id '
                     'WHERE l.workday_id=%s ORDER BY s.id FOR UPDATE OF s', (parent['id'],)).fetchall()
    if (len(rows) != 2 or not any(s['id'] == root['manager_shift_id'] and s['brand_id'] == root['brand_id']
                                  and s['branch_ids'] == root['branch_ids'] for s in rows)
            or any(not live(s) or s['user_id'] != parent['user_id']
                   or s['delivery_operational_date'] != root['delivery_operational_date'] for s in rows)):
        return False
    driver = c.execute("SELECT * FROM users WHERE id=%s AND active AND role='driver' "
                       "AND invitation_status='active' FOR SHARE", (root['user_id'],)).fetchone()
    if not driver or not auth.has_permission(driver, 'shifts_open'):
        return False
    for s in rows:
        scoped = multibrand.project(c, driver, s['brand_id'])
        if not scoped or not set(s['branch_ids']) <= set(scoped['branch_ids']):
            return False
    peer = next(s for s in rows if s['brand_id'] != root['brand_id'])
    if root.get('closure_authorization') or c.execute(
            "SELECT 1 FROM manager_handovers WHERE status='pending' "
            "AND (from_shift_id=ANY(%s) OR to_shift_id=ANY(%s))",
            ([root['id'], *[s['id'] for s in rows]],)*2).fetchone():
        return False
    principal = multibrand.project(c, driver, peer['brand_id'])
    body = ops.ShiftOpen(kind='driver', manager_shift_id=peer['id'], delivery_period='morning',
                         branch_ids=peer['branch_ids'])
    with days.action():
        other = ops.open_shift_in_tx(c, principal, body, vehicle_anchor=root['id'])['shift']
    if other.get('scheduled_end_at') != root.get('scheduled_end_at'):
        raise db.error(409, 'MORNING_DRIVER_CLOCK', 'تختلف نهاية دوام السائق بين الفرعين.')
    group(c, [root, other], root, actor)
    days.authorized(c, driver, root['id'])
    supervisor = c.execute('SELECT * FROM users WHERE id=%s AND active', (parent['user_id'],)).fetchone()
    if not supervisor:
        raise db.error(409, 'MORNING_DRIVER_MANAGER', 'راجع حالة مدير الصباح.')
    days.authorized(c, supervisor, root['id'], manager=True)
    return True


def evening_branches(c, day, handover_id=None):
    """Continue the physical duty under the recipient's current city and brand grants."""
    if not central_operations.enabled():
        return
    from . import catalog, driver_shift_city
    from .manager_handover_scope import live_principal
    rows = c.execute("""SELECT d.*,h.id transfer_id,h.accepted_by receiver
        FROM manager_handovers h JOIN shifts a ON a.id=h.from_shift_id
        JOIN shifts m ON m.id=h.to_shift_id
        JOIN shifts d ON d.manager_shift_id=m.id AND h.driver_shift_ids ? d.id
        WHERE h.status='accepted' AND h.accepted_by=m.user_id AND m.status='open'
        AND a.delivery_window_snapshot->>'period'='morning'
        AND m.delivery_window_snapshot->>'period'='evening'
        AND d.delivery_window_snapshot->>'period'='morning'
        AND d.kind='driver' AND d.status='open' AND (to_jsonb(d)->>'staffing_ended_at') IS NULL
        AND a.brand_id=m.brand_id AND d.brand_id=m.brand_id
        AND d.delivery_operational_date=%s AND m.delivery_operational_date=d.delivery_operational_date
        AND d.branch_ids=h.branch_ids AND (%s::text IS NULL OR h.id=%s)
        ORDER BY d.id FOR UPDATE OF d,m""", (day,handover_id,handover_id)).fetchall()
    for d in rows:
        manager = ops.lock_shift(c, d['manager_shift_id'])
        driver = live_principal(c, d)
        recipient = live_principal(c, manager)
        if (not driver or not recipient or not driver['active'] or not recipient['active'] or driver['role']!='driver'
                or recipient['role']!='delivery_manager' or d.get('closure_authorization')
                or not d['branch_ids'] or (d.get('vehicle_log') or {}).get('receipt_trial')):
            continue
        permitted = set(manager['branch_ids']) & set(driver['branch_ids']) & set(recipient['branch_ids'])
        original = set(d['branch_ids'])
        if not original < permitted:
            continue
        branches = c.execute("SELECT id,city,settings FROM branches WHERE brand_id=%s AND id=ANY(%s)",
                             (d['brand_id'],sorted(permitted))).fetchall()
        cities = {catalog.normalize_city(b['city'] or '') for b in branches if b['id'] in original}
        if len(cities)!=1:
            continue
        city = next(iter(cities))
        fixed = driver_shift_city.assigned(c,d['user_id'])
        if not city or (fixed and catalog.normalize_city(fixed)!=city):
            continue
        extra = sorted(b['id'] for b in branches if b['id'] not in original
                       and catalog.normalize_city(b['city'] or '')==city
                       and b['settings'].get('active',True) is True
                       and b['settings'].get('delivery_enabled') is True)
        if not extra:
            continue
        bids = d['branch_ids'] + extra
        c.execute('UPDATE shifts SET branch_ids=%s WHERE id=%s',(db.json(bids),d['id']))
        db.audit(c,d['receiver'],'driver.evening_branch_scope','shift',d['id'],
                 {'handover_id':d['transfer_id'],'before':d['branch_ids'],'after':bids,'financial_changes':False})
        logging.getLogger('uvicorn.error').info('Evening driver %s branch count=%s',d['shift_no'],len(bids))


def reconcile():
    """Upgrade only current, still-open simultaneous starts. Never touch closed duties."""
    if not central_operations.enabled():
        return
    with db.tx() as c:
        days.lock_lanes(c)
        today = service_hours.delivery_operational_date()
        evening_branches(c, today)
        rows = c.execute("""SELECT s.* FROM shifts s WHERE kind='manager' AND status='open'
            AND delivery_operational_date=%s AND delivery_window_snapshot->>'period'='morning'
            AND brand_id IN ('kps','enbishan') ORDER BY id FOR UPDATE""", (today,)).fetchall()
        for uid in sorted({s['user_id'] for s in rows}):
            pair = [s for s in rows if s['user_id'] == uid]
            if (len(pair) != 2 or not all(map(live, pair)) or pair[0]['brand_id'] == pair[1]['brand_id']
                    or abs((pair[0]['opened_at']-pair[1]['opened_at']).total_seconds()) > 5):
                continue
            manager = c.execute("SELECT * FROM users WHERE id=%s AND active AND role='delivery_manager'",
                                (uid,)).fetchone()
            if not manager:
                continue
            try:
                with c.transaction():
                    for row in pair:
                        principal = multibrand.project(c, manager, row['brand_id'])
                        scoped = morning.resolve(c, principal, shift_id=row['id']) if principal else None
                        if not scoped or not auth.has_permission(scoped, 'shifts_open'):
                            raise db.error(403, 'MORNING_PAIR_SCOPE', 'صلاحية الشفت غير متاحة.')
                        ops.shift_access(c, scoped, row)
                    group(c, pair, next(s for s in pair if s['brand_id']=='kps'), uid)
                    drivers = c.execute("""SELECT s.* FROM shifts s WHERE kind='driver' AND status='open'
                        AND manager_shift_id=ANY(%s) AND delivery_operational_date=%s
                        ORDER BY id FOR UPDATE""", ([s['id'] for s in pair], today)).fetchall()
                    for root in drivers:
                        if sum(d['user_id']==root['user_id'] for d in drivers) != 1:
                            continue
                        with c.transaction():
                            linked = complete_driver(c, root, root['user_id'])
                            logging.getLogger('uvicorn.error').info('Morning driver %s linked=%s', root['shift_no'], linked)
            except HTTPException as exc:
                logging.warning('Morning link rolled back: %s %s', exc.status_code,
                                exc.detail.get('code') if isinstance(exc.detail, dict) else 'scope')
