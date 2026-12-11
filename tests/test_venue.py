"""Venue features (bookings, kitchen, tournaments, CRM, loyalty redemption, cash boxes, reports, CSV import).
Ordered tests sharing one database; they log in on their own so the file also runs alone."""
import base64
import io
import os
import sqlite3
import tempfile
from datetime import timedelta

import pytest

from conftest import DEV_PW, OWNER_PW, SETUP_TOKEN, Client, clear_open_orders

V = {}


def ok(r, code=200):
    assert r.status_code == code, (r.status_code, r.get_data(as_text=True)[:300])
    return r.get_json()


def tomorrow(hh='18:00'):
    from ivar.core import local_now
    return (local_now() + timedelta(days=1)).strftime('%Y-%m-%d'), hh


def db(env):
    c = sqlite3.connect(env.config['DB_PATH'])
    c.row_factory = sqlite3.Row
    return c


# ---------------------------------------------------------------- boot
def test_boot_clients(env):
    """Reuse the sessions of test_api when it ran first (its passwords were changed on purpose); otherwise set everything up."""
    try:
        from test_api import S as api
    except Exception:  # pragma: no cover
        api = {}
    if api.get('owner') and api.get('emp'):
        V['o'], V['e'], V['ename'], V['opw'] = api['owner'], api['emp'], 'Ahmed Ali Kareem', api.get('owner_pw') or OWNER_PW
    else:
        pub = Client(env)
        if ok(pub.get('/api/status'))['needs_setup']:
            ok(pub.post('/api/setup', {'owner_email': 'owner@example.com', 'owner_name': 'Ali Hassan Jasim', 'owner_password': OWNER_PW,
                                       'developer_email': 'dev@example.com', 'developer_name': 'Dev Admin', 'setup_token': SETUP_TOKEN}))
        o = Client(env)
        ok(o.login('owner@example.com', OWNER_PW))
        ok(o.post('/api/users', {'role': 'cashier', 'full_name': 'Venue Test Staff', 'password': 'Venue-Temp-1234'}))
        e = Client(env)
        assert ok(e.login('venue test staff', 'Venue-Temp-1234'))['user']['must_change_password'] is True
        ok(e.post('/api/account/password', {'current_password': 'Venue-Temp-1234', 'new_password': 'Venue-Final-5678x'}))
        e2 = Client(env)
        ok(e2.login('Venue Test Staff', 'Venue-Final-5678x'))
        V['o'], V['e'], V['ename'], V['opw'] = o, e2, 'Venue Test Staff', OWNER_PW
    o = V['o']
    ok(o.put('/api/register/cancel-pin', {'pin': '2468'}))
    uid = ok(V['e'].get('/api/me'))['user']['id']
    c = db(env)                                   # extra pages the owner granted this one staff member (an employee has none by default)
    for mod, acts in (('dashboard', 'view'), ('kitchen', 'view,edit'), ('bookings', 'view,create,edit'), ('tournaments', 'view'), ('customers', 'view,create')):
        c.execute('INSERT OR REPLACE INTO user_permissions(user_id,module,actions) VALUES(?,?,?)', (uid, mod, acts))
    c.commit(); c.close()
    V['pub'] = Client(env)
    cat = ok(o.post('/api/categories', {'name': 'مشروبات فينيو', 'department': 'mini_bar'}))['id']
    V['shake'] = ok(o.post('/api/products', {'name': 'شيك فينيو', 'price': 4000, 'cost': 1000, 'category_id': cat}))['id']
    V['gum'] = ok(o.post('/api/products', {'name': 'علكة فينيو', 'price': 500, 'cost': 100, 'category_id': cat}))['id']


def test_new_endpoints_require_login_and_permission(env):
    anon = Client(env)
    for url in ('/api/kitchen', '/api/bookings', '/api/tournaments', '/api/crm/summary', '/api/cashboxes', '/api/reports/devices'):
        assert anon.get(url).status_code == 401, url
    e = V['e']
    for url in ('/api/crm/summary', '/api/cashboxes', '/api/reports/devices', '/api/reports/staff', '/api/reports/departments'):
        assert e.get(url).status_code == 403, url
    assert e.post('/api/import/customers', {'csv': 'name\nx'}).status_code == 403
    assert e.post('/api/tournaments', {'name': 'x'}).status_code == 403          # employees may only view tournaments
    for url in ('/api/kitchen', '/api/bookings', '/api/tournaments'):
        assert e.get(url).status_code == 403, url  # staff accounts never inherit admin modules, even from legacy permission rows
    assert e.post('/api/bookings', {'device_id': 1}).status_code == 403


# ---------------------------------------------------------------- migration of an existing database
def test_migration_upgrades_a_database_that_only_has_the_first_schema(env):
    from ivar.core import HERE, migrate
    d = tempfile.mkdtemp()
    p = os.path.join(d, 'old.db')
    c = sqlite3.connect(p)
    c.execute('CREATE TABLE schema_migrations(version TEXT PRIMARY KEY, applied_at TEXT)')
    c.executescript(open(os.path.join(HERE, 'schema.sql'), encoding='utf-8').read())
    c.execute("INSERT INTO schema_migrations VALUES('001_schema','x')")
    c.execute("INSERT INTO tenants(name,slug,status,plan,created_at) VALUES('old','main','active','start','x')")
    c.execute("INSERT INTO devices(tenant_id,name,kind,hourly_rate) VALUES(1,'OLD-PS',?,5000)", ('ps5',))
    c.execute("INSERT INTO customers(tenant_id,name,created_at) VALUES(1,'قديم','x')")
    c.execute("INSERT INTO orders(tenant_id,number,status,source,created_at) VALUES(1,'S-OLD','open','session','x')")
    c.execute("INSERT INTO game_sessions(tenant_id,device_id,order_id,started_at,rate,status) VALUES(1,1,1,'x',5000,'ended')")
    c.execute("INSERT INTO users(tenant_id,role,full_name,name_norm,password_hash,created_at) VALUES(1,'manager','Old Mgr','old mgr','x','x')")
    c.commit()
    c.close()
    migrate(p)
    migrate(p)                                                     # idempotent
    c = sqlite3.connect(p)
    assert c.execute("SELECT name,kind,hourly_rate FROM devices").fetchall() == [('OLD-PS', 'ps5', 5000)]
    c.execute("INSERT INTO devices(tenant_id,name,kind) VALUES(1,'Table',?)", ('billiard',))     # new kind now allowed
    assert c.execute("SELECT birthday,marketing_opt_out FROM customers").fetchall() == [(None, 0)]
    applied = {r[0] for r in c.execute('SELECT version FROM schema_migrations')}
    assert {'001_schema', '002_venue_features', '003_tables', '004_catalog', '005_till',
            '006_staff_roles', '007_license', '008_game_prices_employee_delete',
            '009_print_job_detail', '010_catalog_sections_items', '011_customer_management',
            '012_platform_operator_first_setup', '013_platform_readonly_preview', '020_register_close_controls'} <= applied
    assert c.execute("SELECT device_id FROM orders WHERE number='S-OLD'").fetchall() == [(1,)]   # old session invoices are tied to their table
    assert c.execute("SELECT module,actions FROM user_permissions WHERE user_id=1").fetchall() == [('checkout', 'view,create')]   # an existing manager keeps the right to take payment
    assert c.execute('PRAGMA foreign_key_check').fetchall() == []
    c.close()


# ---------------------------------------------------------------- devices: kinds + plan limit
def test_device_kinds_and_plan_device_limit(env):
    o = V['o']
    V['bil'] = ok(o.post('/api/devices', {'name': 'بلياردو 1', 'kind': 'billiard', 'hourly_rate': 6000}))['id']
    V['pc'] = ok(o.post('/api/devices', {'name': 'VPC-1', 'kind': 'pc', 'hourly_rate': 3000}))['id']
    assert o.post('/api/devices', {'name': 'X', 'kind': 'spaceship', 'hourly_rate': 1}).status_code == 400
    conn = db(env)
    n = conn.execute('SELECT COUNT(*) c FROM devices WHERE tenant_id=1 AND active=1').fetchone()['c']
    conn.execute('UPDATE tenants SET max_devices=? WHERE id=1', (n,))
    conn.commit()
    r = o.post('/api/devices', {'name': 'over', 'kind': 'pc', 'hourly_rate': 1})
    assert r.status_code == 403 and 'الباقة' in r.get_json()['error'] or r.status_code == 403
    conn.execute('UPDATE tenants SET max_devices=0 WHERE id=1')           # 0 = unlimited
    conn.commit()
    conn.close()
    ok(o.post('/api/devices', {'name': 'allowed-again', 'kind': 'other', 'hourly_rate': 1}))


# ---------------------------------------------------------------- bookings
def test_staff_bookings_conflicts_and_lifecycle(env):
    e, o = V['e'], V['o']
    assert e.post('/api/bookings', {'device_id': V['pc']}).status_code == 403
    date, tm = tomorrow('18:00')
    b1 = ok(o.post('/api/bookings', {'device_id': V['pc'], 'date': date, 'time': tm, 'minutes': 60, 'guest_name': 'محمد', 'guest_phone': '07701234567'}))['id']
    # overlapping slot on the same device is refused, other device is fine, adjacent slot is fine
    assert o.post('/api/bookings', {'device_id': V['pc'], 'date': date, 'time': '18:30', 'minutes': 60, 'guest_name': 'x'}).status_code == 400
    ok(o.post('/api/bookings', {'device_id': V['bil'], 'date': date, 'time': '18:30', 'minutes': 60, 'guest_name': 'y'}))
    b3 = ok(o.post('/api/bookings', {'device_id': V['pc'], 'date': date, 'time': '19:00', 'minutes': 60, 'guest_name': 'z'}))['id']
    assert o.post('/api/bookings', {'device_id': V['pc'], 'date': date, 'time': '21:00', 'minutes': 60}).status_code == 400          # no name/customer
    assert o.post('/api/bookings', {'device_id': V['pc'], 'date': '2020-01-01', 'time': '10:00', 'minutes': 60, 'guest_name': 'old'}).status_code == 400
    assert o.post('/api/bookings', {'device_id': V['pc'], 'date': date, 'time': '25:99', 'minutes': 60, 'guest_name': 'bad'}).status_code == 400
    assert o.post('/api/bookings', {'device_id': V['pc'], 'date': date, 'time': '22:00', 'minutes': 5000, 'guest_name': 'long'}).status_code == 400
    assert o.post('/api/bookings', {'device_id': 99999, 'date': date, 'time': '22:00', 'minutes': 60, 'guest_name': 'n'}).status_code == 404
    lst = ok(o.get(f'/api/bookings?from={date}&to={date}'))['bookings']
    assert [b['who'] for b in lst if b['device_id'] == V['pc']] == ['محمد', 'z'] and lst[0]['minutes'] == 60
    # move b3 onto b1's time -> conflict; to a free hour -> ok
    assert o.patch(f'/api/bookings/{b3}', {'time': '18:30'}).status_code == 400
    ok(o.patch(f'/api/bookings/{b3}', {'time': '20:00', 'minutes': 90}))
    # the lounge floor shows the next booking
    from ivar.core import local_now
    soon = local_now() + timedelta(minutes=30)
    sid = ok(o.post('/api/bookings', {'device_id': V['pc'], 'date': soon.strftime('%Y-%m-%d'), 'time': soon.strftime('%H:%M'), 'minutes': 30, 'guest_name': 'قريب'}))['id']
    dev = [d for d in ok(e.get('/api/devices'))['devices'] if d['id'] == V['pc']][0]
    assert dev['next_booking']['who'] == 'قريب' and dev['state'] == 'available'  # shown on the floor, but never blocks walk-in play
    ok(o.post(f'/api/bookings/{sid}/cancel'))
    dev = [d for d in ok(e.get('/api/devices'))['devices'] if d['id'] == V['pc']][0]
    assert dev['next_booking'] is None                                           # tomorrow's bookings are outside the 90-minute window
    # lifecycle rules
    ok(o.post(f'/api/bookings/{b1}/cancel'))
    assert o.post(f'/api/bookings/{b1}/cancel').status_code == 400
    assert o.post(f'/api/bookings/{b1}/confirm').status_code == 400
    assert o.patch(f'/api/bookings/{b1}', {'note': 'x'}).status_code == 400
    assert o.post(f'/api/bookings/{b1}/explode').status_code == 404
    ok(o.post('/api/bookings', {'device_id': V['pc'], 'date': date, 'time': '18:00', 'minutes': 60, 'guest_name': 'reuse'}))   # freed slot is reusable
    ok(o.post(f'/api/bookings/{b3}/noshow'))
    # broken device cannot be booked
    ok(o.patch(f"/api/devices/{V['bil']}", {'status': 'broken'}))
    assert o.post('/api/bookings', {'device_id': V['bil'], 'date': date, 'time': '23:00', 'minutes': 30, 'guest_name': 'q'}).status_code == 400
    ok(o.patch(f"/api/devices/{V['bil']}", {'status': 'available'}))


def test_public_booking_is_pending_validated_and_rate_limited(env):
    pub, e, o = V['pub'], V['e'], V['o']
    info = ok(pub.get('/api/public/booking-info?lounge=main'))
    assert info['devices'] and set(info['devices'][0]) == {'id', 'name', 'kind', 'hourly_rate'}
    assert pub.get('/api/public/booking-info?lounge=nope').status_code == 404
    date, _ = tomorrow()
    base = {'lounge': 'main', 'device_id': V['pc'], 'date': date, 'minutes': 60, 'name': 'زائر', 'phone': '0771 555 0101'}
    assert pub.post('/api/public/booking', {**base, 'time': '12:00', 'phone': '123'}).status_code == 400
    assert pub.post('/api/public/booking', {**base, 'time': '12:00', 'name': ''}).status_code == 400
    assert pub.post('/api/public/booking', {**base, 'time': '18:00'}).status_code == 400            # already taken by owner-created booking
    j = ok(pub.post('/api/public/booking', {**base, 'time': '12:00'}))
    row = [b for b in ok(o.get(f'/api/bookings?from={date}&to={date}'))['bookings'] if b['id'] == j['id']][0]
    assert row['status'] == 'pending' and row['source'] == 'online'
    assert e.get('/api/bookings').status_code == 403 and ok(o.get('/api/bookings'))['pending'] >= 1
    ok(pub.post('/api/public/booking', {**base, 'time': '14:00'}))
    assert pub.post('/api/public/booking', {**base, 'time': '16:00'}).status_code == 400            # max 2 pending per phone
    ok(o.post(f"/api/bookings/{j['id']}/confirm"))
    # public requests are not trusted blindly: nothing leaks from the staff list
    assert 'phone' not in str(ok(pub.get('/api/public/booking-info?lounge=main')))


