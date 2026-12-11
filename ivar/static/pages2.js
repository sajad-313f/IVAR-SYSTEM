'use strict';
/* Inventory, purchasing, suppliers, employees, attendance, payroll, performance, expenses, assets, offers */
const sel = (name, label, options, value, extra = {}) => ({name, label, type: 'select', options, value, ...extra});

/* ---------------- inventory ---------------- */
page('inventory', {title: 'المخزون', icon: '📦', perm: ['inventory', 'view'], async render(root, _a, tab = 'items') {
  const body = h('div', {});
  const [wh, it] = await Promise.all([GET('/api/warehouses'), GET('/api/inventory/items')]);
  const whOpts = wh.warehouses.map(w => [w.id, w.name]), itOpts = it.items.map(i => [i.id, `${i.name} (${i.unit})`]);
  const reload = t => PAGES.inventory.render(root, null, t);
  async function draw() {
    clear(body);
    if (tab === 'items') {
      const cols = [{t: 'المادة', f: r => h('span', {}, r.name, r.low ? badge('منخفض', 'bad') : '', r.qty < 0 ? badge('سالب', 'bad') : '')}, {t: 'الكمية', f: r => num(r.qty, 2) + ' ' + r.unit}, {t: 'الحد الأدنى', f: r => num(r.min_stock, 2)}, {t: 'انتهاء', k: 'expiry'}];
      if (it.items.length && it.items[0].avg_cost !== undefined) cols.push({t: 'متوسط الكلفة', f: r => num(r.avg_cost, 2)}, {t: 'القيمة', f: r => money(r.value)});
      cols.push({t: '', f: r => can('inventory', 'edit') ? h('div', {class: 'row'},
        btn('حد أدنى', () => openForm('الحد الأدنى', [{name: 'min_stock', label: 'الحد الأدنى', type: 'number', value: r.min_stock}], async v => { await PATCH('/api/inventory/items/' + r.id, v); reload('items'); }), 'sm'),
        btn('حذف', async () => {
          if (!confirm('تأكيد حذف المادة «' + r.name + '»؟ ستُخفى من المواد النشطة مع الاحتفاظ بسجل حركاتها.')) return;
          try { await DEL('/api/inventory/items/' + r.id); toast('تم حذف المادة من قائمة المواد النشطة', 'ok'); reload('items'); }
          catch (e) { fail(e); }
        }, 'sm danger')) : ''});
      body.append(h('div', {class: 'card'}, table(cols, it.items, 'لا توجد مواد')));
    } else if (tab === 'stock') {
      const s = (await GET('/api/inventory/stock')).stock;
      body.append(h('div', {class: 'card'}, table([{t: 'المخزن', k: 'warehouse'}, {t: 'المادة', k: 'name'}, {t: 'الكمية', f: r => num(r.qty, 2) + ' ' + r.unit}, {t: 'انتهاء', k: 'expiry'}], s)));
    } else if (tab === 'moves') {
      const m = (await GET('/api/inventory/moves')).moves;
      body.append(h('div', {class: 'card'}, table([{t: 'الوقت', f: r => fdt(r.created_at)}, {t: 'المادة', k: 'item_name'}, {t: 'التغيير', f: r => h('span', {class: 'num'}, num(r.qty_delta, 2))}, {t: 'السبب', k: 'reason'}, {t: 'بواسطة', k: 'user_name'}], m)));
    } else if (tab === 'alerts') {
      const a = await GET('/api/inventory/alerts');
      body.append(h('div', {class: 'card'}, h('h3', {}, 'تحت الحد الأدنى'), table([{t: 'المادة', k: 'name'}, {t: 'الكمية', f: r => num(r.qty, 2)}, {t: 'الحد', f: r => num(r.min_stock, 2)}], a.low, 'لا يوجد')),
        h('div', {class: 'card'}, h('h3', {}, 'تنتهي خلال 14 يوماً'), table([{t: 'المادة', k: 'name'}, {t: 'تاريخ الانتهاء', k: 'expiry'}], a.expiring, 'لا يوجد')));
    } else if (tab === 'preparation') {
      const [recipes, batches, products] = await Promise.all([
        GET('/api/preparations/recipes'), GET('/api/preparations/batches'),
        can('products', 'view') ? GET('/api/products') : Promise.resolve({products: []})
      ]);
      const rawItems = it.items.filter(x => x.kind === 'ingredient' || x.kind === 'supply');
      function recipeForm(existing) {
        if (!products.products.length || !rawItems.length) return toast('تحتاج أصنافاً ومواد خام في المخزون أولاً', 'err');
        const lines = existing ? existing.items.map(x => ({item_id: x.item_id, qty: x.qty})) : [{item_id: rawItems[0].id, qty: 1}];
        const box = h('div', {});
        function drawLines() {
          clear(box).append(h('h3', {}, 'المواد الخام لكل دفعة'), ...lines.map((line, i) => h('div', {class: 'row', style: 'margin:6px 0'},
            h('div', {style: 'flex:2'}, h('select', {onchange: e => line.item_id = Number(e.target.value)},
              rawItems.map(x => h('option', {value: x.id, selected: x.id === line.item_id}, x.name + ' (' + x.unit + ')')))),
            h('div', {style: 'flex:1'}, h('input', {type: 'number', min: '0.0001', step: 'any', value: line.qty, dir: 'ltr',
              oninput: e => line.qty = Number(e.target.value)})),
            btn('حذف', () => { lines.splice(i, 1); drawLines(); }, 'sm'))),
            btn('+ مادة خام', () => { lines.push({item_id: rawItems[0].id, qty: 1}); drawLines(); }, 'sm'));
        }
        drawLines();
        const fields = [
          sel('product_id', 'الصنف الجاهز للبيع', products.products.map(x => [x.id, x.name]), existing ? existing.product_id : products.products[0].id),
          {name: 'yield_qty', label: 'عدد القطع الناتجة من دفعة واحدة', type: 'number', required: true, value: existing ? existing.yield_qty : 10}
        ];
        const m = openForm(existing ? 'تعديل وصفة التحضير' : 'وصفة تحضير جديدة', fields, async v => {
          v.product_id = Number(v.product_id); v.yield_qty = Number(v.yield_qty);
          v.items = lines.filter(x => x.qty > 0).map(x => ({item_id: x.item_id, qty: x.qty}));
          await POST('/api/preparations/recipes', v);
          toast('تم حفظ وصفة التحضير', 'ok'); reload('preparation');
        });
        m.el.querySelector('form').insertBefore(box, m.el.querySelector('form button[type=submit]'));
      }
      function prepareBatch(recipe) {
        openForm('تحضير دفعة — ' + recipe.product_name, [
          sel('warehouse_id', 'المخزن', whOpts, whOpts.length ? whOpts[0][0] : ''),
          {name: 'batches', label: 'عدد الدفعات', type: 'number', required: true, value: 1}
        ], async v => {
          const result = await POST('/api/preparations/recipes/' + recipe.product_id + '/batches',
            {warehouse_id: Number(v.warehouse_id), batches: Number(v.batches)});
          toast('تم التحضير وإضافة ' + num(result.produced_qty, 2) + ' قطعة للمخزون الجاهز', 'ok');
          reload('preparation');
        });
      }
      body.append(h('div', {class: 'card'}, h('div', {class: 'row sb'}, h('h3', {}, 'وصفات التحضير'),
        can('inventory', 'edit') && can('products', 'view') ? btn('+ وصفة تحضير', () => recipeForm(null), 'sm pri') : null),
        table([{t: 'الصنف', k: 'product_name'}, {t: 'الناتج/دفعة', f: r => num(r.yield_qty, 2) + ' قطعة'},
          {t: 'المواد الخام', f: r => r.items.map(x => x.name + ' × ' + num(x.qty, 2) + ' ' + x.unit).join('، ')},
          {t: 'مخزون المنتج الجاهز', k: 'output_item_name'},
          {t: '', f: r => h('div', {class: 'row'},
            can('inventory', 'edit') ? btn('تحضير دفعة', () => prepareBatch(r), 'sm ok') : null,
            can('inventory', 'edit') && can('products', 'view') ? btn('تعديل', () => recipeForm(r), 'sm') : null)}],
        recipes.recipes, 'لا توجد وصفات تحضير بعد.')));
      body.append(h('div', {class: 'card'}, h('h3', {}, 'سجل التحضير'), table([
        {t: 'التاريخ', f: r => fdt(r.created_at)}, {t: 'الصنف', k: 'product_name'}, {t: 'الدفعات', k: 'batch_count'},
        {t: 'الناتج', f: r => num(r.produced_qty, 2) + ' قطعة'}, {t: 'المخزن', k: 'warehouse_name'}, {t: 'بواسطة', k: 'user_name'}
      ], batches.batches, 'لا توجد عمليات تحضير بعد.')));
    }
  }
  const ops = [];
  if (can('inventory', 'create')) ops.push(btn('+ مادة', () => openForm('مادة جديدة', [{name: 'name', label: 'الاسم', required: true}, {name: 'unit', label: 'وحدة الاستهلاك', type: 'select', options: [['ملم', 'ملم'], ['غرام', 'غرام'], ['قطعة', 'قطعة']], value: 'قطعة'},
    {name: 'purchase_unit', label: 'وحدة الشراء (لتر، كرتونة)'}, {name: 'unit_factor', label: 'كم وحدة استهلاك في وحدة الشراء', type: 'number', value: 1}, {name: 'min_stock', label: 'الحد الأدنى', type: 'number', value: 0},
    sel('kind', 'النوع', [['ingredient', 'مكوّن'], ['product', 'منتج جاهز'], ['supply', 'مستلزمات']])], async v => { await POST('/api/inventory/items', v); reload('items'); }), 'sm pri'));
  if (can('inventory', 'edit')) ops.push(
    btn('جرد/تسوية', () => openForm('جرد وتسوية', [sel('warehouse_id', 'المخزن', whOpts), sel('item_id', 'المادة', itOpts), {name: 'counted', label: 'الكمية المعدودة فعلياً', type: 'number', required: true}, {name: 'expiry', label: 'تاريخ الانتهاء', type: 'date'}, {name: 'reason', label: 'السبب', required: true}],
      async v => { const r = await POST('/api/inventory/adjust', v); toast('الفرق: ' + r.delta, 'ok'); reload('items'); }), 'sm'),
    btn('هدر/تلف', () => openForm('تسجيل هدر', [sel('warehouse_id', 'المخزن', whOpts), sel('item_id', 'المادة', itOpts), {name: 'qty', label: 'الكمية', type: 'number', required: true}, sel('kind', 'النوع', [['waste', 'هدر'], ['spoilage', 'تلف/انتهاء']]), {name: 'note', label: 'ملاحظة'}],
      async v => { await POST('/api/inventory/waste', v); reload('items'); }), 'sm'),
    btn('تحويل بين مخازن', () => openForm('تحويل', [sel('from_warehouse_id', 'من', whOpts), sel('to_warehouse_id', 'إلى', whOpts), sel('item_id', 'المادة', itOpts), {name: 'qty', label: 'الكمية', type: 'number', required: true}],
      async v => { await POST('/api/inventory/transfer', v); reload('stock'); }), 'sm'));
  if (can('inventory', 'configure')) ops.push(btn('+ مخزن', () => openForm('مخزن جديد', [{name: 'name', label: 'الاسم', required: true}], async v => { await POST('/api/warehouses', v); reload('items'); }), 'sm'));
  clear(root).append(h('h1', {}, 'المخزون'), h('div', {class: 'row'}, ops), h('div', {style: 'height:8px'}),
    tabs([['items', 'المواد'], ['stock', 'حسب المخزن'], ['moves', 'الحركات'], ['alerts', 'التنبيهات'], ['preparation', 'الوصفات والتحضير']], tab, reload), body);
  await draw();
}});

