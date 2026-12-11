"""Lounge operations: devices, games, sessions, catalogue, customers, POS, printing, QR ordering."""
import json
import math
import os
import re
import secrets
import sqlite3

from flask import Blueprint, current_app, g, jsonify, request

from datetime import datetime, timedelta

from . import printing
from .core import (ApiError, T, audit, body, check_pw, client_ip, commit, get_db, has, hash_pw, iso, local_now, need, now, now_dt, own,
                   parse, qall, qone, rate_limit, require_feature, require_tenant_feature, run, setting, to_int, to_num, today_local)

bp = Blueprint('ops', __name__, url_prefix='/api')

DEVICE_KINDS = {'pc': 'كمبيوتر', 'ps5': 'PlayStation 5', 'console': 'منصة ألعاب أخرى', 'billiard': 'طاولة بلياردو', 'vip': 'غرفة VIP', 'other': 'أخرى'}
DEPTS = {'gaming': 'الألعاب', 'mini_bar': 'المشروبات والحلويات', 'hookah': 'الأركيلة', 'cashier': 'الكاشير'}
METHODS = {'cash': 'نقداً', 'card': 'بطاقة', 'zaincash': 'زين كاش', 'transfer': 'حوالة', 'other': 'أخرى'}

# Smart product preparation defaults. Quantities are intentionally never guessed.
def _assist_norm(value):
    value = str(value or '').strip().lower()
    value = value.translate(str.maketrans({'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ٱ': 'ا', 'ة': 'ه', 'ى': 'ي'}))
    value = re.sub(r'[\u064b-\u065f\u0670ـ]', '', value)
    return re.sub(r'[\W_]+', '', value, flags=re.UNICODE)


_CATEGORY_INGREDIENTS = {
    'الاراكيل': [('معسل', 'غرام'), ('فحم', 'قطعة'), ('سيلفون', 'قطعة')],
    'العصائرالطبيعيه': [('فواكه', 'غرام'), ('ماء', 'مل'), ('سكر', 'غرام'), ('ثلج', 'قطعة'), ('كوب بلاستيك', 'قطعة')],
    'التحلايه': [('طحين', 'غرام'), ('حليب', 'مل'), ('بيض', 'قطعة'), ('سكر', 'غرام'),
                 ('زيت', 'مل'), ('شوكولاتة', 'غرام'), ('زبدة', 'غرام')],
    'مشروباتالطاقه': [('علبة مشروب طاقة', 'قطعة'), ('ثلج', 'قطعة'), ('كوب بلاستيك', 'قطعة')],
    'الموهيتو': [('نعناع', 'غرام'), ('ليمون', 'غرام'), ('سكر', 'غرام'), ('ماء غازي', 'مل'), ('ثلج', 'قطعة'), ('كوب بلاستيك', 'قطعة')],
    'ميلكشيك': [('حليب', 'مل'), ('آيس كريم', 'غرام'), ('صوص ونكهات', 'غرام'), ('ثلج', 'قطعة'), ('كوب بلاستيك', 'قطعة')],
    'مشروباتساخنه': [('قهوة', 'غرام'), ('شاي', 'غرام'), ('ماء', 'مل'), ('سكر', 'غرام'), ('كوب ورقي', 'قطعة'), ('كوب بلاستيك', 'قطعة')],
    'البراد': [('ماء', 'مل'), ('ثلج', 'قطعة'), ('كوب بلاستيك', 'قطعة')],
}

_CATEGORY_KEYWORDS = {
    'الاراكيل': ('نركيلة', 'نركيله', 'اركيله', 'أركيلة', 'اراكيل', 'شيشة', 'شيشه', 'hookah', 'shisha'),
    'العصائرالطبيعيه': ('عصير', 'عصائر', 'juice', 'smoothie'),
    'التحلايه': ('كريب', 'crepe', 'وافل', 'waffle', 'بان كيك', 'pancake', 'براونيز', 'brownie',
                 'كوكيز', 'cookies', 'حلى', 'حلويات', 'كيك', 'dessert'),
    'مشروباتالطاقه': ('مشروب طاقة', 'مشروبات طاقة', 'energy drink', 'ريدبول', 'ريد بول', 'تايكر', 'فوريو'),
    'الموهيتو': ('موهيتو', 'mojito'),
    'ميلكشيك': ('ميلك شيك', 'ميلكشيك', 'milkshake', 'milk shake'),
    'مشروباتساخنه': ('اسبريسو', 'اسبرسو', 'espresso', 'قهوة', 'شاي', 'كابتشينو', 'cappuccino',
                     'هوت شوكليت', 'hot chocolate', 'مشروب ساخن'),
    'البراد': ('بيبسي', 'كولا', 'سفن اب', 'ميرندا', 'ماء', 'مياه', 'مشروب غازي', 'soda'),
}


def _category_profile_key(name):
    key = _assist_norm(name)
    profiles = set(_CATEGORY_INGREDIENTS) | set(_CATEGORY_KEYWORDS)
    if key in profiles:
        return key
    for profile in profiles:
        if key.endswith(profile):
            return profile
    if 'ساخن' in key:
        return 'مشروباتساخنه'
    if 'اراكيل' in key or 'اركيله' in key:
        return 'الاراكيل'
    return key


def _ensure_category_templates():
    """Seed each existing category once; later edits/removals remain exactly as the owner chose."""
    categories = qall('SELECT id,name,templates_initialized FROM categories WHERE tenant_id=? AND active=1', (T(),))
    for category in categories:
        if category.get('templates_initialized'):
            continue
        defaults = _CATEGORY_INGREDIENTS.get(_category_profile_key(category['name']), [])
        for pos, (name, unit) in enumerate(defaults):
            item = qone('SELECT id FROM inventory_items WHERE tenant_id=? AND lower(name)=lower(?) AND active=1 ORDER BY id LIMIT 1',
                        (T(), name))
            iid = item['id'] if item else run(
                'INSERT INTO inventory_items(tenant_id,name,kind,unit) VALUES(?,?,?,?)',
                (T(), name, 'ingredient', unit)).lastrowid
            run('INSERT OR IGNORE INTO category_ingredient_templates(tenant_id,category_id,item_id,sort) VALUES(?,?,?,?)',
                (T(), category['id'], iid, pos))
        run('UPDATE categories SET templates_initialized=1 WHERE id=? AND tenant_id=?', (category['id'], T()))


def _category_for_product(name):
    normalized = _assist_norm(name)
    if not normalized:
        return None
    learned = qone('SELECT c.* FROM product_category_aliases a JOIN categories c ON c.id=a.category_id '
                   'WHERE a.tenant_id=? AND a.normalized_name=? AND c.active=1', (T(), normalized))
    if learned:
        return learned
    categories = qall('SELECT * FROM categories WHERE tenant_id=? AND active=1', (T(),))
    candidates = []
    for category in categories:
        key = _category_profile_key(category['name'])
        for keyword in _CATEGORY_KEYWORDS.get(key, ()):
            word = _assist_norm(keyword)
            if word and word in normalized:
                candidates.append((len(word), category))
    return max(candidates, key=lambda x: x[0])[1] if candidates else None


def _remember_product_category(name, category_id):
    normalized = _assist_norm(name)
    if normalized and category_id:
        run('INSERT INTO product_category_aliases(tenant_id,normalized_name,category_id) VALUES(?,?,?) '
            'ON CONFLICT(tenant_id,normalized_name) DO UPDATE SET category_id=excluded.category_id',
            (T(), normalized, category_id))




def clean(s, n=120):
    return (s or '').strip()[:n]


# ================================================================ devices & games
KIND_ORDER = ['vip', 'ps5', 'pc', 'console', 'billiard', 'other']


def _natural(name):
    """'PS5 10' sorts after 'PS5 2' (numbers inside a name compare as numbers, not text)."""
    return [(0, int(t), '') if t.isdigit() else (1, 0, t.casefold()) for t in re.split(r'(\d+)', name or '') if t != '']


def _split_name(name):
    """'طاولة 7' -> ('طاولة', 7); '7' -> ('', 7); 'VIP Room' -> None (no number at the end)."""
    m = re.match(r'^(.*?)\s*(\d+)$', (name or '').strip())
    return (m.group(1).strip().casefold(), int(m.group(2))) if m else None


def _dev_key(d):
    """Tables named with a bare number come first in numeric order (1, 2, ... 10, 11): that is the lounge's own numbering.
    Older style names (VIP 1, PS5 2 ...) follow, grouped by type."""
    n = (d['name'] or '').strip()
    if n.isdigit():
        return (0, int(n), 0, [], d['id'])
    k = d['kind'] if d['kind'] in KIND_ORDER else 'other'
    return (1, 0, KIND_ORDER.index(k), _natural(n), d['id'])


def sort_devices(rows):
    """One numbering for the whole lounge. When every table is '<same word> <number>' (including no word at all) the numbers decide the
    order, so 'طاولة 2' comes before 'طاولة 10' whatever the type. Otherwise: bare numbers first, then older names by type."""
    rows = list(rows)
    parts = [_split_name(d['name']) for d in rows]
    if rows and all(parts) and len({p[0] for p in parts}) == 1:
        return [d for _, d in sorted(zip(parts, rows), key=lambda x: (x[0][1], x[1]['id']))]
    return sorted(rows, key=_dev_key)


@bp.get('/devices')
@need('devices', 'view')
def devices_list():
    rows = sort_devices(qall('SELECT * FROM devices WHERE tenant_id=? AND active=1', (T(),)))
    act = {s['device_id']: s for s in qall(
        "SELECT s.*,c.name customer_name,g.name game_name FROM game_sessions s LEFT JOIN customers c ON c.id=s.customer_id "
        "LEFT JOIN games g ON g.id=s.game_id WHERE s.tenant_id=? AND s.status IN ('active','paused')", (T(),))}
    res = {r['device_id']: r for r in qall(
        "SELECT r.*,c.name customer_name FROM reservations r LEFT JOIN customers c ON c.id=r.customer_id "
        "WHERE r.tenant_id=? AND r.status='active' AND r.starts_at IS NULL", (T(),))}
    soon = {}
    lim = iso(now_dt() + timedelta(minutes=90))
    for b in qall("SELECT r.device_id,r.starts_at,COALESCE(c.name,r.guest_name) who FROM reservations r LEFT JOIN customers c ON c.id=r.customer_id "
                  "WHERE r.tenant_id=? AND r.status IN ('confirmed','pending') AND r.starts_at IS NOT NULL AND r.ends_at>? AND r.starts_at<? "
                  "ORDER BY r.starts_at", (T(), now(), lim)):
        soon.setdefault(b['device_id'], b)
    tabs = {}
    for o in qall("SELECT o.id,o.number,o.status,o.subtotal,o.discount,o.points_discount,o.created_at,o.user_id,u.full_name cashier,c.name customer_name,"
                  "o.device_id,(SELECT COUNT(*) FROM order_items i WHERE i.order_id=o.id AND i.kind='product') items_count "
                  "FROM orders o LEFT JOIN users u ON u.id=o.user_id LEFT JOIN customers c ON c.id=o.customer_id "
                  "WHERE o.tenant_id=? AND o.device_id IS NOT NULL AND o.status IN ('open','cancel_requested') ORDER BY o.id", (T(),)):
        tabs[o['device_id']] = o
    for d in rows:
        s = act.get(d['id'])
        d['next_booking'] = soon.get(d['id'])
        d['order'] = _table_summary(tabs.get(d['id']), session_view(s) if s else None)
        d['state'] = ('occupied' if s and s['status'] == 'active' else 'paused' if s else
                      'broken' if d['status'] in ('broken', 'maintenance') else
                      'reserved' if d['id'] in res or d['status'] == 'reserved' else 'available')
        d['session'] = session_view(s) if s else None
        d['reservation'] = res.get(d['id'])
    return jsonify({'devices': rows})


def _table_summary(o, sess):
    """What the floor card shows for a table: its open invoice and the amount so far (items + the running game clock)."""
    if not o:
        return None
    live = sess['price_now'] if sess and sess.get('order_id') == o['id'] else 0
    amount = max(0, o['subtotal'] + live - o['discount'] - o['points_discount'])
    return {'id': o['id'], 'number': o['number'], 'status': o['status'], 'amount': amount, 'items_count': o['items_count'],
            'cashier': o['cashier'], 'customer_name': o['customer_name'], 'created_at': o['created_at']}


@bp.post('/devices')
@need('devices', 'create')
def devices_create():
    d = body()
    if d.get('kind') not in DEVICE_KINDS:
        raise ApiError('نوع الجهاز غير صالح')
    name = clean(d.get('name'))
    if not name:
        raise ApiError('اسم الجهاز مطلوب')
    cap = qone('SELECT max_devices FROM tenants WHERE id=?', (T(),))['max_devices']
    if cap and qone('SELECT COUNT(*) c FROM devices WHERE tenant_id=? AND active=1', (T(),))['c'] >= cap:
        raise ApiError(f'وصلت الحد الأقصى لباقتك ({cap} جهاز). تواصل مع مزود النظام لترقية الباقة.', 403)
    rate = to_int(d.get('hourly_rate', 0), 'سعر الساعة', 0)
    did = run('INSERT INTO devices(tenant_id,branch_id,name,kind,hourly_rate,notes,qr_token) VALUES(?,?,?,?,?,?,?)',
              (T(), d.get('branch_id'), name, d['kind'], rate, d.get('notes'), secrets.token_urlsafe(24))).lastrowid
    audit('device_create', 'device', did, new={'name': name, 'rate': rate})
    return jsonify({'id': did})


BULK_MAX = 200


