"""Owner work is derived from current accounting evidence, not mail/read flags."""
from datetime import datetime, date
from time import monotonic
from threading import Lock

from . import auth, db

_cache = {}
_lock = Lock()


def classify(values, *, closed, now, due, decision=None, owner_id=None):
    if not closed:
        return 'manager'
    if decision:
        return decision
    outstanding = values.get('outstanding_receivable_halalas') or values.get('outstanding_payable_halalas')
    if outstanding:
        if values.get('escalation_required') or (owner_id and values.get('followup_user_id') == owner_id):
            return 'owner_followup'
        follow = values.get('followup_due_on')
        if follow:
            return 'late_followup' if now.date() > date.fromisoformat(str(follow)[:10]) else 'waiting'
    if values['stage'] == 'cash_received' and values['period_approval_allowed'] and not outstanding:
        return 'complete'
    if not due or now < due:
        return 'waiting'
    if not values.get('balance_approved'):
        return 'late_balance'
    if not values.get('cash_recorded'):
        return 'late_cash'
    return 'late_variance' if values.get('has_channel_variance') else 'late_review'


def decision_for(c, user, report, values, events):
    from .financial_treatments import custody_actors, PROPOSED, APPROVED, REJECTED
    if not events or report['user_id']==user['id'] or not auth.has_permission(user,'accounting_review'):
        return None
    decided = {e['details'].get('ticket_id') for e in events if e['action'] in (
        'accounting.cash_correction.approved','accounting.cash_correction.rejected')}
    treatments = {e['details'].get('treatment_id') for e in events if e['action'] in (APPROVED,REJECTED)}
    for event in events:
        d = event['details']
        if event['actor_id']==user['id'] or d.get('expected_revision')!=values['revision']:
            continue
        if event['action']=='accounting.cash_correction.requested' and d['ticket_id'] not in decided:
            return 'owner_cash'
        if (event['action']==PROPOSED and d['treatment_id'] not in treatments
                and user['id'] not in custody_actors(c,report)):
            return 'owner_review'
    treatment = values.get('financial_treatment') or {}
    if any(r['status']=='pending' and r['requested_by']!=user['id']
           for r in treatment.get('recoveries',[])) and user['id'] not in custody_actors(c,report):
        return 'owner_recovery'
    return None


