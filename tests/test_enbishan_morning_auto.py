"""Check isolation, real driver acceptance and assignment guards."""
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app import enbishan_dispatch as dispatch, morning_dispatch


def order():
    return dict(id='morning', branch_id='one', brand_id='enbishan', service='delivery',
                delivery_status='pending', preparation_status='accepted',
                snapshot=dict(delivery_period='morning', delivery_workflow='branch_fulfillment',
                              enbishan_morning_auto=True, manager_shift_id='manager'))


@pytest.mark.parametrize('change', [
    {'delivery_period': 'evening'}, {'simulated': True}, {'morning_trial_id': 'test'},
    {'delivery_workflow': 'manager_dispatch'}, {'enbishan_morning_auto': False},
])
def test_excluded_snapshots(change):
    row = order()
    row['snapshot'].update(change)
    assert not dispatch.actual_morning(row)


def test_isolated_by_brand_and_branch():
    row = order()
    assert dispatch.actual_morning(row)
    assert not morning_dispatch.actual_morning(row)
    assert not dispatch.actual_morning(dict(row, brand_id='kps'))
    c = MagicMock()
    c.execute.return_value.fetchone.return_value = dict(branch_no=2, city='حفر الباطن')
    assert not morning_dispatch.launch_order(c, row)


def test_confirmation_is_required(monkeypatch):
    row = order()
    c = MagicMock()
    c.execute.return_value.fetchone.return_value = dict(branch_no=1, city='حفر الباطن', settings={})
    monkeypatch.setattr(dispatch.multibrand, 'project', lambda *args: {'branch_ids': ['one']})
    task = dict(order_id=row['id'], status='accepted', accepted_at=True, driver_confirmed=False,
                display_name='driver', driver_id='driver', manager_id='manager')
    c.execute.return_value.fetchall.return_value = [task]
    with pytest.raises(HTTPException) as error:
        morning_dispatch.require_driver_acceptance(c, row)
    assert error.value.status_code == 409
    task['driver_confirmed'] = True
    morning_dispatch.require_driver_acceptance(c, row)
    assert row['morning_driver_accepted']


@pytest.mark.parametrize('status,existing,expected', [
    ('new', False, 'not_applicable'), ('accepted', True, 'already_assigned'),
    ('accepted', False, 'manager_required'),
])
def test_assignment_guards(monkeypatch, status, existing, expected):
    row = dict(order(), preparation_status=status)
    c = MagicMock()
    monkeypatch.setattr(dispatch, '_policy', lambda _: dict(execution_branch_ids=['one'], manager_user_ids=['manager']))
    c.execute.return_value.fetchone.side_effect = [
        {}, row, dict(branch_no=1, city='حفر الباطن'), existing, None]
    c.execute.return_value.fetchall.return_value = [dict(active_tasks=3)]
    assert dispatch.try_assign(c, row['id'])['status'] == expected
