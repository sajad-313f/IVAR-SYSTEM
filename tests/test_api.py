"""End-to-end API tests: they run in order and share one database (see conftest.py)."""
import io
import hashlib
import sqlite3
from datetime import timedelta

import pytest

from conftest import DEV_PW, HTML, OWNER_PW, SETUP_TOKEN, FakeSMTP, Client, last_token

S = {}  # shared state between ordered tests


def ok(r, code=200):
    assert r.status_code == code, (r.status_code, r.get_data(as_text=True)[:300])
    return r.get_json()


# ---------------------------------------------------------------- setup & auth
def test_setup_requires_token_and_creates_owner_and_developer(env):
    c = Client(env)
    assert ok(c.get('/api/status'))['needs_setup'] is True
    data = {'owner_email': 'owner@example.com', 'owner_name': 'Ali Hassan Jasim', 'owner_password': OWNER_PW,
            'developer_email': 'dev@example.com', 'developer_name': 'Dev Admin'}
    assert c.post('/api/setup', {**data, 'setup_token': 'wrong'}).status_code == 403
    assert c.post('/api/setup', {**data, 'setup_token': SETUP_TOKEN, 'owner_password': 'short'}).status_code == 400
    j = ok(c.post('/api/setup', {**data, 'setup_token': SETUP_TOKEN}))
    assert j['verification_email_sent'] is False and j['developer_link']
    S['dev_token'] = j['developer_link'].rsplit('/', 1)[1]
    assert c.post('/api/setup', {**data, 'setup_token': SETUP_TOKEN}).status_code == 403  # one-time only
    assert ok(c.get('/api/status'))['needs_setup'] is False
    # The original owner and first developer are both system operators.
    conn = sqlite3.connect(env.config['DB_PATH'])
    for email in ('owner@example.com', 'dev@example.com'):
        user_id = conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()[0]
        assert conn.execute("SELECT 1 FROM platform_operators WHERE user_id=?", (user_id,)).fetchone()
    conn.close()


def test_developer_sets_own_password_and_has_full_access(env):
    c = Client(env)
    ok(c.post('/api/password/reset', {'token': S['dev_token'], 'new_password': DEV_PW}))
    assert c.post('/api/password/reset', {'token': S['dev_token'], 'new_password': DEV_PW}).status_code == 400  # single use
    j = ok(c.login('dev@example.com', DEV_PW))
    assert j['user']['role'] == 'developer_super_admin'
    assert j['user']['is_platform_operator'] is True
    assert c.get('/api/platform/tenants').status_code == 200
    assert j['user']['email_verified'] is False   # a hand-delivered link must never count as email verification
    perms = j['user']['perms']
    assert set(perms) >= {'users', 'maintenance', 'payroll', 'audit'}
    assert all(len(a) == 8 for a in perms.values())
    ok(c.get('/api/maintenance/diagnostics'))


def test_owner_login_csrf_and_lockout(env):
    c = Client(env)
    assert c.login('owner@example.com', 'wrong-password-1').status_code == 401
    j = ok(c.login('owner@example.com', OWNER_PW))
    assert j['user']['role'] == 'owner' and j['user']['email_verified'] is False
    S['owner'] = c
    no_csrf = env.test_client()
    no_csrf.set_cookie('ivar_session', c.c.get_cookie('ivar_session').value)
    assert no_csrf.post('/api/expenses', json={'category': 'x', 'amount': 1}).status_code == 403
    # lockout after repeated failures (does not affect the owner session used above)
    x = Client(env)
    for _ in range(8):
        x.login('dev@example.com', 'bad-password-99')
    assert x.login('dev@example.com', DEV_PW).status_code == 401
    conn = sqlite3.connect(env.config['DB_PATH'])
    conn.execute("UPDATE users SET locked_until=NULL,failed_logins=0 WHERE email='dev@example.com'")
    conn.commit()
    conn.close()


def test_login_screen_uses_saved_business_name(env):
    owner = Client(env)
    ok(owner.login('owner@example.com', OWNER_PW))
    current = ok(owner.get('/api/settings'))['settings']['business_name']
    renamed = 'IVAR GAMING TEST HALL'
    ok(owner.put('/api/settings', {'business_name': renamed}))
    public = ok(Client(env).get('/api/login/staff'))
    assert public['business_name'] == renamed
    ok(owner.put('/api/settings', {'business_name': current}))


def test_email_change_needs_real_verification(env, smtp, monkeypatch):
    c = S['owner']
    monkeypatch.delenv('SMTP_HOST')
    r = c.post('/api/account/email/request', {'current_password': OWNER_PW, 'new_email': 'new@example.com'})
    assert r.status_code == 503  # SMTP not configured -> must not pretend it worked
    assert ok(c.get('/api/me'))['user']['email'] == 'owner@example.com'
    monkeypatch.setenv('SMTP_HOST', 'smtp.test')
    assert c.post('/api/account/email/request', {'current_password': 'wrong', 'new_email': 'new@example.com'}).status_code == 403
    ok(c.post('/api/account/email/request', {'current_password': OWNER_PW, 'new_email': 'new@example.com'}))
    assert ok(c.get('/api/me'))['user']['email'] == 'owner@example.com'    # old email stays active until confirmed
    tok = last_token('confirm-email', 'new@example.com')
    assert c.post('/api/account/email/confirm', {'token': 'bogus'}).status_code == 400
    ok(c.post('/api/account/email/confirm', {'token': tok}))   # confirms with the real emailed token
    c2 = Client(env)
    assert c2.login('owner@example.com', OWNER_PW).status_code == 401
    ok(c2.login('new@example.com', OWNER_PW))
    S['owner'] = c2
    # audit trail
    log = ok(c2.get('/api/audit?action=email_changed'))['log']
    assert log and 'new@example.com' in log[0]['new_json']
    assert any(to == 'owner@example.com' and 'تغيير البريد' in subj for to, subj, _ in smtp)   # previous address notified


def test_password_change_and_recovery(env, smtp):
    c = S['owner']
    assert c.post('/api/account/password', {'current_password': 'nope', 'new_password': 'Another-Pass-9'}).status_code == 403
    assert c.post('/api/account/password', {'current_password': OWNER_PW, 'new_password': '12345678901'}).status_code == 400
    ok(c.post('/api/password/forgot', {'email': 'nobody@example.com'}))       # no user enumeration
    ok(c.post('/api/password/forgot', {'email': 'new@example.com'}))
    tok = last_token('reset', 'new@example.com')
    old_session_client = c
    ok(Client(env).post('/api/password/reset', {'token': tok, 'new_password': 'Reset-Pass-4567'}))
    assert old_session_client.get('/api/me').status_code == 401              # sessions revoked on reset
    n = Client(env)
    ok(n.login('new@example.com', 'Reset-Pass-4567'))
    S['owner'] = n
    S['owner_pw'] = 'Reset-Pass-4567'


