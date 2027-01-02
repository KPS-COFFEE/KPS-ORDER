"""Daily review must never certify a deposit or forgive a discrepancy."""
import pytest
from app.accounting_statements import closure_state


def sample():
    return dict(approved_day={'id':'historic'},ready=True,operationally_closed=True,
                expected_driver_count=1,financial_ledger_closed=True,pending_drivers=[],
                drivers=[dict(shift_id='driver',balance_approved=True,cash_recorded=True,
                         period_approval_allowed=True,financially_complete=True,
                         overall_financially_complete=False,bank_matching={'state':'pending'})])


def test_old_approval_keeps_its_bank_requirement():
    card=sample()
    state=closure_state(card)
    assert state['daily_complete'] and not state['final_complete']
    assert state['bank_pending_count']==1
    assert 'bank' in state['final_blockers']
    card['drivers'][0].update(overall_financially_complete=True,bank_matching={'state':'matched'})
    state=closure_state(card)
    assert state['daily_complete'] and state['final_complete']


@pytest.mark.parametrize('field', ['cash_recorded','balance_approved','period_approval_allowed','financially_complete'])
def test_daily_still_requires_driver_evidence(field):
    card=sample()
    card['drivers'][0][field]=False
    assert not closure_state(card)['daily_complete']


@pytest.mark.parametrize('change', [dict(approved_day=None),dict(ready=False),dict(custody_review_pending=True),
    dict(expected_driver_count=2),dict(expected_driver_count=0,drivers=[]),dict(financial_ledger_closed=False),
    dict(operationally_closed=False),dict(blockers=['integrity']),dict(pending_drivers=[{}]),
    dict(outstanding_receivable_halalas=1),dict(outstanding_payable_halalas=1)])
def test_blockers_remain_visible(change):
    assert not closure_state({**sample(),**change})['daily_complete']


def test_staff_count_includes_pending_shifts_and_deduplicates_repeat_duties():
    from app.accounting_statements import distinct_driver_count
    shifts = [{'id': 'first', 'user_id': 'a', 'status': 'closed'},
              {'id': 'second', 'user_id': 'a', 'status': 'submitted'},
              {'id': 'third', 'user_id': 'b', 'status': 'open'}]
    assert distinct_driver_count(shifts) == 2
    assert distinct_driver_count([]) == 0
