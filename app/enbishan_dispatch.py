"""Enbishan 1 morning dispatch for orders opted in at checkout."""
import asyncio
import logging
import time

from fastapi import HTTPException

from . import catalog, db, morning_delivery, morning_manager_context, multibrand
from .morning_dispatch import CAPACITY, TICK_SECONDS, BATCH_SIZE, TICK_BUDGET_SECONDS, _pending

log = logging.getLogger(__name__)


def lock_operations(c, *, wait=True):
    function = 'pg_advisory_xact_lock' if wait else 'pg_try_advisory_xact_lock'
    row = c.execute('SELECT '+function+'(hashtextextended(%s,0)) AS acquired', ('operations:enbishan',)).fetchone()
    return True if wait else row['acquired']


def actual_morning(order):
    snapshot = (order or {}).get('snapshot') or {}
    return bool(order and order.get('brand_id') == 'enbishan' and order.get('service') == 'delivery'
                and snapshot.get('enbishan_morning_auto') is True
                and snapshot.get('delivery_workflow') == 'branch_fulfillment'
                and snapshot.get('delivery_period') == 'morning'
                and not snapshot.get('simulated') and not snapshot.get('morning_trial_id')
                and not str(order.get('id', '')).startswith('TRIAL-'))


def launch_order(c, order):
    if not actual_morning(order):return False
    branch=c.execute('SELECT branch_no,city FROM branches WHERE id=%s AND brand_id=%s', (order['branch_id'],'enbishan')).fetchone()
    return bool(branch and branch['branch_no']==1 and catalog.normalize_city(branch['city'])=='حفر الباطن')


def enrich(c, rows):
    selected={row['id']:row for row in rows if actual_morning(row)}
    if not selected:return
    brand=c.execute("SELECT settings FROM brands WHERE id='enbishan'").fetchone()
    approved=morning_delivery.policy((brand or {}).get('settings'))['manager_user_ids']
    for row in selected.values():
        row.update(morning_driver_accepted=False,morning_task_status=None,morning_driver_name=None)
    tasks=c.execute("SELECT d.id AS driver_id,u.id AS manager_id,t.order_id,t.status,t.accepted_at,d.display_name,EXISTS(SELECT 1 FROM order_events e "
                    "WHERE e.order_id=t.order_id AND e.actor_id=t.driver_id AND e.event_type IN ('task.accepted','task.handover.accepted') "
                    "AND e.details->>'task_id'=t.id) AS driver_confirmed FROM driver_tasks t "
                    "JOIN orders o ON o.id=t.order_id JOIN branches b ON b.id=o.branch_id AND b.brand_id=o.brand_id "
                    "JOIN shifts s ON s.id=t.shift_id JOIN shifts m ON m.id=s.manager_shift_id "
                    "JOIN users d ON d.id=t.driver_id AND d.id=s.user_id JOIN users u ON u.id=m.user_id "
                    "WHERE t.order_id=ANY(%s) AND t.status NOT IN ('delivered','cancelled','transferred','reassigned') "
                    "AND b.branch_no=1 AND replace(b.city,' ','')='حفرالباطن' "
                    "AND s.brand_id='enbishan' AND s.kind='driver' AND s.status='open' AND s.branch_ids ? o.branch_id "
                    "AND s.delivery_window_snapshot->>'period'='morning' AND m.brand_id='enbishan' AND m.kind='manager' "
                    "AND m.status='open' AND m.branch_ids ? o.branch_id "
                    "AND d.active AND d.invitation_status='active' AND d.role='driver' "
                    "AND u.active AND u.invitation_status='active' AND u.role='delivery_manager' "
                    "AND ((s.branch_ids=jsonb_build_array(o.branch_id) AND m.branch_ids=jsonb_build_array(o.branch_id) "
                    "AND m.delivery_window_snapshot->>'period'='morning' "
                    "AND m.id=o.snapshot->>'manager_shift_id' AND u.id=ANY(%s)) "
                    "OR (m.delivery_window_snapshot->>'period'='evening' AND EXISTS ("
                    "SELECT 1 FROM manager_handovers h JOIN shifts prev ON prev.id=h.from_shift_id "
                    "WHERE h.to_shift_id=m.id AND h.status='accepted' AND h.accepted_by=u.id "
                    "AND h.driver_shift_ids ? s.id AND h.branch_ids ? o.branch_id "
                    "AND h.operational_snapshot->'order_ids' ? o.id "
                    "AND prev.brand_id=m.brand_id AND prev.delivery_window_snapshot->>'period'='morning' "
                    "AND prev.id=o.snapshot->>'manager_shift_id'))) "
                    "ORDER BY t.created_at,t.id",
                    (list(selected),approved)).fetchall()
    for task in tasks:
        row=selected[task['order_id']]
        if task['driver_confirmed'] and task['status'] == 'accepted':
            for uid in (task['driver_id'], task['manager_id']):
                raw = c.execute('SELECT * FROM users WHERE id=%s', (uid,)).fetchone()
                employee = multibrand.project(c, raw, 'enbishan')
                if not employee or row['branch_id'] not in employee['branch_ids']:
                    task['driver_confirmed'] = False
                    break
        row.update(morning_driver_accepted=bool(task['status'] in {'accepted','picked_up'} and task['accepted_at'] and task['driver_confirmed']),
                   morning_task_status=task['status'],morning_driver_name=task['display_name'])


