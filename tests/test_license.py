"""Activation of a sold copy: signed codes, one device, one lounge + owner, moving to another device, the vendor console.
Ordered tests sharing state; every app here has its own database, so nothing leaks into the other test files."""
import io
import json
import os
import shutil
import sqlite3
import tempfile
import zipfile

import pytest

from conftest import OWNER_PW, SETUP_TOKEN, Client

S = {}
VENUE, OWNER = 'صالة المنصور للألعاب', 'كريم عباس حسين'


def ok(r, code=200):
    assert r.status_code == code, (r.status_code, r.get_data(as_text=True)[:400])
    return r.get_json()


def make_app(d, name='t.db'):
    from ivar import create_app
    return create_app({'TESTING': True, 'DB_PATH': os.path.join(d, name), 'UPLOAD_DIR': os.path.join(d, 'up'), 'BACKUP_DIR': os.path.join(d, 'bk')})


@pytest.fixture(scope='module')
def world():
    """A vendor key pair, a vendor console, and 'machines' we can swap (the device code follows the machine)."""
    from ivar import ed25519, license
    from vendor.app import create_vendor_app
    mp = pytest.MonkeyPatch()
    d = tempfile.mkdtemp()
    pubfile = os.path.join(d, 'license_pubkey.txt')
    mp.setenv('IVAR_LICENSE_PUBKEY_FILE', pubfile)                  # nothing there yet: copies run unlocked until the key is published
    mp.setenv('IVAR_SETUP_TOKEN', SETUP_TOKEN)
    mp.setenv('IVAR_LICENSE', 'on')                                  # activation is suspended by default: these tests are about it, so switch it on
    mp.delenv('IVAR_LICENSE_PUBKEY', raising=False)
    mp.delenv('VENDOR_PASSPHRASE', raising=False)
    machine = {'id': 'machine-A-0123456789abcdef'}
    mp.setattr(license, 'machine_id', lambda: machine['id'])
    vend = create_vendor_app(os.path.join(d, 'vendor_data'))
    yield {'d': d, 'pubfile': pubfile, 'machine': machine, 'vend': vend, 'license': license, 'ed': ed25519}
    mp.undo()
    license._verified.clear()


def vclient(w):
    c = w.setdefault('vc', w['vend'].test_client())          # one browser: keeps the vendor session cookie between tests

    class V:
        def post(self, url, data=None, hdr=True):
            return c.post(url, json=data or {}, headers={'X-Vendor': '1'} if hdr else {})

        def get(self, url):
            return c.get(url)
    return V()


def device_of(w, mid):
    old = w['machine']['id']
    w['machine']['id'] = mid
    try:
        return w['license'].device_code()
    finally:
        w['machine']['id'] = old


# ------------------------------------------------------------------------------------------ crypto
def test_ed25519_matches_the_rfc_8032_vector_and_the_reference_library(world):
    ed = world['ed']
    sec = bytes.fromhex('9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60')
    assert ed.public_key(sec).hex() == 'd75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a'
    sig = ed.sign(sec, b'')
    assert sig.hex() == ('e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b')
    assert ed.verify(ed.public_key(sec), b'', sig) and not ed.verify(ed.public_key(sec), b'x', sig)
    assert not ed.verify(b'short', b'', sig) and not ed.verify(ed.public_key(sec), b'', sig[:63]) and not ed.verify(ed.public_key(sec), b'', b'\xff' * 64)
    try:
        from cryptography.hazmat.primitives import serialization as ser
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    except ImportError:
        return
    for _ in range(3):
        seed = os.urandom(32)
        k = Ed25519PrivateKey.from_private_bytes(seed)
        assert k.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw) == ed.public_key(seed)
        assert k.sign(b'ivar') == ed.sign(seed, b'ivar')


def test_codes_cannot_be_forged_or_edited(world):
    ed, L = world['ed'], world['license']
    seed = os.urandom(32)
    pub = ed.public_key(seed)
    code = L.make_code(seed, lid='L-TEST01', gen=1, dev='ABCD-1234-EF56-7890', venue=VENUE, owner=OWNER)
    p = L.read_code(code, pub)
    assert (p['venue'], p['owner'], p['gen'], p['dev']) == (VENUE, OWNER, 1, 'ABCD1234EF567890')
    assert L.read_code('  ' + code[:30] + '\n ' + code[30:] + ' ', pub)['lid'] == 'L-TEST01'               # whitespace from copying/pasting is ignored
    head, payload, sig = code.split('.')
    forged = json.loads(L.b64d(payload))
    forged['venue'] = 'صالة ثانية'
    for bad in (f"{head}.{L.b64e(L.canonical(forged))}.{sig}", code.replace(sig[:6], 'AAAAAA'), 'garbage', '', code + 'x'):
        with pytest.raises(ValueError):
            L.read_code(bad, pub)
    with pytest.raises(ValueError):                                                     # a code signed by somebody else
        L.read_code(L.make_code(os.urandom(32), lid='L-X', gen=1, dev='A' * 16, venue=VENUE, owner=OWNER), pub)


