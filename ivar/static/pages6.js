'use strict';
/* v4 — product photos, sections (categories), quick product form. Shift / till pages are appended below. */

const prodSrc = p => (p && p.image) ? '/media/p/' + p.image : null;

/* shrink a phone photo to a small JPEG in the browser before uploading (fast on mobile data, tiny on disk) */
async function p6Resize(file, max = 640, quality = 0.82) {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = () => rej(new Error('ما قدرت أقرأ هذه الصورة، جرّب صورة ثانية')); i.src = url; });
    const k = Math.min(1, max / Math.max(img.naturalWidth, img.naturalHeight));
    const c = document.createElement('canvas'); c.width = Math.max(1, Math.round(img.naturalWidth * k)); c.height = Math.max(1, Math.round(img.naturalHeight * k));
    const x = c.getContext('2d'); x.fillStyle = '#fff'; x.fillRect(0, 0, c.width, c.height); x.drawImage(img, 0, 0, c.width, c.height);
    const blob = await new Promise(r => c.toBlob(r, 'image/jpeg', quality));
    if (!blob) throw new Error('ما قدرت أجهّز الصورة');
    return blob;
  } finally { URL.revokeObjectURL(url); }
}

/* the photo block used in product forms: shows the current photo, lets you take/choose another or remove it;
   commit(productId) uploads/removes after the product itself has been saved */
function p6PhotoBox(p) {
  let blob = null, removed = false, preview = null;
  const file = h('input', {type: 'file', accept: 'image/*', style: 'display:none', 'aria-label': 'صورة الصنف'});
  const box = h('div', {class: 'ph-box'});
  const src = () => preview || (removed ? null : prodSrc(p));
  function draw() {
    clear(box).append(src() ? h('div', {class: 'ph-prev'}, h('img', {src: src(), alt: ''})) : null,
      h('div', {class: 'ph-btns'}, btn(src() ? 'غيّر الصورة' : 'إضافة صورة', () => file.click(), 'sm'),
        src() ? btn('حذف الصورة', () => { blob = null; if (preview) URL.revokeObjectURL(preview); preview = null; removed = true; draw(); }, 'sm') : null));
  }
  file.addEventListener('change', async () => {
    const f = file.files && file.files[0]; if (!f) return;
    try { blob = await p6Resize(f); removed = false; if (preview) URL.revokeObjectURL(preview); preview = URL.createObjectURL(blob); draw(); } catch (e) { fail(e); } finally { file.value = ''; }
  });
  draw();
  return {el: h('div', {}, h('label', {}, 'صورة الصنف (اختياري)'), box, file),
    async commit(pid) {
      if (blob) { const fd = new FormData(); fd.append('file', blob, 'photo.jpg'); await POST(`/api/products/${pid}/image`, fd); }
      else if (removed && p && p.image) await DEL(`/api/products/${pid}/image`);
    }};
}

