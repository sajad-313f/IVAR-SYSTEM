"""Activation of a copy of the system.

How it works
  * The vendor (a separate program, `vendor/`) holds a private signing key that never leaves the vendor's machine.
    Every copy of the system only holds the matching PUBLIC key (`license_pubkey.txt`): it can check an activation code, it cannot make one.
  * A copy shows its **device code** (a short fingerprint of the machine it runs on). The customer sends it to the vendor, who signs an
    activation code that contains: the lounge name, the owner's name, the device code and a generation number.
  * The code is entered once. It is stored in the database and never asked again (no expiry).
  * It only works on the device it was made for. Moving to another device = the vendor issues a new code (generation + 1);
    the owner presses «نقل» on the old device, which cancels the old code there for good. If the old device cannot be reached, the vendor's
    server (optional, when the vendor has put it on a public address) tells it the code was replaced.
  * Copies without a public key installed run unlocked (development / test copies).

What this cannot do: the source code is open to whoever has it. Someone who edits this file can remove the check. The lock stops casual
copying and sharing; it is not a defence against a programmer who holds the source, so keep the repository private when you sell.
"""
import base64
import hashlib
import json
import os
import re
import sys
import threading
import urllib.request
import uuid
from datetime import timedelta

from flask import Blueprint, current_app, g, jsonify, request

from . import ed25519
from .core import MODULES, ApiError, audit, body, check_pw, client_ip, norm_name, now, now_dt, owner_or_dev, parse, qone, rate_limit, require_feature, run

bp = Blueprint('license', __name__, url_prefix='/api/license')
HERE = os.path.dirname(os.path.abspath(__file__))
PUBKEY_FILE = os.path.join(HERE, 'license_pubkey.txt')
DOMAIN_CODE = b'IVAR-LICENSE-v1\n'
DOMAIN_STATUS = b'IVAR-STATUS-v1\n'
PREFIX = 'IVAR1'
CHECK_EVERY = timedelta(hours=6)


# ---------------------------------------------------------------- encoding (shared with the vendor program)
def b64e(b):
    return base64.urlsafe_b64encode(b).decode().rstrip('=')


def b64d(s):
    s = str(s).strip()
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