# ------------------------------------------------------------------------------------------ vendor console
def test_vendor_console_key_is_created_encrypted_and_protected(world):
    v = vclient(world)
    assert ok(v.get('/api/state'))['initialized'] is False
    assert v.post('/api/setup', {'passphrase': 'short'}).status_code == 400
    assert v.post('/api/setup', {'passphrase': 'x' * 12}, hdr=False).status_code == 403              # needs the custom header (blocks cross-site posts)
    r = ok(v.post('/api/setup', {'passphrase': 'vendor-passphrase-1'}))
    S['pub'] = bytes.fromhex(r['pub'])
    assert v.post('/api/setup', {'passphrase': 'another-one-12345'}).status_code == 409
    keyfile = os.path.join(world['vend'].config['VENDOR_DATA'], 'signing-key.json')
    raw = open(keyfile, encoding='utf-8').read()
    doc = json.loads(raw)
    assert doc['pub'] == S['pub'].hex() and 'seed' not in doc and 'vendor-passphrase-1' not in raw
    assert (os.stat(keyfile).st_mode & 0o077) == 0                                                   # only the owner of the file can read it
    # the seed can only be recovered with the passphrase
    from vendor.app import unseal
    seed = unseal(doc, 'vendor-passphrase-1')
    assert seed is not None and world['ed'].public_key(seed) == S['pub'] and unseal(doc, 'wrong-passphrase') is None
    assert unseal({**doc, 'ct': doc['ct'][:-2] + 'AA'}, 'vendor-passphrase-1') is None            # tampering is detected
    # signed-out: everything is closed
    c = world['vend'].test_client()                                                                  # a browser without the session cookie
    for path in ('/api/licenses', '/api/backup'):
        assert c.get(path).status_code == 401
    assert c.post('/api/issue', json={}, headers={'X-Vendor': '1'}).status_code == 401