@bp.post('/devices/bulk')
@need('devices', 'create')
def devices_bulk():
    """Create many tables at once, e.g. 5 VIP rooms + 25 PS5 + 25 PC. Existing names are skipped, so running it twice never duplicates."""
    d = body()
    groups = d.get('groups')
    if not isinstance(groups, list) or not groups or len(groups) > 6:
        raise ApiError('أضف مجموعة واحدة على الأقل (حتى 6 مجموعات)')
    taken = {r['name'].casefold() for r in qall('SELECT name FROM devices WHERE tenant_id=? AND active=1', (T(),))}
    plan, skipped, wanted_plans = [], [], []
    for gr in groups:
        if not isinstance(gr, dict) or gr.get('kind') not in DEVICE_KINDS:
            raise ApiError('نوع الجهاز غير صالح')
        prefix = clean(gr.get('prefix'), 30)                         # may be empty: the tables are then named with the bare number (1, 2, 3 ...)
        count = to_int(gr.get('count'), 'العدد', 1)
        if count > 100:
            raise ApiError('العدد كبير؛ الحد الأقصى 100 لكل مجموعة')
        rate = to_int(gr.get('hourly_rate', 0), 'سعر الساعة', 0)
        if rate > 10_000_000:
            raise ApiError('سعر الساعة كبير جداً')
        start = to_int(gr.get('start', 1), 'رقم البداية', 1)
        gplans = gr.get('plans') or []
        if not isinstance(gplans, list) or len(gplans) > 10:
            raise ApiError('الباقات غير صالحة')
        for pl in gplans:
            wanted_plans.append((gr['kind'], _plan_fields(pl if isinstance(pl, dict) else {})))
        for i in range(start, start + count):
            name = f'{prefix} {i}' if prefix else str(i)
            if name.casefold() in taken:
                skipped.append(name)
                continue
            taken.add(name.casefold())
            plan.append((name, gr['kind'], rate))
    if len(plan) > BULK_MAX:
        raise ApiError(f'الحد الأقصى {BULK_MAX} طاولة في العملية الواحدة')
    cap = qone('SELECT max_devices FROM tenants WHERE id=?', (T(),))['max_devices']
    have = qone('SELECT COUNT(*) c FROM devices WHERE tenant_id=? AND active=1', (T(),))['c']
    if cap and have + len(plan) > cap:
        raise ApiError(f'الباقة تسمح بـ {cap} جهاز وعندك {have}؛ لا يمكن إضافة {len(plan)} إضافية. تواصل مع مزود النظام لترقية الباقة.', 403)
    for name, kind, rate in plan:
        run('INSERT INTO devices(tenant_id,name,kind,hourly_rate,qr_token) VALUES(?,?,?,?,?)',
            (T(), name, kind, rate, secrets.token_urlsafe(24)))
    made = 0
    for kind, f in wanted_plans:     # price plans of the group; an existing plan with the same name is left untouched
        made += run('INSERT OR IGNORE INTO price_plans(tenant_id,kind,name,minutes,price,sort) VALUES(?,?,?,?,?,?)',
                    (T(), kind, f['name'], f['minutes'], f['price'], f['minutes'] or 9999)).rowcount
    audit('devices_bulk', 'device', None, new={'created': len(plan), 'skipped': len(skipped), 'plans': made})
    return jsonify({'created': len(plan), 'skipped': skipped, 'plans_created': made})


@bp.post('/devices/renumber')
@need('devices', 'configure')
def devices_renumber():
    """Give every table a sequential number (1, 2, 3 ... N). Tables that already have a bare number keep their order; older names
    (VIP 1, PS5 2, PC 3 ...) follow, VIP first, then PS5, then PC. Only the names change. Sessions, invoices and bookings are linked by id, so nothing in the history moves."""
    d = body()
    start = to_int(d.get('start', 1), 'رقم البداية', 1)
    prefix = clean(d.get('prefix'), 30)
    rows = sort_devices(qall('SELECT * FROM devices WHERE tenant_id=? AND active=1', (T(),)))       # numbered tables keep their order, older names follow by type
    if not rows:
        raise ApiError('لا توجد طاولات', 404)
    changed = 0
    for i, r in enumerate(rows, start):
        name = f'{prefix} {i}' if prefix else str(i)
        if name != r['name']:
            run('UPDATE devices SET name=? WHERE id=?', (name, r['id']))
            changed += 1
    audit('devices_renumber', 'device', None, new={'count': len(rows), 'changed': changed, 'start': start, 'prefix': prefix})
    return jsonify({'count': len(rows), 'changed': changed, 'first': start, 'last': start + len(rows) - 1})


def _plans(kind=None):
    sql, args = 'SELECT * FROM price_plans WHERE tenant_id=?', [T()]
    if kind:
        sql += ' AND kind=?'
        args.append(kind)
    return qall(sql + ' ORDER BY kind,(minutes IS NULL),minutes,sort,id', args)


def _plan_fields(d, partial=False):
    out = {}
    if not partial or 'name' in d:
        out['name'] = clean(d.get('name'), 40)
        if not out['name']:
            raise ApiError('اسم الباقة مطلوب')
    if not partial or 'minutes' in d:
        m = d.get('minutes')
        out['minutes'] = None if m in (None, '', 0, '0') else to_int(m, 'الوقت بالدقائق', 1)
        if out['minutes'] and out['minutes'] > 1440:
            raise ApiError('الوقت يجب ألا يتجاوز 24 ساعة (1440 دقيقة)')
    if not partial or 'price' in d:
        out['price'] = to_int(d.get('price'), 'السعر', 0)
        if out['price'] > 10_000_000:
            raise ApiError('السعر كبير جداً')
    return out


@bp.get('/price-plans')
@need('devices', 'view')
def plans_list():
    return jsonify({'plans': _plans(request.args.get('kind') or None)})


@bp.post('/price-plans')
@need('devices', 'configure')
def plans_create():
    d = body()
    if d.get('kind') not in DEVICE_KINDS:
        raise ApiError('نوع الجهاز غير صالح')
    f = _plan_fields(d)
    try:
        pid = run('INSERT INTO price_plans(tenant_id,kind,name,minutes,price,sort) VALUES(?,?,?,?,?,?)',
                  (T(), d['kind'], f['name'], f['minutes'], f['price'], to_int(d.get('sort', 0), 'الترتيب', 0))).lastrowid
    except sqlite3.IntegrityError:
        raise ApiError('يوجد عندك باقة بنفس الاسم لهذا النوع')
    audit('plan_create', 'price_plan', pid, new={'kind': d['kind'], **f})
    return jsonify({'id': pid})


@bp.patch('/price-plans/<int:pid>')
@need('devices', 'configure')
def plans_update(pid):
    own('price_plans', pid, 'الباقة')
    f = _plan_fields(body(), partial=True)
    if f:
        try:
            run(f'UPDATE price_plans SET {",".join(k + "=?" for k in f)} WHERE id=?', (*f.values(), pid))
        except sqlite3.IntegrityError:
            raise ApiError('يوجد عندك باقة بنفس الاسم لهذا النوع')
        audit('plan_update', 'price_plan', pid, new=f)
    return jsonify({'ok': True})


@bp.delete('/price-plans/<int:pid>')
@need('devices', 'configure')
def plans_delete(pid):
    p = own('price_plans', pid, 'الباقة')
    run('DELETE FROM price_plans WHERE id=?', (pid,))
    audit('plan_delete', 'price_plan', pid, old={'name': p['name'], 'price': p['price']})
    return jsonify({'ok': True})


def _open_table_order(did):
    return qone("SELECT * FROM orders WHERE tenant_id=? AND device_id=? AND status IN ('open','cancel_requested') ORDER BY id DESC LIMIT 1", (T(), did))


@bp.get('/devices/<int:did>/table')
@need('devices', 'view')
def table_get(did):
    """Everything the table screen needs in one call: the table, its running game (if any) and its open invoice with the live amount."""
    require_feature('sessions')
    dev = own('devices', did, 'الطاولة', 'AND active=1')
    s = qone("SELECT s.*,c.name customer_name,g.name game_name FROM game_sessions s LEFT JOIN customers c ON c.id=s.customer_id "
             "LEFT JOIN games g ON g.id=s.game_id WHERE s.device_id=? AND s.status IN ('active','paused')", (did,))
    sv = session_view(s) if s else None
    o = _open_table_order(did)
    ov = None
    if o and has('pos', 'view'):
        ov = order_view(o)
        live = sv['price_now'] if sv and sv['order_id'] == o['id'] else 0
        ov['live_amount'] = live
        ov['amount'] = max(0, ov['subtotal'] + live - ov['discount'] - ov['points_discount'])
    return jsonify({'device': dev, 'session': sv, 'order': ov, 'plans': _plans(dev['kind'])})


@bp.post('/devices/<int:did>/order')
@need('pos', 'create')
def table_order(did):
    """Open (or return) the table's single open invoice, so drinks/food can be added before or without a game session."""
    require_feature('devices')
    dev = own('devices', did, 'الطاولة', 'AND active=1')
    o = _open_table_order(did)
    if o:
        return jsonify({'id': o['id'], 'created': False})
    if dev['status'] in ('broken', 'maintenance'):
        raise ApiError('الطاولة معطّلة أو في الصيانة')
    d = body()
    cust = own('customers', d['customer_id'], 'العميل') if d.get('customer_id') else None
    oid = new_order('cashier', cust['id'] if cust else None)
    run('UPDATE orders SET device_id=? WHERE id=?', (did, oid))
    audit('table_order_open', 'order', oid, new={'device': dev['name']})
    return jsonify({'id': oid, 'created': True})


@bp.patch('/devices/<int:did>')
@need('devices', 'edit')
def devices_update(did):
    dev = own('devices', did, 'الجهاز')
    d = body()
    new = {}
    if 'name' in d and clean(d['name']):
        new['name'] = clean(d['name'])
    if 'hourly_rate' in d:
        new['hourly_rate'] = to_int(d['hourly_rate'], 'سعر الساعة', 0)
        if not has('devices', 'configure'):
            raise ApiError('تغيير الأسعار يحتاج صلاحية إعداد', 403)
    if 'status' in d:
        if d['status'] not in ('available', 'broken', 'maintenance'):
            raise ApiError('حالة غير صالحة')
        if d['status'] != 'available' and qone("SELECT 1 FROM game_sessions WHERE device_id=? AND status!='ended'", (did,)):
            raise ApiError('أنهِ الجلسة الجارية على الجهاز أولاً')
        new['status'] = d['status']
    if 'notes' in d:
        new['notes'] = d['notes']
    if not new:
        raise ApiError('لا تغييرات')
    run('UPDATE devices SET ' + ','.join(f'{k}=?' for k in new) + ' WHERE id=?', (*new.values(), did))
    audit('device_update', 'device', did, old={k: dev[k] for k in new}, new=new)
    return jsonify({'ok': True})


def _delete_blocker(dev):
    """Why this table cannot be removed right now (None = free to remove). Old sessions and paid invoices stay in the reports."""
    did = dev['id']
    if qone("SELECT 1 FROM game_sessions WHERE device_id=? AND status!='ended'", (did,)):
        return 'عليها جلسة لعب شغّالة'
    if qone("SELECT 1 FROM orders WHERE tenant_id=? AND device_id=? AND status IN ('open','cancel_requested')", (T(), did)):
        return 'عليها فاتورة غير مسوّاة'
    if qone("SELECT 1 FROM reservations WHERE tenant_id=? AND device_id=? AND status IN ('active','confirmed','pending') "
            "AND (starts_at IS NULL OR ends_at>?)", (T(), did, now())):
        return 'عليها حجز'
    return None


@bp.delete('/devices/<int:did>')
@need('devices', 'delete')
def devices_delete(did):
    dev = own('devices', did, 'الطاولة', 'AND active=1')
    why = _delete_blocker(dev)
    if why:
        raise ApiError(f'ما أكدر أحذف «{dev["name"]}»: {why}. سوِّ الحساب أو ألغِه أولاً.')
    run('UPDATE devices SET active=0 WHERE id=?', (did,))
    audit('device_archive', 'device', did, old={'name': dev['name']})
    return jsonify({'ok': True})


@bp.post('/devices/bulk-delete')
@need('devices', 'delete')
def devices_bulk_delete():
    """Remove several tables at once. All or nothing: if one of them is busy nothing is removed and the error names it."""
    ids = body().get('ids')
    if not isinstance(ids, list) or not ids:
        raise ApiError('اختر طاولة واحدة على الأقل')
    if len(ids) > BULK_MAX:
        raise ApiError(f'الحد الأقصى {BULK_MAX} طاولة بالمرة الواحدة')
    ids = list(dict.fromkeys(to_int(i, 'الطاولة', 1) for i in ids))
    devs = [own('devices', i, 'الطاولة', 'AND active=1') for i in ids]
    blocked = [(dv['name'], _delete_blocker(dv)) for dv in devs]
    blocked = [b for b in blocked if b[1]]
    if blocked:
        raise ApiError('ما أكدر أحذف: ' + '، '.join(f'{n} ({w})' for n, w in blocked[:5]) + ('…' if len(blocked) > 5 else ''))
    for dv in devs:
        run('UPDATE devices SET active=0 WHERE id=?', (dv['id'],))
        audit('device_archive', 'device', dv['id'], old={'name': dv['name']})
    return jsonify({'deleted': len(devs)})


@bp.get('/games')
@need('sessions', 'view')
def games_list():
    return jsonify({'games': qall('SELECT * FROM games WHERE tenant_id=? AND active=1 ORDER BY name', (T(),))})


