'use strict';
/* Home, lounge map & sessions, POS, products, customers */
const cleanups = [];
function live(fn, ms) { const t = setInterval(fn, ms); cleanups.push(() => clearInterval(t)); }

/* ---------------- home ---------------- */
const greet = () => { const hh = Number(new Intl.DateTimeFormat('en-GB', {timeZone: TZ, hour: '2-digit', hourCycle: 'h23'}).format(new Date())); return hh < 5 ? 'مساء الخير' : hh < 12 ? 'صباح الخير' : hh < 18 ? 'نهارك سعيد' : 'مساء الخير'; };
const hr12 = n => (n % 12 || 12) + (n >= 12 ? ' م' : ' ص');
const pct = (a, b) => b > 0 ? Math.round((a - b) / b * 100) : null;
page('home', {title: 'الرئيسية', icon: '🏠', perm: ['dashboard', 'view'], async render(root) {
  const d = await GET('/api/dashboard');
  let devs = []; try { devs = (await GET('/api/devices')).devices; } catch (e) { /* no device permission */ }
  const first = state.user.full_name.split(' ')[0];
  const out = [h('div', {class: 'hero-banner'}, h('h1', {}, `${greet()} ${first}`), h('p', {}, `${state.business} • ${p4DateLong(today())}`))];
  const qa = ['lounge', 'pos', 'kitchen', 'bookings', 'customers', 'tournaments', 'marketing', 'reports'].filter(id => allowed(id)).slice(0, 8);
  if (qa.length) out.push(h('div', {class: 'qa'}, qa.map(id => h('a', {href: '#/' + id}, iconTile(PAGES[id].icon), PAGES[id].title))));
  const kpi = (label, value, series, color, delta, ic) => h('div', {class: 'kpi'}, h('div', {class: 'l'}, ic, label), h('div', {class: 'v num'}, value),
    delta != null ? h('div', {class: 'd ' + (delta >= 0 ? 'up' : 'dn')}, (delta >= 0 ? '▲ ' : '▼ ') + Math.abs(delta) + '% عن أمس') : null, series ? sparkline(series, color) : null);
  out.push(h('div', {class: 'kpis'}, kpi('جلسات جارية', `${d.active_sessions} / ${d.devices}`, null, null, null, '🎮'), kpi('طلبات مفتوحة', d.open_orders, null, null, null, '🧾'),
    kpi('طلبات QR بانتظارك', d.pending_qr, null, null, null, '📱'), kpi('أجهزة معطّلة', d.broken_devices, null, null, null, '🛠')));
  const insights = [];
  if (d.today) {
    const t = d.today, w = d.week, rv = w.map(x => x.revenue), yest = w[5] ? w[5].revenue : 0, dl = pct(t.revenue, yest);
    out.push(h('div', {class: 'kpis'}, kpi('إيراد اليوم', money(t.revenue), rv, '#22d3ee', dl, '💰'), kpi('الربح الإجمالي', money(t.gross_profit), w.map(x => x.gross_profit), '#34d399', null, '📈'),
      kpi('عدد الفواتير', t.orders, w.map(x => x.orders), '#8b5cf6', null, '🧾'), kpi('متوسط الفاتورة', money(t.avg_invoice), null, null, null, '🧮')));
    const occ = devs.filter(x => x.state === 'occupied').length, av = devs.filter(x => x.state === 'available').length, oth = devs.filter(x => x.state === 'paused' || x.state === 'reserved').length, br = devs.filter(x => x.state === 'broken').length;
    const left = h('div', {class: 'card'}, h('h3', {}, 'إيراد آخر 7 أيام'), areaChart(rv, w.map(x => x.from.slice(5).replace('-', '/'))));
    const right = h('div', {class: 'card'}, h('h3', {}, 'حالة الأجهزة الآن'), devs.length ? h('div', {class: 'ringwrap'}, ring([{v: occ, c: '#22d3ee'}, {v: oth, c: '#fbbf24'}, {v: av, c: '#34d399'}, {v: br, c: '#fb7185'}], occ, 'مشغول'),
      h('div', {class: 'small', style: 'display:grid;gap:6px'}, [['#22d3ee', 'مشغول', occ], ['#34d399', 'متاح', av], ['#fbbf24', 'متوقف/محجوز', oth], ['#fb7185', 'معطّل', br]].map(([c, l, n]) => h('div', {}, h('span', {style: `display:inline-block;width:9px;height:9px;border-radius:50%;background:${c};margin-inline-end:7px`}), `${l}: ${n}`)))) : h('div', {class: 'muted'}, 'لا توجد أجهزة بعد.'));
    out.push(h('div', {class: 'split'}, left, right));
    if (d.hours && d.hours.some(Boolean)) {
      const mx = Math.max(...d.hours), top = new Set([...d.hours.keys()].sort((a, b) => d.hours[b] - d.hours[a]).slice(0, 3));
      out.push(h('div', {class: 'card'}, h('h3', {}, 'أوقات الذروة (آخر 14 يوماً)'), h('div', {class: 'hours'}, d.hours.map((v, i) => h('i', {class: top.has(i) && v ? 'pk' : '', style: `height:${Math.max(4, v / mx * 100)}%`, title: hr12(i) + ': ' + v + ' فاتورة'}))),
        h('div', {class: 'hl'}, [0, 6, 12, 18, 23].map(i => h('span', {}, hr12(i))))));
      const best = [...d.hours.keys()].sort((a, b) => d.hours[b] - d.hours[a])[0];
      insights.push(['⏰', `ذروة الزبائن عندك عادةً حوالي الساعة ${hr12(best)}. خلّي الموظفين الكافيين بهالوقت.`]);
    }
    if (dl != null && Math.abs(dl) >= 10) insights.push([dl > 0 ? '🚀' : '📉', dl > 0 ? `إيراد اليوم أعلى من أمس بنسبة ${dl}%.` : `إيراد اليوم أقل من أمس بنسبة ${Math.abs(dl)}% (قد يكون اليوم لم ينتهِ بعد).`]);
    if (d.top_products.length) {
      const mxr = Math.max(1, ...d.top_products.map(x => x.revenue));
      out.push(h('div', {class: 'card'}, h('h3', {}, 'الأكثر مبيعاً اليوم'), h('div', {class: 'rank'}, d.top_products.map(x => h('div', {class: 'r'}, h('span', {}, `${x.name} × ${num(x.units, 0)}`), h('b', {class: 'num'}, money(x.revenue)), h('div', {class: 'prog'}, h('i', {style: `width:${Math.max(4, x.revenue / mxr * 100)}%`}))))))); 
    }
  }
  if (d.low_stock) insights.push(['📦', `${d.low_stock} مادة تحت الحد الأدنى للمخزون. `, ['inventory', 'عرض المخزون']]);
  if (d.pending_bookings) insights.push(['📅', `${d.pending_bookings} طلب حجز بانتظار تأكيدك. `, ['bookings', 'عرض الحجوزات']]);
  if (d.pending_qr) insights.push(['📱', `${d.pending_qr} طلب من الزبائن (QR) بانتظار القبول. `, ['pos', 'فتح الكاشير']]);
  if (d.birthdays_today) insights.push(['🎂', `${d.birthdays_today} من زبائنك عيد ميلادهم اليوم. أرسل لهم تهنئة. `, ['marketing', 'التسويق']]);
  if (d.broken_devices) insights.push(['🛠', `${d.broken_devices} جهاز معطّل. `, ['lounge', 'الصالة']]);
  if (!d.devices) insights.unshift(['🚀', 'ابدأ بإضافة الأجهزة من صفحة الصالة، ثم المنتجات من صفحة المنتجات. ', ['lounge', 'الصالة']]);
  out.push(h('div', {class: 'card'}, h('h3', {}, '✨ ملاحظات ذكية'), insights.length ? insights.map(([ic, t, l]) => h('div', {class: 'insight'}, iconTile(ic), h('p', {}, t, l ? h('a', {href: '#/' + l[0]}, l[1]) : null))) : h('div', {class: 'muted'}, 'كل شيء على ما يرام. لا توجد تنبيهات الآن.')));
  clear(root).append(...out);
}});