# ---------------------------------------------------------------- kitchen
def test_kitchen_queue_and_prep_status(env):
    e, o = V['e'], V['o']
    assert e.get('/api/kitchen').status_code == 403
    oid = ok(o.post('/api/orders', {}))['id']
    ok(o.post(f'/api/orders/{oid}/items', {'product_id': V['shake'], 'qty': 2, 'note': 'بدون سكر'}))
    assert not [o for o in ok(o.get('/api/kitchen'))['orders'] if o['order_id'] == oid]            # not sent yet -> not on the screen
    ok(o.post(f'/api/orders/{oid}/send'))
    q = [o for o in ok(o.get('/api/kitchen'))['orders'] if o['order_id'] == oid][0]
    it = q['items'][0]
    assert it['name'] == 'شيك فينيو' and it['qty'] == 2 and it['prep_status'] == 'new' and it['note'] == 'بدون سكر'
    assert ok(o.get('/api/kitchen?dept=hookah'))['orders'] == [] or all(o['order_id'] != oid for o in ok(o.get('/api/kitchen?dept=hookah'))['orders'])
    assert o.get('/api/kitchen?dept=nonsense').status_code == 400
    assert o.post(f"/api/kitchen/items/{it['id']}/status", {'status': 'cooked'}).status_code == 400
    ok(o.post(f"/api/kitchen/items/{it['id']}/status", {'status': 'preparing'}))
    ok(o.post(f"/api/kitchen/items/{it['id']}/status", {'status': 'ready'}))
    assert [o for o in ok(o.get('/api/kitchen'))['orders'] if o['order_id'] == oid][0]['items'][0]['prep_status'] == 'ready'
    ok(o.post(f"/api/kitchen/items/{it['id']}/status", {'status': 'served'}))
    assert not [o for o in ok(o.get('/api/kitchen'))['orders'] if o['order_id'] == oid]            # served items leave the screen
    assert e.post('/api/kitchen/items/99999/status', {'status': 'ready'}).status_code == 403
    V['kitchen_order'] = oid


# ---------------------------------------------------------------- CRM
def test_crm_segments_whatsapp_numbers_and_opt_out(env):
    o, e = V['o'], V['e']
    from ivar.core import local_now
    mmdd = local_now().strftime('%m-%d')
    a = ok(o.post('/api/customers', {'name': 'سجاد عيد ميلاد', 'phone': '0770 123 4567', 'birthday': f'1999-{mmdd}'}))['id']
    b = ok(o.post('/api/customers', {'name': 'رافض الرسائل', 'phone': '07709998888', 'birthday': f'{mmdd}', 'marketing_opt_out': True}))['id']
    assert o.post('/api/customers', {'name': 'تاريخ سيئ', 'birthday': '13-45'}).status_code == 400
    V['bday'] = a
    s = ok(o.get('/api/crm/summary'))['segments']
    assert s['birthday_today'] == 1 and s['all'] >= 1                                            # opted-out customer is never counted
    seg = ok(o.get('/api/crm/segment?kind=birthday_today'))
    assert [c['id'] for c in seg['customers']] == [a] and seg['customers'][0]['wa'] == '9647701234567'
    assert 'سجاد' not in seg['templates']['birthday'] and '{name}' in seg['templates']['birthday']
    assert o.get('/api/crm/segment?kind=bogus').status_code == 400
    # marking contacted removes the customer from a "skip recently contacted" list and is audited
    ok(o.post('/api/crm/contacted', {'customer_id': a, 'kind': 'birthday'}))
    assert ok(o.get('/api/crm/segment?kind=birthday_today&skip_contacted_days=7'))['customers'] == []
    assert [c['id'] for c in ok(o.get('/api/crm/segment?kind=birthday_today'))['customers']] == [a]
    conn = db(env)
    assert conn.execute("SELECT COUNT(*) c FROM audit_log WHERE action='customer_contact' AND entity_id=?", (str(a),)).fetchone()['c'] == 1
    conn.close()
    assert o.post('/api/crm/contacted', {'customer_id': 99999}).status_code == 404
    from ivar.venue import wa_number
    assert wa_number('+964 770 123 4567') == wa_number('00964-7701234567') == wa_number('7701234567') == '9647701234567'
    assert wa_number('12') is None and wa_number('') is None and wa_number(None) is None
    d = ok(o.get(f'/api/customers/{a}'))['customer']
    assert d['birthday'].endswith(mmdd) and d['marketing_opt_out'] == 0


# ---------------------------------------------------------------- loyalty redemption
def test_redeem_points_discount_ledger_and_full_cover(env):
    o, e = V['o'], V['e']
    conn = db(env)
    cid = ok(o.post('/api/customers', {'name': 'زبون نقاط', 'phone': '07705550000'}))['id']
    conn.execute('UPDATE customers SET points=100 WHERE id=?', (cid,))
    conn.commit()
    ok(o.put('/api/settings', {'loyalty_point_value': 50}))
    try:
        ok(e.post('/api/register/open', {'opening_amount': 0}))
    except AssertionError:
        pass                                                                                     # already open from another test file
    oid = ok(e.post('/api/orders', {'customer_id': cid}))['id']
    ok(e.post(f'/api/orders/{oid}/items', {'product_id': V['shake'], 'qty': 1}))                 # 4000
    assert e.post(f'/api/orders/{oid}/redeem', {'points': 101}).status_code == 400              # more than balance
    assert e.post(f'/api/orders/{oid}/redeem', {'points': 81}).status_code == 400               # more than the bill (80 pts = 4000)
    ok(e.post(f'/api/orders/{oid}/redeem', {'points': 20}))                                       # 20 * 50 = 1000
    order = ok(e.get(f'/api/orders/{oid}'))['order']
    assert order['points_discount'] == 1000 and order['total'] == 3000
    assert e.post(f'/api/orders/{oid}/pay', {'payments': [{'method': 'cash', 'amount': 3001}]}).status_code == 400
    r = ok(e.post(f'/api/orders/{oid}/pay', {'payments': [{'method': 'cash', 'amount': 3000}]}))
    assert r['completed'] is True
    cust = ok(o.get(f'/api/customers/{cid}'))['customer']
    # 100 - 20 redeemed + earned points on the amount actually paid
    ledger = cust['ledger']
    assert any(x['delta'] == -20 for x in ledger) and any(x['delta'] > 0 for x in ledger)
    assert cust['points'] == 100 - 20 + sum(x['delta'] for x in ledger if x['delta'] > 0)
    assert cust['point_value'] == 50
    # redeeming twice is impossible once completed
    assert e.post(f'/api/orders/{oid}/redeem', {'points': 1}).status_code == 400
    # order with no customer cannot redeem
    o2 = ok(e.post('/api/orders', {}))['id']
    ok(e.post(f'/api/orders/{o2}/items', {'product_id': V['shake'], 'qty': 1}))
    assert e.post(f'/api/orders/{o2}/redeem', {'points': 1}).status_code == 400
    # an order fully covered by points completes without any cash
    conn.execute('UPDATE customers SET points=50 WHERE id=?', (cid,))
    conn.commit()
    o3 = ok(e.post('/api/orders', {'customer_id': cid}))['id']
    ok(e.post(f'/api/orders/{o3}/items', {'product_id': V['gum'], 'qty': 1}))                    # 500 = 10 points
    ok(e.post(f'/api/orders/{o3}/redeem', {'points': 10}))
    assert ok(e.get(f'/api/orders/{o3}'))['order']['total'] == 0
    r = ok(e.post(f'/api/orders/{o3}/pay', {'payments': []}))
    assert r['completed'] is True
    assert ok(e.get(f'/api/orders/{o3}'))['order']['status'] == 'completed'
    assert ok(o.get(f'/api/customers/{cid}'))['customer']['points'] == 40
    conn.close()


# ---------------------------------------------------------------- cash boxes
def test_cashboxes_deposit_withdraw_transfer_statement(env):
    o = V['o']
    a = ok(o.post('/api/cashboxes', {'name': 'الخزنة الرئيسية', 'kind': 'cash', 'opening': 100000}))['id']
    b = ok(o.post('/api/cashboxes', {'name': 'زين كاش', 'kind': 'wallet'}))['id']
    assert o.post('/api/cashboxes', {'name': 'x', 'kind': 'crypto'}).status_code == 400
    ok(o.post(f'/api/cashboxes/{a}/move', {'kind': 'deposit', 'amount': 50000, 'note': 'إيداع المالك'}))
    assert o.post(f'/api/cashboxes/{a}/move', {'kind': 'withdraw', 'amount': 999999, 'note': 'كثير'}).status_code == 400    # no overdraft
    assert o.post(f'/api/cashboxes/{a}/move', {'kind': 'withdraw', 'amount': 10, 'note': ''}).status_code == 400           # reason required
    assert o.post(f'/api/cashboxes/{a}/move', {'kind': 'withdraw', 'amount': -5, 'note': 'x'}).status_code == 400
    ok(o.post(f'/api/cashboxes/{a}/move', {'kind': 'withdraw', 'amount': 20000, 'note': 'شراء مستلزمات'}))
    ok(o.post('/api/cashboxes/transfer', {'from_id': a, 'to_id': b, 'amount': 30000}))
    assert o.post('/api/cashboxes/transfer', {'from_id': a, 'to_id': a, 'amount': 1}).status_code == 400
    assert o.post('/api/cashboxes/transfer', {'from_id': b, 'to_id': a, 'amount': 30001}).status_code == 400
    boxes = {x['id']: x for x in ok(o.get('/api/cashboxes'))['cashboxes']}
    assert boxes[a]['balance'] == 100000 + 50000 - 20000 - 30000 and boxes[b]['balance'] == 30000
    assert ok(o.get('/api/cashboxes'))['total'] == 130000                                      # money moved, not created
    st = ok(o.get(f'/api/cashboxes/{a}/statement'))
    assert st['cashbox']['balance'] == 100000 and [m['balance'] for m in st['moves']] == [150000, 130000, 100000]
    assert o.get('/api/cashboxes/99999/statement').status_code == 404


# ---------------------------------------------------------------- tournaments
def _play_out(o, tid):
    for _ in range(40):
        v = ok(o.get(f'/api/tournaments/{tid}'))
        if v['tournament']['status'] == 'finished':
            return v
        ready = [m for r in v['rounds'] for m in r['matches'] if m['status'] == 'ready']
        assert ready, 'bracket stalled'
        m = ready[0]
        ok(o.post(f'/api/tournaments/{tid}/matches/{m["id"]}/result', {'score1': 3, 'score2': 1}))
    raise AssertionError('tournament never finished')


def test_tournament_bracket_with_byes_results_and_champion(env):
    o, e = V['o'], V['e']
    tid = ok(o.post('/api/tournaments', {'name': 'بطولة فيفا', 'game': 'FIFA', 'entry_fee': 5000, 'prize': 'مليون دينار', 'max_players': 8}))['id']
    assert o.post('/api/tournaments', {'name': ''}).status_code == 400
    assert ok(o.get(f'/api/tournaments/{tid}'))['tournament']['status'] == 'open'
    assert o.post(f'/api/tournaments/{tid}/start').status_code == 400                           # needs 2 players
    pids = [ok(o.post(f'/api/tournaments/{tid}/players', {'name': f'لاعب {i}', 'phone': f'0770000000{i}', 'paid': i % 2 == 0}))['id'] for i in range(5)]
    ok(o.post(f'/api/tournaments/{tid}/players', {'customer_id': V['bday']}))
    assert o.post(f'/api/tournaments/{tid}/players', {'customer_id': V['bday']}).status_code == 400        # same customer twice
    ok(o.delete(f'/api/tournaments/{tid}/players/{pids[0]}'))
    ok(o.patch(f'/api/tournaments/{tid}/players/{pids[1]}', {'paid': True}))
    for i in range(3):
        ok(o.post(f'/api/tournaments/{tid}/players', {'name': f'إضافي {i}'}))
    assert o.post(f'/api/tournaments/{tid}/players', {'name': 'تاسع'}).status_code == 400          # full (8)
    # 8 registered -> remove 3 so we have 5 and the bracket needs byes
    for p in ok(o.get(f'/api/tournaments/{tid}'))['players'][-3:]:
        ok(o.delete(f'/api/tournaments/{tid}/players/{p["id"]}'))
    assert ok(o.get(f'/api/tournaments/{tid}'))['tournament']['players_count'] == 5
    ok(o.post(f'/api/tournaments/{tid}/start'))
    v = ok(o.get(f'/api/tournaments/{tid}'))
    assert [r['name'] for r in v['rounds']] == ['ربع النهائي', 'نصف النهائي', 'النهائي'] and [len(r['matches']) for r in v['rounds']] == [4, 2, 1]
    assert sorted(m['status'] for m in v['rounds'][0]['matches']) == ['bye', 'bye', 'bye', 'ready']
    assert o.post(f'/api/tournaments/{tid}/start').status_code == 400                           # cannot restart
    assert o.post(f'/api/tournaments/{tid}/players', {'name': 'متأخر'}).status_code == 400
    assert o.delete(f'/api/tournaments/{tid}/players/{pids[2]}').status_code == 400
    m = [m for m in v['rounds'][0]['matches'] if m['status'] == 'ready'][0]
    assert o.post(f'/api/tournaments/{tid}/matches/{m["id"]}/result', {'score1': 2, 'score2': 2}).status_code == 400    # ties refused
    final = v['rounds'][2]['matches'][0]
    assert o.post(f'/api/tournaments/{tid}/matches/{final["id"]}/result', {'score1': 1, 'score2': 0}).status_code == 400  # not ready yet
    done = _play_out(o, tid)
    assert done['tournament']['champion_name'] and done['tournament']['status'] == 'finished'
    names = {p['id']: p['name'] for p in done['players']}
    assert names[done['rounds'][2]['matches'][0]['winner']] == done['tournament']['champion_name']
    assert o.patch(f'/api/tournaments/{tid}', {'name': 'تغيير'}).status_code == 400            # finished tournaments are read-only
    V['t1'] = tid