def _game_block(d, partial=False):
    """Optional default block of a game: «15 دقيقة» for «1,000 د.ع». The price needs its minutes."""
    out = {}
    has_m, has_p = d.get('minutes') not in (None, ''), d.get('price') not in (None, '')
    if has_p and not has_m and not (partial and d.get('minutes') is None and 'minutes' not in d):
        raise ApiError('اكتب الوقت (بالدقائق) مع السعر')
    if has_m or 'minutes' in d:
        out['minutes'] = _block_minutes(d['minutes']) if has_m else None
    if has_p or 'price' in d:
        p = to_int(d['price'], 'السعر', 0) if has_p else None
        if p is not None and p > 100_000_000:
            raise ApiError('السعر كبير جداً')
        out['price'] = p
    return out


@bp.post('/games')
@need('devices', 'create')
def games_create():
    require_feature('sessions')
    d = body()
    name = clean(d.get('name'))
    if not name or d.get('platform') not in ('pc', 'ps5'):
        raise ApiError('اسم اللعبة والمنصة (pc/ps5) مطلوبان')
    blk = _game_block(d)
    gid = run('INSERT INTO games(tenant_id,name,platform,minutes,price) VALUES(?,?,?,?,?)',
              (T(), name, d['platform'], blk.get('minutes'), blk.get('price'))).lastrowid
    audit('game_create', 'game', gid, new={'name': name, **blk})
    return jsonify({'id': gid})


@bp.patch('/games/<int:gid>')
@need('devices', 'edit')
def games_update(gid):
    require_feature('sessions')
    own('games', gid, 'اللعبة')
    d = body()
    if clean(d.get('name')):
        run('UPDATE games SET name=? WHERE id=?', (clean(d['name']), gid))
    blk = _game_block(d, partial=True)
    for k, v in blk.items():
        run(f'UPDATE games SET {k}=? WHERE id=?', (v, gid))
    if d.get('active') is False:
        run('UPDATE games SET active=0 WHERE id=?', (gid,))
    audit('game_update', 'game', gid, new=d)
    return jsonify({'ok': True})


# ================================================================ sessions
def active_seconds(s, at=None):
    end = parse(s['ended_at']) if s['ended_at'] else (parse(s['paused_at']) if s['paused_at'] else (at or now_dt()))
    return max(0, int((end - parse(s['started_at'])).total_seconds()) - s['paused_sec'])


def session_price(rate, secs, plan_minutes=None, plan_price=None):
    """Open time: rate * time, rounded up to the billing step. Fixed plan: the plan price covers its minutes
    (even if the guest leaves early); time beyond it continues at the plan's own per-minute rate (`rate`)."""
    step = max(1, to_int(setting('billing_rounding') or 250, 'التقريب', 1))
    if plan_minutes and plan_price is not None:
        extra = secs - plan_minutes * 60
        return plan_price if extra <= 0 else plan_price + int(math.ceil(rate * extra / 3600 / step) * step)
    if secs <= 0:
        return 0
    return int(math.ceil(rate * secs / 3600 / step) * step)


def session_view(s):
    secs = active_seconds(s)
    out = dict(s)
    out['seconds'] = secs
    out['price_now'] = s['price'] if s['status'] == 'ended' else session_price(s['rate'], secs, s.get('plan_minutes'), s.get('plan_price'))
    if s.get('planned_minutes'):
        out['remaining_seconds'] = max(0, s['planned_minutes'] * 60 - secs)
    return out


def next_number(prefix):
    n = qone('SELECT COUNT(*)+1 n FROM orders WHERE tenant_id=?', (T(),))['n']
    return f'{prefix}{local_now().strftime("%y%m%d")}-{n:04d}'


def new_order(source='cashier', customer_id=None, status='open', note=None):
    num = next_number('S' if source == 'session' else 'Q' if source == 'qr' else 'B')
    return run('INSERT INTO orders(tenant_id,number,customer_id,user_id,status,source,note,created_at) VALUES(?,?,?,?,?,?,?,?)',
               (T(), num, customer_id, g.user['id'], status, source, note, now())).lastrowid


def _block_minutes(v):
    m = to_int(v, 'المدة بالدقائق', 1)
    if m > 600:
        raise ApiError('المدة كبيرة جداً (الحد الأقصى 600 دقيقة)')
    return m


def _block_price(dev, minutes, given, game=None):
    """Price of a time block typed on the spot (e.g. a game for 15 minutes). The manager/owner (pos.approve) may type any
    price. For everybody else the price is the game's own price when the minutes are the game's own minutes, otherwise the
    table's hourly rate for those minutes (rounded up to the billing step), so an employee cannot under-charge."""
    step = max(1, to_int(setting('billing_rounding') or 250, 'التقريب', 1))
    auto = int(math.ceil(dev['hourly_rate'] * minutes / 60 / step) * step)
    own_price = game['price'] if game and game.get('price') is not None and game.get('minutes') == minutes else None
    base = own_price if own_price is not None else auto
    if given is None or given == '':
        return base
    price = to_int(given, 'السعر', 0)
    if price > 100_000_000:
        raise ApiError('السعر كبير جداً')
    if price not in (auto, base) and not has('pos', 'approve'):
        raise ApiError('تحديد السعر يدوياً للمدير فقط', 403)
    return price


@bp.post('/sessions')
@need('sessions', 'create')
def session_start():
    d = body()
    dev = own('devices', d.get('device_id'), 'الجهاز', 'AND active=1')
    if dev['status'] in ('broken', 'maintenance'):
        raise ApiError('الجهاز معطّل أو في الصيانة')
    if qone("SELECT 1 FROM game_sessions WHERE device_id=? AND status!='ended'", (dev['id'],)):
        raise ApiError('الجهاز مشغول بجلسة أخرى')
    cust = own('customers', d['customer_id'], 'العميل') if d.get('customer_id') else None
    game = own('games', d['game_id'], 'اللعبة') if d.get('game_id') else None
    r = qone("SELECT * FROM reservations WHERE device_id=? AND status='active'", (dev['id'],))
    if r:
        run("UPDATE reservations SET status='used' WHERE id=?", (r['id'],))
    planned = to_int(d['planned_minutes'], 'المدة', 1) if d.get('planned_minutes') else None
    plan, rate, pm, pp, pname = None, dev['hourly_rate'], None, None, None
    if d.get('plan_id'):
        plan = own('price_plans', d['plan_id'], 'الباقة')
        pname = plan['name']
        if plan['kind'] != dev['kind']:
            raise ApiError('هذه الباقة لا تخص هذا النوع من الأجهزة')
        if plan['minutes']:        # fixed block: the clock counts down; overtime continues at the block's own per-minute rate
            planned, pm, pp, rate = plan['minutes'], plan['minutes'], plan['price'], int(round(plan['price'] * 60 / plan['minutes']))
        else:                       # open time billed by the clock at the plan's hourly price
            rate = plan['price']
    elif d.get('custom_minutes') not in (None, ''):     # a block typed on the spot when a game is added: «15 دقيقة» (+ price)
        m = _block_minutes(d['custom_minutes'])
        pp = _block_price(dev, m, d.get('custom_price'), game)
        planned, pm, rate, pname = m, m, int(round(pp * 60 / m)), f'{m} دقيقة'
    o = _open_table_order(dev['id'])   # the table may already have an invoice (drinks ordered first): the game joins it
    if o and o['status'] != 'open':
        raise ApiError('على الطاولة طلب بانتظار قرار الإلغاء')
    if o:
        oid = o['id']
        if cust and not o['customer_id']:
            run('UPDATE orders SET customer_id=? WHERE id=?', (cust['id'], oid))
    else:
        oid = new_order('cashier', cust['id'] if cust else None)
        run('UPDATE orders SET device_id=? WHERE id=?', (dev['id'], oid))
    sid = run('INSERT INTO game_sessions(tenant_id,device_id,customer_id,game_id,user_id,order_id,started_at,planned_minutes,'
              'rate,controller,accessories,note,plan_id,plan_name,plan_minutes,plan_price) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
              (T(), dev['id'], cust['id'] if cust else None, game['id'] if game else None, g.user['id'], oid, now(),
               planned, rate, clean(d.get('controller'), 40), clean(d.get('accessories'), 120),
               clean(d.get('note'), 200), plan['id'] if plan else None, pname, pm, pp)).lastrowid
    audit('session_start', 'session', sid, new={'device': dev['name'], 'rate': rate, 'plan': pname, 'plan_price': pp, 'game': game['name'] if game else None, 'custom_block': bool(not plan and pm)})
    return jsonify({'id': sid, 'order_id': oid})


def _active_session(sid):
    s = own('game_sessions', sid, 'الجلسة')
    if s['status'] == 'ended':
        raise ApiError('الجلسة منتهية')
    return s


@bp.post('/sessions/<int:sid>/pause')
@need('sessions', 'edit')
def session_pause(sid):
    s = _active_session(sid)
    if s['status'] != 'active':
        raise ApiError('الجلسة متوقفة مسبقاً')
    run("UPDATE game_sessions SET status='paused',paused_at=? WHERE id=?", (now(), sid))
    audit('session_pause', 'session', sid)
    return jsonify({'ok': True})


@bp.post('/sessions/<int:sid>/resume')
@need('sessions', 'edit')
def session_resume(sid):
    s = _active_session(sid)
    if s['status'] != 'paused':
        raise ApiError('الجلسة ليست متوقفة')
    add = int((now_dt() - parse(s['paused_at'])).total_seconds())
    run("UPDATE game_sessions SET status='active',paused_at=NULL,paused_sec=paused_sec+? WHERE id=?", (add, sid))
    audit('session_resume', 'session', sid)
    return jsonify({'ok': True})


@bp.post('/sessions/<int:sid>/extend')
@need('sessions', 'edit')
def session_extend(sid):
    s = _active_session(sid)
    m = to_int(body().get('minutes'), 'الدقائق', 1)
    if m > 600:
        raise ApiError('التمديد كبير جداً')
    base = s['planned_minutes'] or math.ceil(active_seconds(s) / 60)
    run('UPDATE game_sessions SET planned_minutes=?,extensions=extensions+1 WHERE id=?', (base + m, sid))
    audit('session_extend', 'session', sid, new={'minutes': m})
    return jsonify({'planned_minutes': base + m})


@bp.post('/sessions/<int:sid>/transfer')
@need('sessions', 'edit')
def session_transfer(sid):
    s = _active_session(sid)
    dev = own('devices', body().get('device_id'), 'الجهاز', 'AND active=1')
    if dev['id'] == s['device_id']:
        raise ApiError('الجهاز نفسه')
    if dev['status'] in ('broken', 'maintenance') or qone("SELECT 1 FROM game_sessions WHERE device_id=? AND status!='ended'", (dev['id'],)):
        raise ApiError('الجهاز الهدف غير متاح')
    if s['plan_minutes']:
        raise ApiError('جلسة الباقة المحددة بوقت لا تُنقل؛ أنهِها وابدأ جلسة جديدة على الطاولة الأخرى')
    other = _open_table_order(dev['id'])
    if other and other['id'] != s['order_id']:
        raise ApiError('الطاولة الهدف عليها فاتورة مفتوحة؛ أغلقها أو اختر طاولة فارغة')
    # close the current segment at the old rate and continue on the new device
    secs = active_seconds(s)
    seg = session_price(s['rate'], secs)
    t = now()
    run("UPDATE game_sessions SET status='ended',ended_at=?,price=? WHERE id=?", (t, seg, sid))
    if seg:
        run("INSERT INTO order_items(order_id,kind,name,qty,price,cost,department) VALUES(?,?,?,?,?,?,?)",
            (s['order_id'], 'session', f'جلسة لعب (قبل النقل) {secs // 60} د', 1, seg, 0, 'gaming'))
    nid = run('INSERT INTO game_sessions(tenant_id,device_id,customer_id,game_id,user_id,order_id,started_at,planned_minutes,'
              'rate,controller,accessories,note,transfer_from) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
              (T(), dev['id'], s['customer_id'], s['game_id'], s['user_id'], s['order_id'], t, None, dev['hourly_rate'],
               s['controller'], s['accessories'], s['note'], sid)).lastrowid
    run('UPDATE orders SET device_id=? WHERE id=?', (dev['id'], s['order_id']))
    audit('session_transfer', 'session', sid, new={'to_device': dev['name'], 'new_session': nid})
    return jsonify({'id': nid})


@bp.post('/sessions/<int:sid>/stop')
@need('sessions', 'edit')
def session_stop(sid):
    s = _active_session(sid)
    if s['status'] == 'paused':
        run('UPDATE game_sessions SET paused_sec=paused_sec+?,paused_at=NULL WHERE id=?',
            (int((now_dt() - parse(s['paused_at'])).total_seconds()), sid))
        s = own('game_sessions', sid)
    secs = active_seconds(s)
    price = session_price(s['rate'], secs, s['plan_minutes'], s['plan_price'])
    run("UPDATE game_sessions SET status='ended',ended_at=?,price=?,paused_at=NULL WHERE id=?", (now(), price, sid))
    if price:
        label = f"{s['plan_name']} — " if s['plan_name'] else ''
        run("INSERT INTO order_items(order_id,kind,name,qty,price,cost,department) VALUES(?,?,?,?,?,?,?)",
            (s['order_id'], 'session', f'{label}جلسة لعب {secs // 60} د', 1, price, 0, 'gaming'))
    recalc(s['order_id'])
    audit('session_stop', 'session', sid, new={'seconds': secs, 'price': price})
    return jsonify({'seconds': secs, 'price': price, 'order_id': s['order_id']})


