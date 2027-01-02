from unittest import TestCase
from app.gm_variance import findings, authorized


class VarianceReportTests(TestCase):
    def bag(self, **changes):
        values=dict(declared_cash_halalas=5000,declared_card_halalas=7000,received_halalas=5000,
                    received_cash_halalas=5000,card_halalas=7000,retained_halalas=1000,
                    expected_snapshot=[dict(expected_halalas=4000,expected_card_halalas=5000),
                                       dict(expected_halalas=2000,expected_card_halalas=2000)],
                    destination='manager_vault')
        return '\n'.join(findings('cash_bag.counted',dict(values,**changes)))

    def test_clean_shared_with_float(self):
        self.assertEqual(self.bag(),'')

    def test_remote_count_not_manager_receipt(self):
        result=self.bag(destination='branch',received_cash_halalas=4800)
        self.assertNotIn('استلام المدير',result)
        self.assertIn('عجز 2.00',result)

    def test_receipt_two_halalas(self):
        self.assertIn('عجز 0.02',self.bag(received_halalas=4998))

    def test_transposed_equal_total(self):
        result=self.bag(received_cash_halalas=7000,card_halalas=5000)
        self.assertIn('انعكست',result)
        self.assertNotIn('عجز',result)
        self.assertNotIn('فائض',result)

    def test_count_excess(self):
        self.assertIn('فائض 0.50',self.bag(card_halalas=7050))

    def test_declaration_short(self):
        self.assertIn('عجز 1.00',self.bag(declared_cash_halalas=4900,received_halalas=4900,
                                          received_cash_halalas=4900))

    def test_no_phantom_from_channel_mix(self):
        self.assertEqual([],findings('shift.submit',dict(difference_halalas=-900,card_difference_halalas=900)))

    def test_transfer(self):
        self.assertEqual([],findings('custody.confirm',dict(receipt_difference_halalas=0)))
        self.assertIn('فائض 0.01',findings('shared_manager.physical_received',
                                           dict(receipt_difference_halalas=1,received_halalas=1)))

    def test_pending_settlement(self):
        self.assertEqual([],findings('accounting.driver_settlement.balance_approved',
            dict(before=dict(balance_approved=False),after=dict(reconciliation_complete=False))))

    def test_correction_to_zero(self):
        after=dict(cash_due_halalas=1000,bank_halalas=3000,cash_received_halalas=1000,
                   system_total_halalas=4000,reconciliation_complete=True,net_difference_halalas=0)
        result=findings('accounting.driver_settlement.cash_corrected',
                        dict(before=dict(after,cash_received_halalas=1200),after=after))
        self.assertIn('الكاش المستلم من 12.00 إلى 10.00',result)
        self.assertNotIn('عجز',''.join(result))

    def test_nonmatching_outbox(self):
        from unittest.mock import Mock
        c=Mock()
        c.execute.return_value.fetchone.return_value=None
        self.assertFalse(authorized(c,dict(id='missing')))

    def test_recipient_fails_closed(self):
        from unittest.mock import Mock,patch
        from app import gm_variance as mod
        import app,hashlib
        c=Mock()
        rows=c.execute.return_value.fetchall
        rows.return_value=[dict(id='1',email='approved@example.org')]
        auth=Mock()
        auth.has_permission.return_value=True
        brands=Mock()
        brands.project.return_value={'branch_ids':['b1']}
        shifts=[dict(branch_ids=['b1'],brand_id='kps')]
        with patch.object(app,'auth',auth,create=True),patch.object(app,'multibrand',brands,create=True),patch.object(
                mod,'MAILBOX',hashlib.sha256(b'approved@example.org').hexdigest()):
            self.assertEqual(mod.recipient(c,shifts),('1','approved@example.org'))
            auth.has_permission.return_value=False
            self.assertIsNone(mod.recipient(c,shifts))
            auth.has_permission.return_value=True
            self.assertIsNone(mod.recipient(c,shifts+[dict(branch_ids=['b2'],brand_id='enbishan')]))
            rows.return_value[0]['email']='changed@example.org'
            self.assertIsNone(mod.recipient(c,shifts))
            rows.return_value*=2
            self.assertIsNone(mod.recipient(c,shifts))


def test_isolated_queue_idempotence_and_revocation(client,monkeypatch):
    from app import db,email_delivery,gm_variance as gm
    monkeypatch.setattr(email_delivery,'configuration',lambda:{'configured':True})
    monkeypatch.setattr(email_delivery,'_key',lambda:b'k'*32)
    with db.tx() as c:
        db.audit(c,None,'shift.submit','shift','fixture-variance',{'difference_halalas':-300})
        db.audit(c,None,'shift.submit','shift','fixture-clean',{'difference_halalas':0})
        db.audit(c,None,'order.updated','order','fixture-other',{})
        assert c.execute("SELECT count(*) n FROM gm_variance_queue").fetchone()['n']==2
    def evidence(c,event):
        lines=gm.findings(event['action'],event['details'])
        scopes=[dict(brand_id='kps',shift_no=42,display_name='Test',manager_no=1,
                     delivery_operational_date='2027-01-01')] if lines else []
        return scopes,lines
    monkeypatch.setattr(gm,'evidence',evidence)
    monkeypatch.setattr(gm,'recipient',lambda *_:('fixture','gm@example.org'))
    gm.process_once()
    gm.process_once()
    with db.tx() as c:
        mails=c.execute("SELECT * FROM email_outbox WHERE dedupe_key LIKE 'gm-variance:%'").fetchall()
        assert len(mails)==1 and gm.authorized(c,mails[0])
        monkeypatch.setattr(gm,'recipient',lambda *_:None)
        assert not gm.authorized(c,mails[0])