def build(c, user):
    from collections import defaultdict
    from .accounting import TZ, driver_settlement_values
    from .accounting_statements import closure_deadline
    from .catalog import normalize_city
    from .financial_treatments import reviewed_values, PROPOSED, APPROVED, REJECTED
    if user['role']!='owner' or user.get('_morning_manager_context') or not auth.has_permission(user,'accounting_reports'):
        return []
    brand = user['brand_id']
    rows=c.execute("""SELECT n.id AS notice_id,n.read_at,r.id,r.brand_id,r.branch_ids,r.user_id,
        r.shift_id,s.shift_no,s.manager_shift_id,s.scheduled_end_at,s.delivery_window_snapshot,
        s.closed_at shift_closed_at,m.shift_no AS manager_no,
        (m.status='closed' OR to_jsonb(m)->>'staffing_ended_at' IS NOT NULL) AS released,
        mu.display_name manager_name,u.display_name driver_name,
        coalesce(m.reporting_operational_date,s.reporting_operational_date,s.delivery_operational_date,
            (s.opened_at AT TIME ZONE 'Asia/Riyadh'-interval '4 hours')::date) AS day,
        r.snapshot->'shift'->'submission'->'closure_exception' AS exception
        FROM report_notifications n JOIN closure_reports r ON r.id=n.report_id AND r.brand_id=n.brand_id
        JOIN shifts s ON s.id=r.shift_id AND s.brand_id=r.brand_id
        JOIN shifts m ON m.id=s.manager_shift_id AND m.brand_id=s.brand_id
        JOIN users mu ON mu.id=m.user_id JOIN users u ON u.id=r.user_id
        WHERE n.recipient_user_id=%s AND n.brand_id=%s AND r.kind='driver'
          AND r.snapshot->'shift'->'submission'->'closure_exception' IS NOT NULL
          AND (%s OR (r.branch_ids <@ %s::jsonb AND m.branch_ids <@ %s::jsonb))
        ORDER BY n.created_at DESC,n.id""",
        (user['id'],brand,not user.get('home_brand_id'),db.json(user.get('branch_ids',[])),
         db.json(user.get('branch_ids',[])))).fetchall()
    if not rows:
        return []
    ids = list({r['id'] for r in rows})
    local={b['id'] for b in c.execute('SELECT id,city FROM branches WHERE brand_id=%s',(brand,)).fetchall()
           if normalize_city(b['city'])=='حفر الباطن'}
    latest={r['report_id']:r for r in c.execute("""SELECT DISTINCT ON (report_id) *
        FROM driver_accounting_settlements WHERE brand_id=%s AND report_id=ANY(%s)
        ORDER BY report_id,revision DESC""",(brand,ids)).fetchall()}
    extensions, events = {}, defaultdict(list)
    for event in c.execute("""SELECT entity_id,action,actor_id,details FROM audit_events
        WHERE entity_type='report' AND entity_id=ANY(%s) AND action=ANY(%s)
        ORDER BY created_at,id""",(ids,[PROPOSED,APPROVED,REJECTED,'accounting.deadline.extended',
        'accounting.cash_correction.requested','accounting.cash_correction.approved',
        'accounting.cash_correction.rejected'])).fetchall():
        if event['action']=='accounting.deadline.extended':
            extensions[event['entity_id']]=event
        else:
            events[event['entity_id']].append(event)
    now=datetime.now(TZ)
    # Load immutable snapshots only for receipts already touched by accounting.
    # Keep each transfer bounded even on large legacy installations.
    result=[]
    reports={}
    seen=set()
    unread=0
    for index,row in enumerate(rows):
        if index % 20 == 0:
            batch=[x['id'] for x in rows[index:index+20] if x['released'] and x['id'] in latest]
            reports={x['id']:x for x in c.execute(
                'SELECT * FROM closure_reports WHERE brand_id=%s AND id=ANY(%s)',(brand,batch)
            ).fetchall()} if batch else {}
        rid=row['id']
        if row['read_at'] is None:
            unread+=1
        if rid in seen:
            continue
        seen.add(rid)
        try:
            due=closure_deadline(row,local,extensions.get(rid))['due_at']
        except ValueError:
            due=None
        last=latest.get(rid)
        values=dict(stage='pending_balance',balance_approved=False,cash_recorded=False,period_approval_allowed=False)
        decision=None
        if row['released'] and last:
            report=reports[rid]
            values=driver_settlement_values(report['snapshot'],last)
            if values['reconciliation_complete']:
                sub=report['snapshot']['shift'].get('submission') or {}
                if sub.get('shared_declaration_id') or any(e['action']==APPROVED for e in events[rid]):
                    values=reviewed_values(c,report,last,user=user)
                else:
                    from .financial_treatments import apply
                    values=apply(values,None)
            decision=decision_for(c,user,report,values,events[rid])
        state=classify(values,closed=row['released'],now=now,due=due,decision=decision,owner_id=user['id'])
        result.append(dict(id=row['notice_id'],report_id=rid,manager_id=row['manager_shift_id'],
            driver=row['driver_name'],manager=row['manager_name'],shift=row['shift_no'],day=str(row['day']),
            brand=brand,status=state,active=state.startswith(('late_','owner_')),
            original_position=unread if row['read_at'] is None and unread<=50 else None,
            due=str(values.get('followup_due_on') or (due.isoformat() if due else '')),
            cash=values.get('cash_variance_halalas'),card=values.get('bank_difference_halalas'),
            net=values.get('net_difference_halalas'),delegated=bool((row['exception'] or {}).get('delegated'))))
    return result


def queue(c,user,*,fresh=False):
    # Short, principal-scoped cache for the high-frequency operations poll.
    # No snapshots, credentials, payment references or raw evidence are cached.
    if user['role']!='owner' or user.get('_morning_manager_context') or not auth.has_permission(user,'accounting_reports'):
        return []
    import os
    if os.getenv('APP_ENV')!='production':
        return build(c,user)
    key=(user['id'],user['brand_id'],user.get('home_brand_id'),tuple(sorted(user.get('branch_ids',[]))),
         auth.has_permission(user,'accounting_review'))
    with _lock:
        expiry,items=_cache.get(key,(0,[]))
        if not fresh and monotonic()<expiry:
            return items
    items=build(c,user)
    with _lock:
        if len(_cache)>=32:
            _cache.clear()
        _cache[key]=(monotonic()+45,items)
    return items
