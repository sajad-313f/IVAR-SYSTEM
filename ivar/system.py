"""Business assistant (rule-based, reads real data), system maintenance/backups, platform (SaaS) admin."""
import base64
import hashlib
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta

from flask import Blueprint, current_app, g, jsonify, request, send_file

from .core import (ApiError, T, TZ, audit, body, day_range, has, hash_pw, iso, local_now, make_token, need, login_required, client_ip, rate_limit, send_link_email, now, now_dt,
                   own, qall, qone, run, seed_categories, send_email, to_int, today_local, SETTING_DEFAULTS, MODULES)
from .hr import performance_data, period_range
from .inventory import items_list
from .reports import game_usage, peak_hours, summary, top_products

bp = Blueprint('sys', __name__, url_prefix='/api')


# ================================================================ assistant
_FIX = str.maketrans({'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ى': 'ي', 'ة': 'ه', 'ؤ': 'و', 'ئ': 'ي'})


def _n(s):
    return re.sub(r'[ً-ْـ]', '', (s or '').translate(_FIX)).lower()


def fmt(n):
    return f'{int(round(n)):,} د.ع'


def _period(q):
    t = today_local()
    d = datetime.strptime(t, '%Y-%m-%d')
    if 'اليوم' in q:
        return t, t, 'اليوم'
    if 'الاسبوع' in q or 'اسبوع' in q:
        return (d - timedelta(days=6)).strftime('%Y-%m-%d'), t, 'آخر 7 أيام'
    if 'السنه' in q or 'العام' in q:
        return d.replace(month=1, day=1).strftime('%Y-%m-%d'), t, 'هذه السنة'
    return d.replace(day=1).strftime('%Y-%m-%d'), t, 'هذا الشهر'


def _deny(mod):
    return {'answer': 'لا تملك صلاحية الاطلاع على هذه البيانات.', 'source': mod, 'kind': 'denied'}


