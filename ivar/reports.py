"""Reports, finance, expenses, assets, offers, settings, audit, alerts, exports."""
import csv
import io
import json
from collections import Counter
from datetime import datetime, timedelta

from flask import Blueprint, Response, g, jsonify, request

from .core import (ApiError, SETTING_DEFAULTS, T, TZ, audit, body, day_range, has, iso, local_now, need, now, now_dt, own, parse,
                   qall, qone, require_feature, run, setting, to_int, to_num, today_local)
from .ops import DEPTS, clean
from .inventory import supplier_balance

bp = Blueprint('rep', __name__, url_prefix='/api')


def _range():
    d1 = request.args.get('from') or today_local()
    d2 = request.args.get('to') or d1
    a, b = day_range(d1, d2)
    return d1, d2, a, b


# ================================================================ finance core
def summary(d1, d2):
    a, b = day_range(d1, d2)
    t = T()
    o = qone("SELECT COUNT(*) n,COALESCE(SUM(total),0) gross,COALESCE(SUM(discount),0) disc FROM orders WHERE tenant_id=? "
             "AND status IN ('completed','refunded') AND completed_at>=? AND completed_at<?", (t, a, b))
    rets = qone('SELECT COALESCE(SUM(amount),0) s,COUNT(*) n FROM returns WHERE tenant_id=? AND created_at>=? AND created_at<?', (t, a, b))
    cogs = qone("SELECT COALESCE(SUM(oi.qty*oi.cost),0) c FROM order_items oi JOIN orders o ON o.id=oi.order_id WHERE o.tenant_id=? "
                "AND o.status IN ('completed','refunded') AND o.completed_at>=? AND o.completed_at<?", (t, a, b))['c']
    dept = {r['department']: int(r['s']) for r in qall(
        "SELECT oi.department,SUM(oi.qty*oi.price) s FROM order_items oi JOIN orders o ON o.id=oi.order_id WHERE o.tenant_id=? "
        "AND o.status IN ('completed','refunded') AND o.completed_at>=? AND o.completed_at<? GROUP BY oi.department", (t, a, b))}
    exp = qone("SELECT COALESCE(SUM(amount),0) s FROM expenses WHERE tenant_id=? AND kind='operating' AND spent_on>=? AND spent_on<=?", (t, d1, d2))['s']
    assets = qone("SELECT COALESCE(SUM(amount),0) s FROM expenses WHERE tenant_id=? AND kind='asset' AND spent_on>=? AND spent_on<=?", (t, d1, d2))['s']
    # money taken from the till: consumables / other are real costs; goods bought for resale are costed when sold (via the product cost), so they are shown but not counted twice
    till = {r['kind']: int(r['s']) for r in qall("SELECT p.kind,SUM(p.amount) s FROM till_purchases p JOIN cash_registers r ON r.id=p.register_id WHERE p.tenant_id=? AND p.voided=0 "
                                                  "AND r.opened_at>=? AND r.opened_at<? GROUP BY p.kind", (t, a, b))}
    till_exp = till.get('supplies', 0) + till.get('other', 0)
    pay = qone("SELECT COALESCE(SUM(net),0) s FROM payroll WHERE tenant_id=? AND status='paid' AND paid_at>=? AND paid_at<?", (t, a, b))['s']
    waste = qone("SELECT COALESCE(SUM(-qty_delta*unit_cost),0) s FROM stock_moves WHERE tenant_id=? AND reason IN ('waste','spoilage') "
                 "AND created_at>=? AND created_at<?", (t, a, b))['s']
    # Reports may combine several modules, but they must never become a back door
    # to financial data from a feature that this tenant has hidden.
    if not has('pos', 'view'):
        o = {'n': 0, 'gross': 0, 'disc': 0}
        rets = {'s': 0, 'n': 0}
        cogs, dept = 0, {}
    if not has('expenses', 'view'):
        exp = 0
    if not has('assets', 'view'):
        assets = 0
    if not has('shifts', 'view'):
        till, till_exp = {}, 0
    if not has('payroll', 'view'):
        pay = 0
    if not has('inventory', 'view'):
        waste = 0
    revenue = int(o['gross'] - rets['s'])
    gross_profit = int(revenue - cogs)
    return {'from': d1, 'to': d2, 'orders': o['n'], 'gross_sales': int(o['gross']), 'returns': int(rets['s']),
            'returns_count': rets['n'], 'discounts': int(o['disc']), 'revenue': revenue, 'cogs': int(cogs),
            'gross_profit': gross_profit, 'operating_expenses': int(exp), 'payroll_paid': int(pay), 'waste_cost': int(waste),
            'till_expenses': till_exp, 'till_goods': till.get('goods', 0),
            'operating_profit': int(gross_profit - exp - till_exp - pay - waste), 'asset_purchases_excluded': int(assets),
            'department_revenue': dept, 'avg_invoice': int(o['gross'] / o['n']) if o['n'] else 0}


