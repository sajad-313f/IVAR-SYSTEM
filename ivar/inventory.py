"""Inventory, purchasing and suppliers."""
from datetime import timedelta

from flask import Blueprint, g, jsonify, request

from .core import (ApiError, T, audit, body, has, need, now, now_dt, own, qall, qone, run, to_int, to_num,
                   today_local)
from .ops import clean, default_warehouse

bp = Blueprint('inv', __name__, url_prefix='/api')


def _move(wh, item_id, delta, reason, ref_type=None, ref_id=None, cost=None, note=None):
    run('INSERT OR IGNORE INTO stock(tenant_id,warehouse_id,item_id,qty) VALUES(?,?,?,0)', (T(), wh, item_id))
    run('UPDATE stock SET qty=qty+? WHERE warehouse_id=? AND item_id=?', (delta, wh, item_id))
    if cost is None:
        cost = qone('SELECT avg_cost FROM inventory_items WHERE id=?', (item_id,))['avg_cost']
    run('INSERT INTO stock_moves(tenant_id,warehouse_id,item_id,qty_delta,reason,ref_type,ref_id,unit_cost,note,user_id,created_at) '
        'VALUES(?,?,?,?,?,?,?,?,?,?,?)', (T(), wh, item_id, delta, reason, ref_type, ref_id, cost, note, g.user['id'], now()))


def _wh(wid):
    return own('warehouses', wid, 'المخزن', 'AND active=1')


# ================================================================ warehouses & items
@bp.get('/warehouses')
@need('inventory', 'view')
def wh_list():
    return jsonify({'warehouses': qall('SELECT * FROM warehouses WHERE tenant_id=? AND active=1', (T(),))})


@bp.post('/warehouses')
@need('inventory', 'configure')
def wh_create():
    name = clean(body().get('name'))
    if not name:
        raise ApiError('اسم المخزن مطلوب')
    wid = run('INSERT INTO warehouses(tenant_id,name) VALUES(?,?)', (T(), name)).lastrowid
    audit('warehouse_create', 'warehouse', wid, new={'name': name})
    return jsonify({'id': wid})


@bp.get('/inventory/items')
@need('inventory', 'view')
def items_list():
    rows = qall('SELECT * FROM inventory_items WHERE tenant_id=? AND active=1 ORDER BY name', (T(),))
    tot = {r['item_id']: r['q'] for r in qall('SELECT item_id,SUM(qty) q FROM stock WHERE tenant_id=? GROUP BY item_id', (T(),))}
    exp = {r['item_id']: r['e'] for r in qall('SELECT item_id,MIN(expiry) e FROM stock WHERE tenant_id=? AND expiry IS NOT NULL GROUP BY item_id', (T(),))}
    for r in rows:
        r['qty'] = round(tot.get(r['id'], 0), 3)
        r['expiry'] = exp.get(r['id'])
        r['low'] = r['qty'] <= r['min_stock'] and r['min_stock'] > 0
        r['value'] = int(round(r['qty'] * r['avg_cost'])) if r['qty'] > 0 else 0
        if not has('purchasing', 'view') and not has('reports', 'view'):
            r.pop('avg_cost', None)
            r.pop('value', None)
    return jsonify({'items': rows})


@bp.post('/inventory/items')
@need('inventory', 'create')
def items_create():
    d = body()
    name = clean(d.get('name'))
    if not name:
        raise ApiError('اسم المادة مطلوب')
    factor = to_num(d.get('unit_factor', 1), 'معامل التحويل', 0.0001)
    iid = run('INSERT INTO inventory_items(tenant_id,name,kind,unit,purchase_unit,unit_factor,min_stock) VALUES(?,?,?,?,?,?,?)',
              (T(), name, d.get('kind') if d.get('kind') in ('ingredient', 'product', 'supply') else 'ingredient',
               clean(d.get('unit'), 20) or 'قطعة', clean(d.get('purchase_unit'), 20) or None, factor,
               to_num(d.get('min_stock', 0), 'الحد الأدنى', 0))).lastrowid
    audit('item_create', 'item', iid, new=d)
    return jsonify({'id': iid})