# ---------------------------------------------------------------- users & permissions
def test_employee_and_cashier_accounts_have_separate_fixed_permissions(env):
    o = S['owner']
    employee_id = ok(o.post('/api/users', {'role': 'employee', 'full_name': 'Ahmed Ali', 'password': 'Emp-Pass-1234'}))['id']
    ok(o.post('/api/users', {'role': 'cashier', 'full_name': 'Ahmed Ali Kareem', 'password': 'Emp-Pass-5678'}))
    staff = Client(env)
    sj = ok(staff.login('Ahmed Ali', 'Emp-Pass-1234'))
    assert sj['user']['must_change_password'] is False
    assert sj['user']['role_label'] == 'موظف'
    assert staff.get('/api/devices').status_code == 200
    # Employees can create an order from a table, but cannot close the game session or cancel the bill.
    staff_test_device = ok(o.post('/api/devices', {'name': 'Staff Permission Test Table', 'kind': 'pc'}))['id']
    table_order = ok(staff.post(f'/api/devices/{staff_test_device}/order'))
    assert staff.post(f'/api/orders/{table_order["id"]}/cancel', {'reason': 'test'}).status_code == 403
    session = ok(o.post('/api/sessions', {'device_id': staff_test_device}))
    test_game = ok(o.post('/api/games', {'name': 'Staff Permission Test Game', 'platform': 'pc'}))['id']
    assert staff.patch(f'/api/sessions/{session["id"]}', {'game_id': test_game}).status_code == 200
    assert staff.patch(f'/api/sessions/{session["id"]}', {'game_id': test_game, 'add_minutes': 10, 'add_price': 1}).status_code == 403
    assert staff.post(f'/api/sessions/{session["id"]}/stop').status_code == 403
    ok(o.post(f'/api/sessions/{session["id"]}/stop'))
    ok(o.post(f'/api/orders/{table_order["id"]}/cancel', {'reason': 'test cleanup'}))
    assert staff.get('/api/account/sessions').status_code == 403
    assert staff.get('/api/register').status_code == 403
    assert staff.post('/api/orders').status_code == 403  # employee accounts open orders only from a table
    assert staff.put('/api/users/1/permissions', {'perms': {'checkout': ['create']}}).status_code == 403
    # A staff member may change their own permanent password without a forced first-login reset.
    ok(staff.post('/api/account/password', {'current_password': 'Emp-Pass-1234', 'new_password': 'Emp-Final-1234x'}))
    # Owner can replace a permanent staff password at any time; the old session and password stop working.
    ok(o.post(f'/api/users/{employee_id}/reset-password', {'password': 'Owner-Reset-9876'}))
    assert staff.get('/api/me').status_code == 401
    assert Client(env).login('Ahmed Ali', 'Emp-Final-1234x').status_code == 401
    reset_staff = Client(env)
    ok(reset_staff.login('Ahmed Ali', 'Owner-Reset-9876'))
    assert reset_staff.get('/api/me').get_json()['user']['must_change_password'] is False
    e2 = Client(env)
    ok(e2.login('Ahmed Ali Kareem', 'Emp-Pass-5678'))
    assert e2.get('/api/me').get_json()['user']['role_label'] == 'كاشير'
    # Cashiers can end a table session; employee accounts cannot.
    cash_session = ok(e2.post('/api/sessions', {'device_id': staff_test_device}))
    ok(e2.post(f'/api/sessions/{cash_session["id"]}/stop'))
    ok(o.post(f'/api/orders/{cash_session["order_id"]}/cancel', {'reason': 'test cleanup'}))
    S['emp'] = e2
    for url in ('/api/users', '/api/employees', '/api/payroll', '/api/reports/summary', '/api/audit', '/api/suppliers',
                '/api/maintenance/diagnostics', '/api/settings'):
        assert e2.get(url).status_code == 403, url
    assert e2.get('/api/devices').status_code == 200
    assert e2.post('/api/users', {'role': 'manager', 'full_name': 'X Y Z', 'email': 'x@x.com'}).status_code == 403
    for url in ('/api/dashboard', '/api/kitchen', '/api/bookings', '/api/tournaments', '/api/customers'):        # an employee only takes orders at the tables
        assert e2.get(url).status_code == 403, url
    assert e2.get('/api/products').status_code == 200 and e2.get('/api/devices').status_code == 200            # …so the item picker and the tables still load


def test_manager_permissions_are_set_by_owner_and_enforced_server_side(env):
    o = S['owner']
    j = ok(o.post('/api/users', {'role': 'manager', 'full_name': 'Sara Mgr', 'email': 'mgr@example.com'}))
    assert j['setup_link']
    m = Client(env)
    ok(m.post('/api/password/reset', {'token': j['setup_link'].rsplit('/', 1)[1], 'new_password': 'Mgr-Pass-12345'}))
    ok(m.login('mgr@example.com', 'Mgr-Pass-12345'))
    assert m.get('/api/products').status_code == 403   # custom mode: nothing until the owner grants it
    uid = [u for u in ok(o.get('/api/users'))['users'] if u['email'] == 'mgr@example.com'][0]['id']
    ok(o.put(f'/api/users/{uid}/permissions', {'perms': {'products': ['view', 'create'], 'inventory': ['view']}}))
    assert m.get('/api/products').status_code == 200
    assert m.post('/api/products', {'name': 'x', 'price': 1000}).status_code == 200
    assert m.patch('/api/products/1', {'price': 5}).status_code == 403   # edit not granted
    assert m.get('/api/inventory/items').status_code == 200
    assert m.get('/api/purchases').status_code == 403
    S['mgr'], S['mgr_id'] = m, uid


# ---------------------------------------------------------------- catalogue, inventory, purchasing
def test_inventory_purchase_receive_partial_and_weighted_cost(env):
    o = S['owner']
    wh = ok(o.get('/api/warehouses'))['warehouses'][0]['id']
    S['wh'] = wh
    S['milk'] = ok(o.post('/api/inventory/items', {'name': 'حليب', 'unit': 'مل', 'purchase_unit': 'لتر', 'unit_factor': 1000, 'min_stock': 500}))['id']
    S['choc'] = ok(o.post('/api/inventory/items', {'name': 'شوكولاتة', 'unit': 'غم', 'min_stock': 100}))['id']
    sup = ok(o.post('/api/suppliers', {'name': 'مورد الحليب'}))['id']
    S['sup'] = sup
    p = ok(o.post('/api/purchases', {'supplier_id': sup, 'warehouse_id': wh, 'invoice_no': 'A1', 'paid': 5000, 'delivery_cost': 2000,
                                     'items': [{'item_id': S['milk'], 'qty': 10, 'unit_price': 1500},
                                               {'item_id': S['choc'], 'qty': 2000, 'unit_price': 10}]}))
    assert p['total'] == 10 * 1500 + 2000 * 10 + 2000
    stock = lambda i: sum(r['qty'] for r in ok(o.get('/api/inventory/stock'))['stock'] if r['item_id'] == i)
    assert stock(S['milk']) == 0                      # creating a purchase must NOT change stock
    pur = ok(o.get(f'/api/purchases/{p["id"]}'))['purchase']
    pi = {i['item_id']: i['id'] for i in pur['items']}
    ok(o.post(f'/api/purchases/{p["id"]}/receive', {'items': [{'purchase_item_id': pi[S['milk']], 'qty': 4}]}))
    assert stock(S['milk']) == 4000                   # 4 litres * 1000 (unit conversion)
    assert o.post(f'/api/purchases/{p["id"]}/receive', {'items': [{'purchase_item_id': pi[S['milk']], 'qty': 7}]}).status_code == 400
    r = ok(o.post(f'/api/purchases/{p["id"]}/receive', {'items': [{'purchase_item_id': pi[S['milk']], 'qty': 6},
                                                                   {'purchase_item_id': pi[S['choc']], 'qty': 2000}]}))
    assert r['status'] == 'received' and stock(S['milk']) == 10000
    items = {i['name']: i for i in ok(o.get('/api/inventory/items'))['items']}
    landed_factor = (10 * 1500 + 20000 + 2000) / (10 * 1500 + 20000)
    assert items['حليب']['avg_cost'] == pytest.approx(1.5 * landed_factor, rel=1e-6)
    # supplier balance = total - paid
    assert ok(o.get('/api/suppliers'))['suppliers'][0]['balance'] == p['total'] - 5000
    ok(o.post(f'/api/suppliers/{sup}/payments', {'amount': 1000}))
    assert o.post(f'/api/suppliers/{sup}/payments', {'amount': 10 ** 9}).status_code == 400


def test_products_with_recipes_and_cost_visibility(env):
    o = S['owner']
    cat = ok(o.post('/api/categories', {'name': 'موهيتو', 'department': 'mini_bar'}))['id']
    hk = ok(o.post('/api/categories', {'name': 'أركيلة', 'department': 'hookah'}))['id']
    S['mojito'] = ok(o.post('/api/products', {'name': 'موهيتو فراولة', 'price': 4000, 'category_id': cat,
                                              'recipe': [{'item_id': S['milk'], 'qty': 100}, {'item_id': S['choc'], 'qty': 10}]}))['id']
    S['hookah'] = ok(o.post('/api/products', {'name': 'أركيلة تفاحتين', 'price': 6000, 'cost': 1500, 'category_id': hk}))['id']
    prods = {p['name']: p for p in ok(o.get('/api/products'))['products']}
    assert prods['موهيتو فراولة']['cost_calc'] > 0 and prods['موهيتو فراولة']['department'] == 'mini_bar'
    assert prods['أركيلة تفاحتين']['department'] == 'hookah'
    emp_view = ok(S['emp'].get('/api/products'))['products']
    assert emp_view and 'cost' not in emp_view[0] and 'cost_calc' not in emp_view[0]   # cost hidden from employees