def top_products(a, b, limit=10, department=None, employee_id=None, category_id=None):
    sql = ("SELECT oi.name,SUM(CASE WHEN o.status='completed' THEN oi.qty ELSE 0 END) units,"
           "SUM(CASE WHEN o.status='completed' THEN oi.qty*oi.price ELSE 0 END) revenue,"
           "SUM(CASE WHEN o.status='completed' THEN oi.qty*oi.cost ELSE 0 END) cost,"
           "SUM(CASE WHEN o.status='refunded' THEN oi.qty ELSE 0 END) returned_units "
           "FROM order_items oi JOIN orders o ON o.id=oi.order_id LEFT JOIN products p ON p.id=oi.product_id "
           "WHERE o.tenant_id=? AND o.status IN ('completed','refunded') AND o.completed_at>=? AND o.completed_at<? AND oi.kind='product'")
    args = [T(), a, b]
    if department:
        sql += ' AND oi.department=?'
        args.append(department)
    if employee_id:
        sql += ' AND o.user_id=?'
        args.append(employee_id)
    if category_id:
        sql += ' AND p.category_id=?'
        args.append(category_id)
    rows = qall(sql + ' GROUP BY oi.name ORDER BY revenue DESC LIMIT ?', (*args, limit))
    for r in rows:
        r['units'] = round(r['units'], 2)
        r['revenue'], r['cost'] = int(r['revenue']), int(r['cost'])
        r['profit'] = r['revenue'] - r['cost']
        r['margin_pct'] = round(r['profit'] * 100 / r['revenue'], 1) if r['revenue'] else 0
    return rows


@bp.get('/dashboard')
@need('dashboard', 'view')
def dashboard():
    t = T()
    out = {}
    if has('sessions', 'view'):
        out['active_sessions'] = qone("SELECT COUNT(*) c FROM game_sessions WHERE tenant_id=? AND status IN ('active','paused')", (t,))['c']
    if has('devices', 'view'):
        out['devices'] = qone('SELECT COUNT(*) c FROM devices WHERE tenant_id=? AND active=1', (t,))['c']
        out['broken_devices'] = qone("SELECT COUNT(*) c FROM devices WHERE tenant_id=? AND active=1 AND status IN ('broken','maintenance')", (t,))['c']
    if has('pos', 'view'):
        out['open_orders'] = qone("SELECT COUNT(*) c FROM orders WHERE tenant_id=? AND status IN ('open','cancel_requested')", (t,))['c']
        out['pending_qr'] = qone("SELECT COUNT(*) c FROM orders WHERE tenant_id=? AND status='pending_review'", (t,))['c']
    if has('reports', 'view'):
        today = today_local()
        s = summary(today, today)
        out['today'] = s
        out['week'] = [summary(d, d) for d in [(local_now() - timedelta(days=i)).strftime('%Y-%m-%d') for i in range(6, -1, -1)]]
        if has('products', 'view'):
            out['top_products'] = top_products(*day_range(today, today), limit=5)
        if has('pos', 'view'):
            hrs = [0] * 24       # completed orders per Baghdad hour over the last 14 days (UTC+3, no DST)
            for r in qall("SELECT CAST(substr(completed_at,12,2) AS INTEGER) hh,COUNT(*) c FROM orders WHERE tenant_id=? AND status IN ('completed','refunded') "
                          "AND completed_at>=? GROUP BY hh", (t, iso(now_dt() - timedelta(days=14)))):
                hrs[(r['hh'] + 3) % 24] += r['c']
            out['hours'] = hrs
    if has('bookings', 'view'):
        out['pending_bookings'] = qone("SELECT COUNT(*) c FROM reservations WHERE tenant_id=? AND status='pending' AND starts_at IS NOT NULL", (t,))['c']
    if has('marketing', 'view'):
        out['birthdays_today'] = qone("SELECT COUNT(*) c FROM customers WHERE tenant_id=? AND active=1 AND marketing_opt_out=0 AND birthday IS NOT NULL AND substr(birthday,-5)=?",
                                      (t, local_now().strftime('%m-%d')))['c']
    if has('inventory', 'view'):
        out['low_stock'] = qone('SELECT COUNT(*) c FROM (SELECT i.id FROM inventory_items i LEFT JOIN stock s ON s.item_id=i.id '
                                'WHERE i.tenant_id=? AND i.active=1 AND i.min_stock>0 GROUP BY i.id HAVING COALESCE(SUM(s.qty),0)<=i.min_stock)', (t,))['c']
    return jsonify(out)