def _policy(c):
    row = c.execute("SELECT settings FROM brands WHERE id='enbishan' AND active FOR SHARE").fetchone()
    policy = morning_delivery.policy((row or {}).get('settings'))
    return policy if row and policy['enabled'] and policy['preparer_user_ids'] else None


def try_assign(c, oid):
    """Caller must enter the canonical brand lane before taking any order lock."""
    from . import operations
    lock_operations(c)
    policy = _policy(c)
    if not policy:
        return {'status': 'not_applicable'}
    order = c.execute('SELECT * FROM orders WHERE id=%s FOR UPDATE', (oid,)).fetchone()
    if (not actual_morning(order) or order['preparation_status'] not in {'accepted','preparing','ready'}
            or order['delivery_status'] != 'pending' or order.get('completed_at')):
        return {'status': 'not_applicable'}
    branch = c.execute('SELECT branch_no,city FROM branches WHERE id=%s AND brand_id=%s',
                       (order['branch_id'], 'enbishan')).fetchone()
    if (not branch or branch['branch_no'] != 1 or catalog.normalize_city(branch['city']) != 'حفر الباطن'
            or order['branch_id'] not in policy['execution_branch_ids']):
        return {'status': 'not_applicable'}
    if c.execute("SELECT 1 FROM driver_tasks WHERE order_id=%s AND status NOT IN ('delivered','cancelled','transferred')", (oid,)).fetchone():
        return {'status': 'already_assigned'}
    preferred = (order.get('snapshot') or {}).get('manager_shift_id')
    if not preferred:
        return _pending(c, order, 'no_manager_shift')
    rows = c.execute("SELECT s.id,s.manager_shift_id,count(t.id) FILTER (WHERE t.status NOT IN "
                     "('delivered','cancelled','transferred','reassigned')) AS active_tasks,max(t.created_at) AS last_assignment "
                     "FROM shifts s JOIN users d ON d.id=s.user_id JOIN shifts m ON m.id=s.manager_shift_id "
                     "JOIN users u ON u.id=m.user_id LEFT JOIN driver_tasks t ON t.shift_id=s.id "
                     "WHERE s.brand_id='enbishan' AND s.kind='driver' AND s.status='open' AND s.available "
                     "AND s.delivery_window_snapshot->>'period'='morning' AND s.branch_ids=%s::jsonb "
                     "AND d.active AND d.invitation_status='active' AND d.role='driver' "
                     "AND m.brand_id='enbishan' AND m.kind='manager' AND m.status='open' "
                     "AND m.delivery_window_snapshot->>'period'='morning' AND m.branch_ids=%s::jsonb "
                     "AND u.active AND u.invitation_status='active' AND u.role='delivery_manager' "
                     "AND u.id=ANY(%s) "
                     "AND m.id=%s AND m.manager_admission_ended_at IS NULL GROUP BY s.id "
                     "ORDER BY active_tasks,last_assignment NULLS FIRST,s.opened_at,s.id LIMIT 100",
                     (db.json([order['branch_id']]), db.json([order['branch_id']]),
                      policy['manager_user_ids'], preferred)).fetchall()
    saturated = False
    for row in rows:
        if row['active_tasks'] >= CAPACITY:
            saturated = True
            continue
        try:
            # Keep rollback local if an eligibility or amendment guard rejects a
            # candidate. No partial task/assignment can survive that rejection.
            with c.transaction():
                shift = operations.lock_shift(c, row['id'])
                if (shift.get('vehicle_log') or {}).get('central_vehicle_shift_id'):
                    count = c.execute("SELECT count(*) AS n FROM driver_tasks WHERE driver_id=%s "
                                      "AND status NOT IN ('delivered','cancelled','transferred','reassigned')",
                                      (shift['user_id'],)).fetchone()['n']
                    if count >= CAPACITY:
                        saturated = True
                        continue
                manager = operations.eligible_driver_shift(c, shift, order)
                principal = c.execute('SELECT * FROM users WHERE id=%s', (manager['user_id'],)).fetchone()
                principal = multibrand.project(c, principal, 'enbishan')
                from . import auth
                if not principal:
                    continue
                principal = morning_manager_context.resolve(c, principal, shift_id=manager['id'])
                if not auth.has_permission(principal, 'delivery_assign'):
                    continue
                morning_delivery.authorize_order(c, principal, order)
                result = operations.assign_in_transaction(c, principal, oid,
                    operations.Assignment(driver_shift_id=shift['id'], accept_order=False))
                db.audit(c, principal['id'], 'dispatch.morning_auto_assigned', 'order', oid,
                         {'task_id': result['task']['id'], 'driver_shift_id': shift['id'],
                          'manager_shift_id': manager['id'], 'capacity': CAPACITY, 'automatic': True})
                return {'status': 'assigned', 'task': result['task']}
        except HTTPException as error:
            if error.status_code not in (403, 404, 409):
                raise
    return _pending(c, order, 'capacity' if saturated else 'no_eligible_driver')