@bp.patch('/inventory/items/<int:iid>')
@need('inventory', 'edit')
def items_update(iid):
    it = own('inventory_items', iid, 'المادة')
    d = body()
    f = {}
    if clean(d.get('name')):
        f['name'] = clean(d['name'])
    if 'min_stock' in d:
        f['min_stock'] = to_num(d['min_stock'], 'الحد الأدنى', 0)
    if 'unit' in d:
        f['unit'] = clean(d['unit'], 20)
    if 'purchase_unit' in d:
        f['purchase_unit'] = clean(d['purchase_unit'], 20) or None
    if 'unit_factor' in d:
        f['unit_factor'] = to_num(d['unit_factor'], 'معامل التحويل', 0.0001)
    if not f:
        raise ApiError('لا تغييرات')
    run('UPDATE inventory_items SET ' + ','.join(f'{k}=?' for k in f) + ' WHERE id=?', (*f.values(), iid))
    audit('item_update', 'item', iid, old={k: it[k] for k in f}, new=f)
    return jsonify({'ok': True})


@bp.delete('/inventory/items/<int:iid>')
@need('inventory', 'edit')
def items_delete(iid):
    it = own('inventory_items', iid, 'المادة')
    if not it.get('active'):
        raise ApiError('المادة محذوفة مسبقاً')
    qty = qone('SELECT COALESCE(SUM(qty),0) qty FROM stock WHERE tenant_id=? AND item_id=?',
               (T(), iid))['qty']
    if abs(qty or 0) > 1e-9:
        raise ApiError('لا يمكن حذف المادة لأن رصيدها بالمخزون غير صفر. صفّر رصيدها أولاً.')
    used_recipe = qone('SELECT 1 FROM recipes WHERE item_id=? LIMIT 1', (iid,))
    used_preparation = qone('SELECT 1 FROM preparation_recipe_items x JOIN preparation_recipes r ON r.id=x.recipe_id '
                            'WHERE r.tenant_id=? AND x.item_id=? LIMIT 1', (T(), iid))
    used_product = qone('SELECT 1 FROM products WHERE tenant_id=? AND item_id=? AND active=1 LIMIT 1', (T(), iid))
    if used_recipe or used_preparation or used_product:
        raise ApiError('لا يمكن حذف المادة لأنها مرتبطة بوصفة أو صنف جاهز. افصل ارتباطها أولاً.')
    run('UPDATE inventory_items SET active=0 WHERE id=? AND tenant_id=?', (iid, T()))
    run('DELETE FROM category_ingredient_templates WHERE tenant_id=? AND item_id=?', (T(), iid))
    audit('item_archive', 'item', iid, old={'name': it['name'], 'active': it['active']},
          new={'active': 0})
    return jsonify({'ok': True, 'archived': True})


@bp.get('/inventory/stock')
@need('inventory', 'view')
def stock_list():
    wid = request.args.get('warehouse_id')
    sql = ('SELECT s.*,i.name,i.unit,i.min_stock,w.name warehouse FROM stock s JOIN inventory_items i ON i.id=s.item_id '
           'JOIN warehouses w ON w.id=s.warehouse_id WHERE s.tenant_id=?')
    args = [T()]
    if wid:
        sql += ' AND s.warehouse_id=?'
        args.append(wid)
    return jsonify({'stock': qall(sql + ' ORDER BY i.name', args)})


@bp.get('/inventory/moves')
@need('inventory', 'view')
def moves_list():
    iid = request.args.get('item_id')
    sql = ('SELECT m.*,i.name item_name,u.full_name user_name FROM stock_moves m JOIN inventory_items i ON i.id=m.item_id '
           'LEFT JOIN users u ON u.id=m.user_id WHERE m.tenant_id=?')
    args = [T()]
    if iid:
        sql += ' AND m.item_id=?'
        args.append(iid)
    return jsonify({'moves': qall(sql + ' ORDER BY m.id DESC LIMIT 300', args)})