def test_tournament_cancel_and_public_pages(env):
    o, pub = V['o'], V['pub']
    tid = ok(o.post('/api/tournaments', {'name': 'بطولة عامة', 'game': 'PES', 'max_players': 2}))['id']
    hidden = ok(o.post('/api/tournaments', {'name': 'بطولة خاصة', 'is_public': False}))['id']
    lst = ok(pub.get('/api/public/tournaments?lounge=main'))['tournaments']
    assert any(t['id'] == tid for t in lst) and not any(t['id'] == hidden for t in lst)
    assert pub.get(f'/api/public/tournaments/{hidden}?lounge=main').status_code == 404
    assert pub.post(f'/api/public/tournaments/{hidden}/register', {'lounge': 'main', 'name': 'علي', 'phone': '07701112222'}).status_code == 404
    reg = {'lounge': 'main', 'name': 'علي العراقي', 'phone': '0770 111 2222'}
    ok(pub.post(f'/api/public/tournaments/{tid}/register', reg))
    assert pub.post(f'/api/public/tournaments/{tid}/register', reg).status_code == 400                # same phone
    assert pub.post(f'/api/public/tournaments/{tid}/register', {**reg, 'phone': 'abc'}).status_code == 400
    ok(pub.post(f'/api/public/tournaments/{tid}/register', {**reg, 'name': 'ثاني', 'phone': '07703334444'}))
    assert pub.post(f'/api/public/tournaments/{tid}/register', {**reg, 'name': 'ثالث', 'phone': '07705556666'}).status_code == 400   # full
    pv = ok(pub.get(f'/api/public/tournaments/{tid}?lounge=main'))
    assert len(pv['players']) == 2 and all(set(p) == {'id', 'name', 'seed'} for p in pv['players'])          # no phone numbers leak
    staff = ok(o.get(f'/api/tournaments/{tid}'))['players']
    assert {p['source'] for p in staff} == {'online'} and not any(p['paid'] for p in staff)                  # online sign-ups start unpaid
    ok(o.patch(f'/api/tournaments/{tid}', {'status': 'cancelled'}))
    assert pub.get(f'/api/public/tournaments/{tid}?lounge=main').status_code == 404
    assert pub.post(f'/api/public/tournaments/{tid}/register', {**reg, 'phone': '07709990000'}).status_code in (400, 404)
    assert o.patch(f'/api/tournaments/{tid}', {'status': 'cancelled'}).status_code == 400


# ---------------------------------------------------------------- reports
def test_extra_reports(env):
    o = V['o']
    from ivar.core import today_local
    q = f'?from={today_local()}&to={today_local()}'
    dv = ok(o.get('/api/reports/devices' + q))['devices']
    assert {d['id'] for d in dv} >= {V['pc'], V['bil']} and all(k in dv[0] for k in ('sessions', 'hours', 'revenue', 'avg_per_hour'))
    st = ok(o.get('/api/reports/staff' + q))['staff']
    assert any(s['full_name'] == V['ename'] and s['orders'] >= 2 for s in st)
    dp = ok(o.get('/api/reports/departments' + q))['departments']
    assert any(d['department'] == 'mini_bar' and d['label'] and d['profit'] == d['sales'] - d['cost'] for d in dp)


# ---------------------------------------------------------------- CSV import
def test_csv_import_customers_products_with_dry_run_duplicates_and_limits(env):
    o = V['o']
    csv_text = '﻿الاسم;رقم الهاتف;تاريخ الميلاد\nكريم المستورد;07701230000;1990-03-04\nنور المستوردة;07701230001;\n;07701230002;\nكريم المستورد;0770;\nتاريخ سيئ;0770;99-99\n'
    dry = ok(o.post('/api/import/customers', {'csv': csv_text, 'dry_run': True}))
    assert dry['created'] == 2 and dry['skipped'] == 1 and len(dry['errors']) == 2 and dry['dry_run'] is True
    assert ok(o.get('/api/customers?q=المستورد'))['customers'] == []                              # dry run wrote nothing
    real = ok(o.post('/api/import/customers', {'csv': csv_text}))
    assert real['created'] == 2
    again = ok(o.post('/api/import/customers', {'csv': csv_text}))
    assert again['created'] == 0 and again['skipped'] >= 2                                       # re-import never duplicates
    assert len(ok(o.get('/api/customers?q=المستورد'))['customers']) >= 1
    prods = 'name,price,cost,category,department\nكعكة مستوردة,3500,1200,حلويات مستوردة,الأركيلة\nعصير مستورد,2500,900,حلويات مستوردة,\n'
    ok(o.post('/api/import/products', {'csv': prods}))
    got = {p['name']: p for p in ok(o.get('/api/products'))['products']}
    assert got['كعكة مستوردة']['price'] == 3500 and got['كعكة مستوردة']['department'] == 'hookah' and got['عصير مستورد']['department'] == 'mini_bar'
    assert len([c for c in ok(o.get('/api/categories'))['categories'] if c['name'] == 'حلويات مستوردة']) == 1   # category created once
    ok(o.post('/api/import/items', {'csv': 'الاسم,الوحدة,الحد الأدنى\nسكر مستورد,كغم,5\n'}))
    assert o.post('/api/import/customers', {'csv': 'phone\n0770'}).status_code == 400            # no name column
    assert o.post('/api/import/customers', {'csv': ''}).status_code == 400
    assert o.post('/api/import/customers', {'csv': 'name\n' + 'x\n' * 1001}).status_code == 400
    assert o.post('/api/import/nothing', {'csv': 'name\nx'}).status_code == 404
    bad = ok(o.post('/api/import/products', {'csv': 'name,price\nسلعة سيئة,abc\n'}))
    assert bad['created'] == 0 and len(bad['errors']) == 1


# ---------------------------------------------------------------- platform plans
def test_platform_plans_set_device_limits_and_only_platform_admin_can_change_them(env):
    from ivar.core import hash_pw, now
    conn = db(env)
    if not conn.execute("SELECT 1 FROM users WHERE email='plat@example.com'").fetchone():
        conn.execute("INSERT INTO users(tenant_id,role,email,email_verified,full_name,name_norm,password_hash,created_at) "
                     "VALUES(NULL,'platform_super_admin','plat@example.com',1,'Platform Admin','platform admin',?,?)",
                     (hash_pw('Plat-Pass-12345'), now()))
    conn.execute("INSERT OR IGNORE INTO platform_operators(user_id,created_at) "
                 "SELECT id,? FROM users WHERE email='plat@example.com'", (now(),))
    conn.commit()
    conn.close()
    pa = Client(env)
    ok(pa.login('plat@example.com', 'Plat-Pass-12345'))
    mk = lambda slug, **kw: ok(pa.post('/api/platform/tenants', {'name': 'صالة ' + slug, 'slug': slug, 'owner_email': f'{slug}@example.com', 'owner_name': 'Owner Plan Test', **kw}))['id']
    t1, t2 = mk('planmini', plan='mini'), mk('plancustom', plan='custom', max_devices=7)
    assert pa.post('/api/platform/tenants', {'name': 'x', 'slug': 'planbad', 'owner_email': 'bad@example.com', 'owner_name': 'Owner Bad', 'plan': 'gold'}).status_code == 400
    rows = {t['id']: t for t in ok(pa.get('/api/platform/tenants'))['tenants']}
    assert rows[t1]['max_devices'] == 10 and rows[t2]['max_devices'] == 7 and rows[t1]['devices'] == 0
    ok(pa.patch(f'/api/platform/tenants/{t1}', {'plan': 'pro'}))
    assert {t['id']: t for t in ok(pa.get('/api/platform/tenants'))['tenants']}[t1]['max_devices'] == 60
    assert pa.patch(f'/api/platform/tenants/{t1}', {'max_devices': -3}).status_code == 400
    assert pa.patch(f'/api/platform/tenants/{t1}', {'plan': 'gold'}).status_code == 400
    assert pa.patch('/api/platform/tenants/99999', {'plan': 'pro'}).status_code == 404
    assert V['o'].patch(f'/api/platform/tenants/{t1}', {'plan': 'custom', 'max_devices': 0}).status_code == 200     # the primary system owner is also a platform operator


# ---------------------------------------------------------------- tables: bulk creation, price plans, one invoice per table
def _plan(o, kind, name, minutes, price):
    return ok(o.post('/api/price-plans', {'kind': kind, 'name': name, 'minutes': minutes, 'price': price}))['id']


def test_bulk_tables_55_with_plans_is_idempotent_validated_and_respects_the_plan_limit(env):
    o, e = V['o'], V['e']
    before = len(ok(o.get('/api/devices'))['devices'])
    groups = [
        {'kind': 'vip', 'prefix': 'غرفة VIP', 'count': 5, 'hourly_rate': 10000, 'plans': [{'name': 'ساعة', 'minutes': 60, 'price': 10000}, {'name': 'وقت مفتوح', 'price': 10000}]},
        {'kind': 'ps5', 'prefix': 'PS5', 'count': 25, 'hourly_rate': 5000, 'plans': [{'name': 'نص ساعة', 'minutes': 30, 'price': 3000}, {'name': 'ساعة', 'minutes': 60, 'price': 5000}, {'name': 'وقت مفتوح', 'price': 5000}]},
        {'kind': 'pc', 'prefix': 'PC', 'count': 25, 'hourly_rate': 2000, 'plans': [{'name': 'نص ساعة', 'minutes': 30, 'price': 1250}, {'name': 'ساعة', 'minutes': 60, 'price': 2000}, {'name': 'وقت مفتوح', 'price': 2000}]},
    ]
    assert e.post('/api/devices/bulk', {'groups': groups}).status_code == 403                  # employees cannot create tables
    r = ok(o.post('/api/devices/bulk', {'groups': groups}))
    assert r['created'] == 55 and r['skipped'] == [] and r['plans_created'] == 8
    devs = ok(o.get('/api/devices'))['devices']
    assert len(devs) == before + 55
    kinds = [d['kind'] for d in devs if d['name'].startswith(('غرفة VIP ', 'PS5 ', 'PC '))]
    assert kinds.count('vip') == 5 and kinds.count('ps5') == 25 and kinds.count('pc') == 25
    again = ok(o.post('/api/devices/bulk', {'groups': groups}))                                 # running it twice never duplicates
    assert again['created'] == 0 and len(again['skipped']) == 55 and again['plans_created'] == 0
    assert len(ok(o.get('/api/devices'))['devices']) == before + 55
    # validation
    bad = lambda g: o.post('/api/devices/bulk', {'groups': g}).status_code
    assert bad([]) == 400 and bad('x') == 400 and bad([{'kind': 'nope', 'prefix': 'a', 'count': 1}]) == 400
    assert bad([{'kind': 'pc', 'prefix': 'a', 'count': 0}]) == 400
    assert bad([{'kind': 'pc', 'prefix': 'a', 'count': 101}]) == 400 and bad([{'kind': 'pc', 'prefix': 'a', 'count': 1, 'hourly_rate': -5}]) == 400
    assert bad([{'kind': 'pc', 'prefix': 'a', 'count': 1, 'plans': [{'name': '', 'price': 1}]}]) == 400
    # a plan limit (set by the platform, here directly in the database) stops the whole batch, nothing half-created
    conn = db(env)
    conn.execute('UPDATE tenants SET max_devices=? WHERE id=1', (before + 55 + 2,))
    conn.commit()
    n = len(ok(o.get('/api/devices'))['devices'])
    assert o.post('/api/devices/bulk', {'groups': [{'kind': 'pc', 'prefix': 'LIMIT', 'count': 3}]}).status_code == 403
    assert len(ok(o.get('/api/devices'))['devices']) == n
    ok(o.post('/api/devices/bulk', {'groups': [{'kind': 'pc', 'prefix': 'LIMIT', 'count': 2}]}))
    conn.execute('UPDATE tenants SET max_devices=0 WHERE id=1')
    conn.commit()
    conn.close()
    V['ps5_1'] = [d['id'] for d in ok(o.get('/api/devices'))['devices'] if d['name'] == 'PS5 1'][0]
    V['ps5_2'] = [d['id'] for d in ok(o.get('/api/devices'))['devices'] if d['name'] == 'PS5 2'][0]


def _age(env, sid, minutes):
    from ivar.core import iso, now_dt
    conn = db(env)
    conn.execute('UPDATE game_sessions SET started_at=? WHERE id=?', (iso(now_dt() - timedelta(minutes=minutes)), sid))
    conn.commit()
    conn.close()


def test_price_plans_fixed_block_overtime_open_time_and_permissions(env):
    o, e = V['o'], V['e']
    plans = ok(e.get('/api/price-plans?kind=ps5'))['plans']                                      # staff can read plans to start sessions
    names = {p['name']: p for p in plans}
    assert set(names) == {'نص ساعة', 'ساعة', 'وقت مفتوح'} and names['وقت مفتوح']['minutes'] is None
    assert [p['minutes'] for p in plans] == [30, 60, None]                                        # fixed blocks first, open time last
    assert e.post('/api/price-plans', {'kind': 'ps5', 'name': 'x', 'minutes': 10, 'price': 1}).status_code == 403
    assert o.post('/api/price-plans', {'kind': 'ps5', 'name': 'نص ساعة', 'minutes': 30, 'price': 1}).status_code == 400   # duplicate name for the type
    assert o.post('/api/price-plans', {'kind': 'ps5', 'name': 'سالب', 'minutes': 30, 'price': -1}).status_code == 400
    assert o.post('/api/price-plans', {'kind': 'ps5', 'name': 'طويل', 'minutes': 5000, 'price': 1}).status_code == 400
    assert o.post('/api/price-plans', {'kind': 'xbox', 'name': 'x', 'price': 1}).status_code == 400
    # fixed 30-minute block at 3000: leaving after 10 minutes still pays the block
    s = ok(e.post('/api/sessions', {'device_id': V['ps5_1'], 'plan_id': names['نص ساعة']['id']}))
    sv = [d for d in ok(e.get('/api/devices'))['devices'] if d['id'] == V['ps5_1']][0]
    assert sv['session']['planned_minutes'] == 30 and sv['session']['plan_name'] == 'نص ساعة' and sv['session']['price_now'] == 3000
    assert sv['order']['amount'] == 3000                                                         # the floor card shows the running amount
    assert e.post(f"/api/sessions/{s['id']}/transfer", {'device_id': V['ps5_2']}).status_code == 400   # fixed blocks stay on their table
    _age(env, s['id'], 10)
    r = ok(e.post(f"/api/sessions/{s['id']}/stop"))
    assert r['price'] == 3000
    items = ok(e.get(f"/api/orders/{r['order_id']}"))['order']['items']
    assert items[-1]['name'].startswith('نص ساعة — جلسة لعب') and items[-1]['price'] == 3000
    # overtime: 40 minutes on a 30-minute block -> 3000 + 10 min at the block's own rate (6000/h) = 1000
    ok(o.post(f"/api/orders/{r['order_id']}/cancel", {'reason': 'اختبار', 'pin': '2468'}))
    s2 = ok(e.post('/api/sessions', {'device_id': V['ps5_1'], 'plan_id': names['نص ساعة']['id']}))
    _age(env, s2['id'], 40)
    r2 = ok(e.post(f"/api/sessions/{s2['id']}/stop"))
    assert r2['price'] == 4000
    # editing the price later never changes a session that was already sold
    ok(o.patch(f"/api/price-plans/{names['نص ساعة']['id']}", {'price': 3500}))
    assert ok(o.get(f"/api/orders/{r2['order_id']}"))['order']['items'][-1]['price'] == 4000   # (not via the "today" list: aged sessions can start before midnight)
    # open time ("وقت مفتوح تصاعدي"): billed by the clock at the plan's hourly price, 70 min * 5000/h = 5833 -> 6000 (250 step)
    ok(o.post(f"/api/orders/{r2['order_id']}/cancel", {'reason': 'اختبار', 'pin': '2468'}))
    s3 = ok(e.post('/api/sessions', {'device_id': V['ps5_2'], 'plan_id': names['وقت مفتوح']['id']}))
    assert [d for d in ok(e.get('/api/devices'))['devices'] if d['id'] == V['ps5_2']][0]['session']['planned_minutes'] is None
    _age(env, s3['id'], 70)
    r3 = ok(e.post(f"/api/sessions/{s3['id']}/stop"))
    assert r3['price'] == 6000
    ok(o.post(f"/api/orders/{r3['order_id']}/cancel", {'reason': 'اختبار', 'pin': '2468'}))                    # free the table for the next test
    # a plan of another type cannot be used, and plans can be edited/removed by those with configure permission
    assert e.post('/api/sessions', {'device_id': V['pc'], 'plan_id': names['ساعة']['id']}).status_code == 400
    assert e.patch(f"/api/price-plans/{names['ساعة']['id']}", {'price': 1}).status_code == 403
    ok(o.patch(f"/api/price-plans/{names['ساعة']['id']}", {'name': 'ساعة كاملة', 'price': 5500}))
    assert {p['name']: p['price'] for p in ok(o.get('/api/price-plans?kind=ps5'))['plans']}['ساعة كاملة'] == 5500
    ok(o.delete(f"/api/price-plans/{names['ساعة']['id']}"))
    assert 'ساعة كاملة' not in [p['name'] for p in ok(o.get('/api/price-plans?kind=ps5'))['plans']]
    assert o.delete('/api/price-plans/99999').status_code == 404


