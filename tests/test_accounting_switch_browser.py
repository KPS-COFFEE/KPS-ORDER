"""Exercise the shipped operations heading and brand callback in a real DOM."""
import os
from pathlib import Path

import pytest


@pytest.mark.skipif(os.getenv('TEST_BROWSER') != '1', reason='Explicit Chromium run')
@pytest.mark.parametrize('lang,width', [('ar', 360), ('en', 1366)])
def test_accounting_header_replaces_controls_on_every_brand_switch(lang, width):
    from playwright.sync_api import sync_playwright
    public = Path(__file__).resolve().parents[1] / 'public'
    source = (public / 'ops.js').read_text()
    def function(start, end='\n  }'):
        i = source.index(start)
        return source[i:source.index(end, i) + len(end)]
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv('CHROMIUM_EXECUTABLE') or None)
        page = browser.new_page(viewport={'width': width, 'height': 890})
        page.set_content('<div id="page-heading" class="page-heading"></div><dialog id="modal"></dialog>')
        for css in ('ops.css', 'assets/accounting.css'):
            page.add_style_tag(path=public / css)
        page.evaluate("lang=>{document.documentElement.lang=lang;document.documentElement.dir=lang==='ar'?'rtl':'ltr'}",lang)
        page.add_script_tag(content="""
        const $=s=>document.querySelector(s),tr=(a,b)=>document.documentElement.lang==='ar'?a:b,esc=String;
        const can=k=>k==='accounting_review',refreshAccountingWork=()=>{},pageReadApi=()=>()=>{};
        const state={user:{id:'test',role:'admin',brand_id:'kps',operations_brands:['kps','enbishan'],
          central_operations:{brands:[{id:'kps',name:'KPS COFFEE'},{id:'enbishan',name:'ENBISHAN'}]}},
          page:'accounting',busy:new Set()};
        const money=String,modal=null,closeModal=null,cents=null,sharedDriverAccountingInbox=null,shiftDetail=null,sharedManagerClosure=null;
        window.KPSAccounting={open:async ctx=>{ctx.heading('Accounting','Review');window.loaded=ctx.brand}};
        async function loadPage(){await accounting()}
        """+function('  function heading(')+function('  function financialCasesButton(')+function('  async function accounting()', '\n  async function linkedEmployeeFollowup').split('  async function linkedEmployeeFollowup')[0])
        page.evaluate('loadPage()')
        for brand in ['enbishan','kps']*5:
            page.locator('#page-heading select').select_option(brand)
            page.wait_for_function('b=>window.loaded===b',arg=brand,timeout=3000)
            assert page.locator('#page-heading select').count() == 1
            assert page.locator('#page-heading select').input_value() == brand
            for action in ('financial-cases','shared-driver-inbox','float-register','cash-bags'):
                assert page.locator(f'#page-heading [data-action="{action}"]').count() == 1
            assert page.locator('[data-action="financial-cases"]').get_attribute('data-brand') == brand
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.evaluate("state.busy.add('test')")
        page.locator('#page-heading select').select_option('enbishan')
        assert page.locator('#page-heading select').input_value() == 'kps'
        browser.close()