/* ---------------- purchasing + suppliers ---------------- */
page('purchasing', {title: 'المشتريات والموردون', icon: '🚚', perm: ['purchasing', 'view'], async render(root, _a, tab = 'purchases') {
  const body = h('div', {}), reload = t => PAGES.purchasing.render(root, null, t);
  if (tab === 'suppliers' && !can('suppliers', 'view')) tab = 'purchases';
  const sup = can('suppliers', 'view') ? (await GET('/api/suppliers')).suppliers : [];
  async function draw() {
    clear(body);
    if (tab === 'purchases') {
      const p = (await GET('/api/purchases')).purchases;
      body.append(h('div', {class: 'card'}, table([{t: 'الفاتورة', f: r => r.invoice_no || '#' + r.id}, {t: 'المورد', k: 'supplier_name'}, {t: 'التاريخ', k: 'purchase_date'}, {t: 'الإجمالي', f: r => money(r.total)}, {t: 'المتبقي', f: r => money(r.remaining)},
        {t: 'الاستلام', f: r => badge({ordered: 'بانتظار الاستلام', partial: 'جزئي', received: 'مستلمة', cancelled: 'ملغاة'}[r.status], r.status === 'received' ? 'ok' : r.status === 'cancelled' ? 'bad' : 'warn')},
        {t: '', f: r => r.status === 'ordered' || r.status === 'partial' ? (can('purchasing', 'edit') ? btn('استلام', () => receive(r.id), 'sm ok') : '') : ''}], p, 'لا توجد مشتريات')));
    } else {
      body.append(h('div', {class: 'card'}, table([{t: 'المورد', f: r => h('a', {style: 'color:var(--acc2);cursor:pointer', onclick: () => statement(r.id)}, r.name)}, {t: 'الهاتف', f: r => h('span', {class: 'num'}, r.phone || '')}, {t: 'المستحق عليك', f: r => money(r.balance)}], sup, 'لا يوجد موردون')));
    }
  }
  async function statement(id) {
    const s = await GET(`/api/suppliers/${id}/statement`);
    const m = modal('كشف حساب: ' + s.supplier.name, h('div', {}, h('div', {class: 'stat'}, h('small', {}, 'الرصيد المستحق'), h('b', {}, money(s.balance))),
      h('h3', {}, 'الفواتير'), table([{t: 'الفاتورة', f: r => r.invoice_no || '#' + r.id}, {t: 'التاريخ', k: 'purchase_date'}, {t: 'الإجمالي', f: r => money(r.total)}], s.purchases),
      h('h3', {}, 'الدفعات'), table([{t: 'التاريخ', f: r => fdt(r.created_at)}, {t: 'المبلغ', f: r => money(r.amount)}, {t: 'الطريقة', k: 'method'}], s.payments),
      can('suppliers', 'edit') ? btn('تسجيل دفعة', () => openForm('دفعة للمورد', [{name: 'amount', label: 'المبلغ', type: 'number', required: true}, {name: 'method', label: 'الطريقة'}, {name: 'note', label: 'ملاحظة'}], async v => { await POST(`/api/suppliers/${id}/payments`, v); m.close(); reload('suppliers'); }), 'pri block') : null));
  }
  async function receive(id) {
    const p = (await GET('/api/purchases/' + id)).purchase;
    const inputs = p.items.map(i => ({i, el: h('input', {type: 'number', dir: 'ltr', value: Math.max(0, i.qty - i.received_qty)})}));
    const exp = h('input', {type: 'date', dir: 'ltr'});
    const m = modal('استلام الفاتورة ' + (p.invoice_no || '#' + p.id), h('div', {}, h('p', {class: 'muted small'}, 'يزيد المخزون فقط بما تؤكد استلامه هنا. يمكن الاستلام على دفعات.'),
      ...inputs.map(({i, el}) => h('div', {}, h('label', {}, `${i.name} — المطلوب ${num(i.qty, 2)} ${i.purchase_unit || i.unit} (استُلم ${num(i.received_qty, 2)})`), el)), h('label', {}, 'تاريخ الانتهاء (اختياري)'), exp,
      btn('تأكيد الاستلام', async () => { const r = await act(() => POST(`/api/purchases/${id}/receive`, {items: inputs.filter(x => Number(x.el.value) > 0).map(x => ({purchase_item_id: x.i.id, qty: Number(x.el.value), expiry: exp.value || undefined}))}), 'تم الاستلام'); if (r) { m.close(); reload('purchases'); } }, 'ok block')));
  }
  async function newPurchase() {
    const [wh, it] = await Promise.all([GET('/api/warehouses'), GET('/api/inventory/items')]);
    if (!sup.length || !it.items.length) return toast('أضف مورداً ومواد مخزون أولاً', 'err');
    const lines = [{item_id: it.items[0].id, qty: 1, unit_price: 0}], box = h('div', {});
    const head = [sel('supplier_id', 'المورد', sup.map(s => [s.id, s.name])), sel('warehouse_id', 'المخزن', wh.warehouses.map(w => [w.id, w.name])), {name: 'invoice_no', label: 'رقم فاتورة المورد'}, {name: 'discount', label: 'الخصم', type: 'number', value: 0}, {name: 'delivery_cost', label: 'كلفة التوصيل', type: 'number', value: 0}, {name: 'paid', label: 'المدفوع الآن', type: 'number', value: 0}, {name: 'payment_method', label: 'طريقة الدفع'}];
    function drawLines() { clear(box).append(h('h3', {}, 'البنود'), ...lines.map((l, i) => h('div', {class: 'row', style: 'margin-bottom:6px'}, h('div', {style: 'flex:2'}, h('select', {onchange: e => l.item_id = Number(e.target.value)}, it.items.map(x => h('option', {value: x.id, selected: x.id === l.item_id}, `${x.name} (${x.purchase_unit || x.unit})`)))),
      h('div', {style: 'flex:1'}, h('input', {type: 'number', placeholder: 'الكمية', value: l.qty, dir: 'ltr', oninput: e => l.qty = Number(e.target.value)})), h('div', {style: 'flex:1'}, h('input', {type: 'number', placeholder: 'السعر', value: l.unit_price, dir: 'ltr', oninput: e => l.unit_price = Number(e.target.value)})), btn('✕', () => { lines.splice(i, 1); drawLines(); }, 'sm'))), btn('+ بند', () => { lines.push({item_id: it.items[0].id, qty: 1, unit_price: 0}); drawLines(); }, 'sm')); }
    drawLines();
    const m = openForm('فاتورة شراء', head, async v => { v.items = lines; await POST('/api/purchases', v); toast('سُجّلت الفاتورة. المخزون يزيد عند الاستلام.', 'ok'); reload('purchases'); });
    m.el.querySelector('form').insertBefore(box, m.el.querySelector('form button[type=submit]'));
  }
  clear(root).append(h('div', {class: 'row sb'}, h('h1', {}, 'المشتريات'), h('div', {class: 'row'}, can('purchasing', 'create') && can('suppliers', 'view') ? btn('+ فاتورة شراء', newPurchase, 'sm pri') : '',
    can('suppliers', 'create') ? btn('+ مورد', () => openForm('مورد جديد', [{name: 'name', label: 'الاسم', required: true}, {name: 'phone', label: 'الهاتف'}, {name: 'notes', label: 'ملاحظات'}], async v => { await POST('/api/suppliers', v); reload('suppliers'); }), 'sm') : '')),
    tabs([['purchases', 'الفواتير'], ...(can('suppliers', 'view') ? [['suppliers', 'الموردون']] : [])], tab, reload), body);
  await draw();
}});