@bp.post('/assistant')
@need('assistant', 'view')
def assistant():
    q = _n(body().get('question'))
    if len(q) < 2:
        raise ApiError('اكتب سؤالك')
    d1, d2, label = _period(q)
    a, b = day_range(d1, d2)

    if ('ربح' in q and ('شكد' in q or 'كم' in q or 'اليوم' in q)) and 'ليش' not in q and 'انخفض' not in q:
        if not has('reports', 'view'):
            return jsonify(_deny('reports'))
        if 'اليوم' not in q and 'الشهر' not in q and 'الاسبوع' not in q:
            d1 = d2 = today_local()
            label = 'اليوم'
        s = summary(d1, d2)
        return jsonify({'answer': f'{label}: الإيراد {fmt(s["revenue"])}، كلفة البضاعة {fmt(s["cogs"])}، الربح الإجمالي {fmt(s["gross_profit"])}. '
                                  f'بعد المصاريف التشغيلية ({fmt(s["operating_expenses"])}) والرواتب المدفوعة ({fmt(s["payroll_paid"])}) '
                                  f'والهدر ({fmt(s["waste_cost"])}) يكون الربح التشغيلي {fmt(s["operating_profit"])}.',
                        'period': f'{d1} → {d2}', 'source': 'الفواتير المكتملة والمرتجعات والمصاريف والرواتب المدفوعة', 'kind': 'fact',
                        'note': 'خدمات اللعب لا تُسجَّل لها كلفة بضاعة، لذلك الربح الإجمالي قد يبدو مرتفعاً.'})

    if 'ليش' in q and ('انخفض' in q or 'قل' in q or 'نزل' in q):
        if not has('reports', 'view'):
            return jsonify(_deny('reports'))
        days = (datetime.strptime(d2, '%Y-%m-%d') - datetime.strptime(d1, '%Y-%m-%d')).days + 1
        p2 = (datetime.strptime(d1, '%Y-%m-%d') - timedelta(days=1)).strftime('%Y-%m-%d')
        p1 = (datetime.strptime(p2, '%Y-%m-%d') - timedelta(days=days - 1)).strftime('%Y-%m-%d')
        cur, prev = summary(d1, d2), summary(p1, p2)
        keys = [('revenue', 'الإيراد'), ('cogs', 'كلفة البضاعة'), ('discounts', 'الخصومات'), ('returns', 'المرتجعات'),
                ('operating_expenses', 'المصاريف'), ('waste_cost', 'الهدر'), ('orders', 'عدد الفواتير')]
        diffs = [f'{n}: {fmt(cur[k]) if k != "orders" else cur[k]} مقابل {fmt(prev[k]) if k != "orders" else prev[k]}' for k, n in keys]
        change = cur['gross_profit'] - prev['gross_profit']
        movers = sorted(keys[:-1], key=lambda kn: -abs(cur[kn[0]] - prev[kn[0]]))[:2]
        return jsonify({'answer': f'الربح الإجمالي {label} {fmt(cur["gross_profit"])} مقابل {fmt(prev["gross_profit"])} للفترة السابقة ({p1} → {p2}) '
                                  f'— التغيّر {fmt(change)}. أكبر التغيّرات: {" و".join(n for _, n in movers)}. التفاصيل: ' + '؛ '.join(diffs),
                        'period': f'{d1} → {d2} مقارنة بـ {p1} → {p2}', 'source': 'ملخص مالي من السجلات', 'kind': 'analysis',
                        'note': 'هذا تحليل لمؤشرات مسجّلة وليس تأكيداً للسبب الفعلي.'})

    if 'اكثر' in q and 'منتج' in q:
        if not has('reports', 'view'):
            return jsonify(_deny('reports'))
        rows = top_products(a, b, 5)
        if not rows:
            return jsonify({'answer': f'لا توجد مبيعات منتجات {label}.', 'period': f'{d1} → {d2}', 'source': 'order_items', 'kind': 'fact'})
        return jsonify({'answer': f'أكثر المنتجات مبيعاً {label}: ' + '؛ '.join(f'{r["name"]} ({r["units"]:g} وحدة، {fmt(r["revenue"])})' for r in rows),
                        'period': f'{d1} → {d2}', 'source': 'الفواتير المكتملة', 'kind': 'fact'})

    if 'موظف' in q and ('فرق' in q or 'اداء' in q):
        if not has('reports', 'view'):
            return jsonify(_deny('reports'))
        rows = performance_data(d1, d2)
        if not rows:
            return jsonify({'answer': 'لا يوجد موظفون بحسابات دخول لمقارنتهم.', 'source': 'employees', 'kind': 'fact'})
        rows.sort(key=lambda r: -r['score'])
        return jsonify({'answer': f'مقارنة الأداء {label} (درجة 0-100 مُسوّاة حسب ساعات العمل عند توفر الحضور): ' +
                                  '؛ '.join(f'{r["name"]}: {r["score"]} (مبيعات {fmt(r["sales"])}، جلسات {r["sessions"]})' for r in rows),
                        'period': f'{d1} → {d2}', 'source': 'سجلات البيع والجلسات والحضور والتقييم', 'kind': 'fact',
                        'note': 'مؤشر للمراجعة وليس حكماً على الموظف.'})

    if 'موظف' in q and ('يبيع' in q or 'مبيعا' in q):
        if not has('reports', 'view'):
            return jsonify(_deny('reports'))
        rows = sorted(performance_data(d1, d2), key=lambda r: -r['sales'])[:3]
        if not rows or not rows[0]['sales']:
            return jsonify({'answer': f'لا توجد مبيعات موثّقة بأسماء الموظفين {label}.', 'source': 'orders', 'kind': 'fact'})
        return jsonify({'answer': f'الأعلى مبيعاً {label}: ' + '؛ '.join(f'{r["name"]} ({fmt(r["sales"])}، {r["invoices"]} فاتورة)' for r in rows),
                        'period': f'{d1} → {d2}', 'source': 'الفواتير المكتملة المنسوبة لموظف', 'kind': 'fact'})

    if 'موظف' in q and ('يجذب' in q or 'زبائن' in q or 'عملاء' in q):
        if not has('reports', 'view'):
            return jsonify(_deny('reports'))
        rows = sorted(performance_data(d1, d2), key=lambda r: -r['attraction'])[:3]
        if not rows or not rows[0]['attraction']:
            return jsonify({'answer': f'لا توجد بيانات جذب زبائن {label}.', 'source': 'sessions/customers', 'kind': 'fact'})
        return jsonify({'answer': f'الأكثر جذباً {label} (جلسات + حجوزات + عملاء جدد): ' +
                                  '؛ '.join(f'{r["name"]} ({r["attraction"]})' for r in rows),
                        'period': f'{d1} → {d2}', 'source': 'الجلسات والحجوزات والعملاء المسجّلون', 'kind': 'fact'})

    if 'لعبه' in q:
        if not has('reports', 'view'):
            return jsonify(_deny('reports'))
        rows = game_usage(a, b)[:5]
        if not rows:
            return jsonify({'answer': f'لا توجد جلسات بألعاب محددة {label}.', 'source': 'game_sessions', 'kind': 'fact'})
        return jsonify({'answer': f'أكثر الألعاب استخداماً {label}: ' + '؛ '.join(f'{r["game"]} ({r["sessions"]} جلسة، {r["hours"]} ساعة)' for r in rows),
                        'period': f'{d1} → {d2}', 'source': 'الجلسات المنتهية', 'kind': 'fact',
                        'note': 'اختيار اللعبة يدوي عند بدء الجلسة.'})

    if 'نفاد' in q or ('قريب' in q and 'منتج' in q):
        if not has('inventory', 'view'):
            return jsonify(_deny('inventory'))
        low = [i for i in items_list().get_json()['items'] if i['low']]
        return jsonify({'answer': 'مواد قريبة من النفاد: ' + '؛ '.join(f'{i["name"]} ({i["qty"]:g} {i["unit"]} من حد أدنى {i["min_stock"]:g})' for i in low)
                        if low else 'لا توجد مواد تحت الحد الأدنى حالياً.', 'source': 'المخزون الحالي والحد الأدنى', 'kind': 'fact'})

    if 'اشتري' in q or 'شراء' in q:
        if not has('inventory', 'view'):
            return jsonify(_deny('inventory'))
        a7 = iso(now_dt() - timedelta(days=7))
        used = {r['item_id']: -r['q'] for r in qall("SELECT item_id,SUM(qty_delta) q FROM stock_moves WHERE tenant_id=? AND qty_delta<0 "
                                                       "AND reason IN ('sale','waste','spoilage') AND created_at>=? GROUP BY item_id", (T(), a7))}
        need_l = []
        for i in items_list().get_json()['items']:
            want = max(used.get(i['id'], 0) - max(i['qty'], 0), i['min_stock'] - i['qty'], 0)
            if want > 0:
                need_l.append(f'{i["name"]}: ~{want:.1f} {i["unit"]}')
        return jsonify({'answer': 'تقدير مشتريات الأسبوع القادم: ' + '؛ '.join(need_l) if need_l else 'المخزون يغطي استهلاك آخر 7 أيام ولا توجد مواد تحت الحد الأدنى.',
                        'source': 'استهلاك آخر 7 أيام مقابل المخزون الحالي', 'kind': 'estimate',
                        'note': 'تقدير يفترض أن الأسبوع القادم يشبه الأسبوع الماضي.'})

    if 'زخم' in q or ('اوقات' in q):
        if not has('reports', 'view'):
            return jsonify(_deny('reports'))
        a30 = iso(now_dt() - timedelta(days=30))
        c = peak_hours(a30, now())
        if not c:
            return jsonify({'answer': 'لا توجد بيانات كافية لتحديد أوقات الزخم.', 'source': 'orders/sessions', 'kind': 'fact'})
        top = c.most_common(3)
        return jsonify({'answer': 'أوقات الزخم (آخر 30 يوماً): ' + '؛ '.join(f'الساعة {h}:00 ({n} عملية)' for h, n in top),
                        'period': 'آخر 30 يوماً', 'source': 'الفواتير والجلسات', 'kind': 'fact'})

    if 'راتب' in q or 'رواتب' in q or 'مصاريف' in q or 'مصروف' in q:
        if not (has('payroll', 'view') and has('expenses', 'view')):
            return jsonify(_deny('payroll/expenses'))
        s = summary(d1, d2)
        return jsonify({'answer': f'{label}: الرواتب المدفوعة {fmt(s["payroll_paid"])}، المصاريف التشغيلية {fmt(s["operating_expenses"])}، '
                                  f'مشتريات الأصول (خارج الربح التشغيلي) {fmt(s["asset_purchases_excluded"])}.',
                        'period': f'{d1} → {d2}', 'source': 'كشوف الرواتب المدفوعة وسجل المصاريف', 'kind': 'fact'})

    return jsonify({'answer': 'أستطيع الإجابة عن: شكد ربحت اليوم؟ — شنو أكثر منتج مبيعاً؟ — منو أكثر موظف يبيع؟ — منو أكثر موظف يجذب زبائن؟ — '
                              'شنو أكثر لعبة مستخدمة؟ — شنو المنتجات القريبة من النفاد؟ — شنو لازم أشتري الأسبوع القادم؟ — ليش انخفض الربح؟ — '
                              'شنو أوقات الزخم؟ — شنو الفرق بين أداء الموظفين؟ — شكد الرواتب والمصاريف؟',
                    'source': None, 'kind': 'help',
                    'note': 'المساعد يعتمد على قواعد ويقرأ بياناتك الفعلية؛ ليس نموذجاً لغوياً ولا ينفّذ أي تعديل.'})


