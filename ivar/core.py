"""Core helpers: database, auth, permissions, audit, email, settings."""
import base64
import hashlib
import hmac
import html as htmllib
import ipaddress
import json
import os
import re
import secrets
import smtplib
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from functools import wraps

from flask import current_app, g, has_request_context, jsonify, request

TZ = timezone(timedelta(hours=3))  # Baghdad (UTC+3, no DST)
UTC = timezone.utc
HERE = os.path.dirname(os.path.abspath(__file__))


class ApiError(Exception):
    def __init__(self, msg, status=400, **extra):
        super().__init__(msg)
        self.msg = msg
        self.status = status
        self.extra = extra          # extra JSON fields for the client, e.g. license_required


# ---------------------------------------------------------------- time
def now_dt():
    return datetime.now(UTC)


def iso(dt):
    return dt.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')


def now():
    return iso(now_dt())


def parse(s):
    return datetime.strptime(s, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=UTC)


def local_now():
    return now_dt().astimezone(TZ)


def today_local():
    return local_now().strftime('%Y-%m-%d')


def day_range(d1, d2=None):
    """Local (Baghdad) dates -> [start, end) in UTC ISO strings."""
    try:
        a = datetime.strptime(d1, '%Y-%m-%d').replace(tzinfo=TZ)
        b = datetime.strptime(d2 or d1, '%Y-%m-%d').replace(tzinfo=TZ) + timedelta(days=1)
    except (TypeError, ValueError):
        raise ApiError('تاريخ غير صالح، الصيغة المطلوبة YYYY-MM-DD')
    return iso(a), iso(b)


# ---------------------------------------------------------------- database
def get_db():
    if 'db' not in g:
        db = sqlite3.connect(current_app.config['DB_PATH'], timeout=15)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        g.db = db
    return g.db


def qall(sql, args=()):
    return [dict(r) for r in get_db().execute(sql, args).fetchall()]


def qone(sql, args=()):
    r = get_db().execute(sql, args).fetchone()
    return dict(r) if r else None


def run(sql, args=()):
    return get_db().execute(sql, args)


def commit():
    get_db().commit()


def migrate(db_path):
    os.makedirs(os.path.dirname(db_path) or '.', exist_ok=True)
    db = sqlite3.connect(db_path)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('CREATE TABLE IF NOT EXISTS schema_migrations(version TEXT PRIMARY KEY, applied_at TEXT)')
    done = {r[0] for r in db.execute('SELECT version FROM schema_migrations')}
    files = [('001_schema', os.path.join(HERE, 'schema.sql'))]
    mdir = os.path.join(HERE, 'migrations')
    if os.path.isdir(mdir):
        files += [(f[:-4], os.path.join(mdir, f)) for f in sorted(os.listdir(mdir)) if f.endswith('.sql')]
    for ver, path in files:
        if ver in done:
            continue
        with open(path, encoding='utf-8') as fh:
            db.executescript(fh.read())
        db.execute('INSERT INTO schema_migrations VALUES(?,?)', (ver, now()))
        db.commit()
    db.close()


# ---------------------------------------------------------------- passwords
def _b64(b):
    return base64.b64encode(b).decode()


def hash_pw(pw):
    salt = os.urandom(16)
    n, r, p = 2 ** 14, 8, 1
    h = hashlib.scrypt(pw.encode(), salt=salt, n=n, r=r, p=p, dklen=32, maxmem=64 * 1024 * 1024)
    return f'scrypt${n}${r}${p}${_b64(salt)}${_b64(h)}'


def check_pw(pw, stored):
    try:
        _, n, r, p, salt, h = stored.split('$')
        calc = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                              dklen=32, maxmem=64 * 1024 * 1024)
        return hmac.compare_digest(calc, base64.b64decode(h))
    except Exception:
        return False


DEFAULT_CATEGORIES = [('البراد', 'mini_bar'), ('العصائر الطبيعية', 'mini_bar'), ('الأراكيل', 'hookah'), ('التحلاية', 'mini_bar'), ('مشروبات الطاقة', 'mini_bar')]


def seed_categories(tid):
    """The ready-made sections every new lounge starts with (the owner can rename, add or archive them)."""
    for i, (name, dept) in enumerate(DEFAULT_CATEGORIES, 1):
        if not qone('SELECT 1 FROM categories WHERE tenant_id=? AND name=?', (tid, name)):
            run('INSERT INTO categories(tenant_id,name,department,sort) VALUES(?,?,?,?)', (tid, name, dept, i))


def default_paper(tid=None):
    """Paper width used for receipts/reports: the default printer's paper, else the lounge setting, else 80mm."""
    tid = tid or T()
    r = qone('SELECT paper FROM printers WHERE tenant_id=? AND active=1 AND is_default=1', (tid,))
    if r and r['paper'] in ('58', '80', 'A4'):
        return r['paper']
    v = setting('print_paper', tid)
    return v if v in ('58', '80', 'A4') else '80'