@bp.post('/inventory/adjust')
@need('inventory', 'edit')
def adjust():
    """Stocktake: set the counted quantity; the difference is recorded as an adjustment."""
    d = body()
    wh = _wh(d.get('warehouse_id'))
    it = own('inventory_items', d.get('item_id'), 'المادة')
    counted = to_num(d.get('counted'), 'الكمية المعدودة', 0)
    reason = clean(d.get('reason'), 200)
    if not reason:
        raise ApiError('سبب التسوية مطلوب')
    cur = qone('SELECT qty FROM stock WHERE warehouse_id=? AND item_id=?', (wh['id'], it['id']))
    delta = counted - (cur['qty'] if cur else 0)
    if abs(delta) > 1e-9:
        _move(wh['id'], it['id'], delta, 'stocktake', note=reason)
    if d.get('expiry'):
        run('UPDATE stock SET expiry=? WHERE warehouse_id=? AND item_id=?', (clean(d['expiry'], 10), wh['id'], it['id']))
    audit('stock_adjust', 'item', it['id'], old={'qty': cur['qty'] if cur else 0}, new={'qty': counted}, reason=reason)
    return jsonify({'delta': round(delta, 3)})


@bp.post('/inventory/waste')
@need('inventory', 'edit')
def waste():
    d = body()
    wh = _wh(d.get('warehouse_id'))
    it = own('inventory_items', d.get('item_id'), 'المادة')
    q = to_num(d.get('qty'), 'الكمية', 0.0001)
    kind = d.get('kind', 'waste')
    if kind not in ('waste', 'spoilage'):
        raise ApiError('النوع: waste أو spoilage')
    _move(wh['id'], it['id'], -q, kind, note=clean(d.get('note'), 200))
    audit('stock_' + kind, 'item', it['id'], new={'qty': q}, reason=d.get('note'))
    return jsonify({'ok': True})


@bp.post('/inventory/transfer')
@need('inventory', 'edit')
def transfer():
    d = body()
    a, b = _wh(d.get('from_warehouse_id')), _wh(d.get('to_warehouse_id'))
    if a['id'] == b['id']:
        raise ApiError('اختر مخزنين مختلفين')
    it = own('inventory_items', d.get('item_id'), 'المادة')
    q = to_num(d.get('qty'), 'الكمية', 0.0001)
    cur = qone('SELECT qty FROM stock WHERE warehouse_id=? AND item_id=?', (a['id'], it['id']))
    if not cur or cur['qty'] < q:
        raise ApiError('الكمية غير متوفرة في المخزن المصدر')
    _move(a['id'], it['id'], -q, 'transfer_out', note=f'إلى {b["name"]}')
    _move(b['id'], it['id'], q, 'transfer_in', note=f'من {a["name"]}')
    audit('stock_transfer', 'item', it['id'], new={'qty': q, 'from': a['name'], 'to': b['name']})
    return jsonify({'ok': True})


@bp.get('/inventory/alerts')
@need('inventory', 'view')
def alerts():
    items = items_list().get_json()['items']
    soon = (now_dt() + timedelta(days=14)).strftime('%Y-%m-%d')
    return jsonify({'low': [i for i in items if i['low']],
                    'expiring': [i for i in items if i['expiry'] and i['expiry'] <= soon],
                    'negative': [i for i in items if i['qty'] < 0]})


# ================================================================ in-house preparation
@bp.get('/preparations/recipes')
@need('inventory', 'view')
def preparation_recipes_list():
    rows = qall('SELECT r.*,p.name product_name,i.name output_item_name,i.unit output_unit '
                'FROM preparation_recipes r JOIN products p ON p.id=r.product_id '
                'JOIN inventory_items i ON i.id=r.output_item_id '
                'WHERE r.tenant_id=? AND p.active=1 ORDER BY p.name', (T(),))
    for row in rows:
        row['items'] = qall('SELECT x.item_id,x.qty,i.name,i.unit FROM preparation_recipe_items x '
                            'JOIN inventory_items i ON i.id=x.item_id WHERE x.recipe_id=? ORDER BY i.name',
                            (row['id'],))
    return jsonify({'recipes': rows})


@bp.get('/preparations/batches')
@need('inventory', 'view')
def preparation_batches_list():
    rows = qall('SELECT b.*,p.name product_name,w.name warehouse_name,u.full_name user_name '
                'FROM preparation_batches b JOIN products p ON p.id=b.product_id '
                'JOIN warehouses w ON w.id=b.warehouse_id LEFT JOIN users u ON u.id=b.user_id '
                'WHERE b.tenant_id=? ORDER BY b.id DESC LIMIT 100', (T(),))
    return jsonify({'batches': rows})