@bp.patch('/sessions/<int:sid>')
@need('sessions', 'view')
def session_set_game(sid):
    """Pick (or clear) the game being played on a running session: the «الألعاب» section of the table screen.
    With add_minutes (+ add_price) it also adds another block of time to a fixed-time session: the block grows, the price grows."""
    s = _active_session(sid)
    d = body()
    if g.user['role'] == 'employee' and g.user.get('job') != 'cashier':
        if 'game_id' not in d or not set(d).issubset({'game_id', 'add_minutes'}) or 'add_price' in d:
            raise ApiError('الموظف يستطيع اختيار اللعبة وإضافة وقت بالسعر المحسوب تلقائياً فقط', 403)
    elif not has('sessions', 'edit'):
        raise ApiError('غير مسموح بتعديل الجلسة', 403)
    gid = d.get('game_id')
    game = own('games', gid, 'اللعبة', 'AND active=1') if gid else None
    out = {'ok': True, 'game_name': game['name'] if game else None}
    sets, args, new = ['game_id=?'], [game['id'] if game else None], {'game_id': game['id'] if game else None, 'game': game['name'] if game else None}
    if d.get('add_minutes') not in (None, ''):
        if not s['plan_minutes']:
            raise ApiError('الجلسة شغّالة بوقت مفتوح (تُحسب بالساعة)، فما يصير تضيف لها وقتاً بسعر ثابت. اترك الوقت فارغاً لتغيير اللعبة فقط')
        m = _block_minutes(d['add_minutes'])
        price = _block_price(own('devices', s['device_id'], 'الجهاز'), m, d.get('add_price'), game)
        tot_min, tot_price = s['plan_minutes'] + m, (s['plan_price'] or 0) + price
        sets += ['planned_minutes=?', 'plan_minutes=?', 'plan_price=?', 'rate=?', 'plan_name=?', 'extensions=extensions+1']
        args += [(s['planned_minutes'] or s['plan_minutes']) + m, tot_min, tot_price, int(round(tot_price * 60 / tot_min)), f'{tot_min} دقيقة']
        new.update(add_minutes=m, add_price=price, total_minutes=tot_min, total_price=tot_price)
        out.update(added_minutes=m, added_price=price, total_minutes=tot_min, total_price=tot_price)
    run(f"UPDATE game_sessions SET {','.join(sets)} WHERE id=?", (*args, sid))
    audit('session_game', 'session', sid, old={'game_id': s['game_id'], 'plan_minutes': s['plan_minutes'], 'plan_price': s['plan_price']}, new=new)
    return jsonify(out)


@bp.get('/sessions')
@need('sessions', 'view')
def sessions_list():
    d1 = request.args.get('from') or today_local()
    d2 = request.args.get('to') or d1
    from .core import day_range
    a, b = day_range(d1, d2)
    rows = qall('SELECT s.*,d.name device_name,d.kind,c.name customer_name,g.name game_name FROM game_sessions s '
                'JOIN devices d ON d.id=s.device_id LEFT JOIN customers c ON c.id=s.customer_id '
                'LEFT JOIN games g ON g.id=s.game_id WHERE s.tenant_id=? AND s.started_at>=? AND s.started_at<? '
                'ORDER BY s.id DESC LIMIT 500', (T(), a, b))
    return jsonify({'sessions': [session_view(r) for r in rows]})


@bp.post('/reservations')
@need('sessions', 'create')
def reserve():
    d = body()
    dev = own('devices', d.get('device_id'), 'الجهاز', 'AND active=1')
    if dev['status'] in ('broken', 'maintenance'):
        raise ApiError('الجهاز معطّل')
    if qone("SELECT 1 FROM game_sessions WHERE device_id=? AND status!='ended'", (dev['id'],)) or \
       qone("SELECT 1 FROM reservations WHERE device_id=? AND status='active' AND starts_at IS NULL", (dev['id'],)):
        raise ApiError('الجهاز غير متاح للحجز')
    cust = own('customers', d['customer_id'], 'العميل') if d.get('customer_id') else None
    rid = run('INSERT INTO reservations(tenant_id,device_id,customer_id,note,user_id,created_at) VALUES(?,?,?,?,?,?)',
              (T(), dev['id'], cust['id'] if cust else None, clean(d.get('note'), 200), g.user['id'], now())).lastrowid
    audit('reservation_create', 'reservation', rid)
    return jsonify({'id': rid})


@bp.delete('/reservations/<int:rid>')
@need('sessions', 'edit')
def reserve_cancel(rid):
    own('reservations', rid, 'الحجز')
    run("UPDATE reservations SET status='cancelled' WHERE id=?", (rid,))
    audit('reservation_cancel', 'reservation', rid)
    return jsonify({'ok': True})


# ================================================================ catalogue
def product_cost(p):
    rec = qall('SELECT r.qty,i.avg_cost FROM recipes r JOIN inventory_items i ON i.id=r.item_id WHERE r.product_id=?', (p['id'],))
    if rec:
        return int(round(sum(r['qty'] * r['avg_cost'] for r in rec)))
    if p.get('item_id'):
        i = qone('SELECT avg_cost FROM inventory_items WHERE id=?', (p['item_id'],))
        if i and i['avg_cost']:
            return int(round(i['avg_cost']))
    return p['cost']


@bp.get('/categories')
@need('products', 'view')
def cats_list():
    _ensure_category_templates()
    return jsonify({'categories': qall('SELECT c.*,(SELECT COUNT(*) FROM products p WHERE p.category_id=c.id AND p.active=1) n '
                                       'FROM categories c WHERE c.tenant_id=? AND c.active=1 ORDER BY c.sort,c.name', (T(),)),
                    'departments': DEPTS})


@bp.get('/product-assist')
@need('products', 'view')
def product_assist():
    _ensure_category_templates()
    name = clean(request.args.get('name'), 120)
    cid = request.args.get('category_id')
    category = own('categories', cid, 'القسم', 'AND active=1') if cid else (_category_for_product(name) if name else None)
    suggestions = []
    if category:
        suggestions = qall('SELECT i.id item_id,i.name,i.unit FROM category_ingredient_templates t '
                            'JOIN inventory_items i ON i.id=t.item_id WHERE t.tenant_id=? AND t.category_id=? '
                            'AND i.active=1 ORDER BY t.sort,i.name', (T(), category['id']))
    return jsonify({'category_id': category['id'] if category else None,
                    'category_name': category['name'] if category else None,
                    'matched': bool(category), 'suggestions': suggestions})


@bp.get('/categories/<int:cid>/ingredients')
@need('products', 'view')
def category_ingredients(cid):
    own('categories', cid, 'القسم', 'AND active=1')
    _ensure_category_templates()
    rows = qall('SELECT i.id item_id,i.name,i.unit,t.sort FROM category_ingredient_templates t '
                'JOIN inventory_items i ON i.id=t.item_id WHERE t.tenant_id=? AND t.category_id=? '
                'AND i.active=1 ORDER BY t.sort,i.name', (T(), cid))
    return jsonify({'ingredients': rows})


@bp.post('/categories/<int:cid>/ingredients')
@need('products', 'edit')
def category_ingredient_add(cid):
    own('categories', cid, 'القسم', 'AND active=1')
    d = body()
    if d.get('item_id'):
        item = own('inventory_items', d.get('item_id'), 'مادة المخزون', 'AND active=1')
    else:
        if not has('inventory', 'create'):
            raise ApiError('تحتاج صلاحية إنشاء مادة في المخزون', 403)
        name = clean(d.get('name'), 100)
        unit = clean(d.get('unit'), 20)
        if not name:
            raise ApiError('اسم المادة مطلوب')
        if unit not in ('مل', 'غرام', 'قطعة'):
            raise ApiError('وحدة المادة يجب أن تكون مل أو غرام أو قطعة')
        item = qone('SELECT * FROM inventory_items WHERE tenant_id=? AND lower(name)=lower(?) AND active=1 ORDER BY id LIMIT 1',
                    (T(), name))
        if not item:
            iid = run('INSERT INTO inventory_items(tenant_id,name,kind,unit) VALUES(?,?,?,?)',
                      (T(), name, 'ingredient', unit)).lastrowid
            item = own('inventory_items', iid, 'المادة')
    run('INSERT OR IGNORE INTO category_ingredient_templates(tenant_id,category_id,item_id,sort) '
        'VALUES(?,?,?,COALESCE((SELECT MAX(sort)+1 FROM category_ingredient_templates WHERE tenant_id=? AND category_id=?),0))',
        (T(), cid, item['id'], T(), cid))
    audit('category_ingredient_add', 'category', cid, new={'item_id': item['id'], 'name': item['name']})
    return jsonify({'ok': True, 'item_id': item['id']})


@bp.delete('/categories/<int:cid>/ingredients/<int:iid>')
@need('products', 'edit')
def category_ingredient_remove(cid, iid):
    own('categories', cid, 'القسم', 'AND active=1')
    run('DELETE FROM category_ingredient_templates WHERE tenant_id=? AND category_id=? AND item_id=?', (T(), cid, iid))
    audit('category_ingredient_remove', 'category', cid, new={'item_id': iid})
    return jsonify({'ok': True})


@bp.post('/categories')
@need('products', 'create')
def cats_create():
    d = body()
    name = clean(d.get('name'))
    dept = d.get('department', 'mini_bar')
    if not name or dept not in ('mini_bar', 'hookah'):
        raise ApiError('اسم القسم ونوعه (مشروبات/أركيلة) مطلوبان')
    if qone('SELECT 1 FROM categories WHERE tenant_id=? AND active=1 AND name=?', (T(), name)):
        raise ApiError('هذا القسم موجود')
    emoji = clean(d.get('emoji'), 12) or '📦'
    cid = run('INSERT INTO categories(tenant_id,name,department,emoji) VALUES(?,?,?,?)', (T(), name, dept, emoji)).lastrowid
    audit('category_create', 'category', cid, new=d)
    return jsonify({'id': cid})


@bp.patch('/categories/<int:cid>')
@need('products', 'edit')
def cats_update(cid):
    c = own('categories', cid, 'القسم', 'AND active=1')
    d = body()
    f = {}
    if 'name' in d:
        f['name'] = clean(d['name'])
        if not f['name']:
            raise ApiError('اسم القسم مطلوب')
        if qone('SELECT 1 FROM categories WHERE tenant_id=? AND active=1 AND name=? AND id!=?', (T(), f['name'], cid)):
            raise ApiError('هذا الاسم مستخدم لقسم آخر')
    if 'department' in d:
        if d['department'] not in ('mini_bar', 'hookah'):
            raise ApiError('نوع القسم غير صالح')
        f['department'] = d['department']
    if 'emoji' in d:
        f['emoji'] = clean(d['emoji'], 12) or '📦'
    if 'sort' in d:
        f['sort'] = to_int(d['sort'], 'الترتيب', 0)
    if not f:
        raise ApiError('لا تغييرات')
    run('UPDATE categories SET ' + ','.join(f'{k}=?' for k in f) + ' WHERE id=?', (*f.values(), cid))
    if 'department' in f:
        run('UPDATE products SET department=? WHERE category_id=?', (f['department'], cid))
    audit('category_update', 'category', cid, old={k: c[k] for k in f}, new=f)
    return jsonify({'ok': True})


@bp.delete('/categories/<int:cid>')
@need('products', 'delete')
def cats_archive(cid):
    c = own('categories', cid, 'القسم', 'AND active=1')
    if qone('SELECT 1 FROM products WHERE category_id=? AND active=1', (cid,)):
        raise ApiError('بهذا القسم أصناف: انقلها لقسم ثاني أو احذفها أولاً')
    run('UPDATE categories SET active=0 WHERE id=?', (cid,))
    audit('category_archive', 'category', cid, old={'name': c['name']})
    return jsonify({'ok': True})


@bp.get('/products')
@need('products', 'view')
def products_list():
    rows = qall('SELECT p.*,c.name category_name FROM products p LEFT JOIN categories c ON c.id=p.category_id '
                'WHERE p.tenant_id=? AND p.active=1 ORDER BY c.name,p.name', (T(),))
    show_cost = has('products', 'edit')
    out = []
    for r in rows:
        r['recipe'] = qall('SELECT r.item_id,r.qty,i.name,i.unit FROM recipes r JOIN inventory_items i ON i.id=r.item_id '
                           'WHERE r.product_id=?', (r['id'],))
        r['prepared_in_batches'] = bool(qone('SELECT 1 FROM preparation_recipes WHERE tenant_id=? AND product_id=?',
                                              (T(), r['id'])))
        if show_cost:
            r['cost_calc'] = product_cost(r)
            r['margin_pct'] = round((r['price'] - r['cost_calc']) * 100 / r['price'], 1) if r['price'] else 0
        else:
            r.pop('cost', None)
        out.append(r)
    return jsonify({'products': out})


def _product_fields(d, partial=False):
    f = {}
    if not partial or 'name' in d:
        f['name'] = clean(d.get('name'))
        if not f['name']:
            raise ApiError('اسم المنتج مطلوب')
    if not partial or 'price' in d:
        f['price'] = to_int(d.get('price'), 'السعر', 0)
    if 'cost' in d:
        f['cost'] = to_int(d['cost'], 'الكلفة', 0)
    if 'cup_type' in d:
        if d['cup_type'] not in ('', 'glass', 'plastic'):
            raise ApiError('نوع الكوب غير صالح')
        f['cup_type'] = d['cup_type'] or ''
    if 'category_id' in d:
        if d['category_id']:
            c = own('categories', d['category_id'], 'التصنيف')
            f['category_id'] = c['id']
            f['department'] = c['department']
        else:
            f['category_id'] = None
    if 'department' in d and 'category_id' not in f:
        if d['department'] not in ('mini_bar', 'hookah'):
            raise ApiError('قسم غير صالح')
        f['department'] = d['department']
    if 'item_id' in d:
        f['item_id'] = own('inventory_items', d['item_id'], 'مادة المخزون')['id'] if d['item_id'] else None
    return f


