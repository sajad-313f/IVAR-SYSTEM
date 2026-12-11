"""Shifts (cashier registers): money taken out of the till to buy things, the full shift report (manager only),
shortage / surplus reconciliation and peak hours.

Money rules (all amounts are whole IQD):
  expected cash = opening + cash sales - cash returns - till purchases
  shortage / surplus = counted cash - expected cash   (negative = shortage "نقص", positive = surplus "زيادة")
A till purchase is never deleted, only voided with a reason, and one entered after the register was closed is flagged "late"
and re-computes that register's expected cash and difference, so the books always add up."""
from collections import defaultdict
import json
from datetime import timedelta

from flask import Blueprint, g, jsonify, request

from .core import ApiError, T, TZ, audit, default_paper, body, day_range, has, local_now, need, now, now_dt, own, parse, qall, qone, run, setting, to_int, today_local
from .ops import METHODS, clean, register_totals

bp = Blueprint('till', __name__, url_prefix='/api')

KINDS = {'supplies': 'مستلزمات (سكر، شاي، فحم…)', 'goods': 'بضاعة للبيع (بيبسي، ماء…)', 'other': 'أخرى'}
LATE_DAYS = 7                 # a closed register can still receive a forgotten purchase for this many days
MAX_AMOUNT = 100_000_000
WEEKDAYS = ['الإثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت', 'الأحد']      # python weekday() order
EVENTS = {'order_cancel': 'فواتير أُلغيت', 'order_cancel_approved': 'إلغاءات اعتُمدت', 'qr_order_reject': 'طلبات QR مرفوضة', 'order_item_remove': 'أصناف حُذفت من فواتير', 'order_return': 'مرتجعات', 'offer_apply': 'عروض طُبقت'}


def _names():
    return {u['id']: u['full_name'] for u in qall('SELECT id,full_name FROM users WHERE tenant_id=?', (T(),))}


def _threshold():
    try:
        return max(0, int(float(setting('cash_diff_alert') or 5000)))
    except (TypeError, ValueError):
        return 5000


def _chunks(seq, n=400):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _label(diff):
    if diff is None:
        return None
    return 'مطابق' if diff == 0 else ('زيادة' if diff > 0 else 'نقص')


def _shift_row(r, names):
    t = register_totals(r)
    closed = r['status'] == 'closed'
    diff = (r['counted_amount'] - t['expected']) if closed and r['counted_amount'] is not None else None
    return {'id': r['id'], 'cashier_id': r['user_id'], 'cashier': names.get(r['user_id'], '—'), 'status': r['status'],
            'opened_at': r['opened_at'], 'closed_at': r['closed_at'], 'opening': r['opening_amount'], 'cash_sales': t['cash_sales'],
            'all_sales': t['all_sales'], 'cash_returns': t['cash_returns'], 'till_out': t['till_out'], 'expected': t['expected'],
            'counted': r['counted_amount'], 'diff': diff, 'diff_label': _label(diff), 'note': r['note']}


def _regs_between(d1, d2):
    a, b = day_range(d1, d2)
    return qall('SELECT * FROM cash_registers WHERE tenant_id=? AND opened_at>=? AND opened_at<? ORDER BY id', (T(), a, b))


# ================================================================ list of shifts
@bp.get('/shifts')
@need('shifts', 'view')
def shifts_list():
    d1 = request.args.get('from') or today_local()
    d2 = request.args.get('to') or d1
    a, b = day_range(d1, d2)
    rows = qall("SELECT * FROM cash_registers WHERE tenant_id=? AND ((opened_at>=? AND opened_at<?) OR status='open') ORDER BY id DESC", (T(), a, b))
    names = _names()
    out = [_shift_row(r, names) for r in rows]
    closed = [s for s in out if s['diff'] is not None]
    return jsonify({'shifts': out, 'from': d1, 'to': d2, 'threshold': _threshold(),
                    'totals': {'shifts': len(out), 'open': sum(1 for s in out if s['status'] == 'open'),
                               'till_out': sum(s['till_out'] for s in out), 'cash_sales': sum(s['cash_sales'] for s in out),
                               'shortage': -sum(s['diff'] for s in closed if s['diff'] < 0), 'surplus': sum(s['diff'] for s in closed if s['diff'] > 0),
                               'net_diff': sum(s['diff'] for s in closed)}})


# ================================================================ purchases made with money from the till
def _refresh_closed(reg):
    """After a purchase is added/voided on a closed register, keep its stored expected cash and difference true."""
    if reg['status'] != 'closed':
        return
    reg = qone('SELECT * FROM cash_registers WHERE id=?', (reg['id'],))
    t = register_totals(reg)
    run('UPDATE cash_registers SET expected_amount=?,diff=? WHERE id=?', (t['expected'], (reg['counted_amount'] or 0) - t['expected'], reg['id']))