/* ---------------- lounge ---------------- */
const STATE_L = {available: ['متاح', 'ok'], occupied: ['مشغول', 'acc'], paused: ['متوقف مؤقتاً', 'warn'], reserved: ['محجوز', 'warn'], broken: ['معطّل', 'bad']};
page('lounge', {title: 'الصالة', icon: '🎮', perm: ['sessions', 'view'], async render(root) {
  let devices = [], fetchedAt = Date.now();
  const grid = h('div', {class: 'grid'});
  const sumEl = h('div', {class: 'row sb'});
  async function load() {
    try { devices = (await GET('/api/devices')).devices; fetchedAt = Date.now(); draw(); } catch (e) { fail(e); }
  }
  function draw() {
    clear(grid);
    clear(sumEl).append(h('h1', {}, 'خريطة الصالة'), can('devices', 'create') ? btn('+ جهاز', addDevice, 'sm pri') : null);
    if (!devices.length) grid.append(h('div', {class: 'muted'}, 'لا توجد أجهزة بعد.'));
    devices.forEach(d => {
      const [lab, k] = STATE_L[d.state];
      const s = d.session, nb = d.next_booking;
      const card = h('div', {class: 'dev ' + d.state, onclick: () => openDevice(d)}, h('div', {class: 'row sb'}, h('div', {class: 'dvn'}, h('span', {class: 'dk'}, kindIcon(d.kind)), h('b', {}, d.name)), badge(lab, k)),
        s ? h('div', {}, h('div', {class: 'timer', 'data-t': d.id}, dur(s.seconds)), h('small', {}, (s.customer_name || 'بدون عميل') + (s.game_name ? ' • ' + s.game_name : '')),
          s.remaining_seconds != null ? h('small', {'data-r': d.id, style: 'display:block'}, 'المتبقي ' + dur(s.remaining_seconds)) : null)
          : h('small', {}, kindLabel(d.kind) + ' • ' + money(d.hourly_rate) + ' / ساعة' + (d.reservation ? ' • حجز: ' + (d.reservation.customer_name || '') : '')),
        nb ? h('small', {class: 'nb'}, `📅 حجز ${p4T12(nb.starts_at)}${nb.who ? ' — ' + nb.who : ''}`) : null);
      grid.append(card);
    });
  }
  function tick() {
    const el = (Date.now() - fetchedAt) / 1000;
    devices.forEach(d => {
      if (d.session && d.state === 'occupied') {
        const t = grid.querySelector(`[data-t="${d.id}"]`); if (t) t.textContent = dur(d.session.seconds + el);
        const r = grid.querySelector(`[data-r="${d.id}"]`); if (r && d.session.remaining_seconds != null) { const left = d.session.remaining_seconds - el; r.textContent = left > 0 ? 'المتبقي ' + dur(left) : 'انتهى الوقت المحدد'; r.style.color = left > 0 ? '' : 'var(--bad)'; }
      }
    });
  }
  function addDevice() {
    openForm('إضافة جهاز', [{name: 'name', label: 'الاسم', required: true}, {name: 'kind', label: 'النوع', type: 'select', options: DEVICE_KINDS},
      {name: 'hourly_rate', label: 'سعر الساعة (د.ع)', type: 'number', required: true}], async v => { await POST('/api/devices', v); toast('تمت الإضافة', 'ok'); load(); });
  }
  async function openDevice(d) {
    const body = h('div', {});
    const m = modal(d.name, body, {onclose: load});
    const s = d.session;
    if (!s) {
      if (d.state === 'broken') { body.append(h('p', {}, 'الجهاز معطّل أو في الصيانة.'), can('devices', 'edit') ? btn('إعادته للخدمة', () => act(async () => { await PATCH('/api/devices/' + d.id, {status: 'available'}); m.close(); load(); }), 'ok block') : null); return; }
      const [custs, games] = await Promise.all([GET('/api/customers'), GET('/api/games')]);
      const fields = [{name: 'customer_id', label: 'العميل', type: 'select', options: [['', 'بدون عميل'], ...custs.customers.map(c => [c.id, c.name + (c.phone ? ' - ' + c.phone : '')])]},
        {name: 'game_id', label: 'اللعبة (اختيار يدوي)', type: 'select', options: [['', 'غير محددة'], ...games.games.filter(g => g.platform === d.kind).map(g => [g.id, g.name])]},
        {name: 'planned_minutes', label: 'المدة المخططة بالدقائق (اختياري)', type: 'number'}, {name: 'controller', label: 'الذراع'}, {name: 'accessories', label: 'ملحقات'}];
      const form = h('form', {}); fields.forEach(f => form.append(field(f)));
      form.append(h('button', {class: 'btn ok block', style: 'margin-top:12px'}, 'بدء الجلسة'));
      form.addEventListener('submit', async e => { e.preventDefault(); const v = readForm(form, fields); v.device_id = d.id; if (await act(() => POST('/api/sessions', v), 'بدأت الجلسة')) { m.close(); load(); } });
      body.append(form);
      if (can('sessions', 'create')) body.append(h('hr'), btn('حجز الجهاز', () => act(async () => { await POST('/api/reservations', {device_id: d.id}); m.close(); load(); }), 'block'),
        d.reservation ? btn('إلغاء الحجز', () => act(async () => { await DEL('/api/reservations/' + d.reservation.id); m.close(); load(); }), 'block') : null);
      if (can('devices', 'edit')) body.append(btn('تعطيل الجهاز (صيانة)', () => act(async () => { await PATCH('/api/devices/' + d.id, {status: 'maintenance'}); m.close(); load(); }), 'block'));
      return;
    }
    const price = h('b', {}, money(s.price_now)), timer = h('b', {class: 'num', style: 'font-size:26px'}, dur(s.seconds));
    body.append(h('div', {class: 'row sb'}, timer, price), h('p', {class: 'muted'}, (s.customer_name || 'بدون عميل') + ' • ' + (s.game_name || 'لعبة غير محددة') + ' • ' + money(s.rate) + '/ساعة'),
      h('div', {class: 'row'},
        s.status === 'active' ? btn('إيقاف مؤقت', () => act(async () => { await POST(`/api/sessions/${s.id}/pause`); m.close(); load(); }), 'sp') : btn('استئناف', () => act(async () => { await POST(`/api/sessions/${s.id}/resume`); m.close(); load(); }), 'sp ok'),
        btn('تمديد', () => openForm('تمديد الجلسة', [{name: 'minutes', label: 'دقائق', type: 'number', required: true, value: 30}], async v => { await POST(`/api/sessions/${s.id}/extend`, v); load(); }), 'sp')),
      h('div', {class: 'row', style: 'margin-top:8px'},
        btn('نقل لجهاز آخر', () => {
          const free = devices.filter(x => x.state === 'available');
          openForm('نقل الجلسة', [{name: 'device_id', label: 'الجهاز', type: 'select', options: free.map(x => [x.id, x.name + ' - ' + money(x.hourly_rate)]), required: true}],
            async v => { await POST(`/api/sessions/${s.id}/transfer`, v); m.close(); load(); });
        }, 'sp'),
        btn('طلب مأكولات/مشروبات', () => { m.close(); location.hash = '#/order/' + s.order_id; }, 'sp')),
      btn('إنهاء الجلسة وحساب السعر', () => confirmBox('إنهاء الجلسة الآن؟', async () => { const r = await act(() => POST(`/api/sessions/${s.id}/stop`)); if (r) { toast(`المدة ${Math.floor(r.seconds / 60)} د — ${money(r.price)}`, 'ok'); m.close(); location.hash = '#/order/' + r.order_id; } }, 'إنهاء'), 'bad block'));
    const t0 = Date.now();
    const iv = setInterval(() => { if (!document.body.contains(body)) return clearInterval(iv); const e = (Date.now() - t0) / 1000; if (s.status === 'active') { timer.textContent = dur(s.seconds + e); } }, 1000);
  }
  clear(root).append(sumEl, grid);
  await load();
  if (can('devices', 'create')) root.append(h('div', {class: 'row', style: 'margin-top:12px'}, btn('+ لعبة', () => openForm('إضافة لعبة', [{name: 'name', label: 'الاسم', required: true}, {name: 'platform', label: 'المنصة', type: 'select', options: [['pc', 'كمبيوتر'], ['ps5', 'PS5']]}], async v => { await POST('/api/games', v); toast('تمت الإضافة', 'ok'); }), 'sm')));
  live(tick, 1000); live(load, 20000);
}});

