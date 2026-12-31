import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
import bridge
import os

class Check(unittest.TestCase):
    def test_contract(self):
        client=TestClient(bridge.app)
        url='/v1/delivery/KPS/2026-12-31'
        token='test-'+'x'*42
        headers={'Authorization':'Bearer '+token}
        with patch.dict(os.environ,DELIVERY_TOKEN_SHA256=bridge.sha256(token.encode()).hexdigest()),patch.object(bridge,'load_day',return_value=([],[])) as read:
            self.assertEqual(client.get(url).status_code,401)
            self.assertEqual(client.post(url,headers=headers).status_code,405)
            self.assertEqual(client.get(url.replace('KPS','other'),headers=headers).status_code,400)
            self.assertEqual(client.get(url.replace('31','22'),headers=headers).status_code,400)
            read.assert_not_called()
            self.assertEqual(client.get(url,headers=headers).status_code,204)
            read.return_value=([{'id':'s1'}],[])
            a=client.get(url.replace('KPS','ANB'),headers=headers)
            self.assertEqual(a.json()['brand'],'ANB')
            self.assertEqual(read.call_args.args[0],'enbishan')
            headers['If-None-Match']=a.headers['etag']
            self.assertEqual(client.get(url.replace('KPS','ANB'),headers=headers).status_code,304)
            read.return_value=([],['s1'])
            self.assertEqual(client.get(url.replace('KPS','ANB'),headers=headers).json()['held'],['s1'])
            read.side_effect=ValueError('private data')
            self.assertEqual(client.get(url,headers=headers).status_code,503)
    def test_rows(self):
        header='البراند,يوم التشغيل,شفت المدير,معرف الطلب\n'
        row='kps,2026-12-31,s1,'
        def run(ids):
            return bridge.parse({k:(header+'\n'.join(row+i for i in ids)).encode() for k in bridge.TABLES},
                                'kps','2026-12-31','s1')
        self.assertEqual(run(['b','a']),run(['a','b']))
        row='enbishan,2026-12-31,s1,'
        with self.assertRaises(ValueError): run(['a'])
if __name__=='__main__': unittest.main()