def _set_recipe(pid, recipe):
    if recipe is None:
        return
    run('DELETE FROM recipes WHERE product_id=?', (pid,))
    for r in recipe:
        item = own('inventory_items', r.get('item_id'), 'مكوّن الوصفة')
        q = to_num(r.get('qty'), 'كمية المكوّن', 0)
        if q > 0:
            run('INSERT OR REPLACE INTO recipes(product_id,item_id,qty) VALUES(?,?,?)', (pid, item['id'], q))


@bp.post('/products')
@need('products', 'create')
def products_create():
    d = body()
    _ensure_category_templates()
    if not d.get('category_id'):
        inferred = _category_for_product(d.get('name'))
        if inferred:
            d['category_id'] = inferred['id']
    f = _product_fields(d)
    f.setdefault('department', 'mini_bar')
    pid = run('INSERT INTO products(tenant_id,' + ','.join(f) + ') VALUES(?,' + ','.join('?' * len(f)) + ')',
              (T(), *f.values())).lastrowid
    _set_recipe(pid, d.get('recipe'))
    _remember_product_category(f.get('name'), f.get('category_id'))
    audit('product_create', 'product', pid, new=f)
    return jsonify({'id': pid})


@bp.patch('/products/<int:pid>')
@need('products', 'edit')
def products_update(pid):
    p = own('products', pid, 'المنتج')
    d = body()
    f = _product_fields(d, partial=True)
    if 'price' in f and f['price'] != p['price'] and not has('products', 'configure'):
        raise ApiError('تغيير الأسعار يحتاج صلاحية إعداد', 403)
    if f:
        run('UPDATE products SET ' + ','.join(f'{k}=?' for k in f) + ' WHERE id=?', (*f.values(), pid))
    _set_recipe(pid, d.get('recipe'))
    _remember_product_category(f.get('name', p['name']), f.get('category_id', p['category_id']))
    audit('product_update', 'product', pid, old={k: p[k] for k in f}, new=f, reason=d.get('reason'))
    return jsonify({'ok': True})


IMG_MAX = 2 * 1024 * 1024


def _img_ext(head):
    """The real type of the uploaded bytes (never trust the file name)."""
    if head[:3] == b'\xff\xd8\xff':
        return 'jpg'
    if head[:8] == b'\x89PNG\r\n\x1a\n':
        return 'png'
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'webp'
    return None


def product_image_dir():
    p = os.path.join(current_app.config['UPLOAD_DIR'], 'products')
    os.makedirs(p, exist_ok=True)
    return p


def _drop_image(name):
    if name and re.fullmatch(r'[0-9a-f]{24}\.(jpg|png|webp)', name):
        try:
            os.remove(os.path.join(product_image_dir(), name))
        except OSError:
            pass


@bp.post('/products/<int:pid>/image')
@need('products', 'edit')
def product_image_set(pid):
    p = own('products', pid, 'المنتج')
    f = request.files.get('file')
    if not f:
        raise ApiError('اختر صورة')
    data = f.read(IMG_MAX + 1)
    if len(data) > IMG_MAX:
        raise ApiError('الصورة كبيرة، الحد 2 ميغابايت')
    ext = _img_ext(data[:16])
    if not ext:
        raise ApiError('الملف ليس صورة صالحة (jpg أو png أو webp)')
    name = secrets.token_hex(12) + '.' + ext
    with open(os.path.join(product_image_dir(), name), 'wb') as fh:
        fh.write(data)
    run('UPDATE products SET image=? WHERE id=?', (name, pid))
    _drop_image(p['image'])
    audit('product_image_set', 'product', pid)
    return jsonify({'image': name})


@bp.delete('/products/<int:pid>/image')
@need('products', 'edit')
def product_image_clear(pid):
    p = own('products', pid, 'المنتج')
    run('UPDATE products SET image=NULL WHERE id=?', (pid,))
    _drop_image(p['image'])
    audit('product_image_clear', 'product', pid)
    return jsonify({'ok': True})


@bp.delete('/products/<int:pid>')
@need('products', 'delete')
def products_archive(pid):
    own('products', pid, 'المنتج')
    run('UPDATE products SET active=0 WHERE id=?', (pid,))
    audit('product_archive', 'product', pid)
    return jsonify({'ok': True})


# ================================================================ customers
@bp.get('/customers')
@need('customers', 'view')
def customers_list():
    q = clean(request.args.get('q'), 50)
    sql, args = 'SELECT * FROM customers WHERE tenant_id=? AND active=1', [T()]
    if q:
        sql += ' AND (name LIKE ? OR phone LIKE ?)'
        args += [f'%{q}%', f'%{q}%']
    rows = qall(sql + ' ORDER BY name LIMIT 300', args)
    return jsonify({'customers': rows})


@bp.post('/customers')
@need('customers', 'create')
def customers_create():
    d = body()
    name = clean(d.get('name'))
    if not name:
        raise ApiError('اسم العميل مطلوب')
    cid = run('INSERT INTO customers(tenant_id,name,phone,notes,birthday,marketing_opt_out,created_by,created_at) VALUES(?,?,?,?,?,?,?,?)',
              (T(), name, clean(d.get('phone'), 30), clean(d.get('notes'), 300), norm_birthday(d.get('birthday')),
               1 if d.get('marketing_opt_out') else 0, g.user['id'], now())).lastrowid
    audit('customer_create', 'customer', cid, new={'name': name})
    return jsonify({'id': cid})


@bp.patch('/customers/<int:cid>')
@need('customers', 'edit')
def customers_update(cid):
    own('customers', cid, 'العميل')
    d = body()
    for k in ('name', 'phone', 'notes'):
        if k in d:
            run(f'UPDATE customers SET {k}=? WHERE id=?', (clean(d[k], 300), cid))
    if 'birthday' in d:
        run('UPDATE customers SET birthday=? WHERE id=?', (norm_birthday(d['birthday']), cid))
    if 'marketing_opt_out' in d:
        run('UPDATE customers SET marketing_opt_out=? WHERE id=?', (1 if d['marketing_opt_out'] else 0, cid))
    audit('customer_update', 'customer', cid, new=d)
    return jsonify({'ok': True})


@bp.get('/customers/<int:cid>')
@need('customers', 'view')
def customers_detail(cid):
    c = own('customers', cid, 'العميل')
    hours = qone("SELECT COALESCE(SUM(CAST((julianday(ended_at)-julianday(started_at))*86400 AS INTEGER)-paused_sec),0) s "
                 "FROM game_sessions WHERE customer_id=? AND status='ended'", (cid,))['s']
    spent = qone("SELECT COALESCE(SUM(total),0) s FROM orders WHERE customer_id=? AND status='completed'", (cid,))['s']
    fav = qall("SELECT oi.name,SUM(oi.qty) q FROM order_items oi JOIN orders o ON o.id=oi.order_id "
               "WHERE o.customer_id=? AND o.status='completed' AND oi.kind='product' GROUP BY oi.name ORDER BY q DESC LIMIT 5", (cid,))
    ledger = qall('SELECT delta,reason,order_id,created_at FROM loyalty_ledger WHERE customer_id=? ORDER BY id DESC LIMIT 20', (cid,))
    c.update({'gaming_hours': round(hours / 3600, 1), 'total_spent': spent, 'favorites': fav, 'ledger': ledger,
              'point_value': to_int(setting('loyalty_point_value') or 50, 'قيمة النقطة', 0)})
    return jsonify({'customer': c})


def norm_birthday(v):
    """Accepts YYYY-MM-DD or MM-DD; stores the same shape (the year is optional)."""
    v = clean(v, 12)
    if not v:
        return None
    for fmt, n in (('%Y-%m-%d', 10), ('%m-%d', 5)):
        try:
            datetime.strptime(v if n == 10 else '2000-' + v, '%Y-%m-%d')
            if len(v) == n:
                return v
        except ValueError:
            pass
    raise ApiError('تاريخ الميلاد غير صالح (مثال: 1998-05-21 أو 05-21)')


def vip_tier(points):
    return 'ذهبي' if points >= 2000 else 'VIP' if points >= 500 else 'عادي'