@bp.get('/reports/summary')
@need('reports', 'view')
def rep_summary():
    d1, d2, _, _ = _range()
    s = summary(d1, d2)
    if has('suppliers', 'view'):
        s['supplier_liabilities'] = sum(supplier_balance(r['id']) for r in qall('SELECT id FROM suppliers WHERE tenant_id=?', (T(),)))
    s['registers'] = []
    s['by_method'] = {}
    if has('checkout', 'view'):
        s['registers'] = qall("SELECT r.*,u.full_name cashier FROM cash_registers r JOIN users u ON u.id=r.user_id WHERE r.tenant_id=? "
                              "AND r.opened_at>=? AND r.opened_at<? ORDER BY r.id DESC", (T(), *day_range(d1, d2)))
        s['by_method'] = {r['method']: r['s'] for r in qall('SELECT method,SUM(amount) s FROM payments WHERE tenant_id=? AND created_at>=? AND created_at<? GROUP BY method',
                                                             (T(), *day_range(d1, d2)))}
    s['definitions'] = {'revenue': 'المبيعات بعد خصم المرتجعات (ليست الربح)', 'gross_profit': 'الإيراد − كلفة البضاعة المباعة',
                        'operating_profit': 'الربح الإجمالي − المصاريف التشغيلية − مشتريات الدخل (مستلزمات/أخرى) − الرواتب المدفوعة − الهدر. مشتريات الأصول وبضاعة البيع المشتراة من الدخل لا تُحتسب هنا (كلفتها تُحسب عند البيع)'}
    return jsonify(s)


@bp.get('/reports/series')
@need('reports', 'view')
def rep_series():
    d1, d2, _, _ = _range()
    a = datetime.strptime(d1, '%Y-%m-%d')
    n = (datetime.strptime(d2, '%Y-%m-%d') - a).days + 1
    if n > 93:
        raise ApiError('الحد الأقصى 93 يوماً')
    days = [(a + timedelta(days=i)).strftime('%Y-%m-%d') for i in range(n)]
    return jsonify({'series': [{'date': d, **{k: v for k, v in summary(d, d).items() if k in ('revenue', 'gross_profit', 'orders')}} for d in days]})


@bp.get('/reports/products')
@need('reports', 'view')
def rep_products():
    require_feature('products')
    d1, d2, a, b = _range()
    dep = request.args.get('department')
    if dep and dep not in DEPTS:
        raise ApiError('قسم غير صالح')
    return jsonify({'from': d1, 'to': d2, 'products': top_products(a, b, 100, dep, request.args.get('employee_id'), request.args.get('category_id'))})


def peak_hours(a, b):
    c = Counter()
    if has('pos', 'view'):
        for r in qall("SELECT completed_at FROM orders WHERE tenant_id=? AND status='completed' AND completed_at>=? AND completed_at<?", (T(), a, b)):
            c[parse(r['completed_at']).astimezone(TZ).hour] += 1
    if has('sessions', 'view'):
        for r in qall("SELECT started_at FROM game_sessions WHERE tenant_id=? AND started_at>=? AND started_at<?", (T(), a, b)):
            c[parse(r['started_at']).astimezone(TZ).hour] += 1
    return c


