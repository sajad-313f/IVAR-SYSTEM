import os
import re
import sqlite3
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SETUP_TOKEN = 'test-setup-token'
OWNER_PW = 'Owner-Pass-123'
DEV_PW = 'Dev-Pass-12345'


class Client:
    def __init__(self, app):
        self.c = app.test_client()
        self.csrf = None

    def req(self, method, url, **kw):
        h = kw.pop('headers', {})
        if self.csrf:
            h['X-CSRF-Token'] = self.csrf
        return getattr(self.c, method)(url, headers=h, **kw)

    def get(self, url, **kw):
        return self.req('get', url, **kw)

    def post(self, url, data=None, **kw):
        return self.req('post', url, json=data if data is not None else {}, **kw)

    def patch(self, url, data=None):
        return self.req('patch', url, json=data or {})

    def put(self, url, data=None):
        return self.req('put', url, json=data or {})

    def delete(self, url):
        return self.req('delete', url)

    def login(self, ident, pw, **extra):
        r = self.post('/api/login', {'identifier': ident, 'password': pw, **extra})
        if r.status_code == 200:
            self.csrf = r.get_json()['csrf']
        return r


@pytest.fixture(scope='session')
def env():
    d = tempfile.mkdtemp()
    os.environ['IVAR_DB'] = os.path.join(d, 't.db')
    os.environ['IVAR_UPLOADS'] = os.path.join(d, 'up')
    os.environ['IVAR_BACKUPS'] = os.path.join(d, 'bk')
    os.environ['IVAR_SETUP_TOKEN'] = SETUP_TOKEN
    os.environ['IVAR_DEV'] = '1'
    os.environ.pop('SMTP_HOST', None)
    from ivar import create_app
    app = create_app({'TESTING': True})
    return app


@pytest.fixture(scope='session')
def db_path(env):
    return env.config['DB_PATH']


SENT = []
HTML = []       # the HTML part of each mail in SENT (same index), None when the mail was text only


class FakeSMTP:
    """Stands in for the mail server so the real send_email code path is exercised."""
    def __init__(self, host, port, timeout=10):
        pass

    def starttls(self):
        pass

    def login(self, u, p):
        pass

    def send_message(self, msg):
        SENT.append((msg['To'], msg['Subject'], msg.get_body(('plain',)).get_content()))
        HTML.append(msg.get_body(('html',)).get_content() if msg.get_body(('html',)) else None)

    def quit(self):
        pass


@pytest.fixture
def smtp(monkeypatch):
    import smtplib
    monkeypatch.setenv('SMTP_HOST', 'smtp.test')
    monkeypatch.setenv('SMTP_FROM', 'ivar@example.com')
    monkeypatch.setattr(smtplib, 'SMTP', FakeSMTP)
    return SENT


def last_token(kind_hint, to=None):
    for (addr, _subj, body) in reversed(SENT):
        m = re.search(r'(?:#|/go)/' + kind_hint + r'/([A-Za-z0-9_\-]+)', body)
        if m and (to is None or addr == to):
            return m.group(1)
    raise AssertionError('no token for ' + kind_hint)


def clear_open_orders(client):
    """Test cleanup: close active game sessions, then cancel unpaid open/QR orders with the configured manager PIN."""
    rows = []
    for status in ('open', 'pending'):
        rows.extend(client.get('/api/orders?status=' + status).get_json()['orders'])
    seen = set()
    for row in rows:
        if row['id'] in seen:
            continue
        seen.add(row['id'])
        detail = client.get('/api/orders/' + str(row['id'])).get_json()['order']
        if detail.get('payments'):
            continue
        for session in detail.get('live_sessions', []):
            client.post('/api/sessions/' + str(session['id']) + '/stop')
        client.post('/api/orders/' + str(row['id']) + '/cancel',
                    {'reason': 'تنظيف طلب اختبار قبل إغلاق الصندوق', 'pin': '2468'})
