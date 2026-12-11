"""«لوحة التحكم»: Gmail from the panel, customer invitation -> password -> welcome email, announcements, owner-only access.
Ordered tests sharing one app with its own database; a fake mail server stands in for Gmail (real Gmail is never contacted)."""
import os
import smtplib
import stat
import tempfile

import pytest

import conftest
from conftest import FakeSMTP, SETUP_TOKEN, Client

S = {}
GMAIL, APP_PW = 'ivar.sender@gmail.com', 'abcd efgh ijkl mnop'


def ok(r, code=200):
    assert r.status_code == code, (r.status_code, r.get_data(as_text=True)[:400])
    return r.get_json()


@pytest.fixture(scope='module')
def world():
    from ivar import core, create_app
    mp = pytest.MonkeyPatch()
    d = tempfile.mkdtemp()
    mp.setenv('IVAR_SETUP_TOKEN', SETUP_TOKEN)
    mp.setenv('IVAR_BASE_URL', 'https://ivar.example')
    mp.delenv('SMTP_HOST', raising=False)
    mp.delenv('IVAR_LICENSE', raising=False)
    mp.setattr(smtplib, 'SMTP', FakeSMTP)
    core._hits.clear()
    app = create_app({'TESTING': True, 'DB_PATH': os.path.join(d, 't.db'), 'UPLOAD_DIR': os.path.join(d, 'up'), 'BACKUP_DIR': os.path.join(d, 'bk')})
    yield {'app': app, 'd': d}
    mp.undo()


def sent_to(addr):
    return [m for m in conftest.SENT if m[0] == addr]


def test_a_setup_and_access(world):
    app = world['app']
    ok(Client(app).post('/api/setup', {'setup_token': SETUP_TOKEN, 'owner_email': 'dev@example.com', 'owner_name': 'سجاد علي', 'owner_password': 'Owner-Pass-123'}))
    dev = Client(app)
    ok(dev.login('dev@example.com', 'Owner-Pass-123'))
    S['dev'] = dev
    anon = Client(app)
    for method, url in (('get', '/api/platform/control/mail'), ('put', '/api/platform/control/mail'), ('post', '/api/platform/control/announce'),
                        ('post', '/api/platform/control/message'), ('post', '/api/platform/control/mail/test')):
        assert getattr(anon, method)(url).status_code == 401, url
    m = ok(dev.get('/api/platform/control/mail'))
    assert m['configured'] is False and m['customers'] == [] and m['company'] == 'IVAR TECHNOLOGIES' and m['welcome_enabled'] is True


def test_b_without_mail_everything_says_so_honestly(world):
    dev = S['dev']
    t = ok(dev.post('/api/platform/tenants', {'name': 'صالة كاف', 'slug': 'cave', 'owner_email': 'cave@example.com', 'owner_name': 'علي كاظم'}))
    S['tid'] = t['id']
    assert t['setup_link'] is None and not sent_to('cave@example.com')       # creating a hall emails nobody: the invitation goes out at delivery
    d = ok(dev.post(f'/api/platform/tenants/{t["id"]}/delivery'))
    assert d['email_sent'] is False and 'Gmail' in d['email_note']
    assert dev.post('/api/platform/control/announce', {'audience': 'all', 'subject': 'اعلان', 'message': 'نص الاعلان'}).status_code == 409
    r = ok(dev.post('/api/platform/control/mail/test', {'to': 'me@example.com'}))
    assert r['sent'] is False and r['code'] == 'not_configured'
    assert d['setup_link']                     # no mail -> the link is handed to the developer, never silently lost