def test_vendor_login_issue_move_revoke_and_signed_check(world):
    v = vclient(world)                                      # the test client keeps the session cookie from setup
    assert ok(v.get('/api/state'))['unlocked']
    ok(v.post('/api/logout'))
    assert v.get('/api/licenses').status_code == 401
    assert v.post('/api/login', {'passphrase': 'nope-nope-nope'}).status_code == 403
    ok(v.post('/api/login', {'passphrase': 'vendor-passphrase-1'}))
    S['dev_a'] = device_of(world, 'machine-A-0123456789abcdef')
    S['dev_b'] = device_of(world, 'machine-B-fedcba9876543210')
    assert S['dev_a'] != S['dev_b'] and len(S['dev_a']) == 19
    bad = {'venue': VENUE, 'owner': OWNER, 'device': S['dev_a']}
    assert v.post('/api/issue', {**bad, 'venue': 'x'}).status_code == 400 and v.post('/api/issue', {**bad, 'owner': 'اب'}).status_code == 400
    assert v.post('/api/issue', {**bad, 'device': '1234'}).status_code == 400
    r = ok(v.post('/api/issue', {**bad, 'phone': '0770 000 0000', 'note': 'اختبار'}))
    S['lid'], S['code1'] = r['lid'], r['code']
    assert r['gen'] == 1 and r['lid'].startswith('L-')
    p = world['license'].read_code(S['code1'], S['pub'])
    assert (p['venue'], p['owner'], p['dev']) == (VENUE, OWNER, S['dev_a'].replace('-', ''))
    # moving to another device: a new generation, the older one is replaced for good
    r2 = ok(v.post('/api/reissue', {'lid': S['lid'], 'device': S['dev_b'], 'release_code': 'REL-TEST'}))
    S['code2'] = r2['code']
    assert r2['gen'] == 2 and r2['code'] != S['code1']
    ls = ok(v.get('/api/licenses'))['licenses']
    assert ls[0]['lid'] == S['lid'] and ls[0]['gen'] == 2 and ls[0]['device'] == S['dev_b'] and ls[0]['status'] == 'active'
    det = ok(v.get(f"/api/licenses/{S['lid']}"))
    assert [i['gen'] for i in det['issues']] == [2, 1] and any('reissue' == e['action'] for e in det['events'])
    assert v.post('/api/reissue', {'lid': 'L-NONE00', 'device': S['dev_b']}).status_code == 404
    # the signed status answers (only a vendor session / start-up key can sign them)
    def check(gen, lid=None):
        return ok(v.post('/api/check', {'lid': lid or S['lid'], 'gen': gen}, hdr=False))
    a1, a2, a3 = check(1), check(2), check(1, 'L-NOPE00')
    assert (a1['status'], a2['status'], a3['status']) == ('replaced', 'ok', 'unknown')
    for a in (a1, a2):
        msg = world['license'].DOMAIN_STATUS + world['license'].canonical({k: a[k] for k in ('lid', 'gen', 'status', 'ts')})
        assert world['ed'].verify(S['pub'], msg, world['license'].b64d(a['sig']))
    # a license can be cancelled for good
    r3 = ok(v.post('/api/issue', {**bad, 'venue': 'صالة ثانية', 'owner': 'علي حسن جاسم', 'device': S['dev_b']}))
    assert v.post('/api/revoke', {'lid': r3['lid'], 'reason': 'x'}).status_code == 400
    ok(v.post('/api/revoke', {'lid': r3['lid'], 'reason': 'لم يسدد المبلغ'}))
    assert check(1, r3['lid'])['status'] == 'revoked'
    assert v.post('/api/reissue', {'lid': r3['lid'], 'device': S['dev_a']}).status_code == 409
    z = zipfile.ZipFile(io.BytesIO(v.get('/api/backup').data))
    assert sorted(z.namelist()) == ['signing-key.json', 'vendor.db']
    # no key in memory (everybody signed out): the public check refuses instead of guessing
    ok(v.post('/api/logout'))
    assert v.post('/api/check', {'lid': S['lid'], 'gen': 2}, hdr=False).status_code == 503
    ok(v.post('/api/login', {'passphrase': 'vendor-passphrase-1'}))


def test_publishing_the_key_is_what_locks_a_copy(world):
    L, v = world['license'], vclient(world)
    assert not L.enforced()                                                      # no key installed: development copy, unlocked
    r = ok(v.post('/api/publish-key'))
    assert os.path.exists(world['pubfile']) and S['pub'].hex() in open(world['pubfile']).read()
    assert L.enforced() and L.pubkey() == S['pub']


# ------------------------------------------------------------------------------------------ the product
def fresh_copy(world, name):
    from ivar import core
    core._hits.clear()                                          # the 15-attempts-per-10-minutes limit is real; each scenario starts with a clean counter
    app = make_app(world['d'], name)
    return app, Client(app)


def test_an_unactivated_copy_is_locked_but_shows_its_device_code(world):
    S['app'], S['c'] = fresh_copy(world, 'a.db')
    c = S['c']
    st = ok(c.get('/api/status'))
    assert st['license']['enforced'] and st['license']['state'] == 'inactive' and st['license']['device_code'] == S['dev_a'] and st['needs_setup']
    for path in ('/api/me', '/api/devices', '/api/menu/public'):
        r = c.get(path)
        assert r.status_code == 402 and r.get_json()['license_required'], path
    r = c.post('/api/setup', {'setup_token': SETUP_TOKEN, 'owner_name': OWNER, 'owner_email': 'k@example.com', 'owner_password': OWNER_PW})
    assert r.status_code == 402
    assert c.get('/').status_code == 200 and c.get('/sw.js').status_code == 200                      # the page itself loads so it can show the activation screen
    assert ok(c.get('/api/license/status'))['state'] == 'inactive'


def test_activation_rejects_wrong_codes_and_codes_for_another_device(world):
    c = S['c']
    assert c.post('/api/license/activate', {'code': 'not a code'}).status_code == 400
    assert c.post('/api/license/activate', {}).status_code == 400
    forged = world['license'].make_code(os.urandom(32), lid='L-FAKE01', gen=1, dev=S['dev_a'], venue=VENUE, owner=OWNER)
    r = c.post('/api/license/activate', {'code': forged})
    assert r.status_code == 400 and 'غير أصلي' in r.get_json()['error']
    r = c.post('/api/license/activate', {'code': S['code2']})                                       # made for machine B
    assert r.status_code == 403 and S['dev_a'] in r.get_json()['error'] and 'جهاز آخر' in r.get_json()['error']
    assert ok(c.get('/api/license/status'))['state'] == 'inactive' and c.get('/api/me').status_code == 402