def _purchase_out(r, names):
    return {'id': r['id'], 'register_id': r['register_id'], 'description': r['description'], 'qty_text': r['qty_text'], 'kind': r['kind'],
            'kind_label': KINDS.get(r['kind']), 'amount': r['amount'], 'by': names.get(r['created_by'], '—'), 'at': r['created_at'], 'late': bool(r['late']),
            'voided': bool(r['voided']), 'voided_by': names.get(r['voided_by']) if r['voided_by'] else None, 'voided_at': r['voided_at'], 'void_reason': r['void_reason']}


@bp.get('/till/purchases')
@need('shifts', 'view')
def purchases_list():
    t, args, sql = T(), [], 'SELECT p.* FROM till_purchases p JOIN cash_registers r ON r.id=p.register_id WHERE p.tenant_id=?'
    args.append(t)
    if request.args.get('register_id'):
        sql += ' AND p.register_id=?'
        args.append(to_int(request.args['register_id'], 'الدوام', 1))
    else:
        d1 = request.args.get('from') or today_local()
        a, b = day_range(d1, request.args.get('to') or d1)
        sql += ' AND r.opened_at>=? AND r.opened_at<?'
        args += [a, b]
    names = _names()
    rows = [_purchase_out(r, names) for r in qall(sql + ' ORDER BY p.id DESC LIMIT 500', args)]
    live = [r for r in rows if not r['voided']]
    return jsonify({'purchases': rows, 'total': sum(r['amount'] for r in live), 'count': len(live), 'kinds': KINDS,
                    'by_kind': {k: sum(r['amount'] for r in live if r['kind'] == k) for k in KINDS}})


@bp.post('/till/purchases')
@need('shifts', 'create')
def purchase_add():
    d = body()
    if not d.get('register_id'):
        raise ApiError('اختر الدوام (الصندوق) الذي أُخذ منه المبلغ')
    reg = own('cash_registers', d['register_id'], 'الدوام')
    desc = clean(d.get('description'), 120)
    if not desc:
        raise ApiError('اكتب شنو اشتريت (مثلاً: كيلو سكر)')
    kind = d.get('kind') or 'supplies'
    if kind not in KINDS:
        raise ApiError('نوع المشتريات غير صالح')
    amount = to_int(d.get('amount'), 'المبلغ', 1)
    if amount > MAX_AMOUNT:
        raise ApiError('المبلغ كبير بشكل غير طبيعي، راجعه')
    if reg['status'] == 'closed' and parse(reg['closed_at']) < now_dt() - timedelta(days=LATE_DAYS):
        raise ApiError(f'هذا الدوام أُغلق من أكثر من {LATE_DAYS} أيام ولا يمكن الإضافة عليه')
    cutoff = (now_dt() - timedelta(seconds=30)).strftime('%Y-%m-%dT%H:%M:%SZ')
    if qone('SELECT 1 FROM till_purchases WHERE register_id=? AND created_by=? AND description=? AND amount=? AND created_at>=? AND voided=0',
            (reg['id'], g.user['id'], desc, amount, cutoff)):
        raise ApiError('سُجّلت هذه العملية قبل لحظات (ربما ضغطت مرتين). إذا هي عملية ثانية انتظر نصف دقيقة أو غيّر الوصف')
    before = register_totals(reg)['expected']
    if amount > before:
        raise ApiError(f'المبلغ أكبر من النقد المتوقع بالصندوق ({before} د.ع). راجع المبلغ أو اختر الدوام الصحيح')
    late = 1 if reg['status'] == 'closed' else 0
    pid = run('INSERT INTO till_purchases(tenant_id,register_id,description,qty_text,kind,amount,created_by,created_at,late) VALUES(?,?,?,?,?,?,?,?,?)',
              (T(), reg['id'], desc, clean(d.get('qty_text'), 40) or None, kind, amount, g.user['id'], now(), late)).lastrowid
    _refresh_closed(reg)
    audit('till_purchase', 'till_purchase', pid, new={'register': reg['id'], 'description': desc, 'amount': amount, 'kind': kind, 'late': bool(late)})
    after = register_totals(reg)['expected']
    return jsonify({'id': pid, 'late': bool(late), 'expected': after})