# ---------------------------------------------------------------- devices, sessions
def test_session_lifecycle_pricing_pause_extend_transfer(env):
    o = S['owner']
    d1 = ok(o.post('/api/devices', {'name': 'PC-1', 'kind': 'pc', 'hourly_rate': 3000}))['id']
    d2 = ok(o.post('/api/devices', {'name': 'PS5-1', 'kind': 'ps5', 'hourly_rate': 5000}))['id']
    S['d1'], S['d2'] = d1, d2
    g1 = ok(o.post('/api/games', {'name': 'FIFA', 'platform': 'ps5'}))['id']
    cust = ok(o.post('/api/customers', {'name': 'زبون تجريبي', 'phone': '0770'}))['id']
    S['cust'] = cust
    s = ok(S['emp'].post('/api/sessions', {'device_id': d1, 'customer_id': cust, 'game_id': g1, 'planned_minutes': 60}))
    assert S['emp'].post('/api/sessions', {'device_id': d1}).status_code == 400           # device busy
    devs = {d['id']: d for d in ok(o.get('/api/devices'))['devices']}
    assert devs[d1]['state'] == 'occupied'
    ok(o.post(f'/api/sessions/{s["id"]}/pause'))
    ok(o.post(f'/api/sessions/{s["id"]}/resume'))
    assert ok(o.post(f'/api/sessions/{s["id"]}/extend', {'minutes': 30}))['planned_minutes'] == 90
    # make the session start 1h10m ago to test pricing deterministically
    conn = sqlite3.connect(env.config['DB_PATH'])
    from ivar.core import iso, now_dt
    conn.execute('UPDATE game_sessions SET started_at=? WHERE id=?', (iso(now_dt() - timedelta(minutes=70)), s['id']))
    conn.commit()
    conn.close()
    r = ok(o.post(f'/api/sessions/{s["id"]}/stop'))
    assert r['price'] == 3500   # 70 min * 3000/h = 3500, rounded up to the 250 step
    S['sess_order'] = r['order_id']
    # a broken device cannot start sessions; marking broken is blocked while in use
    ok(o.patch(f'/api/devices/{d2}', {'status': 'broken'}))
    assert o.post('/api/sessions', {'device_id': d2}).status_code == 400
    ok(o.patch(f'/api/devices/{d2}', {'status': 'available'}))
    s2 = ok(o.post('/api/sessions', {'device_id': d2}))
    assert o.patch(f'/api/devices/{d2}', {'status': 'broken'}).status_code == 400
    # d1 still carries the unpaid invoice of the first guest, so a player cannot be moved onto it
    assert o.post(f'/api/sessions/{s2["id"]}/transfer', {'device_id': d1}).status_code == 400
    d3 = ok(o.post('/api/devices', {'name': 'PC-2', 'kind': 'pc', 'hourly_rate': 3000}))['id']
    t = ok(o.post(f'/api/sessions/{s2["id"]}/transfer', {'device_id': d3}))
    ok(o.post(f'/api/sessions/{t["id"]}/stop'))


# ---------------------------------------------------------------- POS
def test_pos_requires_register_and_payment_deducts_stock_once(env):
    e = S['emp']
    o = S['owner']
    oid = ok(e.post('/api/orders', {'customer_id': S['cust']}))['id']
    ok(e.post(f'/api/orders/{oid}/items', {'product_id': S['mojito'], 'qty': 2}))
    ok(e.post(f'/api/orders/{oid}/items', {'product_id': S['hookah'], 'qty': 1}))
    assert e.post(f'/api/orders/{oid}/pay', {'payments': [{'method': 'cash', 'amount': 14000}]}).status_code == 400  # no register
    ok(e.post('/api/register/open', {'opening_amount': 10000}))
    sent = ok(e.post(f'/api/orders/{oid}/send'))
    assert sent['jobs'] == 2                                            # mini_bar + hookah tickets, one order id
    assert ok(e.post(f'/api/orders/{oid}/send'))['jobs'] == 0           # duplicate prevention
    order = ok(e.get(f'/api/orders/{oid}'))['order']
    assert order['total'] == 14000
    assert e.post(f'/api/orders/{oid}/pay', {'payments': [{'method': 'cash', 'amount': 99999}]}).status_code == 400  # overpay
    ok(e.post(f'/api/orders/{oid}/pay', {'payments': [{'method': 'cash', 'amount': 5000}]}))
    stock = lambda i: sum(r['qty'] for r in ok(o.get('/api/inventory/stock'))['stock'] if r['item_id'] == i)
    assert stock(S['milk']) == 10000                                     # not deducted while unpaid
    r = ok(e.post(f'/api/orders/{oid}/pay', {'payments': [{'method': 'card', 'amount': 4000}, {'method': 'zaincash', 'amount': 5000}]}))
    assert r['completed'] is True
    assert stock(S['milk']) == 10000 - 200 and stock(S['choc']) == 2000 - 20
    assert e.post(f'/api/orders/{oid}/pay', {'payments': [{'method': 'cash', 'amount': 1}]}).status_code == 400  # already completed
    assert stock(S['milk']) == 10000 - 200
    c = ok(o.get(f'/api/customers/{S["cust"]}'))['customer']
    assert c['points'] == 14 and c['visits'] == 1
    jobs = ok(o.get('/api/print-jobs'))['jobs']
    assert any(j['kind'] == 'invoice' and j['order_id'] == oid for j in jobs)
    S['paid_order'] = oid


def test_session_order_flow_and_cannot_pay_with_live_session(env):
    e = S['emp']
    s = ok(e.post('/api/sessions', {'device_id': S['d1']}))
    oid = s['order_id']
    assert oid == S['sess_order']              # the table keeps ONE open invoice: the new game joins the unpaid one (3500)
    ok(e.post(f'/api/orders/{oid}/items', {'product_id': S['mojito']}))
    assert e.post(f'/api/orders/{oid}/pay', {'payments': [{'method': 'cash', 'amount': 4000}]}).status_code == 400
    ok(e.post(f'/api/sessions/{s["id"]}/stop'))
    ok(e.post(f'/api/orders/{oid}/pay', {'payments': [{'method': 'cash', 'amount': ok(e.get(f"/api/orders/{oid}"))["order"]["total"]}]}))
    assert ok(e.get(f'/api/orders/{oid}'))['order']['status'] == 'completed'
    open_ids = [x['id'] for x in ok(e.get('/api/orders?status=open'))['orders']]
    assert oid not in open_ids


def test_discount_limits_cancellation_approval_and_returns(env):
    e, o = S['emp'], S['owner']
    oid = ok(e.post('/api/orders'))['id']
    ok(e.post(f'/api/orders/{oid}/items', {'product_id': S['hookah'], 'qty': 2}))     # 12000
    assert e.post(f'/api/orders/{oid}/discount', {'amount': 500}).status_code == 400   # reason required
    ok(e.post(f'/api/orders/{oid}/discount', {'amount': 1200, 'reason': 'زبون دائم'}))  # 10% allowed
    assert e.post(f'/api/orders/{oid}/discount', {'amount': 6000, 'reason': 'x'}).status_code == 403  # 50% needs approval
    ok(o.post(f'/api/orders/{oid}/discount', {'amount': 6000, 'reason': 'تعويض'}))
    assert ok(e.get(f'/api/orders/{oid}'))['order']['total'] == 6000
    # a cashier cannot cancel an invoice at all (not even as a request): only the manager, and only with a reason
    assert e.post(f'/api/orders/{oid}/cancel', {'reason': 'خطأ بالطلب'}).status_code == 403
    assert e.post(f'/api/orders/{oid}/cancel-decision', {'approve': True}).status_code == 403
    assert ok(o.get(f'/api/orders/{oid}'))['order']['status'] == 'open'
    assert o.post(f'/api/orders/{oid}/cancel', {}).status_code == 400 and o.post(f'/api/orders/{oid}/cancel', {'reason': ' '}).status_code == 400
    assert ok(o.post(f'/api/orders/{oid}/cancel', {'reason': 'خطأ بالطلب'}))['status'] == 'cancelled'
    assert ok(o.get(f'/api/orders/{oid}'))['order']['status'] == 'cancelled'
    # returns need approval permission and an open register; cannot exceed the invoice
    p = S['paid_order']
    assert e.post(f'/api/orders/{p}/return', {'amount': 1000, 'reason': 'x'}).status_code == 403
    ok(o.post('/api/register/open', {'opening_amount': 0}))
    assert o.post(f'/api/orders/{p}/return', {'amount': 10 ** 7, 'reason': 'x'}).status_code == 400
    ok(o.post(f'/api/orders/{p}/return', {'amount': 4000, 'reason': 'مشروب خاطئ'}))
    assert ok(o.get(f'/api/orders/{p}'))['order']['status'] == 'completed'   # partial return keeps it completed


def test_register_close_with_difference(env):
    e = S['emp']
    reg = ok(e.get('/api/register'))['register']
    # opening 10000 + cash sales 5000(order 1) + 4000 (session order cash) ; card/zain excluded
    r = ok(e.post('/api/register/close', {'counted_amount': reg['expected'] - 500}))
    assert r['diff'] == -500