# ================================================================ maintenance (backups, diagnostics)
def backup_now(dest_dir, keep=14):
    os.makedirs(dest_dir, exist_ok=True)
    name = f'ivar-{now_dt().strftime("%Y%m%d-%H%M%S")}.db'
    path = os.path.join(dest_dir, name)
    src = sqlite3.connect(current_app.config['DB_PATH'])
    dst = sqlite3.connect(path)
    with dst:
        src.backup(dst)
    ok = dst.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    dst.close()
    src.close()
    if not ok:
        os.remove(path)
        raise ApiError('فشل التحقق من النسخة الاحتياطية', 500)
    files = sorted(f for f in os.listdir(dest_dir) if f.startswith('ivar-') and f.endswith('.db'))
    for old in files[:-keep]:
        os.remove(os.path.join(dest_dir, old))
    return name, os.path.getsize(path)


@bp.get('/maintenance/diagnostics')
@need('maintenance', 'view')
def diagnostics():
    db = current_app.config['DB_PATH']
    conn = sqlite3.connect(db)
    integ = conn.execute('PRAGMA integrity_check').fetchone()[0]
    conn.close()
    bdir = current_app.config['BACKUP_DIR']
    backups = sorted(os.listdir(bdir)) if os.path.isdir(bdir) else []
    return jsonify({'db_size_mb': round(os.path.getsize(db) / 1048576, 2), 'integrity': integ,
                    'users': qone('SELECT COUNT(*) c FROM users')['c'], 'orders': qone('SELECT COUNT(*) c FROM orders')['c'],
                    'smtp_configured': bool(os.environ.get('SMTP_HOST')), 'backups': backups[-14:],
                    'pending_emails': qone("SELECT COUNT(*) c FROM email_outbox WHERE status IN ('unsent','failed')")['c'],
                    'version': '1.0.0'})


@bp.post('/maintenance/backup')
@need('maintenance', 'manage')
def backup_route():
    name, size = backup_now(current_app.config['BACKUP_DIR'])
    audit('backup_create', 'backup', name, new={'size': size})
    return jsonify({'name': name, 'size': size, 'verified': True})


@bp.get('/maintenance/backup/<name>')
@need('maintenance', 'manage')
def backup_download(name):
    if not re.fullmatch(r'ivar-\d{8}-\d{6}\.db', name):
        raise ApiError('اسم غير صالح', 404)
    p = os.path.join(current_app.config['BACKUP_DIR'], name)
    if not os.path.isfile(p):
        raise ApiError('غير موجود', 404)
    audit('backup_download', 'backup', name)
    from .core import commit
    commit()
    return send_file(p, as_attachment=True)


