from datetime import datetime, timedelta, timezone
from app.closure_attention import classify

NOW = datetime(2027,1,1,12,tzinfo=timezone.utc)
DONE = dict(stage='cash_received',period_approval_allowed=True,balance_approved=True,cash_recorded=True)


def check(v, **kw):
    args=dict(closed=True,now=NOW,due=NOW,owner_id='owner')
    return classify(v,**{**args,**kw})


def test_completed_even_if_late_and_unread():
    assert check(DONE)=='complete'
    assert check(DONE,decision='owner_cash')=='owner_cash'


def test_timing_and_independent_decision():
    v=dict(DONE,period_approval_allowed=False,has_channel_variance=True,net_difference_halalas=0)
    assert check(v)=='late_variance'
    assert check(v,closed=False)=='manager'
    later=NOW+timedelta(minutes=1)
    assert check(v,due=later)=='waiting'
    assert check(v,due=later,decision='owner_review')=='owner_review'
    assert check(dict(v,cash_recorded=False))=='late_cash'
    assert check(dict(v,balance_approved=False))=='late_balance'


def test_approved_days_do_not_clear_unresolved_debt():
    v=dict(DONE,outstanding_receivable_halalas=100,followup_due_on='2027-01-02')
    assert check(v)=='waiting'
    assert check(dict(v,followup_user_id='owner'))=='owner_followup'
    assert check(dict(v,followup_due_on='2026-12-31'))=='late_followup'
