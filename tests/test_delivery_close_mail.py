import os
import unittest
from unittest.mock import patch
from app import delivery_close_mail as m


def sample(brand='kps'):
    return dict(brand_id=brand,shift_id='shift',snapshot=dict(
        operational_date='2026-12-23',shift=dict(id='shift',brand_id=brand,kind='manager',
        user_id='m',status='closed'),summary=dict(completed_orders=1,net_collections_halalas=930),
        orders=[dict(id='o',customer={'phone':'PRIVATE'},fulfilled_in_report=True,
                     snapshot=dict(items=[dict(name='=1+1',quantity=2,line_total_halalas=1000)]))],
        collections=[dict(id='c',method='cash',amount_halalas=1000,order_id='o')],
        refunds=[dict(id='r',method='cash',amount_halalas=70,order_id='o')]))


@patch.dict(os.environ, EMAIL_FROM='from@example.org', SMTP_HOST='example.org',
            SMTP_USERNAME='test', SMTP_PASSWORD='test')
class DeliveryCloseTests(unittest.TestCase):
    def test_mail(self):
        def message(b):
            return m.compose(sample(b), [], 'to@example.org')
        msg = message('kps')
        self.assertEqual(msg['Message-ID'], message('kps')['Message-ID'])
        self.assertNotEqual(msg['Message-ID'], message('enbishan')['Message-ID'])
        self.assertEqual(len(list(msg.iter_attachments())),6)
        text = ''.join(part.get_content() for part in msg.iter_attachments())
        self.assertNotIn('PRIVATE',text)
        self.assertIn("'=1+1", text)
        self.assertIn('refunds',text)
        self.assertIn('930',msg.get_body().get_content())
        self.assertTrue(msg.as_bytes())

    def test_scope(self):
        for field,value in [('brand_id','enbishan'),('status','submitted'),('kind','driver')]:
            r = sample()
            r['snapshot']['shift'][field]=value
            with self.assertRaises(ValueError):
                m.compose(r, [], 'to@example.org')

    @patch.object(m.smtplib,'SMTP_SSL')
    def test_ambiguous_smtp(self, client):
        smtp=client.return_value.__enter__.return_value
        smtp.login.side_effect=TimeoutError()
        self.assertEqual(m.deliver(None),'pending')
        smtp.login.side_effect=None
        smtp.send_message.side_effect=TimeoutError()
        self.assertEqual(m.deliver(None),'uncertain')
        smtp.send_message.side_effect=None
        client.return_value.__exit__.side_effect=TimeoutError()
        self.assertEqual(m.deliver(None),'accepted')



class CentralDeliveryTests(unittest.TestCase):
    def test_amount_and_coverage(self):
        sales=[dict(id=i,total_halalas=v,snapshot=dict(items=[{}])) for i,v in enumerate([10,20])]
        docs=[dict(order_id=i,total=v,kind='invoice') for i,v in enumerate([10,20])]
        self.assertEqual(m.reconcile(sales,docs,[]),(2,30))
        for bad in ([],docs[:1],docs+docs,[dict(docs[0],total=20),dict(docs[1],total=10)]):
            with self.assertRaises(ValueError):
                m.reconcile(sales,bad,[])

    @patch.dict(os.environ,EMAIL_FROM='from@example.org')
    def test_workday_identity_and_zero(self):
        def build(w,b):
            r=sample(b)
            r.update(wid=w,ended=True)
            r['snapshot'].update(workday=w,invoice_count=0,invoice_total=0,orders=[],collections=[],refunds=[])
            r['snapshot']['shift']['status']='submitted'
            return m.compose(r,[],'to@example.org')
        a=build('w','kps')
        self.assertEqual(a['Message-ID'],build('w','kps')['Message-ID'])
        self.assertNotEqual(a['Message-ID'],build('w2','kps')['Message-ID'])
        self.assertNotEqual(a['Message-ID'],build('w','enbishan')['Message-ID'])
        self.assertFalse(any('invoices' in p.get_filename() for p in a.iter_attachments()))

    @patch.dict(os.environ,EMAIL_FROM='from@example.org')
    def test_export_control_totals(self):
        r=sample('enbishan')
        r['snapshot'].update(invoice_count=1,invoice_total=1000)
        doc=dict(order_id='o',number='sale',kind='invoice',total=1000,created_at='t',
                 original_number=None,discount=0,tax=130)
        msg=m.compose(r,[doc],'to@example.org')
        self.assertEqual(len(list(msg.iter_attachments())),6)
        with self.assertRaises(ValueError):
            m.compose(r,[dict(doc,total=999)],'to@example.org')
        with self.assertRaises(ValueError):
            m.compose(r,[],'to@example.org')


class OperationalMailTests(unittest.TestCase):
    @patch.dict(os.environ,EMAIL_FROM='from@example.org')
    def test_no_fiscal_substitution(self):
        row=sample('enbishan')
        s=row['snapshot']
        s['orders'][0].update(payment_status='paid',delivery_status='delivered',test_void=False,total_halalas=1000)
        s['refunds']=[]
        amount=m.paid_orders_only(s['orders'],[],[],s)
        self.assertEqual(amount,1000)
        s.update(operational_only=True,operational_total=amount,invoice_count=0,invoice_total=0)
        msg=m.compose(row,[],'to@example.org')
        self.assertIn('للمراجعة',str(msg['Subject']))
        self.assertFalse(any('invoices' in part.get_filename() for part in msg.iter_attachments()))
        for docs,legacy,moves in [([{}],[],s),([],[{}],s),([],[],dict(s,refunds=[{}])),
                                  ([],[],dict(s,collections=s['collections']*2)),([],[],dict(s,collections=[]))]:
            with self.assertRaises(ValueError):
                m.paid_orders_only(s['orders'],docs,legacy,moves)
        for change in [dict(payment_status='unpaid'),dict(test_void=True),dict(delivery_status='cancelled'),
                       dict(snapshot={}),dict(total_halalas=1001)]:
            with self.assertRaises(ValueError):
                m.paid_orders_only([dict(s['orders'][0],**change)],[],[],s)
