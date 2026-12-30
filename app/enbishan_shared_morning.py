"""Join an eligible physical morning duty to a separate Enbishan ledger.

Only the Enbishan retry worker calls this, under its operations lock. No
client-provided shift, user, brand or branch overrides are accepted.
"""
from fastapi import HTTPException


class NotAssigned(Exception):
    pass


def attach(c, root, manager, order):
    from . import operations as ops, central_workdays as days, multibrand, db
    driver = c.execute("SELECT * FROM users WHERE id=%s AND active AND role='driver' "
                       "AND invitation_status='active'", (root['user_id'],)).fetchone()
    actor = multibrand.project(c, driver, 'enbishan')
    home = multibrand.project(c, driver, 'kps')
    if (not actor or not home or order['branch_id'] not in actor['branch_ids']
            or not set(root['branch_ids']) <= set(home['branch_ids'])):
        raise NotAssigned
    days.require_enabled(actor, 'shifts_open')
    multibrand.dedication_guard(c, actor['id'], 'enbishan')
    with days.action():
        leg = ops.open_shift_in_tx(c, actor, ops.ShiftOpen(
            kind='driver', branch_ids=[order['branch_id']], delivery_period='morning',
            manager_shift_id=manager['id']), vehicle_anchor=root['id'])['shift']
    if (leg['branch_ids'] != [order['branch_id']]
            or leg['delivery_operational_date'] != root['delivery_operational_date']):
        raise NotAssigned
    if root.get('scheduled_end_at') != leg.get('scheduled_end_at'):
        raise NotAssigned
    day = ops.uid()
    c.execute("INSERT INTO central_workdays(id,user_id,kind,anchor_shift_id,created_by) "
              "VALUES(%s,%s,'driver',%s,%s)", (day, actor['id'], root['id'], manager['user_id']))
    for shift in (root, leg):
        c.execute("INSERT INTO central_workday_legs(workday_id,brand_id,shift_id) VALUES(%s,%s,%s)",
                  (day, shift['brand_id'], shift['id']))
    days.authorized(c, driver, root['id'])
    supervisor = c.execute('SELECT * FROM users WHERE id=%s AND active', (manager['user_id'],)).fetchone()
    if not supervisor:
        raise NotAssigned
    days.authorized(c, supervisor, root['id'], manager=True)
    db.audit(c, manager['user_id'], 'dispatch.enbishan_shared_morning', 'central_workday', day,
             {'automatic': True, 'anchor': root['id'], 'ledger': leg['id'], 'order': order['id']})
    return leg['id']


def retry(c, oid):
    from . import central_operations, enbishan_dispatch as dispatch, operations as ops, db
    if not central_operations.enabled():
        return False
    # Never wait for KPS traffic. Both brand lanes are now held in sorted order.
    if not c.execute("SELECT pg_try_advisory_xact_lock(hashtextextended('operations:kps',0)) AS ok").fetchone()['ok']:
        return False
    order = c.execute('SELECT * FROM orders WHERE id=%s FOR UPDATE', (oid,)).fetchone()
    if not dispatch.launch_order(c, order):
        return False
    manager = ops.lock_shift(c, order['snapshot']['manager_shift_id'])
    if not eligible_manager(manager, order, dispatch._policy(c)):
        return False
    candidates = c.execute("""
        SELECT s.* FROM shifts s JOIN shifts m ON m.id=s.manager_shift_id
        JOIN branches b ON b.brand_id='kps' AND s.branch_ids=jsonb_build_array(b.id)
        WHERE s.kind='driver' AND s.brand_id='kps' AND s.status='open' AND s.available
          AND s.delivery_window_snapshot->>'period'='morning'
          AND s.delivery_operational_date=%s AND m.delivery_operational_date=s.delivery_operational_date
          AND m.user_id=%s AND m.kind='manager' AND m.brand_id='kps' AND m.status='open'
          AND m.manager_admission_ended_at IS NULL AND m.delivery_window_snapshot->>'period'='morning'
          AND m.branch_ids=s.branch_ids AND b.branch_no=2 AND replace(b.city,' ','')='حفرالباطن'
          AND (SELECT count(*) FROM driver_tasks t WHERE t.driver_id=s.user_id
               AND t.status NOT IN ('delivered','cancelled','transferred','reassigned')) < %s
          AND s.closure_authorization IS NULL AND s.staffing_ended_at IS NULL
          AND NOT EXISTS (SELECT 1 FROM central_workday_legs WHERE shift_id=s.id)
          AND NOT EXISTS (SELECT 1 FROM shifts x WHERE x.user_id=s.user_id AND x.id<>s.id
                          AND x.status IN ('open','closing'))
          AND NOT EXISTS (SELECT 1 FROM manager_handovers h WHERE h.status='pending'
                          AND (h.from_shift_id IN (s.id,m.id,%s) OR h.to_shift_id IN (s.id,m.id,%s)))
        ORDER BY s.opened_at,s.id LIMIT 10 FOR UPDATE OF s,m SKIP LOCKED
        """, (manager['delivery_operational_date'],manager['user_id'],dispatch.CAPACITY,manager['id'],manager['id'])).fetchall()
    for root in candidates:
        vehicle = root.get('vehicle_log') or {}
        if not vehicle.get('start') or vehicle.get('receipt_trial') or vehicle.get('central_vehicle_shift_id'):
            continue
        try:
            with c.transaction():
                sid = attach(c, root, manager, order)
                result = dispatch.try_assign(c, oid)
                if result['status'] != 'assigned' or result['task']['shift_id'] != sid:
                    raise NotAssigned
                return True
        except NotAssigned:
            continue
        except HTTPException as exc:
            if exc.status_code not in (403,404,409):
                raise
    return False


def eligible_manager(manager, order, policy):
    return bool(manager and policy and manager['brand_id']=='enbishan'
                and manager['kind']=='manager' and manager['status']=='open'
                and manager['id']==order['snapshot'].get('manager_shift_id')
                and manager['user_id'] in policy['manager_user_ids']
                and manager['branch_ids']==[order['branch_id']]
                and order['branch_id'] in policy['execution_branch_ids']
                and not manager.get('manager_admission_ended_at')
                and (manager.get('delivery_window_snapshot') or {}).get('period')=='morning'
                and manager['delivery_operational_date']
                and manager['delivery_operational_date']==order['delivery_operational_date'])