/* ---------------- POS ---------------- */
page('pos', {title: 'الكاشير', icon: '🧾', perm: ['pos', 'view'], async render(root) {
  let tab = 'open', reg = null;
  const head = h('div', {}), list = h('div', {});
  async function loadReg() { reg = (await GET('/api/register')).register; drawHead(); }
  function drawHead() {
    clear(head);
    if (!reg) head.append(h('div', {class: 'note'}, 'الصندوق مغلق. افتح الصندوق لاستلام الدفعات. ', can('pos', 'create') ? btn('فتح الصندوق', () => openForm('فتح الصندوق', [{name: 'opening_amount', label: 'الرصيد الافتتاحي (نقداً)', type: 'number', value: 0}], async v => { await POST('/api/register/open', v); loadReg(); }), 'sm pri') : null));
    else head.append(h('div', {class: 'card row sb'}, h('div', {}, h('b', {}, 'الصندوق مفتوح'), h('div', {class: 'small muted'}, `نقد متوقع: ${money(reg.expected)} • مبيعات: ${money(reg.all_sales)}`)),
      btn('إغلاق الصندوق', () => openForm('إغلاق الصندوق', [{name: 'counted_amount', label: `النقد المعدود فعلياً (المتوقع ${money(reg.expected)})`, type: 'number', required: true}],
        async v => { const r = await POST('/api/register/close', v); toast(`المتوقع ${money(r.expected)} • الفرق ${money(r.diff)}`, r.diff ? 'err' : 'ok'); loadReg(); }), 'sm'))); }
  async function loadList() {
    clear(list);
    try {
      const o = (await GET('/api/orders?status=' + tab)).orders;
      list.append(table([{t: 'الطلب', f: r => h('a', {href: '#/order/' + r.id, style: 'color:var(--acc2)'}, r.number)}, {t: 'الكاشير', k: 'cashier'}, {t: 'البنود', k: 'items_count'}, {t: 'المجموع', f: r => money(r.total)},
        {t: 'الحالة', f: r => statusBadge(r.status)}, {t: 'ملاحظة', k: 'note'}], o, 'لا توجد طلبات'));
    } catch (e) { fail(e); }
  }
  clear(root).append(h('div', {class: 'row sb'}, h('h1', {}, 'الكاشير'), can('pos', 'create') ? btn('+ طلب جديد', async () => { const r = await act(() => POST('/api/orders')); if (r) location.hash = '#/order/' + r.id; }, 'pri') : null), head,
    tabs([['open', 'المفتوحة'], ['pending', 'طلبات QR'], ['today', 'اليوم']], tab, k => { tab = k; render(); }), list);
  function render() { PAGES.pos.render(root); }
  await loadReg(); await loadList(); live(loadList, 15000);
}});
const ST = {open: ['مفتوح', 'acc'], completed: ['مكتمل', 'ok'], cancelled: ['ملغي', 'bad'], cancel_requested: ['طلب إلغاء', 'warn'], pending_review: ['بانتظار القبول', 'warn'], refunded: ['مسترجع', 'bad']};
const statusBadge = s => badge((ST[s] || [s])[0], (ST[s] || [])[1]);