STRICT_PW_ROLES = ('platform_super_admin', 'developer_super_admin')   # these accounts always keep the strong rule
STRONG_PW_LEN = 10


def password_min(tenant_id=None, role=None):
    """Shortest password allowed for this account. The owner can lower it (down to 1) in Settings; platform/developer admins never get the relaxed rule."""
    if not tenant_id or role in STRICT_PW_ROLES:
        return STRONG_PW_LEN
    r = qone("SELECT value FROM settings WHERE tenant_id=? AND key='password_min_length'", (tenant_id,))
    try:
        n = int(r['value']) if r and r['value'] not in (None, '') else STRONG_PW_LEN
    except (TypeError, ValueError):
        n = STRONG_PW_LEN
    return min(max(n, 1), 32)


def _chars_ar(n):
    return 'حرف واحد' if n == 1 else 'حرفان' if n == 2 else f'{n} أحرف' if n <= 10 else f'{n} حرفاً'


def validate_password(pw, tenant_id=None, role=None):
    """Default = the strong rule (10+ characters, letters and digits). With a tenant, the owner's chosen minimum length applies instead;
    below 10 characters there is no letters-and-digits requirement."""
    if not isinstance(pw, str) or not pw.strip():
        raise ApiError('أدخل كلمة المرور')
    n = password_min(tenant_id, role)
    if len(pw) < n:
        raise ApiError(f'كلمة المرور يجب أن تكون {_chars_ar(n)} على الأقل')
    if n >= STRONG_PW_LEN and (pw.isdigit() or pw.isalpha()):
        raise ApiError('كلمة المرور يجب أن تجمع بين أحرف وأرقام (أو رموز)')
    if len(pw) > 200:
        raise ApiError('كلمة المرور طويلة جداً')


_AR_FIX = str.maketrans({'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ى': 'ي', 'ة': 'ه', 'ـ': ''})


def norm_name(s):
    s = re.sub(r'[ً-ْ]', '', (s or '').translate(_AR_FIX))
    return re.sub(r'\s+', ' ', s).strip().lower()


EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


def valid_email(e):
    if not isinstance(e, str) or not EMAIL_RE.match(e.strip()) or len(e) > 200:
        raise ApiError('البريد الإلكتروني غير صالح')
    return e.strip().lower()


# ---------------------------------------------------------------- rate limit
_hits = {}


def rate_limit(key, limit, window):
    t = time.time()
    lst = [x for x in _hits.get(key, []) if t - x < window]
    if len(lst) >= limit:
        raise ApiError('محاولات كثيرة، حاول مرة أخرى بعد قليل', 429)
    lst.append(t)
    _hits[key] = lst


def client_ip():
    if os.environ.get('IVAR_TRUST_PROXY') == '1':
        xf = request.headers.get('X-Forwarded-For', '')
        if xf:
            return xf.split(',')[0].strip()
    return request.remote_addr or ''


# ---------------------------------------------------------------- permissions
ACTIONS = ['view', 'create', 'edit', 'approve', 'export', 'delete', 'configure', 'manage']
ACTION_LABELS = {'view': 'عرض', 'create': 'إنشاء', 'edit': 'تعديل', 'approve': 'اعتماد',
                 'export': 'تصدير', 'delete': 'حذف', 'configure': 'إعداد', 'manage': 'إدارة'}
MODULES = {
    'dashboard': 'لوحة التحكم', 'sessions': 'جلسات الألعاب', 'devices': 'الأجهزة', 'pos': 'الكاشير',
    'products': 'المنتجات', 'inventory': 'المخزون', 'purchasing': 'المشتريات', 'suppliers': 'الموردون',
    'customers': 'العملاء', 'employees': 'الموظفون', 'attendance': 'الحضور', 'payroll': 'الرواتب',
    'expenses': 'المصاريف', 'assets': 'الأصول والصيانة', 'reports': 'التقارير', 'offers': 'العروض',
    'printers': 'الطابعات', 'settings': 'الإعدادات', 'users': 'المستخدمون والصلاحيات',
    'audit': 'سجل التدقيق', 'assistant': 'المساعد الذكي', 'maintenance': 'صيانة النظام', 'branches': 'الفروع',
    'kitchen': 'شاشة المطبخ والبار', 'bookings': 'الحجوزات', 'tournaments': 'البطولات', 'marketing': 'التسويق والعملاء',
    'cashboxes': 'الخزائن النقدية', 'imports': 'استيراد البيانات',
    'shifts': 'الدوام والمشتريات من الدخل',
    'checkout': 'المحاسبة وقبض المبالغ', 'performance': 'أداء الموظفين', 'license': 'الترخيص',
}
ROLE_DEFAULTS = {
    'dashboard': {'view'}, 'sessions': {'view', 'create', 'edit'}, 'devices': {'view'},
    'pos': {'view', 'create'}, 'products': {'view'}, 'customers': {'view', 'create'},
    'kitchen': {'view', 'edit'}, 'bookings': {'view', 'create', 'edit'}, 'tournaments': {'view'},
}
# an employee account only takes orders for the customer at the tables (and clocks in/out): no dashboard, kitchen, bookings, tournaments,
# customers or catalogue management. Employee and cashier permissions are fixed by account type.
EMPLOYEE_DEFAULTS = {'sessions': {'view', 'create'}, 'devices': {'view'}, 'pos': {'view', 'create'}, 'products': {'view'}}
JOBS = {'employee': 'موظف', 'cashier': 'كاشير'}
CASHIER_EXTRA = {'sessions': {'edit'}, 'checkout': {'view', 'create'}}
ROLES = {'owner': 'المالك', 'developer_super_admin': 'مطوّر النظام (Super Admin)', 'manager': 'مدير',
         'employee': 'موظف', 'platform_super_admin': 'مشرف المنصة'}
