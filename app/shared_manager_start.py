"""One physical morning start, with the existing separate manager ledgers."""
from . import auth, db, multibrand, morning_manager_context as morning, morning_delivery
from . import central_operations, central_workdays, operations as ops


def eligible(c, user):
    if not central_operations.enabled() or user['role'] != 'delivery_manager':
        return False
    other = 'enbishan' if user['brand_id'] == 'kps' else 'kps'
    principal = multibrand.project(c, user, other)
    if not principal:
        return False
    row = c.execute('SELECT settings FROM brands WHERE id=%s AND active', (other,)).fetchone()
    policy = morning_delivery.policy((row or {}).get('settings'))
    return bool(policy['enabled'] and user['id'] in policy['manager_user_ids']
                and set(principal['branch_ids']) & set(policy['execution_branch_ids']))


def start(c, user):
    # Both operations lanes are held before the per-employee admission lock.
    c.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', ('shift:'+user['id'],))
    actor = c.execute("SELECT * FROM users WHERE id=%s AND active AND role='delivery_manager' "
                      "AND invitation_status='active' FOR SHARE", (user['id'],)).fetchone()
    if not actor or not central_operations.enabled():
        raise db.error(403, 'MORNING_PAIR_SCOPE', 'تعذر التحقق من صلاحية المدير على البراندين.')
    if c.execute("SELECT 1 FROM retained_carryovers WHERE user_id=%s AND to_shift_id IS NULL "
                 "AND archived_test_at IS NULL LIMIT 1", (user['id'],)).fetchone():
        raise db.error(403, 'MORNING_CARRYOVER_NOT_ALLOWED', 'راجع اعتماد العهدة السابقة قبل فتح مناوبة الصباح.')
    legs = {}
    for brand in ('kps', 'enbishan'):
        principal = multibrand.project(c, actor, brand)
        if not principal:
            raise db.error(403, 'MORNING_PAIR_SCOPE', 'تعذر التحقق من صلاحية المدير على البراندين.')
        scoped = morning.resolve(c, principal, allow_bootstrap=True)
        ctx = morning.enabled(scoped)
        if brand == user['brand_id'] and scoped['branch_ids'] != user['branch_ids']:
            raise db.error(409, 'MORNING_BRANCH_CHANGED', 'تغير فرع المناوبة. حدّث الصفحة.')
        if ctx.get('bootstrap'):
            if not auth.has_permission(scoped, 'shifts_open'):
                raise db.error(403, 'MORNING_PAIR_SCOPE', 'فتح المناوبة غير مصرح.')
            body = ops.ShiftOpen(kind='manager', delivery_period='morning', branch_ids=scoped['branch_ids'])
            legs[brand] = ops.open_shift_in_tx(c, scoped, body, shared_manager=True)['shift']
        else:
            existing = ops.lock_shift(c, ctx['shift_id'])
            if (not existing or existing['status'] != 'open' or existing.get('staffing_ended_at')
                    or existing.get('manager_admission_ended_at') or central_workdays.association(c, existing['id'])):
                raise db.error(409, 'MORNING_PAIR_STATE', 'تحقق من حالة المناوبة الحالية قبل الفتح.')
            ops.shift_access(c, scoped, existing)
            legs[brand] = existing
    if not legs['kps']['delivery_operational_date'] or legs['kps']['delivery_operational_date'] != legs['enbishan']['delivery_operational_date']:
        raise db.error(409, 'MORNING_PAIR_DATE', 'تختلف أيام التشغيل. راجع المناوبة السابقة.')
    from .morning_workday import group
    group(c, list(legs.values()), legs['kps'], user['id'])
    return {'shift': legs[user['brand_id']], 'shared_morning': True}


def second_window(c, branch_id, now=None):
    """Classify already available Enbishan 1 orders, never extend the storefront clock."""
    from . import service_hours
    now = now or service_hours.now_riyadh()
    if not (12 <= now.hour < 16) or not central_operations.enabled():
        return None
    row = c.execute("SELECT b.*,br.settings AS brand_settings FROM branches b "
                    "JOIN brands br ON br.id=b.brand_id WHERE b.id=%s AND b.brand_id='enbishan' "
                    "AND b.branch_no=1 AND br.active", (branch_id,)).fetchone()
    if not row or not morning_delivery.enabled_for_branch(row, row['brand_settings']):
        return None
    hours = morning_delivery.enbishan_evening_hours(row['settings'].get('delivery_hours'))
    if not hours or not service_hours.hours_open(hours, now):
        return None
    policy = morning_delivery.policy(row['brand_settings'])
    duty = c.execute("""
        SELECT e.id,e.user_id FROM shifts e JOIN shifts k ON k.user_id=e.user_id
          AND k.delivery_operational_date=e.delivery_operational_date
        WHERE e.brand_id='enbishan' AND k.brand_id='kps' AND e.kind='manager' AND k.kind='manager'
          AND e.status='open' AND k.status='open'
          AND e.delivery_window_snapshot->>'period'='morning'
          AND k.delivery_window_snapshot->>'period'='morning'
          AND e.staffing_ended_at IS NULL AND k.staffing_ended_at IS NULL
          AND e.manager_admission_ended_at IS NULL AND k.manager_admission_ended_at IS NULL
          AND e.delivery_operational_date=%s AND e.branch_ids=jsonb_build_array(%s::text)
          AND e.user_id=ANY(%s) ORDER BY e.opened_at DESC,e.id DESC LIMIT 1 FOR SHARE OF e,k
        """, (service_hours.delivery_operational_date(now), branch_id, policy['manager_user_ids'])).fetchone()
    if not duty:
        return None
    actor = c.execute("SELECT * FROM users WHERE id=%s AND active AND role='delivery_manager' "
                      "AND invitation_status='active'", (duty['user_id'],)).fetchone()
    principal = multibrand.project(c, actor, 'enbishan')
    if principal and branch_id in principal['branch_ids']:
        return duty['id']
