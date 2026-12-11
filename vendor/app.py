"""IVAR vendor console (Flask). See vendor/__init__.py."""
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import time
import zipfile
from datetime import datetime, timezone

from flask import Flask, g, jsonify, make_response, request, send_file, send_from_directory

from ivar import ed25519
from ivar import license as lic
from ivar.core import MODULES

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
KDF = {'n': 2 ** 15, 'r': 8, 'p': 1}
SESSION_SECONDS = 30 * 60


class VErr(Exception):
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.msg, self.status = msg, status


def utc():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


# ---------------------------------------------------------------- the private key, encrypted with the vendor's passphrase
def _keys(passphrase, salt, kdf):
    k = hashlib.scrypt(passphrase.encode(), salt=salt, n=kdf['n'], r=kdf['r'], p=kdf['p'], dklen=64, maxmem=128 * 1024 * 1024)
    return k[:32], k[32:]


def seal(seed, passphrase):
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(16)
    ek, mk = _keys(passphrase, salt, KDF)
    pad = hmac.new(ek, b'pad' + nonce, hashlib.sha256).digest()
    ct = bytes(a ^ b for a, b in zip(seed, pad))
    tag = hmac.new(mk, b'IVAR-VENDOR-KEY' + salt + nonce + ct, hashlib.sha256).digest()
    return {'v': 1, 'kdf': 'scrypt', **KDF, 'salt': lic.b64e(salt), 'nonce': lic.b64e(nonce), 'ct': lic.b64e(ct), 'tag': lic.b64e(tag),
            'pub': ed25519.public_key(seed).hex()}


def unseal(doc, passphrase):
    salt, nonce, ct, tag = (lic.b64d(doc[k]) for k in ('salt', 'nonce', 'ct', 'tag'))
    ek, mk = _keys(passphrase, salt, doc)
    if not hmac.compare_digest(tag, hmac.new(mk, b'IVAR-VENDOR-KEY' + salt + nonce + ct, hashlib.sha256).digest()):
        return None
    pad = hmac.new(ek, b'pad' + nonce, hashlib.sha256).digest()
    return bytes(a ^ b for a, b in zip(ct, pad))


SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS licenses(lid TEXT PRIMARY KEY, venue TEXT NOT NULL, owner TEXT NOT NULL, phone TEXT, note TEXT,
  status TEXT NOT NULL DEFAULT 'active', revoked_at TEXT, revoked_reason TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS issues(id INTEGER PRIMARY KEY, lid TEXT NOT NULL, gen INTEGER NOT NULL, device TEXT NOT NULL, code TEXT NOT NULL,
  issued_at TEXT NOT NULL, UNIQUE(lid, gen));
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, at TEXT NOT NULL, action TEXT NOT NULL, lid TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS updates(id INTEGER PRIMARY KEY, lid TEXT NOT NULL, gen INTEGER NOT NULL, rev INTEGER NOT NULL, code TEXT NOT NULL,
  issued_at TEXT NOT NULL, UNIQUE(lid, gen, rev));
"""
# columns added later to `licenses` (an existing vendor.db keeps its data and gets them on the next start)
LICENSE_COLUMNS = (('brand', "TEXT NOT NULL DEFAULT ''"), ('features', 'TEXT'), ('rev', 'INTEGER NOT NULL DEFAULT 0'))


def migrate(con):
    have = {r[1] for r in con.execute('PRAGMA table_info(licenses)')}
    for name, ddl in LICENSE_COLUMNS:
        if name not in have:
            con.execute(f'ALTER TABLE licenses ADD COLUMN {name} {ddl}')


def create_vendor_app(data_dir=None):
    app = Flask(__name__, static_folder=os.path.join(HERE, 'static'), static_url_path='/s')
    data = data_dir or os.environ.get('VENDOR_DATA') or os.path.join(ROOT, 'vendor_data')
    os.makedirs(data, exist_ok=True)
    try:
        os.chmod(data, 0o700)
    except OSError:
        pass
    app.config['VENDOR_DATA'] = data
    keyfile, dbfile = os.path.join(data, 'signing-key.json'), os.path.join(data, 'vendor.db')
    sessions, hits = {}, {}
    boot = {'seed': None}                        # the key held in memory only when unlocked at start-up (env VENDOR_PASSPHRASE) for the public /api/check

    def db():
        if 'db' not in g:
            g.db = sqlite3.connect(dbfile, timeout=15)
            g.db.row_factory = sqlite3.Row
            g.db.executescript(SCHEMA)
            migrate(g.db)
        return g.db

    def one(sql, a=()):
        r = db().execute(sql, a).fetchone()
        return dict(r) if r else None

    def many(sql, a=()):
        return [dict(r) for r in db().execute(sql, a).fetchall()]

    def event(action, lid=None, detail=None):
        db().execute('INSERT INTO events(at,action,lid,detail) VALUES(?,?,?,?)', (utc(), action, lid, detail))

    def setting(k, default=''):
        r = one('SELECT value FROM settings WHERE key=?', (k,))
        return r['value'] if r else default

    def keydoc():
        try:
            with open(keyfile, encoding='utf-8') as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def limit(key, n, window):
        t = time.time()
        lst = [x for x in hits.get(key, []) if t - x < window]
        if len(lst) >= n:
            raise VErr('محاولات كثيرة، انتظر قليلاً', 429)
        hits[key] = lst + [t]

    def seed():
        """The signing key, only for a signed-in vendor session."""
        s = sessions.get(request.cookies.get('vendor_session', ''))
        if not s or s['exp'] < time.time():
            raise VErr('سجّل الدخول بعبارة المرور أولاً', 401)
        s['exp'] = time.time() + SESSION_SECONDS
        return s['seed']

    PUBLIC = {'/api/check', '/api/state', '/api/login', '/api/setup'}

    @app.before_request
    def guard():
        if request.path != '/api/check' and request.method in ('POST', 'PUT', 'PATCH', 'DELETE') and request.headers.get('X-Vendor') != '1':
            raise VErr('طلب غير مقبول', 403)            # a custom header cannot be sent from another site, so this blocks cross-site requests

    @app.after_request
    def finish(resp):
        d = g.pop('db', None)
        if d is not None:
            d.commit() if resp.status_code < 400 else d.rollback()
            d.close()
        resp.headers['X-Content-Type-Options'] = 'nosniff'
        resp.headers['X-Frame-Options'] = 'DENY'
        resp.headers['Referrer-Policy'] = 'no-referrer'
        resp.headers['Content-Security-Policy'] = "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        if request.path.startswith('/api/'):
            resp.headers['Cache-Control'] = 'no-store'
        return resp

    @app.errorhandler(VErr)
    def verr(e):
        return jsonify({'error': e.msg}), e.status

    @app.errorhandler(404)
    def nf(e):
        return jsonify({'error': 'غير موجود'}), 404

    @app.errorhandler(500)
    def err500(e):
        app.logger.exception('vendor error')
        return jsonify({'error': 'خطأ داخلي'}), 500

    def body():
        d = request.get_json(silent=True)
        return d if isinstance(d, dict) else {}

    def text(d, k, lo, hi, label):
        v = re.sub(r'\s+', ' ', str(d.get(k) or '')).strip()
        if not (lo <= len(v) <= hi):
            raise VErr(f'{label} مطلوب ({lo}–{hi} حرف)')
        return v

    def device(d):
        dev = lic.norm_device(d.get('device'))
        if len(dev) != 16:
            raise VErr('رمز الجهاز لازم يكون 16 خانة (أرقام وحروف A–F) مثل ABCD-1234-EF56-7890. انسخه من شاشة التفعيل عند الزبون.')
        return dev

    def parse_brand(d):
        b = lic.clean_brand(d.get('brand'))
        if len(b) > lic.BRAND_MAX:
            raise VErr(f'اسم النظام أطول من {lic.BRAND_MAX} حرفاً')
        return b

    def parse_features(d):
        """None = every module (also the ones added later); otherwise the exact list of modules this customer has."""
        f = d.get('features')
        if f is None:
            return None
        if not isinstance(f, list) or not all(isinstance(x, str) for x in f):
            raise VErr('قائمة المميزات غير صالحة')
        bad = sorted({x for x in f if x not in MODULES})
        if bad:
            raise VErr('ميزة غير معروفة: ' + ', '.join(bad))
        return sorted({x for x in f} | set(lic.ALWAYS_ON))

    def feats_of(row):
        return json.loads(row['features']) if row.get('features') else None

    # ------------------------------------------------------------ pages
    @app.get('/')
    def index():
        r = make_response(send_from_directory(app.static_folder, 'index.html'))
        r.headers['Cache-Control'] = 'no-cache'
        return r

    # ------------------------------------------------------------ account
    @app.get('/api/state')
    def state():
        kd = keydoc()
        s = sessions.get(request.cookies.get('vendor_session', ''))
        pub_path = os.environ.get('IVAR_LICENSE_PUBKEY_FILE') or lic.PUBKEY_FILE
        installed = None
        try:
            with open(pub_path, encoding='utf-8') as fh:
                installed = kd is not None and kd['pub'] in fh.read()
        except OSError:
            installed = False
        return jsonify({'initialized': kd is not None, 'unlocked': bool(s and s['exp'] > time.time()), 'pub': kd['pub'] if kd else None,
                        'pub_installed': installed, 'pub_path': os.path.relpath(pub_path, ROOT) if pub_path.startswith(ROOT) else pub_path,
                        'srv': setting('srv'), 'catalog': MODULES, 'always_on': list(lic.ALWAYS_ON), 'default_brand': lic.DEFAULT_BRAND})

    @app.post('/api/setup')
    def setup():
        if keydoc() is not None:
            raise VErr('تم الإعداد مسبقاً', 409)
        limit('setup', 10, 600)
        pw = str(body().get('passphrase') or '')
        if len(pw) < 10:
            raise VErr('عبارة المرور لازم تكون 10 أحرف على الأقل')
        sd = secrets.token_bytes(32)
        doc = seal(sd, pw)
        tmp = keyfile + '.tmp'
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as fh:
            json.dump(doc, fh)
        os.replace(tmp, keyfile)
        event('setup')
        tok = secrets.token_urlsafe(32)
        sessions[tok] = {'seed': sd, 'exp': time.time() + SESSION_SECONDS}
        r = jsonify({'ok': True, 'pub': doc['pub']})
        r.set_cookie('vendor_session', tok, httponly=True, samesite='Strict', max_age=SESSION_SECONDS)
        return r

    @app.post('/api/login')
    def login():
        limit('login', 8, 300)
        kd = keydoc()
        if kd is None:
            raise VErr('أنشئ عبارة المرور أولاً', 409)
        sd = unseal(kd, str(body().get('passphrase') or ''))
        if sd is None:
            raise VErr('عبارة المرور غير صحيحة', 403)
        tok = secrets.token_urlsafe(32)
        sessions[tok] = {'seed': sd, 'exp': time.time() + SESSION_SECONDS}
        r = jsonify({'ok': True})
        r.set_cookie('vendor_session', tok, httponly=True, samesite='Strict', max_age=SESSION_SECONDS)
        return r

    @app.post('/api/logout')
    def logout():
        sessions.pop(request.cookies.get('vendor_session', ''), None)
        return jsonify({'ok': True})

    @app.post('/api/publish-key')
    def publish_key():
        seed()
        kd = keydoc()
        path = os.environ.get('IVAR_LICENSE_PUBKEY_FILE') or lic.PUBKEY_FILE
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write('# IVAR activation: the vendor PUBLIC key. It can only check codes, never make them. Safe to publish.\n' + kd['pub'] + '\n')
        event('publish_key', detail=path)
        return jsonify({'ok': True, 'path': os.path.relpath(path, ROOT) if path.startswith(ROOT) else path})

    @app.post('/api/settings')
    def save_settings():
        seed()
        srv = str(body().get('srv') or '').strip().rstrip('/')
        if srv and not re.fullmatch(r'https?://[^\s/]+(/[^\s]*)?', srv):
            raise VErr('الرابط لازم يبدأ بـ http:// أو https://')
        db().execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', ('srv', srv))
        event('settings', detail='srv=' + srv)
        return jsonify({'ok': True, 'srv': srv})

    # ------------------------------------------------------------ licenses
    def issue_code(lid, gen, dev, venue, owner, brand='', features=None, rev=0):
        return lic.make_code(seed(), lid=lid, gen=gen, dev=dev, venue=venue, owner=owner, srv=setting('srv'), brand=brand, features=features, rev=rev)

    def current_code(lid, gen):
        """The newest code of the newest device: an update code if there is one for that device, otherwise the issued code."""
        up = one('SELECT rev,code,issued_at FROM updates WHERE lid=? AND gen=? ORDER BY rev DESC LIMIT 1', (lid, gen))
        if up:
            return up
        return one('SELECT 0 rev,code,issued_at FROM issues WHERE lid=? AND gen=?', (lid, gen))

    def license_view(row):
        last = one('SELECT gen,device,issued_at,code FROM issues WHERE lid=? ORDER BY gen DESC LIMIT 1', (row['lid'],))
        cur = current_code(row['lid'], last['gen'])
        return {**row, 'brand': row.get('brand') or row['venue'], 'features': feats_of(row), 'gen': last['gen'], 'device': lic.fmt_device(last['device']), 'issued_at': cur['issued_at'], 'code': cur['code']}

    @app.post('/api/issue')
    def issue():
        seed()
        d = body()
        venue, owner = text(d, 'venue', 2, 80, 'اسم القاعة'), text(d, 'owner', 3, 80, 'اسم المالك')
        dev = device(d)
        phone = str(d.get('phone') or '').strip()[:40]
        note = str(d.get('note') or '').strip()[:300]
        brand, feats = parse_brand(d), parse_features(d)
        # If no separate white-label name is entered, use the lounge name. Never silently brand a customer's code as IVAR GAMING.
        brand = brand or venue
        lid = 'L-' + ''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(6))
        code = issue_code(lid, 1, dev, venue, owner, brand, feats)
        db().execute('INSERT INTO licenses(lid,venue,owner,phone,note,created_at,brand,features,rev) VALUES(?,?,?,?,?,?,?,?,0)',
                     (lid, venue, owner, phone, note, utc(), brand, json.dumps(feats) if feats is not None else None))
        db().execute('INSERT INTO issues(lid,gen,device,code,issued_at) VALUES(?,?,?,?,?)', (lid, 1, dev, code, utc()))
        event('issue', lid, f'{venue} / {owner} / {lic.fmt_device(dev)}' + (f' | اسم النظام: {brand}' if brand else '') + (f' | {len(feats)} ميزة' if feats is not None else ''))
        return jsonify({'ok': True, 'lid': lid, 'gen': 1, 'rev': 0, 'brand': brand or lic.DEFAULT_BRAND, 'code': code})

    @app.post('/api/reissue')
    def reissue():
        """The customer changes device: a new code for the new device; every older code of this license is cancelled for good."""
        seed()
        d = body()
        row = one('SELECT * FROM licenses WHERE lid=?', (str(d.get('lid') or ''),))
        if not row:
            raise VErr('الترخيص غير موجود', 404)
        if row['status'] != 'active':
            raise VErr('هذا الترخيص ملغي. ما يصدر له كود جديد.', 409)
        dev = device(d)
        gen = one('SELECT MAX(gen) g FROM issues WHERE lid=?', (row['lid'],))['g'] + 1
        code = issue_code(row['lid'], gen, dev, row['venue'], row['owner'], row['brand'] or row['venue'], feats_of(row), row['rev'] or 0)       # the name and features move with the licence
        db().execute('INSERT INTO issues(lid,gen,device,code,issued_at) VALUES(?,?,?,?,?)', (row['lid'], gen, dev, code, utc()))
        rel = str(d.get('release_code') or '').strip()[:60]
        event('reissue', row['lid'], f'gen {gen} -> {lic.fmt_device(dev)}' + (f' | رمز النقل: {rel}' if rel else ''))
        return jsonify({'ok': True, 'lid': row['lid'], 'gen': gen, 'rev': row['rev'] or 0, 'brand': row['brand'] or row['venue'], 'code': code})

    @app.post('/api/update')
    def update():
        """A new feature (or a new system name) for a customer who already runs: a new code for the SAME device with a higher update number.
        The customer types it on the «الترخيص» page; nothing else changes (data, device, generation)."""
        seed()
        d = body()
        row = one('SELECT * FROM licenses WHERE lid=?', (str(d.get('lid') or ''),))
        if not row:
            raise VErr('الترخيص غير موجود', 404)
        if row['status'] != 'active':
            raise VErr('هذا الترخيص ملغي. ما يصدر له كود تحديث.', 409)
        brand = (parse_brand(d) or row['venue']) if 'brand' in d else (row['brand'] or row['venue'])
        feats = parse_features(d) if 'features' in d else feats_of(row)
        last = one('SELECT gen,device FROM issues WHERE lid=? ORDER BY gen DESC LIMIT 1', (row['lid'],))
        rev = (row['rev'] or 0) + 1
        code = issue_code(row['lid'], last['gen'], last['device'], row['venue'], row['owner'], brand, feats, rev)
        db().execute('UPDATE licenses SET brand=?, features=?, rev=? WHERE lid=?', (brand, json.dumps(feats) if feats is not None else None, rev, row['lid']))
        db().execute('INSERT INTO updates(lid,gen,rev,code,issued_at) VALUES(?,?,?,?,?)', (row['lid'], last['gen'], rev, code, utc()))
        event('update', row['lid'], f'rev {rev}' + (f' | اسم النظام: {brand}' if brand else '') + (f' | {len(feats)} ميزة' if feats is not None else ' | كل المميزات'))
        return jsonify({'ok': True, 'lid': row['lid'], 'gen': last['gen'], 'rev': rev, 'brand': brand or lic.DEFAULT_BRAND, 'code': code, 'update': True})

    @app.post('/api/revoke')
    def revoke():
        seed()
        d = body()
        row = one('SELECT * FROM licenses WHERE lid=?', (str(d.get('lid') or ''),))
        if not row:
            raise VErr('الترخيص غير موجود', 404)
        reason = text(d, 'reason', 3, 200, 'سبب الإلغاء')
        db().execute("UPDATE licenses SET status='revoked', revoked_at=?, revoked_reason=? WHERE lid=?", (utc(), reason, row['lid']))
        event('revoke', row['lid'], reason)
        return jsonify({'ok': True})

    @app.get('/api/licenses')
    def licenses():
        seed()
        return jsonify({'licenses': [license_view(r) for r in many('SELECT * FROM licenses ORDER BY created_at DESC, lid')]})

    @app.get('/api/licenses/<lid>')
    def license_detail(lid):
        seed()
        row = one('SELECT * FROM licenses WHERE lid=?', (lid,))
        if not row:
            raise VErr('الترخيص غير موجود', 404)
        v = license_view(row)
        return jsonify({'license': v, 'current_code': v['code'], 'issues': [{**i, 'device': lic.fmt_device(i['device'])} for i in many('SELECT gen,device,code,issued_at FROM issues WHERE lid=? ORDER BY gen DESC', (lid,))],
                        'updates': many('SELECT gen,rev,issued_at FROM updates WHERE lid=? ORDER BY gen DESC, rev DESC', (lid,)),
                        'events': many('SELECT at,action,detail FROM events WHERE lid=? ORDER BY id DESC LIMIT 50', (lid,))})

    @app.get('/api/backup')
    def backup():
        seed()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
            for f in (keyfile, dbfile):
                if os.path.exists(f):
                    z.write(f, os.path.basename(f))
        buf.seek(0)
        event('backup')
        return send_file(buf, mimetype='application/zip', as_attachment=True, download_name='ivar-vendor-backup-' + utc()[:10] + '.zip')

    # ------------------------------------------------------------ public: is this code still the current one?
    @app.post('/api/check')
    def check():
        """Answered with a signed status so a copy can trust it. Needs the key in memory: start the console with VENDOR_PASSPHRASE set
        (when it runs on a public address) or keep a vendor session open. Otherwise it answers 503 and copies simply keep working."""
        limit('check:' + (request.remote_addr or ''), 120, 60)
        d = body()
        lid, gen = str(d.get('lid') or ''), d.get('gen')
        sd = boot['seed']
        if sd is None:
            live = [s for s in sessions.values() if s['exp'] > time.time()]
            sd = live[0]['seed'] if live else None
        if sd is None:
            raise VErr('الخادم مقفول حالياً', 503)
        row = one('SELECT status FROM licenses WHERE lid=?', (lid,))
        top = one('SELECT MAX(gen) g FROM issues WHERE lid=?', (lid,))
        if not row or not isinstance(gen, int):
            st = 'unknown'
        elif row['status'] != 'active':
            st = 'revoked'
        elif gen < (top['g'] or 0):
            st = 'replaced'
        else:
            st = 'ok'
        ans = {'lid': lid, 'gen': gen if isinstance(gen, int) else 0, 'status': st, 'ts': utc()}
        sig = ed25519.sign(sd, lic.DOMAIN_STATUS + lic.canonical(ans))
        return jsonify({**ans, 'sig': lic.b64e(sig)})

    pw = os.environ.get('VENDOR_PASSPHRASE')
    kd0 = keydoc()
    if pw and kd0:
        boot['seed'] = unseal(kd0, pw)
        if boot['seed'] is None:
            raise SystemExit('VENDOR_PASSPHRASE does not open the signing key')
    app.config['SESSIONS'] = sessions
    return app
