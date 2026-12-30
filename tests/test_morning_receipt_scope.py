import unittest
from unittest.mock import Mock, patch

from app import aggregate_driver_closure as api, morning_manager_context as morning


class MorningReceiptScope(unittest.TestCase):
    def setUp(self):
        self.c = Mock()
        self.user = dict(role='delivery_manager', id='mgr', brand_id='kps',
                         _morning_manager_context={'shift_id': 'm-kps'})
        self.rows = [(dict(brand_id=b), dict(id=b, brand_id=b, manager_shift_id='m-'+b,
                    status='submitted', delivery_operational_date='day',
                    submission={'shared_declaration_id':'dec'}, delivery_window_snapshot={'period':'morning'}))
                     for b in ('kps', 'enbishan')]
        self.snap = [dict(shift_id=b, brand_id=b, manager_shift_id='m-'+b, manager_user_id='mgr')
                     for b in ('kps','enbishan')]
        self.day = dict(kind='driver', id='day', anchor_shift_id='kps')
        for obj, key, result in [
                (api.db, 'error', PermissionError()), (api.auth,'has_permission',True),
                (api.workdays,'authorized',(self.day,self.rows)), (api.ops,'shift_access',None),
                (api,'latest',dict(id='dec',expected_snapshot=self.snap)), (morning,'resolve',self.user)]:
            mock = patch.object(obj, key, return_value=result)
            mock.start()
            self.addCleanup(mock.stop)

    def check_scope(self):
        return api.morning_receipt_scope(self.c, self.user, self.user['brand_id'], 'shifts_delegate_close')

    def test_receipt_from_either_brand_checks_both(self):
        for brand in ('kps','enbishan'):
            self.user.update(brand_id=brand, _morning_manager_context={'shift_id':'m-'+brand})
            _, legs = self.check_scope()
            self.assertEqual([s['id'] for _,s in legs],['kps','enbishan'])
        self.assertEqual(api.ops.shift_access.call_count,4)
        self.assertEqual([x.kwargs['shift_id'] for x in morning.resolve.call_args_list],
                         ['m-kps','m-enbishan']*2)

    def test_foreign_or_stale_pair_denied(self):
        for target, field, value in [
            (self.snap[1],'manager_user_id','other'),(self.snap[0],'manager_shift_id','other'),
            (self.rows[1][1],'status','open'),(self.rows[1][1],'delivery_operational_date','tomorrow'),
            (self.rows[0][1],'submission',{}),(self.rows[1][1],'delivery_window_snapshot',{'period':'evening'}),
            (self.user,'_morning_manager_context',{'shift_id':'other'}),
            (self.user,'_morning_manager_context',{'bootstrap':True})]:
            with patch.dict(target,{field:value}), self.assertRaises(PermissionError):
                self.check_scope()

    def test_second_permission_revoked(self):
        api.auth.has_permission.side_effect = [True, True, False]
        with self.assertRaises(PermissionError):
            self.check_scope()

    def test_accounting_and_submission_not_exposed(self):
        self.assertEqual(morning.ENDPOINTS['aggregate_driver_closure'], {'detail','receive','approve_physical'})