# ---------------------------------------------------------------- reports & finance
def test_reports_revenue_profit_definitions(env):
    o = S['owner']
    today = ok(o.get('/api/dashboard'))['today']
    s = ok(o.get('/api/reports/summary'))
    assert s['revenue'] == s['gross_sales'] - s['returns'] and s['returns'] == 4000
    assert s['gross_profit'] == s['revenue'] - s['cogs']
    ok(o.post('/api/expenses', {'category': 'كهرباء', 'amount': 3000}))
    ok(o.post('/api/expenses', {'category': 'شراء جهاز', 'amount': 900000, 'kind': 'asset'}))
    s2 = ok(o.get('/api/reports/summary'))
    assert s2['operating_expenses'] == 3000 and s2['asset_purchases_excluded'] == 900000   # assets kept out of profit
    assert s2['operating_profit'] == s2['gross_profit'] - 3000 - s2['payroll_paid'] - s2['waste_cost']
    prods = ok(o.get('/api/reports/products'))['products']
    assert {p['name'] for p in prods} >= {'موهيتو فراولة', 'أركيلة تفاحتين'}
    assert ok(o.get('/api/reports/products?department=hookah'))['products'][0]['name'] == 'أركيلة تفاحتين'
    assert today['orders'] >= 1


def test_exports_csv_and_xlsx_with_permissions(env):
    o, e = S['owner'], S['emp']
    r = o.get('/api/export/sales?format=csv')
    assert r.status_code == 200 and r.data.startswith('﻿'.encode())
    r = o.get('/api/export/summary?format=xlsx')
    assert r.status_code == 200 and r.data[:2] == b'PK'
    assert e.get('/api/export/sales').status_code == 403
    ok(o.post('/api/expenses', {'category': '=HYPERLINK("http://x")', 'amount': 1}))     # CSV injection guard
    assert "'=HYPERLINK" in o.get('/api/export/expenses').get_data(as_text=True)


# ---------------------------------------------------------------- HR
def test_employee_records_attendance_payroll_performance(env):
    o, e = S['owner'], S['emp']
    ok(o.post('/api/employees', {'full_name': 'Ahmed Ali Kareem', 'account_type': 'cashier', 'job_title': 'كاشير', 'base_salary': 600000, 'password': 'Emp-Pass-9999',
                                 'phone': '0770'}))
    row = [x for x in ok(o.get('/api/employees'))['employees'] if x['has_login']][0]
    eid = row['id']
    # link our existing employee user to a record via direct DB (the owner UI creates users via /employees with a password)
    assert o.post('/api/employees', {'full_name': 'Two Names', 'base_salary': 1}).status_code == 400
    mgr_view = ok(S['mgr'].get('/api/employees')) if S['mgr'].get('/api/employees').status_code == 200 else None
    assert mgr_view is None                                      # manager without the module sees nothing
    # employee logs in with the new record's credentials and uses self-service attendance
    e3 = Client(env)
    ok(e3.login('Ahmed Ali Kareem', 'Emp-Pass-9999'))
    ok(e3.post('/api/account/password', {'current_password': 'Emp-Pass-9999', 'new_password': 'Emp-Final-9999x'}))
    e3 = Client(env)
    ok(e3.login('Ahmed Ali Kareem', 'Emp-Final-9999x'))
    ci = ok(e3.post('/api/me/checkin'))
    assert e3.post('/api/me/checkin').status_code == 400          # once per day
    ok(e3.post('/api/me/break')); ok(e3.post('/api/me/break'))
    ok(e3.post('/api/me/checkout'))
    month = ok(o.get('/api/attendance/summary'))['summary']
    assert any(x['present'] == 1 for x in month)
    # attendance of other staff is not visible to employees
    assert e3.get('/api/attendance').status_code == 403
    # payroll
    from ivar.core import today_local
    m = today_local()[:7]
    ok(o.post('/api/payroll/adjustments', {'employee_id': eid, 'month': m, 'kind': 'advance', 'amount': 100000}))
    ok(o.post('/api/payroll/adjustments', {'employee_id': eid, 'month': m, 'kind': 'deduction', 'amount': 25000, 'note': 'غياب'}))
    ok(o.post('/api/payroll/generate', {'month': m}))
    rec = [p for p in ok(o.get(f'/api/payroll?month={m}'))['payroll'] if p['employee_id'] == eid][0]
    assert rec['net'] == 600000 - 100000 - 25000 + rec['overtime'] + rec['bonus']
    ok(o.post(f'/api/payroll/{rec["id"]}/pay'))
    assert o.post(f'/api/payroll/{rec["id"]}/pay').status_code == 400
    assert o.post('/api/payroll/adjustments', {'employee_id': eid, 'month': m, 'kind': 'bonus', 'amount': 1}).status_code == 400  # paid month locked
    assert ok(o.get('/api/reports/summary'))['payroll_paid'] == rec['net']
    # performance needs real attribution; bonus requires approve permission and never auto-applies
    perf = ok(o.get('/api/performance?period=monthly'))
    assert perf['rows'] and 'score' in perf['rows'][0] and 'ليست حكماً' in perf['note']
    assert e3.get('/api/performance').status_code == 403
    assert S['mgr'].post('/api/performance/bonus', {'employee_id': eid, 'month': m, 'amount': 5000}).status_code == 403
    ok(o.put(f'/api/users/{S["mgr_id"]}/permissions', {'perms': {'payroll': ['view', 'approve']}}))
    S['eid'] = eid


def test_terminate_revokes_sessions_and_rehire_preserves_history(env):
    o = S['owner']
    victim = Client(env)
    ok(victim.login('Ahmed Ali Kareem', 'Emp-Final-9999x'))
    assert victim.get('/api/devices').status_code == 200
    assert o.post(f'/api/employees/{S["eid"]}/terminate', {}).status_code == 400   # reason required
    ok(o.post(f'/api/employees/{S["eid"]}/terminate', {'reason': 'استقالة'}))
    assert victim.get('/api/devices').status_code == 401                          # session revoked immediately
    assert Client(env).login('Ahmed Ali Kareem', 'Emp-Final-9999x').status_code == 403
    ok(o.post(f'/api/employees/{S["eid"]}/rehire'))
    emp = ok(o.get(f'/api/employees/{S["eid"]}'))['employee']
    assert len(emp['periods']) == 2 and emp['periods'][0]['end_reason'] == 'استقالة'


def test_employee_documents_are_private_and_type_checked(env):
    o, e = S['owner'], S['emp']
    bad = o.req('post', f'/api/employees/{S["eid"]}/documents', data={'kind': 'cv', 'file': (io.BytesIO(b'x'), 'evil.exe')},
                content_type='multipart/form-data')
    assert bad.status_code == 400
    good = o.req('post', f'/api/employees/{S["eid"]}/documents', data={'kind': 'cv', 'file': (io.BytesIO(b'%PDF-1.4 test'), 'cv.pdf')},
                 content_type='multipart/form-data')
    did = ok(good)['id']
    r = o.get(f'/api/documents/{did}')
    assert r.status_code == 200 and r.data.startswith(b'%PDF')
    assert e.get(f'/api/documents/{did}').status_code == 403
    assert Client(env).get(f'/api/documents/{did}').status_code == 401


# ---------------------------------------------------------------- misc modules
def test_qr_ordering_is_public_safe_and_enters_pos(env):
    pub = Client(env)
    menu = ok(pub.get('/api/public/menu?lounge=main'))
    assert 'cost' not in menu['products'][0] and set(menu['products'][0]) == {'id', 'name', 'price', 'category'}
    r = ok(pub.post('/api/public/order', {'lounge': 'main', 'table': 'PC-3', 'name': 'زائر',
                                         'items': [{'product_id': S['mojito'], 'qty': 2}]}))
    pend = ok(S['emp'].get('/api/orders?status=pending'))['orders']
    assert any(p['number'] == r['number'] for p in pend)
    oid = [p for p in pend if p['number'] == r['number']][0]['id']
    assert pub.post('/api/public/order', {'lounge': 'main', 'items': [{'product_id': 99999}]}).status_code == 400
    ok(S['emp'].post(f'/api/orders/{oid}/accept', {}))
    assert ok(S['emp'].get(f'/api/orders/{oid}'))['order']['status'] == 'open'