/* ---------------- employees ---------------- */
page('employees', {title: 'الموظفون', icon: '🧑‍💼', perm: ['employees', 'view'], async render(root) {
  const all = h('input', {type: 'checkbox', style: 'width:22px;min-height:22px'}), list = h('div', {class: 'card'});
  async function load() {
    const e = (await GET('/api/employees' + (all.checked ? '?all=1' : ''))).employees;
    const showSal = e.length && e[0].base_salary !== undefined;
    const cols = [{t: 'الاسم', f: r => h('a', {style: 'color:var(--acc2);cursor:pointer', onclick: () => detail(r.id)}, r.full_name)}, {t: 'نوع الحساب', f: r => r.account_type === 'cashier' ? badge('كاشير', 'warn') : r.account_type === 'employee' ? badge('موظف', 'ok') : '—'}, {t: 'المنصب', k: 'job_title'}, {t: 'الحالة', f: r => badge(r.status_label, r.status === 'active' ? 'ok' : r.status === 'terminated' ? 'bad' : 'warn')}, {t: 'دخول', f: r => r.has_login ? '✓' : '—'}];
    if (showSal) cols.splice(2, 0, {t: 'الراتب', f: r => money(r.base_salary)});
    clear(list).append(table(cols, e, 'لا يوجد موظفون'));
  }
  async function detail(id) {
    const e = (await GET('/api/employees/' + id)).employee;
    const body = h('div', {}, h('p', {class: 'muted'}, `${e.job_title || ''} • ${e.department || ''} • ${e.phone || ''}`),
      h('h3', {}, 'فترات العمل'), table([{t: 'التعيين', k: 'hired_on'}, {t: 'المباشرة', k: 'started_on'}, {t: 'آخر يوم', k: 'last_day'}, {t: 'السبب', k: 'end_reason'}], e.periods),
      h('h3', {}, 'المستندات'), table([{t: 'النوع', k: 'kind'}, {t: 'الملف', k: 'filename'}, {t: '', f: d => h('div', {class: 'row'}, btn('تنزيل', () => download('/api/documents/' + d.id), 'sm'), can('employees', 'edit') && !d.archived ? btn('أرشفة', async () => { await act(() => POST(`/api/documents/${d.id}/archive`)); detail(id); }, 'sm') : '')}], e.documents.filter(d => !d.archived), 'لا مستندات'));
    const m = modal(e.full_name, body);
    if (e.user_id && ['owner', 'developer_super_admin'].includes(state.user.role)) {
      body.append(btn('تغيير كلمة مرور الموظف', () => openForm('تعيين كلمة مرور جديدة — ' + e.full_name, [{name: 'password', label: 'كلمة المرور الجديدة الدائمة', type: 'password', required: true}], async v => {
        await POST('/api/users/' + e.user_id + '/reset-password', v);
        toast('تم تغيير كلمة المرور وإلغاء الجلسات القديمة', 'ok');
        m.close();
      }), 'block'));
    }
    if (can('employees', 'edit')) {
      const file = h('input', {type: 'file', accept: '.pdf,.doc,.docx,.jpg,.jpeg,.png'}), kind = h('select', {}, [['cv', 'CV'], ['contract', 'عقد'], ['certificate', 'شهادة'], ['warning', 'إنذار'], ['leave', 'إجازة'], ['termination', 'إنهاء'], ['support', 'داعم'], ['other', 'أخرى']].map(([v, l]) => h('option', {value: v}, l)));
      body.append(h('h3', {}, 'رفع مستند'), kind, file, btn('رفع', async () => { if (!file.files[0]) return toast('اختر ملفاً', 'err'); const fd = new FormData(); fd.append('file', file.files[0]); fd.append('kind', kind.value); if (await act(() => POST('/api/employees/' + id + '/documents', fd), 'تم الرفع')) { m.close(); detail(id); } }, 'block'));
      body.append(h('hr'), h('div', {class: 'row'}, ['active', 'suspended', 'hidden', 'archived'].map(s => e.status !== s && e.status !== 'terminated' ? btn({active: 'تنشيط', suspended: 'إيقاف مؤقت', hidden: 'إخفاء', archived: 'أرشفة'}[s], async () => { await act(() => PATCH('/api/employees/' + id, {status: s}), 'تم'); m.close(); load(); }, 'sm') : '')));
    }
    if (state.user.role === 'owner' || state.user.role === 'developer_super_admin') body.append(h('hr'), btn('🗑 حذف نهائي', () => delEmployee(e, m), 'bad block'), h('div', {class: 'small muted', style: 'margin-top:6px'}, 'يُمسح كل شي عنه (الهاتف والعنوان والملفات وحساب الدخول). يبقى اسمه فقط بالفواتير والحضور القديمة.'));
    if (can('employees', 'manage')) body.append(e.status === 'terminated' ? btn('إعادة تعيين', async () => { await act(() => POST(`/api/employees/${id}/rehire`), 'أُعيد التعيين'); m.close(); load(); }, 'ok block')
      : btn('إنهاء العمل', () => openForm('إنهاء العمل', [{name: 'reason', label: 'السبب', required: true}, {name: 'last_day', label: 'آخر يوم عمل', type: 'date', value: today()}], async v => { await POST(`/api/employees/${id}/terminate`, v); m.close(); load(); }), 'bad block'));
  }
  function delEmployee(e, m) {
    openForm(`حذف «${e.full_name}» نهائياً`, [{name: 'password', label: 'كلمة مرورك أنت (المالك)', type: 'password', required: true, hint: 'ما يمكن التراجع عن الحذف.'}, {name: 'reason', label: 'السبب (اختياري)'}],
      async v => { await POST(`/api/employees/${e.id}/delete`, v); toast('تم حذف الموظف', 'ok'); m.close(); load(); }, 'حذف نهائي');
  }
  all.addEventListener('change', load);
  clear(root).append(h('div', {class: 'row sb'}, h('h1', {}, 'الموظفون'), can('employees', 'create') ? btn('+ موظف / كاشير', () => openForm('إضافة حساب موظف أو كاشير', [sel('account_type', 'نوع الحساب والصلاحيات', [['employee', 'موظف — إضافة الطلبات للطاولات فقط'], ['cashier', 'كاشير — الطلبات + قبض الحساب وإغلاق الطاولات']], 'employee'), {name: 'full_name', label: 'الاسم', required: true}, {name: 'phone', label: 'الهاتف'}, {name: 'job_title', label: 'المسمى الوظيفي (للتعريف فقط)'}, {name: 'department', label: 'القسم (لا يغيّر الصلاحيات)'},
    ...(can('payroll', 'edit') ? [{name: 'base_salary', label: 'الراتب الأساسي', type: 'number'}] : []), {name: 'contract_type', label: 'نوع العقد'}, {name: 'address', label: 'العنوان (اختياري)'}, {name: 'password', label: 'كلمة المرور الدائمة للحساب', type: 'password', required: true}],
    async v => { const r = await POST('/api/employees', v); toast((r.account_type === 'cashier' ? 'تم إنشاء حساب الكاشير' : 'تم إنشاء حساب الموظف') + ' بكلمة مرور دائمة. الصلاحيات تطبق تلقائياً حسب نوع الحساب.', 'ok'); load(); }), 'sm pri') : null),
    h('label', {class: 'row'}, all, ' إظهار المخفي والمؤرشف'), list);
  await load();
}});