/* Shared product editor: name-first classification + editable category preparation components. */
function p6ProductForm({product, cats, categoryId, onSaved}) {
  const p = product || null, photo = p6PhotoBox(p), showCost = can('products', 'edit');
  const fields = [{name: 'name', label: 'اسم الصنف', required: true, value: p && p.name},
    {name: 'price', label: 'السعر (دينار)', type: 'number', required: true, value: p ? p.price : ''},
    {name: 'category_id', label: 'القسم', type: 'select', options: [['', 'اختر القسم'], ...cats.map(c => [c.id, c.name])], value: p ? p.category_id : (categoryId || '')},
    {name: 'cup_type', label: 'نوع الكوب (للمشروبات فقط)', type: 'select', options: [['', 'بدون تحديد'], ['glass', 'زجاجي'], ['plastic', 'بلاستيك']], value: p ? (p.cup_type || '') : ''}];
  if (showCost && p) fields.push({name: 'cost', label: 'سعر الشراء/الكلفة (اختياري)', type: 'number', value: p.cost});
  let recipe = p && p.recipe ? p.recipe.map(r => ({item_id: Number(r.item_id), qty: Number(r.qty)})) : [];
  let items = [], recipeTouched = !!(p && p.recipe && p.recipe.length), manualCategory = false, assistTimer = null;
  const status = h('div', {class: 'small muted'}, 'اكتب اسم الصنف ليتعرف النظام على القسم ومواد التحضير.');
  const recBox = h('div', {class: 'card'}, h('h3', {}, 'مواد التحضير والاستهلاك'), status);
  const drawRecipe = () => {
    clear(recBox).append(h('h3', {}, 'مواد التحضير والاستهلاك'), status);
    if (!can('inventory', 'view')) {
      recBox.append(h('div', {class: 'small muted'}, 'عرض وتعديل المكونات يحتاج صلاحية عرض المخزون.'));
      return;
    }
    if (!items.length) {
      recBox.append(h('div', {class: 'small muted'}, 'أضف مواد التحضير أولاً من قسم المخزون.'));
      return;
    }
    recBox.append(h('div', {class: 'small muted'}, 'المكونات المقترحة حسب القسم. اكتب أنت كمية الاستهلاك؛ لا توجد كميات مفروضة.'));
    if (!recipe.length) recBox.append(h('div', {class: 'small muted'}, 'لا توجد مكونات محددة بعد.'));
    recipe.forEach((r, i) => {
      const pick = h('select', {onchange: e => { r.item_id = Number(e.target.value); recipeTouched = true; }},
        items.map(it => h('option', {value: it.id, selected: it.id === Number(r.item_id)}, it.name + ' (' + it.unit + ')')));
      const qty = h('input', {type: 'number', min: '0', step: 'any', placeholder: 'كمية الاستهلاك', value: r.qty > 0 ? r.qty : '', dir: 'ltr',
        oninput: e => { r.qty = e.target.value === '' ? 0 : Number(e.target.value); recipeTouched = true; }});
      recBox.append(h('div', {class: 'row', style: 'margin:7px 0;align-items:center'},
        h('div', {style: 'flex:2;min-width:0'}, pick),
        h('div', {style: 'flex:1;min-width:90px'}, qty),
        btn('حذف', () => { recipe.splice(i, 1); recipeTouched = true; drawRecipe(); }, 'sm')));
    });
    recBox.append(h('div', {class: 'row'},
      btn('+ مكوّن', () => { recipe.push({item_id: items[0].id, qty: 0}); recipeTouched = true; drawRecipe(); }, 'sm'),
      can('inventory', 'create') ? btn('+ مادة جديدة', () => openForm('مادة تحضير جديدة', [
        {name: 'name', label: 'اسم المادة', required: true},
        {name: 'unit', label: 'وحدة الاستهلاك', type: 'select', options: [['مل', 'مل'], ['غرام', 'غرام'], ['قطعة', 'قطعة']], value: 'قطعة'}
      ], async v => {
        const saved = await POST('/api/inventory/items', {name: v.name, unit: v.unit, kind: 'ingredient'});
        const fresh = {id: saved.id, name: v.name, unit: v.unit};
        items.push(fresh); recipe.push({item_id: fresh.id, qty: 0}); recipeTouched = true; drawRecipe();
      }), 'sm') : null));
  };
  const m = openForm(p ? 'تعديل الصنف' : 'إضافة صنف', fields, async v => {
    v.category_id = v.category_id === '' || v.category_id == null ? null : Number(v.category_id);
    if (v.cost === '' || v.cost == null) delete v.cost;
    if (can('inventory', 'view')) v.recipe = recipe.filter(r => Number(r.qty) > 0).map(r => ({item_id: Number(r.item_id), qty: Number(r.qty)}));
    const pid = p ? p.id : (await POST('/api/products', v)).id;
    if (p) await PATCH('/api/products/' + p.id, v);
    try { await photo.commit(pid); } catch (e) { toast('انحفظ الصنف لكن الصورة ما انرفعت: ' + e.message, 'err'); }
    toast('تم الحفظ', 'ok'); if (onSaved) await onSaved(pid);
  });
  const form = m.el.querySelector('form'), nameInput = form.elements.name, categoryInput = form.elements.category_id, cupInput = form.elements.cup_type;
  const applyCupSelection = () => {
    if (!cupInput || !cupInput.value) return;
    const cupNames = ['كوب بلاستيك', 'كوب ورقي'];
    if (cupInput.value === 'glass') {
      recipe = recipe.filter(r => !cupNames.includes((items.find(x => x.id === Number(r.item_id)) || {}).name));
    } else if (cupInput.value === 'plastic') {
      recipe = recipe.filter(r => (items.find(x => x.id === Number(r.item_id)) || {}).name !== 'كوب ورقي');
      const plastic = items.find(x => x.name === 'كوب بلاستيك');
      if (plastic && !recipe.some(r => Number(r.item_id) === plastic.id)) recipe.push({item_id: plastic.id, qty: 0});
    }
  };

  form.insertBefore(photo.el, form.querySelector('button[type=submit]'));
  form.insertBefore(recBox, form.querySelector('button[type=submit]'));
  const assist = async (name, cid) => {
    if (!can('products', 'create') && !can('products', 'edit')) return;
    const url = name ? '/api/product-assist?name=' + encodeURIComponent(name) : (cid ? '/api/product-assist?category_id=' + encodeURIComponent(cid) : '');
    if (!url) return;
    try {
      const result = await GET(url);
      if (!p && !manualCategory) categoryInput.value = result.category_id ? String(result.category_id) : '';
      if (!recipeTouched) recipe = (result.suggestions || []).map(x => ({item_id: Number(x.item_id), qty: 0}));
      status.textContent = result.matched
        ? 'تعرّف النظام على القسم: ' + result.category_name + ' — حدد كميات الاستهلاك بنفسك.'
        : 'لم يتعرف النظام على القسم؛ اختره مرة واحدة وسيحفظ ارتباط اسم الصنف به.';
      applyCupSelection();
      drawRecipe();
    } catch (e) { status.textContent = 'تعذر تحميل اقتراحات مواد التحضير: ' + e.message; }
  };
  if (can('inventory', 'view')) {
    GET('/api/inventory/items').then(r => {
      items = r.items || [];
      applyCupSelection();
      drawRecipe();
      if (!p && categoryId) assist('', categoryId);
      else if (p && p.category_id && !recipeTouched) assist('', p.category_id);
      else if (!p && nameInput.value.trim()) assist(nameInput.value.trim(), '');
    }).catch(e => { status.textContent = 'تعذر تحميل مواد المخزون: ' + e.message; });
  } else drawRecipe();
  if (!p) nameInput.addEventListener('input', () => {
    clearTimeout(assistTimer);
    assistTimer = setTimeout(() => assist(nameInput.value.trim(), ''), 320);
  });
  categoryInput.addEventListener('change', () => {
    manualCategory = true;
    if (!recipeTouched && categoryInput.value) assist('', categoryInput.value);
  });
  cupInput.addEventListener('change', () => { applyCupSelection(); drawRecipe(); });
  return m;
}

/* ======================================================================================================
   الدوام والمشتريات من الدخل — shifts, money taken from the till, shortage / surplus, peak hours, printable shift report
   ====================================================================================================== */
const P6_KINDS = {supplies: 'مستلزمات (سكر، شاي، فحم…)', goods: 'بضاعة للبيع (بيبسي، ماء…)', other: 'أخرى'};
const P6_KIND_SHORT = {supplies: 'مستلزمات', goods: 'بضاعة للبيع', other: 'أخرى'};
const hrRange = n => `${hr12(n)} – ${hr12((n + 1) % 24)}`;
const daysAgo = n => new Intl.DateTimeFormat('en-CA', {timeZone: TZ}).format(new Date(Date.now() - n * 864e5));
const dcol = d => d == null ? '' : d === 0 ? 'var(--ok)' : d > 0 ? 'var(--warn)' : 'var(--bad)';
const dtext = d => d == null ? '—' : d === 0 ? 'مطابق ✓' : (d > 0 ? 'زيادة ' : 'نقص ') + money(Math.abs(d));
const p6Diff = d => h('b', {style: d == null ? '' : 'color:' + dcol(d)}, dtext(d));