def tick():
    """Bounded retry covers driver opening, resumed availability and freed space."""
    with db.tx() as c:
        if not lock_operations(c, wait=False) or not _policy(c):
            return 0
        rows = c.execute("SELECT o.id FROM orders o JOIN branches b ON b.id=o.branch_id AND b.brand_id=o.brand_id "
                         "WHERE o.brand_id='enbishan' AND b.branch_no=1 AND o.service='delivery' "
                         "AND o.preparation_status IN ('accepted','preparing','ready') AND o.delivery_status='pending' AND o.completed_at IS NULL "
                         "AND o.snapshot->>'delivery_period'='morning' AND o.snapshot->>'enbishan_morning_auto'='true' "
                         "AND NOT EXISTS(SELECT 1 FROM driver_tasks t WHERE t.order_id=o.id "
                         "AND t.status NOT IN ('delivered','cancelled','transferred')) "
                         "ORDER BY o.created_at,o.id LIMIT %s", (BATCH_SIZE,)).fetchall()
        assigned = 0
        started = time.monotonic()
        for row in rows:
            if time.monotonic()-started >= TICK_BUDGET_SECONDS:break
            with c.transaction():
                result = try_assign(c, row['id'])
                if result['status'] == 'assigned':
                    assigned += 1
                elif result.get('reason') == 'no_eligible_driver':
                    from .enbishan_shared_morning import retry
                    assigned += retry(c, row['id'])
        return assigned


async def poll_loop():
    from starlette.concurrency import run_in_threadpool
    while True:
        await asyncio.sleep(TICK_SECONDS)
        try:
            await run_in_threadpool(tick)
        except Exception:
            # Database/implementation errors remain visible to operations, and
            # cannot convert a failed assignment into success or lose an order.
            log.exception('Morning Enbishan 1 dispatch retry failed')
