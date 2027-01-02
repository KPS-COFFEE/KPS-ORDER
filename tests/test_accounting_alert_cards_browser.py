"""Read-only inbox with independent counts, scopes and recoverable failures."""
import os
from pathlib import Path
import pytest


@pytest.mark.skipif(os.getenv("TEST_BROWSER") != "1", reason="Explicit Chromium run")
@pytest.mark.parametrize("lang,width", [('ar',360),('ar',1140),('en',810)])
def test_alert_cards_and_scope(lang,width):
    from playwright.sync_api import sync_playwright
    root=Path(__file__).resolve().parents[1]/'public'
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM_EXECUTABLE') or None)
        page=browser.new_page(viewport={'width':width,'height':1040})
        page.set_content(f'<html lang="{lang}" dir="{"rtl" if lang=="ar" else "ltr"}"><body><main id="accounting-work-inbox"></main></body></html>')
        for sheet in ['ops.css','assets/appearance.css','assets/accounting.css']:
            page.add_style_tag(path=root/sheet)
        page.add_script_tag(path=root/'assets/accounting-alerts.js')
        page.evaluate("""async () => {
          const host=document.querySelector('main');
          window.refreshInbox=(bad=false,current=true)=>KPSAccountingAlerts.refresh(host,{
            user:{central_operations:true,operations_brands:[{id:'kps',name:'KPS COFFEE'},{id:'enbishan',name:'عنبيشن'}]},
            can:()=>true,isCurrent:()=>current,esc:v=>String(v).replaceAll('"','&quot;'),tr:(ar,en)=>document.documentElement.lang==='ar'?ar:en,
            api:async(path,brand)=>{
              if(path.includes('work-inbox')){
                if(bad&&brand==='kps')throw Error('offline');
                const day='2026-12-19';
                return {today:day,shifts:[{id:'new',day,manager:'علي'},...Array.from({length:brand==='kps'?126:57},(_,i)=>({day:'2020-11-17',id:'old'+i,manager:'علي'}))],
                  outstanding:[],incidents:[],months:['2026-10','2026-11'].map(month=>({month,branch_ids:[brand]})),
                  bank:{collection:{count:brand==='kps'?5467:986,oldest_day:'2026-10-22'}}};
              }
              if(path.includes('financial-cases'))return {cases:brand==='kps'?[{id:'order',financial_case:{status:'open'}}]:[]};
              if(path.includes('floats'))return {requests:[]};
              if(path.includes('cash-bags'))return {bags:Array.from({length:88},(_,i)=>({id:String(i),ready_to_count:true,count_id:i<64?'count':null}))};
              return {workdays:[...Array.from({length:path.includes('driver')?540:2},()=>({})),{allocation:{},receipt_accounting_review:{financially_complete:true}}]};
            }
          });
          await window.refreshInbox()
        }""")
        loc=page.locator
        assert '2026-12-19' in loc('header').inner_text()
        assert loc('.aw-card').count()==4
        assert loc('button:not([data-action=accounting-work])').count()==0
        assert loc('.aw-count').evaluate_all('(nodes)=>nodes.every(n=>n.scrollWidth<=n.clientWidth+1 && n.clientHeight<40)')
        assert loc('.aw-bank .aw-count').all_text_contents()==['5467','986']
        assert loc('.aw-shared .aw-count').all_text_contents()==['24','64','540','2']
        assert loc('.aw-brand').first.locator('.aw-count').all_text_contents()[:3]==['1','126','2']
        assert loc('.aw-bank [data-brand=kps]').get_attribute('data-id')=='2026-10-22'
        assert loc('[data-work=month]').first.get_attribute('data-branches')=='["kps"]'
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        loc('.aw-brand').first.locator('summary').nth(1).click()
        assert loc('[data-brand=kps][data-id=old0]').is_visible()
        before_refresh=loc('main').inner_text()
        page.evaluate('refreshInbox(true,false)')
        assert loc('main').inner_text()==before_refresh
        page.evaluate('refreshInbox(true)')
        assert 'KPS COFFEE' in loc('[role=status]').inner_text()
        assert loc('[data-work=bank][data-brand=kps]').count()==0
        assert loc('[data-work=bank][data-brand=enbishan]').count()==1
        browser.close()