def game_usage(a, b):
    from .ops import active_seconds
    out = {}
    for s in qall("SELECT s.*,g.name gname,g.platform FROM game_sessions s JOIN games g ON g.id=s.game_id WHERE s.tenant_id=? "
                  "AND s.started_at>=? AND s.started_at<? AND s.status='ended'", (T(), a, b)):
        r = out.setdefault(s['gname'], {'game': s['gname'], 'platform': s['platform'], 'sessions': 0, 'seconds': 0, 'revenue': 0})
        r['sessions'] += 1
        r['seconds'] += active_seconds(s)
        r['revenue'] += s['price']
    rows = sorted(out.values(), key=lambda r: -r['sessions'])
    for r in rows:
        r['hours'] = round(r['seconds'] / 3600, 1)
        r['avg_minutes'] = round(r['seconds'] / 60 / r['sessions'], 1)
    return rows


@bp.get('/reports/games')
@need('reports', 'view')
def rep_games():
    require_feature('sessions')
    d1, d2, a, b = _range()
    return jsonify({'games': game_usage(a, b)})


@bp.get('/reports/hours')
@need('reports', 'view')
def rep_hours():
    if not (has('pos', 'view') or has('sessions', 'view')):
        raise ApiError('ميزة أوقات الذروة غير متاحة في نسخة الصالة', 403)
    _, _, a, b = _range()
    c = peak_hours(a, b)
    return jsonify({'hours': [{'hour': h, 'count': c.get(h, 0)} for h in range(24)]})


# ================================================================ expenses
@bp.get('/expenses')
@need('expenses', 'view')
def exp_list():
    d1, d2, _, _ = _range()
    return jsonify({'expenses': qall('SELECT * FROM expenses WHERE tenant_id=? AND spent_on>=? AND spent_on<=? ORDER BY spent_on DESC,id DESC', (T(), d1, d2))})


@bp.post('/expenses')
@need('expenses', 'create')
def exp_create():
    d = body()
    cat = clean(d.get('category'), 60)
    if not cat:
        raise ApiError('تصنيف المصروف مطلوب')
    kind = d.get('kind', 'operating')
    if kind not in ('operating', 'asset'):
        raise ApiError('النوع: operating أو asset')
    eid = run('INSERT INTO expenses(tenant_id,category,amount,note,spent_on,kind,created_by) VALUES(?,?,?,?,?,?,?)',
              (T(), cat, to_int(d.get('amount'), 'المبلغ', 1), clean(d.get('note'), 200), d.get('spent_on') or today_local(), kind, g.user['id'])).lastrowid
    audit('expense_create', 'expense', eid, new=d)
    return jsonify({'id': eid})


@bp.delete('/expenses/<int:eid>')
@need('expenses', 'delete')
def exp_delete(eid):
    e = own('expenses', eid, 'المصروف')
    run('DELETE FROM expenses WHERE id=?', (eid,))
    audit('expense_delete', 'expense', eid, old=e, reason=request.args.get('reason'))
    return jsonify({'ok': True})


# ================================================================ assets & maintenance
@bp.get('/assets')
@need('assets', 'view')
def assets_list():
    rows = qall('SELECT a.*,d.name device_name FROM assets a LEFT JOIN devices d ON d.id=a.device_id WHERE a.tenant_id=? ORDER BY a.name', (T(),))
    for r in rows:
        m = qone('SELECT next_on,done_on FROM maintenance WHERE asset_id=? ORDER BY id DESC LIMIT 1', (r['id'],))
        r['next_maintenance'] = m['next_on'] if m else None
        r['maintenance_cost'] = qone('SELECT COALESCE(SUM(cost),0) s FROM maintenance WHERE asset_id=?', (r['id'],))['s']
    return jsonify({'assets': rows})


@bp.post('/assets')
@need('assets', 'create')
def assets_create():
    d = body()
    name = clean(d.get('name'))
    if not name:
        raise ApiError('اسم الأصل مطلوب')
    dev = own('devices', d['device_id'], 'الجهاز') if d.get('device_id') else None
    aid = run('INSERT INTO assets(tenant_id,name,kind,purchase_cost,warranty_until,device_id) VALUES(?,?,?,?,?,?)',
              (T(), name, clean(d.get('kind'), 40), to_int(d.get('purchase_cost', 0), 'الكلفة', 0), d.get('warranty_until'), dev['id'] if dev else None)).lastrowid
    audit('asset_create', 'asset', aid, new=d)
    return jsonify({'id': aid})