page('order', {title: 'الطلب', icon: '🧾', perm: ['pos', 'view'], hidden: true, async render(root, id) {
  let o, products = [], cats = [], q = '', cat = '';
  const view = h('div', {}), picker = h('div', {});
  async function load() { o = (await GET('/api/orders/' + id)).order; draw(); }
  function draw() {
    clear(view);
    const editable = o.status === 'open';
    view.append(h('div', {class: 'row sb'}, h('h1', {}, 'طلب ' + o.number), statusBadge(o.status)),
      o.customer_name ? h('p', {class: 'muted'}, 'العميل: ' + o.customer_name) : null, o.note ? h('p', {class: 'muted small'}, o.note) : null,
      o.live_sessions.length ? h('div', {class: 'note'}, 'توجد جلسة لعب جارية مرتبطة بالطلب. أنهِها من صفحة الصالة قبل الدفع.') : null,
      h('div', {class: 'card'}, table([{t: 'البند', f: r => h('span', {}, r.name, r.sent_batch ? h('span', {class: 'small muted'}, ' ✓ أُرسل') : null)}, {t: 'الكمية', f: r => num(r.qty, 2)}, {t: 'السعر', f: r => money(r.price)}, {t: 'المجموع', f: r => money(r.qty * r.price)},
        {t: '', f: r => editable && r.kind !== 'session' ? btn('✕', () => act(async () => { await DEL(`/api/orders/${id}/items/${r.id}`); load(); }), 'sm') : ''}], o.items, 'لا توجد بنود'),
        h('div', {class: 'row sb'}, h('span', {}, 'المجموع'), h('b', {}, money(o.subtotal))),
        o.discount ? h('div', {class: 'row sb'}, h('span', {}, 'الخصم' + (o.discount_reason ? ` (${o.discount_reason})` : '')), h('b', {}, '- ' + money(o.discount))) : null,
        o.points_discount ? h('div', {class: 'row sb'}, h('span', {}, `استبدال نقاط (${o.points_used} نقطة)`), h('b', {}, '- ' + money(o.points_discount))) : null,
        h('div', {class: 'row sb', style: 'font-size:20px'}, h('span', {}, 'الصافي'), h('b', {}, money(o.total))),
        o.paid ? h('div', {class: 'row sb'}, h('span', {}, 'المدفوع'), h('b', {}, money(o.paid))) : null,
        o.returned ? h('div', {class: 'row sb'}, h('span', {}, 'المرتجع'), h('b', {}, money(o.returned))) : null),
      o.payments.length ? h('div', {class: 'small muted'}, 'الدفعات: ' + o.payments.map(p => `${METHODS[p.method]} ${money(p.amount)}`).join(' • ')) : null);
    const acts = h('div', {class: 'row'});
    if (editable) {
      acts.append(btn('إرسال للتحضير', () => act(async () => { const r = await POST(`/api/orders/${id}/send`); toast(r.jobs ? `أُرسلت ${r.jobs} تذكرة` : r.message, 'ok'); load(); }), 'sp'),
        btn('خصم', () => openForm('خصم', [{name: 'amount', label: 'مبلغ الخصم', type: 'number', required: true, value: o.discount}, {name: 'reason', label: 'السبب', required: true}], async v => { await POST(`/api/orders/${id}/discount`, v); load(); }), 'sp'),
        o.customer_id && can('pos', 'create') ? btn('⭐ نقاط', async () => {
          const c = (await GET('/api/customers/' + o.customer_id)).customer, pv = c.point_value || 50, room = Math.max(0, Math.floor((o.subtotal - o.discount) / pv)), mx = Math.min(c.points, room);
          openForm('استبدال نقاط الولاء', [{name: 'points', label: `عدد النقاط (رصيده ${c.points} نقطة، كل نقطة = ${money(pv)}، الحد الأقصى لهذا الطلب ${mx})`, type: 'number', value: o.points_used || 0, required: true}],
            async v => { await POST(`/api/orders/${id}/redeem`, {points: v.points}); toast(v.points ? 'تم تطبيق الخصم' : 'أُلغي استبدال النقاط', 'ok'); load(); }, 'تطبيق');
        }, 'sp') : null,
        btn('عميل', async () => { const c = (await GET('/api/customers')).customers; openForm('ربط عميل', [{name: 'customer_id', label: 'العميل', type: 'select', options: c.map(x => [x.id, x.name])}], async v => { await POST(`/api/orders/${id}/customer`, v); load(); }); }, 'sp'));
      if (o.remaining > 0) view.append(acts, btn('💵 دفع', () => payDialog(), 'ok block'), btn('إلغاء الطلب', () => openForm('إلغاء الطلب', [{name: 'reason', label: 'السبب', required: true}], async v => { const r = await POST(`/api/orders/${id}/cancel`, v); toast(r.status === 'cancelled' ? 'أُلغي الطلب' : 'أُرسل طلب الإلغاء للاعتماد', 'ok'); load(); }), 'bad block'));
      else view.append(acts);
    }
    if (o.status === 'pending_review') view.append(h('div', {class: 'row'}, btn('قبول الطلب', () => act(async () => { await POST(`/api/orders/${id}/accept`, {accept: true}); load(); }), 'ok sp'), btn('رفض', () => act(async () => { await POST(`/api/orders/${id}/accept`, {accept: false}); load(); }), 'bad sp')));
    if (o.status === 'cancel_requested') view.append(h('div', {class: 'note'}, 'طلب إلغاء: ' + (o.cancel_reason || '')), can('pos', 'approve') ? h('div', {class: 'row'}, btn('اعتماد الإلغاء', () => act(async () => { await POST(`/api/orders/${id}/cancel-decision`, {approve: true}); load(); }), 'bad sp'), btn('رفض الإلغاء', () => act(async () => { await POST(`/api/orders/${id}/cancel-decision`, {approve: false}); load(); }), 'sp')) : null);
    if (o.status === 'completed') {
      view.append(btn('🖨 طباعة الفاتورة', () => printReceipt(o), 'block'));
      if (can('pos', 'approve')) view.append(btn('إرجاع / استرداد', () => openForm('إرجاع', [{name: 'amount', label: 'المبلغ المسترد', type: 'number', required: true}, {name: 'reason', label: 'السبب', required: true}, {name: 'method', label: 'طريقة الإرجاع', type: 'select', options: Object.entries(METHODS)}],
        async v => { await POST(`/api/orders/${id}/return`, v); toast('سُجّل الإرجاع', 'ok'); load(); }), 'block'));
    }
    clear(picker);
    if (editable) {
      const sel = h('select', {onchange: e => { cat = e.target.value; drawProducts(); }}, h('option', {value: ''}, 'كل التصنيفات'), cats.map(c => h('option', {value: c.id}, c.name)));
      const search = h('input', {placeholder: 'بحث عن منتج', oninput: e => { q = e.target.value; drawProducts(); }});
      picker.append(h('h2', {}, 'إضافة منتجات'), h('div', {class: 'row'}, h('div', {style: 'flex:1'}, search), h('div', {style: 'flex:1'}, sel)), h('div', {class: 'grid', id: 'plist', style: 'margin-top:8px'}));
      drawProducts();
    }
  }
  function drawProducts() {
    const box = $('#plist'); if (!box) return; clear(box);
    products.filter(p => (!cat || String(p.category_id) === cat) && (!q || p.name.includes(q))).forEach(p =>
      box.append(h('button', {class: 'btn', style: 'flex-direction:column;min-height:64px', onclick: () => act(async () => { await POST(`/api/orders/${id}/items`, {product_id: p.id, qty: 1}); load(); })}, h('b', {}, p.name), h('small', {class: 'muted'}, money(p.price)))));
  }
  function payDialog() {
    const rows = h('div', {}); const lines = [];
    function addLine(amount) {
      const sel = h('select', {}, Object.entries(METHODS).map(([k, v]) => h('option', {value: k}, v))), amt = h('input', {type: 'number', value: amount, dir: 'ltr', inputmode: 'numeric'});
      const row = h('div', {class: 'row', style: 'margin-bottom:6px'}, h('div', {style: 'flex:1'}, sel), h('div', {style: 'flex:1'}, amt)); lines.push({sel, amt}); rows.append(row);
    }
    addLine(o.remaining);
    const m = modal('الدفع — المتبقي ' + money(o.remaining), h('div', {}, rows, btn('+ تقسيم الدفع', () => addLine(0), 'sm'),
      btn('تأكيد الدفع', async () => { const r = await act(() => POST(`/api/orders/${id}/pay`, {payments: lines.filter(l => Number(l.amt.value) > 0).map(l => ({method: l.sel.value, amount: Number(l.amt.value)}))})); if (r) { m.close(); toast(r.completed ? 'اكتمل الدفع' : 'متبقي ' + money(r.remaining), 'ok'); load(); } }, 'ok block')));
  }
  clear(root).append(view, picker);
  try {
    if (can('products', 'view')) { const [p, c] = await Promise.all([GET('/api/products'), GET('/api/categories')]); products = p.products; cats = c.categories; }
    await load();
  } catch (e) { fail(e); }
}});

