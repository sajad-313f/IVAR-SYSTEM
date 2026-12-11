"""White label + per-customer features carried INSIDE the signed activation code, and update codes.
A sold copy shows the system name written in its code and has only the modules listed in it; a newer code for the same device
(a higher update number) changes both without moving the device. The owner's own system (no code) never changes.
Ordered tests sharing state; the copy has its own database."""
import os
import re
import sqlite3
import tempfile

import pytest

from conftest import OWNER_PW, SETUP_TOKEN, Client

S = {}
VENUE, OWNER = 'مقهى النجوم للألعاب', 'أحمد كاظم علي'
BRAND = 'نجوم جيمنج'


def ok(r, code=200):
    assert r.status_code == code, (r.status_code, r.get_data(as_text=True)[:400])
    return r.get_json()


@pytest.fixture(scope='module')
def world():
    from ivar import create_app, license
    from vendor.app import create_vendor_app
    mp = pytest.MonkeyPatch()
    d = tempfile.mkdtemp()
    mp.setenv('IVAR_LICENSE_PUBKEY_FILE', os.path.join(d, 'license_pubkey.txt'))
    mp.setenv('IVAR_SETUP_TOKEN', SETUP_TOKEN)
    mp.setenv('IVAR_LICENSE', 'on')
    mp.delenv('IVAR_LICENSE_PUBKEY', raising=False)
    mp.delenv('VENDOR_PASSPHRASE', raising=False)
    mp.setattr(license, 'machine_id', lambda: 'branding-machine-0123456789')
    vend = create_vendor_app(os.path.join(d, 'vendor_data'))
    vc = vend.test_client()

    class V:
        def post(self, url, data=None):
            return vc.post(url, json=data or {}, headers={'X-Vendor': '1'})

        def get(self, url):
            return vc.get(url)
    v = V()
    ok(v.post('/api/setup', {'passphrase': 'vendor-passphrase-2'}))
    ok(v.post('/api/publish-key'))
    yield {'d': d, 'v': v, 'license': license, 'create_app': create_app, 'mp': mp}
    mp.undo()
    license._verified.clear()


def app_at(w, name):
    from ivar import core
    core._hits.clear()
    app = w['create_app']({'TESTING': True, 'DB_PATH': os.path.join(w['d'], name), 'UPLOAD_DIR': os.path.join(w['d'], 'up'), 'BACKUP_DIR': os.path.join(w['d'], 'bk')})
    return app, Client(app)


def perm_modules(o):
    u = ok(o.get('/api/me'))['user']
    return set((u.get('perms') or {}).keys())


# ------------------------------------------------------------------------------------------ the code itself
def test_a_code_carries_name_features_and_update_number_and_cannot_be_edited(world):
    L, v = world['license'], world['v']
    st = ok(v.get('/api/state'))
    assert st['catalog']['sessions'] and st['always_on'] == ['license'] and st['default_brand'] == 'IVAR GAMING'
    dev = L.device_code()
    r = ok(v.post('/api/issue', {'venue': VENUE, 'owner': OWNER, 'device': dev, 'brand': f'  {BRAND}  ', 'features': ['sessions', 'pos', 'devices']}))
    S['lid'], S['code1'], S['pub'] = r['lid'], r['code'], L.pubkey()
    assert r['brand'] == BRAND and r['rev'] == 0
    p = L.read_code(S['code1'], S['pub'])
    assert p['brand'] == BRAND and p['feat'] == ['devices', 'license', 'pos', 'sessions'] and 'rev' not in p
    # editing the name or the features inside the code breaks the signature
    import base64
    import json
    head, body_b64, sig = S['code1'].split('.')
    raw = json.loads(L.b64d(body_b64))
    for edit in ({'brand': 'اسم مسروق'}, {'feat': sorted(__import__('ivar').core.MODULES)}, {'rev': 5}):
        forged = L.canonical({**raw, **edit})
        with pytest.raises(ValueError, match='signature'):
            L.read_code(f'{head}.{L.b64e(forged)}.{sig}', S['pub'])
    # the vendor refuses unknown features and too-long names; make_code refuses them too
    assert v.post('/api/issue', {'venue': VENUE, 'owner': OWNER, 'device': dev, 'features': ['sessions', 'no-such-module']}).status_code == 400
    assert v.post('/api/issue', {'venue': VENUE, 'owner': OWNER, 'device': dev, 'brand': 'ا' * 41}).status_code == 400
    with pytest.raises(ValueError):
        L.make_code(os.urandom(32), lid='L-X', gen=1, dev=dev, venue=VENUE, owner=OWNER, features=['nope'])
    # When no separate brand is supplied, the lounge name becomes the signed system name; no feature list still means every module.
    plain = ok(v.post('/api/issue', {'venue': 'صالة عادية', 'owner': 'سالم حسن جاسم', 'device': dev}))
    pp = L.read_code(plain['code'], S['pub'])
    plain_row = next(x for x in ok(v.get('/api/licenses'))['licenses'] if x['venue'] == 'صالة عادية')
    assert plain_row['brand'] == 'صالة عادية'
    assert pp['brand'] == 'صالة عادية' and 'feat' not in pp and 'rev' not in pp and plain['brand'] == 'صالة عادية'