STATUSES = {'active': 'نشط', 'suspended': 'موقوف مؤقتاً', 'hidden': 'مخفي',
            'archived': 'مؤرشف', 'terminated': 'منتهي العمل'}


def role_label(u):
    """Employee accounts show their job: موظف or كاشير."""
    if u['role'] == 'employee' and u.get('job') in JOBS:
        return JOBS[u['job']]
    return ROLES.get(u['role'])


def perms_of(user):
    if user['role'] in ('owner', 'developer_super_admin'):
        p = {m: set(ACTIONS) for m in MODULES}
    elif user['role'] == 'platform_super_admin':
        # Platform administrators manage customer tenants, not a customer's business data.
        return {}
    elif user['role'] == 'employee':
        # Staff accounts have fixed, non-escalating profiles. Department and job title
        # never grant permissions; only the explicit account type (job) does.
        p = {m: set(a) for m, a in EMPLOYEE_DEFAULTS.items()}
        if user.get('job') == 'cashier':
            for m, a in CASHIER_EXTRA.items():
                p.setdefault(m, set()).update(a)
    else:
        base = ROLE_DEFAULTS
        p = {} if user.get('perm_mode') == 'custom' else {m: set(a) for m, a in base.items()}
        for r in qall('SELECT module,actions FROM user_permissions WHERE user_id=?', (user['id'],)):
            if r['module'] in MODULES:
                p.setdefault(r['module'], set()).update(a for a in r['actions'].split(',') if a in ACTIONS)
    # Per-customer feature switches apply to every role in that tenant, including its owner.
    # The platform operator's own tenant is never restricted by customer feature settings.
    if user.get('tenant_id') and not qone('SELECT 1 FROM platform_operators WHERE user_id=?', (user['id'],)):
        disabled = {r['feature_key'] for r in qall(
            'SELECT feature_key FROM tenant_features WHERE tenant_id=? AND enabled=0', (user['tenant_id'],))}
        for module in disabled:
            if module != 'license':
                p.pop(module, None)
    return p

def has(module, action='view'):
    return action in g.get('perms', {}).get(module, ())

def require_tenant_feature(tenant_id, feature):
    """Enforce a customer feature for both authenticated and public tenant endpoints."""
    row = qone('SELECT enabled FROM tenant_features WHERE tenant_id=? AND feature_key=?',
               (tenant_id, feature))
    if row and not row['enabled']:
        raise ApiError('هذه الميزة غير متاحة في نسخة الصالة', 403)


def require_feature(feature):
    """Reject direct API access when a tenant feature is hidden; the owner's own version is exempt."""
    if not g.get('user'):
        return
    is_operator = bool(qone('SELECT 1 FROM platform_operators WHERE user_id=?', (g.user['id'],)))
    if is_operator and not getattr(g, 'preview_tenant_id', None):
        return
    require_tenant_feature(T(), feature)


def _require_route_feature():
    path = request.path
    if path in ('/api/me/attendance', '/api/me/checkin', '/api/me/break', '/api/me/checkout'):
        require_feature('attendance')
    elif path.startswith('/api/performance'):
        require_feature('performance')
    elif path.startswith('/api/license/'):
        return  # licensing is a mandatory system control, not an optional business module


def T():
    preview_tid = getattr(g, 'preview_tenant_id', None)
    return preview_tid if preview_tid is not None else g.user['tenant_id']


def need(module, action='view'):
    def deco(f):
        @wraps(f)
        def w(*a, **k):
            if not g.get('user'):
                raise ApiError('يجب تسجيل الدخول', 401)
            _require_route_feature()
            if not has(module, action):
                raise ApiError('لا تملك صلاحية لهذا الإجراء', 403)
            return f(*a, **k)
        return w
    return deco


def login_required(f):
    @wraps(f)
    def w(*a, **k):
        if not g.get('user'):
            raise ApiError('يجب تسجيل الدخول', 401)
        _require_route_feature()
        return f(*a, **k)
    return w