/* ---- add money taken from the till */
async function p6PurchaseForm({registerId, onSaved} = {}) {
  const {shifts} = await GET(`/api/shifts?from=${daysAgo(7)}&to=${today()}`);
  if (!shifts.length) { toast('ما في دوام. افتح الصندوق من الكاشير أولاً', 'err'); return; }
  const opts = shifts.map(s => [s.id, `${s.cashier} — ${fdate(s.opened_at)} ${ftime(s.opened_at)} (${s.status === 'open' ? 'مفتوح' : 'مغلق'})`]);
  const pre = registerId || (shifts.find(s => s.status === 'open') || shifts[0]).id;
  const m = openForm('مشتريات من الدخل', [
    {name: 'register_id', label: 'من صندوق مَن أُخذ المبلغ؟', type: 'select', options: opts, value: pre, required: true},
    {name: 'description', label: 'شنو اشتريت؟', required: true, placeholder: 'مثلاً: كيلو سكر'},
    {name: 'qty_text', label: 'الكمية (اختياري)', placeholder: 'مثلاً: 1 كيلو'},
    {name: 'amount', label: 'المبلغ الذي أُخذ من الدخل (دينار)', type: 'number', required: true},
    {name: 'kind', label: 'النوع', type: 'select', options: Object.entries(P6_KINDS), value: 'supplies', hint: 'المستلزمات تُحسب مصروفاً بالأرباح. بضاعة البيع (بيبسي، ماء) تُحسب كلفتها عند بيعها حتى لا تتكرر.'}],
    async v => {
      v.register_id = Number(v.register_id);
      const r = await POST('/api/till/purchases', v);
      toast(r.late ? `سُجّلت على دوام مغلق وصُحّح الفرق. المتوقع الآن ${money(r.expected)}` : `نزلت من الصندوق. المتوقع الآن ${money(r.expected)}`, 'ok');
      if (onSaved) await onSaved();
    });
  const desc = m.el.querySelector('#f_description');
  desc.parentNode.insertBefore(h('div', {class: 'chips-q'}, ['سكر', 'شاي', 'ماء', 'ببسي', 'فحم', 'أكياس', 'منظفات'].map(w => h('button', {type: 'button', class: 'cat-chip', onclick: () => { desc.value = desc.value ? desc.value + ' ' + w : w; desc.focus(); }}, w))), desc.nextSibling);
  m.el.querySelector('#f_amount').setAttribute('inputmode', 'numeric');
  return m;
}