def test_assets_maintenance_offers_and_alerts(env):
    o = S['owner']
    a = ok(o.post('/api/assets', {'name': 'جهاز PC-1', 'kind': 'pc', 'device_id': S['d1'], 'purchase_cost': 1500000}))['id']
    ok(o.post(f'/api/assets/{a}/status', {'status': 'broken'}))
    devs = {d['id']: d for d in ok(o.get('/api/devices'))['devices']}
    assert devs[S['d1']]['state'] == 'broken'                              # auto-unavailable on the live map
    ok(o.post('/api/maintenance-log', {'asset_id': a, 'problem': 'مروحة', 'cost': 15000, 'next_on': '2027-01-01'}))
    ok(o.post(f'/api/assets/{a}/status', {'status': 'working'}))
    off = ok(o.post('/api/offers', {'name': 'لعب + موهيتو', 'price': 5000, 'est_cost': 6000}))
    assert off['warning']
    assert o.post(f'/api/offers/{off["id"]}/publish', {}).status_code == 409
    ok(o.post(f'/api/offers/{off["id"]}/publish', {'confirm_unprofitable': True}))
    al = ok(o.get('/api/alerts'))
    assert 'ليست إثباتاً' in al['note']
    assert not any(x['type'] == 'cash_discrepancy' for x in al['alerts'])    # -500 is below the default 5000 threshold
    ok(o.put('/api/settings', {'cash_diff_alert': 100}))
    al = ok(o.get('/api/alerts'))
    hit = [x for x in al['alerts'] if x['type'] == 'cash_discrepancy']
    assert hit and 'فرق -500' in hit[0]['evidence']                          # alert carries its evidence


def test_assistant_answers_from_real_data_and_respects_permissions(env):
    o, e = S['owner'], S['emp']
    r = ok(o.post('/api/assistant', {'question': 'شكد ربحت اليوم؟'}))
    assert r['kind'] == 'fact' and 'الربح الإجمالي' in r['answer'] and r['source']
    assert 'موهيتو' in ok(o.post('/api/assistant', {'question': 'شنو أكثر منتج مبيعاً؟'}))['answer']
    assert ok(o.post('/api/assistant', {'question': 'شنو لازم أشتري الأسبوع القادم؟'}))['kind'] == 'estimate'
    assert ok(o.post('/api/assistant', {'question': 'ليش انخفض الربح؟'}))['kind'] == 'analysis'
    assert e.post('/api/assistant', {'question': 'شكد ربحت اليوم؟'}).status_code == 403
    assert ok(o.post('/api/assistant', {'question': 'اي شي غريب'}))['kind'] == 'help'


def test_stock_adjustments_waste_transfer_alerts(env):
    o = S['owner']
    wh2 = ok(o.post('/api/warehouses', {'name': 'مخزن البار'}))['id']
    ok(o.post('/api/inventory/transfer', {'from_warehouse_id': S['wh'], 'to_warehouse_id': wh2, 'item_id': S['choc'], 'qty': 500}))
    assert o.post('/api/inventory/transfer', {'from_warehouse_id': S['wh'], 'to_warehouse_id': wh2, 'item_id': S['choc'], 'qty': 10 ** 6}).status_code == 400
    ok(o.post('/api/inventory/waste', {'warehouse_id': S['wh'], 'item_id': S['choc'], 'qty': 50, 'kind': 'spoilage', 'note': 'انتهت'}))
    assert o.post('/api/inventory/adjust', {'warehouse_id': S['wh'], 'item_id': S['choc'], 'counted': 5}).status_code == 400  # reason
    d = ok(o.post('/api/inventory/adjust', {'warehouse_id': S['wh'], 'item_id': S['choc'], 'counted': 5, 'reason': 'جرد'}))
    assert d['delta'] < 0
    assert not any(i['name'] == 'شوكولاتة' for i in ok(o.get('/api/inventory/alerts'))['low'])   # 505 on hand, min 100
    ok(o.patch(f'/api/inventory/items/{S["choc"]}', {'min_stock': 600}))
    assert any(i['name'] == 'شوكولاتة' for i in ok(o.get('/api/inventory/alerts'))['low'])
    assert ok(o.get('/api/reports/summary'))['waste_cost'] > 0


# ---------------------------------------------------------------- security
def test_audit_log_is_append_only_and_secrets_never_logged(env):
    conn = sqlite3.connect(env.config['DB_PATH'])
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM audit_log")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE audit_log SET action='x'")
    blob = ' '.join(r[0] or '' for r in conn.execute('SELECT new_json FROM audit_log'))
    for secret in (OWNER_PW, DEV_PW, 'Emp-Final-5678x', 'Reset-Pass-4567'):
        assert secret not in blob
    pw_rows = [r[0] for r in conn.execute('SELECT password_hash FROM users')]
    assert all(p.startswith('scrypt$') for p in pw_rows)
    conn.close()
    assert ok(S['owner'].get('/api/audit?limit=5'))['log']