# ------------------------------------------------------------------------------------------ the customer's copy
def test_the_activated_copy_shows_its_own_name_everywhere(world):
    S['app'], S['c'] = app_at(world, 'cust.db')
    c = S['c']
    assert ok(c.get('/api/status'))['license']['brand'] == 'IVAR GAMING'                 # before a code: the neutral default
    r = ok(c.post('/api/license/activate', {'code': S['code1']}))
    assert not r.get('updated')
    assert ok(c.get('/api/status'))['license']['brand'] == BRAND
    page = c.get('/').get_data(as_text=True)
    assert f'<title>{BRAND}</title>' in page and f'content="{BRAND}"' in page and 'IVAR GAMING' not in re.search(r'<title>.*?</title>', page).group(0)
    m = c.get('/manifest.webmanifest')
    assert m.mimetype == 'application/manifest+json' and m.get_json()['name'] == BRAND and m.get_json()['short_name'] == BRAND
    ok(c.post('/api/setup', {'setup_token': SETUP_TOKEN, 'owner_email': 'a@example.com', 'owner_name': OWNER, 'owner_password': OWNER_PW}))
    o = Client(S['app'])
    assert o.login('a@example.com', OWNER_PW).status_code == 200
    S['o'] = o


def test_only_the_modules_in_the_code_exist_for_this_customer_even_for_the_owner(world):
    o = S['o']
    assert perm_modules(o) == {'sessions', 'pos', 'devices', 'license'}
    assert o.get('/api/devices').status_code == 200                                      # included
    assert o.get('/api/employees').status_code == 403                                    # not included: refused by the server, not only hidden
    assert o.get('/api/license/status').status_code == 200                               # the licence page is always there (that is where an update code is typed)
    assert ok(o.get('/api/status'))['license']['restricted'] is True                      # tells the page to hide the rest of the menu, even for the owner
    assert o.get('/api/platform/tenants').status_code == 403                              # the vendor's customer-management area is not part of a sold copy


def test_an_update_code_for_the_same_device_changes_name_and_features(world):
    v, c, o = world['v'], S['c'], S['o']
    r = ok(v.post('/api/update', {'lid': S['lid'], 'features': ['sessions', 'pos', 'devices', 'employees'], 'brand': 'نجوم'}))
    S['code_up1'] = r['code']
    assert r['rev'] == 1 and r['update'] and r['gen'] == 1
    p = world['license'].read_code(S['code_up1'], S['pub'])
    assert p['rev'] == 1 and p['brand'] == 'نجوم' and p['gen'] == 1 and p['lid'] == S['lid']
    # the customer renamed his lounge in the meantime: an update is identified by its licence number, so it still works
    con = sqlite3.connect(S['app'].config['DB_PATH'])                                   # (this customer has no «settings» module, so rename the way the settings page would)
    con.execute("UPDATE tenants SET name='اسم جديد للصالة'")
    con.commit()
    con.close()
    r = ok(c.post('/api/license/activate', {'code': S['code_up1']}))
    assert r['updated'] and r['brand'] == 'نجوم'
    assert ok(c.get('/api/status'))['license']['brand'] == 'نجوم'
    assert perm_modules(o) == {'sessions', 'pos', 'devices', 'employees', 'license'}
    assert o.get('/api/employees').status_code == 200
    det = ok(o.get('/api/license/status'))
    assert det['rev'] == 1 and det['gen'] == 1 and 'employees' in det['features']
    # an older code can never replace a newer one
    r = c.post('/api/license/activate', {'code': S['code1']})
    assert r.status_code == 409 and 'أحدث' in r.get_json()['error']
    assert ok(c.get('/api/status'))['license']['brand'] == 'نجوم'


def test_removing_a_feature_and_giving_every_feature(world):
    v, c, o = world['v'], S['c'], S['o']
    r = ok(v.post('/api/update', {'lid': S['lid'], 'features': ['sessions', 'license']}))
    ok(c.post('/api/license/activate', {'code': r['code']}))
    assert perm_modules(o) == {'sessions', 'license'} and o.get('/api/devices').status_code == 403 and r['rev'] == 2
    # features: null = every module, including the ones added to the system later
    r = ok(v.post('/api/update', {'lid': S['lid'], 'features': None}))
    ok(c.post('/api/license/activate', {'code': r['code']}))
    from ivar.core import MODULES
    assert perm_modules(o) >= {'sessions', 'pos', 'devices', 'employees', 'license'} and r['rev'] == 3
    assert ok(o.get('/api/license/status'))['features'] is None
    S['code_up3'] = r['code']