/* ---------------- attendance (self-service + admin) ---------------- */
page('attendance', {title: 'الحضور', icon: '⏱', perm: null, async render(root) {
  const me = await GET('/api/me/attendance'), out = [h('h1', {}, 'الحضور')];
  if (me.linked) {
    const t = me.today;
    out.push(h('div', {class: 'card'}, h('h3', {}, 'حضورك اليوم'), t ? h('p', {}, `دخول ${ftime(t.check_in)}${t.check_out ? ' — خروج ' + ftime(t.check_out) : ''} • تأخير ${t.late_minutes} د • إضافي ${t.overtime_minutes} د`) : h('p', {class: 'muted'}, 'لم تسجّل حضورك بعد'),
      h('div', {class: 'row'}, !t ? btn('تسجيل حضور', async () => { const r = await act(() => POST('/api/me/checkin')); if (r) { toast(r.late_minutes ? `تأخير ${r.late_minutes} دقيقة` : 'تم', 'ok'); PAGES.attendance.render(root); } }, 'ok sp') : '',
        t && !t.check_out ? [btn(t.break_start ? 'إنهاء الاستراحة' : 'استراحة', async () => { await act(() => POST('/api/me/break')); PAGES.attendance.render(root); }, 'sp'), btn('تسجيل انصراف', async () => { await act(() => POST('/api/me/checkout'), 'تم الانصراف'); PAGES.attendance.render(root); }, 'bad sp')] : '')),
      h('div', {class: 'card'}, h('h3', {}, 'سجلك'), table([{t: 'اليوم', k: 'work_date'}, {t: 'النوع', f: r => ({present: 'حاضر', absent: 'غياب', leave: 'إجازة'}[r.kind])}, {t: 'دخول', f: r => ftime(r.check_in)}, {t: 'خروج', f: r => ftime(r.check_out)}, {t: 'تأخير', k: 'late_minutes'}], me.history)));
  } else out.push(h('div', {class: 'note'}, 'حسابك غير مرتبط بسجل موظف، لذلك لا يوجد تسجيل حضور شخصي.'));
  if (can('attendance', 'view')) {
    const month = today().slice(0, 7), s = (await GET('/api/attendance/summary?month=' + month)).summary;
    out.push(h('div', {class: 'card'}, h('h3', {}, 'ملخص الشهر ' + month), table([{t: 'الموظف', k: 'full_name'}, {t: 'حضور', k: 'present'}, {t: 'غياب', k: 'absent'}, {t: 'إجازة', k: 'leave'}, {t: 'تأخير (د)', k: 'late'}, {t: 'إضافي (د)', k: 'overtime'}], s),
      can('attendance', 'create') ? btn('تسجيل غياب/إجازة', async () => { const e = (await GET('/api/employees')).employees; openForm('تسجيل يدوي', [sel('employee_id', 'الموظف', e.map(x => [x.id, x.full_name])), sel('kind', 'النوع', [['absent', 'غياب'], ['leave', 'إجازة']]), {name: 'work_date', label: 'التاريخ', type: 'date', value: today()}, {name: 'note', label: 'ملاحظة'}], async v => { await POST('/api/attendance', v); PAGES.attendance.render(root); }); }, 'sm') : ''));
  }
  clear(root).append(...out);
}});