@bp.get('/maintenance/logs')
@need('maintenance', 'view')
def app_logs():
    p = os.path.join(os.path.dirname(current_app.config['DB_PATH']), 'app.log')
    lines = []
    if os.path.isfile(p):
        with open(p, encoding='utf-8', errors='replace') as f:
            lines = f.readlines()[-200:]
    return jsonify({'lines': [l.rstrip() for l in lines]})


@bp.get('/maintenance/emails')
@need('maintenance', 'view')
def email_status():
    return jsonify({'emails': qall('SELECT id,to_addr,subject,status,error,created_at FROM email_outbox ORDER BY id DESC LIMIT 30')})


# ================================================================ platform (SaaS) admin
def platform_only(f):
    from functools import wraps

    @wraps(f)
    def w(*a, **k):
        if not g.get('user'):
            raise ApiError('يجب تسجيل الدخول', 401)
        if not qone('SELECT 1 FROM platform_operators WHERE user_id=?', (g.user['id'],)):
            raise ApiError('لمشرف المنصة فقط', 403)
        return f(*a, **k)
    return w


def _protect_operator_tenant(tid):
    if g.user.get('tenant_id') == tid:
        raise ApiError('لا يمكن تعديل أو إيقاف نسختك الشخصية من لوحة الزبائن', 403)


# Device limits per plan (0 = unlimited). The owner of a lounge cannot raise their own limit: only the platform admin can.
PLANS = {'trial': 20, 'mini': 10, 'start': 20, 'business': 35, 'pro': 60, 'custom': 0}


def _plan_limit(d, plan):
    if plan not in PLANS:
        raise ApiError('الباقة غير معروفة: ' + ', '.join(PLANS))
    if plan == 'custom' or 'max_devices' in d:
        v = d.get('max_devices', 0)
        if isinstance(v, bool) or not isinstance(v, int) or v < 0 or v > 100000:
            raise ApiError('حد الأجهزة يجب أن يكون رقماً صحيحاً (0 = بلا حد)')
        return v
    return PLANS[plan]


@bp.get('/platform/tenants')
@platform_only
def tenants_list():
    # Deliberately no business data: only tenant metadata and counts.
    rows = qall('SELECT id,name,slug,status,plan,max_devices,trial_ends,created_at FROM tenants ORDER BY id')
    for r in rows:
        r['users'] = qone('SELECT COUNT(*) c FROM users WHERE tenant_id=?', (r['id'],))['c']
        r['devices'] = qone('SELECT COUNT(*) c FROM devices WHERE tenant_id=? AND active=1', (r['id'],))['c']
    for r in rows:
        r['features'] = {x['feature_key']: bool(x['enabled']) for x in qall('SELECT feature_key,enabled FROM tenant_features WHERE tenant_id=?', (r['id'],))}
    return jsonify({'tenants': rows, 'plans': PLANS})


@bp.get('/platform/licenses')
@platform_only
def platform_licenses_list():
    """Dedicated license console; returns tenant metadata only, never customer business records or raw activation codes."""
    rows = qall(
        'SELECT t.id,t.name,t.slug,t.status tenant_status,l.status license_status,l.generation,'
        'l.active_device_label,l.active_device_id,l.activated_at,l.last_seen_at '
        'FROM tenants t LEFT JOIN tenant_licenses l ON l.tenant_id=t.id '
        'WHERE (? IS NULL OR t.id<>?) AND NOT EXISTS (SELECT 1 FROM platform_operators po JOIN users u ON u.id=po.user_id '
        'WHERE u.tenant_id=t.id) ORDER BY t.name,t.id',
        (g.user.get('tenant_id'), g.user.get('tenant_id'))
    )
    return jsonify({'licenses': rows})


@bp.patch('/platform/tenants/<int:tid>')
@platform_only
def tenants_update(tid):
    _protect_operator_tenant(tid)
    t = qone('SELECT * FROM tenants WHERE id=?', (tid,))
    if not t:
        raise ApiError('غير موجود', 404)
    d = body()
    plan = d.get('plan', t['plan'])
    mx = _plan_limit(d, plan) if ('plan' in d or 'max_devices' in d) else t['max_devices']
    run('UPDATE tenants SET plan=?,max_devices=? WHERE id=?', (plan, mx, tid))
    audit('tenant_plan', 'tenant', tid, old={'plan': t['plan'], 'max_devices': t['max_devices']}, new={'plan': plan, 'max_devices': mx}, tenant_id=None)
    return jsonify({'ok': True, 'plan': plan, 'max_devices': mx})