def test_the_vendor_console_lists_the_name_and_features_and_the_newest_code(world):
    v = world['v']
    row = [x for x in ok(v.get('/api/licenses'))['licenses'] if x['lid'] == S['lid']][0]
    assert row['brand'] == 'نجوم' and row['features'] is None and row['code'] == S['code_up3'] and row['gen'] == 1
    det = ok(v.get(f"/api/licenses/{S['lid']}"))
    assert det['current_code'] == S['code_up3'] and [u['rev'] for u in det['updates']] == [3, 2, 1] and any(e['action'] == 'update' for e in det['events'])
    assert v.post('/api/update', {'lid': 'L-NONE00', 'brand': 'x'}).status_code == 404
    assert v.post('/api/update', {'lid': S['lid'], 'features': ['nope']}).status_code == 400


def test_moving_to_a_new_device_keeps_the_name_and_features(world):
    L, v = world['license'], world['v']
    ok(v.post('/api/update', {'lid': S['lid'], 'features': ['sessions', 'pos', 'license']}))
    dev_b = '0123-4567-89AB-CDEF'
    r = ok(v.post('/api/reissue', {'lid': S['lid'], 'device': dev_b}))
    p = L.read_code(r['code'], S['pub'])
    assert r['gen'] == 2 and p['brand'] == 'نجوم' and p['feat'] == ['license', 'pos', 'sessions'] and p['rev'] == 4


def test_an_old_vendor_database_gets_the_new_columns_without_losing_data(world, tmp_path):
    from vendor.app import create_vendor_app
    d = tmp_path / 'vd'
    d.mkdir()
    con = sqlite3.connect(d / 'vendor.db')
    con.executescript("""CREATE TABLE licenses(lid TEXT PRIMARY KEY, venue TEXT NOT NULL, owner TEXT NOT NULL, phone TEXT, note TEXT,
      status TEXT NOT NULL DEFAULT 'active', revoked_at TEXT, revoked_reason TEXT, created_at TEXT NOT NULL);
      CREATE TABLE issues(id INTEGER PRIMARY KEY, lid TEXT NOT NULL, gen INTEGER NOT NULL, device TEXT NOT NULL, code TEXT NOT NULL,
      issued_at TEXT NOT NULL, UNIQUE(lid, gen));
      INSERT INTO licenses(lid,venue,owner,created_at) VALUES('L-OLD001','صالة قديمة','مالك قديم الاسم','2026-01-01T00:00:00Z');
      INSERT INTO issues(lid,gen,device,code,issued_at) VALUES('L-OLD001',1,'0123456789ABCDEF','IVAR1.old.code','2026-01-01T00:00:00Z');""")
    con.commit()
    con.close()
    vend = create_vendor_app(str(d))
    c = vend.test_client()
    ok(c.post('/api/setup', json={'passphrase': 'vendor-passphrase-3'}, headers={'X-Vendor': '1'}))
    rows = ok(c.get('/api/licenses'))['licenses']                                           # opens the database: the migration runs here
    assert rows[0]['lid'] == 'L-OLD001' and rows[0]['venue'] == 'صالة قديمة' and rows[0]['brand'] == 'صالة قديمة' and rows[0]['features'] is None and rows[0]['code'] == 'IVAR1.old.code'
    r = ok(c.post('/api/update', json={'lid': 'L-OLD001', 'brand': 'اسم', 'features': ['sessions']}, headers={'X-Vendor': '1'}))
    assert r['rev'] == 1


# ------------------------------------------------------------------------------------------ the owner's own system is untouched
def test_the_owners_own_system_has_no_code_so_nothing_changes(world, monkeypatch):
    # (a) no key installed at all
    monkeypatch.setenv('IVAR_LICENSE_PUBKEY_FILE', os.path.join(world['d'], 'does-not-exist.txt'))
    app, c = app_at(world, 'own.db')
    st = ok(c.get('/api/status'))['license']
    assert not st['enforced'] and st['brand'] == 'IVAR GAMING'
    assert 'IVAR GAMING' in c.get('/').get_data(as_text=True) and c.get('/manifest.webmanifest').get_json()['name'] == 'IVAR GAMING'
    # (b) the key is installed but activation is suspended (the default): still the plain system
    monkeypatch.setenv('IVAR_LICENSE_PUBKEY_FILE', os.path.join(world['d'], 'license_pubkey.txt'))
    monkeypatch.delenv('IVAR_LICENSE')
    app2, c2 = app_at(world, 'own2.db')
    st2 = ok(c2.get('/api/status'))['license']
    assert st2['suspended'] and not st2['enforced'] and st2['brand'] == 'IVAR GAMING'
    with app2.app_context():
        assert world['license'].disabled_features() == set() and world['license'].brand() == 'IVAR GAMING'