def test_c_gmail_is_saved_privately(world):
    dev = S['dev']
    assert dev.put('/api/platform/control/mail', {'user': GMAIL}).status_code == 400            # a new account needs its app password
    assert dev.put('/api/platform/control/mail', {'user': 'not-an-email', 'password': APP_PW}).status_code == 400
    ok(dev.put('/api/platform/control/mail', {'user': GMAIL, 'password': APP_PW, 'company': 'IVAR TECHNOLOGIES', 'welcome_enabled': True,
                                              'notify_enabled': True, 'notify_email': 'owner.private@example.com'}))
    path = os.path.join(world['d'], 'mail_config.json')
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    raw = open(path, encoding='utf-8').read()
    assert 'abcdefghijklmnop' in raw                                                           # spaces removed from the app password
    m = dev.get('/api/platform/control/mail')
    text = m.get_data(as_text=True)
    assert 'abcdefghijklmnop' not in text and APP_PW not in text and 'password' not in m.get_json()
    j = m.get_json()
    assert j['configured'] and j['source'] == 'panel' and j['account'] == GMAIL and j['has_password'] is True and j['notify_email'] == 'owner.private@example.com'
    # saving again without a password keeps the stored one
    ok(dev.put('/api/platform/control/mail', {'user': GMAIL, 'company': 'IVAR TECHNOLOGIES', 'welcome_enabled': True}))
    assert 'abcdefghijklmnop' in open(path, encoding='utf-8').read()


def test_d_test_mail_goes_through_the_mail_layer(world):
    dev = S['dev']
    r = ok(dev.post('/api/platform/control/mail/test', {'to': 'me@example.com'}))
    assert r['sent'] is True
    m = sent_to('me@example.com')[-1]
    assert 'IVAR TECHNOLOGIES' in m[1] and 'رسالة تجريبية' in m[1]
    w = ok(dev.post('/api/platform/control/mail/test', {'to': 'me@example.com', 'which': 'welcome'}))
    assert w['sent'] is True and 'أهلاً وسهلاً بك في عائلة IVAR GAMING' in sent_to('me@example.com')[-1][2]


def test_e_invitation_then_password_then_welcome(world):
    dev, app = S['dev'], world['app']
    d = ok(dev.post(f'/api/platform/tenants/{S["tid"]}/delivery'))
    assert d['email_sent'] is True and d['email_note'] is None
    inv = sent_to('cave@example.com')[-1]
    assert 'إنشاء حسابك' in inv[1] and '/go/owner-setup/' in inv[2] and 'IVAR TECHNOLOGIES | SUPPORT' in inv[2]
    tok = conftest.last_token('owner-setup', 'cave@example.com')
    before = len(sent_to('cave@example.com'))
    o = Client(app)
    ok(o.post('/api/account/owner-setup', {'token': tok, 'new_password': 'Cave-Pass-12345'}))
    welcome = sent_to('cave@example.com')[before:]
    assert len(welcome) == 1
    subject, text = welcome[0][1], welcome[0][2]
    assert 'أهلاً بك في عائلة IVAR GAMING' in subject
    assert 'أهلاً علي كاظم' in text and 'أهلاً وسهلاً بك في عائلة IVAR GAMING' in text and 'https://ivar.example/c/cave/' in text
    assert 'Cave-Pass-12345' not in text                                  # the password is never emailed
    assert 'IVAR TECHNOLOGIES | SUPPORT' in text
    html = conftest.HTML[conftest.SENT.index(welcome[0])]
    assert html and 'dir="rtl"' in html and 'فتح النظام والدخول' in html
    note = sent_to('owner.private@example.com')
    assert note and 'فعّل حسابه' in note[-1][1]
    ok(o.login('cave@example.com', 'Cave-Pass-12345'))
    # a later password reset does not send the welcome again
    from ivar.core import make_token
    with app.app_context():
        from ivar import core
        uid = core.qone("SELECT id FROM users WHERE email='cave@example.com'")['id']
    ok(Client(app).post('/api/password/forgot', {'email': 'cave@example.com'}))
    tok2 = conftest.last_token('reset', 'cave@example.com')
    n = len(sent_to('cave@example.com'))
    ok(Client(app).post('/api/password/reset', {'token': tok2, 'new_password': 'Cave-Pass-67890!'}))
    assert len(sent_to('cave@example.com')) == n
    S['cave'] = o


