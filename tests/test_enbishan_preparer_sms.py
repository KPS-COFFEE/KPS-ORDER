from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app import enbishan_preparer as prep, auth, employee_sms


def user():
    return dict(id='staff_enbprep_example', brand_id='enbishan', role='branch_manager',
                identity_kind='staff_owner_approved', email=None, active=True,
                invitation_status='active', branch_ids=['one'])


@pytest.mark.parametrize('change', [
    dict(id='staff_legacy'), dict(active=False), dict(brand_id='kps'), dict(role='driver'),
    dict(role='owner'), dict(invitation_status='pending_email'), dict(branch_ids=[]),
    dict(branch_ids=['one','two']), dict(identity_kind='pending_email'), dict(email='test@example.org')
])
def test_scoped_mobile_identity(change):
    c = MagicMock()
    c.execute.return_value.fetchone.return_value = dict(branch_no=1, city='حفر الباطن')
    assert prep.eligible(c, user())
    assert not prep.eligible(c, user() | change)
    c.execute.return_value.fetchone.return_value = dict(branch_no=2, city='حفر الباطن')
    assert not prep.eligible(c, user())


def test_require_certified_channels(monkeypatch):
    channel = dict(state='active', enabled=True, delivery_proven_at=None)
    monkeypatch.setattr(auth, '_channel', lambda *args: channel)
    service = MagicMock(return_value='tawked')
    monkeypatch.setattr(employee_sms, 'provider_ready', service)
    with pytest.raises(HTTPException):
        prep.work_provider(None, 'kps')
    with pytest.raises(HTTPException):
        prep.work_provider(None, 'enbishan')
    service.assert_not_called()
    channel.update(delivery_proven_at=True)
    assert prep.work_provider(None, 'enbishan') == 'tawked'
    service.assert_called_once_with(None, 'kps')


def test_no_other_order_access():
    row = dict(brand_id='enbishan', branch_id='one', service='delivery',
               snapshot=dict(delivery_period='morning', enbishan_morning_auto=True))
    assert auth.can_access_order(user(), row, None)
    for change in (dict(brand_id='kps'), dict(branch_id='two'), dict(snapshot={}),
                   dict(snapshot={'delivery_period':'evening'})):
        assert not auth.can_access_order(user(), row | change, None)
