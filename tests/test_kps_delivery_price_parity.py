from tests.test_optional_customer_address import optional_address_customer, _body
def test_early_price_matches(optional_address_customer):
    client,_=optional_address_customer
    body=_body('delivery')
    body['customer']['neighborhood']='المروج'
    final=client.post('/api/quote',json=body,headers={'X-KPS-Context':'customer'})
    assert final.status_code==200,final.text
    body['customer']={'location':body['customer']['location']}
    early=client.post('/api/customer/delivery-price',json=body,headers={'X-KPS-Context':'customer'})
    assert early.status_code==200,early.text
    assert early.json()['quote']['total_halalas']==final.json()['quote']['total_halalas']
