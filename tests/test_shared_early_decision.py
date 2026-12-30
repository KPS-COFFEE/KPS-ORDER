import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

from app import driver_closure as closure


class SharedEarlyDecisionTest(unittest.TestCase):
    def setUp(self):
        self.rows = [({'brand_id': brand}, dict(id=brand, status='open', scheduled_end_at=None,
            closure_authorization=dict(id='req-'+brand, status='requested', requested_at='same-tx',
                                       scheduled_end_at=None))) for brand in ('kps', 'enbishan')]
        self.days = SimpleNamespace(action=nullcontext)

    def apply(self, source=0, decision='approved', token=None):
        row = self.rows[source][1]
        body = closure.Decision(request_id=token or row['closure_authorization']['id'],
                                decision=decision, reason='reviewed')
        return closure.apply_shared_decision(None, self.rows, row, body, self.days)

    def test_either_brand_maps_decision_to_both_local_tokens(self):
        for source, decision in [(0, 'approved'), (1, 'rejected')]:
            with patch.object(closure, 'decide_in_tx', side_effect=lambda c,p,s,b:s) as write:
                self.assertEqual(self.apply(source, decision), self.rows[source][1]['id'])
                self.assertEqual([(a.args[2], a.args[3].request_id, a.args[3].decision)
                                  for a in write.call_args_list],
                                 [(b, 'req-'+b, decision) for b in ('kps','enbishan')])

    def test_stale_or_unpaired_requests_never_write(self):
        for field, value in [('status','approved'),('requested_at','other'),('scheduled_end_at','changed'),('id','')]:
            with patch.dict(self.rows[1][1]['closure_authorization'], {field:value}):
                self.assert_blocked()
        self.assert_blocked('req-enbishan')
        with patch.dict(self.rows[1][1], status='closed'):
            self.assert_blocked()

    def assert_blocked(self, token=None):
        with patch.object(closure, 'decide_in_tx') as write, patch.object(closure.db, 'error', return_value=ValueError()):
            with self.assertRaises(ValueError):
                self.apply(token=token)
            write.assert_not_called()

    def test_second_failure_propagates_for_transaction_rollback(self):
        with patch.object(closure, 'decide_in_tx', side_effect=['ok', RuntimeError()]):
            with self.assertRaises(RuntimeError):
                self.apply()
