"""Actual two-brand count -> allocation -> independent driver settlement."""
import pytest
from uuid import uuid4
from app import db, reporting
from test_enbishan_dual_brand import dual
from test_central_workdays import central, open_days, inspection


@pytest.mark.postgres
def test_one_confirmed_count_two_driver_reports(central, monkeypatch):
    monkeypatch.setattr(reporting,'generate_files',lambda *_:None)
    _,actor,post,_,_=central
    with db.tx() as c:
        c.execute('UPDATE branches SET city=%s WHERE id=ANY(%s)',
                  ('حفر الباطن',['kps-branch-1','enbishan-test-1','enbishan-test-2']))
    manager,driver=open_days(central)
    path='/api/central-operations/workdays/'+driver['shift']['id']
    req=post('driver',path+'/request',{'reason':'Synthetic end of shift'})
    post('manager',path+'/decision',{'request_id':req['shift']['closure_authorization']['id'],
         'decision':'approved','reason':'Synthetic approval of end'})
    post('driver',path+'/closing',{})
    dec=post('driver',path+'/physical-submit',{'cash_halalas':0,'card_halalas':0,
        'vehicle_inspection':inspection(1010),'handover_branch_id':'kps-branch-1',
        'bag_reference':'Synthetic bag for both brands','bag_delivered':True})
    post('manager',path+'/physical-receipt',{'declaration_id':dec['declaration_id'],
        'received_halalas':0,'confirmed':True,'reference':'Synthetic manager receipt'})
    post('manager','/api/cash-bags/workdays/'+manager['shift']['id']+'/vault-close',{'confirmed':True})
    def read():
        r=actor('accountant').get(path+'/physical-closure')
        assert r.status_code==200,r.text
        return r.json()
    assert not read().get('exact_count_plan')
    count=post('accountant','/api/cash-bags/'+dec['cash_bag']['id']+'/count',
        {'received_cash_halalas':0,'card_halalas':0,'reference':'Independent count','confirmed':True})
    plan=read()['exact_count_plan']
    assert plan['confirmed_count_id']==count['count_id'] and len(plan['legs'])==2
    post('accountant',path+'/physical-allocation',{**plan,'confirmed_count_id':'stale'},status=409)
    with db.tx() as c:
        assert not c.execute('SELECT 1 FROM shared_driver_closure_allocations WHERE declaration_id=%s',(dec['declaration_id'],)).fetchone()
    key=uuid4().hex
    done=post('accountant',path+'/physical-allocation',plan,key=key)
    assert post('accountant',path+'/physical-allocation',plan,key=key)['report_ids']==done['report_ids']
    with db.tx() as c:
        records=c.execute('SELECT * FROM driver_accounting_settlements WHERE report_id=ANY(%s)',(done['report_ids'],)).fetchall()
        assert len(records)==4
        assert {r['brand_id'] for r in records if r['cash_received_halalas']==0 and r['balance_approved']}=={'kps','enbishan'}
        assert not c.execute('SELECT 1 FROM accounting_daily_closures WHERE manager_shift_id=ANY(%s)',([s['id'] for s in manager['shifts']],)).fetchone()
    for brand in ('kps','enbishan'):
        report=actor('accountant',brand).get('/api/accounting/reports?group=driver_statement')
        assert report.status_code==200,report.text
        settled=[e for e in report.json()['settlements'] if e['id'] in done['report_ids']]
        assert len(settled)==1 and settled[0]['financially_complete'] and not settled[0]['daily_approval_id']


def test_frozen_per_brand_amounts_never_net_or_split_an_ambiguous_float():
    from app.aggregate_driver_closure import exact_count_plan
    shifts=[({},dict(id=b,brand_id=b,user_id='user',staffing_ended_at='ended',status='submitted')) for b in ('kps','enbishan')]
    frozen=[dict(shift_id=b,brand_id=b,expected_halalas=cash,expected_card_halalas=card,permanent_float_halalas=0)
            for b,cash,card in [('kps',1200,450),('enbishan',350,2200)]]
    dec=dict(id='d',workday_id='w',expected_snapshot=frozen,cash_halalas=1550,card_halalas=2650,retained_halalas=0)
    bag=dict(declaration_id='d',workday_id='w',count_id='c',driver_id='user',
             received_cash_halalas=1550,declared_cash_halalas=1550,card_halalas=2650,declared_card_halalas=2650)
    receipt=dict(id='r',declaration_id='d',received_halalas=1550)
    plan=exact_count_plan(dec,receipt,bag,shifts)
    assert [(r['received_halalas'],r['terminal_total_halalas']) for r in plan['legs']]==[(1200,450),(350,2200)]
    for edit in [dict(received_cash_halalas=1549,card_halalas=2651),dict(count_id=None),dict(driver_id='other')]:
        assert exact_count_plan(dec,receipt,{**bag,**edit},shifts) is None
    assert exact_count_plan(dec,receipt,bag,shifts[:1]) is None
    frozen[0]['permanent_float_halalas']=10
    assert exact_count_plan(dec,receipt,bag,shifts) is None
