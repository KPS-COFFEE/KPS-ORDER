from unittest.mock import Mock
import pytest
from fastapi import HTTPException
from app import db, morning_manager_vault as vault
from test_central_workdays import central, open_days, inspection
from test_enbishan_dual_brand import dual


def sample():
    legs = [({},dict(id=b,brand_id=b,shift_no=i)) for i,b in enumerate(('kps','enbishan'))]
    rows = [dict(id='driver-'+s['id'], manager_shift_id=s['id'],status='submitted',
                 staffing_ended_at=True,submission={'physical_receipt_id':'original'},
                 bag_id='bag',reference='bag one',destination='manager_vault',receipt='original',
                 received_by='manager',manager_shift_ids=['kps','enbishan']) for _,s in legs]
    c = Mock()
    c.execute.return_value.fetchall.return_value = rows
    return c,legs,rows


def test_one_bag_two_ledgers():
    c,legs,rows = sample()
    assert vault.inspect_bags(c,legs,{'id':'manager'})['bags']==['bag one']
    rows.pop()
    with pytest.raises(HTTPException):
        vault.inspect_bags(c,legs,{'id':'manager'})


@pytest.mark.parametrize('change',[{'staffing_ended_at':None},{'receipt':None},{'status':'open'},
                                   {'received_by':'other'},{'manager_shift_ids':['kps']},
                                   {'bag_id':None},{'submission':{}},{'destination':'branch'}])
def test_missing_or_foreign_receipt_blocks_both(change):
    c,legs,rows = sample()
    rows[1].update(change)
    with pytest.raises(HTTPException):
        vault.inspect_bags(c,legs,{'id':'manager'})


@pytest.mark.postgres
def test_vault_before_count_and_separate_allocation(central):
    _,_,post,_,_=central
    manager,driver=open_days(central)
    prefix='/api/central-operations/workdays/'+driver['shift']['id']
    declared=post('manager',prefix+'/physical-submit',dict(cash_halalas=0,card_halalas=0,
        reason='Synthetic paired duty',vehicle_inspection=inspection(1010),
        handover_branch_id='enbishan-test-1',bag_reference='Morning test bag'))
    receipt=post('manager',prefix+'/physical-receipt',dict(declaration_id=declared['declaration_id'],
        received_halalas=0,confirmed=True,reference='Original receipt'))
    with db.tx() as c:
        info=vault.inspect_bags(c,[(None,s) for s in manager['shifts']],{'id':'dual-manager'})
        assert info['bags']==['Morning test bag']
    path='/api/cash-bags/workdays/'+manager['shift']['id']+'/vault-close'
    post('manager',path,{'confirmed':True})
    with db.tx() as c:
        assert len(c.execute("SELECT id FROM shifts WHERE user_id='dual-manager' AND staffing_ended_at IS NOT NULL AND status='submitted'").fetchall())==2
        assert not c.execute('SELECT 1 FROM shared_driver_closure_allocations').fetchone()
        bag=c.execute('SELECT id FROM driver_cash_bags WHERE declaration_id=%s',(declared['declaration_id'],)).fetchone()
    post('accountant','/api/cash-bags/'+bag['id']+'/count',dict(received_cash_halalas=0,
        card_halalas=0,confirmed=True,reference='Synthetic count'))
    result=post('accountant',prefix+'/physical-allocation',dict(declaration_id=declared['declaration_id'],
        receipt_id=receipt['receipt_id'],confirmed=True,reason='Verified separate zero sales',
        legs=[dict(shift_id=s['id'],counted_halalas=0,received_halalas=0,retained_halalas=0,
                   terminal_total_halalas=0,evidence='No activity verified') for s in driver['shifts']]))
    assert len(result['report_ids'])==2
    with db.tx() as c:
        assert len(c.execute('SELECT id FROM shared_driver_closure_receipts').fetchall())==1
        assert len(c.execute('SELECT id FROM driver_cash_bag_counts').fetchall())==1