/* ---- the printable shift report (works for one shift, a day or a range) */
function p6ReportEl(rep, paper) {
  const row = (a, b, cls) => h('div', {class: 'rc-row' + (cls ? ' ' + cls : '')}, h('span', {}, a), h('b', {}, b));
  const head = t => h('div', {class: 'rp-h'}, t);
  const mo = rep.money, sc = rep.scope || {};
  const title = sc.type === 'shift' ? 'تقرير الدوام' : sc.type === 'day' ? 'تقرير اليوم' : 'تقرير الفترة';
  const out = [h('div', {class: 'rc-h'}, rep.business), rep.receipt_header ? h('div', {class: 'rc-c'}, rep.receipt_header) : null, h('div', {class: 'rc-c rp-title'}, title), h('hr')];
  out.push(...rep.shifts.map(s => h('div', {class: 'rp-shift'}, row('الكاشير', s.cashier), row('فتح', fdt(s.opened_at)), row('إغلاق', s.closed_at ? fdt(s.closed_at) : 'لم يُغلق بعد'))));
  out.push(row('طُبع بواسطة', rep.generated_by), row('وقت الطباعة', fdt(rep.generated_at)), h('hr'));
  // money
  out.push(head('الدخل والصندوق'), row('افتتاح الصندوق', num(mo.opening, 0)), row('مبيعات نقدية', num(mo.cash_sales, 0)));
  if (mo.cash_returns) out.push(row('مرتجعات نقدية (تنقص)', num(mo.cash_returns, 0)));
  out.push(row('مأخوذ من الدخل (مشتريات) — تنقص', num(mo.till_out, 0)), row('النقد المتوقع بالصندوق', num(mo.expected_cash, 0), 'rc-t'));
  if (mo.counted != null) out.push(row('النقد المعدود فعلياً', num(mo.counted, 0)), row(mo.diff === 0 ? 'الفرق' : (mo.diff > 0 ? 'زيادة بالصندوق' : 'نقص بالصندوق'), mo.diff === 0 ? 'مطابق ✓' : num(Math.abs(mo.diff), 0), 'rc-t'));
  else out.push(h('div', {class: 'rc-c'}, 'لم يُعدّ النقد بعد، الفرق يظهر عند إغلاق الصندوق'));
  if (mo.diff_partial) out.push(h('div', {class: 'rc-c small'}, '(الفرق للدوامات المغلقة فقط)'));
  out.push(h('hr'));
  Object.entries(mo.by_method).filter(([k, v]) => v && k !== 'cash').forEach(([k, v]) => out.push(row(METHODS[k] || k, num(v, 0))));
  out.push(row('إجمالي المبيعات (كل الطرق)', num(mo.sales_all_methods, 0)));
  if (mo.returns_total) out.push(row(`المرتجعات (${mo.returns_count}) — تنقص`, num(mo.returns_total, 0)));
  out.push(row('صافي الدخل', money(mo.net_income), 'rc-t'), row('عدد الفواتير', num(mo.orders, 0)), row('متوسط الفاتورة', num(mo.avg_invoice, 0)), h('hr'));
  out.push(head('تفاصيل الفواتير والمدفوعات'));
  (rep.invoices || []).forEach(x => out.push(h('div', {class: 'rp-sub'}, `فاتورة ${x.number} • ${x.cashier} • ${ftime(x.at)} • ${num(x.amount, 0)} د.ع${x.discount ? ' • خصم ' + num(x.discount, 0) : ''}${x.reason ? ' • ' + x.reason : ''}`)));
  if (!(rep.invoices || []).length) out.push(h('div', {class: 'rp-sub'}, 'لا توجد فواتير مكتملة.'));
  (rep.payments_detail || []).forEach(x => out.push(h('div', {class: 'rp-sub'}, `دفعة ${x.number} • ${METHODS[x.method] || x.method} • ${num(x.amount, 0)} د.ع • ${x.by} • ${ftime(x.at)}`)));
  if ((rep.payments_detail || []).length) out.push(h('hr'));
  out.push(head('تفاصيل المرتجعات وأسبابها'));
  (rep.returns_detail || []).forEach(x => out.push(h('div', {class: 'rp-sub'}, `فاتورة ${x.number} • ${num(x.amount, 0)} د.ع • ${METHODS[x.method] || x.method} • ${x.by} • ${ftime(x.at)} • ${x.reason}`)));
  if (!(rep.returns_detail || []).length) out.push(h('div', {class: 'rp-sub'}, 'لا توجد مرتجعات.'));
  out.push(h('hr'));
  // till purchases
  out.push(head('المشتريات المأخوذة من الدخل'));
  if (!rep.till.list.length) out.push(h('div', {class: 'rc-c'}, 'لا توجد مشتريات'));
  rep.till.list.forEach(p => out.push(h('div', {class: 'rc-item' + (p.voided ? ' rp-void' : '')}, h('div', {class: 'rc-row'}, h('span', {}, p.description + (p.qty_text ? ` (${p.qty_text})` : '')), h('span', {}, num(p.amount, 0))),
    h('div', {class: 'rp-sub'}, `${P6_KIND_SHORT[p.kind] || ''} • ${p.by} • ${ftime(p.at)}${p.late ? ' • أُضيفت بعد الإغلاق' : ''}${p.voided ? ' • ملغاة: ' + (p.void_reason || '') : ''}`))));
  if (rep.till.list.length) out.push(row('مجموع المشتريات', num(rep.till.total, 0), 'rc-t'));
  out.push(h('hr'));
  // discounts
  const d = rep.discounts;
  out.push(head('الخصومات'), row('عدد الفواتير المخصومة', num(d.count, 0)), row('مجموع الخصومات', num(d.total, 0)));
  if (d.points_total) out.push(row('خصم نقاط الولاء', num(d.points_total, 0)));
  d.by_user.forEach(u => out.push(row('• ' + u.user, `${u.count} × = ${num(u.total, 0)}`)));
  d.list.forEach(x => out.push(h('div', {class: 'rp-sub'}, `${x.number}: ${num(x.amount, 0)} — ${x.by}${x.reason ? ' — ' + x.reason : ''}`)));
  out.push(h('hr'));
  const offers = rep.offers || {count: 0, savings: 0, known_customers: 0, items: []};
  out.push(head('العروض الترويجية'), row('مرات استخدام العروض', num(offers.count, 0)), row('عدد الزبائن المعروفين', num(offers.known_customers, 0)), row('إجمالي التوفير من العروض', num(offers.savings, 0)));
  (offers.items || []).forEach(x => out.push(row(x.name, x.invoices + ' فاتورة • ' + x.known_customers + ' زبون معروف • توفير ' + num(x.savings, 0) + ((x.by_user || []).length ? ' • طبّقه: ' + x.by_user.map(u => u.user + ' (' + u.count + ')').join('، ') : ''))));
  if (!offers.count) out.push(h('div', {class: 'rp-sub'}, 'لا توجد استخدامات عروض مسجلة في هذا الدوام.'));
  out.push(h('hr'));
  const cancelled = rep.cancelled_orders || [];
  out.push(head('الطلبات الملغاة وأسبابها'), row('عدد الطلبات الملغاة', num(cancelled.length, 0)));
  cancelled.forEach(x => out.push(h('div', {class: 'rp-sub'}, `طلب ${x.number} • ${x.by} • ${ftime(x.at)} • ${x.reason} • ${num(x.amount, 0)} د.ع`)));
  if (!cancelled.length) out.push(h('div', {class: 'rp-sub'}, 'لا توجد طلبات ملغاة.'));
  out.push(h('hr'));
  out.push(head('سجل نشاط النظام بالتوقيت والموظف'));
  (rep.activity || []).forEach(x => out.push(h('div', {class: 'rp-sub'}, `${x.label} • ${x.reference ? '#' + x.reference + ' • ' : ''}${x.by} • ${ftime(x.at)}${x.reason ? ' • ' + x.reason : ''}`)));
  if (!(rep.activity || []).length) out.push(h('div', {class: 'rp-sub'}, 'لا توجد عمليات مسجلة.'));
  out.push(h('hr'));
  // items
  out.push(head('جرد الأصناف المنزّلة'), row('🔥 عدد الأراكيل', num(rep.sold.hookah, 0), 'rp-big'), row('مجموع الأصناف (بدون وقت اللعب)', num(rep.sold.products_qty, 0)));
  rep.sold.sections.forEach(s => {
    out.push(h('div', {class: 'rp-sec'}, h('span', {}, s.name), h('span', {}, `${num(s.qty, 0)} • ${num(s.amount, 0)}`)));
    s.items.forEach(i => out.push(h('div', {class: 'rc-row rp-it'}, h('span', {}, i.name), h('span', {}, '× ' + num(i.qty, 0) + ' • ' + num(i.amount, 0) + ' د.ع'))));
  });
  if (!rep.sold.sections.length) out.push(h('div', {class: 'rc-c'}, 'لا توجد مبيعات'));
  out.push(h('hr'));
  // risky actions
  if (rep.events.length) { out.push(head('عمليات تحتاج انتباه')); rep.events.forEach(e => out.push(row(e.label, e.by_user.map(u => `${u.user} (${u.n})`).join('، ')))); out.push(h('hr')); }
  if (rep.peak) out.push(row('أنشط ساعة بالدوام', hrRange(rep.peak.hour) + ` (${rep.peak.orders} فاتورة)`), h('hr'));
  if (rep.warnings.length) { out.push(head('ملاحظات')); rep.warnings.forEach(w => out.push(h('div', {class: 'rp-sub'}, '• ' + w))); out.push(h('hr')); }
  out.push(h('div', {class: 'rp-sign'}, h('span', {}, 'توقيع المدير: ____________'), h('span', {}, 'توقيع الكاشير: ____________')));
  if (rep.receipt_footer) out.push(h('div', {class: 'rc-c'}, rep.receipt_footer));
  return h('div', {class: 'receipt rp paper-' + paper}, out);
}
function p6ShowReport(rep) {
  let paper = ['58', '80', 'A4'].includes(state.paper) ? state.paper : (rep.paper || '80');
  const holder = h('div', {class: 'rc-wrap rp-wrap'});
  const draw = () => clear(holder).append(p6ReportEl(rep, paper));
  const sel = h('select', {'aria-label': 'حجم الورق', onchange: e => { paper = e.target.value; draw(); }}, [['58', 'لفة 58mm'], ['80', 'لفة 80mm'], ['A4', 'ورقة A4']].map(([v, l]) => h('option', {value: v, selected: v === paper}, l)));
  draw();
  return modal(rep.scope && rep.scope.type === 'shift' ? 'تقرير الدوام' : 'تقرير الفترة', h('div', {}, h('label', {}, 'حجم الورق'), sel, holder,
    btn('🖨 طباعة التقرير', () => p5Print(holder.firstChild, paper), 'pri block'),
    h('div', {class: 'small muted', style: 'margin-top:8px'}, 'تفتح نافذة الطباعة بجهازك (AirPrint بالآيفون). اختر الطابعة وحجم الورق نفسه.')));
}
async function p6OpenReport(url) { try { p6ShowReport(await GET(url)); } catch (e) { fail(e); } }