def owner_or_dev(f):
    @wraps(f)
    def w(*a, **k):
        if not g.get('user'):
            raise ApiError('يجب تسجيل الدخول', 401)
        _require_route_feature()
        if g.user['role'] not in ('owner', 'developer_super_admin'):
            raise ApiError('هذا الإجراء للمالك أو مطوّر النظام فقط', 403)
        # Owner-only endpoints still obey the customer-wide module visibility switches.
        path = request.path
        module = ('users' if path.startswith('/api/users') else
                  'employees' if path.startswith('/api/employees') else
                  'license' if path.startswith('/api/license') else None)
        if module and not has(module, 'view'):
            raise ApiError('هذه الميزة غير متاحة في نسخة الصالة', 403)
        return f(*a, **k)
    return w


# ---------------------------------------------------------------- sessions
SESSION_DAYS = 14


def create_session(user_id):
    tok = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(16)
    run('INSERT INTO sessions(token_hash,user_id,csrf,created_at,last_seen,expires_at,ip,user_agent) '
        'VALUES(?,?,?,?,?,?,?,?)',
        (hashlib.sha256(tok.encode()).hexdigest(), user_id, csrf, now(), now(),
         iso(now_dt() + timedelta(days=SESSION_DAYS)), client_ip(), (request.headers.get('User-Agent') or '')[:200]))
    return tok, csrf


def revoke_user_sessions(user_id, except_id=None):
    run('UPDATE sessions SET revoked=1 WHERE user_id=? AND revoked=0 AND id IS NOT ?', (user_id, except_id))


def erase_user(uid):
    """Wipe a login for good: password, e-mail, phone, permissions, tokens and every open session. The row stays as a
    name-only tombstone so old invoices, shift reports and the audit log still say who served the customer."""
    run("UPDATE users SET status='archived',deleted_at=?,name_norm=?,email=NULL,email_verified=0,phone=NULL,password_hash=?,"
        "must_change_password=0,failed_logins=0,locked_until=NULL WHERE id=?",
        (now(), '~deleted~%d' % uid, hash_pw(secrets.token_urlsafe(32)), uid))
    run('DELETE FROM user_permissions WHERE user_id=?', (uid,))
    run('DELETE FROM email_tokens WHERE user_id=?', (uid,))
    revoke_user_sessions(uid)


def set_cookie(resp, tok):
    resp.set_cookie('ivar_session', tok, max_age=SESSION_DAYS * 86400, httponly=True,
                    secure=not current_app.config['DEV'], samesite='Lax', path='/')


# ---------------------------------------------------------------- audit
_SECRET_KEY = re.compile(r'pass|hash|token|secret', re.I)