/* ---------------- payroll ---------------- */
page('payroll', {title: 'الرواتب', icon: '💰', perm: ['payroll', 'view'], async render(root, _a, month = today().slice(0, 7)) {
  const d = await GET('/api/payroll?month=' + month), emps = (await GET('/api/employees')).employees;
  const eo = emps.map(e => [e.id, e.full_name]);
  const mi = h('input', {type: 'month', value: month, dir: 'ltr', onchange: e => PAGES.payroll.render(root, null, e.target.value)});
  clear(root).append(h('h1', {}, 'الرواتب'), mi, h('div', {style: 'height:8px'}), h('div', {class: 'row'},
    can('payroll', 'create') ? [btn('احتساب الرواتب', async () => { const r = await act(() => POST('/api/payroll/generate', {month})); if (r) { toast(`احتُسب ${r.generated}`, 'ok'); PAGES.payroll.render(root, null, month); } }, 'sm pri'),
      btn('+ مكافأة/خصم/سلفة', () => openForm('تسوية راتب', [sel('employee_id', 'الموظف', eo), sel('kind', 'النوع', [['bonus', 'مكافأة'], ['deduction', 'خصم'], ['advance', 'سلفة']]), {name: 'amount', label: 'المبلغ', type: 'number', required: true}, {name: 'note', label: 'ملاحظة'}],
        async v => { v.month = month; await POST('/api/payroll/adjustments', v); toast('سُجّلت. أعد احتساب الرواتب.', 'ok'); PAGES.payroll.render(root, null, month); }), 'sm')] : '',
    can('payroll', 'export') ? btn('تصدير Excel', () => download(`/api/export/payroll?format=xlsx&from=${month}-01&to=${month}-28`), 'sm') : ''),
    h('div', {class: 'card'}, table([{t: 'الموظف', k: 'full_name'}, {t: 'الأساسي', f: r => money(r.base)}, {t: 'مكافآت', f: r => money(r.bonus)}, {t: 'إضافي', f: r => money(r.overtime)}, {t: 'خصومات', f: r => money(r.deductions)}, {t: 'سلف', f: r => money(r.advances)}, {t: 'الصافي', f: r => h('b', {}, money(r.net))},
      {t: '', f: r => r.status === 'paid' ? badge('مدفوع', 'ok') : (can('payroll', 'approve') ? btn('تسجيل الدفع', () => confirmBox(`تسجيل دفع ${money(r.net)} لـ ${r.full_name}؟`, async () => { await act(() => POST(`/api/payroll/${r.id}/pay`), 'تم'); PAGES.payroll.render(root, null, month); }, 'دفع', false), 'sm ok') : badge('مسودة'))}], d.payroll, 'اضغط "احتساب الرواتب"')),
    d.adjustments.length ? h('div', {class: 'card'}, h('h3', {}, 'التسويات'), table([{t: 'الموظف', k: 'full_name'}, {t: 'النوع', f: r => ({bonus: 'مكافأة', deduction: 'خصم', advance: 'سلفة'}[r.kind])}, {t: 'المبلغ', f: r => money(r.amount)}, {t: 'ملاحظة', k: 'note'}], d.adjustments)) : '');
}});

