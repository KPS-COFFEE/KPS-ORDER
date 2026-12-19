"""One explicit submission per financial action, with synthetic server refreshes."""
import os
from pathlib import Path
import pytest


@pytest.mark.skipif(os.getenv('TEST_BROWSER') != '1', reason='Explicit Chromium run')
@pytest.mark.parametrize('brand,lang,width', [('kps','ar',375), ('enbishan','en',1200)])
def test_guided_shift(brand,lang,width):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM_EXECUTABLE') or None)
        page=browser.new_page(viewport={'width':width,'height':860})
        page.set_default_timeout(1800)
        page.on('pageerror',lambda e: print(e))
        page.route('https://test.invalid/**',lambda route: route.fulfill(body='<html></html>',content_type='text/html'))
        page.goto('https://test.invalid/')
        page.set_content('<main id="content"></main><dialog id="modal"><div id="modal-body"></div></dialog>')
        page.evaluate("lang=>document.documentElement.dir=lang==='ar'?'rtl':'ltr'",lang)
        for sheet in ['ops.css','assets/appearance.css','assets/accounting.css']:
            page.add_style_tag(path=Path(__file__).resolve().parents[1]/'public'/sheet)
        page.add_script_tag(path=Path(__file__).resolve().parents[1]/'public/assets/accounting.js')
        page.evaluate("""async ([brand,lang])=>{
          window.writes=[];
          const day='2026-12-18',driver_name='أحمد',shift_id='s';
          const bag={id:'bag',driver_name,reference:'bag1',ready_to_count:true,shift_ids:[shift_id]};
          const driver={id:'r',driver_name,shift_id,day,user_id:'u',revision:1,stage:'pending_balance',
            bank_halalas:2000,cash_due_halalas:1000,system_cash_halalas:1000,system_bank_halalas:2000};
          const card={id:'manager',manager_name:'علي',day,operationally_closed:true,financial_ledger_closed:true,
            drivers:[driver],cash_bags:[bag],total:1,expected_driver_count:1,balance_completed:0,cash_completed:0,bank_pending_count:1};
          const options={can_review:true,can_report:true,today:day,branches:[],people:[],products:[],categories:[],states:[],responsibilities:[]};
          window.start=(selected=brand)=>KPSAccounting.open({brand:selected,lang,user:{id:'accountant'},heading:()=>{},esc:v=>String(v??''),tr:(a,b)=>lang==='ar'?a:b,
            money:v=>String(v/100),cents:v=>Math.round(Number(v)*100),closeModal:()=>modal.close(),
            modal:(title,html,save)=>{
              document.querySelector('#modal-body').innerHTML=html;modal.showModal();
              const f=modal.querySelector('form');
              if(f)f.onsubmit=async e=>{e.preventDefault();await save(new FormData(f),f)};
            },
            api:async path=>structuredClone(path.includes('reports?')?{settlements:[
              {...driver,driver_id:'u',shift_no:12,daily_approval_id:card.approved_day?.id},
              {...driver,id:'wrong-driver',driver_id:'other'},
              {...driver,id:'wrong-day',driver_id:'u',day:'2026-12-17'}
            ]}:path.includes('options')?options:path.includes('manager-cards')?{cards:[card]}:{bags:[bag]}),
            mutation:async (path,body)=>{
              writes.push([path,body]);
              if(path.endsWith('/count'))Object.assign(bag,{count_id:'ref01',card_halalas:body.card_halalas,received_cash_halalas:body.received_cash_halalas,counted_at:day+'T10:00:00Z'});
              if(path.endsWith('/approve-balance'))Object.assign(driver,{balance_approved:true,revision:2});
              if(path.endsWith('/receive-cash')){driver.cash_recorded=true;driver.channels_matched=true;driver.cash_received_halalas=body.cash_received_halalas;card.ready=true;}
              if(path.endsWith('/approve-day')){card.daily_complete=true;card.approved_day={id:'report'};}
            }});
          window.fixture={driver,bag,card,options};
          await start();
        }""",[brand,lang])
        loc=page.locator
        assert not loc('#ac-error').inner_text()
        loc('[data-manager-card] > summary').click()
        assert loc('[data-guide] button').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
        loc('[data-guide] button').click()
        assert not page.evaluate('writes.length')
        for key,value in [('cash','10'),('card','20'),('reference','ref01')]:
            loc(f'dialog [name={key}]').fill(value)
        loc('[name=confirmed]').check()
        submit=loc('dialog[open] [type=submit]')
        submit.click()
        loc('dialog[open] [name=bank]').wait_for()
        assert page.evaluate('writes.length')==1
        assert not loc('dialog textarea').evaluate('el=>el.required')
        loc('dialog [name=bank]').fill('21')
        loc('dialog [name=cash_due]').fill('9')
        assert loc('dialog textarea').evaluate('el=>el.required')
        submit.click()
        assert page.evaluate('writes.length')==1
        loc('dialog [name=bank]').fill('20')
        loc('dialog [name=cash_due]').fill('10')
        submit.click()
        assert loc('dialog[open] [name=cash_received]').input_value()=='10.00'
        assert page.evaluate('writes.length')==2
        assert page.evaluate("writes[1][1].note.endsWith('ref01')")
        for field,changed in [('cash_received','11'),('receipt_reference','wrong'),('received_on','2026-12-17')]:
            control=loc(f'dialog [name={field}]')
            original=control.input_value()
            control.fill(changed)
            assert loc('dialog textarea').evaluate('el=>el.required')
            control.fill(original)
            assert not loc('dialog textarea').evaluate('el=>el.required')
        submit.click()
        loc('[data-day-approve]:enabled').wait_for()
        assert not loc('dialog[open]').count()
        assert page.evaluate('writes[2][1].expected_revision')==2
        loc('[data-guide] button').click()
        assert page.evaluate("writes[2][1].note.endsWith('ref01')")
        assert not loc('dialog textarea').evaluate('el=>el.required')
        submit.click()
        loc('.ac-day-report').wait_for()
        assert page.evaluate('writes.length')==4
        loc('[data-driver-file]').click()
        assert loc('dialog[open] [data-file-entry]').count()==1
        assert 'D-000012' in loc('dialog').inner_text()
        assert 'report' in loc('dialog').inner_text()
        assert 'operations_brand='+brand in loc('dialog a').get_attribute('href')
        page.evaluate('modal.close()')
        loc('[data-manager-status]').select_option('pending')
        assert loc('[data-manager-card]').is_hidden()
        for change in ['variance','readOnly','self','shared']:
            page.evaluate("""async change=>{
              const {card,driver,options,bag}=fixture;
              Object.assign(card,{daily_complete:false,approved_day:null,ready:false,review_needed_count:0});
              Object.assign(driver,{cash_recorded:false,user_id:'u'});
              options.can_review=true;
              if(change==='variance')card.review_needed_count=1;
              if(change==='readOnly')options.can_review=false;
              if(change==='self')driver.user_id='accountant';
              if(change==='shared')bag.shift_ids=['s','other'];
              await start()
            }""",change)
            assert not loc('[data-guide] button').count()
        page.evaluate('''async () => {
          fixture.bag.shift_ids=['s'];
          await start('kps');
          window.oldGuide=document.querySelector('[data-guide] button');
          await start('enbishan');
          oldGuide.click();
        }''')
        assert not loc('dialog[open]').count()
        assert loc('[data-guide] button').count()==1
        assert page.evaluate('writes.length')==4
        browser.close()
