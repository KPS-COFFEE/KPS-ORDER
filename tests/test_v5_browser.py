"""V5 browser-operated guest → staff → driver → final-report journey.

Real HTTP and isolated PostgreSQL only, no browser API interception. Staff use
four-digit SMS through the actual UI; only external provider I/O is synthetic.
The restartable server preserves database and authenticated-session assertions.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from app import auth, db
from tests.browser_sms_helpers import complete_owner_sms_dialog
from test_browser import (ARTIFACTS, WIDTHS, _context, _capture, _staff,
                          _staff_ui_login, _authenticated_post, _submit_modal,
                          _approve_driver_closure_from_browser,
                          _confirm_driver_return_from_browser,
                          _match_manager_finances,
                          _inspection_payload, _fill_closure_inspection, _attach_task_photo,
                          chromium_browser, ROOT)

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(__import__('os').getenv('TEST_BROWSER') != '1',
                                 reason='V5 browser acceptance requires TEST_BROWSER=1; emulation, not a physical phone.')]


@pytest.fixture
def v5_live_app(database, tmp_path, monkeypatch):
    """Real restartable HTTP process; its DB and encrypted outbox are isolated."""
    monkeypatch.setenv('EMAIL_PROVIDER', 'smtp_ssl')
    monkeypatch.setenv('EMAIL_FROM', 'synthetic-browser@example.test')
    monkeypatch.setenv('SMTP_HOST', 'test-mail.invalid')
    monkeypatch.setenv('SMTP_USERNAME', 'synthetic-outbox-only')
    monkeypatch.setenv('SMTP_PASSWORD', secrets.token_urlsafe(24))
    monkeypatch.setenv('MAIL_OUTBOX_KEY', base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())
    monkeypatch.setenv('EMAIL_WORKER_ENABLED', 'false')
    monkeypatch.setenv('REPORT_WORKER_ENABLED', 'false')
    with db.tx() as conn:
        conn.execute("UPDATE identity_channels SET state='testing',enabled=false WHERE brand_id='kps' AND channel='email'")
    with socket.socket() as reservation:
        reservation.bind(('127.0.0.1', 0))
        port = reservation.getsockname()[1]
    base = f'http://127.0.0.1:{port}'
    env = {**os.environ, 'DATABASE_URL': database, 'APP_ENV': 'testing',
           'PUBLIC_BASE_URL': base, 'APP_ALLOWED_ORIGINS': base,
           'APP_ALLOWED_HOSTS': '127.0.0.1,localhost',
           'SESSION_COOKIE_SECURE': 'false', 'OTP_PROVIDER': 'disabled',
           'INITIAL_CATALOG_IMPORT': 'true'}
    log_path = tmp_path / 'v5-browser-test-app.log'

    class IsolatedApp(str):
        process = None
        restart_count = 0

        def stop(self):
            if self.process is None:
                return
            self.process.terminate()
            try:
                self.process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)

        def start(self):
            self.process = subprocess.Popen(
                [sys.executable, '-c',
                 "import pytest,uvicorn; from tests.sms_policy_helpers import configure_sms; "
                 "configure_sms(pytest.MonkeyPatch()); "
                 + f"uvicorn.run('app.main:app',host='127.0.0.1',port={port})"],
                cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    pytest.fail('Isolated V5 HTTP server did not start: ' + log_path.read_text()[-3000:])
                try:
                    if httpx.get(base + '/ready', timeout=1).status_code == 200:
                        return
                except httpx.HTTPError:
                    pass
                time.sleep(.1)
            pytest.fail('Isolated V5 HTTP server readiness timed out.')

        def restart(self):
            self.stop()
            self.start()
            self.restart_count += 1

    with log_path.open('w') as log:
        server = IsolatedApp(base)
        server.start()
        try:
            yield server
        finally:
            server.stop()


def _font_evidence(page):
    result = page.evaluate("""async () => {
        const loaded = await Promise.all([400,600,700].map(weight => document.fonts.load(weight+' 18px "Noto Kufi Arabic"')));
        await document.fonts.ready;
        const faces=Array.from(document.fonts).filter(face=>face.family.replaceAll('"','')==='Noto Kufi Arabic');
        return {counts:loaded.map(list=>list.length),faces:faces.map(face=>({weight:face.weight,status:face.status})),
                family:getComputedStyle(document.body).fontFamily,synthesis:getComputedStyle(document.body).fontSynthesis};
    }""")
    assert result['counts'] == [1, 1, 1]
    assert all(face['status'] == 'loaded' for face in result['faces'])
    assert 'Noto Kufi Arabic' in result['family']
    assert result['synthesis'] == 'none'
    return result


def _close_detail(page):
    if page.locator('#modal').is_visible():
        page.locator('#modal-close').click()


def test_v5_guest_email_invited_driver_one_collection_final_owner_report(v5_live_app, chromium_browser):
    from playwright.sync_api import expect
    base = v5_live_app
    users = {role: _staff(role=role) for role in ('owner', 'delivery_manager', 'branch_manager', 'admin')}
    with db.tx() as conn:
        conn.execute("UPDATE products SET settings=settings||'{\"source_verified\":true}'::jsonb")
        for index, branch_id in enumerate(('kps-branch-1', 'kps-branch-9')):
            point = {'lat': 28.4001 + index * .01, 'lng': 45.9001 + index * .01}
            settings = {'active': True, 'ordering_verified': True, 'location_verified': True,
                        'pickup_enabled': True, 'car_enabled': True, 'delivery_enabled': True,
                        'opening_hours': [{'days': list(range(7)), 'start': '00:00', 'end': '00:00'}],
                        'delivery_hours': [{'days': list(range(7)), 'start': '00:00', 'end': '00:00'}],
                        'payment_methods': ['cash', 'card'], 'location': point,
                        'coverage': {'type': 'radius', 'center': point, 'radius_meters': 5000},
                        'delivery_fee_halalas': 0, 'minimum_order_halalas': 0}
            conn.execute('UPDATE branches SET settings=settings||%s WHERE id=%s', (db.json(settings), branch_id))
        conn.execute("UPDATE users SET branch_ids=%s WHERE id=%s", (db.json(['kps-branch-1', 'kps-branch-9']), users['delivery_manager']['id']))
        conn.execute('UPDATE users SET branch_ids=%s,permissions=%s WHERE id=%s',
                     (db.json(['kps-branch-1','kps-branch-9']),db.json(['accounting_reports','accounting_review']),users['admin']['id']))
        conn.execute("UPDATE app_settings SET settings=settings||'{\"operational_day_start\":\"00:00\"}'::jsonb WHERE brand_id='kps'")
        product = conn.execute("SELECT id,name,price_halalas FROM products WHERE brand_id='kps' AND id='kps-08' AND coalesce(jsonb_array_length(settings->'option_groups'),0)=0 AND coalesce(jsonb_array_length(settings->'available_cities'),0)=0 ORDER BY id LIMIT 1").fetchone()
    contexts, pages, errors, fonts = {}, {}, [], {}
    try:
        for role, user in users.items():
            context, page, page_errors = _context(chromium_browser, base)
            context.set_extra_http_headers({'X-KPS-Context':'work'})
            contexts[role], pages[role] = context, page
            errors.append(page_errors)
            _staff_ui_login(page, user)
            fonts[role] = _font_evidence(page)
        owner, manager, branch = [pages[role] for role in ('owner', 'delivery_manager', 'branch_manager')]
        # Account creation is owner-only; managers retain operational scope.
        manager.locator('[data-page=drivers]').click()
        expect(manager.locator('[data-action=invite-staff]')).to_have_count(0)
        owner.locator('[data-page=admin]').click()
        owner.locator('[data-action=admin-tab][data-tab=users]').click()
        owner.locator('[data-action=invite-staff]').click()
        owner.locator('#modal-body [name=role]').select_option('driver')
        for name, value in {'display_name': 'سائق اختبار V5 فقط', 'phone': '0500000022'}.items():
            owner.locator(f'#modal-body [name={name}]').fill(value)
        owner.locator('#modal-body .staff-branch-dropdown summary').click()
        owner.locator('#modal-body [name="scope:kps-branch-1"]').check()
        owner.locator('#modal-body [name="scope:kps-branch-9"]').check()
        _capture(owner, 'v5-owner-two-branch-driver-registration')
        owner.locator('#modal-body button[type=submit]').click()
        complete_owner_sms_dialog(owner, users['owner'])
        expect(owner.locator('#modal')).not_to_be_visible()
        expect(owner.locator('#content')).to_contain_text('سائق اختبار V5 فقط')
        with db.tx() as conn:
            registered_driver=conn.execute("SELECT * FROM users WHERE brand_id='kps' AND phone='+966500000022'").fetchone()
            assert registered_driver and registered_driver['role']=='driver'
            assert registered_driver['phone_sms_verified_at'] is None
        driver_context, driver, driver_errors = _context(chromium_browser, base)
        driver_context.set_extra_http_headers({'X-KPS-Context':'work'})
        contexts['driver'], pages['driver'] = driver_context, driver
        errors.append(driver_errors)
        _staff_ui_login(driver, registered_driver)
        expect(driver.locator('#app-shell')).to_be_visible()
        assert '#identity_token' not in driver.url
        driver_user = driver_context.request.get(base + '/api/session', headers={'X-KPS-Context':'work'}).json()['user']
        assert driver_user['role'] == 'driver' and driver_user['id'] == registered_driver['id']
        # Employee SMS proves this login without changing persistent contact
        # ownership or granting the separate sensitive-owner verification.
        assert driver_user['phone_sms_verified_at'] is None
        with db.tx() as conn:
            proof = conn.execute("SELECT * FROM otp_challenges WHERE source_user_id=%s AND id LIKE 'employee_otp_%%' AND delivery_channel='sms' AND verified_at IS NOT NULL ORDER BY created_at DESC LIMIT 1", (driver_user['id'],)).fetchone()
            assert proof and proof['phone'] == registered_driver['phone']
            assert proof['source_session_id'] is None
            work_cookie = auth.context_cookie_names('work')[0]
            work_token = next(cookie['value'] for cookie in driver_context.cookies() if cookie['name'] == work_cookie)
            session = conn.execute('SELECT step_up_at FROM sessions WHERE token_hash=%s', (auth.token_hash(work_token),)).fetchone()
            assert session and session['step_up_at'] is None
        assert driver_user['email_verified_at'] is None and driver_user['phone_whatsapp_verified_at'] is None
        assert set(driver_user['branch_ids']) == {'kps-branch-1', 'kps-branch-9'}
        fonts['driver'] = _font_evidence(driver)
        manager_shift = _authenticated_post(contexts['delivery_manager'], base, '/api/shifts', {'kind': 'manager', 'branch_ids': ['kps-branch-1','kps-branch-9']})['shift']['id']
        driver_shift = _authenticated_post(driver_context, base, '/api/shifts', {'kind': 'driver', 'branch_ids': ['kps-branch-1','kps-branch-9'], 'manager_shift_id': manager_shift, 'vehicle_inspection': _inspection_payload()})['shift']['id']
        # Exercise the supported guest fallback deliberately. Staff login above
        # still required certified SMS; no guest is represented as verified.
        with db.tx() as conn:
            customer_sms = conn.execute("SELECT enabled FROM identity_channels WHERE brand_id='kps' AND channel='sms'").fetchone()
            assert customer_sms and customer_sms['enabled'] is True
            conn.execute("UPDATE identity_channels SET enabled=false WHERE brand_id='kps' AND channel='sms'")
        customer_context, customer, customer_errors = _context(chromium_browser, base)
        customer_context.set_extra_http_headers({'X-KPS-Context':'customer'})
        contexts['guest'], pages['guest'] = customer_context, customer
        errors.append(customer_errors)
        customer.goto('/')
        expect(customer.locator('.product-card:not([data-product-id="kps-london-cake-combo"]):not([data-product-id="kps-sahlab"]):not([data-product-id="kps-hot-chocolate"]):not([data-product-id="kps-cloud-cake-combo"])')).to_have_count(31)
        fonts['guest'] = _font_evidence(customer)
        if not customer.locator('#kps-service-options').evaluate('e=>e.open'): customer.locator('#kps-service-options').locator(':scope > summary').click()
        if not customer.locator('#kps-branch-options').evaluate('e=>e.open'): customer.locator('#kps-branch-options').locator(':scope > summary').click()
        customer.locator('#branch-select').select_option('kps-branch-1')
        expect(customer.locator('#branch-directions')).to_have_attribute('href', __import__('re').compile(r'destination=28\.4001%2C45\.9001'))
        if not customer.locator('#kps-service-options').evaluate('e=>e.open'): customer.locator('#kps-service-options').locator(':scope > summary').click()
        customer.locator('input[name=service][value=delivery]').check()
        customer.locator('#neighborhood').fill('حي اختبار V5 فقط')
        customer.locator('#address').fill('عنوان اختبار معزول — لا تجهيز ولا إرسال فعلي')
        if not customer.locator('#kps-service-options').evaluate('e=>e.open'): customer.locator('#kps-service-options').locator(':scope > summary').click()
        if not customer.locator('#kps-other-location').evaluate('e=>e.open'): customer.locator('#kps-other-location').locator(':scope > summary').click()
        customer.locator('#manual-location-button').click()
        customer.locator('#manual-location summary').click()
        customer.locator('#latitude').fill('28.4002')
        customer.locator('#longitude').fill('45.9002')
        customer.locator('#save-location').click()
        # Product photos add plain items directly; titles retain the details flow.
        customer.locator(f'.product-card[data-product-id="{product["id"]}"] .product-content h3 button').click()
        cart_before = customer.locator('#header-count').inner_text()
        if customer.locator('#product-image-zoom').is_visible():
            customer.locator('#product-image-zoom').click()
            expect(customer.locator('#image-dialog')).to_be_visible()
            _capture(customer, 'v5-customer-lightbox-no-cart-change')
            customer.locator('#image-dialog [data-close]').click()
            assert customer.locator('#header-count').inner_text() == cart_before
        customer.locator('#product-add').click()
        customer.locator('#customer-name').fill('ضيف اختبار V5 فقط')
        customer.locator('#customer-phone').fill('0500000033')
        expect(customer.locator('#checkout-button')).to_be_enabled()
        customer.locator('#checkout-button').click()
        expect(customer.locator('#guest-form')).to_be_visible()
        expect(customer.locator('#email-login-button')).to_be_hidden()
        expect(customer.locator('#otp-request-form')).to_be_hidden()
        customer.locator('#guest-submit').click()
        expect(customer.locator('#confirm-dialog')).to_be_visible()
        _capture(customer, 'v5-guest-delivery-order-review')
        customer.locator('#confirm-submit').click()
        expect(customer.locator('#orders-dialog')).to_be_visible()
        with db.tx() as conn:
            order = conn.execute("SELECT * FROM orders WHERE customer->>'name'='ضيف اختبار V5 فقط'").fetchone()
            assert order and order['customer']['identity_kind'] == 'guest'
            assert not order['customer']['phone_verified']
            conn.execute("UPDATE identity_channels SET enabled=%s WHERE brand_id='kps' AND channel='sms'",(customer_sms['enabled'],))
        order_id, total = order['id'], order['total_halalas']
        public_created = customer_context.request.get(base+'/api/orders/'+order_id)
        assert public_created.status == 200
        original_customer_snapshot = public_created.json()['order']['snapshot']
        assert 'channel_commercial' not in original_customer_snapshot
        assert 'channel_commercial' in order['snapshot']
        assert original_customer_snapshot['items'] == order['snapshot']['items']
        assert original_customer_snapshot['total_halalas'] == total
        manager.locator('[data-page=orders]').click()
        expect(manager.locator(f'[data-order-id="{order_id}"]')).to_be_visible()
        _capture(manager, 'v5-manager-sequential-orders')
        # The exact acceptance sequence prepares at the executing branch before
        # dispatch; neither view creates a second order or a second sale.
        branch.locator('[data-page=orders]').click()
        expect(branch.locator(f'[data-order-id="{order_id}"]')).to_be_visible()
        for status in ('accepted','preparing','ready'):
            branch.locator(f'[data-action=order-detail][data-id="{order_id}"]').click()
            branch.locator(f'[data-action=prepare][data-id="{order_id}"][data-status={status}]').click()
            expect(branch.locator(f'#modal-body [data-action=prepare][data-status={status}]')).not_to_be_visible()
            _close_detail(branch)
        manager.locator(f'[data-action=order-detail][data-id="{order_id}"]').click()
        expect(manager.locator('#modal-body')).to_contain_text('ضيف — الجوال غير موثق')
        manager.locator(f'[data-action=assign][data-id="{order_id}"]').click()
        _submit_modal(manager, {'driver_shift_id': driver_shift})
        driver.locator('#navigation [data-page=tasks]').click()
        with driver.expect_response(lambda response:response.request.method=='POST' and response.url.endswith('/transition')) as acceptance:
            driver.locator('[data-action=task-transition][data-status=accepted]').click()
        assert acceptance.value.status==200,acceptance.value.text()
        assert acceptance.value.json()['task']['status']=='accepted'
        # The branch must read the version after driver acceptance has committed.
        # A click alone starts the async request without waiting for this state.
        expect(driver.locator('[data-action=task-transition][data-status=picked_up]')).to_be_visible()
        branch.locator('[data-page=orders]').click()
        for status in ('handed_over',):
            branch.locator(f'[data-action=order-detail][data-id="{order_id}"]').click()
            with branch.expect_response(lambda response:response.request.method=='POST' and response.url==base+'/api/orders/'+order_id+'/preparation') as handover:
                branch.locator(f'[data-action=prepare][data-id="{order_id}"][data-status={status}]').click()
            assert handover.value.status==200,handover.value.text()
            expect(branch.locator(f'#modal-body [data-action=prepare][data-status={status}]')).not_to_be_visible()
            _close_detail(branch)
        driver.locator('#navigation [data-page=tasks]').click()
        driver.locator('[data-action=task-transition][data-status=picked_up]').click()
        _attach_task_photo(driver)
        _submit_modal(driver)
        driver.locator('[data-action=collect]').click()
        expect(driver.locator('#modal-body input[name=tendered]')).to_have_count(0)
        expect(driver.locator('#modal-body input[name=confirmed]')).to_have_count(0)
        expect(driver.locator('#modal-body select[name=method]')).to_have_value('cash')
        with driver.expect_response(lambda response: response.request.method=='POST' and response.url.endswith('/collect')) as paid:
            _submit_modal(driver)
        assert paid.value.status==200,paid.value.text()
        assert paid.value.request.post_data_json=={'method':'cash','amount_halalas':total,'tendered_halalas':total,'reference':''}
        with db.tx() as conn:
            collection=conn.execute('SELECT * FROM collections WHERE order_id=%s',(order_id,)).fetchone()
            assert collection['amount_halalas']==total and collection['tendered_halalas']==total and collection['change_halalas']==0
        driver.locator('[data-action=delivered]').click()
        _attach_task_photo(driver)
        _submit_modal(driver, {'proof':'دليل تسليم اختبار اصطناعي فقط'})
        _confirm_driver_return_from_browser(driver,base,driver_shift,order_id)
        driver.locator('#navigation [data-page=shifts]').click()
        driver.locator(f'.shift-card [data-action=start-closing][data-id="{driver_shift}"]').click()
        _approve_driver_closure_from_browser(driver,contexts['delivery_manager'],base,driver_shift)
        driver.locator('#blind-closure-form [name=counted]').fill(f'{total/100:.2f}')
        driver.locator('#blind-closure-form [name=terminal_total]').fill('0')
        driver.locator('#save-blind-closure').click()
        expect(driver.locator('#closure-draft-state')).to_contain_text('محفوظة')
        _capture(driver, 'v5-driver-compact-saved-draft')
        _close_detail(driver)
        driver.locator(f'.shift-card [data-action=shift-detail][data-id="{driver_shift}"]').click()
        expect(driver.locator('#blind-closure-form [name=counted]')).to_have_value(f'{total/100:.2f}')
        _fill_closure_inspection(driver)
        _submit_modal(driver, check=['confirm_closure'], driver_end=True)
        manager.locator('[data-page=custody]').click()
        manager.locator('[data-action=confirm-custody]').click()
        expect(manager.locator('#modal-body input[name=received]')).to_have_attribute('type','number')
        expect(manager.locator('#modal-body input[name=confirmed]')).to_have_attribute('type','checkbox')
        with manager.expect_response(lambda response:response.request.method=='POST' and '/api/custody/' in response.url and response.url.endswith('/confirm')) as receipt:
            _submit_modal(manager, {'received':f'{total/100:.2f}'}, check=['confirmed'])
        assert receipt.value.status==200,receipt.value.text()
        assert receipt.value.request.post_data_json=={'received_halalas':total,'confirmed':True}
        with db.tx() as conn:
            assert conn.execute('SELECT status FROM shifts WHERE id=%s',(driver_shift,)).fetchone()['status']=='submitted'
            received=conn.execute("SELECT id,amount_halalas FROM custody_transfers WHERE from_shift_id=%s AND closure AND status='confirmed'",(driver_shift,)).fetchall()
            assert len(received)==1 and received[0]['amount_halalas']==total
            assert conn.execute('SELECT count(*) n FROM closure_reports WHERE shift_id=%s',(driver_shift,)).fetchone()['n']==0
        manager.locator('#navigation [data-page=shifts]').click()
        manager.locator(f'[data-action=shift-detail][data-id="{driver_shift}"]').click()
        stale_approval=manager.locator(f'[data-action=approve-shift][data-id="{driver_shift}"]').evaluate('(button)=>button.outerHTML')
        manager.locator(f'[data-action=approve-shift][data-id="{driver_shift}"]').click()
        expect(manager.locator('#modal-body [data-saved-actual-receipt]')).to_be_visible()
        expect(manager.locator('#modal-body input[name=received]')).to_have_count(0)
        expect(manager.locator('#modal-body [data-action=return-shift]')).to_have_count(0)
        with manager.expect_response(lambda response:response.request.method=='POST' and response.url.endswith('/api/shifts/'+driver_shift+'/driver-close')) as closed:
            _submit_modal(manager, check=['confirmed'])
        assert closed.value.status==200,closed.value.text()
        assert closed.value.request.post_data_json['received_halalas']==total
        with db.tx() as conn:
            saved=conn.execute('SELECT status,submission FROM shifts WHERE id=%s',(driver_shift,)).fetchone()
            assert saved['status']=='closed' and saved['submission']['actual_handover_halalas']==total
            assert conn.execute('SELECT count(*) n FROM closure_reports WHERE shift_id=%s',(driver_shift,)).fetchone()['n']==1
            assert conn.execute("SELECT count(*) n FROM custody_transfers WHERE from_shift_id=%s AND closure AND status='confirmed'",(driver_shift,)).fetchone()['n']==1
        # A stale rendered action from before closure must read current state,
        # show the immutable detail and never offer another receipt/submission.
        expect(manager.locator(f'[data-action=start-closing][data-id="{manager_shift}"]')).to_be_visible()
        stale_writes=[]
        def stale_request(request):
            if request.method=='POST' and request.url.endswith(('/api/shifts/'+driver_shift+'/driver-close','/api/shifts/'+driver_shift+'/approve')):stale_writes.append(request.url)
        manager.on('request',stale_request)
        manager.evaluate("html=>{const host=document.createElement('div');host.id='stale-approved-action';host.innerHTML=html;document.querySelector('#content').append(host);}",stale_approval)
        manager.locator('#stale-approved-action [data-action=approve-shift]').click()
        expect(manager.locator('#modal')).to_be_visible()
        expect(manager.locator('#modal-body #simple-driver-close-form')).to_have_count(0)
        expect(manager.locator('#modal-body #closure-form')).to_have_count(0)
        expect(manager.locator('#modal-body [data-action=approve-shift]')).to_have_count(0)
        assert stale_writes==[]
        manager.remove_listener('request',stale_request)
        _close_detail(manager)
        manager.locator(f'[data-action=start-closing][data-id="{manager_shift}"]').click()
        manager.locator('#closure-form [name=counted]').fill(f'{total/100:.2f}')
        manager.locator('#closure-form [name=handover]').fill(f'{total/100:.2f}')
        manager.locator('#closure-form [name=reference]').fill('V5-SYNTHETIC-MANAGER-BAG')
        expect(manager.locator('#closure-form [name=recipient_user_id]')).not_to_be_visible()
        _capture(manager, 'v5-manager-compact-closure')
        _submit_modal(manager, check=['confirm_closure'], manager_operational=True)
        owner.locator('#navigation [data-page=shifts]').click()
        owner.locator('[data-action=owner-shift-view][data-view=history]').click()
        owner.locator(f'[data-action=shift-detail][data-id="{manager_shift}"]').click()
        expect(owner.locator('#modal-body')).to_contain_text('معتمدة تشغيليًا')
        expect(owner.locator('#modal-body [data-action=approve-shift]')).to_have_count(0)
        _close_detail(owner)
        owner.locator('[data-page=reports]').click()
        expect(owner.locator('#navigation [data-page=reports]')).to_have_attribute('aria-current','page')
        expect(owner.locator('.owner-notifications')).to_be_visible()
        expect(owner.locator('.owner-notifications')).to_contain_text('معتمد نهائيًا')
        expect(owner.locator('.owner-notifications')).to_contain_text('بانتظار قناة البريد')
        _capture(owner, 'v5-owner-final-notification-no-fake-mail')
        with db.tx() as conn:
            assert conn.execute('SELECT count(*) n FROM collections WHERE order_id=%s', (order_id,)).fetchone()['n'] == 1
            assert conn.execute("SELECT count(*) n FROM closure_reports WHERE shift_id IN (%s,%s)", (driver_shift,manager_shift)).fetchone()['n'] == 2
            assert conn.execute("SELECT count(*) n FROM orders WHERE customer_id=%s", (order['customer_id'],)).fetchone()['n'] == 1
            assert conn.execute('SELECT status FROM shifts WHERE id=%s', (manager_shift,)).fetchone()['status'] == 'closed'
            assert not conn.execute('SELECT 1 FROM custody_transfers WHERE from_shift_id=%s',(manager_shift,)).fetchone()
            final_reports=conn.execute('SELECT id,kind,snapshot FROM closure_reports WHERE shift_id IN (%s,%s)',(driver_shift,manager_shift)).fetchall()
        manager_report=next(report['id'] for report in final_reports if report['kind']=='manager')
        manager_snapshot=next(report['snapshot'] for report in final_reports if report['kind']=='manager')
        # Preserve the actual synthetic source even when a saved view fails;
        # status alone cannot distinguish a row lock from a renderer error.
        (ARTIFACTS / 'v5-final-financial-snapshot.json').write_text(json.dumps({'test_only':True,'snapshot':manager_snapshot},ensure_ascii=False,default=str,indent=2)+'\n')
        _match_manager_finances(pages['admin'],base,contexts['admin'],manager_report,0,total)
        saved_report_files = {}
        for report in final_reports:
            assert driver_context.request.get(v5_live_app+'/api/reports/'+report['id']).status==404
            reviewer=contexts['delivery_manager']
            path=base+'/api/reports/'+report['id']+'/renderings/v5/'
            compact=reviewer.request.get(path+'pdf')
            assert compact.status==200,{'status':compact.status,'response':compact.text(),
                                       'renderings':reviewer.request.get(base+'/api/reports/'+report['id']).json()['report']['renderings']}
            assert compact.body().startswith(b'%PDF')
            saved_report_files[(report['id'],report['kind'],'pdf')] = compact.body()
            (ARTIFACTS / ('v5_'+report['kind']+'_final.pdf')).write_bytes(compact.body())
            if report['kind']=='manager':
                for fmt in ('pdf','csv'):
                    detailed=contexts['owner'].request.get(path+fmt)
                    assert detailed.status==200,{'status':detailed.status,'response':detailed.text(),
                                                'renderings':contexts['owner'].request.get(base+'/api/reports/'+report['id']).json()['report']['renderings']}
                    saved_report_files[(report['id'],'owner',fmt)] = detailed.body()
                    (ARTIFACTS / ('v5_owner_final.'+fmt)).write_bytes(detailed.body())
        # Restart the actual HTTP process against the SAME isolated PostgreSQL
        # schema. Startup executes all safe migrations/catalog import again;
        # it must not reset the guest identity, ledger, closures or saved bytes.
        def persistence_state():
            with db.tx() as conn:
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
                return {
                    'order': conn.execute('SELECT id,order_no,customer_id,customer,snapshot,total_halalas,payment_status,delivery_status FROM orders WHERE id=%s',(order_id,)).fetchone(),
                    'shifts': conn.execute('SELECT id,status,submission FROM shifts WHERE id IN (%s,%s) ORDER BY id',(driver_shift,manager_shift)).fetchall(),
                    'collections': conn.execute('SELECT * FROM collections WHERE order_id=%s ORDER BY id',(order_id,)).fetchall(),
                    'reports': conn.execute('SELECT id,snapshot,pdf_data,csv_data FROM closure_reports WHERE shift_id IN (%s,%s) ORDER BY id',(driver_shift,manager_shift)).fetchall(),
                    'renderings': conn.execute('SELECT report_id,template_version,view_kind,status,source_sha256,html_data,pdf_data,csv_data FROM report_renderings ORDER BY report_id,view_kind').fetchall(),
                    'notifications': conn.execute('SELECT * FROM report_notifications ORDER BY id').fetchall(),
                    'financial_matches': conn.execute('SELECT * FROM manager_financial_matches ORDER BY id').fetchall(),
                    'migrations': conn.execute('SELECT version,sha256 FROM schema_migrations ORDER BY version').fetchall(),
                }
        before_restart = persistence_state()
        assert before_restart['order']['snapshot'] == order['snapshot']
        base.restart()
        assert base.restart_count == 1
        assert persistence_state() == before_restart
        for role, context in contexts.items():
            session = context.request.get(base+'/api/session', headers={'X-KPS-Context':'customer' if role=='guest' else 'work'})
            assert session.status == 200 and session.json()['user'] and session.json()['csrf_token'], role
        tracked = customer_context.request.get(base+'/api/orders/'+order_id)
        assert tracked.status == 200 and tracked.json()['order']['snapshot'] == original_customer_snapshot
        assert tracked.json()['order']['delivery_status'] == 'delivered'
        for (rid,role,fmt),contents in saved_report_files.items():
            context = contexts['delivery_manager'] if role in ('driver','manager') else contexts['owner']
            response = context.request.get(base+'/api/reports/'+rid+'/renderings/v5/'+fmt)
            assert response.status == 200 and response.body() == contents
        customer.reload()
        expect(customer.locator('.product-card:not([data-product-id="kps-london-cake-combo"]):not([data-product-id="kps-sahlab"]):not([data-product-id="kps-hot-chocolate"]):not([data-product-id="kps-cloud-cake-combo"])')).to_have_count(31)
        owner.reload()
        expect(owner.locator('#app-shell')).to_be_visible()
        owner.locator('[data-page=reports]').click()
        expect(owner.locator('#navigation [data-page=reports]')).to_have_attribute('aria-current','page')
        expect(owner.locator('.owner-notifications')).to_contain_text('معتمد نهائيًا')
        _capture(owner, 'v5-owner-reports-after-real-http-restart')
        assert not any(errors), errors
        (ARTIFACTS / 'v5-browser-evidence-metadata.json').write_text(json.dumps({
            'test_only': True, 'real_http': True, 'network_api_interception': False,
            'database': 'UUID-isolated PostgreSQL schema', 'widths_px': WIDTHS,
            'physical_device_test': False, 'external_email_delivery_tested': False,
            'staff_authentication': 'four-digit SMS through real UI; only provider I/O synthetic',
            'sms_configured': True, 'sms_provider_synthetic': True, 'whatsapp_configured': False, 'font_loads': fonts,
            'financial_events': {'orders':1,'collections':1,'driver_closures':1,'manager_closures':1,'independent_financial_matches':1},
            'actual_http_process_restarts': base.restart_count,
            'restart_database_and_saved_report_bytes_identical': True,
            'authenticated_guest_and_staff_sessions_survived_restart': True,
            'saved_report_sha256': {rid+':'+role+':'+fmt:hashlib.sha256(contents).hexdigest()
                                    for (rid,role,fmt),contents in saved_report_files.items()},
        },ensure_ascii=False,indent=2)+'\n')
    finally:
        for context in contexts.values():
            context.close()