@bp.post('/preparations/recipes')
@need('inventory', 'edit')
def preparation_recipe_save():
    d = body()
    product = own('products', d.get('product_id'), 'الصنف', 'AND active=1')
    yield_qty = to_num(d.get('yield_qty'), 'عدد الوحدات الناتجة', 0.0001)
    raw_items = d.get('items')
    if not isinstance(raw_items, list) or not raw_items:
        raise ApiError('أضف مادة خام واحدة على الأقل للوصفة')
    combined = {}
    for row in raw_items:
        item = own('inventory_items', row.get('item_id'), 'مادة الوصفة', 'AND active=1')
        qty = to_num(row.get('qty'), 'كمية المادة', 0.0001)
        combined[item['id']] = combined.get(item['id'], 0) + qty
    if product.get('item_id'):
        output = own('inventory_items', product['item_id'], 'مخزون المنتج', 'AND active=1')
        if output['unit'] != 'قطعة':
            raise ApiError('وحدة مخزون المنتج الجاهز يجب أن تكون قطعة')
    else:
        output_name = 'مخزون جاهز - ' + product['name']
        output = qone('SELECT * FROM inventory_items WHERE tenant_id=? AND name=? AND kind=? AND active=1 ORDER BY id LIMIT 1',
                      (T(), output_name, 'product'))
        if not output:
            iid = run('INSERT INTO inventory_items(tenant_id,name,kind,unit) VALUES(?,?,?,?)',
                      (T(), output_name, 'product', 'قطعة')).lastrowid
            output = own('inventory_items', iid, 'مخزون المنتج')
    existing = qone('SELECT id FROM preparation_recipes WHERE tenant_id=? AND product_id=?', (T(), product['id']))
    if existing:
        rid = existing['id']
        run('UPDATE preparation_recipes SET output_item_id=?,yield_qty=?,updated_at=? WHERE id=?',
            (output['id'], yield_qty, now(), rid))
        run('DELETE FROM preparation_recipe_items WHERE recipe_id=?', (rid,))
    else:
        rid = run('INSERT INTO preparation_recipes(tenant_id,product_id,output_item_id,yield_qty,created_at,updated_at) '
                  'VALUES(?,?,?,?,?,?)', (T(), product['id'], output['id'], yield_qty, now(), now())).lastrowid
    for item_id, qty in combined.items():
        run('INSERT INTO preparation_recipe_items(recipe_id,item_id,qty) VALUES(?,?,?)', (rid, item_id, qty))
    run('DELETE FROM recipes WHERE product_id=?', (product['id'],))
    run('UPDATE products SET item_id=? WHERE id=? AND tenant_id=?', (output['id'], product['id'], T()))
    audit('preparation_recipe_save', 'product', product['id'],
          new={'yield_qty': yield_qty, 'output_item_id': output['id'],
               'items': [{'item_id': item_id, 'qty': qty} for item_id, qty in combined.items()]})
    return jsonify({'id': rid, 'output_item_id': output['id']})