def test_table_invoice_one_open_order_per_table_from_first_drink_to_payment(env):
    o, e = V['o'], V['e']
    t = V['ps5_2']
    try:
        ok(e.post('/api/register/open', {'opening_amount': 0}))
    except AssertionError:
        pass
    # nobody sits at the table yet: it is empty and has no invoice
    row = lambda: [d for d in ok(e.get('/api/devices'))['devices'] if d['id'] == t][0]
    assert row()['state'] == 'available' and row()['order'] is None
    a = ok(e.post(f'/api/devices/{t}/order', {}))
    assert a['created'] is True and ok(e.post(f'/api/devices/{t}/order', {})) == {'id': a['id'], 'created': False}
    ok(e.post(f"/api/orders/{a['id']}/items", {'product_id': V['shake'], 'qty': 2}))             # 8000
    assert row()['state'] == 'available'                                                          # drinks only: the table has no game yet
    assert row()['order']['amount'] == 8000 and row()['order']['items_count'] == 1 and row()['order']['cashier']
    ok(e.post(f"/api/orders/{a['id']}/send"))
    assert [k for k in ok(o.get('/api/kitchen'))['orders'] if k['order_id'] == a['id']][0]['device_name'] == 'PS5 2'   # the kitchen sees the table name
    # a game started now joins the same invoice and the running clock is part of the amount
    s = ok(e.post('/api/sessions', {'device_id': t, 'plan_id': [p for p in ok(o.get('/api/price-plans?kind=ps5'))['plans'] if p['minutes'] is None][0]['id']}))
    assert s['order_id'] == a['id'] and row()['state'] == 'occupied'
    _age(env, s['id'], 30)
    assert row()['order']['amount'] == 8000 + 2500
    full = ok(e.get(f'/api/devices/{t}/table'))
    assert full['device']['id'] == t and full['session']['id'] == s['id'] and full['order']['id'] == a['id'] and full['order']['live_amount'] == 2500
    assert full['order']['amount'] == 10500 and any(p['kind'] == 'ps5' for p in full['plans'])
    # cannot be paid while the game runs; stop it, then settle
    assert e.post(f"/api/orders/{a['id']}/pay", {'payments': [{'method': 'cash', 'amount': 1}]}).status_code == 400
    ok(e.post(f"/api/sessions/{s['id']}/stop"))
    assert row()['order']['amount'] == 10500 and row()['state'] == 'available'                   # game over, invoice still open and still on the card
    ok(e.post(f"/api/orders/{a['id']}/pay", {'payments': [{'method': 'cash', 'amount': 10500}]}))
    assert row()['order'] is None                                                                 # settled: the table is free again
    nxt = ok(e.post(f'/api/devices/{t}/order', {}))
    assert nxt['created'] is True and nxt['id'] != a['id']
    ok(o.post(f"/api/orders/{nxt['id']}/cancel", {'reason': 'اختبار', 'pin': '2468'}))
    assert row()['order'] is None
    # broken tables cannot start an invoice; unknown tables 404
    ok(o.patch(f'/api/devices/{t}', {'status': 'broken'}))
    assert e.post(f'/api/devices/{t}/order', {}).status_code == 400
    ok(o.patch(f'/api/devices/{t}', {'status': 'available'}))
    assert e.post('/api/devices/99999/order', {}).status_code == 404 and e.get('/api/devices/99999/table').status_code == 404
    assert Client(env).get(f'/api/devices/{t}/table').status_code == 401


def test_same_product_merges_into_one_line_and_quantity_can_be_changed(env):
    e, o = V['e'], V['o']
    oid = ok(e.post('/api/orders', {}))['id']
    for _ in range(3):
        ok(e.post(f'/api/orders/{oid}/items', {'product_id': V['shake'], 'qty': 1}))
    ok(e.post(f'/api/orders/{oid}/items', {'product_id': V['shake'], 'qty': 1, 'note': 'بدون سكر'}))   # a different note stays its own line
    items = ok(e.get(f'/api/orders/{oid}'))['order']['items']
    assert [(i['qty'], i['note'] or '') for i in items] == [(3, ''), (1, 'بدون سكر')] and ok(e.get(f'/api/orders/{oid}'))['order']['subtotal'] == 16000
    iid = items[0]['id']
    ok(e.patch(f'/api/orders/{oid}/items/{iid}', {'qty': 5}))
    assert ok(e.get(f'/api/orders/{oid}'))['order']['subtotal'] == 24000
    assert e.patch(f'/api/orders/{oid}/items/{iid}', {'qty': 0}).status_code == 400 and e.patch(f'/api/orders/{oid}/items/{iid}', {'qty': 9999}).status_code == 400
    assert e.patch(f'/api/orders/{oid}/items/99999', {'qty': 1}).status_code == 404
    # once sent to the kitchen, a new tap makes a new line (the sent one must not change) and lowering the sent line needs approval
    ok(e.post(f'/api/orders/{oid}/send'))
    ok(e.post(f'/api/orders/{oid}/items', {'product_id': V['shake'], 'qty': 1}))
    items = ok(e.get(f'/api/orders/{oid}'))['order']['items']
    assert len(items) == 3 and items[0]['qty'] == 5
    assert e.patch(f'/api/orders/{oid}/items/{iid}', {'qty': 1}).status_code == 403
    assert o.patch(f'/api/orders/{oid}/items/{iid}', {'qty': 1}).status_code == 400            # the manager must give a reason too
    ok(o.patch(f'/api/orders/{oid}/items/{iid}', {'qty': 1, 'reason': 'الزبون غيّر رأيه', 'pin': '2468'}))
    ok(o.post(f'/api/orders/{oid}/cancel', {'reason': 'اختبار', 'pin': '2468'}))


def test_tables_can_be_deleted_one_by_one_or_in_bulk_but_never_while_busy(env):
    o, e = V['o'], V['e']
    ids = [ok(o.post('/api/devices', {'name': f'DEL {i}', 'kind': 'pc', 'hourly_rate': 1000}))['id'] for i in range(1, 6)]
    names = lambda: {d['name'] for d in ok(o.get('/api/devices'))['devices']}
    assert e.post('/api/devices/bulk-delete', {'ids': ids[:1]}).status_code == 403                     # employees cannot delete tables
    assert o.post('/api/devices/bulk-delete', {'ids': []}).status_code == 400 and o.post('/api/devices/bulk-delete', {'ids': 'x'}).status_code == 400
    assert o.post('/api/devices/bulk-delete', {'ids': [999999]}).status_code == 404
    # an unpaid invoice (just a drink, no game) blocks the whole batch: nothing is removed and the error names the table
    oid = ok(e.post(f'/api/devices/{ids[0]}/order', {}))['id']
    ok(e.post(f'/api/orders/{oid}/items', {'product_id': V['gum'], 'qty': 1}))
    r = o.post('/api/devices/bulk-delete', {'ids': ids})
    assert r.status_code == 400 and 'DEL 1' in r.get_json()['error']
    assert o.delete(f'/api/devices/{ids[0]}').status_code == 400
    assert {f'DEL {i}' for i in range(1, 6)} <= names()
    # a running game blocks it too
    s = ok(e.post('/api/sessions', {'device_id': ids[2]}))
    assert o.delete(f'/api/devices/{ids[2]}').status_code == 400
    stopped = ok(e.post(f"/api/sessions/{s['id']}/stop"))
    ok(o.post(f"/api/orders/{stopped['order_id']}/cancel", {'reason': 'اختبار', 'pin': '2468'}))
    ok(o.post(f'/api/orders/{oid}/cancel', {'reason': 'اختبار', 'pin': '2468'}))
    # now all five go in one tap; old invoices stay readable and the names can be used again
    assert ok(o.post('/api/devices/bulk-delete', {'ids': ids + ids}))['deleted'] == 5            # duplicate ids are counted once
    assert not ({f'DEL {i}' for i in range(1, 6)} & names())
    assert ok(o.get(f'/api/orders/{oid}'))['order']['status'] == 'cancelled'
    assert o.delete(f'/api/devices/{ids[0]}').status_code == 404                                  # already gone
    again = ok(o.post('/api/devices', {'name': 'DEL 1', 'kind': 'pc', 'hourly_rate': 1000}))['id']
    ok(o.delete(f'/api/devices/{again}'))


def test_owner_can_relax_the_password_rule_but_developer_accounts_stay_strong(env):
    from ivar.core import password_min
    o, e = V['o'], V['e']
    me = ok(o.get('/api/me'))
    tid, slug = me['user']['tenant_id'], me['slug']
    assert ok(o.get('/api/me'))['password_min'] == 10
    assert o.post('/api/users', {'role': 'employee', 'full_name': 'Pin One Test', 'password': '1234'}).status_code == 400     # default stays strong
    assert e.put('/api/settings', {'password_min_length': 1}).status_code == 403                  # only the owner changes it
    for bad in (0, 33, 'abc', -4):
        assert o.put('/api/settings', {'password_min_length': bad}).status_code == 400
    ok(o.put('/api/settings', {'password_min_length': 1}))
    assert ok(o.get('/api/me'))['password_min'] == 1
    assert o.post('/api/users', {'role': 'employee', 'full_name': 'Pin Two Test', 'password': '   '}).status_code == 400     # blank is never allowed
    uid = ok(o.post('/api/users', {'role': 'employee', 'full_name': 'Pin One Test', 'password': '7'}))['id']
    c = Client(env)
    assert ok(c.login('pin one test', '7', lounge=slug))['user']['must_change_password'] is False               # a one-character password really signs in
    ok(c.post('/api/account/password', {'current_password': '7', 'new_password': '8'}))
    assert Client(env).login('pin one test', '8', lounge=slug).status_code == 200 and Client(env).login('pin one test', '7', lounge=slug).status_code == 401
    ok(o.put('/api/settings', {'password_min_length': 4}))
    r = o.post(f'/api/users/{uid}/reset-password', {'password': '123'})
    assert r.status_code == 400 and '4' in r.get_json()['error']
    ok(o.post(f'/api/users/{uid}/reset-password', {'password': '1234'}))
    with env.test_request_context():
        assert password_min(tid, 'employee') == 4 and password_min(tid, 'owner') == 4
        assert password_min(tid, 'developer_super_admin') == 10 and password_min(None, 'owner') == 10      # developer/platform and first setup stay strong
    ok(o.put('/api/settings', {'password_min_length': 12}))
    assert o.post(f'/api/users/{uid}/reset-password', {'password': '123456789012'}).status_code == 400      # 12 chars but digits only: strong rule again
    ok(o.post(f'/api/users/{uid}/reset-password', {'password': 'Pin-Strong-1234'}))
    ok(o.put('/api/settings', {'password_min_length': 10}))
    ok(o.patch(f'/api/users/{uid}', {'status': 'archived'}))


def test_login_screen_staff_list_is_off_by_default_hides_contact_details_and_signs_in_by_name(env):
    import json
    from ivar import core
    from ivar.core import hash_pw
    core._hits.clear()                      # earlier tests used up this machine's sign-in allowance (30 per 5 minutes)
    o, e, pub = V['o'], V['e'], Client(env)
    slug = ok(o.get('/api/me'))['slug']
    q = f'/api/login/staff?lounge={slug}'          # several lounges can share one server, so the screen names its lounge
    initial = ok(pub.get(q))
    assert initial['enabled'] is False and initial['staff'] == [] and initial['business_name'] and initial['lounge']
    uid = ok(o.post('/api/users', {'role': 'employee', 'full_name': 'List Pick Test', 'password': 'List-Pick-1234x'}))['id']
    assert pub.post('/api/login', {'user_id': uid, 'password': 'List-Pick-1234x'}).status_code == 401      # list off: no sign-in by id either
    assert e.put('/api/settings', {'login_show_staff': '1'}).status_code == 403
    ok(o.put('/api/settings', {'login_show_staff': '1'}))
    j = ok(pub.get(q))
    assert j['enabled'] and j['lounge'] and j['staff'][0]['role'] == 'owner'                              # the manager/owner appears by name, first
    assert 'List Pick Test' in [s['name'] for s in j['staff']]
    assert all(set(s) == {'id', 'name', 'role', 'role_label'} and s['role'] in ('owner', 'manager', 'employee') for s in j['staff'])
    assert '@' not in json.dumps(j, ensure_ascii=False)                                                  # no emails leak
    root_list = ok(pub.get('/api/login/staff'))
    assert root_list['enabled'] is True and root_list['staff'] and root_list['business_name']              # root login resolves the primary installation
    c = Client(env)
    assert c.post('/api/login', {'user_id': uid, 'password': 'wrong'}).status_code == 401
    r = c.post('/api/login', {'user_id': uid, 'password': 'List-Pick-1234x'})
    assert r.status_code == 200 and r.get_json()['user']['full_name'] == 'List Pick Test'
    for junk in (True, 'abc', 999999, -1, 0):
        assert pub.post('/api/login', {'user_id': junk, 'password': 'x'}).status_code == 401
    # the developer account never appears and can never sign in by id, even with the right password
    conn = db(env)
    dev = conn.execute("SELECT id FROM users WHERE role='developer_super_admin'").fetchone()
    if dev:
        conn.execute('UPDATE users SET password_hash=?,must_change_password=0,failed_logins=0,locked_until=NULL WHERE id=?', (hash_pw(DEV_PW), dev[0]))
        conn.commit()
        assert dev[0] not in [s['id'] for s in ok(pub.get(q))['staff']]
        assert pub.post('/api/login', {'user_id': dev[0], 'password': DEV_PW}).status_code == 401
        assert Client(env).login('dev@example.com', DEV_PW).status_code == 200
    conn.close()
    ok(o.put('/api/settings', {'login_show_staff': '0'}))                                                # switching it off closes both doors again
    assert ok(pub.get(q))['enabled'] is False
    assert pub.post('/api/login', {'user_id': uid, 'password': 'List-Pick-1234x'}).status_code == 401
    ok(o.patch(f'/api/users/{uid}', {'status': 'archived'}))


PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==')


def upload(cl, pid, data, name='p.png'):
    return cl.req('post', f'/api/products/{pid}/image', data={'file': (io.BytesIO(data), name)}, content_type='multipart/form-data')


def test_default_sections_exist_in_order_and_can_be_renamed_reordered_and_removed_safely(env):
    o, e = V['o'], V['e']
    cats = ok(o.get('/api/categories'))['categories']
    want = ['البراد', 'العصائر الطبيعية', 'الأراكيل', 'التحلاية', 'مشروبات الطاقة']
    got = [c['name'] for c in cats if c['name'] in want]
    assert got == want                                                       # all five sections, in the order the owner asked for
    assert {c['name']: c['department'] for c in cats}['الأراكيل'] == 'hookah'
    assert all('n' in c for c in cats)
    assert e.post('/api/categories', {'name': 'X', 'department': 'mini_bar'}).status_code == 403
    assert o.post('/api/categories', {'name': 'البراد', 'department': 'mini_bar'}).status_code == 400          # no duplicates
    cid = ok(o.post('/api/categories', {'name': 'المكسيكي', 'department': 'mini_bar'}))['id']
    pid = ok(o.post('/api/products', {'name': 'مشروب مكسيكي', 'price': 3000, 'category_id': cid}))['id']
    assert next(c for c in ok(o.get('/api/categories'))['categories'] if c['id'] == cid)['n'] == 1
    assert o.delete(f'/api/categories/{cid}').status_code == 400                                              # section still has an item
    assert o.patch(f'/api/categories/{cid}', {'name': 'البراد'}).status_code == 400 and o.patch(f'/api/categories/{cid}', {}).status_code == 400
    assert o.patch(f'/api/categories/{cid}', {'department': 'nope'}).status_code == 400
    ok(o.patch(f'/api/categories/{cid}', {'name': 'المشروبات المكسيكية', 'department': 'hookah'}))
    prod = next(p for p in ok(o.get('/api/products'))['products'] if p['id'] == pid)
    assert prod['department'] == 'hookah' and prod['category_name'] == 'المشروبات المكسيكية'                      # items follow their section's department
    ok(o.patch(f'/api/categories/{cid}', {'sort': 0}))
    assert ok(o.get('/api/categories'))['categories'][0]['id'] == cid
    ok(o.delete(f'/api/products/{pid}'))
    ok(o.delete(f'/api/categories/{cid}'))
    assert cid not in [c['id'] for c in ok(o.get('/api/categories'))['categories']]


def test_product_photos_are_checked_by_content_size_and_permission_and_served_back(env):
    o, e = V['o'], V['e']
    pid = ok(o.post('/api/products', {'name': 'مشروب بصورة', 'price': 2500}))['id']
    assert upload(e, pid, PNG).status_code == 403                                                              # employees cannot change photos
    assert o.req('post', f'/api/products/{pid}/image').status_code == 400                                    # no file at all
    assert upload(o, pid, b'<?php echo 1; ?>' + b'x' * 50, 'evil.png').status_code == 400                      # name says png, bytes say no
    assert upload(o, pid, b'\x89PNG\r\n\x1a\n' + b'0' * (2 * 1024 * 1024 + 1)).status_code == 400            # too big
    assert upload(o, 999999, PNG).status_code == 404
    name = ok(upload(o, pid, PNG))['image']
    import re
    assert re.fullmatch(r'[0-9a-f]{24}\.png', name)
    prod = next(p for p in ok(e.get('/api/products'))['products'] if p['id'] == pid)
    assert prod['image'] == name                                                                              # the picker sees it
    r = Client(env).get('/media/p/' + name)
    assert r.status_code == 200 and r.data == PNG and r.mimetype == 'image/png' and 'immutable' in r.headers['Cache-Control']
    path = os.path.join(env.config['UPLOAD_DIR'], 'products', name)
    assert os.path.exists(path)
    second = ok(upload(o, pid, b'\xff\xd8\xff\xe0' + b'0' * 40, 'a.jpg'))['image']                          # replacing removes the old file
    assert second.endswith('.jpg') and not os.path.exists(path) and Client(env).get('/media/p/' + name).status_code == 404
    for bad in ('../x.png', 'zz.png', second.replace('.jpg', '.gif'), '..%2f..%2fetc%2fpasswd'):
        assert Client(env).get('/media/p/' + bad).status_code == 404
    assert e.delete(f'/api/products/{pid}/image').status_code == 403
    ok(o.delete(f'/api/products/{pid}/image'))
    assert next(p for p in ok(o.get('/api/products'))['products'] if p['id'] == pid)['image'] is None
    assert Client(env).get('/media/p/' + second).status_code == 404
    ok(o.delete(f'/api/products/{pid}'))


# ---------------------------------------------------------------- till purchases, shortage/surplus, shift report, peak hours
def staff(env, name, perms=None, role='cashier'):
    """A fresh employee that has really signed in and replaced its temporary password; optional extra permissions."""
    from ivar import core
    core._hits.clear()
    o = V['o']
    slug = ok(o.get('/api/me'))['slug']
    if role == 'manager':
        email = name.lower().replace(' ', '.') + '@example.com'
        created = ok(o.post('/api/users', {'role': 'manager', 'full_name': name, 'email': email}))
        uid = created['id']
        c = Client(env)
        token = created['setup_link'].rsplit('/', 1)[1]
        ok(c.post('/api/password/reset', {'token': token, 'new_password': 'Work-Pass-5678'}))
    else:
        uid = ok(o.post('/api/users', {'role': role, 'full_name': name, 'password': 'Temp-Pass-1234'}))['id']
        c = Client(env)
        ok(c.login(name.lower(), 'Temp-Pass-1234', lounge=slug))
        ok(c.post('/api/account/password', {'current_password': 'Temp-Pass-1234', 'new_password': 'Work-Pass-5678'}))
    if perms:
        ok(o.put(f'/api/users/{uid}/permissions', {'perms': perms}))
    c2 = Client(env)
    ok(c2.login(name.lower(), 'Work-Pass-5678', lounge=slug))
    return uid, c2


def sell(cl, lines, pay, discount=None):
    oid = ok(cl.post('/api/orders', {}))['id']
    for pid, q in lines:
        ok(cl.post(f'/api/orders/{oid}/items', {'product_id': pid, 'qty': q}))
    if discount:
        ok(cl.post(f'/api/orders/{oid}/discount', {'amount': discount[0], 'reason': discount[1]}))
    r = ok(cl.post(f'/api/orders/{oid}/pay', {'payments': pay}))
    assert r['completed'] is True
    return oid


def test_till_purchases_lower_the_expected_cash_and_late_entries_fix_a_closed_shift(env):
    clear_open_orders(V['o'])
    from ivar.core import today_local
    o = V['o']
    cats = {c['name']: c['id'] for c in ok(o.get('/api/categories'))['categories']}
    V['pep'] = ok(o.post('/api/products', {'name': 'ببسي اختبار', 'price': 1000, 'cost': 600, 'category_id': cats['البراد']}))['id']
    V['hk'] = ok(o.post('/api/products', {'name': 'أركيلة اختبار', 'price': 5000, 'cost': 1500, 'category_id': cats['الأراكيل']}))['id']
    V['cake'] = ok(o.post('/api/products', {'name': 'كيك اختبار', 'price': 3000, 'cost': 1000, 'category_id': cats['التحلاية']}))['id']
    cashier_id, c = staff(env, 'Till Cashier One')
    mgr_id, m = staff(env, 'Till Manager One', {'shifts': ['view', 'create', 'delete'], 'pos': ['view']}, role='manager')
    V.update(cashier=c, mgr=m, cashier_id=cashier_id)
    assert c.get('/api/shifts').status_code == 403 and c.post('/api/till/purchases', {}).status_code == 403     # a cashier cannot record or see this
    ok(c.post('/api/register/open', {'opening_amount': 50000}))
    reg = ok(c.get('/api/register'))['register']
    V['reg'] = reg['id']
    # three invoices: 8 000 - 500 discount, 13 000 split cash/card, 1 000 - 100 discount
    V['oa'] = sell(c, [(V['pep'], 3), (V['hk'], 1)], [{'method': 'cash', 'amount': 7500}], (500, 'زبون دائم'))
    V['ob'] = sell(c, [(V['hk'], 2), (V['cake'], 1)], [{'method': 'cash', 'amount': 8000}, {'method': 'card', 'amount': 5000}])
    V['oc'] = sell(c, [(V['pep'], 1)], [{'method': 'cash', 'amount': 900}], (100, 'خصم'))
    t = ok(c.get('/api/register'))['register']
    assert (t['cash_sales'], t['all_sales'], t['till_out'], t['expected']) == (16400, 21400, 0, 66400)
    # purchases: only the manager side may record them, with checks
    bad = lambda **kw: m.post('/api/till/purchases', {'register_id': V['reg'], 'description': 'كيلو سكر', 'amount': 2500, **kw}).status_code
    assert bad(amount=0) == 400 and bad(amount=-5) == 400 and bad(amount='abc') == 400 and bad(description='  ') == 400 and bad(kind='x') == 400
    assert bad(amount=66401) == 400                                                                          # more than the cash that should be in the drawer
    assert bad(amount=10 ** 9) == 400 and bad(register_id=None) == 400 and bad(register_id=999999) == 404
    ok(m.post('/api/till/purchases', {'register_id': V['reg'], 'description': 'كيلو سكر', 'qty_text': '1 كيلو', 'amount': 2500, 'kind': 'supplies'}))
    assert bad() == 400                                                                                      # same thing twice in a few seconds = double tap
    pep = ok(m.post('/api/till/purchases', {'register_id': V['reg'], 'description': 'ببسي 6 حبات', 'amount': 6000, 'kind': 'goods'}))
    assert pep['late'] is False and pep['expected'] == 66400 - 8500
    t = ok(c.get('/api/register'))['register']
    assert (t['till_out'], t['expected']) == (8500, 57900)                                                   # the cashier now expects 57 900 in the drawer
    # cashier counts 53 900 -> a 4 000 shortage, because the tea was never written down
    r = ok(c.post('/api/register/close', {'counted_amount': 53900, 'note': 'ناقصة'}))
    assert (r['expected'], r['counted'], r['diff'], r['till_out']) == (57900, 53900, -4000, 8500)
    row = next(s for s in ok(m.get('/api/shifts'))['shifts'] if s['id'] == V['reg'])
    assert row['diff'] == -4000 and row['diff_label'] == 'نقص' and row['note'] == 'ناقصة'
    # the manager adds the forgotten tea afterwards: marked late, and the closed shift is corrected
    tea = ok(m.post('/api/till/purchases', {'register_id': V['reg'], 'description': 'نص كيلو شاي', 'amount': 4000}))
    assert tea['late'] is True and tea['expected'] == 53900
    row = next(s for s in ok(m.get('/api/shifts'))['shifts'] if s['id'] == V['reg'])
    assert (row['expected'], row['counted'], row['diff'], row['diff_label']) == (53900, 53900, 0, 'مطابق')
    db_row = db(env).execute('SELECT expected_amount,diff FROM cash_registers WHERE id=?', (V['reg'],)).fetchone()
    assert tuple(db_row) == (53900, 0)                                                                       # stored numbers agree with the live ones
    # voiding needs permission and a reason, and never deletes
    assert c.post(f"/api/till/purchases/{tea['id']}/void", {'reason': 'x'}).status_code == 403
    assert m.post(f"/api/till/purchases/{tea['id']}/void", {'reason': ' '}).status_code == 400
    ok(m.post(f"/api/till/purchases/{tea['id']}/void", {'reason': 'سُجّل بالغلط'}))
    assert m.post(f"/api/till/purchases/{tea['id']}/void", {'reason': 'مرة ثانية'}).status_code == 400
    assert next(s for s in ok(m.get('/api/shifts'))['shifts'] if s['id'] == V['reg'])['diff'] == -4000     # back to a shortage
    lst = ok(m.get(f"/api/till/purchases?register_id={V['reg']}"))
    assert lst['count'] == 2 and lst['total'] == 8500 and any(p['voided'] and p['void_reason'] == 'سُجّل بالغلط' for p in lst['purchases'])
    tea2 = ok(m.post('/api/till/purchases', {'register_id': V['reg'], 'description': 'شاي نص كيلو', 'amount': 4000}))
    lst = ok(m.get(f"/api/till/purchases?register_id={V['reg']}"))
    assert lst['total'] == 12500 and lst['by_kind'] == {'supplies': 6500, 'goods': 6000, 'other': 0}
    row = next(s for s in ok(m.get('/api/shifts'))['shifts'] if s['id'] == V['reg'])
    assert (row['till_out'], row['expected'], row['diff']) == (12500, 53900, 0)
    actions = {r[0] for r in db(env).execute("SELECT action FROM audit_log WHERE action LIKE 'till_purchase%'")}
    assert actions == {'till_purchase', 'till_purchase_void'}
    # profit report: consumables are a cost, goods for resale are shown but not double counted
    s = ok(o.get(f'/api/reports/summary?from={today_local()}&to={today_local()}'))
    assert s['till_expenses'] == 6500 and s['till_goods'] == 6000
    assert s['operating_profit'] == s['gross_profit'] - s['operating_expenses'] - s['till_expenses'] - s['payroll_paid'] - s['waste_cost']
    assert tea2['late'] is True