@bp.post('/assets/<int:aid>/status')
@need('assets', 'edit')
def asset_status(aid):
    a = own('assets', aid, 'الأصل')
    st = body().get('status')
    if st not in ('working', 'broken', 'maintenance'):
        raise ApiError('الحالة: working / broken / maintenance')
    if a['device_id']:
        if st != 'working' and qone("SELECT 1 FROM game_sessions WHERE device_id=? AND status!='ended'", (a['device_id'],)):
            raise ApiError('أنهِ الجلسة الجارية على الجهاز أولاً')
        run('UPDATE devices SET status=? WHERE id=?', ('available' if st == 'working' else st, a['device_id']))
    run('UPDATE assets SET status=? WHERE id=?', (st, aid))
    audit('asset_status', 'asset', aid, old={'status': a['status']}, new={'status': st})
    return jsonify({'ok': True})


@bp.get('/maintenance-log')
@need('assets', 'view')
def maint_list():
    return jsonify({'records': qall('SELECT m.*,a.name asset_name FROM maintenance m JOIN assets a ON a.id=m.asset_id WHERE m.tenant_id=? ORDER BY m.id DESC LIMIT 200', (T(),))})


@bp.post('/maintenance-log')
@need('assets', 'create')
def maint_create():
    d = body()
    a = own('assets', d.get('asset_id'), 'الأصل')
    problem = clean(d.get('problem'), 200)
    if not problem:
        raise ApiError('وصف المشكلة مطلوب')
    cost = to_int(d.get('cost', 0), 'الكلفة', 0)
    mid = run('INSERT INTO maintenance(tenant_id,asset_id,problem,cost,done_on,next_on) VALUES(?,?,?,?,?,?)',
              (T(), a['id'], problem, cost, d.get('done_on') or today_local(), d.get('next_on'))).lastrowid
    if cost and d.get('record_expense', True):
        run('INSERT INTO expenses(tenant_id,category,amount,note,spent_on,kind,created_by) VALUES(?,?,?,?,?,?,?)',
            (T(), 'صيانة', cost, f'{a["name"]}: {problem}', today_local(), 'operating', g.user['id']))
    audit('maintenance_create', 'asset', a['id'], new=d)
    return jsonify({'id': mid})


# ================================================================ offers
@bp.get('/offers')
@need('offers', 'view')
def offers_list():
    rows = qall('SELECT * FROM offers WHERE tenant_id=? ORDER BY id DESC', (T(),))
    for r in rows:
        r['profit'] = r['price'] - r['est_cost']
        r['unprofitable'] = r['profit'] <= 0
    return jsonify({'offers': rows})


@bp.post('/offers')
@need('offers', 'create')
def offers_create():
    d = body()
    name = clean(d.get('name'))
    if not name:
        raise ApiError('اسم العرض مطلوب')
    price, cost = to_int(d.get('price'), 'سعر العرض', 0), to_int(d.get('est_cost'), 'الكلفة المتوقعة', 0)
    oid = run('INSERT INTO offers(tenant_id,name,description,price,est_cost) VALUES(?,?,?,?,?)',
              (T(), name, clean(d.get('description'), 300), price, cost)).lastrowid
    audit('offer_create', 'offer', oid, new=d)
    return jsonify({'id': oid, 'profit': price - cost, 'warning': 'العرض غير مربح' if price - cost <= 0 else None})


@bp.post('/offers/<int:oid>/publish')
@need('offers', 'approve')
def offers_publish(oid):
    o = own('offers', oid, 'العرض')
    if o['price'] - o['est_cost'] <= 0 and not body().get('confirm_unprofitable'):
        raise ApiError('تحذير: العرض غير مربح. أكّد النشر صراحةً إن أردت المتابعة.', 409)
    run("UPDATE offers SET status='published',approved_by=? WHERE id=?", (g.user['id'], oid))
    audit('offer_publish', 'offer', oid, new={'price': o['price'], 'est_cost': o['est_cost']})
    return jsonify({'ok': True})