def test_tenant_isolation_idor(env):
    """A second lounge (created by a platform admin) can never read or change the first lounge's records."""
    import ivar.cli  # noqa: F401
    conn = sqlite3.connect(env.config['DB_PATH'])
    from ivar.core import hash_pw, now, norm_name
    conn.execute("INSERT INTO users(tenant_id,role,email,email_verified,full_name,name_norm,password_hash,created_at) "
                 "VALUES(NULL,'platform_super_admin','plat@example.com',1,'Platform Admin','platform admin',?,?)", (hash_pw('Plat-Pass-12345'), now()))
    # Platform-wide access is an explicit operator assignment, not a role-name bypass.
    conn.execute("INSERT OR IGNORE INTO platform_operators(user_id,created_at) "
                 "SELECT id,? FROM users WHERE email='plat@example.com'", (now(),))
    conn.commit()
    conn.close()
    pa = Client(env)
    ok(pa.login('plat@example.com', 'Plat-Pass-12345'))
    assert pa.get('/api/products').status_code == 403           # platform admin cannot browse business data
    assert pa.get('/api/orders').status_code == 403
    t = ok(pa.post('/api/platform/tenants', {'name': 'صالة ثانية', 'slug': 'second', 'owner_email': 'o2@example.com', 'owner_name': 'Owner Two'}))
    # This IDOR scenario represents a tenant that existed before licensing was introduced.
    conn = sqlite3.connect(env.config['DB_PATH'])
    conn.execute("UPDATE tenant_licenses SET status='unissued' WHERE tenant_id=?", (t['id'],))
    conn.commit()
    conn.close()
    delivery = ok(pa.post(f'/api/platform/tenants/{t["id"]}/delivery'))
    assert delivery['owner_email'] == 'o2@example.com'
    assert delivery['owner_name'] == 'Owner Two'
    assert delivery['tenant_name'] == 'صالة ثانية'
    assert delivery['login_path'] == '/#/login'
    assert delivery['expires_hours'] == 72
    assert delivery['setup_link']
    o2 = Client(env)
    ok(o2.post('/api/password/reset', {'token': delivery['setup_link'].rsplit('/', 1)[1], 'new_password': 'Second-Pass-123'}))
    ok(o2.login('o2@example.com', 'Second-Pass-123'))
    # A newly created customer starts with its own tenant-scoped business name.
    assert ok(o2.get('/api/settings'))['settings']['business_name'] == 'صالة ثانية'
    from ivar.core import MODULES
    assert pa.put(f'/api/platform/tenants/{t["id"]}/features', {'features': {'products': False}}).status_code == 400
    feature_profile = {key: True for key in MODULES}
    feature_profile['products'] = False
    feature_profile['sessions'] = False
    feature_profile['bookings'] = False
    feature_profile['tournaments'] = False
    feature_profile['suppliers'] = False
    feature_profile['employees'] = False
    feature_profile['imports'] = False
    feature_profile['settings'] = False
    feature_profile['checkout'] = False
    feature_profile['expenses'] = False
    feature_profile['payroll'] = False
    feature_profile['shifts'] = False
    feature_profile['assets'] = False
    feature_profile['inventory'] = False
    feature_profile['attendance'] = False
    feature_profile['license'] = False
    ok(pa.put(f'/api/platform/tenants/{t["id"]}/features', {'features': feature_profile}))
    assert o2.get('/api/platform/tenants').status_code == 403  # role name alone never grants platform access
    assert o2.get('/api/products').status_code == 403
    dev_id = ok(o2.post('/api/devices', {'name': 'PC-Second', 'kind': 'pc'}))['id']
    preview = ok(pa.post(f'/api/platform/tenants/{t["id"]}/preview'))
    preview_headers = {'X-IVAR-Preview': preview['preview_url'].rsplit('/', 1)[1]}
    preview_me = ok(pa.get('/api/me', headers=preview_headers))['user']
    assert preview_me['is_preview'] is True and preview_me['is_platform_operator'] is False
    assert preview_me['tenant_id'] == t['id'] and 'products' not in preview_me['perms']
    assert len(ok(pa.get('/api/devices', headers=preview_headers))['devices']) == 1
    assert pa.get('/api/platform/tenants', headers=preview_headers).status_code == 403
    assert o2.get('/api/me', headers=preview_headers).status_code == 403
    assert pa.get('/api/account/sessions', headers=preview_headers).status_code == 403
    assert pa.post('/api/products', {'name': 'Preview Write Attempt'}, headers=preview_headers).status_code == 403
    assert pa.post('/api/platform/preview/exit', headers=preview_headers).status_code == 200
    assert pa.get('/api/me', headers=preview_headers).status_code == 403
    assert o2.get(f'/api/devices/{dev_id}/table').status_code == 403
    dashboard = ok(o2.get('/api/dashboard'))
    assert 'active_sessions' not in dashboard
    assert o2.get('/api/bookings').status_code == 403
    assert o2.get('/api/tournaments').status_code == 403
    assert o2.get('/api/suppliers').status_code == 403
    assert o2.get('/api/reports/products').status_code == 403
    assert o2.get('/api/reports/games').status_code == 403
    assert o2.get('/api/reports/staff').status_code == 403
    assert o2.get('/api/settings').status_code == 403
    assert o2.get('/api/register').status_code == 403
    assert o2.get('/api/expenses').status_code == 403
    assert o2.get('/api/payroll').status_code == 403
    assert o2.get('/api/shifts').status_code == 403
    assert o2.get('/api/inventory/items').status_code == 403
    assert o2.get('/api/assets').status_code == 403
    assert o2.get('/api/me/attendance').status_code == 403
    assert o2.get('/api/license/status').status_code == 403
    report_summary = ok(o2.get('/api/reports/summary'))
    assert report_summary['registers'] == [] and report_summary['by_method'] == {}
    assert report_summary['operating_expenses'] == 0 and report_summary['payroll_paid'] == 0
    assert o2.post('/api/games', {'name': 'Hidden Feature Game', 'platform': 'pc'}).status_code == 403
    assert o2.post('/api/import/customers', {'csv': ''}).status_code == 403
    assert o2.get('/api/public/menu?lounge=second').status_code == 403
    assert o2.get('/api/public/booking-info?lounge=second').status_code == 403
    assert o2.post('/api/public/booking', {'lounge': 'second'}).status_code == 403
    assert o2.get('/api/public/tournaments?lounge=second').status_code == 403
    assert o2.get('/api/public/tournaments/1?lounge=second').status_code == 403
    assert o2.post('/api/public/tournaments/1/register', {'lounge': 'second'}).status_code == 403
    assert o2.post('/api/public/order', {'lounge': 'second', 'items': []}).status_code == 403
    # Customer feature changes never restrict the developer's own original tenant.
    assert S['owner'].get('/api/products').status_code == 200
    owner_me = ok(S['owner'].get('/api/me'))['user']
    assert owner_me['is_platform_operator'] is True
    owner_tid = owner_me['tenant_id']
    assert S['owner'].post(f'/api/platform/tenants/{owner_tid}/preview').status_code == 403
    assert S['owner'].patch(f'/api/platform/tenants/{owner_tid}', {'plan': 'pro'}).status_code == 403
    assert S['owner'].put(f'/api/platform/tenants/{owner_tid}/features', {'features': feature_profile}).status_code == 403
    assert S['owner'].post(f'/api/platform/tenants/{owner_tid}/suspend').status_code == 403
    assert S['owner'].get('/api/platform/tenants').status_code == 200
    # The operator's full access survives any change to the account's role label.
    conn = sqlite3.connect(env.config['DB_PATH'])
    conn.execute("UPDATE users SET role='developer_super_admin' WHERE email='new@example.com'")
    conn.commit()
    conn.close()
    from ivar.core import MODULES
    operator_me = ok(S['owner'].get('/api/me'))['user']
    assert set(operator_me['perms']) == set(MODULES)
    assert S['owner'].get('/api/users').status_code == 200
    assert S['owner'].get('/api/platform/tenants').status_code == 200
    conn = sqlite3.connect(env.config['DB_PATH'])
    conn.execute("UPDATE users SET role='owner' WHERE email='new@example.com'")
    conn.commit()
    conn.close()
    assert o2.get(f'/api/orders/{S["paid_order"]}').status_code == 404
    assert o2.get(f'/api/customers/{S["cust"]}').status_code == 404
    assert o2.post(f'/api/orders/{S["paid_order"]}/items', {'product_id': S['mojito']}).status_code == 404
    assert o2.post('/api/sessions', {'device_id': S['d1']}).status_code == 403
    assert o2.patch(f'/api/products/{S["mojito"]}', {'name': 'hacked'}).status_code == 403
    assert o2.get(f'/api/documents/1').status_code == 403
    assert o2.get(f'/api/employees/{S["eid"]}').status_code == 403
    assert o2.get('/api/users').get_json()['users'][0]['email'] == 'o2@example.com' and len(o2.get('/api/users').get_json()['users']) == 1
    assert o2.get('/api/reports/summary').get_json()['gross_sales'] == 0
    assert o2.get('/api/public/menu?lounge=second').status_code == 403
    tid = [x for x in ok(pa.get('/api/platform/tenants'))['tenants'] if x['slug'] == 'second'][0]['id']
    # Per-customer licensing is isolated and only the platform operator can manage it.
    info = ok(pa.get(f'/api/platform/tenants/{tid}/license'))
    assert info['license']['status'] == 'unissued'
    assert pa.post(f'/api/platform/tenants/{tid}/license/suspend').status_code == 409
    assert pa.post(f'/api/platform/tenants/{tid}/license/restore').status_code == 409
    license_rows = ok(pa.get('/api/platform/licenses'))['licenses']
    platform_tenant_id = ok(pa.get('/api/me'))['user']['tenant_id']
    if platform_tenant_id is not None:
        assert all(row['id'] != platform_tenant_id for row in license_rows)
        assert pa.post(f'/api/platform/tenants/{platform_tenant_id}/license/issue', {}).status_code == 403
    assert any(row['id'] == tid and row['license_status'] == 'unissued' for row in license_rows)
    assert o2.get('/api/platform/licenses').status_code == 403
    issued = ok(pa.post(f'/api/platform/tenants/{tid}/license/issue', {}))
    assert issued['generation'] == 1 and issued['activation_code'].startswith('IVG-')
    assert pa.get(f'/api/platform/tenants/{tid}/license').get_json()['license']['status'] == 'pending'
    # Simulate a completed activation to verify that a device replacement requires explicit confirmation.
    conn = sqlite3.connect(env.config['DB_PATH'])
    conn.execute("UPDATE tenant_licenses SET status='active',active_device_id='device-A' WHERE tenant_id=?", (tid,))
    conn.commit()
    conn.close()
    assert pa.post(f'/api/platform/tenants/{tid}/license/issue', {}).status_code == 409
    replacement = ok(pa.post(f'/api/platform/tenants/{tid}/license/issue', {'replace_device': True}))
    assert replacement['generation'] == 2 and replacement['activation_code'] != issued['activation_code']
    # Customer activation requires a valid Ed25519 proof from its device companion.
    import base64
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    b64 = lambda value: base64.urlsafe_b64encode(value).decode().rstrip('=')
    challenge = ok(o2.post('/api/license/customer/challenge', {
        'activation_code': replacement['activation_code'], 'public_key': b64(public)}))
    message = base64.urlsafe_b64decode(challenge['signing_message'] + '=' * (-len(challenge['signing_message']) % 4))
    signature = b64(key.sign(message))
    activated = ok(o2.post('/api/license/customer/activate', {
        'challenge_id': challenge['challenge_id'], 'signature': signature, 'device_label': 'Test desktop'}))
    assert activated['status'] == 'active'
    # Activation challenges are single-use and raw activation codes are never persisted.
    assert o2.post('/api/license/customer/activate', {
        'challenge_id': challenge['challenge_id'], 'signature': signature}).status_code == 409
    conn = sqlite3.connect(env.config['DB_PATH'])
    stored_code = conn.execute('SELECT code_hash FROM tenant_license_codes WHERE tenant_id=? AND generation=2',
                               (tid,)).fetchone()[0]
    assert stored_code == hashlib.sha256(replacement['activation_code'].encode()).hexdigest()
    conn.close()
    assert o2.get('/api/license/customer/status').get_json()['active'] is True
    # Bootstrap can report license state; business data requires device proof.
    env.config['TESTING'] = False
    try:
        bootstrap_status = ok(o2.get('/api/status'))
        assert bootstrap_status['tenant_license']['status'] == 'active'
        assert o2.get('/api/reports/summary').status_code == 403
        timestamp = str(int(__import__('time').time() * 1000))
        nonce = '0123456789abcdef0123456789abcdef'
        message = ('IVAR-API-REQUEST-v1\\nGET\\n/api/reports/summary\\n\\n' + timestamp + '\\n' + nonce + '\\n' + hashlib.sha256(bytes()).hexdigest()).encode()
        headers = {
            'X-IVAR-Device-Public-Key': b64(public),
            'X-IVAR-Device-Signature': b64(key.sign(message)),
            'X-IVAR-Device-Timestamp': timestamp,
            'X-IVAR-Device-Nonce': nonce,
        }
        signed_response = o2.get('/api/reports/summary', headers=headers)
        assert signed_response.status_code == 200, signed_response.get_data(as_text=True)
        assert o2.get('/api/reports/summary', headers=headers).status_code == 403  # replay rejected
        # A second browser session on the same computer uses the same OS-held key.
        browser_two = Client(env)
        ok(browser_two.login('o2@example.com', 'Second-Pass-123'))
        browser_timestamp = str(int(__import__('time').time() * 1000))
        browser_nonce = '11112222333344445555666677778888'
        browser_message = ('IVAR-API-REQUEST-v1\\nGET\\n/api/reports/summary\\n\\n' + browser_timestamp + '\\n' + browser_nonce + '\\n' + hashlib.sha256(bytes()).hexdigest()).encode()
        browser_headers = {
            'X-IVAR-Device-Public-Key': b64(public),
            'X-IVAR-Device-Signature': b64(key.sign(browser_message)),
            'X-IVAR-Device-Timestamp': browser_timestamp,
            'X-IVAR-Device-Nonce': browser_nonce,
        }
        assert browser_two.get('/api/reports/summary', headers=browser_headers).status_code == 200
        other_key = Ed25519PrivateKey.generate()
        other_public = other_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        timestamp2 = str(int(__import__('time').time() * 1000))
        nonce2 = 'fedcba9876543210fedcba9876543210'
        msg2 = ('IVAR-API-REQUEST-v1\\nGET\\n/api/reports/summary\\n\\n' + timestamp2 + '\\n' + nonce2 + '\\n' + hashlib.sha256(bytes()).hexdigest()).encode()
        other_headers = {
            'X-IVAR-Device-Public-Key': b64(other_public),
            'X-IVAR-Device-Signature': b64(other_key.sign(msg2)),
            'X-IVAR-Device-Timestamp': timestamp2,
            'X-IVAR-Device-Nonce': nonce2,
        }
        assert o2.get('/api/reports/summary', headers=other_headers).status_code == 403
    finally:
        env.config['TESTING'] = True
    assert pa.post(f'/api/platform/tenants/{tid}/license/issue', {}).status_code == 409
    new_device_code = ok(pa.post(f'/api/platform/tenants/{tid}/license/issue', {'replace_device': True}))
    assert new_device_code['generation'] == 3
    assert o2.get('/api/license/customer/status').get_json()['status'] == 'pending'
    assert o2.get(f'/api/platform/tenants/{tid}/license').status_code == 403
    # iPad companion uses a Secure Enclave P-256 (ES256) key rather than desktop Ed25519.
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    ipad_key = ec.generate_private_key(ec.SECP256R1())
    ipad_public = ipad_key.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    ipad_challenge = ok(o2.post('/api/license/customer/challenge', {
        'activation_code': new_device_code['activation_code'], 'public_key': b64(ipad_public), 'algorithm': 'ES256'}))
    ipad_message = base64.urlsafe_b64decode(ipad_challenge['signing_message'] + '=' * (-len(ipad_challenge['signing_message']) % 4))
    ipad_signature = b64(ipad_key.sign(ipad_message, ec.ECDSA(hashes.SHA256())))
    ipad_active = ok(o2.post('/api/license/customer/activate', {
        'challenge_id': ipad_challenge['challenge_id'], 'signature': ipad_signature, 'device_label': 'iPad Secure Enclave'}))
    assert ipad_active['status'] == 'active'
    # Replacing the license does not reset or migrate the customer's business database.
    conn = sqlite3.connect(env.config['DB_PATH'])
    saved_name = conn.execute("SELECT value FROM settings WHERE tenant_id=? AND key='business_name'", (tid,)).fetchone()[0]
    saved_devices = conn.execute("SELECT COUNT(*) FROM devices WHERE tenant_id=?", (tid,)).fetchone()[0]
    assert saved_name == 'صالة ثانية' and saved_devices == 1
    conn.close()
    # The old desktop key is rejected after the iPad replacement is activated.
    env.config['TESTING'] = False
    try:
        old_timestamp = str(int(__import__('time').time() * 1000))
        old_nonce = '99998888777766665555444433332222'
        old_message = ('IVAR-API-REQUEST-v1\\nGET\\n/api/reports/summary\\n\\n' + old_timestamp + '\\n' + old_nonce + '\\n' + hashlib.sha256(bytes()).hexdigest()).encode()
        old_headers = {
            'X-IVAR-Device-Public-Key': b64(public),
            'X-IVAR-Device-Signature': b64(key.sign(old_message)),
            'X-IVAR-Device-Timestamp': old_timestamp,
            'X-IVAR-Device-Nonce': old_nonce,
        }
        assert o2.get('/api/reports/summary', headers=old_headers).status_code == 403
    finally:
        env.config['TESTING'] = True
    # The iPad key must also sign ordinary authenticated API requests.
    env.config['TESTING'] = False
    try:
        ipad_timestamp = str(int(__import__('time').time() * 1000))
        ipad_nonce = 'abcdef0123456789abcdef0123456789'
        ipad_api_message = ('IVAR-API-REQUEST-v1\\nGET\\n/api/reports/summary\\n\\n' + ipad_timestamp + '\\n' + ipad_nonce + '\\n' + hashlib.sha256(bytes()).hexdigest()).encode()
        ipad_headers = {
            'X-IVAR-Device-Algorithm': 'ES256',
            'X-IVAR-Device-Public-Key': b64(ipad_public),
            'X-IVAR-Device-Signature': b64(ipad_key.sign(ipad_api_message, ec.ECDSA(hashes.SHA256()))),
            'X-IVAR-Device-Timestamp': ipad_timestamp,
            'X-IVAR-Device-Nonce': ipad_nonce,
        }
        assert o2.get('/api/reports/summary', headers=ipad_headers).status_code == 200
    finally:
        env.config['TESTING'] = True
    conn = sqlite3.connect(env.config['DB_PATH'])
    assert conn.execute('SELECT active_algorithm FROM tenant_licenses WHERE tenant_id=?', (tid,)).fetchone()[0] == 'ES256'
    conn.close()
    # suspension locks the tenant out immediately
    ok(pa.post(f'/api/platform/tenants/{tid}/suspend'))
    assert o2.get('/api/products').status_code == 401
    assert Client(env).login('o2@example.com', 'Second-Pass-123').status_code == 403