def test_shift_report_has_money_discounts_item_counts_hookahs_and_is_manager_only(env):
    m, c, o = V['mgr'], V['cashier'], V['o']
    assert c.get(f"/api/shifts/{V['reg']}/report").status_code == 403 and c.get('/api/shifts/report').status_code == 403
    assert V['e'].get(f"/api/shifts/{V['reg']}/report").status_code == 403
    assert m.get('/api/shifts/999999/report').status_code == 404
    rep = ok(m.get(f"/api/shifts/{V['reg']}/report"))
    mo = rep['money']
    assert (mo['opening'], mo['cash_sales'], mo['cash_returns'], mo['till_out'], mo['expected_cash'], mo['counted'], mo['diff'], mo['diff_label']) == (50000, 16400, 0, 8500, 57900, 53900, -4000, 'نقص')
    assert mo['by_method']['cash'] == 16400 and mo['by_method']['card'] == 5000 and mo['sales_all_methods'] == 21400 and mo['net_income'] == 21400
    assert (mo['orders'], mo['gross_orders_total'], mo['avg_invoice']) == (3, 21400, 7133)
    assert rep['all_closed'] is True and rep['shifts'][0]['cashier'] == 'Till Cashier One' and rep['generated_by'] == 'Till Cashier One'
    d = rep['discounts']                                                                                        # two discounts, both by the cashier
    assert (d['count'], d['total']) == (2, 600) and d['by_user'] == [{'user': 'Till Cashier One', 'count': 2, 'total': 600}]
    assert d['list'][0]['amount'] == 500 and d['list'][0]['reason'] == 'زبون دائم'
    sold = rep['sold']
    assert sold['hookah'] == 3 and sold['products_qty'] == 8                                                    # 1 + 2 hookahs; 4 + 3 + 1 items
    secs = {s['name']: s for s in sold['sections']}
    assert (secs['البراد']['qty'], secs['البراد']['amount']) == (4, 4000) and (secs['الأراكيل']['qty'], secs['الأراكيل']['amount']) == (3, 15000)
    assert (secs['التحلاية']['qty'], secs['التحلاية']['amount']) == (1, 3000)
    assert secs['البراد']['items'] == [{'name': 'ببسي اختبار', 'qty': 4, 'amount': 4000}]
    assert rep['till']['count'] == 2 and rep['till']['total'] == 8500 and not any(p['voided'] for p in rep['till']['list'])
    assert rep['till']['by_kind']['goods'] == 6000 and not any(p['late'] for p in rep['till']['list'])
    assert not any('بعد إغلاق الصندوق' in w for w in rep['warnings']) and not any('ما زال مفتوحاً' in w for w in rep['warnings'])
    assert rep['peak'] and 0 <= rep['peak']['hour'] <= 23 and rep['peak']['orders'] == 3
    day = ok(m.get('/api/shifts/report'))
    assert V['reg'] in [s['id'] for s in day['shifts']] and day['money']['till_out'] >= 12500
    assert m.get('/api/shifts/report?from=2001-01-01&to=2001-01-02').status_code == 404                        # nothing that day
    assert m.get('/api/shifts/report?from=zz').status_code == 400
    assert db(env).execute("SELECT COUNT(*) FROM audit_log WHERE action='shift_report'").fetchone()[0] >= 2     # who looked at it is recorded


def test_shortage_surplus_reconciliation_flags_repeated_shortages_and_unclosed_registers(env):
    clear_open_orders(V['o'])
    m, o = V['mgr'], V['o']
    uid, d = staff(env, 'Till Cashier Two')
    for i, counted in enumerate((44000, 45000, 43000)):                                                          # three shifts, each short (expected 50 000)
        ok(d.post('/api/register/open', {'opening_amount': 50000}))
        r = ok(d.post('/api/register/close', {'counted_amount': counted}))
        assert r['diff'] == counted - 50000
    ok(d.post('/api/register/open', {'opening_amount': 1000}))
    ok(d.post('/api/register/close', {'counted_amount': 1500}))                                                  # one surplus of 500
    from ivar.core import today_local
    rec = ok(m.get(f'/api/reconcile?from={today_local()}&to={today_local()}'))
    row = next(x for x in rec['by_cashier'] if x['user'] == 'Till Cashier Two')
    assert (row['shifts'], row['short_shifts'], row['shortage'], row['surplus'], row['net']) == (4, 3, 6000 + 5000 + 7000 - 0, 500, 500 - 18000)
    one = next(x for x in rec['by_cashier'] if x['user'] == 'Till Cashier One')
    assert one['net'] == 0 and one['till_out'] == 12500
    t = rec['totals']
    assert t['net'] == t['surplus'] - t['shortage'] and sum(x['diff'] for x in rec['by_day']) == t['net']      # every number adds up
    assert any(i['level'] == 'bad' and 'Till Cashier Two' in i['text'] and '3' in i['text'] for i in rec['insights'])
    assert rec['unpaid_orders'] == [] and rec['totals']['sales_by_method']['card'] >= 5000
    assert m.get('/api/reconcile?from=bad').status_code == 400 and V['cashier'].get('/api/reconcile').status_code == 403
    # a register left open is listed, and does not count as a shortage until it is counted
    ok(d.post('/api/register/open', {'opening_amount': 100}))
    rec = ok(m.get(f'/api/reconcile?from={today_local()}&to={today_local()}'))
    assert rec['totals']['open'] >= 1 and next(x for x in rec['shifts'] if x['cashier'] == 'Till Cashier Two' and x['status'] == 'open')['diff'] is None
    sh = ok(m.get('/api/shifts'))
    assert any(s['status'] == 'open' for s in sh['shifts']) and sh['totals']['shortage'] >= 18000
    ok(d.post('/api/register/close', {'counted_amount': 100}))


def test_old_closed_shifts_are_locked_and_peak_hours_are_computed_in_baghdad_time(env):
    clear_open_orders(V['o'])
    m, o = V['mgr'], V['o']
    con = sqlite3.connect(env.config['DB_PATH'])
    # the invoices of the first shift are moved to a fixed past day so the peak hours can be checked exactly (Baghdad = UTC+3)
    for oid, ts in ((V['oa'], '2026-01-10T18:10:00Z'), (V['ob'], '2026-01-10T18:40:00Z'), (V['oc'], '2026-01-10T11:00:00Z')):
        con.execute('UPDATE orders SET completed_at=? WHERE id=?', (ts, oid))
    con.commit()
    pk = ok(o.get('/api/reports/peak?from=2026-01-10&to=2026-01-10'))
    assert pk['orders'] == 3 and pk['enough_data'] is False
    h = {x['hour']: x for x in pk['hours']}
    assert (h[21]['orders'], h[21]['revenue']) == (2, 20500) and (h[14]['orders'], h[14]['revenue']) == (1, 900) and h[18]['orders'] == 0
    assert pk['top_hours'][0]['hour'] == 21 and pk['top_hours'][0]['label'] == '21:00 – 22:00' and pk['top_hours'][1]['hour'] == 14
    bw = pk['best_window']
    assert bw['revenue'] == 20500 and 21 in [(bw['start'] + k) % 24 for k in range(3)]
    assert pk['top_day']['name'] == 'السبت' and pk['top_day']['revenue'] == 21400                                 # 2026-01-10 is a Saturday
    assert V['cashier'].get('/api/reports/peak').status_code == 403 and ok(o.get('/api/reports/peak'))['hours'][0]['hour'] == 0
    assert Client(env).get('/api/reports/peak').status_code == 401 and Client(env).get('/api/shifts').status_code == 401        # signed-out visitors get nothing
    # a shift closed more than 7 days ago can no longer be changed
    con.execute('UPDATE cash_registers SET closed_at=? WHERE id=?', ('2026-01-10T20:00:00Z', V['reg']))
    con.commit()
    r = m.post('/api/till/purchases', {'register_id': V['reg'], 'description': 'متأخر جداً', 'amount': 100})
    assert r.status_code == 400 and '7' in r.get_json()['error']
    last = ok(m.get(f"/api/till/purchases?register_id={V['reg']}"))['purchases'][0]
    assert m.post(f"/api/till/purchases/{last['id']}/void", {'reason': 'قديم'}).status_code == 400
    con.close()


def test_printers_are_added_in_one_step_with_a_default_and_validated(env):
    o, e = V['o'], V['e']
    assert e.post('/api/printers', {'name': 'X'}).status_code == 403
    a = ok(o.post('/api/printers', {'name': 'طابعة الكاشير', 'paper': '80'}))
    assert a['is_default'] is True                                                                              # the first one is the default, connection = this device
    me = ok(o.get('/api/me'))
    assert me['print_paper'] == '80' and 'receipt_footer' in me and 'receipt_header' in me                       # the app learns the paper size on sign-in
    row = next(p for p in ok(o.get('/api/printers'))['printers'] if p['id'] == a['id'])
    assert row['connection'] == 'browser' and row['paper'] == '80' and row['is_default'] == 1
    for bad in ({'name': ''}, {'name': 'x', 'paper': '100'}, {'name': 'x', 'connection': 'fax'}, {'name': 'x', 'port': 70000}, {'name': 'x', 'port': 'abc'}):
        assert o.post('/api/printers', bad).status_code == 400
    b = ok(o.post('/api/printers', {'name': 'طابعة 58', 'paper': '58', 'connection': 'lan', 'ip': '192.168.1.50', 'port': 9100, 'manufacturer': 'Xprinter', 'model': 'XP-58'}))
    assert b['is_default'] is False
    ok(o.patch(f"/api/printers/{b['id']}", {'is_default': True, 'paper': 'A4'}))
    ps = {p['id']: p for p in ok(o.get('/api/printers'))['printers']}
    assert ps[b['id']]['is_default'] == 1 and ps[a['id']]['is_default'] == 0 and ps[b['id']]['paper'] == 'A4'
    assert sum(p['is_default'] for p in ps.values()) == 1 and list(ps)[0] == b['id']                            # the default is listed first
    assert ok(o.get('/api/me'))['print_paper'] == 'A4'                                                          # the default printer decides the paper
    assert o.patch(f"/api/printers/{b['id']}", {}).status_code == 400 and o.patch('/api/printers/999999', {'name': 'x'}).status_code == 404
    ok(o.delete(f"/api/printers/{b['id']}"))
    ps = {p['id']: p for p in ok(o.get('/api/printers'))['printers']}
    assert ps[a['id']]['is_default'] == 1                                                                       # deleting the default promotes another
    ok(o.delete(f"/api/printers/{a['id']}"))
    assert o.put('/api/settings', {'print_paper': '100'}).status_code == 400
    ok(o.put('/api/settings', {'print_paper': '58', 'receipt_header': 'ج ' * 100, 'receipt_footer': 'شكراً'}))
    s = ok(o.get('/api/settings'))['settings']
    assert s['print_paper'] == '58' and len(s['receipt_header']) <= 120
    ok(o.put('/api/settings', {'print_paper': '80'}))


def test_front_end_scripts_do_not_redeclare_each_others_top_level_names(env):
    """All pages share one global scope: a repeated `const x` in a second file is a SyntaxError that silently kills that whole file."""
    import collections
    import glob
    import re
    seen = collections.defaultdict(list)
    for f in sorted(glob.glob(os.path.join(os.path.dirname(__file__), '..', 'ivar', 'static', '*.js'))):
        if f.endswith('sw.js'):
            continue
        for line in open(f, encoding='utf-8'):
            m = re.match(r'^(?:async\s+)?(?:const|let|var|function\*?)\s+([A-Za-z_$][\w$]*)', line)
            if m:
                seen[m.group(1)].append(os.path.basename(f))
    assert {k: v for k, v in seen.items() if len(v) > 1} == {}


def test_tables_are_numbered_in_one_sequence_and_listed_in_numeric_order(env):
    o, e = V['o'], V['e']
    names = lambda: [d['name'] for d in ok(o.get('/api/devices'))['devices']]
    assert e.post('/api/devices/renumber', {}).status_code == 403
    assert o.post('/api/devices/renumber', {'start': 0}).status_code == 400 and o.post('/api/devices/renumber', {'start': 'x'}).status_code == 400
    sessions_before = db(env).execute('SELECT COUNT(*) FROM game_sessions').fetchone()[0]
    r = ok(o.post('/api/devices/renumber', {}))                                                                   # the old "VIP 1 / PS5 2 / PC 3" names become 1..N
    n = r['count']
    assert n >= 55 and (r['first'], r['last']) == (1, n)
    assert names() == [str(i) for i in range(1, n + 1)]                                                           # 2 comes before 10: numeric order, not text order
    assert ok(o.post('/api/devices/renumber', {}))['changed'] == 0                                                # running it again changes nothing
    first = ok(o.get('/api/devices'))['devices'][0]
    assert first['kind'] == 'vip' or first['name'] == '1'                                                         # VIP rooms come first among the old names
    # new tables continue the same sequence across the groups (VIP, PS5, PC share one numbering)
    start = n + 1
    ok(o.post('/api/devices/bulk', {'groups': [{'kind': 'vip', 'count': 2, 'start': start}, {'kind': 'ps5', 'count': 3, 'start': start + 2}, {'kind': 'pc', 'count': 2, 'start': start + 5}]}))
    assert names() == [str(i) for i in range(1, n + 8)]
    assert ok(o.post('/api/devices/bulk', {'groups': [{'kind': 'pc', 'count': 2, 'start': start}]}))['skipped'] == [str(start), str(start + 1)]   # no duplicate numbers
    # a gap left by a deleted table is closed again by renumbering
    gone = ok(o.get('/api/devices'))['devices'][4]
    ok(o.delete(f"/api/devices/{gone['id']}"))
    assert '5' not in names() and len(names()) == n + 6
    r = ok(o.post('/api/devices/renumber', {}))
    assert r['changed'] > 0 and names() == [str(i) for i in range(1, n + 7)]
    # only names change: every session still points at an existing table and no history was lost
    assert db(env).execute('SELECT COUNT(*) FROM game_sessions').fetchone()[0] == sessions_before
    live = {d['id'] for d in ok(o.get('/api/devices'))['devices']}
    assert all(r[0] in live or r[1] == 'ended' for r in db(env).execute('SELECT device_id,status FROM game_sessions'))
    # optional word before the number, and back to bare numbers
    ok(o.post('/api/devices/renumber', {'prefix': 'طاولة'}))
    assert names()[0] == 'طاولة 1' and names()[-1] == f'طاولة {n + 6}'
    ok(o.post('/api/devices/renumber', {}))
    assert names()[0] == '1'
    assert [x['id'] for x in ok(o.get('/api/devices'))['devices']] == [x['id'] for x in sorted(ok(o.get('/api/devices'))['devices'], key=lambda d: int(d['name']))]