def test_activation_works_once_then_setup_takes_the_lounge_and_owner_names_from_the_code(world):
    c = S['c']
    r = ok(c.post('/api/license/activate', {'code': S['code1']}))
    assert r['venue'] == VENUE and r['owner'] == OWNER
    st = ok(c.get('/api/status'))['license']
    assert st['state'] == 'active' and st['venue'] == VENUE and st['owner'] == OWNER                   # until the account exists the setup screen shows the registered names
    assert c.get('/api/me').status_code in (200, 401)                                                  # the lock is open
    # setup: whatever names the person types, the registered ones are used
    ok(c.post('/api/setup', {'setup_token': SETUP_TOKEN, 'owner_name': 'شخص آخر تماماً', 'lounge_name': 'اسم مختلف', 'owner_email': 'k@example.com', 'owner_password': OWNER_PW}))
    con = sqlite3.connect(S['app'].config['DB_PATH'])
    assert con.execute("SELECT name FROM tenants").fetchone()[0] == VENUE
    assert con.execute("SELECT full_name FROM users WHERE role='owner'").fetchone()[0] == OWNER
    con.close()
    assert 'owner' not in ok(c.get('/api/status'))['license']                                          # once the owner exists the public no longer sees the name
    o = Client(S['app'])
    assert o.login('k@example.com', OWNER_PW).status_code == 200
    S['owner'] = o
    d = ok(o.get('/api/license/status'))
    assert d['owner'] == OWNER and d['gen'] == 1 and d['lid'] == S['lid'] and d['activated_at'] and not d['online_check']       # the owner sees the full details


def test_customer_tenants_have_independent_activation_and_owner_root_stays_unlocked(world):
    from ivar.core import commit, now, run
    app, c = S['app'], S['c']
    with app.app_context():
        run('INSERT INTO tenants(name,slug,status,plan,created_at) VALUES(?,?,?,?,?)',
            (VENUE, 'second-customer', 'active', 'owner', now()))
        commit()

    # The new customer's URL has its own inactive row and must show its device code.
    st = ok(c.get('/c/second-customer/api/status'))['license']
    assert st['enforced'] and st['state'] == 'inactive' and st['device_code'] == S['dev_a']
    assert c.get('/c/second-customer/api/devices').status_code == 402

    # Activating this tenant must not replace or unlock/lock the platform owner's root state.
    ok(c.post('/c/second-customer/api/license/activate', {'code': S['code1']}))
    assert ok(c.get('/c/second-customer/api/status'))['license']['state'] == 'active'
    assert ok(c.get('/api/status'))['license']['state'] == 'active'


def test_the_code_is_remembered_and_never_asked_again_after_a_restart(world):
    app2 = make_app(world['d'], 'a.db')                                                                # a new server process on the same database
    c2 = Client(app2)
    assert ok(c2.get('/api/status'))['license']['state'] == 'active'
    assert c2.login('k@example.com', OWNER_PW).status_code == 200 and ok(c2.get('/api/devices')) is not None


def test_the_same_code_does_not_open_a_second_device(world):
    L = world['license']
    shutil.copy(S['app'].config['DB_PATH'], os.path.join(world['d'], 'clone.db'))                    # someone copies the whole database to another machine
    world['machine']['id'] = 'machine-B-fedcba9876543210'
    try:
        clone = make_app(world['d'], 'clone.db')
        cc = Client(clone)
        st = ok(cc.get('/api/status'))['license']
        assert st['state'] == 'wrong_device' and st['device_code'] == S['dev_b']
        assert cc.login('k@example.com', OWNER_PW).status_code == 402 and cc.get('/api/devices').status_code == 402
        r = cc.post('/api/license/activate', {'code': S['code1']})                                    # the old code does not work on the new machine either
        assert r.status_code == 403
        # the vendor's new code for machine B opens it; same license, generation 2
        ok(cc.post('/api/license/activate', {'code': S['code2']}))
        assert ok(cc.get('/api/status'))['license']['state'] == 'active'
        assert cc.login('k@example.com', OWNER_PW).status_code == 200
        o2 = cc
        assert ok(o2.get('/api/license/status'))['gen'] == 2
        L._verified.clear()
    finally:
        world['machine']['id'] = 'machine-A-0123456789abcdef'