@bp.post('/preparations/recipes/<int:pid>/batches')
@need('inventory', 'edit')
def preparation_batch_create(pid):
    product = own('products', pid, 'الصنف', 'AND active=1')
    recipe = qone('SELECT * FROM preparation_recipes WHERE tenant_id=? AND product_id=?', (T(), pid))
    if not recipe:
        raise ApiError('لا توجد وصفة تحضير لهذا الصنف')
    d = body()
    wh = _wh(d.get('warehouse_id') or default_warehouse())
    batches = to_int(d.get('batches'), 'عدد الدفعات', 1)
    ingredients = qall('SELECT x.item_id,x.qty,i.name,i.avg_cost FROM preparation_recipe_items x '
                       'JOIN inventory_items i ON i.id=x.item_id WHERE x.recipe_id=?', (recipe['id'],))
    if not ingredients:
        raise ApiError('الوصفة لا تحتوي مواد خام')
    for row in ingredients:
        required = row['qty'] * batches
        current = qone('SELECT qty FROM stock WHERE warehouse_id=? AND item_id=?', (wh['id'], row['item_id']))
        available = current['qty'] if current else 0
        if available + 1e-9 < required:
            raise ApiError(f"المادة «{row['name']}» غير كافية. المتوفر {available:g} والمطلوب {required:g}")
    produced = recipe['yield_qty'] * batches
    total_cost = sum(row['qty'] * batches * row['avg_cost'] for row in ingredients)
    unit_cost = total_cost / produced if produced else 0
    bid = run('INSERT INTO preparation_batches(tenant_id,product_id,recipe_id,output_item_id,warehouse_id,batch_count,produced_qty,total_cost,unit_cost,user_id,created_at) '
              'VALUES(?,?,?,?,?,?,?,?,?,?,?)',
              (T(), pid, recipe['id'], recipe['output_item_id'], wh['id'], batches, produced, total_cost, unit_cost, g.user['id'], now())).lastrowid
    for row in ingredients:
        _move(wh['id'], row['item_id'], -(row['qty'] * batches), 'production_out',
              'preparation_batch', bid, note='مواد تحضير ' + product['name'])
    old_stock = qone('SELECT COALESCE(SUM(qty),0) qty FROM stock WHERE tenant_id=? AND item_id=?',
                     (T(), recipe['output_item_id']))['qty']
    old_cost = qone('SELECT avg_cost FROM inventory_items WHERE id=? AND tenant_id=?',
                    (recipe['output_item_id'], T()))['avg_cost']
    new_cost = ((old_stock * old_cost) + total_cost) / (old_stock + produced) if old_stock + produced > 0 else unit_cost
    run('UPDATE inventory_items SET avg_cost=? WHERE id=? AND tenant_id=?',
        (new_cost, recipe['output_item_id'], T()))
    _move(wh['id'], recipe['output_item_id'], produced, 'production_in',
          'preparation_batch', bid, cost=unit_cost, note='منتج جاهز من تحضير ' + product['name'])
    audit('preparation_batch_create', 'preparation_batch', bid,
          new={'product_id': pid, 'batches': batches, 'produced_qty': produced, 'total_cost': total_cost})
    return jsonify({'id': bid, 'produced_qty': produced, 'unit_cost': unit_cost})


# ================================================================ suppliers
def supplier_balance(sid):
    owed = qone("SELECT COALESCE(SUM(total),0) s FROM purchases WHERE supplier_id=? AND status!='cancelled'", (sid,))['s']
    paid = qone('SELECT COALESCE(SUM(amount),0) s FROM supplier_payments WHERE supplier_id=?', (sid,))['s']
    return owed - paid


@bp.get('/suppliers')
@need('suppliers', 'view')
def suppliers_list():
    rows = qall('SELECT * FROM suppliers WHERE tenant_id=? AND active=1 ORDER BY name', (T(),))
    for r in rows:
        r['balance'] = supplier_balance(r['id'])
    return jsonify({'suppliers': rows})


@bp.post('/suppliers')
@need('suppliers', 'create')
def suppliers_create():
    d = body()
    name = clean(d.get('name'))
    if not name:
        raise ApiError('اسم المورد مطلوب')
    sid = run('INSERT INTO suppliers(tenant_id,name,phone,notes) VALUES(?,?,?,?)',
              (T(), name, clean(d.get('phone'), 30), clean(d.get('notes'), 300))).lastrowid
    audit('supplier_create', 'supplier', sid, new={'name': name})
    return jsonify({'id': sid})


@bp.get('/suppliers/<int:sid>/statement')
@need('suppliers', 'view')
def supplier_statement(sid):
    s = own('suppliers', sid, 'المورد')
    purchases = qall("SELECT id,invoice_no,purchase_date,status,total FROM purchases WHERE supplier_id=? AND status!='cancelled' ORDER BY id", (sid,))
    pays = qall('SELECT id,amount,method,note,created_at FROM supplier_payments WHERE supplier_id=? ORDER BY id', (sid,))
    return jsonify({'supplier': s, 'purchases': purchases, 'payments': pays, 'balance': supplier_balance(sid)})