# ================================================================ POS / orders
def recalc(oid):
    r = qone('SELECT COALESCE(SUM(qty*price),0) s FROM order_items WHERE order_id=?', (oid,))
    o = qone('SELECT discount,points_discount,points_used,offer_id FROM orders WHERE id=?', (oid,))
    sub = int(round(r['s']))
    disc = min(o['discount'], sub)
    pd = min(o['points_discount'], sub - disc)
    used = o['points_used']
    if pd != o['points_discount']:   # subtotal shrank: keep the redeemed points consistent with the discount actually applied
        pv = max(1, to_int(setting('loyalty_point_value') or 50, 'قيمة النقطة', 1))
        used = -(-pd // pv)
    run('UPDATE orders SET subtotal=?,discount=?,points_discount=?,points_used=?,total=? WHERE id=?', (sub, disc, pd, used, sub - disc - pd, oid))
    if o.get('offer_id'):
        run('UPDATE offer_usages SET discount_amount=? WHERE order_id=?', (disc, oid))


def order_view(o):
    o['items'] = qall('SELECT * FROM order_items WHERE order_id=? ORDER BY id', (o['id'],))
    o['payments'] = qall('SELECT * FROM payments WHERE order_id=? ORDER BY id', (o['id'],))
    o['paid'] = sum(p['amount'] for p in o['payments'])
    o['remaining'] = max(0, o['total'] - o['paid'])
    o['returned'] = qone('SELECT COALESCE(SUM(amount),0) s FROM returns WHERE order_id=?', (o['id'],))['s']
    if o.get('customer_id'):
        c = qone('SELECT name FROM customers WHERE id=?', (o['customer_id'],))
        o['customer_name'] = c['name'] if c else None
    s = qall("SELECT s.id,s.status,d.name device_name FROM game_sessions s JOIN devices d ON d.id=s.device_id "
             "WHERE s.order_id=? AND s.status!='ended'", (o['id'],))
    o['live_sessions'] = s
    o['can_cancel'] = bool(has('pos', 'approve') or qone('SELECT 1 FROM order_cancel_permissions WHERE tenant_id=? AND user_id=?', (T(), g.user['id'])))
    if o.get('device_id'):
        d = qone('SELECT name,kind FROM devices WHERE id=?', (o['device_id'],))
        o['device_name'], o['device_kind'] = (d['name'], d['kind']) if d else (None, None)
    u = qone('SELECT full_name FROM users WHERE id=?', (o.get('user_id'),)) if o.get('user_id') else None
    o['cashier'] = u['full_name'] if u else None
    return o


def _order(oid, states=None):
    o = own('orders', oid, 'الطلب')
    if (g.user['role'] == 'employee' and g.user.get('job') != 'cashier' and not o.get('device_id')):
        raise ApiError('حساب الموظف مخصص لطلبات الطاولات فقط', 403)
    if states and o['status'] not in states:
        raise ApiError('لا يمكن هذا الإجراء على طلب بحالة: ' + o['status'])
    return o


@bp.get('/orders')
@need('pos', 'view')
def orders_list():
    st = request.args.get('status', 'open')
    sts = {'open': ('open', 'cancel_requested'), 'pending': ('pending_review',)}.get(st)
    if st == 'today':
        from .core import day_range
        a, b = day_range(today_local())
        rows = qall('SELECT o.*,u.full_name cashier,(SELECT name FROM devices WHERE id=o.device_id) device_name FROM orders o LEFT JOIN users u ON u.id=o.user_id '
                    'WHERE o.tenant_id=? AND o.created_at>=? AND o.created_at<? ORDER BY o.id DESC LIMIT 300', (T(), a, b))
    else:
        if not sts:
            raise ApiError('حالة غير صالحة')
        rows = qall('SELECT o.*,u.full_name cashier,(SELECT name FROM devices WHERE id=o.device_id) device_name FROM orders o LEFT JOIN users u ON u.id=o.user_id '
                    f'WHERE o.tenant_id=? AND o.status IN ({",".join("?" * len(sts))}) ORDER BY o.id DESC', (T(), *sts))
    paid = {r['order_id']: r['s'] for r in qall('SELECT order_id,SUM(amount) s FROM payments WHERE tenant_id=? GROUP BY order_id', (T(),))}
    for r in rows:
        r['paid'] = paid.get(r['id'], 0)
        r['items_count'] = qone('SELECT COUNT(*) c FROM order_items WHERE order_id=?', (r['id'],))['c']
    if g.user['role'] == 'employee' and g.user.get('job') != 'cashier':
        rows = [r for r in rows if r.get('device_id') is not None]
    return jsonify({'orders': rows})


@bp.post('/orders')
@need('pos', 'create')
def orders_create():
    if g.user['role'] == 'employee' and g.user.get('job') != 'cashier':
        raise ApiError('الموظف يضيف الطلبات من داخل الطاولة فقط', 403)
    d = body()
    cust = own('customers', d['customer_id'], 'العميل') if d.get('customer_id') else None
    oid = new_order('cashier', cust['id'] if cust else None, note=clean(d.get('note'), 200))
    audit('order_create', 'order', oid)
    return jsonify({'id': oid})


def _need_cancel_right():
    """Cancellation is manager-approved or explicitly granted to this staff account by the lounge manager."""
    granted = qone('SELECT 1 FROM order_cancel_permissions WHERE tenant_id=? AND user_id=?', (T(), g.user['id']))
    if not has('pos', 'approve') and not granted:
        raise ApiError('ما عندك صلاحية إلغاء الطلب. اطلب من المدير تفعيلها لحسابك.', 403)


def _check_cancel_pin(value=None):
    d = request.get_json(silent=True) if request.is_json else {}
    pin = str(value if value is not None else (d or {}).get('pin') or request.args.get('pin') or '')
    row = qone('SELECT pin_hash FROM register_security WHERE tenant_id=?', (T(),))
    if not row or not row.get('pin_hash'):
        raise ApiError('المدير لازم يعيّن رمز إلغاء الطلبات من إعدادات الصندوق أولاً', 409)
    rate_limit('cancel-pin:%s:%s' % (T(), g.user['id']), 8, 300)
    if not check_pw(pin, row['pin_hash']):
        audit('order_cancel_pin_failed', 'register', None, reason='رمز إلغاء غير صحيح')
        commit()  # preserve the security event even though the request is rejected
        raise ApiError('رمز الإلغاء غير صحيح', 403)


def _cancel_reason():
    """The reason is mandatory; it comes in the JSON body or, for DELETE, in ?reason=."""
    d = request.get_json(silent=True) if request.is_json else None
    r = clean((d or {}).get('reason') if isinstance(d, dict) else None, 200) or clean(request.args.get('reason'), 200)
    if len(r) < 3:
        raise ApiError('اكتب سبب الإلغاء (إلزامي)')
    return r


@bp.get('/orders/<int:oid>')
@need('pos', 'view')
def orders_get(oid):
    return jsonify({'order': order_view(_order(oid))})


@bp.post('/orders/<int:oid>/items')
@need('pos', 'create')
def order_add_item(oid):
    o = _order(oid, ('open',))
    d = body()
    p = own('products', d.get('product_id'), 'المنتج', 'AND active=1')
    q = to_num(d.get('qty', 1), 'الكمية', 0.01)
    if q > 200:
        raise ApiError('الكمية كبيرة جداً')
    note = clean(d.get('note'), 100)
    same = qone("SELECT id,qty FROM order_items WHERE order_id=? AND product_id=? AND kind='product' AND sent_batch IS NULL AND COALESCE(note,'')=?",
                (oid, p['id'], note or ''))
    if same:        # tapping the same product again adds to its line instead of making a new one
        if same['qty'] + q > 200:
            raise ApiError('الكمية كبيرة جداً')
        run('UPDATE order_items SET qty=qty+? WHERE id=?', (q, same['id']))
    else:
        run('INSERT INTO order_items(order_id,product_id,kind,name,qty,price,cost,department,note) VALUES(?,?,?,?,?,?,?,?,?)',
            (oid, p['id'], 'product', p['name'], q, p['price'], product_cost(p), p['department'], note))
    recalc(oid)
    return jsonify({'ok': True})


@bp.patch('/orders/<int:oid>/items/<int:iid>')
@need('pos', 'create')
def order_item_qty(oid, iid):
    """Change a line's quantity (the +/- buttons). Lowering a line that was already sent to the kitchen needs approval, like deleting it."""
    _order(oid, ('open',))
    it = qone('SELECT * FROM order_items WHERE id=? AND order_id=?', (iid, oid))
    if not it:
        raise ApiError('البند غير موجود', 404)
    if it['kind'] == 'session':
        raise ApiError('لا يمكن تعديل بند الجلسة')
    q = to_num(body().get('qty'), 'الكمية', 0.01)
    if q > 200:
        raise ApiError('الكمية كبيرة جداً')
    reason = None
    if q < it['qty']:       # lowering a line is cancelling part of it: manager only, with a reason
        _need_cancel_right()
        reason = _cancel_reason()
        _check_cancel_pin()
    run('UPDATE order_items SET qty=? WHERE id=?', (q, iid))
    recalc(oid)
    audit('order_item_qty', 'order', oid, old={'name': it['name'], 'qty': it['qty']}, new={'qty': q}, reason=reason)
    return jsonify({'ok': True})


def _remove_order_item(oid, iid):
    _order(oid, ('open',))
    it = qone('SELECT * FROM order_items WHERE id=? AND order_id=?', (iid, oid))
    if not it:
        raise ApiError('البند غير موجود', 404)
    if it['kind'] == 'session':
        raise ApiError('لا يمكن حذف بند الجلسة؛ ألغِ الطلب أو عدّل الجلسة')
    _need_cancel_right()
    reason = _cancel_reason()
    _check_cancel_pin()
    run('DELETE FROM order_items WHERE id=?', (iid,))
    recalc(oid)
    audit('order_item_remove', 'order', oid, old={'name': it['name'], 'qty': it['qty'], 'price': it['price']}, reason=reason)
    return jsonify({'ok': True})


@bp.delete('/orders/<int:oid>/items/<int:iid>')
@need('pos', 'create')
def order_remove_item(oid, iid):
    return _remove_order_item(oid, iid)


@bp.post('/orders/<int:oid>/items/<int:iid>/remove')
@need('pos', 'create')
def order_remove_item_secure(oid, iid):
    # JSON body keeps the cancellation PIN out of URL/access logs.
    return _remove_order_item(oid, iid)


@bp.post('/orders/<int:oid>/discount')
@need('checkout', 'create')
def order_discount(oid):
    o = _order(oid, ('open',))
    d = body()
    amt = to_int(d.get('amount'), 'الخصم', 0)
    reason = clean(d.get('reason'), 150)
    recalc(oid)
    o = _order(oid)
    if amt and not reason:
        raise ApiError('سبب الخصم مطلوب')
    limit = to_num(setting('max_employee_discount_pct') or 10, 'حد الخصم', 0)
    if amt > o['subtotal']:
        raise ApiError('الخصم أكبر من المجموع')
    if o['subtotal'] and amt * 100 / o['subtotal'] > limit and not has('pos', 'approve'):
        raise ApiError(f'الخصم يتجاوز {limit:g}% ويحتاج صلاحية اعتماد', 403)
    run('UPDATE orders SET discount=?,discount_reason=?,approved_by=?,offer_id=NULL WHERE id=?',
        (amt, reason, g.user['id'] if amt else None, oid))
    run('DELETE FROM offer_usages WHERE order_id=?', (oid,))
    recalc(oid)
    audit('order_discount', 'order', oid, old={'discount': o['discount']}, new={'discount': amt}, reason=reason)
    return jsonify({'ok': True})


@bp.post('/orders/<int:oid>/offer')
@need('checkout', 'create')
def order_apply_offer(oid):
    o = _order(oid, ('open',))
    offer = own('offers', to_int(body().get('offer_id'), 'العرض', 1), 'العرض', "AND status='published'")
    recalc(oid)
    o = _order(oid)
    if offer['price'] > o['subtotal']:
        raise ApiError('سعر العرض أعلى من مجموع الطلب؛ أضف أصناف العرض أولاً أو اختر عرضاً مناسباً')
    discount = o['subtotal'] - offer['price']
    run('UPDATE orders SET discount=?,discount_reason=?,approved_by=?,offer_id=? WHERE id=?',
        (discount, 'العرض: ' + offer['name'], g.user['id'], offer['id'], oid))
    recalc(oid)
    run('INSERT INTO offer_usages(tenant_id,offer_id,order_id,user_id,discount_amount,created_at) VALUES(?,?,?,?,?,?) '
        'ON CONFLICT(order_id) DO UPDATE SET offer_id=excluded.offer_id,user_id=excluded.user_id,discount_amount=excluded.discount_amount,created_at=excluded.created_at',
        (T(), offer['id'], oid, g.user['id'], discount, now()))
    audit('offer_apply', 'order', oid, new={'offer_id': offer['id'], 'discount': discount}, reason=offer['name'])
    return jsonify({'ok': True, 'discount': discount, 'offer': offer['name']})


@bp.post('/orders/<int:oid>/customer')
@need('pos', 'create')
def order_customer(oid):
    _order(oid, ('open',))
    c = own('customers', body().get('customer_id'), 'العميل')
    run('UPDATE orders SET customer_id=? WHERE id=?', (c['id'], oid))
    return jsonify({'ok': True})


@bp.post('/orders/<int:oid>/send')
@need('pos', 'create')
def order_send(oid):
    """Create department tickets for items not yet sent (one shared order number) and push each to its department's printer."""
    o = _order(oid, ('open',))
    items = qall("SELECT * FROM order_items WHERE order_id=? AND sent_batch IS NULL AND kind='product'", (oid,))
    if not items:
        return jsonify({'jobs': 0, 'tickets': [], 'message': 'لا توجد بنود جديدة للإرسال'})
    batch = (qone('SELECT COALESCE(MAX(sent_batch),0)+1 b FROM order_items WHERE order_id=?', (oid,))['b'])
    by = {}
    for it in items:
        by.setdefault(it['department'], []).append(it)
    dev = qone('SELECT name FROM devices WHERE id=?', (o['device_id'],)) if o.get('device_id') else None
    table = (dev['name'] if dev else '') or ''
    if re.fullmatch(r'\d+', table):
        table = 'طاولة ' + table
    n, ids = 0, []
    for dept, its in by.items():
        payload = {'order': o['number'], 'department': dept, 'time': local_now().strftime('%H:%M'), 'table': table,
                   'by': (g.user.get('full_name') or '')[:40], 'business': setting('business_name') or '',
                   'items': [{'name': i['name'], 'qty': i['qty'], 'note': i['note']} for i in its]}
        pr = _printer_for(dept)
        cur = run('INSERT OR IGNORE INTO print_jobs(tenant_id,order_id,department,kind,printer_id,batch,payload,created_at) '
                  'VALUES(?,?,?,?,?,?,?,?)', (T(), oid, dept, 'ticket', pr, batch, json.dumps(payload, ensure_ascii=False), now()))
        n += cur.rowcount
        if cur.rowcount:
            ids.append(cur.lastrowid)
    run('UPDATE order_items SET sent_batch=?,sent_at=? WHERE order_id=? AND sent_batch IS NULL AND kind=?', (batch, now(), oid, 'product'))
    audit('order_send', 'order', oid, new={'batch': batch, 'departments': sorted(by)})
    commit()                                   # the order is saved before any network call, so a slow printer never holds the database
    tickets = [_deliver(j) for j in ids]
    return jsonify({'jobs': n, 'batch': batch, 'tickets': tickets})


def _allow_loopback():
    return current_app.testing or os.environ.get('IVAR_PRINT_ALLOW_LOOPBACK') == '1'      # a fake printer on this machine; never for real use


def _ticket_view(jid):
    j = qone('SELECT j.*,p.name printer_name,p.connection printer_connection,p.paper printer_paper FROM print_jobs j '
             'LEFT JOIN printers p ON p.id=j.printer_id WHERE j.id=?', (jid,))
    try:
        j['payload'] = json.loads(j['payload']) if j.get('payload') else None
    except ValueError:
        j['payload'] = None
    return j


def _deliver(jid):
    """Try to send one ticket to its printer. Only LAN / Wi-Fi printers can be reached from the server; for any other kind (or no
    printer for the department) the ticket stays queued so the device can print it. Returns the ticket as shown to the UI."""
    j = qone('SELECT * FROM print_jobs WHERE id=?', (jid,))
    pr = qone('SELECT * FROM printers WHERE id=? AND active=1', (j['printer_id'],)) if j['printer_id'] else None
    if j['kind'] != 'ticket' or j['status'] == 'printed':
        return _ticket_view(jid)
    if not pr:
        run('UPDATE print_jobs SET detail=? WHERE id=?', ('لا توجد طابعة مربوطة بهذا القسم', jid))
    elif pr['connection'] not in ('lan', 'wifi'):
        run('UPDATE print_jobs SET detail=? WHERE id=?', ('الطابعة تُطبع من نافذة الجهاز', jid))
    else:
        try:
            where = printing.print_ticket(pr, json.loads(j['payload'] or '{}'), _allow_loopback())
            run("UPDATE print_jobs SET status='printed',attempts=attempts+1,printed_at=?,detail=? WHERE id=?",
                (now(), f'أُرسلت إلى الطابعة {where} (الشبكة لا تُرجع تأكيد خروج الورق)', jid))
        except printing.PrintError as e:
            run("UPDATE print_jobs SET status='failed',attempts=attempts+1,detail=? WHERE id=?", (str(e)[:300], jid))
        except Exception:                                                     # noqa: BLE001 - never let a printer break the order
            current_app.logger.exception('print ticket %s failed unexpectedly', jid)
            run("UPDATE print_jobs SET status='failed',attempts=attempts+1,detail=? WHERE id=?", ('خطأ غير متوقع أثناء الطباعة، راجع سجل السيرفر', jid))
    commit()
    return _ticket_view(jid)


def _printer_for(dept):
    for p in qall('SELECT * FROM printers WHERE tenant_id=? AND active=1', (T(),)):
        if dept in (p['departments'] or '').split(','):
            return p['id']
    return None


@bp.post('/orders/<int:oid>/pay')
@need('checkout', 'create')
def order_pay(oid):
    o = _order(oid, ('open',))
    d = body()
    live = qone("SELECT 1 FROM game_sessions WHERE order_id=? AND status!='ended'", (oid,))
    if live:
        raise ApiError('أنهِ جلسة اللعب المرتبطة بالطلب قبل الدفع')
    recalc(oid)
    o = _order(oid)
    if not qone('SELECT 1 FROM order_items WHERE order_id=?', (oid,)) or (o['total'] <= 0 and not o['points_discount']):
        raise ApiError('الطلب فارغ')
    if o['total'] <= 0:   # fully covered by redeemed loyalty points: nothing to collect
        cur = run("UPDATE orders SET status='completed',completed_at=?,paid=0 WHERE id=? AND status='open'", (now(), oid))
        if cur.rowcount == 1:
            _complete_side_effects(o)
        audit('order_pay', 'order', oid, new={'payments': [], 'completed': True, 'points_used': o['points_used']})
        return jsonify({'completed': True, 'remaining': 0})
    reg = qone("SELECT id FROM cash_registers WHERE tenant_id=? AND user_id=? AND status='open'", (T(), g.user['id']))
    if not reg:
        raise ApiError('افتح الصندوق أولاً قبل استلام الدفع')
    pays = d.get('payments')
    if not isinstance(pays, list) or not pays:
        raise ApiError('أدخل طريقة الدفع والمبلغ')
    paid_before = qone('SELECT COALESCE(SUM(amount),0) s FROM payments WHERE order_id=?', (oid,))['s']
    total_in = 0
    rows = []
    for p in pays:
        if p.get('method') not in METHODS:
            raise ApiError('طريقة دفع غير صالحة')
        amt = to_int(p.get('amount'), 'المبلغ', 1)
        rows.append((p['method'], amt))
        total_in += amt
    remaining = o['total'] - paid_before
    if total_in > remaining:
        raise ApiError(f'المبلغ يتجاوز المتبقي ({remaining})')
    for m, a in rows:
        run('INSERT INTO payments(tenant_id,order_id,method,amount,register_id,created_at) VALUES(?,?,?,?,?,?)',
            (T(), oid, m, a, reg['id'], now()))
    done = False
    if paid_before + total_in >= o['total']:
        cur = run("UPDATE orders SET status='completed',completed_at=?,paid=? WHERE id=? AND status='open'",
                  (now(), o['total'], oid))
        if cur.rowcount == 1:
            done = True
            _complete_side_effects(o)
    else:
        run('UPDATE orders SET paid=? WHERE id=?', (paid_before + total_in, oid))
    audit('order_pay', 'order', oid, new={'payments': rows, 'completed': done})
    return jsonify({'completed': done, 'remaining': max(0, remaining - total_in)})


def default_warehouse():
    w = setting('default_warehouse_id')
    if w:
        r = qone('SELECT id FROM warehouses WHERE id=? AND tenant_id=?', (w, T()))
        if r:
            return r['id']
    r = qone('SELECT id FROM warehouses WHERE tenant_id=? AND active=1 ORDER BY id LIMIT 1', (T(),))
    return r['id'] if r else None


def _complete_side_effects(o):
    """Runs exactly once per order (guarded by the status transition): stock deduction, loyalty, invoice job."""
    wh = default_warehouse()
    for it in qall("SELECT * FROM order_items WHERE order_id=? AND kind='product' AND product_id IS NOT NULL", (o['id'],)):
        p = qone('SELECT item_id FROM products WHERE id=?', (it['product_id'],))
        uses = [(r['item_id'], r['qty']) for r in qall('SELECT item_id,qty FROM recipes WHERE product_id=?', (it['product_id'],))]
        if not uses and p and p['item_id']:
            uses = [(p['item_id'], 1)]
        for item_id, per in uses:
            if wh:
                deduct(wh, item_id, per * it['qty'], 'sale', 'order', o['id'])
    if o['customer_id']:
        per = max(1, to_int(setting('loyalty_iqd_per_point') or 1000, 'نقاط', 1))
        cur_o = qone('SELECT total,points_used FROM orders WHERE id=?', (o['id'],))
        c = qone('SELECT points FROM customers WHERE id=?', (o['customer_id'],))
        used = min(cur_o['points_used'], c['points'])
        earned = cur_o['total'] // per
        pts = c['points'] - used + earned
        run('UPDATE customers SET points=?,vip_tier=?,visits=visits+1,last_visit=? WHERE id=?',
            (pts, vip_tier(pts), now(), o['customer_id']))
        if used:
            run('INSERT INTO loyalty_ledger(tenant_id,customer_id,delta,reason,order_id,created_at) VALUES(?,?,?,?,?,?)',
                (T(), o['customer_id'], -used, 'استبدال نقاط', o['id'], now()))
        if earned:
            run('INSERT INTO loyalty_ledger(tenant_id,customer_id,delta,reason,order_id,created_at) VALUES(?,?,?,?,?,?)',
                (T(), o['customer_id'], earned, 'نقاط من فاتورة', o['id'], now()))
    run('INSERT OR IGNORE INTO print_jobs(tenant_id,order_id,department,kind,printer_id,batch,payload,created_at) VALUES(?,?,?,?,?,?,?,?)',
        (T(), o['id'], 'cashier', 'invoice', _printer_for('cashier'), 0, None, now()))


def deduct(wh, item_id, qty, reason, ref_type, ref_id, note=None):
    run('INSERT OR IGNORE INTO stock(tenant_id,warehouse_id,item_id,qty) VALUES(?,?,?,0)', (T(), wh, item_id))
    run('UPDATE stock SET qty=qty-? WHERE warehouse_id=? AND item_id=?', (qty, wh, item_id))
    cost = qone('SELECT avg_cost FROM inventory_items WHERE id=?', (item_id,))['avg_cost']
    run('INSERT INTO stock_moves(tenant_id,warehouse_id,item_id,qty_delta,reason,ref_type,ref_id,unit_cost,note,user_id,created_at) '
        'VALUES(?,?,?,?,?,?,?,?,?,?,?)', (T(), wh, item_id, -qty, reason, ref_type, ref_id, cost, note, g.user['id'], now()))


@bp.post('/orders/<int:oid>/cancel')
@need('pos', 'create')
def order_cancel(oid):
    _need_cancel_right()
    o = _order(oid, ('open', 'cancel_requested', 'pending_review'))
    reason = _cancel_reason()
    _check_cancel_pin()
    if qone('SELECT 1 FROM payments WHERE order_id=?', (oid,)):
        raise ApiError('الطلب فيه دفعات؛ استخدم المرتجعات')
    if qone("SELECT 1 FROM game_sessions WHERE order_id=? AND status!='ended'", (oid,)):
        raise ApiError('أنهِ الجلسة المرتبطة أولاً')
    run("UPDATE orders SET status='cancelled',cancel_reason=?,approved_by=? WHERE id=?", (reason, g.user['id'], oid))
    audit('order_cancel', 'order', oid, reason=reason)
    return jsonify({'status': 'cancelled'})


@bp.post('/orders/<int:oid>/cancel-decision')
@need('pos', 'create')
def order_cancel_decision(oid):
    _need_cancel_right()
    o = _order(oid, ('cancel_requested',))
    if body().get('approve'):
        _need_cancel_right()
        _check_cancel_pin()
        run("UPDATE orders SET status='cancelled',approved_by=? WHERE id=?", (g.user['id'], oid))
        audit('order_cancel_approved', 'order', oid, reason=o['cancel_reason'])
    else:
        run("UPDATE orders SET status='open',cancel_reason=NULL WHERE id=?", (oid,))
        audit('order_cancel_rejected', 'order', oid)
    return jsonify({'ok': True})


@bp.post('/orders/<int:oid>/accept')
@need('pos', 'create')
def order_accept(oid):
    _order(oid, ('pending_review',))
    d = body()
    if d.get('accept', True):
        run("UPDATE orders SET status='open',user_id=? WHERE id=?", (g.user['id'], oid))
        audit('qr_order_accept', 'order', oid)
    else:
        _need_cancel_right()
        reason = clean(d.get('reason'), 200)
        if len(reason) < 3:
            raise ApiError('سبب رفض طلب QR مطلوب')
        _check_cancel_pin()
        run("UPDATE orders SET status='cancelled',cancel_reason=?,approved_by=? WHERE id=?",
            (reason, g.user['id'], oid))
        audit('qr_order_reject', 'order', oid, reason=reason)
    return jsonify({'ok': True})


@bp.post('/orders/<int:oid>/return')
@need('pos', 'approve')
def order_return(oid):
    o = _order(oid, ('completed',))
    d = body()
    amt = to_int(d.get('amount'), 'مبلغ الإرجاع', 1)
    reason = clean(d.get('reason'), 200)
    if not reason:
        raise ApiError('سبب الإرجاع مطلوب')
    done = qone('SELECT COALESCE(SUM(amount),0) s FROM returns WHERE order_id=?', (oid,))['s']
    if amt + done > o['total']:
        raise ApiError('مبلغ الإرجاع يتجاوز قيمة الفاتورة')
    reg = qone("SELECT id FROM cash_registers WHERE tenant_id=? AND user_id=? AND status='open'", (T(), g.user['id']))
    if not reg:
        raise ApiError('افتح الصندوق أولاً لتسجيل الإرجاع')
    method = d.get('method', 'cash')
    if method not in METHODS:
        raise ApiError('طريقة غير صالحة')
    rid = run('INSERT INTO returns(tenant_id,order_id,amount,method,reason,approved_by,register_id,created_at) VALUES(?,?,?,?,?,?,?,?)',
              (T(), oid, amt, method, reason, g.user['id'], reg['id'], now())).lastrowid
    if amt + done >= o['total']:
        run("UPDATE orders SET status='refunded' WHERE id=?", (oid,))
    audit('order_return', 'order', oid, new={'amount': amt, 'method': method}, reason=reason)
    return jsonify({'id': rid})


# ---------------------------------------------------------------- cash register
@bp.get('/register')
@need('checkout', 'view')
def register_state():
    require_feature('checkout')
    reg = qone("SELECT * FROM cash_registers WHERE tenant_id=? AND user_id=? AND status='open'", (T(), g.user['id']))
    if reg:
        reg.update(register_totals(reg))
    return jsonify({'register': reg})


def register_totals(reg):
    """Cash that should be in the drawer: opening + cash sales - cash returns - money taken out to buy things (till purchases)."""
    cash = qone("SELECT COALESCE(SUM(amount),0) s FROM payments WHERE register_id=? AND method='cash'", (reg['id'],))['s']
    allp = qone('SELECT COALESCE(SUM(amount),0) s FROM payments WHERE register_id=?', (reg['id'],))['s']
    ret_cash = qone("SELECT COALESCE(SUM(amount),0) s FROM returns WHERE register_id=? AND method='cash'", (reg['id'],))['s']
    till = qone('SELECT COALESCE(SUM(amount),0) s FROM till_purchases WHERE register_id=? AND voided=0', (reg['id'],))['s']
    return {'cash_sales': cash, 'all_sales': allp, 'cash_returns': ret_cash, 'till_out': till,
            'expected': reg['opening_amount'] + cash - ret_cash - till}


@bp.post('/register/open')
@need('checkout', 'create')
def register_open():
    if qone("SELECT 1 FROM cash_registers WHERE tenant_id=? AND user_id=? AND status='open'", (T(), g.user['id'])):
        raise ApiError('لديك صندوق مفتوح مسبقاً')
    amt = to_int(body().get('opening_amount', 0), 'رصيد الافتتاح', 0)
    rid = run('INSERT INTO cash_registers(tenant_id,user_id,opened_at,opening_amount) VALUES(?,?,?,?)',
              (T(), g.user['id'], now(), amt)).lastrowid
    audit('register_open', 'register', rid, new={'opening': amt})
    return jsonify({'id': rid})


def _cancel_manager():
    if g.user['role'] not in ('owner', 'manager', 'developer_super_admin'):
        raise ApiError('إعدادات الإلغاء للمدير فقط', 403)


@bp.get('/register/cancel-security')
@need('checkout', 'view')
def register_cancel_security():
    _cancel_manager()
    pin = qone('SELECT 1 FROM register_security WHERE tenant_id=? AND pin_hash IS NOT NULL', (T(),))
    users = qall("SELECT id,full_name,job FROM users WHERE tenant_id=? AND role='employee' AND status='active' ORDER BY full_name", (T(),))
    granted = {r['user_id'] for r in qall('SELECT user_id FROM order_cancel_permissions WHERE tenant_id=?', (T(),))}
    return jsonify({'pin_configured': bool(pin), 'users': [{'id': u['id'], 'name': u['full_name'], 'job': u['job'], 'can_cancel': u['id'] in granted} for u in users]})


@bp.put('/register/cancel-pin')
@need('checkout', 'create')
def register_cancel_pin():
    _cancel_manager()
    pin = str(body().get('pin') or '')
    if not pin.isdigit() or not 4 <= len(pin) <= 12:
        raise ApiError('رمز الإلغاء يجب أن يكون من 4 إلى 12 رقماً')
    run('INSERT INTO register_security(tenant_id,pin_hash,updated_by,updated_at) VALUES(?,?,?,?) '
        'ON CONFLICT(tenant_id) DO UPDATE SET pin_hash=excluded.pin_hash,updated_by=excluded.updated_by,updated_at=excluded.updated_at',
        (T(), hash_pw(pin), g.user['id'], now()))
    audit('cancel_pin_changed', 'register', None)
    return jsonify({'ok': True, 'pin_configured': True})


@bp.put('/register/cancel-permissions/<int:uid>')
@need('checkout', 'create')
def register_cancel_permission(uid):
    _cancel_manager()
    user = qone("SELECT id,full_name,role,status FROM users WHERE id=? AND tenant_id=?", (uid, T()))
    if not user or user['role'] != 'employee' or user['status'] != 'active':
        raise ApiError('الحساب غير موجود أو ليس حساب موظف/كاشير نشطاً')
    enabled = bool(body().get('enabled'))
    if enabled:
        run('INSERT OR IGNORE INTO order_cancel_permissions(tenant_id,user_id,granted_by,created_at) VALUES(?,?,?,?)', (T(), uid, g.user['id'], now()))
    else:
        run('DELETE FROM order_cancel_permissions WHERE tenant_id=? AND user_id=?', (T(), uid))
    audit('cancel_permission_set', 'user', uid, new={'enabled': enabled})
    return jsonify({'ok': True, 'enabled': enabled})


@bp.get('/register/open-orders')
@need('checkout', 'view')
def register_open_orders():
    rows = qall("SELECT o.id,o.number,o.status,o.total,o.created_at,o.source,u.full_name cashier,d.name device_name FROM orders o "
                "LEFT JOIN users u ON u.id=o.user_id LEFT JOIN devices d ON d.id=o.device_id "
                "WHERE o.tenant_id=? AND o.status IN ('open','cancel_requested','pending_review') ORDER BY o.created_at", (T(),))
    return jsonify({'orders': rows})


@bp.post('/register/close')
@need('checkout', 'create')
def register_close():
    reg = qone("SELECT * FROM cash_registers WHERE tenant_id=? AND user_id=? AND status='open'", (T(), g.user['id']))
    if not reg:
        raise ApiError('لا يوجد صندوق مفتوح')
    blockers = qall("SELECT id,number,status,total FROM orders WHERE tenant_id=? AND status IN ('open','cancel_requested','pending_review') ORDER BY created_at", (T(),))
    if blockers:
        raise ApiError('لا يمكن إغلاق الصندوق قبل حسم جميع الطلبات المفتوحة. ألغِ كل طلب على حدة بسبب ورمز الإلغاء أو أكمل دفعه.', 409, open_orders=blockers, open_count=len(blockers))
    d = body()
    counted = to_int(d.get('counted_amount'), 'المبلغ المعدود', 0)
    note = clean(d.get('note'), 200) or None
    t = register_totals(reg)
    diff = counted - t['expected']
    run("UPDATE cash_registers SET status='closed',closed_at=?,counted_amount=?,expected_amount=?,diff=?,note=? WHERE id=?",
        (now(), counted, t['expected'], diff, note, reg['id']))
    audit('register_close', 'register', reg['id'], new={'expected': t['expected'], 'counted': counted, 'diff': diff, 'till_out': t['till_out']})
    closed_reg = qone('SELECT * FROM cash_registers WHERE id=? AND tenant_id=?', (reg['id'], T()))
    from .till import _report
    report = _report([closed_reg], {'type': 'shift', 'id': reg['id']})
    run('INSERT INTO shift_reports(tenant_id,register_id,report_json,created_at) VALUES(?,?,?,?) ON CONFLICT(register_id) DO UPDATE SET report_json=excluded.report_json,created_at=excluded.created_at',
        (T(), reg['id'], json.dumps(report, ensure_ascii=False), now()))
    return jsonify({'expected': t['expected'], 'counted': counted, 'diff': diff, 'till_out': t['till_out'], 'report': report, 'report_saved': True})


# ================================================================ printers
PRINTER_CONNS = ('browser', 'usb', 'lan', 'wifi', 'bluetooth')
PAPERS = ('58', '80', 'A4')


def _printer_fields(d, partial=False):
    f = {}
    if not partial or 'name' in d:
        f['name'] = clean(d.get('name'), 60)
        if not f['name']:
            raise ApiError('اسم الطابعة مطلوب')
    if 'connection' in d:
        if d['connection'] not in PRINTER_CONNS:
            raise ApiError('نوع الاتصال غير صالح')
        f['connection'] = d['connection']
    if 'paper' in d:
        if str(d['paper']) not in PAPERS:
            raise ApiError('عرض الورق: 58 أو 80 أو A4')
        f['paper'] = str(d['paper'])
    for k in ('manufacturer', 'model', 'serial', 'ip'):
        if k in d:
            f[k] = clean(d.get(k), 60) or None
    if 'port' in d:
        f['port'] = None if d['port'] in (None, '') else to_int(d['port'], 'المنفذ', 1)
        if f['port'] is not None and f['port'] > 65535:
            raise ApiError('المنفذ من 1 إلى 65535')
    if 'departments' in d:
        f['departments'] = ','.join(x for x in (d.get('departments') or []) if x in ('cashier', 'mini_bar', 'hookah'))
    return f


@bp.get('/printers')
@need('printers', 'view')
def printers_list():
    return jsonify({'printers': qall('SELECT * FROM printers WHERE tenant_id=? AND active=1 ORDER BY is_default DESC,id', (T(),))})


@bp.post('/printers')
@need('printers', 'configure')
def printers_create():
    d = body()
    f = _printer_fields(d)
    f.setdefault('connection', 'browser')
    f.setdefault('paper', setting('print_paper') if setting('print_paper') in PAPERS else '80')
    first = not qone('SELECT 1 FROM printers WHERE tenant_id=? AND active=1', (T(),))
    f['is_default'] = 1 if (first or d.get('is_default')) else 0
    if f['is_default']:
        run('UPDATE printers SET is_default=0 WHERE tenant_id=?', (T(),))
    pid = run('INSERT INTO printers(tenant_id,' + ','.join(f) + ') VALUES(?,' + ','.join('?' * len(f)) + ')', (T(), *f.values())).lastrowid
    audit('printer_create', 'printer', pid, new=f)
    return jsonify({'id': pid, 'is_default': bool(f['is_default'])})


@bp.patch('/printers/<int:pid>')
@need('printers', 'configure')
def printers_update(pid):
    p = own('printers', pid, 'الطابعة', 'AND active=1')
    d = body()
    f = _printer_fields(d, partial=True)
    if d.get('is_default'):
        run('UPDATE printers SET is_default=0 WHERE tenant_id=?', (T(),))
        f['is_default'] = 1
    if not f:
        raise ApiError('لا تغييرات')
    run('UPDATE printers SET ' + ','.join(f'{k}=?' for k in f) + ' WHERE id=?', (*f.values(), pid))
    audit('printer_update', 'printer', pid, old={k: p[k] for k in f}, new=f)
    return jsonify({'ok': True})


@bp.delete('/printers/<int:pid>')
@need('printers', 'configure')
def printers_delete(pid):
    p = own('printers', pid, 'الطابعة', 'AND active=1')
    run('UPDATE printers SET active=0,is_default=0 WHERE id=?', (pid,))
    if p['is_default']:
        nxt = qone('SELECT id FROM printers WHERE tenant_id=? AND active=1 ORDER BY id LIMIT 1', (T(),))
        if nxt:
            run('UPDATE printers SET is_default=1 WHERE id=?', (nxt['id'],))
    audit('printer_archive', 'printer', pid)
    return jsonify({'ok': True})


@bp.get('/print-jobs')
@need('printers', 'view')
def jobs_list():
    st = request.args.get('status')
    sql, args = ('SELECT j.*,o.number,p.name printer_name,p.connection printer_connection,p.paper printer_paper FROM print_jobs j '
                 'JOIN orders o ON o.id=j.order_id LEFT JOIN printers p ON p.id=j.printer_id WHERE j.tenant_id=?'), [T()]
    if st in ('queued', 'printed', 'failed'):
        sql += ' AND j.status=?'
        args.append(st)
    return jsonify({'jobs': qall(sql + ' ORDER BY j.id DESC LIMIT 200', args)})


@bp.post('/print-jobs/<int:jid>/mark')
@need('printers', 'view')
def job_mark(jid):
    j = own('print_jobs', jid, 'مهمة الطباعة')
    st = body().get('status')
    if st not in ('printed', 'failed'):
        raise ApiError('حالة غير صالحة')
    run('UPDATE print_jobs SET status=?,attempts=attempts+1,printed_at=? WHERE id=?', (st, now() if st == 'printed' else None, jid))
    return jsonify({'ok': True})


@bp.post('/print-jobs/<int:jid>/reprint')
@need('printers', 'approve')
def job_reprint(jid):
    own('print_jobs', jid, 'مهمة الطباعة')
    run("UPDATE print_jobs SET status='queued',reprints=reprints+1 WHERE id=?", (jid,))
    audit('print_reprint', 'print_job', jid)
    commit()
    return jsonify({'ok': True, 'ticket': _deliver(jid)})


@bp.post('/print-jobs/<int:jid>/retry')
@need('printers', 'view')
def job_retry(jid):
    """Send a waiting / failed ticket to its printer again (a reprint of one already printed needs approval, see /reprint)."""
    j = own('print_jobs', jid, 'مهمة الطباعة')
    if j['status'] == 'printed':
        raise ApiError('هذي التذكرة انطبعت. إعادة الطباعة تحتاج صلاحية الاعتماد')
    return jsonify({'ok': True, 'ticket': _deliver(jid)})


@bp.post('/printers/<int:pid>/test')
@need('printers', 'configure')
def printers_test(pid):
    """Send a test slip to a LAN / Wi-Fi printer so the owner knows the wiring works before relying on orders."""
    p = own('printers', pid, 'الطابعة', 'AND active=1')
    if p['connection'] not in ('lan', 'wifi'):
        raise ApiError('هذي الطابعة تُطبع من نافذة الجهاز؛ استخدم زر «صفحة تجربة»')
    t = {'title': 'تجربة الطابعة', 'time': local_now().strftime('%H:%M'), 'business': setting('business_name') or '', 'by': g.user.get('full_name') or '',
         'items': [{'name': 'ماء', 'qty': 2}, {'name': 'شاي', 'qty': 1}], 'footer': [f'الطابعة: {p["name"]}', 'إذا وصلك هذا فالربط سليم']}
    try:
        where = printing.print_ticket(p, t, _allow_loopback())
    except printing.PrintError as e:
        run('UPDATE printers SET status=? WHERE id=?', ('error', pid))
        audit('printer_test', 'printer', pid, new={'ok': False, 'error': str(e)[:200]})
        commit()
        return jsonify({'ok': False, 'detail': str(e)})
    run('UPDATE printers SET status=? WHERE id=?', ('ok', pid))
    audit('printer_test', 'printer', pid, new={'ok': True})
    return jsonify({'ok': True, 'detail': f'أُرسلت صفحة التجربة إلى {where}. إذا خرجت الورقة فالربط سليم.'})


# ================================================================ QR ordering (public)
def _public_qr_table(token):
    if not token:
        return None
    return qone("SELECT d.id device_id,d.name table_name,t.id tenant_id,t.name lounge_name "
                "FROM devices d JOIN tenants t ON t.id=d.tenant_id "
                "WHERE d.qr_token=? AND d.active=1 AND t.status='active'", (token,))


@bp.get('/public/menu')
def public_menu():
    token = clean(request.args.get('token'), 100)
    table = _public_qr_table(token)
    if token and not table:
        raise ApiError('رمز الطاولة غير صالح أو تم تعطيله', 404)
    if table:
        t = {'id': table['tenant_id'], 'name': table['lounge_name']}
    else:  # Backward compatibility for previously shared non-token menu links.
        t = qone("SELECT id,name FROM tenants WHERE slug=? AND status='active'", (request.args.get('lounge', 'main'),))
    if not t:
        raise ApiError('الصالة غير موجودة', 404)
    require_tenant_feature(t['id'], 'products')
    rows = qall('SELECT p.id,p.name,p.price,c.name category FROM products p LEFT JOIN categories c ON c.id=p.category_id '
                'WHERE p.tenant_id=? AND p.active=1 ORDER BY c.name,p.name', (t['id'],))
    return jsonify({'lounge': t['name'], 'table': table['table_name'] if table else None, 'products': rows})


@bp.post('/public/order')
def public_order():
    rate_limit('qr:' + client_ip(), 10, 600)
    d = body()
    token = clean(d.get('token'), 100)
    table = _public_qr_table(token)
    if token and not table:
        raise ApiError('رمز الطاولة غير صالح أو تم تعطيله', 404)
    if table:
        t = {'id': table['tenant_id']}
        did = table['device_id']
        label = table['table_name']
    else:  # Keep old public links working, but all newly printed QR codes use permanent table tokens.
        t = qone("SELECT id FROM tenants WHERE slug=? AND status='active'", (d.get('lounge', 'main'),))
        did = None
        label = clean(d.get('table'), 40)
    if not t:
        raise ApiError('الصالة غير موجودة', 404)
    require_tenant_feature(t['id'], 'products')
    require_tenant_feature(t['id'], 'pos')
    items = d.get('items')
    if not isinstance(items, list) or not items or len(items) > 30:
        raise ApiError('اختر منتجات (حتى 30 بنداً)')
    cname = clean(d.get('name'), 60)
    selected = []
    for it in items:
        p = qone('SELECT * FROM products WHERE id=? AND tenant_id=? AND active=1', (it.get('product_id'), t['id']))
        if not p:
            raise ApiError('منتج غير صالح أو غير متاح حالياً')
        q = to_num(it.get('qty', 1), 'الكمية', 1)
        if q > 20:
            raise ApiError('الكمية كبيرة')
        selected.append((p, int(q)))
    num = f'Q{local_now().strftime("%y%m%d")}-{qone("SELECT COUNT(*)+1 n FROM orders WHERE tenant_id=?", (t["id"],))["n"]:04d}'
    oid = run("INSERT INTO orders(tenant_id,number,status,source,note,created_at,device_id) "
              "VALUES(?,?,'pending_review','qr',?,?,?)",
              (t['id'], num, f'QR | {label} | {cname}', now(), did)).lastrowid
    for p, q in selected:
        run('INSERT INTO order_items(order_id,product_id,kind,name,qty,price,cost,department) VALUES(?,?,?,?,?,?,?,?)',
            (oid, p['id'], 'product', p['name'], q, p['price'], p['cost'], p['department']))
    sub = qone('SELECT COALESCE(SUM(qty*price),0) s FROM order_items WHERE order_id=?', (oid,))['s']
    run('UPDATE orders SET subtotal=?,total=? WHERE id=?', (int(sub), int(sub), oid))
    audit('qr_order', 'order', oid, tenant_id=t['id'], user_id=None)
    return jsonify({'number': num, 'message': 'تم استلام طلبك وسيراجعه الموظف'})
