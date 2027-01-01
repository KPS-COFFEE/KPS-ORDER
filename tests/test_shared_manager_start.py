"""Real isolated morning shift starts, no production accounts."""
from datetime import datetime
import pytest
from app import db, service_hours, morning_delivery, operations
from test_central_workdays import central
from test_enbishan_dual_brand import dual


@pytest.mark.postgres
@pytest.mark.parametrize('brand,hour,blocked', [
    ('kps', 7, False), ('enbishan', 10, False), ('kps', 13, False), ('kps', 10, True)])
def test_shared_morning_start(central, monkeypatch, brand, hour, blocked):
    client, actor, post, _, _ = central
    clock = datetime(2026, 12, 31, hour, tzinfo=operations.RIYADH)
    monkeypatch.setattr(service_hours, 'now_riyadh', lambda: clock)
    with db.tx() as c:
        c.execute("UPDATE users SET invitation_status='active' WHERE id='dual-manager'")
        branch = c.execute("SELECT id FROM branches WHERE brand_id='kps' AND branch_no=2").fetchone()
        if not branch:
            c.execute("INSERT INTO branches(id,branch_no,source_id,brand_id,name,city,settings) "
                      "SELECT 'test-k2',2,'test-k2','kps','Test','حفر الباطن',settings FROM branches WHERE id='kps-branch-1'")
        k = branch['id'] if branch else 'test-k2'
        c.execute("UPDATE users SET branch_ids=%s WHERE id='dual-manager'", (db.json([k]),))
        for b, bid in [('kps', k), ('enbishan', 'enbishan-test-1')]:
            config = dict(enabled=True, manager_user_ids=['dual-manager'], execution_branch_ids=[bid])
            c.execute("UPDATE brands SET settings=jsonb_set(settings,'{morning_delivery}',%s) WHERE id=%s",
                      (db.json(config), b))
            c.execute("UPDATE branches SET city='حفر الباطن',settings=settings||%s::jsonb WHERE id=%s",
                      (db.json(dict(active=True, delivery_enabled=not (blocked and b=='enbishan'))), bid))
    actor('manager', brand).headers['X-Delivery-Period'] = 'morning'
    view = client.get('/api/session').json()['user']['delivery_context']
    assert view['bootstrap'] and view['shared_morning']
    body = dict(kind='manager', delivery_period='morning', branch_ids=view['branch_ids'])
    result = post('manager', '/api/shifts', body, brand, status=409 if blocked else 200)
    with db.tx() as c:
        rows = c.execute("SELECT * FROM shifts WHERE user_id='dual-manager'").fetchall()
        if blocked:
            assert not rows
            return
        assert result['shared_morning'] and result['shift']['brand_id'] == brand
        assert len(rows)==2 and {r['brand_id'] for r in rows}=={'kps','enbishan'}
        assert all(r['opening_halalas']==0 and r['status']=='open' for r in rows)
        assert len({r['delivery_operational_date'] for r in rows})==1
        from app import central_workdays as days
        assert len({days.association(c,r['id'])['id'] for r in rows}) == 1
        branch = c.execute("SELECT * FROM branches WHERE id='enbishan-test-1'").fetchone()
        settings = c.execute("SELECT settings FROM brands WHERE id='enbishan'").fetchone()['settings']
        assert morning_delivery.active(branch, settings, clock) == (9 <= hour < 12)
        from app.shared_manager_start import second_window
        hours = [{'days': list(range(7)), 'start': '13:00', 'end': '23:00'}]
        c.execute("UPDATE branches SET settings=jsonb_set(settings,'{delivery_hours}',%s) WHERE id='enbishan-test-1'",
                  (db.json(hours),))
        en = next(r['id'] for r in rows if r['brand_id']=='enbishan')
        assert second_window(c, 'enbishan-test-1', clock.replace(hour=12)) is None
        assert second_window(c, 'enbishan-test-1', clock.replace(hour=13)) == en
        assert second_window(c, 'enbishan-test-1', clock.replace(hour=15, minute=0)) == en
        assert second_window(c, 'enbishan-test-1', clock.replace(hour=15, minute=59, second=59)) == en
        assert second_window(c, 'enbishan-test-1', clock.replace(hour=16)) is None
        assert second_window(c, 'enbishan-test-2', clock.replace(hour=13)) is None
    for b in ('enbishan','kps'):
        current = actor('manager', b).get('/api/session').json()['user']['delivery_context']
        assert current['shift_id'] == next(r['id'] for r in rows if r['brand_id']==b)

    from test_central_workdays import inspection
    from app import morning_workday
    client.headers.pop('X-Delivery-Period', None)
    with db.tx() as c:
        c.execute("UPDATE users SET branch_ids=%s, invitation_status='active' WHERE id='dual-driver'",
                  (db.json([k]),))
        # Limited general account with independently approved morning capabilities.
        from app import auth, morning_manager_context
        restricted = c.execute("UPDATE users SET permission_denials=%s WHERE id='dual-manager' RETURNING *",
                               (db.json(['delivery_assign','shifts_open']),)).fetchone()
        from app import multibrand
        for r in rows:
            projected = multibrand.project(c, restricted, r['brand_id'])
            scoped = morning_manager_context.resolve(c, projected, shift_id=r['id'])
            for permission in ('delivery_assign','shifts_open'):
                assert not auth.has_permission(projected, permission)
                assert auth.has_permission(scoped, permission)
        # Reproduce the old client starting on a single manager ledger.
        parent = next(r for r in rows if r['brand_id']==brand)
        actor_row = c.execute("SELECT * FROM users WHERE id='dual-driver'").fetchone()
        from app import multibrand
        principal = multibrand.project(c, actor_row, brand)
        first = operations.open_shift_in_tx(c, principal, operations.ShiftOpen(
            kind='driver', manager_shift_id=parent['id'], vehicle_inspection=inspection()))['shift']
    morning_workday.reconcile()
    with db.tx() as c:
        assert not morning_workday.complete_driver(c, first, 'dual-driver')
        drivers = c.execute("SELECT * FROM shifts WHERE user_id='dual-driver'").fetchall()
        assert len(drivers)==2
        assert {d['manager_shift_id'] for d in drivers} == {r['id'] for r in rows}
        assert all(days.association(c,d['id'])['anchor_shift_id']==first['id'] for d in drivers)
        assert all(d['opening_halalas']==0 and d['status']=='open' for d in drivers)
        assert sum(bool(d['vehicle_log'].get('start')) for d in drivers)==1
    for b in ('kps','enbishan'):
        session = actor('manager', b)
        session.headers['X-Delivery-Period'] = 'morning'
        roster = session.get('/api/operations/drivers').json()['drivers']
        matches = [r for r in roster if r['id']=='dual-driver']
        assert len(matches)==1
        assert matches[0]['manager_shift_id']==next(r['id'] for r in rows if r['brand_id']==b)
        assert matches[0]['live_status']=='available'

    # Seed an already-open receiving duty independently of evening opening hours.
    from test_central_handovers import parents
    with db.tx() as c:
        c.execute("""INSERT INTO users(id,display_name,role,brand_id,branch_ids,invitation_status)
                     VALUES ('dual-relief','Evening','delivery_manager','kps',%s,'active')""", (db.json([k]),))
        c.execute("""INSERT INTO staff_brand_memberships(user_id,brand_id,branch_ids,granted_by)
                     VALUES ('dual-relief','enbishan',%s,'dual-owner')""", (db.json(['enbishan-test-1']),))
        for r in rows:
            c.execute("""INSERT INTO shifts(id,kind,user_id,brand_id,branch_ids,opening_halalas,
                         delivery_operational_date,delivery_window_snapshot)
                         VALUES (%s,'manager','dual-relief',%s,%s,0,%s,%s)""",
                      ('relief-'+r['brand_id'],r['brand_id'],db.json(r['branch_ids']),
                       r['delivery_operational_date'],db.json({'period':'evening'})))
        c.execute("""INSERT INTO central_workdays(id,user_id,kind,anchor_shift_id,created_by)
                     VALUES ('relief','dual-relief','manager','relief-kps','dual-relief')""")
        for b in ('kps','enbishan'):
            c.execute("INSERT INTO central_workday_legs(workday_id,brand_id,shift_id) VALUES ('relief',%s,%s)",
                      (b,'relief-'+b))
        # The branch must still see genuine driver acceptance after the transfer.
        for d in drivers:
            b = d['brand_id']
            snap = dict(delivery_period='morning',delivery_workflow='branch_fulfillment',
                        enbishan_morning_auto=(b=='enbishan'),manager_shift_id=d['manager_shift_id'],items=[])
            c.execute("""INSERT INTO orders(id,brand_id,branch_id,customer_id,service,preparation_status,
                         delivery_status,payment_method,subtotal_halalas,delivery_fee_halalas,total_halalas,snapshot,customer)
                         VALUES (%s,%s,%s,%s,'delivery','accepted','accepted','cash',1000,0,1000,%s,'{}')""",
                      ('transfer-'+b,b,d['branch_ids'][0],'dual-'+b+'-customer',db.json(snap)))
            c.execute("""INSERT INTO driver_tasks(id,order_id,driver_id,shift_id,status,assigned_by,accepted_at)
                         VALUES (%s,%s,'dual-driver',%s,'accepted','dual-manager',now())""",
                      ('task-'+b,'transfer-'+b,d['id']))
            db.event(c,'transfer-'+b,'dual-driver','task.accepted',{'task_id':'task-'+b})
        before = c.execute("SELECT * FROM custody_events ORDER BY id").fetchall()
    pending = post('manager','/api/shifts/'+parent['id']+'/handover-manager',
                   dict(reason='Morning to evening',target_manager_shift_id='relief-'+brand),brand)
    assert pending['status']=='pending' and pending['cash_transferred'] is False
    assert parents()=={r['brand_id']:r['id'] for r in rows}
    client.headers.pop('X-Delivery-Period', None)
    accepted = post('relief','/api/central-operations/manager-handovers/'+pending['handover_id']+'/accept',{})
    assert accepted['status']=='accepted' and not accepted['cash_transferred']
    assert parents()=={b:'relief-'+b for b in ('kps','enbishan')}
    with db.tx() as c:
        assert c.execute("SELECT * FROM custody_events ORDER BY id").fetchall()==before
        assert all(operations.lock_shift(c, d['id'])['status']=='open' for d in drivers)

        from app import morning_dispatch
        for b in ('kps','enbishan'):
            order = c.execute("SELECT * FROM orders WHERE id=%s", ('transfer-'+b,)).fetchone()
            morning_dispatch.require_driver_acceptance(c,order)
            assert order['morning_driver_accepted']
        # The receiving KPS duty covers multiple branches, unlike the driver.
        c.execute("UPDATE users SET branch_ids=%s WHERE id='dual-relief'", (db.json([k,'kps-branch-1']),))
        c.execute("UPDATE shifts SET branch_ids=%s WHERE id='relief-kps'", (db.json([k,'kps-branch-1']),))
        c.execute("UPDATE users SET branch_ids=%s WHERE id='dual-driver'", (db.json([k,'kps-branch-1']),))
        c.execute("""UPDATE branches SET city='حفر الباطن',settings=settings||%s::jsonb
                     WHERE id='kps-branch-1'""",(db.json(dict(active=True,delivery_enabled=True)),))
        morning_workday.evening_branches(c, rows[0]['delivery_operational_date'])
        morning_workday.evening_branches(c, rows[0]['delivery_operational_date'])
        driver = next(d for d in drivers if d['brand_id']=='kps')
        shift = operations.lock_shift(c,driver['id'])
        assert shift['branch_ids']==[k,'kps-branch-1']
        evening = dict(brand_id='kps',branch_id='kps-branch-1',snapshot={'delivery_period':'evening'})
        assert operations.eligible_driver_shift(c,shift,evening)['id']=='relief-kps'
        received = c.execute("SELECT * FROM orders WHERE id='transfer-kps'").fetchone()
        morning_dispatch.require_driver_acceptance(c,received)
        assert operations.eligible_driver_shift(c,shift,received)['id']=='relief-kps'
        from fastapi import HTTPException
        with pytest.raises(HTTPException):
            operations.eligible_driver_shift(c,shift,dict(received,id='not-received'))


def test_late_morning_ledger_needs_review_for_prior_orders():
    from app.morning_dispatch import needs_manual_review
    now = datetime(2027, 1, 1, 16, tzinfo=operations.RIYADH)
    shift = dict(vehicle_log={'central_vehicle_shift_id':'anchor'}, opened_at=now)
    order = dict(created_at=now.replace(hour=14))
    assert needs_manual_review(shift, order)
    assert not needs_manual_review(dict(shift, opened_at=now.replace(hour=15)), order)
    assert not needs_manual_review(dict(shift, vehicle_log={}), order)
    assert not needs_manual_review(shift, dict(created_at=now))