/* ---- page */
page('shifts', {title: 'الدوام والمشتريات', icon: '🧮', perm: ['shifts', 'view'], async render(root, _a, st = {tab: 'now', from: today(), to: today()}) {
  const again = o => PAGES.shifts.render(root, null, {...st, ...o});
  const body = h('div', {});
  const picker = () => rangePicker(st.from, st.to, (a, b) => again({from: a || st.from, to: b || a || st.to}));
  const quick = h('div', {class: 'row', style: 'margin:8px 0'}, btn('اليوم', () => again({from: today(), to: today()}), 'sm'), btn('أمس', () => again({from: daysAgo(1), to: daysAgo(1)}), 'sm'), btn('آخر 7 أيام', () => again({from: daysAgo(6), to: today()}), 'sm'), btn('آخر 30 يوم', () => again({from: daysAgo(29), to: today()}), 'sm'));
  const cell = (l, v, col) => h('div', {class: 'sh-c'}, h('small', {}, l), h('b', {style: col ? 'color:' + col : ''}, v));
  const shiftTabs = [['now', 'الدوام'], ['buy', 'مشتريات الدخل'], ['recon', 'النقص والزيادة'],
    ...(can('pos', 'view') || can('sessions', 'view') ? [['peak', 'وقت الذروة']] : [])];
  if (!shiftTabs.some(([key]) => key === st.tab)) st = {...st, tab: 'now'};
  const tabBar = tabs(shiftTabs, st.tab, k => again({tab: k, ...(k === 'peak' ? {from: daysAgo(29), to: today()} : st.tab === 'peak' ? {from: today(), to: today()} : {})}));
  clear(root).append(h('div', {class: 'row sb'}, h('h1', {}, 'الدوام والمشتريات'), can('shifts', 'create') ? btn('➕ مشتريات من الدخل', () => p6PurchaseForm({onSaved: () => again({})}), 'sm pri') : null), tabBar, picker(), quick, body);
  try {
    if (st.tab === 'now') {
      const d = await GET(`/api/shifts?from=${st.from}&to=${st.to}`), t = d.totals;
      body.append(h('div', {class: 'grid'}, stat('مبيعات نقدية', money(t.cash_sales)), stat('مأخوذ من الدخل', money(t.till_out)), stat('النقص', money(t.shortage)), stat('الزيادة', money(t.surplus))),
        h('div', {class: 'row', style: 'margin:12px 0'}, btn('📄 تقرير الفترة كاملة (كل الدوامات)', () => p6OpenReport(`/api/shifts/report?from=${st.from}&to=${st.to}`), 'sm')),
        d.shifts.length ? d.shifts.map(s => h('div', {class: 'card sh'},
          h('div', {class: 'row sb'}, h('div', {}, h('b', {}, s.cashier), h('div', {class: 'small muted'}, `${fdate(s.opened_at)} ${ftime(s.opened_at)} ← ${s.closed_at ? ftime(s.closed_at) : 'الآن'}`)), badge(s.status === 'open' ? 'مفتوح' : 'مغلق', s.status === 'open' ? 'ok' : '')),
          h('div', {class: 'sh-grid'}, cell('افتتاح', money(s.opening)), cell('مبيعات نقدية', money(s.cash_sales)), cell('مرتجعات نقدية', money(s.cash_returns)),
            cell('مأخوذ من الدخل', money(s.till_out), s.till_out ? 'var(--warn)' : ''), cell('النقد المتوقع', money(s.expected)), cell('المعدود', s.counted == null ? '—' : money(s.counted))),
          h('div', {class: 'row sb sh-diff'}, h('span', {}, 'الفرق (نقص/زيادة)'), p6Diff(s.diff)), s.note ? h('div', {class: 'small muted'}, 'ملاحظة الكاشير: ' + s.note) : null,
          h('div', {class: 'row', style: 'margin-top:10px'}, can('shifts', 'create') ? btn('➕ مشتريات', () => p6PurchaseForm({registerId: s.id, onSaved: () => again({})}), 'sm') : null, btn('📄 تقرير الدوام', () => p6OpenReport(`/api/shifts/${s.id}/report`), 'sm pri')))) : h('div', {class: 'note'}, 'ما في دوامات بهذه الفترة. الدوام يبدأ لما الكاشير يفتح الصندوق.'));
    } else if (st.tab === 'buy') {
      const d = await GET(`/api/till/purchases?from=${st.from}&to=${st.to}`);
      body.append(h('div', {class: 'grid'}, stat('مجموع المأخوذ من الدخل', money(d.total), d.count + ' عملية'), stat(P6_KIND_SHORT.supplies, money(d.by_kind.supplies)), stat(P6_KIND_SHORT.goods, money(d.by_kind.goods)), stat(P6_KIND_SHORT.other, money(d.by_kind.other))),
        h('div', {class: 'note small', style: 'margin-top:12px'}, 'كل مبلغ هنا ينزل من «النقد المتوقع» بالصندوق، فما يطلع نقص كاذب. العملية الغلط تُلغى بسبب (لا تُحذف) حتى يبقى السجل واضح.'),
        d.purchases.length ? d.purchases.map(p => h('div', {class: 'card pu' + (p.voided ? ' voided' : '')},
          h('div', {class: 'row sb'}, h('b', {}, p.description + (p.qty_text ? ` — ${p.qty_text}` : '')), h('b', {class: 'num'}, money(p.amount))),
          h('div', {class: 'small muted'}, `${p.by} • ${fdt(p.at)} • ${P6_KIND_SHORT[p.kind]}`), p.late ? badge('أُضيفت بعد إغلاق الصندوق', 'warn') : null,
          p.voided ? h('div', {class: 'small', style: 'color:var(--bad)'}, `ملغاة (${p.voided_by || ''}): ${p.void_reason || ''}`) : (can('shifts', 'delete') ? h('div', {style: 'margin-top:8px'}, btn('إلغاء', () => openForm('إلغاء عملية شراء', [{name: 'reason', label: 'سبب الإلغاء', required: true}], async v => { await POST(`/api/till/purchases/${p.id}/void`, v); toast('أُلغيت وعاد المبلغ للمتوقع', 'ok'); again({}); }, 'إلغاء العملية'), 'sm')) : null))) : h('div', {class: 'note'}, 'ما في مشتريات مسجلة بهذه الفترة.'));
    } else if (st.tab === 'recon') {
      const d = await GET(`/api/reconcile?from=${st.from}&to=${st.to}`), t = d.totals;
      body.append(h('div', {class: 'grid'}, stat('صافي النقص/الزيادة', dtext(t.net)), stat('مجموع النقص', money(t.shortage)), stat('مجموع الزيادة', money(t.surplus)), stat('المأخوذ من الدخل', money(t.till_out))),
        d.insights.map(i => h('div', {class: 'note insight ' + i.level}, i.text)),
        d.by_day.length ? h('div', {class: 'card'}, h('h3', {}, 'حسب اليوم'), table([{t: 'اليوم', f: r => fdate(r.date + 'T12:00:00+03:00')}, {t: 'دوامات', k: 'shifts'}, {t: 'المتوقع', f: r => money(r.expected)}, {t: 'المعدود', f: r => money(r.counted)}, {t: 'مأخوذ', f: r => money(r.till_out)}, {t: 'الفرق', f: r => p6Diff(r.open && !r.expected && !r.counted ? null : r.diff)}], d.by_day)) : null,
        d.by_cashier.length ? h('div', {class: 'card'}, h('h3', {}, 'حسب الكاشير'), table([{t: 'الكاشير', k: 'user'}, {t: 'دوامات', k: 'shifts'}, {t: 'دوامات ناقصة', k: 'short_shifts'}, {t: 'نقص', f: r => money(r.shortage)}, {t: 'زيادة', f: r => money(r.surplus)}, {t: 'الصافي', f: r => p6Diff(r.net)}], d.by_cashier)) : null,
        d.unpaid_orders.length ? h('div', {class: 'card'}, h('h3', {}, 'فواتير مكتملة بدفع ناقص'), table([{t: 'الفاتورة', k: 'number'}, {t: 'القيمة', f: r => money(r.total)}, {t: 'المدفوع', f: r => money(r.paid)}], d.unpaid_orders)) : null,
        h('div', {class: 'card'}, h('h3', {}, 'كل الأموال التي دخلت النظام (حسب طريقة الدفع)'), table([{t: 'الطريقة', f: r => METHODS[r[0]] || r[0]}, {t: 'المبلغ', f: r => money(r[1])}], Object.entries(t.sales_by_method)), h('div', {class: 'small muted'}, `حد التنبيه ${money(d.threshold)} (من الإعدادات).`)));
    } else {
      const d = await GET(`/api/reports/peak?from=${st.from}&to=${st.to}`);
      body.append(p6PeakView(d));
    }
  } catch (e) { fail(e); body.append(h('div', {class: 'note'}, e.message)); }
}});

