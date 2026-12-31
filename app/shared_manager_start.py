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
    return {'shift': legs[user['brand_id']], 'shared_morning': True}