def test_the_old_device_is_cancelled_when_it_reaches_the_vendor_server(world):
    """The old machine is still switched on with its generation-1 code. When it asks the vendor server it is told the code was replaced."""
    L, v = world['license'], vclient(world)

    def fetch(url, data):                                      # what the product would POST to <srv>/api/check, answered by the real vendor app
        assert url.endswith('/api/check')
        return v.post('/api/check', data, hdr=False).get_json()
    old_app = S['app']
    with old_app.app_context():
        # a code that carries the vendor server address (the vendor set it in the console before issuing)
        ok(v.post('/api/settings', {'srv': 'http://vendor.example'}))
        rr = ok(v.post('/api/reissue', {'lid': S['lid'], 'device': S['dev_a']}))               # generation 3, back on machine A, now carrying the address
        S['code3'] = rr['code']
    o = S['owner']
    assert ok(o.post('/api/license/activate', {'code': S['code3']}))['venue'] == VENUE          # the owner of the old machine enters the newest code (same device)
    assert ok(o.get('/api/license/status'))['online_check'] and ok(o.get('/api/license/status'))['gen'] == 3
    from ivar import core
    with old_app.test_request_context('/api/status'):
        # right now generation 3 is the current one: the answer is ok and the copy keeps working
        assert L.online_check(fetch)['status'] == 'ok'
        core.commit()
    ok(v.post('/api/settings', {'srv': ''}))
    rr4 = ok(v.post('/api/reissue', {'lid': S['lid'], 'device': S['dev_b']}))                  # generation 4: the customer moved to machine B
    S['code4'] = rr4['code']
    with old_app.test_request_context('/api/status'):
        # a forged "revoked" answer (signed by somebody else) must not lock the copy
        other = os.urandom(32)

        def forged(url, data):
            ans = {'lid': S['lid'], 'gen': 3, 'status': 'revoked', 'ts': '2026-01-01T00:00:00Z'}
            return {**ans, 'sig': L.b64e(world['ed'].sign(other, L.DOMAIN_STATUS + L.canonical(ans)))}
        assert L.online_check(forged)['status'] == 'offline' and L.current()['state'] == 'active'
        assert L.online_check(lambda u, d: (_ for _ in ()).throw(OSError('no internet')))['status'] == 'offline' and L.current()['state'] == 'active'    # fail-open
        core.commit()
    with old_app.test_request_context('/api/status'):
        assert L.online_check(fetch)['status'] == 'replaced'                                       # the real vendor says: replaced
        core.commit()
    assert ok(S['c'].get('/api/status'))['license']['state'] == 'revoked'
    assert S['c'].get('/api/devices').status_code == 402 and o.get('/api/devices').status_code == 402
    r = S['c'].post('/api/license/activate', {'code': S['code3']})
    assert r.status_code == 403 and 'أُلغي' in r.get_json()['error']


def test_the_owner_can_move_the_system_away_which_cancels_this_device_for_good(world):
    app, c = fresh_copy(world, 'b.db')
    ok(c.post('/api/license/activate', {'code': S['code1']}))                                         # machine A, generation 1 (fresh database)
    assert c.post('/api/setup', {'setup_token': SETUP_TOKEN, 'owner_name': 'x', 'owner_email': 'm@example.com', 'owner_password': OWNER_PW}).status_code == 200
    o = Client(app)
    assert o.login('m@example.com', OWNER_PW).status_code == 200
    emp_id = None
    assert o.post('/api/license/release', {'password': 'wrong-password', 'confirm': 'نقل'}).status_code == 403
    assert o.post('/api/license/release', {'password': OWNER_PW, 'confirm': 'لا'}).status_code == 400
    assert Client(app).post('/api/license/release', {'password': OWNER_PW, 'confirm': 'نقل'}).status_code == 401
    assert ok(o.get('/api/devices')) is not None
    r = ok(o.post('/api/license/release', {'password': OWNER_PW, 'confirm': 'نقل'}))
    assert r['release_code'].startswith('REL-' + S['lid'] + '-1-')
    st = ok(c.get('/api/status'))['license']
    assert st['state'] == 'released' and o.get('/api/devices').status_code == 402
    assert c.post('/api/license/activate', {'code': S['code1']}).status_code == 403                  # the old code is dead on this device
    assert 'نُقل' in c.post('/api/license/activate', {'code': S['code1']}).get_json()['error']
    ok(c.post('/api/license/activate', {'code': S['code3']}))                                         # a newer code for this same device works
    assert o.login('m@example.com', OWNER_PW).status_code == 200 and o.get('/api/license/status').get_json()['gen'] == 3
    con = sqlite3.connect(app.config['DB_PATH'])
    assert con.execute("SELECT COUNT(*) FROM audit_log WHERE action='license_release'").fetchone()[0] == 1
    con.close()