@bp.post('/till/purchases/<int:pid>/void')
@need('shifts', 'delete')
def purchase_void(pid):
    p = own('till_purchases', pid, 'عملية الشراء')
    if p['voided']:
        raise ApiError('هذه العملية ملغاة مسبقاً')
    reason = clean(body().get('reason'), 200)
    if not reason:
        raise ApiError('اكتب سبب الإلغاء')
    reg = own('cash_registers', p['register_id'], 'الدوام')
    if reg['status'] == 'closed' and parse(reg['closed_at']) < now_dt() - timedelta(days=LATE_DAYS):
        raise ApiError(f'هذا الدوام أُغلق من أكثر من {LATE_DAYS} أيام ولا يمكن تعديله')
    run('UPDATE till_purchases SET voided=1,voided_by=?,voided_at=?,void_reason=? WHERE id=?', (g.user['id'], now(), reason, pid))
    _refresh_closed(reg)
    audit('till_purchase_void', 'till_purchase', pid, old={'amount': p['amount'], 'description': p['description']}, reason=reason)
    return jsonify({'ok': True, 'expected': register_totals(reg)['expected']})


# ================================================================ the full shift report
def _hour_label(h):
    return f'{h:02d}:00'


def _report(regs, scope):
    t = T()
    names = _names()
    if not regs:
        raise ApiError('لا توجد دوامات في هذه الفترة', 404)
    rows = [_shift_row(r, names) for r in regs]
    rids = [r['id'] for r in regs]
    marks = ','.join('?' * len(rids))
    closed_rows = [s for s in rows if s['status'] == 'closed']
    all_closed = len(closed_rows) == len(rows)
    by_method = {m: 0 for m in METHODS}
    for r in qall(f'SELECT method,SUM(amount) s FROM payments WHERE register_id IN ({marks}) GROUP BY method', rids):
        by_method[r['method']] = int(r['s'])
    ret = qone(f'SELECT COALESCE(SUM(amount),0) s,COUNT(*) n FROM returns WHERE register_id IN ({marks})', rids)
    sales_all = sum(by_method.values())
    cash_expected = sum(s['expected'] for s in rows)
    counted = sum(s['counted'] for s in closed_rows) if closed_rows else None
    diff = (sum(s['diff'] for s in closed_rows) if closed_rows else None)
    # ---- which invoices belong to these registers: those whose LAST payment went into the register (+ free ones, paid fully with points)
    oids = set()
    for r in regs:
        end = r['closed_at'] or now()
        for x in qall("SELECT o.id FROM orders o WHERE o.tenant_id=? AND o.status='completed' AND o.completed_at>=? AND o.completed_at<=? AND "
                      "(SELECT p.register_id FROM payments p WHERE p.order_id=o.id ORDER BY p.id DESC LIMIT 1)=?", (t, r['opened_at'], end, r['id'])):
            oids.add(x['id'])
        for x in qall("SELECT o.id FROM orders o WHERE o.tenant_id=? AND o.status='completed' AND o.user_id=? AND o.completed_at>=? AND o.completed_at<=? "
                      "AND NOT EXISTS(SELECT 1 FROM payments p WHERE p.order_id=o.id)", (t, r['user_id'], r['opened_at'], end)):
            oids.add(x['id'])
    orders = []
    for ch in _chunks(oids):
        orders += qall(f"SELECT id,number,user_id,approved_by,customer_id,subtotal,discount,discount_reason,points_discount,total,completed_at,offer_id FROM orders WHERE id IN ({','.join('?' * len(ch))})", ch)
    # ---- items sold (full count of everything that went on the invoices)
    sec = defaultdict(lambda: {'qty': 0.0, 'amount': 0, 'items': defaultdict(lambda: [0.0, 0])})
    hookah = 0.0
    for ch in _chunks(oids):
        for r in qall("SELECT oi.kind,oi.department,oi.name,COALESCE(c.name,'') cat,SUM(oi.qty) qty,SUM(oi.qty*oi.price) amount FROM order_items oi "
                      "LEFT JOIN products p ON p.id=oi.product_id LEFT JOIN categories c ON c.id=p.category_id "
                      f"WHERE oi.order_id IN ({','.join('?' * len(ch))}) GROUP BY oi.kind,oi.department,oi.name,cat", ch):
            if r['kind'] == 'session':
                name, item = 'وقت اللعب', 'جلسات لعب'
            else:
                name = r['cat'] or ('الأراكيل' if r['department'] == 'hookah' else 'بدون قسم')
                item = r['name']
                if r['department'] == 'hookah':
                    hookah += r['qty']
            s = sec[name]
            s['qty'] += r['qty']
            s['amount'] += int(r['amount'])
            s['items'][item][0] += r['qty']
            s['items'][item][1] += int(r['amount'])
    sections = [{'name': k, 'qty': round(v['qty'], 2), 'amount': v['amount'],
                 'items': sorted(({'name': n, 'qty': round(q, 2), 'amount': a} for n, (q, a) in v['items'].items()), key=lambda x: -x['amount'])}
                for k, v in sec.items()]
    sections.sort(key=lambda x: -x['amount'])
    products_qty = sum(s['qty'] for s in sections if s['name'] != 'وقت اللعب')
    # ---- discounts and who made them
    disc = [o for o in orders if o['discount'] > 0]
    by_user = defaultdict(lambda: [0, 0])
    for o in disc:
        u = names.get(o['approved_by'] or o['user_id'], '—')
        by_user[u][0] += 1
        by_user[u][1] += o['discount']
    discounts = {'count': len(disc), 'total': sum(o['discount'] for o in disc), 'points_total': sum(o['points_discount'] or 0 for o in orders),
                 'by_user': sorted(({'user': u, 'count': c, 'total': a} for u, (c, a) in by_user.items()), key=lambda x: -x['total']),
                 'list': [{'number': o['number'], 'amount': o['discount'], 'reason': o['discount_reason'], 'by': names.get(o['approved_by'] or o['user_id'], '—'),
                           'at': o['completed_at']} for o in sorted(disc, key=lambda x: -x['discount'])]}
    # ---- risky actions during the window (who cancelled / removed / returned)
    w_from = min(r['opened_at'] for r in regs)
    w_to = max((r['closed_at'] or now()) for r in regs)
    acts = list(EVENTS)
    ev = defaultdict(lambda: defaultdict(int))
    for r in qall(f"SELECT action,user_id,COUNT(*) n FROM audit_log WHERE tenant_id=? AND created_at>=? AND created_at<=? AND action IN ({','.join('?' * len(acts))}) GROUP BY action,user_id",
                  (t, w_from, w_to, *acts)):
        ev[r['action']][names.get(r['user_id'], '—')] += r['n']
    events = [{'action': a, 'label': EVENTS[a], 'total': sum(v.values()), 'by_user': [{'user': u, 'n': n} for u, n in sorted(v.items(), key=lambda x: -x[1])]} for a, v in ev.items()]
    # ---- invoice and payment detail for the thermal/A4 shift receipt
    invoice_details = []
    payment_details = []
    if oids:
        for ch in _chunks(oids):
            invoice_details += qall(f"SELECT o.id,o.number,o.total,o.discount,o.discount_reason,o.completed_at,o.customer_id,u.full_name cashier "
                                    f"FROM orders o LEFT JOIN users u ON u.id=o.user_id WHERE o.id IN ({','.join('?' * len(ch))}) "
                                    f"ORDER BY o.completed_at", ch)
            payment_details += qall(f"SELECT p.order_id,o.number,p.method,p.amount,p.created_at,u.full_name cashier "
                                    f"FROM payments p JOIN orders o ON o.id=p.order_id LEFT JOIN users u ON u.id=o.user_id "
                                    f"WHERE p.register_id IN ({marks}) AND p.order_id IN ({','.join('?' * len(ch))}) ORDER BY p.created_at", (*rids, *ch))
    invoice_out = [{'number': x['number'], 'amount': x['total'], 'discount': x['discount'], 'reason': x['discount_reason'],
                    'cashier': x['cashier'] or '—', 'at': x['completed_at']} for x in invoice_details]
    payment_out = [{'number': x['number'], 'method': x['method'], 'amount': x['amount'], 'by': x['cashier'] or '—', 'at': x['created_at']}
                   for x in payment_details]
    return_details = qall(f"SELECT r.amount,r.method,r.reason,r.created_at,o.number,u.full_name approved_by "
                          f"FROM returns r JOIN orders o ON o.id=r.order_id LEFT JOIN users u ON u.id=r.approved_by "
                          f"WHERE r.register_id IN ({marks}) ORDER BY r.created_at", rids)
    returns_out = [{'number': x['number'], 'amount': x['amount'], 'method': x['method'], 'reason': x['reason'],
                    'by': x['approved_by'] or '—', 'at': x['created_at']} for x in return_details]
    # ---- actual published offers used on paid invoices only
    offer_rows = []
    if oids:
        for ch in _chunks(oids):
            offer_rows += qall(f"SELECT u.offer_id,f.name offer_name,u.order_id,o.number,o.customer_id,u.discount_amount,u.user_id,u.created_at "
                               f"FROM offer_usages u JOIN offers f ON f.id=u.offer_id JOIN orders o ON o.id=u.order_id "
                               f"WHERE u.tenant_id=? AND u.order_id IN ({','.join('?' * len(ch))}) ORDER BY u.created_at", (t, *ch))
    offer_totals = defaultdict(lambda: {'offer_id': 0, 'name': '', 'invoices': 0, 'savings': 0, 'customer_ids': set(), 'users': defaultdict(int)})
    for u in offer_rows:
        x = offer_totals[u['offer_id']]
        x['offer_id'], x['name'] = u['offer_id'], u['offer_name']
        x['invoices'] += 1
        x['savings'] += int(u['discount_amount'] or 0)
        if u['customer_id']:
            x['customer_ids'].add(u['customer_id'])
        x['users'][names.get(u['user_id'], '—')] += 1
    offers_report = {'count': len(offer_rows), 'savings': sum(int(x['discount_amount'] or 0) for x in offer_rows),
                     'known_customers': len({x['customer_id'] for x in offer_rows if x['customer_id']}),
                     'items': [{'offer_id': x['offer_id'], 'name': x['name'], 'invoices': x['invoices'],
                                'known_customers': len(x['customer_ids']), 'savings': x['savings'],
                                'by_user': [{'user': n, 'count': k} for n, k in x['users'].items()]}
                               for x in offer_totals.values()]}
    # ---- cancelled invoices in this register window
    cancel_rows = qall("SELECT l.entity_id,l.user_id,l.reason,l.created_at,o.number,o.total,o.source "
                       "FROM audit_log l LEFT JOIN orders o ON o.id=CAST(l.entity_id AS INTEGER) "
                       "WHERE l.tenant_id=? AND l.entity='order' AND l.action IN ('order_cancel','qr_order_reject','order_cancel_approved') "
                       "AND l.created_at>=? AND l.created_at<=? ORDER BY l.created_at", (t, w_from, w_to))
    cancelled = [{'number': x['number'] or ('#' + str(x['entity_id'])), 'amount': x['total'] or 0,
                  'by': names.get(x['user_id'], '—'), 'reason': x['reason'] or '—', 'at': x['created_at'], 'source': x['source']}
                 for x in cancel_rows]
    activity_actions = ('order_cancel','qr_order_reject','order_cancel_approved','order_item_remove','order_item_qty',
                        'order_return','order_discount','offer_apply','order_cancel_pin_failed','cancel_pin_changed','cancel_permission_set',
                        'register_open','register_close','till_purchase','till_purchase_void')
    activity_rows = qall("SELECT l.action,l.entity,l.entity_id,l.user_id,l.reason,l.new_json,l.old_json,l.created_at,o.number "
                         "FROM audit_log l LEFT JOIN orders o ON l.entity='order' AND o.id=CAST(l.entity_id AS INTEGER) "
                         f"WHERE l.tenant_id=? AND l.created_at>=? AND l.created_at<=? AND l.action IN ({','.join('?' * len(activity_actions))}) "
                         "ORDER BY l.created_at", (t, w_from, w_to, *activity_actions))
    activity_labels = {**EVENTS, 'order_item_qty': 'تعديل كمية صنف', 'order_discount': 'تطبيق خصم',
                       'register_open': 'فتح الصندوق', 'register_close': 'إغلاق الصندوق',
                       'order_cancel_pin_failed': 'محاولة رمز إلغاء خاطئ', 'cancel_pin_changed': 'تغيير رمز الإلغاء',
                       'cancel_permission_set': 'تعديل صلاحية إلغاء موظف',
                       'till_purchase': 'شراء من الدخل', 'till_purchase_void': 'إلغاء مشتريات من الدخل'}
    activity = []
    for x in activity_rows:
        try:
            new_data = json.loads(x['new_json'] or '{}')
        except (TypeError, ValueError):
            new_data = {}
        try:
            old_data = json.loads(x['old_json'] or '{}')
        except (TypeError, ValueError):
            old_data = {}
        activity.append({'label': activity_labels.get(x['action'], x['action']), 'entity': x['entity'],
                         'reference': x['number'] or x['entity_id'] or '', 'by': names.get(x['user_id'], '—'),
                         'reason': x['reason'] or '', 'at': x['created_at'], 'new': new_data, 'old': old_data})
    # ---- till purchases
    plist = [_purchase_out(r, names) for r in qall(f'SELECT * FROM till_purchases WHERE register_id IN ({marks}) ORDER BY id', rids)]
    live = [p for p in plist if not p['voided']]
    till = {'list': plist, 'total': sum(p['amount'] for p in live), 'count': len(live),
            'by_kind': {k: sum(p['amount'] for p in live if p['kind'] == k) for k in KINDS}, 'kinds': KINDS}
    # ---- busiest hour of these invoices (Baghdad time)
    hrs = defaultdict(lambda: [0, 0])
    for o in orders:
        if o['completed_at']:
            h = parse(o['completed_at']).astimezone(TZ).hour
            hrs[h][0] += 1
            hrs[h][1] += o['total']
    peak = None
    if hrs:
        h = max(hrs, key=lambda k: (hrs[k][1], hrs[k][0]))
        peak = {'hour': h, 'label': _hour_label(h) + ' – ' + _hour_label((h + 1) % 24), 'orders': hrs[h][0], 'revenue': hrs[h][1]}
    # ---- warnings the manager should read before signing the shift off
    warn = []
    th = _threshold()
    if not all_closed:
        warn.append('فيه دوام ما زال مفتوحاً: الفرق يظهر بعد إغلاق الصندوق وعدّ النقد. المتوقع الحالي بالصندوق ' + f'{cash_expected:,} د.ع')
    for s in closed_rows:
        if s['diff'] and abs(s['diff']) >= th:
            warn.append(f"{s['cashier']}: {s['diff_label']} {abs(s['diff']):,} د.ع (أكبر من حد التنبيه {th:,})")
    opn = qone("SELECT COUNT(*) n,COALESCE(SUM(total),0) s FROM orders WHERE tenant_id=? AND status IN ('open','cancel_requested') AND total>0", (t,))
    if opn['n']:
        warn.append(f"فيه {opn['n']} فاتورة مفتوحة لم تُدفع بعد على الطاولات (بقيمة {int(opn['s']):,} د.ع) وهي غير داخلة بالدخل أعلاه")
    unpaid = 0
    for o in orders:
        if o['total'] > 0:
            paid = qone('SELECT COALESCE(SUM(amount),0) s FROM payments WHERE order_id=?', (o['id'],))['s']
            if paid < o['total']:
                unpaid += 1
    if unpaid:
        warn.append(f'{unpaid} فاتورة مكتملة مدفوعها أقل من قيمتها، راجعها')
    if any(p['late'] for p in live):
        warn.append('فيه مشتريات أُضيفت بعد إغلاق الصندوق (موسومة «متأخرة» بالقائمة)')
    return {
        'scope': scope, 'business': setting('business_name'), 'generated_at': now(), 'generated_by': g.user['full_name'],
        'receipt_header': setting('receipt_header') or '', 'receipt_footer': setting('receipt_footer') or '', 'paper': default_paper(),
        'shifts': rows, 'all_closed': all_closed, 'from': w_from, 'to': None if not all_closed else w_to,
        'money': {'opening': sum(s['opening'] for s in rows), 'cash_sales': sum(s['cash_sales'] for s in rows), 'cash_returns': sum(s['cash_returns'] for s in rows),
                  'till_out': sum(s['till_out'] for s in rows), 'expected_cash': cash_expected, 'counted': counted, 'diff': diff, 'diff_label': _label(diff), 'diff_partial': bool(closed_rows) and not all_closed,
                  'by_method': by_method, 'sales_all_methods': sales_all, 'returns_total': int(ret['s']), 'returns_count': ret['n'], 'net_income': sales_all - int(ret['s']),
                  'orders': len(orders), 'gross_orders_total': sum(o['total'] for o in orders), 'avg_invoice': int(sum(o['total'] for o in orders) / len(orders)) if orders else 0},
        'till': till, 'discounts': discounts, 'offers': offers_report, 'cancelled_orders': cancelled,
        'invoices': invoice_out, 'payments_detail': payment_out, 'returns_detail': returns_out, 'activity': activity,
        'sold': {'hookah': round(hookah, 2), 'products_qty': round(products_qty, 2), 'sections': sections},
        'events': events, 'peak': peak, 'warnings': warn, 'threshold': th}