@bp.post('/offers/<int:oid>/unpublish')
@need('offers', 'edit')
def offers_unpublish(oid):
    own('offers', oid, 'العرض')
    run("UPDATE offers SET status='draft' WHERE id=?", (oid,))
    audit('offer_unpublish', 'offer', oid)
    return jsonify({'ok': True})


# ================================================================ branches & settings
@bp.get('/branches')
@need('branches', 'view')
def branches_list():
    return jsonify({'branches': qall('SELECT * FROM branches WHERE tenant_id=? AND active=1', (T(),))})


@bp.post('/branches')
@need('branches', 'create')
def branches_create():
    d = body()
    name = clean(d.get('name'))
    if not name:
        raise ApiError('اسم الفرع مطلوب')
    bid = run('INSERT INTO branches(tenant_id,name,address) VALUES(?,?,?)', (T(), name, clean(d.get('address'), 200))).lastrowid
    audit('branch_create', 'branch', bid, new=d)
    return jsonify({'id': bid})


@bp.get('/settings')
@need('settings', 'view')
def settings_get():
    return jsonify({'settings': {k: setting(k) for k in SETTING_DEFAULTS}})


@bp.put('/settings')
@need('settings', 'configure')
def settings_put():
    d = body()
    old = {}
    for k, v in d.items():
        if k not in SETTING_DEFAULTS:
            raise ApiError(f'إعداد غير معروف: {k}')
        v = json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)
        if k in ('password_min_length', 'login_show_staff'):
            if g.user['role'] not in ('owner', 'developer_super_admin'):
                raise ApiError('هذا الإعداد للمالك أو مطوّر النظام فقط', 403)
            if k == 'password_min_length':
                n = to_int(v, 'أقل طول لكلمة المرور', 1)
                if n > 32:
                    raise ApiError('أقل طول لكلمة المرور من 1 إلى 32')
                v = str(n)
            else:
                v = '1' if v.strip().lower() in ('1', 'true', 'on', 'yes') else '0'
        if k == 'perf_weights':
            try:
                w = json.loads(v)
                assert isinstance(w, dict) and all(isinstance(x, (int, float)) and x >= 0 for x in w.values())
            except Exception:  # noqa: BLE001
                raise ApiError('أوزان الأداء غير صالحة')
        if k == 'print_paper' and v not in ('58', '80', 'A4'):
            raise ApiError('عرض الورق: 58 أو 80 أو A4')
        if k in ('receipt_header', 'receipt_footer'):
            v = v.strip()[:120]
        if k in ('shift_hours', 'late_grace_minutes', 'billing_rounding', 'max_employee_discount_pct', 'overtime_multiplier',
                 'cash_diff_alert', 'loyalty_iqd_per_point', 'loyalty_point_value'):
            to_num(v, k, 0)
        old[k] = setting(k)
        run('INSERT INTO settings(tenant_id,key,value) VALUES(?,?,?) ON CONFLICT(tenant_id,key) DO UPDATE SET value=excluded.value', (T(), k, v))
    if 'business_name' in d and clean(d['business_name']):
        run('UPDATE tenants SET name=? WHERE id=?', (clean(d['business_name']), T()))
    audit('settings_update', 'settings', None, old=old, new=d)
    return jsonify({'ok': True})


# ================================================================ audit & alerts
@bp.get('/audit')
@need('audit', 'view')
def audit_list():
    d1, d2, a, b = _range() if request.args.get('from') else (None, None, '0000', '9999')
    sql = ('SELECT l.*,u.full_name user_name FROM audit_log l LEFT JOIN users u ON u.id=l.user_id '
           'WHERE l.tenant_id=? AND l.created_at>=? AND l.created_at<?')
    args = [T(), a, b]
    for col in ('action', 'entity', 'user_id'):
        v = request.args.get(col)
        if v:
            sql += f' AND l.{col}=?'
            args.append(v)
    q = request.args.get('q')
    if q:
        sql += ' AND (l.reason LIKE ? OR l.new_json LIKE ? OR l.old_json LIKE ?)'
        args += [f'%{q}%'] * 3
    lim = min(to_int(request.args.get('limit', 100), 'limit', 1), 500)
    return jsonify({'log': qall(sql + ' ORDER BY l.id DESC LIMIT ?', (*args, lim))})