def canonical(d):
    return json.dumps(d, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


DEFAULT_BRAND = 'IVAR GAMING'
BRAND_MAX = 40
ALWAYS_ON = ('license',)      # the page where an update code is typed can never be switched off, or the copy could never be updated


def clean_brand(s):
    """The system name written in a code: one line, no control or direction characters."""
    s = re.sub(r'[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]+', ' ', str(s or ''))
    return re.sub(r'\s+', ' ', s).strip()


def make_code(seed, *, lid, gen, dev, venue, owner, srv='', iat=None, brand='', features=None, rev=0):
    """Vendor side: sign an activation code.
    Optional, all inside the signature (a customer cannot change them):
      brand    the system name shown to this customer instead of «IVAR GAMING» (white label)
      features the list of modules this customer has (None = all of them)
      rev      update number: a newer code for the SAME device (same lid and gen) with a higher rev replaces the older one, so a new
               feature is delivered by sending a code, with no device move."""
    payload = {'v': 1, 'lid': lid, 'gen': int(gen), 'dev': norm_device(dev), 'venue': venue.strip(), 'owner': owner.strip(), 'iat': iat or now()}
    if srv:
        payload['srv'] = srv.strip().rstrip('/')
    b = clean_brand(brand)
    if b:
        if len(b) > BRAND_MAX:
            raise ValueError('brand')
        payload['brand'] = b
    if features is not None:
        feats = sorted({str(x) for x in features})
        if any(x not in MODULES for x in feats):
            raise ValueError('features')
        payload['feat'] = feats
    if rev:
        if type(rev) is not int or rev < 0:
            raise ValueError('rev')
        payload['rev'] = rev
    raw = canonical(payload)
    return f'{PREFIX}.{b64e(raw)}.{b64e(ed25519.sign(seed, DOMAIN_CODE + raw))}'


def clean_code(code):
    return re.sub(r'[\s​-‏‪-‮"\'«»]+', '', str(code or ''))


def read_code(code, pub):
    """Check a code against the public key and return its payload. Raises ValueError with a short reason."""
    parts = clean_code(code).split('.')
    if len(parts) != 3 or parts[0] != PREFIX:
        raise ValueError('format')
    try:
        raw, sig = b64d(parts[1]), b64d(parts[2])
        payload = json.loads(raw.decode('utf-8'))
    except Exception:  # noqa: BLE001
        raise ValueError('format')
    if not ed25519.verify(pub, DOMAIN_CODE + raw, sig):
        raise ValueError('signature')
    ok = (isinstance(payload, dict) and payload.get('v') == 1 and isinstance(payload.get('gen'), int) and payload['gen'] >= 1
          and all(isinstance(payload.get(k), str) and payload[k].strip() for k in ('lid', 'dev', 'venue', 'owner', 'iat'))
          and _optional_ok(payload))
    if not ok:
        raise ValueError('format')
    return payload


def _optional_ok(p):
    b, f, r = p.get('brand'), p.get('feat'), p.get('rev')
    return ((b is None or (isinstance(b, str) and 1 <= len(clean_brand(b)) <= BRAND_MAX))
            and (f is None or (isinstance(f, list) and len(f) <= 200 and all(isinstance(x, str) for x in f)))
            and (r is None or (type(r) is int and 0 <= r < 10 ** 6)))


def rev_of(p):
    return (p or {}).get('rev') or 0


def norm_device(s):
    return re.sub(r'[^0-9A-F]', '', str(s or '').upper())


def fmt_device(hex16):
    h = norm_device(hex16)
    return '-'.join(h[i:i + 4] for i in range(0, len(h), 4))


# ---------------------------------------------------------------- the vendor's public key
_pk_cache = {}


def _pubkey_raw():
    env = os.environ.get('IVAR_LICENSE_PUBKEY', '').strip()
    if env:
        return env
    path = os.environ.get('IVAR_LICENSE_PUBKEY_FILE') or PUBKEY_FILE
    try:
        st = os.stat(path)
    except OSError:
        return None
    ck = (path, st.st_mtime_ns)
    if _pk_cache.get('ck') != ck:
        with open(path, encoding='utf-8') as fh:
            txt = ''.join(l.strip() for l in fh if l.strip() and not l.lstrip().startswith('#'))
        _pk_cache.update(ck=ck, raw=txt or None)
    return _pk_cache['raw']


# ---------------------------------------------------------------- ON / OFF switch
# Activation codes are SUSPENDED (the owner's decision, 8 Dec 2026): no copy asks for a code, whatever key file it holds.
# Nothing was removed: the checks, the activation screen, the vendor console and the tests are all still here.
# To bring the feature back set LICENSING_SUSPENDED = False below, or start the server with IVAR_LICENSE=on
# (IVAR_LICENSE=off suspends it again). A copy that holds a vendor public key is then locked until it is activated.
LICENSING_SUSPENDED = False


def suspended():
    v = (os.environ.get('IVAR_LICENSE') or '').strip().lower()
    if v in ('on', '1', 'true', 'yes'):
        return False
    if v in ('off', '0', 'false', 'no'):
        return True
    return LICENSING_SUSPENDED


def enforced():
    """True when activation is switched on AND this copy has a vendor public key installed (i.e. it was sold and must be activated)."""
    return not suspended() and _pubkey_raw() is not None


def sold_copy():
    """True on a copy that was SOLD to a customer: it holds the vendor's public key but neither the vendor's signing key nor any customer hall.
    The developer's own system (the one that issues codes and hosts the customers) is never a sold copy, even though it also holds the public key."""
    if not enforced():
        return False
    data = os.environ.get('VENDOR_DATA') or os.path.join(os.path.dirname(HERE), 'vendor_data')
    if os.path.exists(os.path.join(data, 'signing-key.json')):
        return False
    try:
        if qone("SELECT 1 FROM tenants WHERE slug<>'main' LIMIT 1"):
            return False
    except Exception:  # noqa: BLE001  (no database yet)
        pass
    return True


def pubkey():
    raw = _pubkey_raw()
    if raw is None:
        return None
    try:
        b = bytes.fromhex(raw) if re.fullmatch(r'[0-9a-fA-F]{64}', raw) else b64d(raw)
        return b if len(b) == 32 else None
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- the device
def _raw_machine_id():
    for f in ('/etc/machine-id', '/var/lib/dbus/machine-id'):
        try:
            v = open(f, encoding='ascii').read().strip()
            if len(v) >= 16:
                return v
        except OSError:
            pass
    try:
        if sys.platform == 'win32':
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Cryptography') as k:
                return str(winreg.QueryValueEx(k, 'MachineGuid')[0])
        if sys.platform == 'darwin':
            import subprocess
            out = subprocess.run(['ioreg', '-rd1', '-c', 'IOPlatformExpertDevice'], capture_output=True, text=True, timeout=5).stdout
            m = re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', out)
            if m:
                return m.group(1)
    except Exception:  # noqa: BLE001
        pass
    # no machine id from the system (some containers): a random id kept beside the database
    try:
        base = os.path.dirname(current_app.config['DB_PATH']) or '.'
    except RuntimeError:
        base = '.'
    path = os.path.join(base, '.ivar-device')
    try:
        return open(path, encoding='ascii').read().strip()
    except OSError:
        v = uuid.uuid4().hex
        try:
            with open(path, 'w', encoding='ascii') as fh:
                fh.write(v)
            os.chmod(path, 0o600)
        except OSError:
            pass
        return v


_mid = {}


def machine_id():
    if 'v' not in _mid:
        _mid['v'] = _raw_machine_id()
    return _mid['v']


def device_code():
    """Short fingerprint of this machine. Not secret: the customer sends it to the vendor to get a code."""
    return fmt_device(hashlib.sha256(('ivar-device-v1|' + machine_id()).encode()).hexdigest()[:16])


# ---------------------------------------------------------------- state
_DEFAULT = {'token': None, 'lid': None, 'gen': None, 'device': None, 'venue': None, 'owner': None, 'srv': None, 'issued_at': None, 'activated_at': None,
            'min_gen': 0, 'released_at': None, 'revoked_at': None, 'revoked_reason': None, 'last_check_at': None, 'last_check_status': None}
_verified = {}


def _tenant_scope():
    """Customer routes have an isolated licence row. The platform/root copy remains unlocked."""
    tid = getattr(g, 'route_tenant_id', None)
    if tid is not None:
        return tid
    if current_app.testing:
        return None                 # preserve the legacy single-copy test harness
    return None


def _state_table():
    return 'tenant_license_state' if _tenant_scope() is not None else 'license_state'


def _row():
    tid = _tenant_scope()
    if tid is None:
        return qone('SELECT * FROM license_state WHERE id=1') or dict(_DEFAULT)
    run('INSERT OR IGNORE INTO tenant_license_state(tenant_id) VALUES(?)', (tid,))
    return qone('SELECT * FROM tenant_license_state WHERE tenant_id=?', (tid,)) or dict(_DEFAULT)


def _save_state(assignments, args=()):
    tid = _tenant_scope()
    if tid is None:
        run('INSERT OR IGNORE INTO license_state(id) VALUES(1)')      # the single installation row may not exist yet (first activation)
        run(f'UPDATE license_state SET {assignments} WHERE id=1', args)
    else:
        run(f'UPDATE tenant_license_state SET {assignments} WHERE tenant_id=?', (*args, tid))


def _payload_of(token):
    pk = pubkey()
    if pk is None:
        return None
    ck = (token, pk)
    if ck not in _verified:
        if len(_verified) > 50:
            _verified.clear()
        try:
            _verified[ck] = read_code(token, pk)
        except ValueError:
            _verified[ck] = None
    return _verified[ck]


def current():
    """{'state': ..., 'payload': ..., 'row': ...}. States: unconfigured (no key: unlocked copy), inactive (never activated), active,
    wrong_device (the database was copied to another machine), released (moved away on purpose), revoked (the vendor cancelled or replaced
    this code), invalid (the stored code does not verify)."""
    if not enforced() or (_tenant_scope() is None and not current_app.testing):
        return {'state': 'unconfigured', 'payload': None, 'row': None}
    r = _row()
    if r['revoked_at']:
        return {'state': 'revoked', 'payload': None, 'row': r}
    if not r['token']:
        return {'state': 'released' if r['released_at'] else 'inactive', 'payload': None, 'row': r}
    p = _payload_of(r['token'])
    if p is None:
        return {'state': 'invalid', 'payload': None, 'row': r}
    if p['gen'] < (r['min_gen'] or 0):
        return {'state': 'released', 'payload': None, 'row': r}
    if norm_device(p['dev']) != norm_device(device_code()):
        return {'state': 'wrong_device', 'payload': p, 'row': r}
    return {'state': 'active', 'payload': p, 'row': r}


def brand():
    """The system name for this copy: the one signed into its activation code, otherwise «IVAR GAMING» (the owner's own system has no code)."""
    try:
        c = current()
    except Exception:  # noqa: BLE001  (no database / outside a request)
        return DEFAULT_BRAND
    return (clean_brand(c['payload'].get('brand')) if c['state'] == 'active' else '') or DEFAULT_BRAND


def disabled_features():
    """Modules this copy does NOT have, according to the signed code. Empty when the copy has no code (the owner's system), when the
    code has no feature list (every module), or for the modules that are always on."""
    try:
        c = current()
    except Exception:  # noqa: BLE001
        return set()
    feat = c['payload'].get('feat') if c['state'] == 'active' else None
    if feat is None:
        return set()
    return {m for m in MODULES if m not in feat and m not in ALWAYS_ON}


STATE_TEXT = {
    'unconfigured': 'نسخة تطوير/تجربة (غير مقفلة).',
    'inactive': 'النسخة غير مفعّلة. أدخل كود التفعيل الذي استلمته.',
    'active': 'النسخة مفعّلة.',
    'wrong_device': 'هذه النسخة مفعّلة لجهاز آخر. الكود يشتغل على جهاز واحد فقط. اطلب كوداً جديداً لهذا الجهاز.',
    'released': 'نُقلت النسخة من هذا الجهاز. للتشغيل هنا اطلب كود تفعيل جديد.',
    'revoked': 'أُلغي كود التفعيل (استُبدل بكود جديد أو أُلغي الترخيص). اطلب كوداً جديداً.',
    'invalid': 'كود التفعيل المخزّن غير صالح. أدخل الكود مرة ثانية.',
}


def summary(detail=False):
    c = current()
    st, p, r = c['state'], c['payload'], c['row'] or {}
    out = {'sold': sold_copy(), 'enforced': st != 'unconfigured', 'state': st, 'active': st in ('active', 'unconfigured'), 'device_code': device_code() if st != 'unconfigured' else None,
           'message': STATE_TEXT[st], 'suspended': suspended(),
           'brand': (clean_brand(p.get('brand')) if st == 'active' else '') or DEFAULT_BRAND,
           'restricted': bool(st == 'active' and p.get('feat') is not None)}
    if st == 'unconfigured' and out['suspended']:
        out['message'] = 'أكواد التفعيل موقوفة مؤقتاً: النسخة تعمل بدون كود.'
    if st == 'active':
        out['venue'] = p['venue']
        tid = _tenant_scope()
        has_users = (qone('SELECT 1 FROM users WHERE tenant_id=? LIMIT 1', (tid,)) if tid is not None
                     else qone('SELECT 1 FROM users LIMIT 1'))
        if not detail and not has_users:
            out['owner'] = p['owner']              # only until this tenant's account exists: the setup screen shows the registered names
        if detail:
            out.update(owner=p['owner'], lid=p['lid'], gen=p['gen'], rev=rev_of(p), features=p.get('feat'), issued_at=p['iat'], activated_at=r.get('activated_at'),
                       online_check=bool(p.get('srv')), last_check_at=r.get('last_check_at'), last_check_status=r.get('last_check_status'))
    elif st in ('wrong_device', 'revoked', 'released') and r.get('venue'):
        out['venue'] = r['venue']
        if st == 'released' and r.get('lid') and r.get('released_at'):
            out['release_code'] = release_code({'lid': r['lid'], 'gen': r['gen'], 'dev': r['device']}, r['released_at'])     # shown again so it is never lost
    return out


def require_active():
    """Used by first-time setup: a sold copy must be activated before the owner account is created. Returns the payload or None (unlocked copy)."""
    c = current()
    if c['state'] == 'unconfigured':
        return None
    if c['state'] != 'active':
        raise ApiError(STATE_TEXT[c['state']], 402, license_required=True)
    return c['payload']


# ---------------------------------------------------------------- the gate in front of the API
def gate():
    # The platform owner's root URL is never subject to a customer's activation.
    if not enforced() or (_tenant_scope() is None and not current_app.testing):
        return
    path = request.path
    if not (path.startswith('/api/') or path.startswith('/media/')) or path == '/api/status' or path.startswith('/api/license/'):
        return
    c = current()
    if c['state'] != 'active':
        raise ApiError(STATE_TEXT[c['state']], 402, license_required=True, license_state=c['state'])
    p = c['payload']
    if path.startswith('/api/platform/'):       # only the authenticated platform operator may manage customer copies
        is_platform_operator = bool(getattr(g, 'user', None) and
                                     qone('SELECT 1 FROM platform_operators WHERE user_id=?', (g.user['id'],)))
        if not is_platform_operator:
            raise ApiError('هذه الصفحة غير متاحة في هذه النسخة', 403)
    if p.get('srv') and not current_app.testing:
        last = c['row'].get('last_check_at')
        if not last or now_dt() - parse(last) > CHECK_EVERY:
            _check_in_background(current_app._get_current_object(), _tenant_scope())


# ---------------------------------------------------------------- activation
def _registered_names():
    tid = _tenant_scope()
    if tid is not None:
        t = qone('SELECT name FROM tenants WHERE id=?', (tid,))
        o = qone("SELECT full_name FROM users WHERE tenant_id=? AND role='owner' AND deleted_at IS NULL ORDER BY id LIMIT 1", (tid,))
    else:
        t = qone("SELECT name FROM tenants WHERE slug='main'") or qone('SELECT name FROM tenants ORDER BY id LIMIT 1')
        o = qone("SELECT full_name FROM users WHERE role='owner' AND deleted_at IS NULL ORDER BY id LIMIT 1")
    return (t['name'] if t else None), (o['full_name'] if o else None)


def activate(code):
    pk = pubkey()
    if pk is None:
        raise ApiError('هذه النسخة غير مهيّأة للتفعيل (مفتاح الترخيص غير موجود أو تالف).', 409)
    try:
        p = read_code(code, pk)
    except ValueError as e:
        raise ApiError('كود التفعيل غير صحيح أو ناقص. انسخه كاملاً كما وصلك.' if str(e) == 'format'
                       else 'كود التفعيل غير أصلي (التوقيع لا يطابق). تأكد أنه من مزوّد النظام.', 400)
    mine = device_code()
    if norm_device(p['dev']) != norm_device(mine):
        raise ApiError(f'هذا الكود مخصص لجهاز آخر. الكود يشتغل على جهاز واحد فقط. رمز هذا الجهاز: {mine}. أرسله لمزوّد النظام ليعطيك كوداً لهذا الجهاز.', 403)
    r = _row()
    updating = False
    if p['gen'] < (r['min_gen'] or 0):
        raise ApiError('هذا الكود أُلغي لأن النظام نُقل لجهاز آخر. اطلب كوداً جديداً.', 403)
    if r['revoked_at'] and r['gen'] is not None and p['gen'] <= r['gen']:
        raise ApiError('هذا الكود أُلغي من مزوّد النظام. اطلب كوداً جديداً.', 403)
    if r['token'] and not r['revoked_at']:
        cur = _payload_of(r['token'])
        if cur and norm_device(cur['dev']) == norm_device(mine):        # a code that is working on this very device
            if cur['lid'] != p['lid']:
                raise ApiError('هذه النسخة مفعّلة بترخيص آخر. انقلها أولاً (زر «نقل») ثم فعّلها من جديد.', 409)
            if p['gen'] < cur['gen'] or (p['gen'] == cur['gen'] and rev_of(p) < rev_of(cur)):
                raise ApiError('عندك كود أحدث مفعّل أصلاً.', 409)
            updating = True
    venue_now, owner_now = _registered_names()          # a copy that already holds data must belong to the same lounge and owner
    # (an update of the licence that is already working here is identified by its licence number: the owner may have renamed the lounge since)
    if venue_now is not None and not updating and (norm_name(venue_now) != norm_name(p['venue']) or (owner_now and norm_name(owner_now) != norm_name(p['owner']))):
        raise ApiError(f'الكود مسجّل باسم صالة «{p["venue"]}» والمالك «{p["owner"]}»، وهذي النسخة مسجّلة باسم «{venue_now}» والمالك «{owner_now}». '
                       'الكود لا يطابق الأسماء، راجع مزوّد النظام.', 403)
    _save_state('token=?,lid=?,gen=?,device=?,venue=?,owner=?,srv=?,issued_at=?,activated_at=?,released_at=NULL,revoked_at=NULL,revoked_reason=NULL,'
                'last_check_at=NULL,last_check_status=NULL',
                (clean_code(code), p['lid'], p['gen'], norm_device(p['dev']), p['venue'], p['owner'], p.get('srv'), p['iat'], now()))
    _verified.clear()
    if venue_now is not None:
        audit('license_activate', 'license', p['lid'], new={'gen': p['gen'], 'rev': rev_of(p), 'venue': p['venue'], 'owner': p['owner'], 'brand': p.get('brand'),
                                                            'features': p.get('feat')}, tenant_id=_tenant_id())
    return p


def _tenant_id():
    tid = _tenant_scope()
    if tid is not None:
        return tid
    t = qone("SELECT id FROM tenants WHERE slug='main'") or qone('SELECT id FROM tenants ORDER BY id LIMIT 1')
    return t['id'] if t else None


def release_code(p, released_at):
    h = hashlib.sha256(f"{p['lid']}|{p['gen']}|{p['dev']}|{released_at}".encode()).hexdigest()[:8].upper()
    return f"REL-{p['lid']}-{p['gen']}-{h}"


# ---------------------------------------------------------------- online check (only if the vendor put a server on a public address)
def _http_post(url, data):
    if not url.startswith(('http://', 'https://')):
        raise ValueError('bad url')
    req = urllib.request.Request(url, data=json.dumps(data).encode(), headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(req, timeout=8) as resp:        # nosec: the address comes from the vendor-signed code
        return json.loads(resp.read(65536).decode('utf-8'))


def online_check(fetch=None, tenant_id=None):
    if tenant_id is not None:
        g.route_tenant_id = tenant_id
    """Ask the vendor's server whether this code is still the current one. Only a correctly signed «revoked» / «replaced» answer locks the copy;
    no internet, no server, a bad answer: the copy keeps working (a lounge must never be locked out by a network problem)."""
    c = current()
    if c['state'] != 'active':
        return {'status': c['state']}
    p = c['payload']
    srv = (p.get('srv') or '').rstrip('/')
    if not srv:
        return {'status': 'no_server'}
    t = now()
    try:
        resp = (fetch or _http_post)(srv + '/api/check', {'lid': p['lid'], 'gen': p['gen'], 'dev': p['dev']})
        msg = DOMAIN_STATUS + canonical({'lid': resp['lid'], 'gen': int(resp['gen']), 'status': resp['status'], 'ts': resp['ts']})
        if resp['lid'] != p['lid'] or int(resp['gen']) != p['gen'] or not ed25519.verify(pubkey(), msg, b64d(resp['sig'])):
            raise ValueError('bad answer')
        st = str(resp['status'])
    except Exception:  # noqa: BLE001
        _save_state('last_check_at=?,last_check_status=?', (t, 'offline'))
        return {'status': 'offline'}
    if st in ('revoked', 'replaced'):
        _save_state('revoked_at=?,revoked_reason=?,last_check_at=?,last_check_status=?', (t, st, t, st))
        _verified.clear()
    else:
        _save_state('last_check_at=?,last_check_status=?', (t, 'ok' if st == 'ok' else st))
    return {'status': st}


_checking = threading.Lock()


def _check_in_background(app, tenant_id=None):
    if not _checking.acquire(blocking=False):
        return

    def work():
        try:
            with app.app_context():
                online_check(tenant_id=tenant_id)
                db = g.pop('db', None)
                if db is not None:
                    db.commit()
                    db.close()
        except Exception:  # noqa: BLE001
            app.logger.exception('license check failed')
        finally:
            _checking.release()
    threading.Thread(target=work, daemon=True, name='ivar-license-check').start()


# ---------------------------------------------------------------- API
def _is_owner():
    return bool(g.get('user')) and g.user['role'] in ('owner', 'developer_super_admin')


def _is_platform_owner():
    """The platform owner is not a customer copy and must never be offered customer device-transfer controls."""
    user = g.get('user')
    if not user:
        return False
    if user['role'] == 'developer_super_admin' or user.get('tenant_id') is None:
        return True
    return bool(qone('SELECT 1 FROM platform_operators WHERE user_id=?', (user['id'],)))


@bp.get('/status')
def status():
    if g.get('user'):
        require_feature('license')
    data = summary(detail=_is_owner())
    data['platform_owner'] = _is_platform_owner()
    return jsonify(data)


@bp.post('/activate')
def do_activate():
    rate_limit('licact:' + client_ip(), 15, 600)
    before = current()
    prev = before['payload'] if before['state'] == 'active' else None
    p = activate(body().get('code'))
    if prev and prev['lid'] == p['lid']:
        return jsonify({'ok': True, 'updated': True, 'venue': p['venue'], 'owner': p['owner'], 'brand': clean_brand(p.get('brand')) or DEFAULT_BRAND,
                        'message': 'تم تحديث النسخة (الاسم والمميزات). أعد فتح الصفحة لتظهر.'})
    return jsonify({'ok': True, 'venue': p['venue'], 'owner': p['owner'], 'message': 'تم تفعيل النسخة. ما يُطلب الكود مرة ثانية على هذا الجهاز.'})


@bp.post('/release')
@owner_or_dev
def release():
    """Move a customer copy to another device; the platform owner's own system is never transferable."""
    if _is_platform_owner():
        raise ApiError('نسخة المالك والمطوّر لا تخضع لترخيص الزبائن أو تبديل الأجهزة.', 403)
    rate_limit('licrel:%s' % g.user['id'], 5, 600)
    d = body()
    if not check_pw(str(d.get('password') or ''), g.user['password_hash']):
        raise ApiError('كلمة مرورك غير صحيحة', 403)
    if str(d.get('confirm') or '').strip() != 'نقل':
        raise ApiError('اكتب كلمة «نقل» للتأكيد')
    c = current()
    if c['state'] != 'active':
        raise ApiError('لا يوجد تفعيل شغّال لنقله.', 409)
    p, t = c['payload'], now()
    code = release_code(p, t)
    audit('license_release', 'license', p['lid'], old={'gen': p['gen']}, new={'release_code': code})
    _save_state('token=NULL,released_at=?,min_gen=?', (t, p['gen'] + 1))
    _verified.clear()
    return jsonify({'ok': True, 'release_code': code,
                    'message': 'تم إلغاء التفعيل على هذا الجهاز نهائياً. أرسل «رمز النقل» لمزوّد النظام ليعطيك كوداً للجهاز الجديد.'})


@bp.post('/check')
@owner_or_dev
def check_now():
    r = online_check()
    return jsonify({**r, 'summary': summary(detail=True)})
