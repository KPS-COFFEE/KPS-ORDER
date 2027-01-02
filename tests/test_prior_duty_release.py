import unittest
from app.aggregate_driver_closure import rollover_eligible


class TestPreviousDuty(unittest.TestCase):
    def test_balanced_submission_only(self):
        user = dict(role='owner')
        row = dict(id='a', kind='driver', manager_shift_id='m', status='submitted',
                   submission=dict(shared_declaration_id='d', physical_state='awaiting_receipt'))
        legs = [(user, row)]
        snapshot = dict(declaration=dict(id='d', retained_halalas=0, expected_snapshot=[
            dict(shift_id='a', manager_shift_id='m', permanent_float_halalas=0)]),
            cash_bag=dict(destination='manager_vault'), cash_difference_halalas=0,
            card_difference_halalas=0)
        self.assertTrue(rollover_eligible(user, legs, snapshot))
        self.assertFalse(rollover_eligible(dict(role='admin'), legs, snapshot))
        for key in ('receipt','returned','allocation','manager_approval_required',
                    'cash_difference_halalas','card_difference_halalas','staffing_finished'):
            self.assertFalse(rollover_eligible(user, legs, dict(snapshot, **{key:1})), key)
        for change in [dict(status='open'),dict(staffing_ended_at=1),dict(manager_shift_id='other')]:
            self.assertFalse(rollover_eligible(user, [(user,dict(row,**change))], snapshot))
        for bag in [dict(destination='branch'),dict(destination='manager_vault',count_id='x')]:
            self.assertFalse(rollover_eligible(user, legs, dict(snapshot,cash_bag=bag)))
        snapshot['declaration']['retained_halalas']=1
        self.assertFalse(rollover_eligible(user, legs, snapshot))