def fraud_alerts():
    """Indicators only — each alert lists its evidence. Not proof of wrongdoing."""
    t = T()
    since = iso(now_dt() - timedelta(days=7))
    out = []
    for r in qall("SELECT o.user_id,u.full_name,COUNT(*) n FROM orders o JOIN users u ON u.id=o.user_id WHERE o.tenant_id=? "
                  "AND o.status IN ('cancelled','cancel_requested') AND o.created_at>=? GROUP BY o.user_id HAVING n>=3", (t, since)):
        out.append({'type': 'frequent_cancellations', 'title': 'إلغاءات متكررة', 'user': r['full_name'], 'evidence': f'{r["n"]} طلبات ملغاة خلال 7 أيام'})
    for r in qall("SELECT o.number,o.discount,o.subtotal,u.full_name FROM orders o LEFT JOIN users u ON u.id=o.user_id WHERE o.tenant_id=? "
                  "AND o.discount>0 AND o.subtotal>0 AND o.discount*100.0/o.subtotal>=20 AND o.created_at>=?", (t, since)):
        out.append({'type': 'unusual_discount', 'title': 'خصم مرتفع', 'user': r['full_name'],
                    'evidence': f'الطلب {r["number"]}: خصم {r["discount"]} من {r["subtotal"]} ({round(r["discount"] * 100 / r["subtotal"])}%)'})
    for r in qall("SELECT u.full_name,COUNT(*) n,SUM(r.amount) s FROM returns r JOIN orders o ON o.id=r.order_id JOIN users u ON u.id=r.approved_by "
                  "WHERE r.tenant_id=? AND r.created_at>=? GROUP BY r.approved_by HAVING n>=3", (t, since)):
        out.append({'type': 'unusual_returns', 'title': 'مرتجعات متكررة', 'user': r['full_name'], 'evidence': f'{r["n"]} مرتجعات بمجموع {r["s"]} خلال 7 أيام'})
    thr = to_int(setting('cash_diff_alert') or 5000, 'حد الفرق', 0)
    for r in qall("SELECT r.id,r.diff,r.closed_at,u.full_name FROM cash_registers r JOIN users u ON u.id=r.user_id WHERE r.tenant_id=? "
                  "AND r.status='closed' AND r.closed_at>=? AND ABS(r.diff)>=?", (t, since, thr)):
        out.append({'type': 'cash_discrepancy', 'title': 'فرق في الصندوق', 'user': r['full_name'], 'evidence': f'فرق {r["diff"]} عند الإغلاق (الصندوق #{r["id"]})'})
    for r in qall("SELECT l.user_id,u.full_name,COUNT(*) n FROM audit_log l LEFT JOIN users u ON u.id=l.user_id WHERE l.tenant_id=? "
                  "AND l.action='stock_adjust' AND l.created_at>=? GROUP BY l.user_id HAVING n>=5", (t, since)):
        out.append({'type': 'inventory_adjustments', 'title': 'تسويات مخزون كثيرة', 'user': r['full_name'], 'evidence': f'{r["n"]} تسوية خلال 7 أيام'})
    for r in qall("SELECT l.entity_id,l.old_json,l.new_json,u.full_name FROM audit_log l LEFT JOIN users u ON u.id=l.user_id WHERE l.tenant_id=? "
                  "AND l.action='product_update' AND l.new_json LIKE '%\"price\"%' AND l.created_at>=?", (t, since)):
        out.append({'type': 'price_change', 'title': 'تغيير سعر', 'user': r['full_name'], 'evidence': f'المنتج #{r["entity_id"]}: {r["old_json"]} ← {r["new_json"]}'})
    for r in qall("SELECT entity_id,COUNT(*) n FROM audit_log WHERE tenant_id=? AND action='login_failed' AND created_at>=? GROUP BY entity_id HAVING n>=5", (t, since)):
        out.append({'type': 'failed_logins', 'title': 'محاولات دخول فاشلة', 'user': None, 'evidence': f'{r["n"]} محاولة فاشلة على الحساب #{r["entity_id"]} خلال 7 أيام'})
    return out


@bp.get('/alerts')
@need('audit', 'view')
def alerts():
    return jsonify({'alerts': fraud_alerts(),
                    'note': 'التنبيهات مؤشرات تستدعي المراجعة وليست إثباتاً لمخالفة.'})


