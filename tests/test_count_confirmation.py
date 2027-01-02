"""Validate exact count policy independently of database fixtures."""
from datetime import datetime, timezone
from types import SimpleNamespace
import pytest


def test_generated_count_note_is_bound_to_actual_receipt(monkeypatch):
    from app import accounting as a
    from fastapi import HTTPException
    count = dict(id='count', driver_id='d', created_at=datetime(2026,12,18,22,tzinfo=timezone.utc),
                 declared_cash_halalas=1000,received_cash_halalas=1000,custody_cash=1000,
                 declared_card_halalas=2000,card_halalas=2000)
    result = [count]
    db = SimpleNamespace(execute=lambda *args: SimpleNamespace(fetchall=lambda:result))
    row = dict(kind='driver',shift_id='s',user_id='d',snapshot={})
    values = dict(cash_recorded=False,balance_approved=False,cash_due_halalas=1000,
                  system_cash_halalas=1000,bank_halalas=2000,system_bank_halalas=2000)
    monkeypatch.setattr(a,'driver_settlement_values',lambda *_: values)
    body = SimpleNamespace(note='تأكيد مطابق للجرد · count',cash_due_halalas=1000,bank_halalas=2000)
    def verify(receipt=False):
        a.verify_count_confirmation(db,row,None,body,receipt)
    verify()
    for key,value in [('cash_due_halalas',999),('bank_halalas',2001)]:
        original=getattr(body,key)
        setattr(body,key,value)
        with pytest.raises(HTTPException):
            verify()
        setattr(body,key,original)
    values['balance_approved']=True
    body.cash_received_halalas=1000
    body.receipt_reference='count'
    body.received_on=datetime(2026,12,19).date()
    verify(True)
    for key,value in [('received_cash_halalas',999),('card_halalas',2001),('driver_id','x'),('custody_cash',0)]:
        original=count[key]
        count[key]=value
        with pytest.raises(HTTPException):
            verify(True)
        count[key]=original
    result.clear()
    with pytest.raises(HTTPException):
        verify(True)