/* ---------------- performance ---------------- */
page('performance', {title: 'أداء الموظفين', icon: '🏆', perm: ['reports', 'view'], async render(root, _a, p = {period: 'monthly', by: 'overall'}) {
  const d = await GET(`/api/performance?period=${p.period}&by=${p.by}`);
  const per = [['daily', 'يومي'], ['weekly', 'أسبوعي'], ['monthly', 'شهري'], ['quarterly', 'ربع سنوي'], ['yearly', 'سنوي']];
  const by = [['overall', 'الأداء العام'], ['sales', 'المبيعات'], ['profit', 'الربح'], ['customers', 'جذب الزبائن'], ['sessions', 'الجلسات'], ['gaming_hours', 'ساعات اللعب'], ['extensions', 'التمديدات'], ['additional_sales', 'المبيعات الإضافية'], ['satisfaction', 'رضا الزبائن'], ['attendance', 'الحضور']];
  clear(root).append(h('h1', {}, 'أداء الموظفين'), tabs(per, p.period, k => PAGES.performance.render(root, null, {...p, period: k})),
    h('select', {onchange: e => PAGES.performance.render(root, null, {...p, by: e.target.value})}, by.map(([k, l]) => h('option', {value: k, selected: k === p.by}, 'الترتيب حسب: ' + l))),
    h('p', {class: 'muted small'}, `${d.from} → ${d.to}`), h('div', {class: 'note'}, d.note),
    h('div', {class: 'card'}, table([{t: '#', k: 'rank'}, {t: 'الموظف', k: 'name'}, {t: 'الدرجة', f: r => h('b', {}, r.score)}, {t: 'المبيعات', f: r => money(r.sales)}, {t: 'الربح', f: r => money(r.profit)}, {t: 'فواتير', k: 'invoices'}, {t: 'جلسات', k: 'sessions'}, {t: 'ساعات لعب', k: 'gaming_hours'}, {t: 'عملاء جدد', k: 'new_customers'},
      {t: 'حضور', f: r => r.attendance_score ?? '—'}, {t: 'ساعات عمل', f: r => r.normalized_by_hours ? r.worked_hours : 'لا بيانات حضور'},
      {t: '', f: r => can('payroll', 'approve') ? btn('مكافأة', () => openForm('مكافأة أداء (تُسجَّل بعد موافقتك)', [{name: 'amount', label: 'المبلغ', type: 'number', required: true}, {name: 'note', label: 'ملاحظة'}], async v => { v.employee_id = r.employee_id; v.month = d.to.slice(0, 7); await POST('/api/performance/bonus', v); toast('أُضيفت للراتب', 'ok'); }), 'sm') : ''}], d.rows, 'لا توجد بيانات')),
    can('employees', 'manage') ? btn('إدخال تقييم رضا/جودة', async () => { const e = (await GET('/api/employees')).employees; openForm('تقييم شهري (0-10)', [sel('employee_id', 'الموظف', e.map(x => [x.id, x.full_name])), {name: 'month', label: 'الشهر', type: 'month', value: today().slice(0, 7), required: true}, {name: 'satisfaction', label: 'رضا الزبائن', type: 'number'}, {name: 'quality', label: 'جودة العمل', type: 'number'}], async v => { await POST('/api/ratings', v); toast('تم', 'ok'); }); }, 'block') : '');
}});