/* ---- peak hours view: 24 bars (Baghdad time) + best 3-hour window + best weekday */
function p6PeakView(d) {
  let metric = 'revenue';
  const info = h('div', {class: 'small muted', style: 'min-height:22px;margin-top:6px'}), bars = h('div', {class: 'pk-bars', role: 'img', 'aria-label': 'الطلب على مدار 24 ساعة'}), wk = h('div', {});
  const lab = {revenue: 'الإيراد', orders: 'عدد الفواتير', sessions: 'جلسات اللعب'};
  const val = x => x[metric];
  function drawBars() {
    clear(bars);
    const max = Math.max(1, ...d.hours.map(val)), tops = new Set(d.top_hours.map(x => x.hour));
    d.hours.forEach(x => bars.append(h('button', {type: 'button', class: 'pk-b' + (tops.has(x.hour) && metric === 'revenue' ? ' top' : ''), title: hrRange(x.hour), onclick: () => { info.textContent = `${hrRange(x.hour)}: ${x.orders} فاتورة • ${money(x.revenue)} • ${x.sessions} جلسة لعب`; }},
      h('i', {style: `height:${Math.max(val(x) ? 6 : 2, val(x) / max * 100)}%`}), h('span', {}, x.hour % 3 === 0 ? (x.hour % 12 || 12) + (x.hour < 12 ? 'ص' : 'م') : ''))));
  }
  const wmax = Math.max(1, ...d.weekdays.map(x => x.revenue));
  clear(wk).append(...d.weekdays.map(x => h('div', {class: 'pk-w'}, h('span', {}, x.name), h('div', {class: 'prog'}, h('i', {style: `width:${Math.max(x.revenue ? 4 : 0, x.revenue / wmax * 100)}%`})), h('b', {class: 'num small'}, x.revenue ? money(x.revenue) : '—'))));
  drawBars();
  const bw = d.best_window;
  return h('div', {}, !d.enough_data ? h('div', {class: 'note small'}, `البيانات قليلة (${d.orders} فاتورة). كل ما تزيد المبيعات يصير التحليل أدق.`) : null,
    d.top_hours.length ? h('div', {class: 'card pk-top'}, h('small', {class: 'muted'}, 'وقت الذروة (أعلى إيراد بساعة)'), h('b', {class: 'pk-big'}, hrRange(d.top_hours[0].hour)),
      h('div', {class: 'small muted'}, `${d.top_hours[0].orders} فاتورة • ${money(d.top_hours[0].revenue)}`),
      bw ? h('div', {style: 'margin-top:8px'}, `أقوى 3 ساعات متتالية: ${hr12(bw.start)} إلى ${hr12(bw.end)} (${money(bw.revenue)})`) : null,
      d.top_hours.length > 1 ? h('div', {class: 'small muted'}, 'ثم: ' + d.top_hours.slice(1).map(x => hrRange(x.hour)).join(' ، ')) : null,
      d.top_day ? h('div', {class: 'small muted'}, `أنشط يوم: ${d.top_day.name} (${money(d.top_day.revenue)})`) : null) : h('div', {class: 'note'}, 'ما في مبيعات بهذه الفترة.'),
    h('div', {class: 'card'}, h('div', {class: 'row sb'}, h('h3', {}, 'الطلب حسب الساعة (توقيت بغداد)'), h('select', {'aria-label': 'المقياس', onchange: e => { metric = e.target.value; drawBars(); info.textContent = ''; }}, Object.entries(lab).map(([k, l]) => h('option', {value: k}, l)))), bars, info,
      h('div', {class: 'small muted'}, 'الأرقام: الساعة (ص/م). اضغط أي عمود لتشوف تفاصيله.')),
    h('div', {class: 'card'}, h('h3', {}, 'الأيام'), wk));
}