@bp.get('/shifts/<int:rid>/report')
@need('shifts', 'view')
def shift_report(rid):
    reg = own('cash_registers', rid, 'الدوام')
    # A signed close receipt is immutable; later till corrections stay in the live reconciliation ledger.
    if reg['status'] == 'closed':
        saved = qone('SELECT report_json FROM shift_reports WHERE tenant_id=? AND register_id=?', (T(), rid))
        if saved:
            audit('shift_report', 'register', rid)
            try:
                return jsonify(json.loads(saved['report_json']))
            except (TypeError, ValueError):
                pass
    rep = _report([reg], {'type': 'shift', 'id': rid})
    audit('shift_report', 'register', rid)
    if reg['status'] == 'closed':
        run('INSERT INTO shift_reports(tenant_id,register_id,report_json,created_at) VALUES(?,?,?,?) '
            'ON CONFLICT(register_id) DO UPDATE SET report_json=excluded.report_json,created_at=excluded.created_at',
            (T(), rid, json.dumps(rep, ensure_ascii=False), now()))
    return jsonify(rep)

@bp.get('/shifts/report')
@need('shifts', 'view')
def range_report():
    d1 = request.args.get('from') or today_local()
    d2 = request.args.get('to') or d1
    regs = _regs_between(d1, d2)
    rep = _report(regs, {'type': 'day' if d1 == d2 else 'range', 'from': d1, 'to': d2})
    audit('shift_report', 'register', None, new={'from': d1, 'to': d2})
    return jsonify(rep)