/* ---------------- expenses ---------------- */
page('expenses', {title: 'المصاريف', icon: '💸', perm: ['expenses', 'view'], async render(root, _a, r = [today().slice(0, 7) + '-01', today()]) {
  const d = (await GET(`/api/expenses?from=${r[0]}&to=${r[1]}`)).expenses;
  const total = d.filter(x => x.kind === 'operating').reduce((s, x) => s + x.amount, 0);
  clear(root).append(h('div', {class: 'row sb'}, h('h1', {}, 'المصاريف'), can('expenses', 'create') ? btn('+ مصروف', () => openForm('مصروف جديد', [{name: 'category', label: 'التصنيف (كهرباء، إيجار...)', required: true}, {name: 'amount', label: 'المبلغ', type: 'number', required: true}, {name: 'spent_on', label: 'التاريخ', type: 'date', value: today()},
    sel('kind', 'النوع', [['operating', 'تشغيلي (يدخل في الربح)'], ['asset', 'شراء أصل (لا يدخل في الربح التشغيلي)']]), {name: 'note', label: 'ملاحظة'}], async v => { await POST('/api/expenses', v); PAGES.expenses.render(root, null, r); }), 'sm pri') : null),
    rangePicker(r[0], r[1], (a, b) => PAGES.expenses.render(root, null, [a, b])), h('div', {class: 'stat', style: 'margin:10px 0'}, h('small', {}, 'مجموع المصاريف التشغيلية'), h('b', {}, money(total))),
    h('div', {class: 'card'}, table([{t: 'التاريخ', k: 'spent_on'}, {t: 'التصنيف', k: 'category'}, {t: 'المبلغ', f: x => money(x.amount)}, {t: 'النوع', f: x => x.kind === 'asset' ? badge('أصل', 'warn') : 'تشغيلي'}, {t: 'ملاحظة', k: 'note'},
      {t: '', f: x => can('expenses', 'delete') ? btn('حذف', () => confirmBox('حذف المصروف؟ سيُسجَّل في سجل التدقيق.', async () => { await act(() => DEL('/api/expenses/' + x.id)); PAGES.expenses.render(root, null, r); }), 'sm') : ''}], d)),
    can('expenses', 'export') ? btn('تصدير Excel', () => download(`/api/export/expenses?format=xlsx&from=${r[0]}&to=${r[1]}`), 'sm') : '');
}});