# ---------------------------------------------------------------- roles: employee orders, cashier pays, only the manager cancels (with a reason)
def test_employee_only_orders_cashier_also_pays_and_only_the_manager_cancels_with_a_reason(env):
    clear_open_orders(V['o'])
    from ivar import core
    core._hits.clear()
    o = V['o']
    water = V['pep']
    eid, emp = staff(env, 'Role Plain Employee', role='employee')
    cid, cash = staff(env, 'Role Plain Cashier')
    assert ok(emp.get('/api/me'))['user']['role_label'] == 'موظف' and ok(cash.get('/api/me'))['user']['role_label'] == 'كاشير'
    users = {u['full_name']: u for u in ok(o.get('/api/users'))['users']}
    assert users['Role Plain Employee']['role_label'] == 'موظف' and users['Role Plain Cashier']['role_label'] == 'كاشير'
    # the employee orders for the customer: adding is fine, adding the same thing again just raises the quantity
    table = ok(o.post('/api/devices', {'name': 'Role Test Table', 'kind': 'pc'}))['id']
    oid = ok(emp.post(f'/api/devices/{table}/order', {}))['id']
    ok(emp.post(f'/api/orders/{oid}/items', {'product_id': water, 'qty': 1}))
    ok(emp.post(f'/api/orders/{oid}/items', {'product_id': water, 'qty': 2}))        # the customer asked for one, the employee added two more
    it = ok(emp.get(f'/api/orders/{oid}'))['order']['items'][0]
    assert it['qty'] == 3
    ok(emp.patch(f"/api/orders/{oid}/items/{it['id']}", {'qty': 4}))                  # raising is fine
    # ... but he cannot take anything off, cannot cancel, cannot discount and cannot take money
    assert emp.patch(f"/api/orders/{oid}/items/{it['id']}", {'qty': 1}).status_code == 403
    assert emp.patch(f"/api/orders/{oid}/items/{it['id']}", {'qty': 1, 'reason': 'غلطة'}).status_code == 403     # a reason does not unlock it
    assert emp.delete(f"/api/orders/{oid}/items/{it['id']}").status_code == 403
    assert emp.delete(f"/api/orders/{oid}/items/{it['id']}?reason=غلطة").status_code == 403
    assert emp.post(f'/api/orders/{oid}/cancel', {'reason': 'غلطة'}).status_code == 403
    assert emp.post(f'/api/orders/{oid}/discount', {'amount': 100, 'reason': 'x'}).status_code == 403
    assert emp.post(f'/api/orders/{oid}/pay', {'payments': [{'method': 'cash', 'amount': 4000}]}).status_code == 403
    assert emp.post('/api/register/open', {'opening_amount': 0}).status_code == 403
    assert ok(emp.get(f'/api/orders/{oid}'))['order']['items'][0]['qty'] == 4
    # the cashier can add and take payment, but cannot cancel anything either
    ok(cash.post(f'/api/orders/{oid}/items', {'product_id': water, 'qty': 1}))
    assert cash.patch(f"/api/orders/{oid}/items/{it['id']}", {'qty': 1, 'reason': 'غلطة'}).status_code == 403
    assert cash.delete(f"/api/orders/{oid}/items/{it['id']}?reason=غلطة").status_code == 403
    assert cash.post(f'/api/orders/{oid}/cancel', {'reason': 'غلطة'}).status_code == 403
    assert cash.post(f'/api/orders/{oid}/cancel-decision', {'approve': True}).status_code == 403
    # the manager (here the owner) enters the account and removes the extra water: a reason is mandatory
    assert o.patch(f"/api/orders/{oid}/items/{it['id']}", {'qty': 1}).status_code == 400
    assert o.delete(f"/api/orders/{oid}/items/{it['id']}").status_code == 400
    assert o.delete(f"/api/orders/{oid}/items/{it['id']}?reason=%20%20").status_code == 400
    ok(o.patch(f"/api/orders/{oid}/items/{it['id']}", {'qty': 1, 'reason': 'الزبون طلب وحدة بس', 'pin': '2468'}))
    assert ok(o.get(f'/api/orders/{oid}'))['order']['subtotal'] == 1000
    ok(o.delete(f"/api/orders/{oid}/items/{it['id']}?reason=طلب مكرر&pin=2468"))
    assert ok(o.get(f'/api/orders/{oid}'))['order']['items'] == []
    log = [a for a in ok(o.get('/api/audit?limit=60'))['log'] if a['entity_id'] == str(oid)]
    assert {(a['action'], a['reason']) for a in log} >= {('order_item_qty', 'الزبون طلب وحدة بس'), ('order_item_remove', 'طلب مكرر')}
    # cancelling the whole invoice: only the manager, reason required
    assert o.post(f'/api/orders/{oid}/cancel', {}).status_code == 400
    ok(o.post(f'/api/orders/{oid}/cancel', {'reason': 'الزبون راح', 'pin': '2468'}))
    assert ok(o.get(f'/api/orders/{oid}'))['order']['status'] == 'cancelled'
    # the cashier takes payment normally
    ok(cash.post('/api/register/open', {'opening_amount': 0}))
    assert sell(cash, [(water, 2)], [{'method': 'cash', 'amount': 2000}])
    ok(cash.post('/api/register/close', {'counted_amount': 2000}))


def test_new_manager_can_take_payment_and_cancel_only_if_the_owner_granted_it(env):
    o = V['o']
    j = ok(o.post('/api/users', {'role': 'manager', 'full_name': 'Role Manager Test', 'email': 'role.mgr@example.com'}))
    m = Client(env)
    ok(m.post('/api/password/reset', {'token': j['setup_link'].rsplit('/', 1)[1], 'new_password': 'Mgr-Role-12345'}))
    ok(m.login('role.mgr@example.com', 'Mgr-Role-12345'))
    uid = j['id']
    assert ok(o.get(f'/api/users/{uid}/permissions'))['perms'].get('checkout') == ['create', 'view']             # starts with payment, nothing else
    ok(o.put(f'/api/users/{uid}/permissions', {'perms': {'pos': ['view', 'create'], 'checkout': ['view', 'create']}}))
    delegated_id, delegated = staff(env, 'Delegated Cancel Employee', role='employee')
    ok(m.put('/api/register/cancel-permissions/' + str(delegated_id), {'enabled': True}))
    delegated_table = ok(o.post('/api/devices', {'name': 'Delegated Cancel Table', 'kind': 'pc'}))['id']
    delegated_order = ok(delegated.post('/api/devices/' + str(delegated_table) + '/order', {}))['id']
    assert ok(delegated.get('/api/orders/' + str(delegated_order)))['order']['can_cancel'] is True
    ok(delegated.post('/api/orders/' + str(delegated_order) + '/cancel', {'reason': 'إذن المدير', 'pin': '2468'}))
    ok(m.put('/api/register/cancel-permissions/' + str(delegated_id), {'enabled': False}))
    revoked_order = ok(delegated.post('/api/devices/' + str(delegated_table) + '/order', {}))['id']
    assert delegated.post('/api/orders/' + str(revoked_order) + '/cancel', {'reason': 'بعد سحب الصلاحية', 'pin': '2468'}).status_code == 403
    ok(o.post('/api/orders/' + str(revoked_order) + '/cancel', {'reason': 'تنظيف اختبار', 'pin': '2468'}))
    oid = ok(m.post('/api/orders', {}))['id']
    ok(m.post(f'/api/orders/{oid}/items', {'product_id': V['pep'], 'qty': 2}))
    iid = ok(m.get(f'/api/orders/{oid}'))['order']['items'][0]['id']
    assert m.delete(f'/api/orders/{oid}/items/{iid}?reason=غلطة').status_code == 403                            # no «approve» yet
    ok(o.put(f'/api/users/{uid}/permissions', {'perms': {'pos': ['view', 'create', 'approve'], 'checkout': ['view', 'create']}}))
    assert m.delete(f'/api/orders/{oid}/items/{iid}').status_code == 400
    ok(m.delete(f'/api/orders/{oid}/items/{iid}?reason=غلطة&pin=2468'))
    ok(m.post(f'/api/orders/{oid}/cancel', {'reason': 'ألغاه المدير', 'pin': '2468'}))
    ok(o.put(f'/api/users/{uid}/permissions', {'perms': {'pos': ['view', 'create', 'approve']}}))                  # payment taken away again
    oid2 = ok(m.post('/api/orders', {}))['id']
    ok(m.post(f'/api/orders/{oid2}/items', {'product_id': V['pep'], 'qty': 1}))
    assert m.post(f'/api/orders/{oid2}/pay', {'payments': [{'method': 'cash', 'amount': 1000}]}).status_code == 403
    V['role_mgr'] = uid


def test_games_section_pick_the_game_on_the_running_session(env):
    o = V['o']
    eid, emp = staff(env, 'Game Pick Employee', role='employee')
    gid = ok(o.post('/api/games', {'name': 'FIFA 26 اختبار', 'platform': 'ps5'}))['id']
    g2 = ok(o.post('/api/games', {'name': 'Fortnite اختبار', 'platform': 'pc'}))['id']
    assert emp.post('/api/games', {'name': 'x', 'platform': 'pc'}).status_code == 403                             # adding games is the manager's job
    names = {x['name'] for x in ok(emp.get('/api/games'))['games']}
    assert {'FIFA 26 اختبار', 'Fortnite اختبار'} <= names                                                           # ... but the employee sees them in the section
    dev = ok(o.post('/api/devices', {'name': 'اختبار ألعاب 1', 'kind': 'ps5', 'hourly_rate': 5000}))['id']
    sid = ok(emp.post('/api/sessions', {'device_id': dev}))['id']
    assert ok(emp.get(f'/api/devices/{dev}/table'))['session']['game_name'] is None
    assert ok(emp.patch(f'/api/sessions/{sid}', {'game_id': gid}))['game_name'] == 'FIFA 26 اختبار'
    assert ok(emp.get(f'/api/devices/{dev}/table'))['session']['game_name'] == 'FIFA 26 اختبار'
    ok(emp.patch(f'/api/sessions/{sid}', {'game_id': g2}))
    assert ok(emp.get(f'/api/devices/{dev}/table'))['session']['game_name'] == 'Fortnite اختبار'
    assert emp.patch(f'/api/sessions/{sid}', {'game_id': 99999}).status_code == 404
    ok(emp.patch(f'/api/sessions/{sid}', {'game_id': None}))                                                        # clear it
    assert ok(emp.get(f'/api/devices/{dev}/table'))['session']['game_name'] is None
    ok(o.patch(f'/api/games/{g2}', {'active': False}))
    assert emp.patch(f'/api/sessions/{sid}', {'game_id': g2}).status_code == 404                                    # a removed game cannot be picked
    assert emp.post(f'/api/sessions/{sid}/stop').status_code == 403  # employees cannot end/close tables
    ok(o.post(f'/api/sessions/{sid}/stop'))
    assert emp.patch(f'/api/sessions/{sid}', {'game_id': gid}).status_code == 400                                   # the session already ended


# ---------------------------------------------------------------- delete a staff account for good
def test_delete_user_permanently_keeps_history_and_frees_name_and_email(env):
    from ivar import core
    core._hits.clear()
    o = V['o']
    clear_open_orders(o)
    slug = ok(o.get('/api/me'))['slug']
    uid, c = staff(env, 'Gone Soon Cashier')
    ok(c.post('/api/register/open', {'opening_amount': 0}))
    oid = sell(c, [(V['pep'], 1)], [{'method': 'cash', 'amount': 1000}])
    pw = {'password': V['opw']}
    assert V['e'].post(f'/api/users/{uid}/delete', pw).status_code == 403                                         # staff cannot delete accounts
    r_ = o.post(f'/api/users/{uid}/delete', pw)
    assert r_.status_code == 400, r_.get_data(as_text=True)                                                         # he still has an open register
    ok(c.post('/api/register/close', {'counted_amount': 1000}))
    assert o.post(f'/api/users/{uid}/delete', {}).status_code == 403                                                # the owner's own password is required
    assert o.post(f'/api/users/{uid}/delete', {'password': 'wrong-pass'}).status_code == 403
    me = ok(o.get('/api/me'))['user']['id']
    assert o.post(f'/api/users/{me}/delete', pw).status_code == 403                                                 # not your own account
    dev = [u for u in ok(o.get('/api/users'))['users'] if u['role'] == 'developer_super_admin'][0]['id']
    assert o.post(f'/api/users/{dev}/delete', pw).status_code == 403                                                # the developer account is permanent
    assert o.post('/api/users/99999/delete', pw).status_code == 404
    ok(o.post(f'/api/users/{uid}/delete', {**pw, 'reason': 'ترك العمل'}))
    assert uid not in [u['id'] for u in ok(o.get('/api/users'))['users']]
    assert c.get('/api/me').status_code == 401                                                                      # his open phone is signed out at once
    assert V['pub'].post('/api/login', {'identifier': 'gone soon cashier', 'password': 'Work-Pass-5678', 'lounge': slug}).status_code == 401
    assert o.post(f'/api/users/{uid}/delete', pw).status_code == 404                                                # already gone
    assert ok(o.get(f'/api/orders/{oid}'))['order']['cashier'] == 'Gone Soon Cashier'                              # the old invoice still says who served
    last = [a for a in ok(o.get('/api/audit?limit=20'))['log'] if a['action'] == 'user_delete'][0]
    assert last['entity_id'] == str(uid) and last['reason'] == 'ترك العمل' and 'Work-Pass' not in (last['old_json'] or '') + (last['new_json'] or '')
    from ivar.core import migrate  # noqa: F401  (the row is a tombstone, the credentials are gone)
    row = db(env).execute('SELECT status,email,phone,name_norm,deleted_at,password_hash FROM users WHERE id=?', (uid,)).fetchone()
    assert row[0] == 'archived' and row[1] is None and row[2] is None and row[3].startswith('~deleted~') and row[4]
    assert db(env).execute('SELECT COUNT(*) FROM user_permissions WHERE user_id=?', (uid,)).fetchone()[0] == 0
    # the same name can be hired again without any confusion at login, and a deleted manager's e-mail can be reused
    uid2, c2 = staff(env, 'Gone Soon Cashier')
    assert uid2 != uid and ok(c2.get('/api/me'))['user']['id'] == uid2
    j = ok(o.post('/api/users', {'role': 'manager', 'full_name': 'Mail Reuse Manager', 'email': 'reuse.mgr@example.com'}))
    ok(o.post(f"/api/users/{j['id']}/delete", pw))
    ok(o.post('/api/users', {'role': 'manager', 'full_name': 'Mail Reuse Manager Two', 'email': 'reuse.mgr@example.com'}))