function printReceipt(o) {
  const w = h('div', {class: 'receipt'}, h('div', {style: 'text-align:center;font-weight:bold'}, state.business), h('div', {style: 'text-align:center'}, o.number + ' — ' + fdt(o.completed_at)), h('hr'),
    ...o.items.map(i => h('div', {style: 'display:flex;justify-content:space-between'}, h('span', {}, `${num(i.qty, 2)} × ${i.name}`), h('span', {}, num(i.qty * i.price, 0)))), h('hr'),
    o.discount ? h('div', {style: 'display:flex;justify-content:space-between'}, h('span', {}, 'الخصم'), h('span', {}, '-' + num(o.discount, 0))) : null,
    h('div', {style: 'display:flex;justify-content:space-between;font-weight:bold'}, h('span', {}, 'الإجمالي'), h('span', {}, money(o.total))), h('div', {style: 'text-align:center;margin-top:8px'}, 'شكراً لزيارتكم'));
  const m = modal('الفاتورة', h('div', {}, w, btn('طباعة', () => { document.body.classList.add('printing'); const r = h('div', {id: 'printarea'}, w.cloneNode(true)); document.body.append(r); window.print(); setTimeout(() => r.remove(), 500); }, 'pri block')));
}

/* ---------------- products ---------------- */
page('products', {title: 'المنتجات', icon: '🍹', perm: ['products', 'view'], async render(root) {
  const [pr, ca] = await Promise.all([GET('/api/products'), GET('/api/categories')]);
  const items = can('inventory', 'view') ? (await GET('/api/inventory/items')).items : [];
  const showCost = can('products', 'edit');
  function edit(p) {
    const fields = [{name: 'name', label: 'الاسم', required: true, value: p && p.name}, {name: 'price', label: 'السعر', type: 'number', required: true, value: p && p.price},
      {name: 'category_id', label: 'التصنيف', type: 'select', options: [['', 'بدون'], ...ca.categories.map(c => [c.id, `${c.name} (${T[c.department]})`])], value: p && p.category_id}];
    if (showCost) fields.push({name: 'cost', label: 'الكلفة (تُحسب من الوصفة إن وُجدت)', type: 'number', value: p && p.cost});
    const recipe = p && p.recipe ? p.recipe.map(r => ({...r})) : [];
    const recBox = h('div', {});
    function drawRec() {
      clear(recBox);
      if (!items.length) return;
      recBox.append(h('h3', {}, 'الوصفة (تُخصم من المخزون عند اكتمال البيع)'), ...recipe.map((r, i) => h('div', {class: 'row', style: 'margin-bottom:6px'}, h('div', {style: 'flex:2'}, h('select', {onchange: e => r.item_id = Number(e.target.value)}, items.map(it => h('option', {value: it.id, selected: it.id === r.item_id}, `${it.name} (${it.unit})`)))),
        h('div', {style: 'flex:1'}, h('input', {type: 'number', value: r.qty, dir: 'ltr', oninput: e => r.qty = Number(e.target.value)})), btn('✕', () => { recipe.splice(i, 1); drawRec(); }, 'sm'))),
        btn('+ مكوّن', () => { recipe.push({item_id: items[0].id, qty: 1}); drawRec(); }, 'sm'));
    }
    drawRec();
    const m = openForm(p ? 'تعديل منتج' : 'منتج جديد', fields, async v => {
      if (v.category_id === '' || v.category_id == null) v.category_id = null;
      if (items.length) v.recipe = recipe.filter(r => r.qty > 0);
      if (p) await PATCH('/api/products/' + p.id, v); else await POST('/api/products', v);
      toast('تم الحفظ', 'ok'); PAGES.products.render(root);
    });
    m.el.querySelector('form').insertBefore(recBox, m.el.querySelector('form button[type=submit]'));
  }
  const cols = [{t: 'المنتج', k: 'name'}, {t: 'التصنيف', k: 'category_name'}, {t: 'القسم', f: r => T[r.department]}, {t: 'السعر', f: r => money(r.price)}];
  if (showCost) cols.push({t: 'الكلفة', f: r => money(r.cost_calc)}, {t: 'الهامش', f: r => r.margin_pct + '%'});
  cols.push({t: '', f: r => h('div', {class: 'row'}, can('products', 'edit') ? btn('تعديل', () => edit(r), 'sm') : '', can('products', 'delete') ? btn('أرشفة', () => confirmBox('أرشفة المنتج؟', async () => { await act(() => DEL('/api/products/' + r.id)); PAGES.products.render(root); }), 'sm') : '')});
  clear(root).append(h('div', {class: 'row sb'}, h('h1', {}, 'المنتجات'), h('div', {class: 'row'},
    can('products', 'create') ? btn('+ تصنيف', () => openForm('تصنيف جديد', [{name: 'name', label: 'الاسم', required: true}, {name: 'department', label: 'القسم', type: 'select', options: [['mini_bar', 'المشروبات والحلويات'], ['hookah', 'الأركيلة']]}], async v => { await POST('/api/categories', v); PAGES.products.render(root); }), 'sm') : '',
    can('products', 'create') ? btn('+ منتج', () => edit(null), 'sm pri') : '')), h('div', {class: 'card'}, table(cols, pr.products, 'لا توجد منتجات بعد')));
}});

