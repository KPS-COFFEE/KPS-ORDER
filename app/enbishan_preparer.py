"""Owner-approved mobile access for Enbishan 1 preparers only."""
from . import db

PREFIX = 'employee_otp_enbprep_'


def branch_one(conn, ids):
    if not isinstance(ids, list) or len(ids) != 1:
        return False
    from .morning_delivery import scope_branch
    row = conn.execute("SELECT branch_no,city FROM branches WHERE id=%s AND brand_id='enbishan'", (ids[0],)).fetchone()
    return bool(row and scope_branch(row, 'enbishan'))


def dedicated(row):
    return bool(row and str(row.get('id','')).startswith('staff_enbprep_'))


def mobile_identity(row):
    return bool(dedicated(row) and row.get('brand_id') == 'enbishan' and row.get('role') == 'branch_manager'
                and row.get('identity_kind') == 'staff_owner_approved' and not row.get('email'))


def eligible(conn, row):
    return bool(mobile_identity(row) and row.get('active') and row.get('invitation_status') == 'active'
                and branch_one(conn, row.get('branch_ids')))


def work_provider(conn, brand):
    # Both the target brand channel and the existing shared four-digit staff
    # service must be certified. Never use a customer OTP as work proof.
    from . import auth, employee_sms
    if brand != 'enbishan':
        raise db.error(403, 'PREPARER_BRAND_REQUIRED', 'الدخول مخصص لمحضر عنبيشن.')
    channel = auth._channel(conn, brand, 'sms')
    if channel['state'] != 'active' or not channel['enabled'] or not channel['delivery_proven_at']:
        raise db.error(503, 'EMPLOYEE_SMS_NOT_CERTIFIED', 'قناة الجوال غير مفعلة لعنبيشن.')
    return employee_sms.provider_ready(conn, 'kps')