@bp.post('/suppliers/<int:sid>/payments')
@need('suppliers', 'edit')
def supplier_pay(sid):
    own('suppliers', sid, 'المورد')
    d = body()
    amt = to_int(d.get('amount'), 'المبلغ', 1)
    pid = None
    if d.get('purchase_id'):
        p = own('purchases', d['purchase_id'], 'الفاتورة')
        if p['supplier_id'] != sid:
            raise ApiError('الفاتورة لمورد آخر')
        if p['paid'] + amt > p['total']:
            raise ApiError('المبلغ يتجاوز المتبقي على الفاتورة')
        run('UPDATE purchases SET paid=paid+? WHERE id=?', (amt, p['id']))
        pid = p['id']
    elif amt > supplier_balance(sid):
        raise ApiError('المبلغ يتجاوز رصيد المورد المستحق')
    rid = run('INSERT INTO supplier_payments(tenant_id,supplier_id,purchase_id,amount,method,note,user_id,created_at) VALUES(?,?,?,?,?,?,?,?)',
              (T(), sid, pid, amt, clean(d.get('method'), 20), clean(d.get('note'), 200), g.user['id'], now())).lastrowid
    audit('supplier_payment', 'supplier', sid, new={'amount': amt, 'purchase_id': pid})
    return jsonify({'id': rid, 'balance': supplier_balance(sid)})


# ================================================================ purchases
@bp.get('/purchases')
@need('purchasing', 'view')
def purchases_list():
    rows = qall('SELECT p.*,s.name supplier_name,w.name warehouse_name FROM purchases p JOIN suppliers s ON s.id=p.supplier_id '
                'JOIN warehouses w ON w.id=p.warehouse_id WHERE p.tenant_id=? ORDER BY p.id DESC LIMIT 200', (T(),))
    for r in rows:
        r['payment_status'] = 'مدفوع' if r['paid'] >= r['total'] else 'مدفوع جزئياً' if r['paid'] else 'غير مدفوع'
        r['remaining'] = r['total'] - r['paid']
    return jsonify({'purchases': rows})


@bp.get('/purchases/<int:pid>')
@need('purchasing', 'view')
def purchase_get(pid):
    p = own('purchases', pid, 'الفاتورة')
    p['items'] = qall('SELECT pi.*,i.name,i.unit,i.purchase_unit FROM purchase_items pi JOIN inventory_items i ON i.id=pi.item_id '
                      'WHERE pi.purchase_id=?', (pid,))
    return jsonify({'purchase': p})


@bp.post('/purchases')
@need('purchasing', 'create')
def purchase_create():
    d = body()
    sup = own('suppliers', d.get('supplier_id'), 'المورد')
    wh = _wh(d.get('warehouse_id') or default_warehouse())
    items = d.get('items')
    if not isinstance(items, list) or not items:
        raise ApiError('أضف بنود الفاتورة')
    disc = to_int(d.get('discount', 0), 'الخصم', 0)
    deliv = to_int(d.get('delivery_cost', 0), 'كلفة التوصيل', 0)
    rows = []
    sub = 0
    for it in items:
        item = own('inventory_items', it.get('item_id'), 'المادة')
        q = to_num(it.get('qty'), 'الكمية', 0.0001)
        pr = to_num(it.get('unit_price'), 'سعر الوحدة', 0)
        rows.append((item['id'], q, pr))
        sub += q * pr
    total = int(round(sub - disc + deliv))
    if total < 0:
        raise ApiError('الإجمالي سالب')
    paid = to_int(d.get('paid', 0), 'المدفوع', 0)
    if paid > total:
        raise ApiError('المدفوع يتجاوز الإجمالي')
    pid = run('INSERT INTO purchases(tenant_id,supplier_id,warehouse_id,invoice_no,purchase_date,discount,delivery_cost,'
              'payment_method,paid,total,note,user_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
              (T(), sup['id'], wh['id'], clean(d.get('invoice_no'), 40), d.get('purchase_date') or today_local(), disc, deliv,
               clean(d.get('payment_method'), 20), paid, total, clean(d.get('note'), 300), g.user['id'], now())).lastrowid
    for item_id, q, pr in rows:
        run('INSERT INTO purchase_items(purchase_id,item_id,qty,unit_price) VALUES(?,?,?,?)', (pid, item_id, q, pr))
    if paid:
        run('INSERT INTO supplier_payments(tenant_id,supplier_id,purchase_id,amount,method,note,user_id,created_at) VALUES(?,?,?,?,?,?,?,?)',
            (T(), sup['id'], pid, paid, clean(d.get('payment_method'), 20), 'دفعة عند الشراء', g.user['id'], now()))
    audit('purchase_create', 'purchase', pid, new={'total': total, 'supplier': sup['name']})
    return jsonify({'id': pid, 'total': total})