/* ---------------- customers ---------------- */
page('customers', {title: 'العملاء', icon: '👥', perm: ['customers', 'view'], async render(root) {
  const list = h('div', {class: 'card'}), q = h('input', {placeholder: 'بحث بالاسم أو الهاتف'});
  async function load() {
    const c = (await GET('/api/customers?q=' + encodeURIComponent(q.value))).customers;
    clear(list).append(table([{t: 'الاسم', f: r => h('a', {style: 'color:var(--acc2);cursor:pointer', onclick: () => detail(r.id)}, r.name)}, {t: 'الهاتف', f: r => h('span', {class: 'num'}, r.phone || '')}, {t: 'الزيارات', k: 'visits'}, {t: 'النقاط', k: 'points'}, {t: 'المستوى', f: r => badge(r.vip_tier, r.vip_tier === 'عادي' ? '' : 'acc')}], c, 'لا يوجد عملاء'));
  }
  async function detail(id) {
    const c = (await GET('/api/customers/' + id)).customer;
    const m = modal(c.name, h('div', {}, h('p', {}, 'الهاتف: ', h('span', {class: 'num'}, c.phone || '-'), c.birthday ? '   🎂 ' + c.birthday : '', c.marketing_opt_out ? '   🔕 لا يستلم رسائل تسويقية' : ''),
      h('div', {class: 'grid'}, stat('ساعات اللعب', c.gaming_hours), stat('إجمالي الإنفاق', money(c.total_spent)), stat('النقاط', c.points, `قيمة النقطة ${money(c.point_value)}`), stat('المستوى', c.vip_tier)),
      c.favorites.length ? h('p', {}, 'المفضلات: ' + c.favorites.map(f => f.name).join('، ')) : null, h('p', {class: 'small muted'}, 'آخر زيارة: ' + (fdt(c.last_visit) || '-')),
      c.ledger && c.ledger.length ? h('div', {}, h('h3', {}, 'سجل النقاط'), table([{t: 'التاريخ', f: r => fdt(r.created_at)}, {t: 'السبب', k: 'reason'}, {t: 'النقاط', f: r => h('b', {class: 'num', style: 'color:' + (r.delta > 0 ? 'var(--ok)' : 'var(--bad)')}, (r.delta > 0 ? '+' : '') + r.delta)}], c.ledger)) : null,
      can('customers', 'edit') ? btn('تعديل البيانات', () => { m.close(); openForm('تعديل العميل', custFields(c), async v => { await PATCH('/api/customers/' + id, v); toast('تم الحفظ', 'ok'); load(); }); }, 'block') : null));
  }
  const custFields = c => [{name: 'name', label: 'الاسم', required: true, value: c ? c.name : ''}, {name: 'phone', label: 'الهاتف', value: c ? c.phone || '' : ''}, {name: 'birthday', label: 'تاريخ الميلاد (اختياري)', value: c ? c.birthday || '' : '', placeholder: '1998-05-21 أو 05-21', hint: 'يُستخدم لتهنئة الزبون وإرسال عرض بمناسبة عيد ميلاده.'},
    {name: 'notes', label: 'ملاحظات', type: 'textarea', value: c ? c.notes || '' : ''}, {name: 'marketing_opt_out', label: 'لا يريد استلام رسائل تسويقية', type: 'checkbox', value: c ? !!c.marketing_opt_out : false}];
  q.addEventListener('input', load);
  clear(root).append(h('div', {class: 'row sb'}, h('h1', {}, 'العملاء'), can('customers', 'create') ? btn('+ عميل', () => openForm('عميل جديد', custFields(null), async v => { await POST('/api/customers', v); load(); }), 'sm pri') : null), q, h('div', {style: 'height:10px'}), list);
  await load();
}});