@bp.post('/platform/tenants')
@platform_only
def tenants_create():
    d = body()
    name = (d.get('name') or '').strip()
    slug = re.sub(r'[^a-z0-9-]', '', (d.get('slug') or '').lower())
    from .core import norm_name, valid_email
    email = valid_email(d.get('owner_email'))
    oname = (d.get('owner_name') or '').strip()
    if not name or len(slug) < 3 or len(oname) < 3:
        raise ApiError('الاسم والرمز (3 أحرف لاتينية على الأقل) واسم المالك مطلوبة')
    if qone('SELECT 1 FROM tenants WHERE slug=?', (slug,)) or qone('SELECT 1 FROM users WHERE lower(email)=?', (email,)):
        raise ApiError('الرمز أو البريد مستخدم')
    plan = d.get('plan', 'trial')
    mx = _plan_limit(d, plan)
    trial = iso(now_dt() + timedelta(days=14)) if plan == 'trial' else None
    tid = run('INSERT INTO tenants(name,slug,status,plan,max_devices,trial_ends,created_at) VALUES(?,?,?,?,?,?,?)',
              (name, slug, 'active', plan, mx, trial, now())).lastrowid
    # New customer copies require activation before business APIs become available.
    run('INSERT INTO tenant_licenses(tenant_id,status,generation,created_at,updated_at) VALUES(?,?,?,?,?)',
        (tid, 'pending', 0, now(), now()))
    run('INSERT INTO branches(tenant_id,name) VALUES(?,?)', (tid, 'الفرع الرئيسي'))
    run('INSERT INTO warehouses(tenant_id,name) VALUES(?,?)', (tid, 'المخزن الرئيسي'))
    seed_categories(tid)
    # Initialize tenant-scoped settings with this customer's own lounge name.
    run('INSERT INTO settings(tenant_id,key,value) VALUES(?,?,?)', (tid, 'business_name', name))
    uid = run('INSERT INTO users(tenant_id,role,email,full_name,name_norm,password_hash,must_change_password,created_at) VALUES(?,?,?,?,?,?,?,?)',
              (tid, 'owner', email, oname, norm_name(oname), hash_pw(secrets.token_urlsafe(24)), 1, now())).lastrowid
    tok = make_token(uid, 'password_reset', hours=72)
    sent, link = send_link_email(email, 'IVAR GAMING — تفعيل حساب المالك', 'تم إنشاء حساب المالك لصالتك. اضغط الزر لتعيين كلمة مرورك.',
                                 'تعيين كلمة المرور', 'reset', tok, 'الرابط صالح 72 ساعة ويعمل مرة واحدة.')
    audit('tenant_create', 'tenant', tid, new={'name': name, 'slug': slug}, tenant_id=None)
    return jsonify({'id': tid, 'setup_link': None if sent else link})



@bp.post('/platform/tenants/<int:tid>/delivery')
@platform_only
def tenant_delivery_link(tid):
    """Issue a fresh one-time owner setup/password-reset link for handing a customer copy over."""
    _protect_operator_tenant(tid)
    tenant = qone('SELECT id,name,status FROM tenants WHERE id=?', (tid,))
    if not tenant:
        raise ApiError('الصالة غير موجودة', 404)
    if tenant['status'] != 'active':
        raise ApiError('فعّل نسخة الزبون قبل تسليمها', 409)
    owner = qone("SELECT id,email,full_name FROM users WHERE tenant_id=? AND role='owner' AND status='active' ORDER BY id LIMIT 1", (tid,))
    if not owner or not owner['email']:
        raise ApiError('حساب مالك الزبون أو بريده غير موجود', 404)
    # Only the newest handover/reset link remains valid.
    run("UPDATE email_tokens SET used_at=? WHERE user_id=? AND kind='password_reset' AND used_at IS NULL",
        (now(), owner['id']))
    token = make_token(owner['id'], 'password_reset', hours=72)
    sent, link = send_link_email(
        owner['email'], 'IVAR GAMING — رابط استلام نسختك',
        f'تم تجهيز نسخة {tenant["name"]} لك. افتح الرابط لتعيين كلمة مرور حساب المالك.',
        'استلام النسخة وتعيين كلمة المرور', 'reset', token,
        'الرابط صالح لمدة 72 ساعة ويعمل مرة واحدة فقط.')
    if not link:
        raise ApiError('تعذر إنشاء رابط التسليم. تحقق من إعداد عنوان الموقع العام على الخادم.', 503)
    audit('tenant_delivery_link', 'tenant', tid,
          new={'owner_email': owner['email'], 'email_sent': bool(sent)}, tenant_id=None)
    return jsonify({'setup_link': link, 'email_sent': bool(sent), 'owner_email': owner['email'],
                    'owner_name': owner['full_name'], 'tenant_name': tenant['name'],
                    'login_path': '/#/login', 'expires_hours': 72})


@bp.post('/platform/tenants/<int:tid>/preview')
@platform_only
def tenant_preview_create(tid):
    _protect_operator_tenant(tid)
    tenant = qone('SELECT id FROM tenants WHERE id=?', (tid,))
    if not tenant:
        raise ApiError('الصالة غير موجودة', 404)
    # The raw token is only returned once and is carried in the URL fragment,
    # never sent in the URL path or server access logs.
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode()).hexdigest()
    run('DELETE FROM platform_preview_tokens WHERE operator_user_id=? AND expires_at<=?', (g.user['id'], now()))
    run('INSERT INTO platform_preview_tokens(token_hash,operator_user_id,tenant_id,expires_at,created_at) VALUES(?,?,?,?,?)',
        (digest, g.user['id'], tid, iso(now_dt() + timedelta(minutes=30)), now()))
    audit('tenant_preview', 'tenant', tid, new={'expires_minutes': 30}, tenant_id=None)
    return jsonify({'preview_url': '/#/preview/' + token, 'expires_in_minutes': 30})


@bp.post('/platform/preview/exit')
@platform_only
def tenant_preview_exit():
    token = request.headers.get('X-IVAR-Preview', '').strip()
    if not token:
        raise ApiError('رمز المعاينة غير موجود', 400)
    digest = hashlib.sha256(token.encode()).hexdigest()
    run('DELETE FROM platform_preview_tokens WHERE token_hash=? AND operator_user_id=?',
        (digest, g.user['id']))
    return jsonify({'ok': True})