# ================================================================ shortage / surplus over a period
@bp.get('/reconcile')
@need('shifts', 'view')
def reconcile():
    d1 = request.args.get('from') or today_local()
    d2 = request.args.get('to') or d1
    a, b = day_range(d1, d2)
    t, th = T(), _threshold()
    names = _names()
    regs = qall('SELECT * FROM cash_registers WHERE tenant_id=? AND opened_at>=? AND opened_at<? ORDER BY id', (t, a, b))
    rows = [_shift_row(r, names) for r in regs]
    closed = [s for s in rows if s['diff'] is not None]
    days = defaultdict(lambda: {'shifts': 0, 'open': 0, 'expected': 0, 'counted': 0, 'diff': 0, 'till_out': 0, 'cash_sales': 0})
    cash = defaultdict(lambda: {'shifts': 0, 'short_shifts': 0, 'shortage': 0, 'surplus': 0, 'till_out': 0})
    for s in rows:
        day = parse(s['opened_at']).astimezone(TZ).strftime('%Y-%m-%d')
        d = days[day]
        d['shifts'] += 1
        d['till_out'] += s['till_out']
        d['cash_sales'] += s['cash_sales']
        c = cash[s['cashier']]
        c['shifts'] += 1
        c['till_out'] += s['till_out']
        if s['diff'] is None:
            d['open'] += 1
            continue
        d['expected'] += s['expected']
        d['counted'] += s['counted']
        d['diff'] += s['diff']
        if s['diff'] < 0:
            c['short_shifts'] += 1
            c['shortage'] += -s['diff']
        elif s['diff'] > 0:
            c['surplus'] += s['diff']
    total_short = sum(-s['diff'] for s in closed if s['diff'] < 0)
    total_sur = sum(s['diff'] for s in closed if s['diff'] > 0)
    net = total_sur - total_short
    till_out = sum(s['till_out'] for s in rows)
    cash_sales = sum(s['cash_sales'] for s in rows)
    # ---- every completed invoice must be fully paid (money that "went through the system" must add up)
    unpaid = []
    for o in qall("SELECT o.id,o.number,o.total,COALESCE((SELECT SUM(amount) FROM payments p WHERE p.order_id=o.id),0) paid FROM orders o "
                  "WHERE o.tenant_id=? AND o.status IN ('completed','refunded') AND o.total>0 AND o.completed_at>=? AND o.completed_at<?", (t, a, b)):
        if o['paid'] < o['total']:
            unpaid.append({'number': o['number'], 'total': o['total'], 'paid': o['paid']})
    by_method = {r['method']: int(r['s']) for r in qall('SELECT method,SUM(amount) s FROM payments WHERE tenant_id=? AND created_at>=? AND created_at<? GROUP BY method', (t, a, b))}
    ins = []
    if closed:
        if net == 0 and not total_short:
            ins.append({'level': 'ok', 'text': 'كل الدوامات المغلقة مطابقة: لا نقص ولا زيادة.'})
        elif net < 0 and -net >= th:
            ins.append({'level': 'bad', 'text': f'نقص صافي {-net:,} د.ع خلال الفترة (نقص {total_short:,} وزيادة {total_sur:,}).'})
        elif net > 0 and net >= th:
            ins.append({'level': 'warn', 'text': f'زيادة صافية {net:,} د.ع: غالباً مبلغ دخل بدون تسجيل أو خطأ عدّ، راجع الدوامات.'})
        else:
            ins.append({'level': 'info', 'text': f'فرق صافي بسيط ({net:+,} د.ع) تحت حد التنبيه ({th:,}).'})
    for name, c in cash.items():
        closed_n = sum(1 for s in closed if s['cashier'] == name)
        if c['short_shifts'] >= 3 and c['short_shifts'] * 2 >= closed_n:
            ins.append({'level': 'bad', 'text': f"{name}: نقص في {c['short_shifts']} دوام من أصل {closed_n} (مجموع النقص {c['shortage']:,} د.ع). يستحق متابعة."})
    if cash_sales and till_out * 100 >= cash_sales * 10:
        ins.append({'level': 'warn', 'text': f'المأخوذ من الدخل للمشتريات {till_out:,} د.ع = {round(till_out * 100 / cash_sales)}% من المبيعات النقدية. راجع المشتريات.'})
    cut = (now_dt() - timedelta(hours=16)).strftime('%Y-%m-%dT%H:%M:%SZ')
    for s in rows:
        if s['status'] == 'open' and s['opened_at'] < cut:
            ins.append({'level': 'warn', 'text': f"صندوق {s['cashier']} مفتوح من أكثر من 16 ساعة ولم يُغلق بعد."})
    if unpaid:
        ins.append({'level': 'bad', 'text': f'{len(unpaid)} فاتورة مكتملة بدون دفع كامل مسجّل. راجع القائمة أدناه.'})
    if not rows:
        ins.append({'level': 'info', 'text': 'لا توجد دوامات بهذه الفترة.'})
    return jsonify({'from': d1, 'to': d2, 'threshold': th, 'shifts': rows,
                    'totals': {'shifts': len(rows), 'closed': len(closed), 'open': len(rows) - len(closed), 'shortage': total_short, 'surplus': total_sur, 'net': net,
                               'till_out': till_out, 'cash_sales': cash_sales, 'sales_by_method': by_method},
                    'by_day': [{'date': k, **v} for k, v in sorted(days.items())],
                    'by_cashier': sorted(({'user': k, **v, 'net': v['surplus'] - v['shortage']} for k, v in cash.items()), key=lambda x: x['net']),
                    'unpaid_orders': unpaid, 'insights': ins})


