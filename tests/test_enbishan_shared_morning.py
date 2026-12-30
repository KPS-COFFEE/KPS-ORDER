import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

import app
from app import enbishan_shared_morning as share


class MorningDuty(unittest.TestCase):
    def setUp(self):
        self.manager = dict(id='m',user_id='a',brand_id='enbishan',branch_ids=['e1'],
                            status='open',kind='manager',delivery_operational_date='day',
                            delivery_window_snapshot={'period':'morning'})
        self.order = dict(id='o',branch_id='e1',delivery_operational_date='day',
                          snapshot={'manager_shift_id':'m'})
        self.policy = dict(manager_user_ids=['a'],execution_branch_ids=['e1'])
        self.c = Mock()
        self.root = dict(id='r',user_id='d',branch_ids=['k2'],brand_id='kps',
                         delivery_operational_date='day',vehicle_log={'start':True})
        self.leg = dict(id='l',brand_id='enbishan',branch_ids=['e1'],delivery_operational_date='day')
        self.ops,self.days,self.multi,self.dispatch,self.central,self.db = [Mock() for _ in range(6)]
        self.ops.open_shift_in_tx.return_value={'shift':self.leg}
        self.ops.lock_shift.return_value=self.manager
        self.dispatch._policy.return_value=self.policy
        self.dispatch.try_assign.return_value={'status':'assigned','task':{'shift_id':'l'}}
        self.multi.project.side_effect=lambda c,u,b: dict(id='d',branch_ids=['e1' if b=='enbishan' else 'k2'])
        self.c.execute.return_value.fetchone.side_effect=[{'ok':True},self.order,{'id':'d'},{'id':'a'}]
        self.c.execute.return_value.fetchall.return_value=[self.root]
        self.c.transaction.return_value=nullcontext()
        self.days.action.return_value=nullcontext()
        modules = patch.multiple(app, create=True, operations=self.ops,central_workdays=self.days,
            multibrand=self.multi,central_operations=self.central,enbishan_dispatch=self.dispatch,db=self.db)
        modules.start()
        self.addCleanup(modules.stop)

    def test_duty_scope(self):
        self.assertTrue(share.eligible_manager(self.manager,self.order,self.policy))
        for key,value in [('id','wrong'),('branch_ids',['e2']),('brand_id','kps'),('kind','driver'),
                          ('user_id','other'),('status','closing'),('delivery_operational_date','old'),
                          ('manager_admission_ended_at','ended'),('delivery_window_snapshot',{'period':'evening'})]:
            with self.subTest(key=key):
                self.assertFalse(share.eligible_manager(dict(self.manager,**{key:value}),self.order,self.policy))

    def test_two_ledgers_one_vehicle(self):
        self.assertTrue(share.retry(self.c,'o'))
        self.ops.ShiftOpen.assert_called_once_with(kind='driver',branch_ids=['e1'],delivery_period='morning',manager_shift_id='m')
        self.assertEqual(self.ops.open_shift_in_tx.call_args.kwargs,{'vehicle_anchor':'r'})
        legs=[a.args[1][1:] for a in self.c.execute.call_args_list if 'INSERT INTO central_workday_legs' in a.args[0]]
        self.assertEqual(legs,[('kps','r'),('enbishan','l')])
        self.assertFalse(any('UPDATE shifts' in a.args[0] for a in self.c.execute.call_args_list))
        self.dispatch.try_assign.assert_called_once_with(self.c,'o')

    def test_no_coverage(self):
        self.multi.project.side_effect=None
        self.multi.project.return_value=None
        self.assertFalse(share.retry(self.c,'o'))
        self.ops.open_shift_in_tx.assert_not_called()

    def test_trial(self):
        self.root['vehicle_log']['receipt_trial']=True
        self.assertFalse(share.retry(self.c,'o'))
        self.ops.open_shift_in_tx.assert_not_called()

    def test_disabled(self):
        self.central.enabled.return_value=False
        self.assertFalse(share.retry(self.c,'o'))
        self.c.execute.assert_not_called()

    def test_busy_lane(self):
        self.c.execute.return_value.fetchone.side_effect=[{'ok':False}]
        self.assertFalse(share.retry(self.c,'o'))
        self.ops.open_shift_in_tx.assert_not_called()

    def test_reject_rolls_back_savepoint(self):
        tx=Mock()
        tx.__enter__=Mock()
        tx.__exit__=Mock(return_value=False)
        self.c.transaction.return_value=tx
        self.dispatch.try_assign.return_value={'status':'manager_required'}
        self.assertFalse(share.retry(self.c,'o'))
        self.assertIs(tx.__exit__.call_args.args[0],share.NotAssigned)