def test_f_welcome_can_be_switched_off_and_edited(world):
    dev, app = S['dev'], world['app']
    ok(dev.put('/api/platform/control/mail', {'user': GMAIL, 'company': 'شركة آيفار', 'welcome_enabled': True,
                                              'welcome_text': 'مرحباً {name} في {lounge}، معك {system}.'}))
    t = ok(dev.post('/api/platform/tenants', {'name': 'صالة ثانية', 'slug': 'second', 'owner_email': 'two@example.com', 'owner_name': 'حسن جاسم'}))
    ok(dev.post(f'/api/platform/tenants/{t["id"]}/delivery'))
    tok = conftest.last_token('owner-setup', 'two@example.com')
    ok(Client(app).post('/api/account/owner-setup', {'token': tok, 'new_password': 'Second-Pass-12345'}))
    w = sent_to('two@example.com')[-1]
    assert 'مرحباً حسن جاسم في صالة ثانية، معك IVAR GAMING.' in w[2] and 'شركة آيفار | SUPPORT' in w[2]
    ok(dev.put('/api/platform/control/mail', {'user': GMAIL, 'welcome_enabled': False}))
    t3 = ok(dev.post('/api/platform/tenants', {'name': 'صالة ثالثة', 'slug': 'third', 'owner_email': 'three@example.com', 'owner_name': 'كرار عباس'}))
    ok(dev.post(f'/api/platform/tenants/{t3["id"]}/delivery'))
    tok = conftest.last_token('owner-setup', 'three@example.com')
    ok(Client(app).post('/api/account/owner-setup', {'token': tok, 'new_password': 'Third-Pass-12345'}))
    assert len(sent_to('three@example.com')) == 1                         # only the invitation
    ok(dev.put('/api/platform/control/mail', {'user': GMAIL, 'welcome_enabled': True}))


def test_g_announcement_and_private_message(world):
    dev = S['dev']
    assert dev.post('/api/platform/control/announce', {'audience': 'all', 'subject': 'x', 'message': 'نص'}).status_code == 400
    r = ok(dev.post('/api/platform/control/announce', {'audience': 'all', 'subject': 'تحديث جديد', 'message': 'أضفنا ميزة جديدة.\nسطر ثاني <b>مهم</b>'}))
    assert r['sent'] == r['total'] == 3 and r['failed'] == 0
    last = sent_to('cave@example.com')[-1]
    assert 'تحديث جديد' in last[1] and 'أهلاً علي كاظم' in last[2]
    html = conftest.HTML[conftest.SENT.index(last)]
    assert '&lt;b&gt;مهم&lt;/b&gt;' in html and '<b>مهم</b>' not in html          # customer-facing text is escaped
    r = ok(dev.post('/api/platform/control/announce', {'audience': 'selected', 'ids': [S['tid']], 'subject': 'للكاف فقط', 'message': 'رسالة'}))
    assert r['total'] == 1
    n = len(sent_to('two@example.com'))
    ok(dev.post('/api/platform/control/message', {'tenant_id': S['tid'], 'subject': 'خاص', 'message': 'رسالة خاصة'}))
    assert len(sent_to('two@example.com')) == n
    assert dev.post('/api/platform/control/message', {'tenant_id': 99999, 'subject': 'خاص', 'message': 'رسالة'}).status_code == 404


def test_h_customers_cannot_use_the_panel(world):
    c = Client(world['app'])
    ok(c.login('cave@example.com', 'Cave-Pass-67890!'))          # the earlier reset ended the old session
    for method, url in (('get', '/api/platform/control/mail'), ('put', '/api/platform/control/mail'), ('post', '/api/platform/control/announce')):
        assert getattr(c, method)(url).status_code == 403, url