@bp.post('/purchases/<int:pid>/receive')
@need('purchasing', 'edit')
def purchase_receive(pid):
    """Stock increases only here, per confirmed received quantity (partial receiving supported)."""
    p = own('purchases', pid, 'الفاتورة')
    if p['status'] in ('received', 'cancelled'):
        raise ApiError('الفاتورة مستلمة بالكامل أو ملغاة')
    d = body()
    lines = d.get('items')
    if not isinstance(lines, list) or not lines:
        raise ApiError('حدد الكميات المستلمة')
    sub = qone('SELECT COALESCE(SUM(qty*unit_price),0) s FROM purchase_items WHERE purchase_id=?', (pid,))['s']
    factor = ((sub - p['discount'] + p['delivery_cost']) / sub) if sub else 1
    for ln in lines:
        pi = qone('SELECT pi.*,i.unit_factor FROM purchase_items pi JOIN inventory_items i ON i.id=pi.item_id '
                  'WHERE pi.id=? AND pi.purchase_id=?', (ln.get('purchase_item_id'), pid))
        if not pi:
            raise ApiError('بند غير موجود', 404)
        q = to_num(ln.get('qty'), 'الكمية المستلمة', 0.0001)
        if pi['received_qty'] + q > pi['qty'] + 1e-9:
            raise ApiError('الكمية المستلمة تتجاوز المطلوبة')
        base_q = q * pi['unit_factor']
        landed_per_base = pi['unit_price'] * factor / pi['unit_factor']
        cur = qone('SELECT COALESCE(SUM(qty),0) q FROM stock WHERE item_id=? AND tenant_id=?', (pi['item_id'], T()))['q']
        item = qone('SELECT avg_cost FROM inventory_items WHERE id=?', (pi['item_id'],))
        onhand = max(cur, 0)
        new_avg = (onhand * item['avg_cost'] + base_q * landed_per_base) / (onhand + base_q) if (onhand + base_q) else landed_per_base
        run('UPDATE inventory_items SET avg_cost=? WHERE id=?', (new_avg, pi['item_id']))
        _move(p['warehouse_id'], pi['item_id'], base_q, 'purchase', 'purchase', pid, cost=landed_per_base)
        if ln.get('expiry'):
            run('UPDATE stock SET expiry=? WHERE warehouse_id=? AND item_id=?', (clean(ln['expiry'], 10), p['warehouse_id'], pi['item_id']))
        run('UPDATE purchase_items SET received_qty=received_qty+? WHERE id=?', (q, pi['id']))
    left = qone('SELECT COUNT(*) c FROM purchase_items WHERE purchase_id=? AND received_qty < qty - 1e-9', (pid,))['c']
    run('UPDATE purchases SET status=? WHERE id=?', ('partial' if left else 'received', pid))
    audit('purchase_receive', 'purchase', pid, new={'lines': len(lines)})
    return jsonify({'status': 'partial' if left else 'received'})


@bp.post('/purchases/<int:pid>/cancel')
@need('purchasing', 'delete')
def purchase_cancel(pid):
    p = own('purchases', pid, 'الفاتورة')
    if qone('SELECT 1 FROM purchase_items WHERE purchase_id=? AND received_qty>0', (pid,)):
        raise ApiError('استُلم جزء من الفاتورة، لا يمكن إلغاؤها')
    run("UPDATE purchases SET status='cancelled' WHERE id=?", (pid,))
    audit('purchase_cancel', 'purchase', pid, reason=body().get('reason'))
    return jsonify({'ok': True})
