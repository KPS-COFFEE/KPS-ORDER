"""Real browser, full ops.js, synthetic fault IO; separate from server acceptance.

Standalone: python tests/test_ops_screen_faults_browser.py
Set TEST_CHROMIUM_EXECUTABLE for a preinstalled Chromium; no production requests.
"""
import os
import re
import time
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]


def wait_for_held_order_route(page, control, timeout_ms=5000):
    """Pump browser events until interception occurs, independent of CI speed."""
    deadline = time.monotonic() + timeout_ms / 1000
    while not control['held']:
        assert time.monotonic() < deadline, 'Expected an intercepted order refresh before exercising its race'
        # Playwright dispatches Python route callbacks while pumping its event
        # loop. Stop as soon as the route exists, rather than assuming a request
        # was issued within an arbitrary 100ms sleep on a busy runner.
        page.wait_for_timeout(10)


def run_acceptance(root=ROOT):
    source=(root/'public/ops.js').read_text()
    source,count=re.subn(r'  init\(\);\s*\}\)\(\);\s*$',
        '  window.qa={state,loadPage,refreshEmployeeAccess,recheckEmployeeView,pollDispatchWorkspace};\n})();',source)
    assert count == 1, 'Full app test hook must replace startup only'
    html=re.sub(r'<script[\s\S]*?</script>|<link[^>]*>', '', (root/'public/ops.html').read_text())
    css=(root/'public/ops.css').read_text()
    user={'id':'qa-owner','role':'owner','brand_id':'kps','branch_ids':['qa-branch'],
          'effective_permissions':[],'display_name':'Synthetic QA'}
    records=[]
    with sync_playwright() as p:
        launch={'headless':True,'args':['--no-sandbox','--disable-gpu']}
        if os.getenv('TEST_CHROMIUM_EXECUTABLE'):launch['executable_path']=os.environ['TEST_CHROMIUM_EXECUTABLE']
        browser=p.chromium.launch(**launch)
        for width in [390,1440]:
            user['role']='owner';user['effective_permissions']=[];user['branch_ids']=['qa-branch']
            context=browser.new_context(viewport={'width':width,'height':900})
            page=context.new_page();page.set_default_timeout(5000)
            control={'session':'ok','orders':'ok','held':[],'calls':0}
            errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            def route_request(route):
                from urllib.parse import urlsplit
                path=urlsplit(route.request.url).path
                if not path.startswith('/api/'):
                    return route.fulfill(content_type='text/html',body=html)
                body={}
                if path=='/api/session':
                    if control['session']=='network':return route.abort()
                    if control['session'] in ['500','revoked']:
                        return route.fulfill(status=403 if control['session']=='revoked' else 500,
                            json={'detail':{'message':'Synthetic fault'}})
                    if control['session']=='delay':
                        # Leave request unresolved until the application's real 5s abort.
                        control['held'].append(route);return
                    body={'user':user,'csrf_token':'synthetic-csrf'}
                elif path=='/api/orders':
                    control['calls']+=1
                    if control['orders']=='500':return route.fulfill(status=500,json={'detail':{'message':'Synthetic fault'}})
                    if control['orders']=='hold':control['held'].append(route);return
                    body={'orders':[],'next_offset':None}
                elif path=='/api/branches':body={'branches':[{'id':user['branch_ids'][0],'brand_id':'kps','branch_no':1,'name':'Synthetic','city':'Synthetic'}]}
                elif path=='/api/operations/people':body={'users':[]}
                elif path=='/api/shifts/current':body={'shifts':[]}
                elif path=='/api/order-interventions/pending-cancellations':body={'requests':[]}
                return route.fulfill(json=body)
            context.route('https://qa.invalid/**',route_request)
            page.goto('https://qa.invalid/ops');page.add_style_tag(content=css)
            page.evaluate('''()=>{window.setInterval=()=>0;
                window.KPSDriverLocation={init:()=>({refresh:async()=>{},reset:()=>{}})};
                window.KPSDriverChecks={init:()=>({refresh:async()=>{},reset:()=>{}})};}''')
            page.add_script_tag(content=source)
            page.evaluate('''user=>{qa.state.user=user;qa.state.csrf='synthetic';qa.state.page='orders';
                document.querySelector('#app-shell').hidden=false;}''',user)
            assert page.evaluate('()=>qa.loadPage()') is True
            expect(page.locator('#filters-form')).to_be_visible()
            page.locator('input[name=start]').fill('2026-10-01')
            before=page.locator('#content').inner_html()
            control['orders']='500';page.evaluate('()=>qa.loadPage(true)')
            assert page.locator('#content').inner_html()==before
            expect(page.locator('#status')).to_contain_text('البيانات السابقة باقية')
            control['orders']='ok';page.evaluate('()=>qa.loadPage(true)')
            assert page.locator('input[name=start]').input_value()=='2026-10-01'
            # Establish server-confirmed access before injecting transient failures.
            page.evaluate('()=>qa.refreshEmployeeAccess()')
            for fault in ['network','500','delay']:
                control['session']=fault
                if fault=='delay':
                    page.evaluate('()=>{window.sessionCheck=qa.refreshEmployeeAccess()}')
                    expect(page.locator('#work-connection-notice')).to_be_visible(timeout=7000)
                    page.evaluate('()=>window.sessionCheck')
                    
                    for pending in control['held']:
                        try:pending.abort()
                        except Exception:pass
                    control['held'].clear()
                else:page.evaluate('()=>qa.refreshEmployeeAccess()')
                expect(page.locator('#work-connection-notice')).to_be_visible()
                expect(page.locator('#work-access-recovery')).not_to_be_visible()
                expect(page.locator('#app-shell')).to_have_css('visibility','visible')
                assert page.locator('input[name=start]').input_value()=='2026-10-01'
                control['session']='ok';page.evaluate('()=>qa.refreshEmployeeAccess()')
                expect(page.locator('#app-shell')).to_have_css('visibility','visible')
                expect(page.locator('#work-access-recovery')).not_to_be_visible()
            page.wait_for_function('()=>qa.state.loading===false')
            control['orders']='hold';page.evaluate('()=>{window.first=qa.loadPage(true)}')
            wait_for_held_order_route(page,control)
            calls=control['calls'];page.evaluate('()=>qa.loadPage(true)');assert control['calls']==calls
            page.locator('input[name=start]').fill('2026-10-02')
            control['held'].pop().fulfill(json={'orders':[],'next_offset':None})
            page.evaluate('()=>window.first')
            assert page.locator('input[name=start]').input_value()=='2026-10-02'
            page.wait_for_function('()=>qa.state.loading===false')
            page.evaluate('()=>{window.first=qa.loadPage(true)}')
            wait_for_held_order_route(page,control)
            page.evaluate("()=>{qa.state.page='interventionInbox';void qa.loadPage()}")
            control['held'].pop().fulfill(json={'orders':[],'next_offset':None})
            page.evaluate('()=>window.first')
            assert page.evaluate('()=>qa.state.page')=='interventionInbox'
            assert page.locator('#filters-form').count()==0
            # Execute actual driver and manager handlers, beyond extracted function tests.
            control['orders']='ok'
            user['role']='driver';user['effective_permissions']=['tasks_view','shifts_view','shifts_open','tasks_update']
            page.evaluate("user=>{qa.state.user=user;qa.state.page='tasks'}",user)
            assert page.evaluate('()=>qa.loadPage()') is True
            expect(page.locator('.driver-home-summary')).to_be_visible()
            page.evaluate('()=>qa.refreshEmployeeAccess()')
            driver_content=page.locator('#content').inner_html()
            control['session']='network';page.evaluate('()=>qa.refreshEmployeeAccess()')
            expect(page.locator('#work-connection-notice')).to_be_visible()
            expect(page.locator('#work-access-recovery')).not_to_be_visible()
            assert page.locator('#content').inner_html()==driver_content
            control['session']='ok';page.evaluate('()=>qa.refreshEmployeeAccess()')
            expect(page.locator('#app-shell')).to_have_css('visibility','visible')
            user['role']='delivery_manager'
            user['effective_permissions']=['dashboard_view','orders_view','drivers_view','shifts_view','chat_view','delivery_assign']
            page.evaluate("user=>{qa.state.user=user;qa.state.page='dashboard'}",user)
            assert page.evaluate('()=>qa.loadPage()') is True
            expect(page.locator('.dispatch-workspace')).to_be_visible()
            page.locator('#dispatch-filters input[name=search]').fill('synthetic-filter')
            control['orders']='500';page.evaluate('()=>qa.pollDispatchWorkspace()')
            expect(page.locator('.dispatch-workspace')).to_be_visible()
            assert page.locator('#dispatch-filters input[name=search]').input_value()=='synthetic-filter'
            control['orders']='ok';page.evaluate('()=>qa.pollDispatchWorkspace()')
            assert page.locator('#dispatch-filters input[name=search]').input_value()=='synthetic-filter'
            # A branch transfer and permission removal invalidate a previously open draft.
            page.evaluate('''()=>{qa.state.filters.branch_id='qa-branch';
                qa.state.drivers=[{id:'old-private-driver'}];
                qa.state.operationPeople={users:[{id:'old-private-person'}]};
                document.querySelector('#modal-body').innerHTML='<input value="old scope draft">';
                document.querySelector('#modal').showModal();}''')
            user['branch_ids']=['new-branch']
            user['effective_permissions'].remove('drivers_view')
            page.evaluate('()=>qa.refreshEmployeeAccess()')
            expect(page.locator('#modal')).not_to_be_visible()
            expect(page.locator('#modal-body')).to_be_empty()
            assert page.evaluate('()=>qa.state.user.branch_ids')==['new-branch']
            assert page.evaluate('()=>qa.state.filters.branch_id')!='qa-branch'
            assert page.evaluate("()=>!qa.state.drivers.some(row=>row.id==='old-private-driver')")
            assert page.evaluate("()=>!qa.state.operationPeople?.users?.some(row=>row.id==='old-private-person')")
            assert page.locator('#navigation [data-page=drivers]').count()==0
            expect(page.locator('#work-access-recovery')).not_to_be_visible()
            # Actual server denial is terminal; no cached success may keep work visible.
            control['session']='revoked';page.evaluate('()=>qa.refreshEmployeeAccess()')
            assert page.evaluate('()=>qa.state.user') is None
            expect(page.locator('#login-shell')).to_be_visible()
            assert not errors,errors
            records.append({'width':width,'result':'PASS','javascript_errors':errors})
            context.close()
        browser.close()
    return records


if __name__=='__main__':
    import json,sys
    print(json.dumps(run_acceptance(Path(sys.argv[1]) if len(sys.argv)>1 else ROOT),indent=2))