/* ======================================================================================================
   الطابعات — add a printer once (name + paper size + its details); receipts and reports print at that size
   ====================================================================================================== */
const P6_CONN = {browser: 'طابعة جهازي — الأسهل', lan: 'شبكة LAN (IP)', wifi: 'Wi-Fi (IP)', usb: 'USB مباشر', bluetooth: 'بلوتوث مباشر'};
const P6_CONN_SHORT = {browser: 'عبر الجهاز', lan: 'LAN', wifi: 'Wi-Fi', usb: 'USB', bluetooth: 'بلوتوث'};
const P6_PAPER = {'80': 'لفة 80mm', '58': 'لفة 58mm', A4: 'ورقة A4'};

function p6TestSlip(p) {
  const row = (a, b) => h('div', {class: 'rc-row'}, h('span', {}, a), h('b', {}, b));
  return h('div', {class: 'receipt paper-' + p.paper}, h('div', {class: 'rc-h'}, state.business), h('div', {class: 'rc-c'}, 'صفحة تجربة الطابعة'), h('hr'),
    row('الطابعة', p.name), row('الورق', P6_PAPER[p.paper] || p.paper), row('الوقت', fdt(new Date().toISOString())), h('hr'),
    h('div', {class: 'rc-c'}, 'إذا ظهر هذا النص كاملاً وواضحاً فالطابعة جاهزة ✓'), h('div', {class: 'rc-c', dir: 'ltr'}, '0123456789 ABCDEFGHIJKLMNOP'),
    h('div', {class: 'rc-c', dir: 'ltr'}, '|<-- الحافة ... الحافة -->|'), h('hr'), h('div', {class: 'rc-c'}, 'شكراً لزيارتكم'));
}
const p6PrintTest = p => p5Print(p6TestSlip(p), p.paper);

function p6PrinterForm(p, done) {
  const v0 = p || {}, deps = (v0.departments || '').split(',');
  const fields = [
    {name: 'name', label: 'اسم الطابعة', required: true, value: v0.name, placeholder: 'مثلاً: طابعة الكاشير'},
    {name: 'connection', label: 'كيف الطابعة متصلة؟', type: 'select', options: Object.entries(P6_CONN), value: v0.connection || 'browser'},
    {name: 'paper', label: 'عرض الورق', type: 'select', options: Object.entries(P6_PAPER), value: v0.paper || state.paper || '80', hint: 'اختر نفس عرض اللفة اللي بالطابعة (غالباً 80 أو 58). للطابعة العادية اختر A4.'},
    {name: 'manufacturer', label: 'الشركة (اختياري)', value: v0.manufacturer, keepEmpty: true, placeholder: 'Xprinter / Epson …'},
    {name: 'model', label: 'الموديل (اختياري)', value: v0.model, keepEmpty: true},
    {name: 'ip', label: 'عنوان IP', value: v0.ip, keepEmpty: true, placeholder: '192.168.1.50'},
    {name: 'port', label: 'المنفذ', type: 'number', value: v0.port || 9100, keepEmpty: true},
    {name: 'serial', label: 'الرقم التسلسلي (اختياري، للتعريف فقط)', value: v0.serial, keepEmpty: true},
    {name: 'dept_cashier', label: 'تطبع فواتير الكاشير', type: 'checkbox', value: p ? deps.includes('cashier') : true},
    {name: 'dept_mini_bar', label: 'تطبع تذاكر المشروبات والحلويات', type: 'checkbox', value: deps.includes('mini_bar')},
    {name: 'dept_hookah', label: 'تطبع تذاكر الأركيلة', type: 'checkbox', value: deps.includes('hookah')},
    {name: 'is_default', label: 'اجعلها الطابعة الافتراضية (للفواتير والتقارير)', type: 'checkbox', value: !!v0.is_default}];
  const m = openForm(p ? 'تعديل الطابعة' : 'إضافة طابعة', fields, async v => {
    const net = ['lan', 'wifi'].includes(v.connection);
    const b = {name: v.name, connection: v.connection, paper: v.paper, manufacturer: v.manufacturer || '', model: v.model || '', serial: v.serial || '', ip: net ? (v.ip || '') : '', port: net ? (v.port === '' ? '' : v.port) : '',
      departments: ['cashier', 'mini_bar', 'hookah'].filter(d => v['dept_' + d]), is_default: !!v.is_default};
    let saved;
    if (p) { await PATCH('/api/printers/' + p.id, b); saved = {...p, ...b}; } else { const r = await POST('/api/printers', b); saved = {...b, id: r.id, is_default: r.is_default}; }
    if (saved.is_default) state.paper = saved.paper;
    toast('انحفظت الطابعة', 'ok'); await done();
    if (!p && await p5Confirm('تريد تطبع صفحة تجربة الحين للتأكد؟', '🖨 اطبع تجربة', false)) p6PrintTest(saved);
  });
  const f = m.el.querySelector('form'), box = id => f.querySelector('#f_' + id).parentElement, sel = f.querySelector('#f_connection');
  const note = h('div', {class: 'note small'});
  sel.parentElement.append(note);
  const sync = () => {
    const net = ['lan', 'wifi'].includes(sel.value);
    box('ip').style.display = box('port').style.display = net ? '' : 'none';
    note.textContent = sel.value === 'browser' ? 'الطباعة تتم من نافذة الطباعة بجهازك (AirPrint بالآيفون أو الطابعة المربوطة بالكمبيوتر). هذا الخيار يشتغل فوراً.'
      : net ? 'تذاكر الأقسام (مشروبات / أركيلة) تنرسل لهذي الطابعة مباشرة عبر عنوان IP (المنفذ 9100 غالباً)، بشرط أن يكون السيرفر بنفس شبكة الطابعة. بعد الحفظ اضغط «جرّب الإرسال». الفواتير والتقارير تُطبع من نافذة الجهاز.'
      : 'الاتصال المباشر USB/بلوتوث من المتصفح غير مدعوم بعد. تُحفظ المعلومات، والطباعة الآن عبر نافذة الجهاز.';
  };
  sel.addEventListener('change', sync); sync();
  return m;
}