# ---------------------------------------------------------------- table page: the screen the staff see (static checks of what the page is made of)
def test_table_page_layout_games_first_no_start_card_no_placeholder_icons_two_big_buttons():
    base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'ivar', 'static')
    src = {n: open(os.path.join(base, n), encoding='utf-8').read() for n in os.listdir(base) if n.endswith('.js')}
    p5 = src['pages5.js']
    assert "canOrder ? chip('', 'الكل') : null, chip('__games', 'الألعاب')" in p5                  # «الألعاب» sits right after «الكل», before the item sections
    assert '▶ بدء جلسة لعب' not in p5 and "'بدء الجلسة'" not in p5                                  # the start-session card is gone: a session starts from a game's dialog
    assert 'playDialog' in p5 and 'custom_minutes' in p5 and 'add_minutes' in p5                    # tapping a game asks for the time and the price first
    assert not any('catIcon' in t for t in src.values())                                            # no ice / juice / hookah emoji on sections, items or forms
    assert "' nopic'" in p5 and "on ? '✅' : '🎮'" not in p5                                                    # an item or game without a photo shows its name and price only
    assert "'💰 تسوية الحساب'" in p5 and "'🔒 إغلاق'" in p5 and "'ok big'" in p5 and "'bad big'" in p5   # green «تسوية الحساب» + red «إغلاق»
    assert "role === 'employee' && id === 'account'" in src['main.js']                              # employees never see «حسابي»


def test_game_blocks_time_and_price_chosen_when_a_game_is_added(env):
    o, e = V['o'], V['e']
    dev = ok(o.post('/api/devices', {'name': 'BLK 1', 'kind': 'ps5', 'hourly_rate': 4000}))['id']
    dev2 = ok(o.post('/api/devices', {'name': 'BLK 2', 'kind': 'ps5', 'hourly_rate': 4000}))['id']
    g = ok(o.post('/api/games', {'name': 'فيفا بلك', 'platform': 'ps5', 'minutes': 15, 'price': 1500}))['id']
    g2 = ok(o.post('/api/games', {'name': 'كيم بلك', 'platform': 'ps5'}))['id']
    assert o.post('/api/games', {'name': 'بدون وقت', 'platform': 'ps5', 'price': 500}).status_code == 400          # a price needs its minutes
    assert o.post('/api/games', {'name': 'سعر غلط', 'platform': 'ps5', 'minutes': 5, 'price': -1}).status_code == 400
    row = [x for x in ok(o.get('/api/games'))['games'] if x['id'] == g][0]
    assert (row['minutes'], row['price']) == (15, 1500)
    ok(o.patch(f'/api/games/{g2}', {'minutes': 20, 'price': 2000}))
    assert [x for x in ok(o.get('/api/games'))['games'] if x['id'] == g2][0]['price'] == 2000
    ok(o.patch(f'/api/games/{g2}', {'minutes': '', 'price': ''}))                                                  # cleared again
    assert [x for x in ok(o.get('/api/games'))['games'] if x['id'] == g2][0]['price'] is None

    def sess(dv):
        return ok(o.get(f'/api/devices/{dv}/table'))['session']

    # an employee/cashier cannot type a price of his own, only minutes: the game's own price at the game's own minutes, else the table's rate
    assert e.post('/api/sessions', {'device_id': dev, 'game_id': g, 'custom_minutes': 15, 'custom_price': 1}).status_code == 403
    for bad in (0, -5, 601, 'abc'):
        assert e.post('/api/sessions', {'device_id': dev, 'game_id': g, 'custom_minutes': bad}).status_code == 400, bad
    r = ok(e.post('/api/sessions', {'device_id': dev, 'game_id': g, 'custom_minutes': 15}))
    s = sess(dev)
    assert (s['plan_minutes'], s['plan_price'], s['plan_name'], s['game_id'], s['rate'], s['planned_minutes']) == (15, 1500, '15 دقيقة', g, 6000, 15)
    # another block on the running session: 20 minutes at the table's rate (4000/h → 1333 → rounded up to 1500)
    assert e.patch(f"/api/sessions/{s['id']}", {'game_id': g2, 'add_minutes': 20, 'add_price': 1}).status_code == 403
    out = ok(e.patch(f"/api/sessions/{s['id']}", {'game_id': g2, 'add_minutes': 20}))
    assert (out['added_price'], out['total_minutes'], out['total_price']) == (1500, 35, 3000)
    s = sess(dev)
    assert (s['plan_minutes'], s['plan_price'], s['planned_minutes'], s['game_id'], s['plan_name']) == (35, 3000, 35, g2, '35 دقيقة')
    # the manager/owner types any price
    out = ok(o.patch(f"/api/sessions/{s['id']}", {'game_id': g2, 'add_minutes': 10, 'add_price': 999}))
    assert (out['total_minutes'], out['total_price']) == (45, 3999)
    ok(e.patch(f"/api/sessions/{s['id']}", {'game_id': g}))                                                        # only the game changes, nothing is charged
    assert sess(dev)['plan_price'] == 3999 and sess(dev)['game_id'] == g
    done = ok(e.post(f"/api/sessions/{s['id']}/stop"))
    assert done['price'] == 3999                                                                                   # the block price covers its minutes
    inv = ok(o.get(f"/api/orders/{r['order_id']}"))['order']
    assert any(i['kind'] == 'session' and i['price'] == 3999 for i in inv['items'])
    # an open-time session is billed by the clock: no fixed block can be added to it
    ok(e.post('/api/sessions', {'device_id': dev2}))
    s2 = sess(dev2)
    assert e.patch(f"/api/sessions/{s2['id']}", {'game_id': g, 'add_minutes': 15}).status_code == 400
    ok(e.patch(f"/api/sessions/{s2['id']}", {'game_id': g}))                                                       # …but its game can change
    ok(e.post(f"/api/sessions/{s2['id']}/stop"))
    # the owner starts a block with his own price
    dev3 = ok(o.post('/api/devices', {'name': 'BLK 3', 'kind': 'ps5', 'hourly_rate': 4000}))['id']
    ok(o.post('/api/sessions', {'device_id': dev3, 'custom_minutes': 10, 'custom_price': 777}))
    assert (sess(dev3)['plan_minutes'], sess(dev3)['plan_price']) == (10, 777)
    ok(o.post(f"/api/sessions/{sess(dev3)['id']}/stop"))
    log = [a for a in ok(o.get('/api/audit?limit=40'))['log'] if a['action'] == 'session_game']
    assert any('"add_price": 999' in (a['new_json'] or '') for a in log)                                          # who charged what is in the audit log


def test_hr_employee_permanent_delete_and_cascade_from_users(env):
    o, e = V['o'], V['e']
    pw = {'password': V['opw']}
    eid = ok(o.post('/api/employees', {'full_name': 'Hr Gone Person', 'account_type': 'employee', 'phone': '07700000000', 'address': 'Baghdad', 'job_title': 'نادل', 'base_salary': 500000, 'password': 'Hr-Temp-12345'}))['id']
    assert any(x['id'] == eid for x in ok(o.get('/api/employees'))['employees'])
    assert e.post(f'/api/employees/{eid}/delete', pw).status_code == 403                                           # staff cannot delete
    assert o.post(f'/api/employees/{eid}/delete', {'password': 'wrong-password-1'}).status_code == 403             # the owner's own password is required
    assert o.post('/api/employees/99999/delete', pw).status_code == 404
    ok(o.post(f'/api/employees/{eid}/delete', {**pw, 'reason': 'ترك العمل'}))
    assert eid not in [x['id'] for x in ok(o.get('/api/employees?all=1'))['employees']]                           # gone from the page, hidden ones included
    row = db(env).execute('SELECT status,phone,address,base_salary,deleted_at,user_id FROM employees WHERE id=?', (eid,)).fetchone()
    assert row[0] == 'terminated' and row[1] is None and row[2] is None and row[3] == 0 and row[4] and row[5] is None
    slug = ok(o.get('/api/me'))['slug']
    assert V['pub'].post('/api/login', {'identifier': 'hr gone person', 'password': 'Hr-Temp-12345', 'lounge': slug}).status_code == 401      # his login is erased with him
    assert o.post(f'/api/employees/{eid}/delete', pw).status_code == 400                                          # already deleted
    # deleting the login from «المستخدمون» removes his record from «الموظفون» too
    eid2 = ok(o.post('/api/employees', {'full_name': 'Hr Cascade Person', 'account_type': 'employee', 'password': 'Hr-Temp-12345'}))['id']
    uid2 = db(env).execute('SELECT user_id FROM employees WHERE id=?', (eid2,)).fetchone()[0]
    ok(o.post(f'/api/users/{uid2}/delete', pw))
    assert eid2 not in [x['id'] for x in ok(o.get('/api/employees?all=1'))['employees']]
    assert any(a['action'] == 'employee_delete' for a in ok(o.get('/api/audit?limit=30'))['log'])


# ---------------------------------------------------------------- «إغلاق» → department tickets reach each department's printer
def _listen(port=0):
    """A pretend network printer on this machine: remembers every byte it receives."""
    import socket
    import threading
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('127.0.0.1', port))
    srv.listen(1)
    got = []

    def serve():
        c, _ = srv.accept()
        buf = b''
        while True:
            chunk = c.recv(65536)
            if not chunk:
                break
            buf += chunk
        got.append(buf)
        c.close()
        srv.close()
    th = threading.Thread(target=serve, daemon=True)
    th.start()
    return srv.getsockname()[1], got, th


def _free_port():
    import socket
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_closing_a_table_sends_new_drinks_and_hookah_to_their_own_printers(env):
    pytest.importorskip('PIL')
    from ivar import printing
    o, e = V['o'], V['e']
    hc = ok(o.post('/api/categories', {'name': 'أراكيل التذاكر', 'department': 'hookah'}))['id']
    hk = ok(o.post('/api/products', {'name': 'أركيلة تفاح', 'price': 10000, 'cost': 2000, 'category_id': hc}))['id']
    bar_port, bar_got, bar_t = _listen()
    hook_port = _free_port()                                                 # nothing listens: this printer is "off"
    bar = ok(o.post('/api/printers', {'name': 'طابعة البار', 'paper': '80', 'connection': 'lan', 'ip': '127.0.0.1', 'port': bar_port, 'departments': ['mini_bar']}))['id']
    hook = ok(o.post('/api/printers', {'name': 'طابعة الأركيلة', 'paper': '58', 'connection': 'lan', 'ip': '127.0.0.1', 'port': hook_port, 'departments': ['hookah']}))['id']
    dev = ok(o.get('/api/devices'))['devices'][0]
    oid = ok(e.post(f"/api/devices/{dev['id']}/order", {}))['id']
    ok(e.post(f'/api/orders/{oid}/items', {'product_id': V['shake'], 'qty': 2, 'note': 'بدون سكر'}))
    ok(e.post(f'/api/orders/{oid}/items', {'product_id': hk, 'qty': 1}))
    r = ok(e.post(f'/api/orders/{oid}/send'))                                # an employee closes the table and answers «نعم»
    t = {x['department']: x for x in r['tickets']}
    assert set(t) == {'mini_bar', 'hookah'} and r['jobs'] == 2
    # mini bar: delivered, the printer received exactly the bitmap of this ticket
    assert t['mini_bar']['status'] == 'printed' and t['mini_bar']['printer_name'] == 'طابعة البار' and f'127.0.0.1:{bar_port}' in t['mini_bar']['detail']
    pl = t['mini_bar']['payload']
    assert pl['order'] and pl['table'] and pl['items'] == [{'name': 'شيك فينيو', 'qty': 2, 'note': 'بدون سكر'}] and pl['by']
    bar_t.join(5)
    assert bar_got and bar_got[0] == printing.ticket_bytes(pl, '80')
    # hookah: the printer is off -> failed with the reason, never "printed"
    assert t['hookah']['status'] == 'failed' and 'تعذّر' in t['hookah']['detail'] and t['hookah']['payload']['items'][0]['name'] == 'أركيلة تفاح'
    assert ok(e.post(f'/api/orders/{oid}/send'))['tickets'] == []           # nothing is sent twice
    assert e.post(f"/api/print-jobs/{t['hookah']['id']}/retry").status_code == 403                 # employees cannot manage the queue
    # the printer is switched on, the manager retries from the queue
    _, hook_got, hook_t = _listen(hook_port)
    rt = ok(o.post(f"/api/print-jobs/{t['hookah']['id']}/retry"))['ticket']
    assert rt['status'] == 'printed'
    hook_t.join(5)
    assert hook_got and hook_got[0] == printing.ticket_bytes(rt['payload'], '58')
    assert o.post(f"/api/print-jobs/{t['hookah']['id']}/retry").status_code == 400                # already printed
    jobs = {j['id']: j for j in ok(o.get('/api/print-jobs'))['jobs']}
    assert jobs[t['hookah']['id']]['printer_name'] == 'طابعة الأركيلة' and jobs[t['hookah']['id']]['detail']
    # test page from the printers screen
    bar_port2, bar_got2, bar_t2 = _listen(bar_port)
    x = ok(o.post(f'/api/printers/{bar}/test'))
    bar_t2.join(5)
    assert x['ok'] is True and bar_got2 and bar_got2[0].startswith(b'\x1b@')
    assert ok(o.post(f'/api/printers/{hook}/test'))['ok'] is False                                # that printer is off again
    assert e.post(f'/api/printers/{bar}/test').status_code == 403
    # no printer for a department / a printer that prints from the device: the ticket waits in the queue and says why
    ok(o.delete(f'/api/printers/{hook}'))
    br = ok(o.post('/api/printers', {'name': 'طابعة الجهاز', 'paper': '80', 'connection': 'browser', 'departments': ['mini_bar']}))['id']
    ok(o.delete(f'/api/printers/{bar}'))
    oid2 = ok(e.post(f"/api/devices/{dev['id']}/order", {}))['id']
    assert oid2 == oid
    ok(e.post(f'/api/orders/{oid2}/items', {'product_id': hk, 'qty': 1}))
    ok(e.post(f'/api/orders/{oid2}/items', {'product_id': V['shake'], 'qty': 1}))
    t2 = {x['department']: x for x in ok(e.post(f'/api/orders/{oid2}/send'))['tickets']}
    assert t2['hookah']['status'] == 'queued' and 'لا توجد طابعة' in t2['hookah']['detail']
    assert t2['mini_bar']['status'] == 'queued' and 'الجهاز' in t2['mini_bar']['detail']
    assert o.post(f'/api/printers/{br}/test').status_code == 400                                    # a device printer has no network test
    ok(o.delete(f'/api/printers/{br}'))