@bp.put('/platform/tenants/<int:tid>/features')
@platform_only
def tenants_features_update(tid):
    _protect_operator_tenant(tid)
    if not qone('SELECT 1 FROM tenants WHERE id=?', (tid,)):
        raise ApiError('غير موجود', 404)
    d = body()
    allowed = set(MODULES)
    features = d.get('features')
    # Save one complete feature profile per customer. Partial updates could leave omitted
    # features enabled from an older profile and contradict the administrator's selection.
    if (not isinstance(features, dict) or set(features) != allowed
            or any(not isinstance(v, bool) for v in features.values())):
        raise ApiError('يجب إرسال قائمة كاملة وصحيحة بجميع مميزات النسخة')
    for key, enabled in features.items():
        run('INSERT INTO tenant_features(tenant_id,feature_key,enabled,updated_at) VALUES(?,?,?,?) '
            'ON CONFLICT(tenant_id,feature_key) DO UPDATE SET enabled=excluded.enabled,updated_at=excluded.updated_at',
            (tid, key, int(enabled), now()))
    audit('tenant_features', 'tenant', tid, new=features, tenant_id=None)
    return jsonify({'ok': True})

@bp.post('/platform/tenants/<int:tid>/<action>')
@platform_only
def tenants_action(tid, action):
    _protect_operator_tenant(tid)
    if action not in ('suspend', 'activate'):
        raise ApiError('إجراء غير معروف', 404)
    if not qone('SELECT 1 FROM tenants WHERE id=?', (tid,)):
        raise ApiError('غير موجود', 404)
    run('UPDATE tenants SET status=? WHERE id=?', ('suspended' if action == 'suspend' else 'active', tid))
    if action == 'suspend':
        run('UPDATE sessions SET revoked=1 WHERE user_id IN (SELECT id FROM users WHERE tenant_id=?)', (tid,))
    audit('tenant_' + action, 'tenant', tid, tenant_id=None)
    return jsonify({'ok': True})


# ================================================================ customer device licensing
def _tenant_license_row(tid):
    return qone('SELECT * FROM tenant_licenses WHERE tenant_id=?', (tid,))


@bp.get('/platform/tenants/<int:tid>/license')
@platform_only
def tenant_license_status(tid):
    _protect_operator_tenant(tid)
    tenant = qone('SELECT id,name,status FROM tenants WHERE id=?', (tid,))
    if not tenant:
        raise ApiError('الصالة غير موجودة', 404)
    lic = _tenant_license_row(tid)
    codes = qall('SELECT generation,code_hint,issued_at,expires_at,consumed_at,revoked_at FROM tenant_license_codes '
                 'WHERE tenant_id=? ORDER BY generation DESC LIMIT 10', (tid,))
    return jsonify({'tenant': tenant, 'license': lic, 'codes': codes,
                    'device_bound': bool(lic and lic.get('active_device_id'))})


@bp.post('/platform/tenants/<int:tid>/license/issue')
@platform_only
def tenant_license_issue(tid):
    """Create a single-use customer activation code. A replacement explicitly revokes the previous generation."""
    _protect_operator_tenant(tid)
    tenant = qone('SELECT id,name,status FROM tenants WHERE id=?', (tid,))
    if not tenant:
        raise ApiError('الصالة غير موجودة', 404)
    if tenant['status'] != 'active':
        raise ApiError('فعّل نسخة الزبون أولاً قبل إصدار كود الترخيص', 409)
    d = body()
    old = _tenant_license_row(tid)
    replacing = bool(d.get('replace_device'))
    if old and old.get('active_device_id') and not replacing:
        raise ApiError('هذا الترخيص مرتبط بجهاز حالياً. أكد استبدال الجهاز لإصدار كود جديد.', 409)
    if old and old['status'] == 'suspended':
        raise ApiError('الترخيص موقوف. أعد تفعيله من إدارة الترخيص أولاً.', 409)
    t = now()
    generation = (old['generation'] if old else 0) + 1
    # High-entropy, single-use secrets: only a SHA-256 digest is persisted.
    raw = 'IVG-' + secrets.token_urlsafe(24)
    digest = hashlib.sha256(raw.encode('utf-8')).hexdigest()
    hint = raw[-6:]
    if old:
        run('UPDATE tenant_license_codes SET revoked_at=? WHERE tenant_id=? AND revoked_at IS NULL AND consumed_at IS NULL', (t, tid))
        run('UPDATE tenant_licenses SET status=?,generation=?,active_device_id=NULL,active_device_label=NULL,active_public_key=NULL,activated_at=NULL,last_seen_at=NULL,updated_at=? WHERE tenant_id=?',
            ('pending', generation, t, tid))
    else:
        run('INSERT INTO tenant_licenses(tenant_id,status,generation,created_at,updated_at) VALUES(?,?,?,?,?)',
            (tid, 'pending', generation, t, t))
    run('INSERT INTO tenant_license_codes(tenant_id,generation,code_hash,code_hint,issued_by,issued_at) VALUES(?,?,?,?,?,?)',
        (tid, generation, digest, hint, g.user['id'], t))
    audit('tenant_license_issue', 'tenant', tid,
          old={'generation': old['generation'], 'device_bound': bool(old.get('active_device_id'))} if old else None,
          new={'generation': generation, 'replacement': replacing}, tenant_id=None)
    return jsonify({'ok': True, 'tenant_id': tid, 'tenant_name': tenant['name'], 'generation': generation,
                    'activation_code': raw, 'message': 'احفظ الكود الآن وسلمه لمالك الصالة. لن يُعرض كاملاً مرة ثانية.'})