page('printers', {title: 'الطابعات', icon: '🖨', perm: ['printers', 'view'], async render(root, _a, tab = 'printers') {
  const [p, j] = await Promise.all([GET('/api/printers'), GET('/api/print-jobs')]), reload = t => PAGES.printers.render(root, null, t || tab);
  const cfg = can('printers', 'configure');
  const cards = p.printers.length ? p.printers.map(r => h('div', {class: 'card pr-card'},
    h('div', {class: 'row sb'}, h('b', {}, '🖨 ' + r.name), h('div', {class: 'row'}, r.is_default ? badge('الافتراضية', 'ok') : null, badge(P6_PAPER[r.paper] || r.paper, 'acc'), badge(P6_CONN_SHORT[r.connection] || r.connection, ''))),
    (r.manufacturer || r.model || r.ip) ? h('div', {class: 'pr-info'}, [r.manufacturer, r.model].filter(Boolean).join(' ') + (r.ip ? ` • ${r.ip}${r.port ? ':' + r.port : ''}` : '')) : null,
    r.departments ? h('div', {class: 'pr-info'}, 'تطبع: ' + r.departments.split(',').filter(Boolean).map(d => T[d]).join('، ')) : null,
    h('div', {class: 'row'}, btn('🖨 صفحة تجربة', () => p6PrintTest(r), 'sm pri'),
      cfg && ['lan', 'wifi'].includes(r.connection) ? p4Btn('📡 جرّب الإرسال', async () => { const x = await POST(`/api/printers/${r.id}/test`, {}); modal(x.ok ? 'تم الإرسال' : 'فشل الإرسال', h('div', {}, h('p', {}, x.detail))); reload(); }, 'sm') : null,
      cfg && !r.is_default ? btn('⭐ اجعلها الافتراضية', () => act(async () => { await PATCH('/api/printers/' + r.id, {is_default: true}); state.paper = r.paper; reload(); }, 'تم'), 'sm') : null,
      cfg ? btn('✏️ تعديل', () => p6PrinterForm(r, reload), 'sm') : null,
      cfg ? btn('حذف', () => confirmBox('حذف الطابعة؟', async () => { await act(() => DEL('/api/printers/' + r.id)); reload(); }), 'sm') : null))) :
    [h('div', {class: 'card'}, h('b', {}, 'ما أضفت طابعة بعد'), h('p', {class: 'muted'}, 'الطباعة تشتغل حتى بدون إضافة طابعة، لكن إذا أضفتها هنا يُحفظ عرض الورق (58 أو 80 أو A4) وتطلع الفواتير والتقارير بنفس القياس.'), cfg ? btn('+ إضافة طابعة', () => p6PrinterForm(null, reload), 'pri block') : null)];
  const hdr = h('input', {value: state.rcHeader || '', placeholder: 'مثلاً: بغداد - الكرادة • 0770 000 0000', maxlength: 120}), ftr = h('input', {value: state.rcFooter == null ? 'شكراً لزيارتكم' : state.rcFooter, maxlength: 120});
  const look = can('settings', 'configure') ? h('div', {class: 'card'}, h('h3', {}, 'شكل الفاتورة والتقرير'), h('label', {}, 'سطر تحت اسم الصالة (عنوان / هاتف)'), hdr, h('label', {}, 'سطر آخر الفاتورة'), ftr,
    btn('حفظ', () => act(async () => { await PUT('/api/settings', {receipt_header: hdr.value, receipt_footer: ftr.value}); state.rcHeader = hdr.value.trim(); state.rcFooter = ftr.value.trim(); }, 'انحفظ'), 'sm pri block')) : null;
  const jobs = h('div', {class: 'card'}, table([{t: 'الطلب', k: 'number'}, {t: 'القسم', f: r => T[r.department] || r.department}, {t: 'النوع', f: r => r.kind === 'invoice' ? 'فاتورة' : 'تذكرة'}, {t: 'الحالة', f: r => badge({queued: 'بالانتظار', printed: 'أُرسلت / طُبعت', failed: 'فشلت'}[r.status], r.status === 'printed' ? 'ok' : r.status === 'failed' ? 'bad' : 'warn')},
    {t: 'ملاحظة', f: r => h('span', {class: 'small muted'}, [r.printer_name, r.detail].filter(Boolean).join(' — '))},
    {t: '', f: r => h('div', {class: 'row'}, r.status !== 'printed' && r.kind === 'ticket' && ['lan', 'wifi'].includes(r.printer_connection) ? btn('↻ إعادة المحاولة', () => act(async () => { await POST(`/api/print-jobs/${r.id}/retry`, {}); reload('jobs'); }), 'sm pri') : '', r.kind === 'ticket' && r.payload ? btn('🖨 من جهازي', () => { let pl = null; try { pl = JSON.parse(r.payload); } catch (e) { /* damaged payload */ } if (pl) p5Print(p5TicketSlip(pl, r.printer_paper), r.printer_paper); }, 'sm') : '', r.status !== 'printed' ? btn('تم الطبع', () => act(async () => { await POST(`/api/print-jobs/${r.id}/mark`, {status: 'printed'}); reload('jobs'); }), 'sm ok') : '', can('printers', 'approve') ? btn('إعادة طباعة', () => act(async () => { await POST(`/api/print-jobs/${r.id}/reprint`); reload('jobs'); }), 'sm') : '')}], j.jobs, 'لا توجد مهام'));
  clear(root).append(h('div', {class: 'row sb'}, h('h1', {}, 'الطابعات'), cfg ? btn('+ إضافة طابعة', () => p6PrinterForm(null, reload), 'sm pri') : null),
    h('div', {class: 'note small'}, 'كيف تشتغل الطباعة؟ تضغط «طباعة» فتفتح نافذة الطباعة بجهازك (AirPrint بالآيفون، أو الطابعة المربوطة بالكمبيوتر). تذاكر الأقسام (المشروبات/الأركيلة) عند «إغلاق ← نعم» تنرسل مباشرة للطابعات المربوطة بعنوان IP إذا كان السيرفر بنفس شبكتها؛ غير ذلك تبقى بالطابور وتطبعها من جهازك. الاتصال المباشر USB/بلوتوث غير مدعوم.'),
    tabs([['printers', 'الطابعات'], ['jobs', 'طابور الطباعة']], tab, reload), tab === 'jobs' ? jobs : [...cards, look]);
}});