def test_backup_is_verified_and_restorable(env):
    o = S['owner']
    r = ok(o.post('/api/maintenance/backup'))
    assert r['verified'] and r['name'].startswith('ivar-')
    assert S['emp'].post('/api/maintenance/backup').status_code == 403
    import os
    p = os.path.join(env.config['BACKUP_DIR'], r['name'])
    c = sqlite3.connect(p)
    assert c.execute('SELECT COUNT(*) FROM orders').fetchone()[0] > 0
    assert c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    c.close()
    assert o.get('/api/maintenance/backup/../../etc/passwd').status_code == 404


def test_security_headers_and_sensitive_paths(env):
    c = Client(env)
    r = c.get('/api/status')
    assert r.headers['X-Frame-Options'] == 'DENY' and "default-src 'self'" in r.headers['Content-Security-Policy']
    assert r.headers['Cache-Control'] == 'no-store'
    assert c.get('/ivar/schema.sql').status_code == 404 and c.get('/instance/ivar.db').status_code == 404


# ---------------------------------------------------------------- links inside emails
def _no_base_env(monkeypatch):
    for k in ('IVAR_BASE_URL', 'CODESPACE_NAME', 'GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN'):
        monkeypatch.delenv(k, raising=False)


def test_public_base_url_never_trusts_a_header_name(env, monkeypatch):
    from ivar.core import public_base_url
    _no_base_env(monkeypatch)
    with env.test_request_context('/', base_url='http://evil.example.com'):
        assert public_base_url() is None                                    # a forged Host must not decide where the links point
    with env.test_request_context('/', base_url='http://localhost:8765'):
        assert public_base_url() == 'http://localhost:8765'
    with env.test_request_context('/', base_url='http://192.168.1.20:8000'):
        assert public_base_url() == 'http://192.168.1.20:8000'
    monkeypatch.setenv('CODESPACE_NAME', 'my-space')                        # a Codespace builds its own address, whatever Host says
    monkeypatch.setenv('GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN', 'app.github.dev')
    with env.test_request_context('/', base_url='http://evil.example.com:8000'):
        assert public_base_url() == 'https://my-space-8000.app.github.dev'
    monkeypatch.setenv('IVAR_BASE_URL', 'https://lounge.example.com/')      # an explicit setting always wins
    with env.test_request_context('/', base_url='http://evil.example.com'):
        assert public_base_url() == 'https://lounge.example.com'