def test_a_copy_that_already_holds_data_only_accepts_a_code_for_the_same_lounge_and_owner(world):
    L, v = world['license'], vclient(world)
    # a lounge that was running before it got a lock: its names are already in the database
    os.environ.pop('IVAR_LICENSE_PUBKEY_FILE', None)
    os.environ['IVAR_LICENSE_PUBKEY_FILE'] = os.path.join(world['d'], 'nokey.txt')                       # not enforced while it is being set up
    app, c = fresh_copy(world, 'c.db')
    ok(c.post('/api/setup', {'setup_token': SETUP_TOKEN, 'lounge_name': 'نادي  الأبطال', 'owner_name': 'عَلي حسن جاسم', 'owner_email': 'w@example.com', 'owner_password': OWNER_PW}))
    os.environ['IVAR_LICENSE_PUBKEY_FILE'] = world['pubfile']
    assert ok(c.get('/api/status'))['license']['state'] == 'inactive'
    mine = world['license'].device_code()
    wrong_venue = ok(v.post('/api/issue', {'venue': 'نادي المتميزين', 'owner': 'علي حسن جاسم', 'device': mine}))['code']
    wrong_owner = ok(v.post('/api/issue', {'venue': 'نادي الأبطال', 'owner': 'سعد حسن جاسم', 'device': mine}))['code']
    for code in (wrong_venue, wrong_owner):
        r = c.post('/api/license/activate', {'code': code})
        assert r.status_code == 403 and 'لا يطابق' in r.get_json()['error']
    good = ok(v.post('/api/issue', {'venue': 'نادي الأبطال', 'owner': 'علي حسن جاسم', 'device': mine}))['code']          # same names (spacing and diacritics don't matter)
    ok(c.post('/api/license/activate', {'code': good}))
    o = Client(app)
    assert o.login('w@example.com', OWNER_PW).status_code == 200
    con = sqlite3.connect(app.config['DB_PATH'])
    assert con.execute("SELECT COUNT(*) FROM audit_log WHERE action='license_activate'").fetchone()[0] == 1
    con.close()


def test_a_broken_key_file_locks_instead_of_unlocking(world, tmp_path):
    bad = tmp_path / 'broken.txt'
    bad.write_text('not-a-key')
    old = os.environ['IVAR_LICENSE_PUBKEY_FILE']
    os.environ['IVAR_LICENSE_PUBKEY_FILE'] = str(bad)
    try:
        app, c = fresh_copy(world, 'd.db')
        assert ok(c.get('/api/status'))['license']['enforced'] and c.get('/api/devices').status_code == 402
        assert c.post('/api/license/activate', {'code': S['code1']}).status_code == 409
    finally:
        os.environ['IVAR_LICENSE_PUBKEY_FILE'] = old


def test_guessing_activation_codes_is_rate_limited(world):
    app, c = fresh_copy(world, 'e.db')
    codes = [c.post('/api/license/activate', {'code': 'IVAR1.x.y'}).status_code for _ in range(16)]
    assert codes[:15] == [400] * 15 and codes[15] == 429


def test_activation_is_suspended_by_default_even_when_a_key_is_installed(world, monkeypatch):
    """The owner paused the feature: a copy holding the vendor key still runs without a code; switching it on locks it again."""
    L = world['license']
    monkeypatch.setenv('IVAR_LICENSE_PUBKEY', '11' * 32)
    monkeypatch.delenv('IVAR_LICENSE')
    assert L.suspended() and not L.enforced()
    st = L.summary()
    assert st['enforced'] is False and st['active'] is True and st['suspended'] is True and 'موقوفة' in st['message']
    monkeypatch.setenv('IVAR_LICENSE', 'on')
    assert not L.suspended() and L.enforced()
    monkeypatch.setenv('IVAR_LICENSE', 'off')
    assert L.suspended() and not L.enforced()