@bp.post('/platform/tenants/<int:tid>/license/suspend')
@platform_only
def tenant_license_suspend(tid):
    _protect_operator_tenant(tid)
    lic = _tenant_license_row(tid)
    if not lic:
        raise ApiError('لا يوجد ترخيص لهذه الصالة', 404)
    if lic['status'] not in ('pending', 'active') or (lic['status'] == 'pending' and not lic['generation']):
        raise ApiError('لا يمكن إيقاف ترخيص لم يصدر له كود أو موقوف مسبقاً', 409)
    run("UPDATE tenant_licenses SET status='suspended',updated_at=? WHERE tenant_id=?", (now(), tid))
    audit('tenant_license_suspend', 'tenant', tid, old={'status': lic['status']}, new={'status': 'suspended'}, tenant_id=None)
    return jsonify({'ok': True})


@bp.post('/platform/tenants/<int:tid>/license/restore')
@platform_only
def tenant_license_restore(tid):
    _protect_operator_tenant(tid)
    lic = _tenant_license_row(tid)
    if not lic:
        raise ApiError('لا يوجد ترخيص لهذه الصالة', 404)
    if lic['status'] != 'suspended':
        raise ApiError('الترخيص ليس موقوفاً', 409)
    status = 'active' if lic.get('active_device_id') else 'pending'
    run('UPDATE tenant_licenses SET status=?,updated_at=? WHERE tenant_id=?', (status, now(), tid))
    audit('tenant_license_restore', 'tenant', tid, old={'status': lic['status']}, new={'status': status}, tenant_id=None)
    return jsonify({'ok': True, 'status': status})


# ================================================================ customer-side device proof
def _customer_license_actor():
    if not g.get('user') or g.user.get('role') not in ('owner', 'developer_super_admin'):
        raise ApiError('تفعيل الترخيص متاح لمالك الصالة فقط', 403)
    if qone('SELECT 1 FROM platform_operators WHERE user_id=?', (g.user['id'],)) or getattr(g, 'preview_tenant_id', None):
        raise ApiError('لا يمكن تفعيل ترخيص زبون من حساب إدارة المنصة أو وضع المعاينة', 403)
    if not T():
        raise ApiError('حساب الصالة غير مرتبط بقاعدة بيانات', 403)
    return T()


def _license_b64(value, expected=None):
    value = str(value or '')
    if not value or len(value) > 1024:
        raise ApiError('بيانات إثبات الجهاز غير صالحة')
    try:
        raw = base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))
    except Exception:
        raise ApiError('بيانات إثبات الجهاز غير صالحة')
    if expected is not None and len(raw) != expected:
        raise ApiError('طول بيانات إثبات الجهاز غير صالح')
    return raw


@bp.get('/license/customer/status')
@login_required
def customer_license_status():
    tid = _customer_license_actor()
    lic = _tenant_license_row(tid)
    if not lic:
        return jsonify({'status': 'unissued', 'active': False, 'device_limit': 1})
    if lic['status'] == 'active':
        run('UPDATE tenant_licenses SET last_seen_at=?,updated_at=? WHERE tenant_id=?', (now(), now(), tid))
    return jsonify({'status': lic['status'], 'active': lic['status'] == 'active',
                    'generation': lic['generation'], 'activated_at': lic['activated_at'],
                    'last_seen_at': lic['last_seen_at'], 'device_limit': 1})


@bp.post('/license/customer/challenge')
@login_required
def customer_license_challenge():
    """Start activation by proving possession of a private key held by the local companion app."""
    tid = _customer_license_actor()
    rate_limit('tenant-license-challenge:' + str(tid) + ':' + client_ip(), 8, 300)
    d = body()
    code = str(d.get('activation_code') or '').strip()
    if len(code) < 24 or len(code) > 160:
        raise ApiError('كود التفعيل غير صالح', 400)
    algorithm = str(d.get('algorithm') or 'Ed25519')
    if algorithm == 'Ed25519':
        pub = _license_b64(d.get('public_key'), 32)
    elif algorithm == 'ES256':
        pub = _license_b64(d.get('public_key'))
        try:
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric import ec
            parsed_public = serialization.load_der_public_key(pub)
            if not isinstance(parsed_public, ec.EllipticCurvePublicKey) or not isinstance(parsed_public.curve, ec.SECP256R1):
                raise ValueError('curve')
        except Exception:
            raise ApiError('مفتاح iPad الآمن غير صالح', 400)
    else:
        raise ApiError('خوارزمية مفتاح الجهاز غير مدعومة', 400)
    public_key = base64.urlsafe_b64encode(pub).decode().rstrip('=')
    lic = _tenant_license_row(tid)
    if not lic or lic['status'] != 'pending':
        raise ApiError('لا يوجد ترخيص بانتظار التفعيل لهذه الصالة', 409)
    digest = hashlib.sha256(code.encode('utf-8')).hexdigest()
    code_row = qone('SELECT * FROM tenant_license_codes WHERE tenant_id=? AND generation=? AND code_hash=? '
                    'AND consumed_at IS NULL AND revoked_at IS NULL AND (expires_at IS NULL OR expires_at>?)',
                    (tid, lic['generation'], digest, now()))
    if not code_row:
        rate_limit('tenant-license-invalid:' + str(tid) + ':' + client_ip(), 8, 300)
        raise ApiError('كود التفعيل غير صحيح أو مستبدل أو مستخدم مسبقاً', 403)
    challenge_id = secrets.token_urlsafe(24)
    nonce = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip('=')
    expires = iso(now_dt() + timedelta(minutes=3))
    run('DELETE FROM tenant_license_challenges WHERE expires_at<=? OR used_at IS NOT NULL', (now(),))
    run('INSERT INTO tenant_license_challenges(challenge_id,tenant_id,generation,code_hash,public_key,nonce,expires_at,created_at,algorithm) '
        'VALUES(?,?,?,?,?,?,?,?,?)',
        (challenge_id, tid, lic['generation'], digest, public_key, nonce, expires, now(), algorithm))
    # Domain-separated, tenant- and generation-bound message. The helper signs these exact bytes.
    message = (b'IVAR-TENANT-DEVICE-v1\\n' + challenge_id.encode() + b'\\n' + nonce.encode() +
               b'\\n' + str(tid).encode() + b'\\n' + str(lic['generation']).encode() + b'\\n' + public_key.encode())
    return jsonify({'challenge_id': challenge_id,
                    'signing_message': base64.urlsafe_b64encode(message).decode().rstrip('='),
                    'expires_in_seconds': 180, 'generation': lic['generation']})