def test_verification_email_has_a_working_button_and_link(env, smtp, monkeypatch):
    _no_base_env(monkeypatch)
    monkeypatch.setenv('IVAR_BASE_URL', 'https://lounge.example.com')
    c = S['owner']
    conn = sqlite3.connect(env.config['DB_PATH'])
    conn.execute("UPDATE users SET email_verified=0 WHERE id=?", (ok(c.get('/api/me'))['user']['id'],))
    conn.commit()
    conn.close()
    assert ok(c.get('/api/me'))['user']['email_verified'] is False
    ok(c.post('/api/account/email/resend'))
    to, subj, text = smtp[-1]
    tok = last_token('verify', to)
    link = f'https://lounge.example.com/go/verify/{tok}'
    assert link in text and '#' not in text                                  # a real path, not a #fragment
    assert f'href="{link}"' in HTML[-1] and 'تأكيد البريد' in HTML[-1]       # the HTML mail has a button and the plain link underneath
    anon = Client(env)                                                        # opened from the mail app: nobody is logged in
    r = anon.get(f'/go/verify/{tok}')
    assert r.status_code == 302 and r.headers['Location'] == f'/#/verify/{tok}'
    assert r.headers['Referrer-Policy'] == 'no-referrer' and r.headers['Cache-Control'] == 'no-store'
    assert ok(c.get('/api/me'))['user']['email_verified'] is False            # merely opening the link (mail scanners do) confirms nothing
    ok(anon.post('/api/account/email/verify', {'token': tok}))
    assert ok(c.get('/api/me'))['user']['email_verified'] is True
    assert anon.post('/api/account/email/verify', {'token': tok}).status_code == 400   # one use only
    assert c.post('/api/account/email/resend').status_code == 400                       # already confirmed


def test_email_links_refuse_garbage_and_missing_address(env, smtp, monkeypatch):
    _no_base_env(monkeypatch)
    anon = Client(env)
    assert anon.get('/go/verify/short').status_code == 404
    assert anon.get('/go/admin/' + 'a' * 40).status_code == 404
    assert anon.get('/go/verify/' + 'a' * 40 + '%3Cscript%3E').status_code == 404
    n = len(smtp)
    conn = sqlite3.connect(env.config['DB_PATH'])
    conn.execute("UPDATE users SET email_verified=0 WHERE email='new@example.com'")
    conn.commit()
    conn.close()
    c = Client(env)
    evil = {'Host': 'evil.example.com'}
    lr = ok(c.req('post', '/api/login', json={'identifier': 'new@example.com', 'password': 'Reset-Pass-4567'}, headers=dict(evil)))
    c.csrf = lr['csrf']
    r = c.req('post', '/api/account/email/resend', json={}, headers=dict(evil))     # no configured address and an untrusted Host
    assert r.status_code == 503 and len(smtp) == n                                  # refuses instead of mailing a link to a stranger's site
    ok(c.post('/api/password/forgot', {'email': 'new@example.com'}, headers={'Host': 'evil.example.com'}))
    assert len(smtp) == n                                                            # same answer to the caller, but no mail with a poisoned link


def test_smtp_security_none_skips_starttls_for_a_local_relay(env, smtp, monkeypatch):
    _no_base_env(monkeypatch)
    monkeypatch.setenv('IVAR_BASE_URL', 'https://lounge.example.com')
    monkeypatch.setenv('SMTP_SECURITY', 'none')

    def boom(self):
        raise AssertionError('STARTTLS must not be used when SMTP_SECURITY=none')
    monkeypatch.setattr(FakeSMTP, 'starttls', boom)
    n = len(smtp)
    ok(Client(env).post('/api/password/forgot', {'email': 'new@example.com'}))
    assert len(smtp) == n + 1 and '/go/reset/' in smtp[-1][2]


def test_new_customer_tenant_requires_device_activation_before_business_use(env, monkeypatch):
    """Newly sold tenants can sign in and reach activation, but business APIs stay locked until bound."""
    conn = sqlite3.connect(env.config['DB_PATH'])
    import secrets
    from datetime import timedelta
    from ivar.core import hash_pw, now, now_dt, iso
    conn.execute("INSERT INTO users(tenant_id,role,email,email_verified,full_name,name_norm,password_hash,created_at) "
                 "VALUES(NULL,'platform_super_admin','plat2@example.com',1,'Platform Admin Two','platform admin two',?,?)",
                 (hash_pw('Plat2-Pass-12345'), now()))
    conn.execute("INSERT INTO platform_operators(user_id,created_at) "
                 "SELECT id,? FROM users WHERE email='plat2@example.com'", (now(),))
    operator_id = conn.execute("SELECT id FROM users WHERE email='plat2@example.com'").fetchone()[0]
    session_token, csrf_token = secrets.token_urlsafe(32), secrets.token_urlsafe(16)
    conn.execute('INSERT INTO sessions(token_hash,user_id,csrf,created_at,last_seen,expires_at,ip,user_agent) '
                 'VALUES(?,?,?,?,?,?,?,?)',
                 (hashlib.sha256(session_token.encode()).hexdigest(), operator_id, csrf_token,
                  now(), now(), iso(now_dt() + timedelta(days=14)), '127.0.0.1', 'pytest'))
    conn.commit()
    conn.close()
    pa = Client(env)
    pa.c.set_cookie('ivar_session', session_token)
    pa.csrf = csrf_token
    tenant = ok(pa.post('/api/platform/tenants', {
        'name': 'صالة بانتظار الترخيص', 'slug': 'pending-license',
        'owner_email': 'pending-owner@example.com', 'owner_name': 'Pending Owner'}))
    delivery = ok(pa.post(f"/api/platform/tenants/{tenant['id']}/delivery"))
    owner = Client(env)
    token = delivery['setup_link'].rsplit('/', 1)[1]
    ok(owner.post('/api/password/reset', {'token': token, 'new_password': 'Pending-Pass-123'}))
    conn = sqlite3.connect(env.config['DB_PATH'])
    owner_id = conn.execute("SELECT id FROM users WHERE email='pending-owner@example.com'").fetchone()[0]
    owner_session, owner_csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(16)
    conn.execute('INSERT INTO sessions(token_hash,user_id,csrf,created_at,last_seen,expires_at,ip,user_agent) '
                 'VALUES(?,?,?,?,?,?,?,?)',
                 (hashlib.sha256(owner_session.encode()).hexdigest(), owner_id, owner_csrf,
                  now(), now(), iso(now_dt() + timedelta(days=14)), '127.0.0.1', 'pytest'))
    conn.commit()
    conn.close()
    owner.c.set_cookie('ivar_session', owner_session)
    owner.csrf = owner_csrf

    status = ok(owner.get('/api/status'))
    assert status['tenant_license']['status'] == 'pending'
    license_status = ok(owner.get('/api/license/customer/status'))
    assert license_status['status'] == 'pending' and license_status['generation'] == 0
    assert pa.post(f"/api/platform/tenants/{tenant['id']}/license/suspend").status_code == 409
    assert pa.post(f"/api/platform/tenants/{tenant['id']}/license/restore").status_code == 409
    # The normal test app disables the request guard; enable production behavior for this check.
    monkeypatch.setitem(env.config, 'TESTING', False)
    assert owner.get('/api/dashboard').status_code == 402
    assert owner.get('/api/products').status_code == 402

    issued = ok(pa.post(f"/api/platform/tenants/{tenant['id']}/license/issue", {}))
    assert issued['generation'] == 1 and issued['activation_code'].startswith('IVG-')
    license_status = ok(owner.get('/api/license/customer/status'))
    assert license_status['status'] == 'pending' and license_status['generation'] == 1
    assert owner.get('/api/dashboard').status_code == 402  # code alone is not activation
