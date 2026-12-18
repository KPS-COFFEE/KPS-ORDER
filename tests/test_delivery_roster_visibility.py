import unittest
from unittest.mock import patch

from app import operations


class DeliveryRosterVisibility(unittest.TestCase):
    def roster(self, role, morning=False):
        user = dict(role=role, branch_ids=['b'], brand_id='kps')
        if morning:
            user['_morning_manager_context'] = {'shift_id': 'morning'}
        rows = [dict(id=name, active=active, branch_ids=[branch], shift_id='shift',
                     manager_shift_id='other', display_name=name, active_tasks=0)
                for name, active, branch in [('active', True, 'b'), ('paused', False, 'b'),
                                              ('outside', True, 'c')]]
        with patch.object(operations.db, 'tx') as tx, \
             patch('app.multibrand.enabled', return_value=False), \
             patch('app.driver_readiness.ReadinessObservation'), \
             patch('app.driver_readiness.describe', return_value=('available', None, ['b'])), \
             patch('app.driver_readiness.live_status', return_value='offline'), \
             patch('app.driver_readiness.live_counts', side_effect=lambda visible: len(visible)):
            tx.return_value.__enter__.return_value.execute.return_value.fetchall.return_value = rows
            return operations.driver_roster(user)

    def test_only_active_in_scope_for_dispatch(self):
        for role in ('delivery_manager', 'delivery_staff'):
            for morning in (False, True):
                with self.subTest(role=role, morning=morning):
                    result = self.roster(role, morning)
                    self.assertEqual(['active'], [row['id'] for row in result['drivers']])
                    self.assertEqual(1, result['driver_counts'])

    def test_owner_keeps_paused_driver(self):
        self.assertIn('paused', [row['id'] for row in self.roster('owner')['drivers']])