def test_i_bad_gmail_login_is_explained(world, monkeypatch):
    class Reject(FakeSMTP):
        def login(self, u, p):
            raise smtplib.SMTPAuthenticationError(535, b'5.7.8 bad credentials')
    monkeypatch.setattr(smtplib, 'SMTP', Reject)
    r = ok(S['dev'].post('/api/platform/control/mail/test', {'to': 'me@example.com'}))
    assert r['sent'] is False and r['code'] == 'auth' and 'App Password' in r['message']
    assert APP_PW not in str(r) and 'abcdefghijklmnop' not in str(r)
    a = ok(S['dev'].post('/api/platform/control/announce', {'audience': 'all', 'subject': 'تجربة', 'message': 'رسالة'}))
    assert a['sent'] == 0 and a['failed'] == 1 and a['message']             # stops after the first failure instead of failing for everyone


def test_j_password_never_in_audit_or_forgotten_on_request(world):
    from ivar import core
    with world['app'].app_context():
        rows = core.qall("SELECT new_json FROM audit_log WHERE action LIKE 'control_%'")
    assert rows and not any('abcdefghijklmnop' in (r['new_json'] or '') for r in rows)
    ok(S['dev'].delete('/api/platform/control/mail/credentials'))
    m = ok(S['dev'].get('/api/platform/control/mail'))
    assert m['configured'] is False and 'abcdefghijklmnop' not in open(os.path.join(world['d'], 'mail_config.json'), encoding='utf-8').read()


def test_k_environment_mail_still_wins(world, monkeypatch):
    monkeypatch.setenv('SMTP_HOST', 'smtp.test')
    monkeypatch.setenv('SMTP_FROM', 'ivar@example.com')
    m = ok(S['dev'].get('/api/platform/control/mail'))
    assert m['configured'] and m['source'] == 'env'


def test_l_a_sold_copy_has_no_control_panel(world, monkeypatch):
    from ivar import create_app
    monkeypatch.setenv('IVAR_LICENSE', 'on')
    monkeypatch.setenv('IVAR_LICENSE_PUBKEY', '11' * 32)
    # the developer's own system also holds the public key, but it hosts customer halls: the panel keeps working there
    from ivar import license as lic
    with world['app'].app_context():
        assert lic.enforced() is True and lic.sold_copy() is False
    # a copy sold to a customer: public key, no signing key, no customer halls -> every control-panel call is refused
    d = tempfile.mkdtemp()
    monkeypatch.setenv('VENDOR_DATA', os.path.join(d, 'no-vendor'))
    app = create_app({'TESTING': True, 'DB_PATH': os.path.join(d, 's.db'), 'UPLOAD_DIR': os.path.join(d, 'up'), 'BACKUP_DIR': os.path.join(d, 'bk')})
    from ivar import license
    with app.app_context():
        assert license.sold_copy() is True
    monkeypatch.setenv('IVAR_LICENSE', 'off')       # (the activation screen is not what is tested here)
    ok(Client(app).post('/api/setup', {'setup_token': SETUP_TOKEN, 'owner_email': 'cust@example.com', 'owner_name': 'علي كاظم', 'owner_password': 'Owner-Pass-123'}))
    c = Client(app)
    ok(c.login('cust@example.com', 'Owner-Pass-123'))
    monkeypatch.setenv('IVAR_LICENSE', 'on')
    for method, url in (('get', '/api/platform/control/mail'), ('post', '/api/platform/control/announce'), ('post', '/api/platform/control/message')):
        assert getattr(c, method)(url, *( [{'audience': 'all', 'subject': 'x', 'message': 'y'}] if method == 'post' else [])).status_code in (402, 403), url


def test_m_the_vendor_key_marks_the_developers_own_copy(world, monkeypatch):
    from ivar import license
    d = tempfile.mkdtemp()
    open(os.path.join(d, 'signing-key.json'), 'w').write('{}')
    monkeypatch.setenv('IVAR_LICENSE', 'on')
    monkeypatch.setenv('IVAR_LICENSE_PUBKEY', '11' * 32)
    monkeypatch.setenv('VENDOR_DATA', d)
    with world['app'].app_context():
        assert license.sold_copy() is False