/* ---------------- assets & maintenance ---------------- */
page('assets', {title: 'الأصول والصيانة', icon: '🛠', perm: ['assets', 'view'], async render(root) {
  const [a, m, dv] = await Promise.all([GET('/api/assets'), GET('/api/maintenance-log'), can('devices', 'view') ? GET('/api/devices') : {devices: []}]);
  const ST = {working: ['يعمل', 'ok'], broken: ['معطّل', 'bad'], maintenance: ['صيانة', 'warn']};
  clear(root).append(h('div', {class: 'row sb'}, h('h1', {}, 'الأصول والصيانة'), can('assets', 'create') ? btn('+ أصل', () => openForm('أصل جديد', [{name: 'name', label: 'الاسم', required: true}, {name: 'kind', label: 'النوع (شاشة، راوتر، ...)'}, {name: 'purchase_cost', label: 'كلفة الشراء', type: 'number'}, {name: 'warranty_until', label: 'نهاية الضمان', type: 'date'},
    sel('device_id', 'ربط بجهاز في الصالة (اختياري)', [['', 'بدون'], ...dv.devices.map(d => [d.id, d.name])])], async v => { await POST('/api/assets', v); PAGES.assets.render(root); }), 'sm pri') : null),
    h('div', {class: 'card'}, table([{t: 'الأصل', k: 'name'}, {t: 'الحالة', f: r => badge(...ST[r.status])}, {t: 'الضمان', k: 'warranty_until'}, {t: 'الصيانة القادمة', k: 'next_maintenance'}, {t: 'كلفة الصيانة', f: r => money(r.maintenance_cost)},
      {t: '', f: r => can('assets', 'edit') ? h('div', {class: 'row'}, r.status !== 'working' ? btn('يعمل', () => act(async () => { await POST(`/api/assets/${r.id}/status`, {status: 'working'}); PAGES.assets.render(root); }), 'sm ok') : btn('تعطّل', () => act(async () => { await POST(`/api/assets/${r.id}/status`, {status: 'broken'}); PAGES.assets.render(root); }), 'sm bad'),
        can('assets', 'create') ? btn('+ صيانة', () => openForm('سجل صيانة', [{name: 'problem', label: 'المشكلة/العمل', required: true}, {name: 'cost', label: 'الكلفة', type: 'number', value: 0}, {name: 'next_on', label: 'الصيانة القادمة', type: 'date'}], async v => { v.asset_id = r.id; await POST('/api/maintenance-log', v); PAGES.assets.render(root); }), 'sm') : '') : ''}], a.assets, 'لا توجد أصول')),
    h('div', {class: 'card'}, h('h3', {}, 'سجل الصيانة'), table([{t: 'الأصل', k: 'asset_name'}, {t: 'المشكلة', k: 'problem'}, {t: 'الكلفة', f: r => money(r.cost)}, {t: 'التاريخ', k: 'done_on'}], m.records)));
}});

/* ---------------- offers ---------------- */
page('offers', {title: 'العروض', icon: '🎁', perm: ['offers', 'view'], async render(root) {
  const o = (await GET('/api/offers')).offers;
  const pub = (r, confirmU) => act(async () => { try { await POST(`/api/offers/${r.id}/publish`, confirmU ? {confirm_unprofitable: true} : {}); } catch (e) { if (e.status === 409) return confirmBox(e.message, async () => { await pub(r, true); }, 'انشر رغم ذلك'); throw e; } toast('نُشر العرض', 'ok'); PAGES.offers.render(root); });
  clear(root).append(h('div', {class: 'row sb'}, h('h1', {}, 'العروض والباقات'), can('offers', 'create') ? btn('+ عرض', () => openForm('عرض جديد', [{name: 'name', label: 'الاسم (لعب + موهيتو...)', required: true}, {name: 'description', label: 'الوصف'}, {name: 'price', label: 'سعر العرض', type: 'number', required: true}, {name: 'est_cost', label: 'الكلفة المتوقعة', type: 'number', required: true, hint: 'مجموع كلفة المنتجات + كلفة تشغيل الساعة'}],
    async v => { const r = await POST('/api/offers', v); toast(r.warning || `الربح المتوقع ${money(r.profit)}`, r.warning ? 'err' : 'ok'); PAGES.offers.render(root); }), 'sm pri') : null),
    h('div', {class: 'card'}, table([{t: 'العرض', k: 'name'}, {t: 'السعر', f: r => money(r.price)}, {t: 'الربح المتوقع', f: r => h('span', {style: r.unprofitable ? 'color:var(--bad)' : ''}, money(r.profit))}, {t: 'الحالة', f: r => badge(r.status === 'published' ? 'منشور' : 'مسودة', r.status === 'published' ? 'ok' : '')},
      {t: '', f: r => r.status === 'draft' ? (can('offers', 'approve') ? btn('اعتماد ونشر', () => pub(r), 'sm ok') : badge('بانتظار اعتماد المالك')) : (can('offers', 'edit') ? btn('إيقاف', () => act(async () => { await POST(`/api/offers/${r.id}/unpublish`); PAGES.offers.render(root); }), 'sm') : '')}], o, 'لا توجد عروض')));
}});