def _clean(obj):
    if isinstance(obj, dict):
        return {k: ('***' if _SECRET_KEY.search(k) else _clean(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_clean(x) for x in obj]
    return obj


def audit(action, entity=None, entity_id=None, old=None, new=None, reason=None, user_id=None, tenant_id=None):
    u = g.get('user') or {}
    run('INSERT INTO audit_log(tenant_id,user_id,action,entity,entity_id,old_json,new_json,reason,ip,user_agent,created_at) '
        'VALUES(?,?,?,?,?,?,?,?,?,?,?)',
        (tenant_id if tenant_id is not None else u.get('tenant_id'),
         user_id if user_id is not None else u.get('id'), action, entity,
         None if entity_id is None else str(entity_id),
         json.dumps(_clean(old), ensure_ascii=False, default=str) if old is not None else None,
         json.dumps(_clean(new), ensure_ascii=False, default=str) if new is not None else None,
         reason, client_ip(), (request.headers.get('User-Agent') or '')[:200], now()))


# ---------------------------------------------------------------- settings
SETTING_DEFAULTS = {
    'business_name': 'IVAR GAMING', 'currency': 'IQD', 'business_hours': '', 'shift_start': '16:00',
    'shift_hours': '8', 'late_grace_minutes': '10', 'billing_rounding': '250',
    'max_employee_discount_pct': '10', 'overtime_multiplier': '1.5', 'default_warehouse_id': '',
    'cash_diff_alert': '5000', 'loyalty_iqd_per_point': '1000', 'loyalty_point_value': '50',
    'receipt_header': '', 'receipt_footer': 'شكراً لزيارتكم', 'print_paper': '80',      # what the printed receipt / shift report show
    'password_min_length': '10', 'login_show_staff': '0',     # owner-only: shortest allowed password; staff names on the login screen
    'wa_tpl_birthday': 'كل عام وأنت بخير {name} 🎉 فريق {lounge} يتمنى لك يوماً سعيداً، ننتظرك عندنا.',
    'wa_tpl_winback': 'اشتقنالك {name}! 🎮 صارت فترة من آخر زيارة لك في {lounge}. ننتظرك قريباً.',
    'wa_tpl_offer': 'عرض خاص لك {name} من {lounge}: ',
    'wa_tpl_tournament': '{name}، عندنا بطولة جديدة في {lounge}. سجّل اسمك واشترك بالمنافسة!',
    'perf_weights': json.dumps({'sales': 30, 'attraction': 25, 'additional': 15, 'satisfaction': 10,
                                'attendance': 10, 'quality': 10}),
}


def setting(key, tenant_id=None):
    tid = tenant_id if tenant_id is not None else T()
    r = qone('SELECT value FROM settings WHERE tenant_id=? AND key=?', (tid, key))
    return r['value'] if r and r['value'] is not None else SETTING_DEFAULTS.get(key, '')


# ---------------------------------------------------------------- email
def send_email(to, subject, body, html=None):
    """Queue the email and try real SMTP delivery. Returns True only if actually sent."""
    # The body (which may contain one-time links) is never stored; only delivery metadata is kept.
    cur = run('INSERT INTO email_outbox(to_addr,subject,body,status,created_at) VALUES(?,?,?,?,?)',
              (to, subject, '', 'queued', now()))
    oid = cur.lastrowid
    host = os.environ.get('SMTP_HOST')
    if not host:
        current_app.logger.error('SMTP delivery unavailable: SMTP_HOST is not set in the running server process')
        run('UPDATE email_outbox SET status=?,error=? WHERE id=?', ('unsent', 'SMTP not configured', oid))
        return False
    try:
        msg = EmailMessage()
        msg['From'] = os.environ.get('SMTP_FROM') or os.environ.get('SMTP_USER') or 'no-reply@localhost'
        msg['To'] = to
        msg['Subject'] = subject
        msg.set_content(body)
        if html:
            msg.add_alternative(html, subtype='html')
        port = int(os.environ.get('SMTP_PORT', '587'))
        mode = (os.environ.get('SMTP_SECURITY') or ('ssl' if port == 465 else 'starttls')).lower()   # starttls (default) | ssl | none (local relay only)
        if mode == 'ssl':
            s = smtplib.SMTP_SSL(host, port, timeout=10)
        else:
            s = smtplib.SMTP(host, port, timeout=10)
            if mode != 'none':
                s.starttls()
        if os.environ.get('SMTP_USER'):
            s.login(os.environ['SMTP_USER'], os.environ.get('SMTP_PASS', ''))
        s.send_message(msg)
        s.quit()
        run('UPDATE email_outbox SET status=? WHERE id=?', ('sent', oid))
        return True
    except Exception as e:  # noqa: BLE001
        # Keep the real failure in the server log; the API intentionally returns a generic message.
        # Failed HTTP requests roll back the request DB transaction, so the outbox row may not persist.
        current_app.logger.exception('SMTP delivery failed (%s)', type(e).__name__)
        run('UPDATE email_outbox SET status=?,error=? WHERE id=?', ('failed', str(e)[:300], oid))
        return False


def public_base_url():
    """The address people outside this server use, for links inside emails. Returns None when it cannot be known safely.

    Order: IVAR_BASE_URL (set it in production) -> the GitHub Codespace address built from the Codespace's own variables
    (stays correct when the Codespace is recreated) -> the address of the current request, but only when that is
    localhost or a plain IP (never a name taken from a request header, so a forged Host header cannot redirect the links).
    """
    env = (os.environ.get('IVAR_BASE_URL') or '').strip().rstrip('/')
    if env:
        return env
    name, dom = os.environ.get('CODESPACE_NAME'), os.environ.get('GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN')
    if name and dom:
        port = (request.environ.get('SERVER_PORT') if has_request_context() else '') or os.environ.get('IVAR_PORT') or '8000'
        return f'https://{name}-{port}.{dom}'
    if has_request_context():
        host = request.host
        hn = host.rsplit(':', 1)[0] if not host.startswith('[') else host[1:host.index(']')]
        local = hn == 'localhost'
        if not local:
            try:
                ipaddress.ip_address(hn)
                local = True
            except ValueError:
                pass
        if local:
            return f'{request.scheme}://{host}'
    return None


def go_link(kind, token):
    """Link for an emailed one-time token. A real path (not a #fragment) so it survives sign-in redirects and mail apps;
    /go/<kind>/<token> forwards to the page that uses the token."""
    base = public_base_url()
    if not base:
        current_app.logger.error('Cannot build an email link: set IVAR_BASE_URL to the public address of the site')
        return None
    return f'{base}/go/{kind}/{token}'


def send_link_email(to, subject, intro, button, kind, token, note='الرابط يعمل مرة واحدة فقط.'):
    """Email with a big button + the plain link underneath. Returns (sent, link); link is None when no safe address is known."""
    link = go_link(kind, token)
    if not link:
        return False, None
    e = htmllib.escape
    text = f'{intro}\n\n{button}:\n{link}\n\n{note}\nإذا لم تطلب هذا الإجراء تجاهل الرسالة.'
    page = (f'<!doctype html><html lang="ar" dir="rtl"><body style="margin:0;padding:20px;background:#eef0f7;font-family:Tahoma,Arial,sans-serif">'
            f'<div style="max-width:480px;margin:0 auto;background:#fff;border-radius:14px;padding:26px;text-align:right;direction:rtl;color:#1b1f3b">'
            f'<h2 style="margin:0 0 14px;color:#6d28d9">IVAR GAMING</h2><p style="font-size:16px;line-height:1.8;margin:0 0 20px">{e(intro)}</p>'
            f'<p style="text-align:center;margin:0 0 22px"><a href="{e(link)}" style="display:inline-block;background:#7c3aed;color:#fff;'
            f'padding:14px 30px;border-radius:10px;text-decoration:none;font-weight:bold;font-size:16px">{e(button)}</a></p>'
            f'<p style="font-size:13px;color:#555;margin:0 0 6px">إذا الزر ما اشتغل، انسخ الرابط التالي وافتحه بالمتصفح:</p>'
            f'<p dir="ltr" style="font-size:12px;word-break:break-all;text-align:left;margin:0 0 16px"><a href="{e(link)}">{e(link)}</a></p>'
            f'<p style="font-size:12px;color:#777;margin:0">{e(note)} إذا لم تطلب هذا الإجراء تجاهل الرسالة.</p></div></body></html>')
    return send_email(to, subject, text, page), link


def make_token(user_id, kind, new_email=None, hours=2):
    tok = secrets.token_urlsafe(32)
    run('INSERT INTO email_tokens(user_id,kind,new_email,token_hash,expires_at) VALUES(?,?,?,?,?)',
        (user_id, kind, new_email, hashlib.sha256(tok.encode()).hexdigest(), iso(now_dt() + timedelta(hours=hours))))
    return tok


def use_token(tok, kind):
    h = hashlib.sha256((tok or '').encode()).hexdigest()
    r = qone('SELECT * FROM email_tokens WHERE token_hash=? AND kind=? AND used_at IS NULL AND expires_at>?',
             (h, kind, now()))
    if not r:
        raise ApiError('الرابط غير صالح أو انتهت صلاحيته')
    run('UPDATE email_tokens SET used_at=? WHERE id=?', (now(), r['id']))
    return r


# ---------------------------------------------------------------- request helpers
def body():
    d = request.get_json(silent=True)
    if not isinstance(d, dict):
        raise ApiError('البيانات المرسلة غير صالحة')
    return d


def to_int(v, label='القيمة', minimum=None):
    try:
        if isinstance(v, bool):
            raise ValueError
        n = int(round(float(v)))
    except (TypeError, ValueError):
        raise ApiError(f'{label} غير صالحة')
    if minimum is not None and n < minimum:
        raise ApiError(f'{label} يجب ألا تقل عن {minimum}')
    return n


def to_num(v, label='القيمة', minimum=None):
    try:
        if isinstance(v, bool):
            raise ValueError
        n = float(v)
    except (TypeError, ValueError):
        raise ApiError(f'{label} غير صالحة')
    if n != n or n in (float('inf'), float('-inf')):
        raise ApiError(f'{label} غير صالحة')
    if minimum is not None and n < minimum:
        raise ApiError(f'{label} يجب ألا تقل عن {minimum}')
    return n


def own(table, rid, label='السجل', extra=''):
    """Fetch a row by id guaranteeing it belongs to the caller's tenant (IDOR protection)."""
    if rid is None:
        raise ApiError(f'{label} مطلوب')
    r = qone(f'SELECT * FROM {table} WHERE id=? AND tenant_id=? {extra}', (rid, T()))
    if not r:
        raise ApiError(f'{label} غير موجود', 404)
    return r



def _tenant_license_request_guard():
    """Enforce one-device licensing for every authenticated customer API request."""
    if not g.get('user') or current_app.testing:
        return
    if qone('SELECT 1 FROM platform_operators WHERE user_id=?', (g.user['id'],)):
        return
    tid = g.user.get('tenant_id')
    if not tid:
        return
    lic = qone('SELECT * FROM tenant_licenses WHERE tenant_id=?', (tid,))
    if not lic:
        return
    path = request.path
    status = lic['status']
    # Merely deploying the licensing schema must never lock existing customers out.
    # Enforcement starts only after the platform operator explicitly issues a code (pending).
    if status == 'unissued':
        return
    if status != 'active':
        allowed = {'/api/me', '/api/status', '/api/login', '/api/logout', '/api/account/password',
                   '/api/license/status', '/api/license/customer/status',
                   '/api/license/customer/challenge', '/api/license/customer/activate'}
        if path in allowed and status == 'pending':
            return
        if path in {'/api/me', '/api/status', '/api/logout', '/api/license/status', '/api/license/customer/status'} and status == 'suspended':
            return
        raise ApiError('نسخة الصالة غير مفعّلة على جهاز. أدخل كود التفعيل من قسم الترخيص.', 402,
                       tenant_license_required=True)
    if path in {'/api/license/customer/status', '/api/status', '/api/logout'}:
        return
    try:
        public_value = request.headers.get('X-IVAR-Device-Public-Key', '')
        signature_value = request.headers.get('X-IVAR-Device-Signature', '')
        public_key = base64.urlsafe_b64decode(public_value + '=' * (-len(public_value) % 4))
        signature = base64.urlsafe_b64decode(signature_value + '=' * (-len(signature_value) % 4))
        timestamp = int(request.headers.get('X-IVAR-Device-Timestamp', '0'))
        nonce = request.headers.get('X-IVAR-Device-Nonce', '')
        algorithm = request.headers.get('X-IVAR-Device-Algorithm', 'Ed25519')
    except Exception:
        raise ApiError('تعذّر إثبات هوية الجهاز. شغّل مساعد IVAR Device Helper.', 403,
                       device_proof_required=True)
    expected_algorithm = lic.get('active_algorithm') or 'Ed25519'
    valid_lengths = ((len(public_key) == 32 and len(signature) == 64) if expected_algorithm == 'Ed25519'
                    else (80 <= len(public_key) <= 160 and 64 <= len(signature) <= 80) if expected_algorithm == 'ES256'
                    else False)
    if (hashlib.sha256(public_key).hexdigest() != lic.get('active_device_id') or
            base64.urlsafe_b64encode(public_key).decode().rstrip('=') != lic.get('active_public_key')):
        raise ApiError('هذا الجهاز غير مرتبط بترخيص الصالة. اطلب كود استبدال الجهاز من مزوّد النظام.', 403,
                       device_not_bound=True)
    if (algorithm != expected_algorithm or not valid_lengths or
            not re.fullmatch(r'[0-9a-fA-F-]{32,64}', nonce) or
            abs(int(time.time() * 1000) - timestamp) > 300000):
        raise ApiError('تعذّر إثبات هوية الجهاز. تحقق من مساعد IVAR Device Helper.', 403,
                       device_proof_required=True)
    query = request.query_string.decode('latin-1')
    body_hash = hashlib.sha256(request.get_data(cache=True) or b'').hexdigest()
    message = (f'IVAR-API-REQUEST-v1\\n{request.method}\\n{request.path}\\n{query}\\n'
               f'{timestamp}\\n{nonce}\\n{body_hash}').encode('utf-8')
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        if expected_algorithm == 'Ed25519':
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
            Ed25519PublicKey.from_public_bytes(public_key).verify(signature, message)
        elif expected_algorithm == 'ES256':
            parsed_public = serialization.load_der_public_key(public_key)
            if not isinstance(parsed_public, ec.EllipticCurvePublicKey) or not isinstance(parsed_public.curve, ec.SECP256R1):
                raise ValueError('curve')
            parsed_public.verify(signature, message, ec.ECDSA(hashes.SHA256()))
        else:
            raise ValueError('algorithm')
    except Exception:
        raise ApiError('فشل التحقق من توقيع الجهاز. أعد تحميل الصفحة وحاول مرة أخرى.', 403,
                       device_proof_required=True)
    run('DELETE FROM tenant_license_request_nonces WHERE created_at<?',
        (iso(now_dt() - timedelta(minutes=10)),))
    inserted = run('INSERT OR IGNORE INTO tenant_license_request_nonces(nonce,tenant_id,created_at) VALUES(?,?,?)',
                   (nonce, tid, now()))
    if inserted.rowcount != 1:
        raise ApiError('تم رفض طلب مكرر لحماية الترخيص.', 403, device_proof_required=True)



def init_app(app):
    app.config.setdefault('DEV', os.environ.get('IVAR_DEV') == '1')
    app.config.setdefault('DB_PATH', os.environ.get('IVAR_DB') or os.path.join(os.path.dirname(HERE), 'instance', 'ivar.db'))
    app.config.setdefault('UPLOAD_DIR', os.environ.get('IVAR_UPLOADS') or os.path.join(os.path.dirname(HERE), 'instance', 'uploads'))
    app.config.setdefault('BACKUP_DIR', os.environ.get('IVAR_BACKUPS') or os.path.join(os.path.dirname(HERE), 'instance', 'backups'))
    app.config['MAX_CONTENT_LENGTH'] = 10 * 1024 * 1024
    migrate(app.config['DB_PATH'])

    PUBLIC_POST = {'/api/login', '/api/setup', '/api/password/forgot', '/api/password/reset',
                   '/api/account/email/confirm', '/api/public/order', '/api/license/activate'}
    ALLOWED_WHEN_MUST_CHANGE = {'/api/me', '/api/account/password', '/api/logout', '/api/status'}   # status is public info the page needs to start

    @app.before_request
    def _load():
        g.user = None
        g.sess = None
        g.perms = {}
        g.preview_tenant_id = None
        g.preview_tenant_name = None
        if not request.path.startswith('/api/'):
            return
        tok = request.cookies.get('ivar_session')
        if tok:
            h = hashlib.sha256(tok.encode()).hexdigest()
            s = qone('SELECT * FROM sessions WHERE token_hash=? AND revoked=0 AND expires_at>?', (h, now()))
            if s:
                u = qone('SELECT * FROM users WHERE id=?', (s['user_id'],))
                tn = qone('SELECT status FROM tenants WHERE id=?', (u['tenant_id'],)) if u and u['tenant_id'] else None
                if u and u['status'] == 'active' and (tn is None or tn['status'] == 'active'):
                    g.user, g.sess, g.perms = u, s, perms_of(u)
                    run('UPDATE sessions SET last_seen=? WHERE id=?', (now(), s['id']))
        _tenant_license_request_guard()
        preview_token = request.headers.get('X-IVAR-Preview', '').strip()
        if preview_token:
            if not g.user or not qone('SELECT 1 FROM platform_operators WHERE user_id=?', (g.user['id'],)):
                raise ApiError('رمز المعاينة غير صالح', 403)
            digest = hashlib.sha256(preview_token.encode()).hexdigest()
            preview = qone('SELECT tenant_id FROM platform_preview_tokens WHERE token_hash=? AND operator_user_id=? AND expires_at>?',
                           (digest, g.user['id'], now()))
            if not preview:
                raise ApiError('انتهت صلاحية المعاينة أو أن الرابط غير صالح', 403)
            g.preview_tenant_id = preview['tenant_id']
            tenant = qone('SELECT name FROM tenants WHERE id=?', (g.preview_tenant_id,))
            g.preview_tenant_name = tenant['name'] if tenant else ''
            # Preview the tenant as its owner, then apply the exact customer feature profile.
            preview_user = dict(g.user)
            preview_user.update({'role': 'owner', 'tenant_id': g.preview_tenant_id, 'perm_mode': None})
            g.perms = perms_of(preview_user)
            disabled = {r['feature_key'] for r in qall(
                'SELECT feature_key FROM tenant_features WHERE tenant_id=? AND enabled=0', (g.preview_tenant_id,))}
            for module in disabled:
                g.perms.pop(module, None)
            if ((request.path.startswith('/api/platform/') and request.path != '/api/platform/preview/exit')
                    or request.path.startswith('/api/account/')):
                raise ApiError('هذه الصفحة غير متاحة أثناء معاينة نسخة الزبون', 403)
            if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') and request.path != '/api/platform/preview/exit':
                raise ApiError('المعاينة للقراءة فقط ولا تسمح بتغيير بيانات الزبون', 403)
        # Staff may change only their own password; profile, email and session-management APIs stay owner-only.
        if (g.user and g.user['role'] == 'employee' and request.path.startswith('/api/account/')
                and request.path != '/api/account/password'):
            raise ApiError('هذا القسم غير متاح لحساب الموظف أو الكاشير', 403)
        if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') and request.path not in PUBLIC_POST:
            if g.user and not hmac.compare_digest(request.headers.get('X-CSRF-Token', ''), g.sess['csrf']):
                raise ApiError('رمز الحماية غير صالح، أعد تحميل الصفحة', 403)
        if g.user and g.user['must_change_password'] and request.path not in ALLOWED_WHEN_MUST_CHANGE:
            raise ApiError('يجب تغيير كلمة المرور المؤقتة أولاً', 403)

    @app.after_request
    def _finish(resp):
        db = g.pop('db', None)
        if db is not None:
            try:
                if resp.status_code < 400:
                    db.commit()
                else:
                    db.rollback()
            finally:
                db.close()
        resp.headers['X-Content-Type-Options'] = 'nosniff'
        resp.headers['X-Frame-Options'] = 'DENY'
        resp.headers.setdefault('Referrer-Policy', 'same-origin')       # a route may choose a stricter policy (the /go/ email links use no-referrer)
        resp.headers['Content-Security-Policy'] = (
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; "
            "script-src 'self'; connect-src 'self' http://127.0.0.1:38471 http://localhost:38471; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        if request.path.startswith('/api/'):
            resp.headers['Cache-Control'] = 'no-store'
        return resp

    @app.errorhandler(ApiError)
    def _api_error(e):
        return jsonify({'error': e.msg, **e.extra}), e.status

    @app.errorhandler(404)
    def _nf(e):
        if request.path.startswith('/api/'):
            return jsonify({'error': 'غير موجود'}), 404
        return e

    @app.errorhandler(413)
    def _big(e):
        return jsonify({'error': 'الملف كبير جداً (الحد الأقصى 10 ميغابايت)'}), 413

    @app.errorhandler(sqlite3.IntegrityError)
    def _integrity(e):
        return jsonify({'error': 'البيانات تتعارض مع سجل موجود أو ناقصة'}), 409

    @app.errorhandler(500)
    def _err(e):
        app.logger.exception('server error')
        return jsonify({'error': 'خطأ داخلي في الخادم'}), 500