# ================================================================ exports
def _safe(v):
    if isinstance(v, str) and v[:1] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + v
    return v


def _export_rows(name, d1, d2):
    a, b = day_range(d1, d2)
    if name == 'sales':
        require_feature('pos')
        need_perm = ('reports', 'export')
        rows = qall("SELECT o.number 'رقم الفاتورة',substr(o.completed_at,1,19) 'الوقت (UTC)',u.full_name 'الكاشير',o.source 'المصدر',o.subtotal 'المجموع',"
                    "o.discount 'الخصم',o.total 'الصافي',o.status 'الحالة' FROM orders o LEFT JOIN users u ON u.id=o.user_id WHERE o.tenant_id=? "
                    "AND o.status IN ('completed','refunded') AND o.completed_at>=? AND o.completed_at<? ORDER BY o.id", (T(), a, b))
    elif name == 'products':
        require_feature('products')
        need_perm = ('reports', 'export')
        rows = [{'المنتج': r['name'], 'الكمية': r['units'], 'الإيراد': r['revenue'], 'الكلفة': r['cost'], 'الربح': r['profit'],
                 'الهامش %': r['margin_pct']} for r in top_products(a, b, 1000)]
    elif name == 'summary':
        need_perm = ('reports', 'export')
        s = summary(d1, d2)
        rows = [{'البند': k, 'القيمة': v} for k, v in s.items() if not isinstance(v, dict)]
    elif name == 'payroll':
        need_perm = ('payroll', 'export')
        rows = qall("SELECT e.full_name 'الموظف',p.month 'الشهر',p.base 'الأساسي',p.bonus 'مكافآت',p.overtime 'إضافي',p.deductions 'خصومات',"
                    "p.advances 'سلف',p.net 'الصافي',p.status 'الحالة' FROM payroll p JOIN employees e ON e.id=p.employee_id WHERE p.tenant_id=? "
                    "AND p.month>=? AND p.month<=? ORDER BY p.month,e.full_name", (T(), d1[:7], d2[:7]))
    elif name == 'expenses':
        need_perm = ('expenses', 'export')
        rows = qall("SELECT spent_on 'التاريخ',category 'التصنيف',amount 'المبلغ',kind 'النوع',note 'ملاحظة' FROM expenses WHERE tenant_id=? "
                    "AND spent_on>=? AND spent_on<=? ORDER BY spent_on", (T(), d1, d2))
    elif name == 'inventory':
        need_perm = ('inventory', 'export')
        rows = [{'المادة': r['name'], 'الوحدة': r['unit'], 'الكمية': r['qty'], 'الحد الأدنى': r['min_stock'],
                 'متوسط الكلفة': round(r.get('avg_cost', 0), 2), 'القيمة': r.get('value', 0)}
                for r in __import__('ivar.inventory', fromlist=['x']).items_list().get_json()['items']]
    else:
        raise ApiError('تقرير غير معروف', 404)
    if not has(*need_perm):
        raise ApiError('لا تملك صلاحية التصدير', 403)
    return rows


@bp.get('/export/<name>')
@need('dashboard', 'view')
def export(name):
    d1, d2, _, _ = _range()
    fmt = request.args.get('format', 'csv')
    rows = _export_rows(name, d1, d2)
    audit('export', 'report', name, new={'from': d1, 'to': d2, 'format': fmt})
    from .core import commit
    commit()
    cols = list(rows[0].keys()) if rows else []
    if fmt == 'xlsx':
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.sheet_view.rightToLeft = True
        ws.append(cols)
        for r in rows:
            ws.append([_safe(r[c]) for c in cols])
        buf = io.BytesIO()
        wb.save(buf)
        return Response(buf.getvalue(), mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                        headers={'Content-Disposition': f'attachment; filename={name}_{d1}_{d2}.xlsx'})
    if fmt != 'csv':
        raise ApiError('الصيغة: csv أو xlsx (للـ PDF استخدم زر الطباعة في المتصفح)')
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in rows:
        w.writerow([_safe(r[c]) for c in cols])
    return Response('﻿' + buf.getvalue(), mimetype='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename={name}_{d1}_{d2}.csv'})