# ================================================================ peak hours
@bp.get('/reports/peak')
def peak_hours():
    if not g.get('user'):
        raise ApiError('يجب تسجيل الدخول', 401)
    if not (has('reports', 'view') or has('shifts', 'view')):
        raise ApiError('لا تملك صلاحية لهذا الإجراء', 403)
    if not (has('pos', 'view') or has('sessions', 'view')):
        raise ApiError('ميزة أوقات الذروة غير متاحة في نسخة الصالة', 403)
    d2 = request.args.get('to') or today_local()
    d1 = request.args.get('from') or (local_now() - timedelta(days=29)).strftime('%Y-%m-%d')
    a, b = day_range(d1, d2)
    t = T()
    hours = [{'hour': h, 'orders': 0, 'revenue': 0, 'sessions': 0} for h in range(24)]
    wd = [{'day': i, 'name': n, 'orders': 0, 'revenue': 0} for i, n in enumerate(WEEKDAYS)]
    n_orders = 0
    for o in qall("SELECT completed_at,total FROM orders WHERE tenant_id=? AND status='completed' AND completed_at>=? AND completed_at<?", (t, a, b)):
        dt = parse(o['completed_at']).astimezone(TZ)
        hours[dt.hour]['orders'] += 1
        hours[dt.hour]['revenue'] += o['total']
        wd[dt.weekday()]['orders'] += 1
        wd[dt.weekday()]['revenue'] += o['total']
        n_orders += 1
    for s in qall('SELECT started_at FROM game_sessions WHERE tenant_id=? AND started_at>=? AND started_at<?', (t, a, b)):
        hours[parse(s['started_at']).astimezone(TZ).hour]['sessions'] += 1
    for x in hours:
        x['label'] = _hour_label(x['hour']) + ' – ' + _hour_label((x['hour'] + 1) % 24)
    top = [x for x in sorted(hours, key=lambda x: (-x['revenue'], -x['orders'])) if x['revenue'] > 0][:3]
    best = None
    for st in range(24):
        w = [hours[(st + k) % 24] for k in range(3)]
        rev = sum(x['revenue'] for x in w)
        if rev > 0 and (best is None or rev > best['revenue']):
            best = {'start': st, 'end': (st + 3) % 24, 'revenue': rev, 'orders': sum(x['orders'] for x in w)}
    top_day = max(wd, key=lambda x: x['revenue']) if n_orders else None
    return jsonify({'from': d1, 'to': d2, 'orders': n_orders, 'hours': hours, 'weekdays': wd, 'top_hours': top, 'best_window': best,
                    'top_day': top_day if top_day and top_day['revenue'] > 0 else None, 'enough_data': n_orders >= 10})