@bp.post('/license/customer/activate')
@login_required
def customer_license_activate():
    """Consume the activation code only after a valid desktop or Secure Enclave device signature."""
    tid = _customer_license_actor()
    d = body()
    challenge_id = str(d.get('challenge_id') or '')
    signature = _license_b64(d.get('signature'))
    challenge = qone('SELECT * FROM tenant_license_challenges WHERE challenge_id=? AND tenant_id=?',
                     (challenge_id, tid))
    if not challenge or challenge['used_at'] or challenge['expires_at'] <= now():
        raise ApiError('انتهت صلاحية طلب إثبات الجهاز. أعد المحاولة.', 409)
    lic = _tenant_license_row(tid)
    if not lic or lic['status'] != 'pending' or lic['generation'] != challenge['generation']:
        raise ApiError('تم استبدال كود التفعيل. اطلب أحدث كود من مزوّد النظام.', 409)
    code_row = qone('SELECT * FROM tenant_license_codes WHERE tenant_id=? AND generation=? AND code_hash=? '
                    'AND consumed_at IS NULL AND revoked_at IS NULL',
                    (tid, challenge['generation'], challenge['code_hash']))
    if not code_row:
        raise ApiError('كود التفعيل لم يعد صالحاً', 409)
    message = (b'IVAR-TENANT-DEVICE-v1\\n' + challenge_id.encode() + b'\\n' + challenge['nonce'].encode() +
               b'\\n' + str(tid).encode() + b'\\n' + str(challenge['generation']).encode() +
               b'\\n' + challenge['public_key'].encode())
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        pub = _license_b64(challenge['public_key'])
        if challenge['algorithm'] == 'Ed25519':
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
            if len(pub) != 32 or len(signature) != 64:
                raise ValueError('length')
            Ed25519PublicKey.from_public_bytes(pub).verify(signature, message)
        elif challenge['algorithm'] == 'ES256':
            parsed_public = serialization.load_der_public_key(pub)
            if not isinstance(parsed_public, ec.EllipticCurvePublicKey) or not isinstance(parsed_public.curve, ec.SECP256R1):
                raise ValueError('curve')
            parsed_public.verify(signature, message, ec.ECDSA(hashes.SHA256()))
        else:
            raise ValueError('algorithm')
    except ApiError:
        raise
    except Exception:
        raise ApiError('تعذّر التحقق من توقيع مساعد الجهاز. لم يتم تفعيل الترخيص.', 403)
    t = now()
    consumed = run('UPDATE tenant_license_codes SET consumed_at=? WHERE id=? AND consumed_at IS NULL AND revoked_at IS NULL',
                   (t, code_row['id']))
    if consumed.rowcount != 1:
        raise ApiError('تم استخدام كود التفعيل بالفعل', 409)
    device_id = hashlib.sha256(pub).hexdigest()
    changed = run("UPDATE tenant_licenses SET status='active',active_device_id=?,active_device_label=?,active_public_key=?,active_algorithm=?,activated_at=?,last_seen_at=?,updated_at=? "
                  "WHERE tenant_id=? AND generation=? AND status='pending'",
                  (device_id, str(d.get('device_label') or 'الجهاز المفعّل')[:80], challenge['public_key'], challenge['algorithm'], t, t, t, tid, challenge['generation']))
    if changed.rowcount != 1:
        raise ApiError('تغيّرت حالة الترخيص أثناء التفعيل. أعد المحاولة.', 409)
    run('UPDATE tenant_license_challenges SET used_at=? WHERE challenge_id=? AND used_at IS NULL', (t, challenge_id))
    audit('tenant_license_activated', 'tenant', tid,
          new={'generation': challenge['generation'], 'device_id': device_id[:12]}, tenant_id=tid)
    return jsonify({'ok': True, 'status': 'active', 'generation': challenge['generation'],
                    'device_limit': 1, 'message': 'تم تفعيل الصالة على هذا الجهاز. بيانات الصالة لم تتغير.'})
