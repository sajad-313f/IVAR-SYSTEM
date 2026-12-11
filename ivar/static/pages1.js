'use strict';
/* Home, lounge map & sessions, POS, products, customers */
const cleanups = [];
function live(fn, ms) { const t = setInterval(fn, ms); cleanups.push(() => clearInterval(t)); }

/* ---------------- home ---------------- */

const hr12 = n => (n % 12 || 12) + (n >= 12 ? ' م' : ' ص');
const pct = (a, b) => b > 0 ? Math.round((a - b) / b * 100) : null;
page('home', {title: 'الرئيسية', icon: '🏠', perm: ['dashboard', 'view'], async render(root) {
  const d = await GET('/api/dashboard');
  let devs = []; if (can('devices', 'view')) { try { devs = (await GET('/api/devices')).devices; } catch (e) { /* no device permission */ } }
  const first = state.user.full_name.split(' ')[0];
  const out = [h('section', {class: 'home-gaming-hero'},
     h('div', {class: 'home-greeting'}, h('span', {class: 'home-greeting-kicker'}, 'مرحباً بك'), h('h1', {}, first)),
     h('div', {class: 'lounge-laptop'},
       h('div', {class: 'laptop-screen'},
         h('span', {class: 'laptop-screen-tag'}, 'صالة ألعاب'),
         h('strong', {class: 'laptop-hall-name'}, state.business),
         h('span', {class: 'laptop-screen-date'}, p4DateLong(today()))),
       h('div', {class: 'laptop-base'})))];
  const qa = ['lounge', 'pos', 'kitchen', 'bookings', 'customers', 'tournaments', 'marketing', 'reports'].filter(id => allowed(id)).slice(0, 8);
  if (qa.length) out.push(h('div', {class: 'qa'}, qa.map(id => h('a', {href: '#/' + id}, iconTile(PAGES[id].icon), PAGES[id].title))));
  const kpi = (label, value, series, color, delta, ic) => h('div', {class: 'kpi'}, h('div', {class: 'l'}, ic, label), h('div', {class: 'v num'}, value),
    delta != null ? h('div', {class: 'd ' + (delta >= 0 ? 'up' : 'dn')}, (delta >= 0 ? '▲ ' : '▼ ') + Math.abs(delta) + '% عن أمس') : null, series ? sparkline(series, color) : null);
  const summaryKpis = [];
  if (can('sessions', 'view')) summaryKpis.push(kpi('جلسات جارية', can('devices', 'view') ? `${d.active_sessions} / ${d.devices}` : d.active_sessions, null, null, null, '🎮'));
  if (can('pos', 'view')) summaryKpis.push(kpi('طلبات مفتوحة', d.open_orders, null, null, null, '🧾'), kpi('طلبات QR بانتظارك', d.pending_qr, null, null, null, '📱'));
  if (can('devices', 'view')) summaryKpis.push(kpi('أجهزة معطّلة', d.broken_devices, null, null, null, '🛠'));
  if (summaryKpis.length) out.push(h('div', {class: 'kpis'}, ...summaryKpis));
  const insights = [];
  if (d.today) {
    const t = d.today, w = d.week, rv = w.map(x => x.revenue), yest = w[5] ? w[5].revenue : 0, dl = pct(t.revenue, yest);
    out.push(h('div', {class: 'kpis'}, kpi('إيراد اليوم', money(t.revenue), rv, '#22d3ee', dl, '💰'), kpi('الربح الإجمالي', money(t.gross_profit), w.map(x => x.gross_profit), '#34d399', null, '📈'),
      kpi('عدد الفواتير', t.orders, w.map(x => x.orders), '#8b5cf6', null, '🧾'), kpi('متوسط الفاتورة', money(t.avg_invoice), null, null, null, '🧮')));
    const occ = devs.filter(x => x.state === 'occupied').length, av = devs.filter(x => x.state === 'available').length, oth = devs.filter(x => x.state === 'paused' || x.state === 'reserved').length, br = devs.filter(x => x.state === 'broken').length;
    const left = h('div', {class: 'card'}, h('h3', {}, 'إيراد آخر 7 أيام'), areaChart(rv, w.map(x => x.from.slice(5).replace('-', '/'))));
    if (can('devices', 'view')) {
      const right = h('div', {class: 'card'}, h('h3', {}, 'حالة الأجهزة الآن'), devs.length ? h('div', {class: 'ringwrap'}, ring([{v: occ, c: '#22d3ee'}, {v: oth, c: '#fbbf24'}, {v: av, c: '#34d399'}, {v: br, c: '#fb7185'}], occ, 'مشغول'),
        h('div', {class: 'small', style: 'display:grid;gap:6px'}, [['#22d3ee', 'مشغول', occ], ['#34d399', 'متاح', av], ['#fbbf24', 'متوقف/محجوز', oth], ['#fb7185', 'معطّل', br]].map(([c, l, n]) => h('div', {}, h('span', {style: `display:inline-block;width:9px;height:9px;border-radius:50%;background:${c};margin-inline-end:7px`}), `${l}: ${n}`)))) : h('div', {class: 'muted'}, 'لا توجد أجهزة بعد.'));
      out.push(h('div', {class: 'split'}, left, right));
    } else out.push(left);
    if (d.hours && d.hours.some(Boolean)) {
      const mx = Math.max(...d.hours), top = new Set([...d.hours.keys()].sort((a, b) => d.hours[b] - d.hours[a]).slice(0, 3));
      out.push(h('div', {class: 'card'}, h('h3', {}, 'أوقات الذروة (آخر 14 يوماً)'), h('div', {class: 'hours'}, d.hours.map((v, i) => h('i', {class: top.has(i) && v ? 'pk' : '', style: `height:${Math.max(4, v / mx * 100)}%`, title: hr12(i) + ': ' + v + ' فاتورة'}))),
        h('div', {class: 'hl'}, [0, 6, 12, 18, 23].map(i => h('span', {}, hr12(i))))));
      const best = [...d.hours.keys()].sort((a, b) => d.hours[b] - d.hours[a])[0];
      insights.push(['⏰', `ذروة الزبائن عندك عادةً حوالي الساعة ${hr12(best)}. خلّي الموظفين الكافيين بهالوقت.`]);
    }
    if (dl != null && Math.abs(dl) >= 10) insights.push([dl > 0 ? '🚀' : '📉', dl > 0 ? `إيراد اليوم أعلى من أمس بنسبة ${dl}%.` : `إيراد اليوم أقل من أمس بنسبة ${Math.abs(dl)}% (قد يكون اليوم لم ينتهِ بعد).`]);
    if (d.top_products && d.top_products.length) {
      const mxr = Math.max(1, ...d.top_products.map(x => x.revenue));
      out.push(h('div', {class: 'card'}, h('h3', {}, 'الأكثر مبيعاً اليوم'), h('div', {class: 'rank'}, d.top_products.map(x => h('div', {class: 'r'}, h('span', {}, `${x.name} × ${num(x.units, 0)}`), h('b', {class: 'num'}, money(x.revenue)), h('div', {class: 'prog'}, h('i', {style: `width:${Math.max(4, x.revenue / mxr * 100)}%`}))))))); 
    }
  }
  if (d.low_stock) insights.push(['📦', `${d.low_stock} مادة تحت الحد الأدنى للمخزون. `, ['inventory', 'عرض المخزون']]);
  if (d.pending_bookings) insights.push(['📅', `${d.pending_bookings} طلب حجز بانتظار تأكيدك. `, ['bookings', 'عرض الحجوزات']]);
  if (d.pending_qr) insights.push(['📱', `${d.pending_qr} طلب من الزبائن (QR) بانتظار القبول. `, ['pos', 'فتح الكاشير']]);
  if (d.birthdays_today) insights.push(['🎂', `${d.birthdays_today} من زبائنك عيد ميلادهم اليوم. أرسل لهم تهنئة. `, ['marketing', 'التسويق']]);
  if (d.broken_devices) insights.push(['🛠', `${d.broken_devices} جهاز معطّل. `, ['lounge', 'الصالة']]);
  if (can('devices', 'view') && d.devices === 0) insights.unshift(['🚀', 'ابدأ بإضافة الأجهزة من صفحة الصالة، ثم المنتجات من صفحة المنتجات. ', ['lounge', 'الصالة']]);
  out.push(h('div', {class: 'card'}, h('h3', {}, '✨ ملاحظات ذكية'), insights.length ? insights.map(([ic, t, l]) => h('div', {class: 'insight'}, iconTile(ic), h('p', {}, t, l ? h('a', {href: '#/' + l[0]}, l[1]) : null))) : h('div', {class: 'muted'}, 'كل شيء على ما يرام. لا توجد تنبيهات الآن.')));
  clear(root).append(...out);
}});

/* ---------------- POS ---------------- */
page('pos', {title: 'الكاشير', icon: '🧾', perm: ['pos', 'view'], async render(root) {
  let tab = 'open', reg = null;
  const head = h('div', {}), list = h('div', {});
  async function loadReg() {
    reg = can('checkout', 'view') ? (await GET('/api/register')).register : null;
    drawHead();
  }
  async function cancelSettings() {
    try {
      const d = await GET('/api/register/cancel-security');
      const body = h('div', {}, h('p', {class: 'small muted'}, d.pin_configured ? 'رمز الإلغاء مفعّل. يمكنك تغييره مباشرة دون إدخال الرمز القديم.' : 'عيّن رمزاً سرياً قبل السماح بإلغاء الطلبات.'));
      body.append(btn('تعيين / تغيير رمز الإلغاء', () => openForm('رمز إلغاء الطلبات', [{name: 'pin', label: 'رمز من 4 إلى 12 رقماً', required: true, placeholder: '••••'}], async v => {
        await PUT('/api/register/cancel-pin', v); toast('تم تحديث رمز الإلغاء', 'ok'); cancelSettings();
      }, 'حفظ الرمز'), 'pri block'));
      body.append(h('h3', {}, 'السماح للموظفين بإلغاء الطلبات'));
      body.append(d.users.length ? d.users.map(u => h('div', {class: 'row sb card'}, h('div', {}, h('b', {}, u.name), h('div', {class: 'small muted'}, u.job === 'cashier' ? 'كاشير' : 'موظف')),
        btn(u.can_cancel ? 'إلغاء الصلاحية' : 'منح صلاحية الإلغاء', async () => {
          await PUT('/api/register/cancel-permissions/' + u.id, {enabled: !u.can_cancel}); toast('تم تحديث الصلاحية', 'ok'); cancelSettings();
        }, u.can_cancel ? 'sm bad' : 'sm pri'))) : h('p', {class: 'muted'}, 'لا توجد حسابات موظفين نشطة.'));
      modal('إعدادات إلغاء الطلبات', body);
    } catch (e) { fail(e); }
  }
  async function beginClose() {
    const check = await GET('/api/register/open-orders');
    if (check.orders.length) {
      const rows = check.orders.map(o => h('div', {class: 'row sb card'}, h('div', {}, h('b', {}, 'طلب ' + o.number),
        h('div', {class: 'small muted'}, (o.device_name || o.cashier || 'بدون طاولة') + ' • ' + (o.status === 'pending_review' ? 'QR بانتظار القبول' : 'مفتوح'))),
        h('a', {href: '#/order/' + o.id, class: 'btn sm pri'}, 'فتح الطلب')));
      modal('لا يمكن إغلاق الصندوق', h('div', {}, h('p', {class: 'note warn-note'}, 'باقي ' + check.orders.length + ' طلب مفتوح. لازم تحسم كل طلب وحده: تكمله بالدفع أو تلغيه بسبب ورمز الإلغاء. ماكو إلغاء جماعي.'), rows));
      return;
    }
    openForm('إغلاق الصندوق', [{name: 'counted_amount', label: 'النقد المعدود فعلياً بالدرج (المتوقع ' + money(reg.expected) + ')', type: 'number', required: true}, {name: 'note', label: 'ملاحظة (اختياري)'}],
      async v => {
        const r = await POST('/api/register/close', v); await loadReg();
        if (r.report && typeof p6ShowReport === 'function') p6ShowReport(r.report);
        else modal('تم إغلاق الصندوق', h('p', {}, 'تم إغلاق الصندوق وحفظ التقرير.'));
      }, 'إغلاق وطباعة التقرير');
  }
  function drawHead() {
    clear(head);
    if (!can('checkout', 'view')) return;
    const manager = ['owner', 'manager', 'developer_super_admin'].includes(state.user.role);
    const settingsBtn = manager && can('checkout', 'create') ? btn('🔐 إعدادات الإلغاء', cancelSettings, 'sm') : null;
    if (!reg) head.append(h('div', {class: 'note'}, 'الصندوق مغلق. افتح الصندوق لاستلام الدفعات. ',
      can('checkout', 'create') ? btn('فتح الصندوق', () => openForm('فتح الصندوق', [{name: 'opening_amount', label: 'الرصيد الافتتاحي (نقداً)', type: 'number', value: 0}], async v => { await POST('/api/register/open', v); loadReg(); }), 'sm pri') : null,
      settingsBtn));
    else head.append(h('div', {class: 'card row sb'}, h('div', {}, h('b', {}, 'الصندوق مفتوح'), h('div', {class: 'small muted'}, 'نقد متوقع: ' + money(reg.expected) + ' • مبيعات: ' + money(reg.all_sales) + (reg.till_out ? ' • مأخوذ من الدخل: ' + money(reg.till_out) : ''))),
      h('div', {class: 'row'}, settingsBtn, can('checkout', 'create') ? btn('إغلاق الصندوق', beginClose, 'sm') : null)));
  }
  let listLoading = false, lastListAt = 0;
  const listMeta = h('div', {class: 'pos-list-meta small muted'}, 'جاري تحميل الطلبات…');
  async function loadList() {
    if (listLoading || document.hidden) return;
    listLoading = true;
    try {
      const o = (await GET('/api/orders?status=' + tab)).orders || [];
      const next = table([{t: 'الطلب / الطاولة', f: r => h('div', {}, h('a', {href: '#/order/' + r.id, style: 'color:var(--acc2);font-weight:800'}, r.number), h('div', {class: 'small muted'}, r.device_name || (r.source === 'qr' ? ((r.note || '').split('|')[1] || '').trim() : 'بدون طاولة')))}, {t: 'الكاشير', k: 'cashier'}, {t: 'البنود', k: 'items_count'}, {t: 'المجموع', f: r => money(r.total)},
        {t: 'الحالة', f: r => statusBadge(r.status)}, {t: 'ملاحظة', k: 'note'}], o, 'لا توجد طلبات في هذا القسم');
      list.replaceChildren(next);
      lastListAt = Date.now();
      listMeta.textContent = `تم التحديث ${new Date(lastListAt).toLocaleTimeString('ar-IQ', {hour:'2-digit',minute:'2-digit'})} · ${o.length} طلب`;
      listMeta.classList.remove('is-stale');
    } catch (e) {
      listMeta.textContent = 'تعذر تحديث الطلبات — نحتفظ بالقائمة الحالية ونحاول مجدداً';
      listMeta.classList.add('is-stale');
    } finally { listLoading = false; }
  }
  const tabBar = h('div', {});
  function drawTabs() {
    clear(tabBar).append(tabs([['open', 'المفتوحة'], ['pending', 'طلبات QR'], ['today', 'اليوم']], tab, async k => {
      if (tab === k) return;
      tab = k;
      drawTabs();
      await loadList();
    }));
  }
  drawTabs();
  const posHero = h('section', {class: 'pos-hero'},
    h('div', {class: 'pos-hero-top'}, h('div', {class: 'pos-eyebrow'}, h('span', {class: 'pos-live-dot'}), ' IVAR GAMING · POINT OF SALE'),
      h('div', {class: 'pos-hero-title'}, h('div', {}, h('h1', {}, 'الكاشير'), h('p', {}, 'كل طلبات القاعة ومدفوعاتها بمكان واحد')),
        h('div', {class: 'pos-hero-mark'}, '🧾'))),
    h('div', {class: 'pos-hero-foot'}, h('span', {}, 'إدارة الطلبات'), h('span', {}, 'متابعة مباشرة كل 15 ثانية')));
  const listCard = h('section', {class: 'pos-orders-card'},
    h('div', {class: 'pos-orders-head'}, h('div', {}, h('h2', {}, 'طلبات القاعة'), h('p', {}, 'تابع الطلبات المفتوحة وطلبات QR وطلبات اليوم')),
      can('pos', 'create') ? btn('📱 رموز QR', async () => {
        try {
          const ds = (await GET('/api/devices')).devices || [];
          if (!ds.length) return toast('أضف الطاولات أولاً من قسم الطاولات.', 'err');
          const base = (location.pathname.match(/^\/c\/[^/]+/) || [''])[0];
          const lounge = state.slug || 'main';
          const links = ds.map(d => {
            if (!d.qr_token) throw new Error('رمز QR غير موجود للطاولة ' + d.name + '؛ حدّث قاعدة البيانات أولاً.');
            const url = location.origin + base + '/public-order.html?token=' + encodeURIComponent(d.qr_token);
            const img = 'https://api.qrserver.com/v1/create-qr-code/?size=220x220&data=' + encodeURIComponent(url);
            return h('div', {class: 'card', style: 'text-align:center'}, h('b', {}, d.name), h('img', {src: img, alt: 'QR ' + d.name, width: 180, height: 180, style: 'display:block;margin:10px auto;max-width:100%'}), h('a', {href: url, target: '_blank', class: 'small'}, 'فتح صفحة الطلب'), btn('🖨 طباعة QR', () => { const w = window.open('', '_blank'); if (!w) return toast('اسمح بفتح النوافذ للطباعة', 'err'); const safeName = String(d.name).replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch])); w.document.write('<title>QR</title><img style="width:70mm;height:70mm" src="' + img + '"><h2>' + safeName + '</h2>'); w.document.close(); w.print(); }, 'sm'));
          });
          modal('رموز QR للطاولات', h('div', {}, h('p', {class: 'muted small'}, 'امسح الرمز لفتح قائمة الطلبات الخاصة بالطاولة. اطبع كل رمز وضعه على طاولته.'), h('div', {class: 'grid'}, links)));
        } catch (e) { toast(e.message, 'err'); }
      }, 'sm') : null,can('pos', 'create') ? btn('+ طلب جديد', async () => {
        try {
          const ds = (await GET('/api/devices')).devices || [];
          const opened = ds.filter(d => d.order || d.session);
          if (!opened.length) return toast('ماكو طاولات مفتوحة حالياً. افتح طاولة من قسم الطاولات أولاً.', 'err');
          const choices = h('div', {class: 'grid'}, opened.map(d => h('button', {class: 'btn', type: 'button', onclick: async () => {
            const r = await act(() => POST('/api/devices/' + d.id + '/order', {}));
            if (r) { location.hash = '#/order/' + r.id; }
          }}, '🎮 ' + d.name, h('small', {class: 'muted'}, d.order ? 'طلب ' + d.order.number : 'جلسة مفتوحة — إنشاء طلب'))));
          modal('اختيار الطاولة المفتوحة', h('div', {}, h('p', {class: 'muted'}, 'اختَر الطاولة حتى تضيف الأصناف على فاتورتها الحالية.'), choices));
        } catch (e) { toast(e.message, 'err'); }
      }, 'pri') : null),
    tabBar, listMeta, list);
  clear(root).append(posHero, h('section', {class: 'pos-register-wrap'}, head), listCard);
  await loadReg(); await loadList();
  live(loadList, 15000);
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
        {t: '', f: r => editable && r.kind !== 'session' ? (o.can_cancel ? btn('✕', () => openForm(`إلغاء «${r.name}» من الفاتورة`, [{name: 'reason', label: 'السبب (إلزامي)', required: true}, {name: 'pin', label: 'رمز الإلغاء', required: true, type: 'password'}], async v => { await DEL(`/api/orders/${id}/items/${r.id}?reason=` + encodeURIComponent(v.reason) + '&pin=' + encodeURIComponent(v.pin)); toast('أُلغي الصنف', 'ok'); load(); }, 'إلغاء الصنف'), 'sm bad') : h('span', {class: 'muted', title: 'الإلغاء من المدير فقط'}, '🔒')) : ''}], o.items, 'لا توجد بنود'),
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
        can('checkout', 'create') ? btn('خصم', () => openForm('خصم', [{name: 'amount', label: 'مبلغ الخصم', type: 'number', required: true, value: o.discount}, {name: 'reason', label: 'السبب', required: true}], async v => { await POST(`/api/orders/${id}/discount`, v); load(); }), 'sp') : null,
        can('checkout', 'create') && can('offers', 'view') ? btn('🎁 تطبيق عرض', async () => { const offers = (await GET('/api/offers')).offers.filter(x => x.status === 'published'); if (!offers.length) return toast('لا توجد عروض منشورة', 'err'); openForm('تطبيق عرض على الطلب', [{name: 'offer_id', label: 'العرض', type: 'select', required: true, options: offers.map(x => [x.id, x.name + ' — ' + money(x.price)])}], async v => { const r = await POST('/api/orders/' + id + '/offer', {offer_id: Number(v.offer_id)}); toast('تم تطبيق العرض والخصم ' + money(r.discount), 'ok'); load(); }, 'تطبيق العرض'); }, 'sp') : null,
        o.customer_id && can('checkout', 'create') ? btn('⭐ نقاط', async () => {
          const c = (await GET('/api/customers/' + o.customer_id)).customer, pv = c.point_value || 50, room = Math.max(0, Math.floor((o.subtotal - o.discount) / pv)), mx = Math.min(c.points, room);
          openForm('استبدال نقاط الولاء', [{name: 'points', label: `عدد النقاط (رصيده ${c.points} نقطة، كل نقطة = ${money(pv)}، الحد الأقصى لهذا الطلب ${mx})`, type: 'number', value: o.points_used || 0, required: true}],
            async v => { await POST(`/api/orders/${id}/redeem`, {points: v.points}); toast(v.points ? 'تم تطبيق الخصم' : 'أُلغي استبدال النقاط', 'ok'); load(); }, 'تطبيق');
        }, 'sp') : null,
        btn('عميل', async () => { const c = (await GET('/api/customers')).customers; openForm('ربط عميل', [{name: 'customer_id', label: 'العميل', type: 'select', options: c.map(x => [x.id, x.name])}], async v => { await POST(`/api/orders/${id}/customer`, v); load(); }); }, 'sp'));
      view.append(acts);
      if (o.remaining > 0) view.append(can('checkout', 'create') ? btn('💵 دفع', () => p5Pay(o, () => load()), 'ok block') : h('div', {class: 'note'}, 'المحاسبة وقبض المبلغ من الكاشير أو المدير.'));
      // Empty orders must also be cancellable; otherwise they can block register close forever.
      if (o.paid === 0) view.append(o.can_cancel
        ? btn('إلغاء الطلب', () => openForm('إلغاء الطلب', [{name: 'reason', label: 'سبب الإلغاء (إلزامي)', required: true}, {name: 'pin', label: 'رمز الإلغاء', required: true, type: 'password'}], async v => { await POST(`/api/orders/${id}/cancel`, v); toast('أُلغي الطلب', 'ok'); load(); }, 'إلغاء الطلب'), 'bad block')
        : h('div', {class: 'small muted'}, '🔒 إلغاء الطلب أو أي صنف منه من المدير فقط.'));
    }
    if (o.status === 'pending_review') view.append(h('div', {class: 'row'}, btn('قبول الطلب', () => act(async () => { await POST(`/api/orders/${id}/accept`, {accept: true}); load(); }), 'ok sp'), o.can_cancel ? btn('رفض', () => openForm('رفض طلب QR', [{name: 'reason', label: 'سبب الرفض', required: true}, {name: 'pin', label: 'رمز الإلغاء', required: true, type: 'password'}], async v => { await POST(`/api/orders/${id}/accept`, {...v, accept: false}); load(); }, 'رفض الطلب'), 'bad sp') : null));
    if (o.status === 'cancel_requested') view.append(h('div', {class: 'note'}, 'طلب إلغاء: ' + (o.cancel_reason || '')), o.can_cancel ? h('div', {class: 'row'}, btn('اعتماد الإلغاء', () => openForm('اعتماد إلغاء الطلب', [{name: 'pin', label: 'رمز الإلغاء', required: true, type: 'password'}], async v => { await POST(`/api/orders/${id}/cancel-decision`, {...v, approve: true}); load(); }, 'اعتماد الإلغاء'), 'bad sp'), btn('رفض الإلغاء', () => act(async () => { await POST(`/api/orders/${id}/cancel-decision`, {approve: false}); load(); }), 'sp')) : null);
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
  clear(root).append(view, picker);
  try {
    if (can('products', 'view')) { const [p, c] = await Promise.all([GET('/api/products'), GET('/api/categories')]); products = p.products; cats = c.categories; }
    await load();
  } catch (e) { fail(e); }
}});

/* ---------------- products ---------------- */
page('products', {title: 'المنتجات', icon: '🍹', perm: ['products', 'view'], async render(root) {
  const [pr, ca] = await Promise.all([GET('/api/products'), GET('/api/categories')]);
  const items = can('inventory', 'view') ? (await GET('/api/inventory/items')).items : [];
  const showCost = can('products', 'edit'), again = () => PAGES.products.render(root);
  function edit(p) { p6ProductForm({product: p, cats: ca.categories, onSaved: again}); }
  async function manageCategoryIngredients(c) {
    const [current, inventory] = await Promise.all([
      GET('/api/categories/' + c.id + '/ingredients'),
      can('inventory', 'view') ? GET('/api/inventory/items') : Promise.resolve({items: []})
    ]);
    const body = h('div', {});
    const m = modal('مواد التحضير — ' + c.name, body);
    async function draw() {
      const data = await GET('/api/categories/' + c.id + '/ingredients');
      clear(body);
      body.append(h('p', {class: 'small muted'}, 'هذه المواد تظهر تلقائياً عند إضافة أصناف جديدة لهذا القسم. لا نضع كميات؛ أنت تحدد استهلاك كل صنف.'));
      body.append(data.ingredients.length ? table([{t: 'المادة', k: 'name'}, {t: 'الوحدة', k: 'unit'}, {t: '', f: r => btn('إزالة من اقتراحات القسم', async () => {
        await DEL('/api/categories/' + c.id + '/ingredients/' + r.item_id); await draw();
      }, 'sm')}], data.ingredients) : h('div', {class: 'muted'}, 'لا توجد مواد افتراضية لهذا القسم.'));
      if (inventory.items.length) body.append(btn('+ مادة موجودة بالمخزون', () => openForm('إضافة مادة للقسم', [
        {name: 'item_id', label: 'المادة', type: 'select', required: true, options: inventory.items.map(x => [x.id, x.name + ' (' + x.unit + ')'])}
      ], async v => { await POST('/api/categories/' + c.id + '/ingredients', {item_id: Number(v.item_id)}); await draw(); }), 'sm'));
      if (can('inventory', 'create')) body.append(btn('+ مادة جديدة للقسم', () => openForm('مادة تحضير جديدة للقسم', [
        {name: 'name', label: 'اسم المادة', required: true},
        {name: 'unit', label: 'وحدة الاستهلاك', type: 'select', options: [['ملم', 'ملم'], ['غرام', 'غرام'], ['قطعة', 'قطعة']], value: 'قطعة'}
      ], async v => { await POST('/api/categories/' + c.id + '/ingredients', v); await draw(); }), 'sm pri'));
    }
    await draw();
  }
  const deptOf = d => d === 'hookah' ? 'الأركيلة' : 'المشروبات والحلويات';
  function sectionForm(c) {
    openForm(c ? 'تعديل القسم' : 'قسم جديد', [
      {name: 'name', label: 'اسم القسم', required: true, value: c && c.name},
      {name: 'emoji', label: 'إيموجي القسم', value: c && c.emoji || '📦', placeholder: 'مثال: 🥤'},
      {name: 'department', label: 'نوع القسم', type: 'select', options: [['mini_bar', 'مشروبات وحلويات'], ['hookah', 'أركيلة']], value: c ? c.department : 'mini_bar', hint: 'يحدد أي قسم يستلم الطلب'}],
      async v => { if (c) await PATCH('/api/categories/' + c.id, v); else await POST('/api/categories', v); toast('تم الحفظ', 'ok'); again(); });
  }
  const secCard = h('div', {class: 'card'}, h('div', {class: 'row sb'}, h('h3', {}, 'الأقسام'), can('products', 'create') ? btn('+ قسم', () => sectionForm(null), 'sm') : null),
    h('div', {class: 'sec-list'}, ca.categories.length ? ca.categories.map(c => h('div', {class: 'sec-row'},
      h('div', {class: 'sec-nm'}, h('b', {}, `${c.emoji || '📦'} ${c.name}`), h('small', {class: 'muted'}, `${deptOf(c.department)} · ${num(c.n, 0)} صنف`)),
      can('products', 'edit') ? btn('تعديل', () => sectionForm(c), 'sm') : null,
      can('products', 'edit') && (can('inventory', 'view') || can('inventory', 'create')) ? btn('مواد التحضير', () => manageCategoryIngredients(c), 'sm') : null,
      can('products', 'delete') ? btn('حذف', () => c.n ? toast(`بهذا القسم ${c.n} صنف. انقلها لقسم ثاني أو احذفها أولاً.`, 'err') : confirmBox(`حذف القسم «${c.name}»؟`, async () => { await act(() => DEL('/api/categories/' + c.id)); again(); }), 'sm') : null)) : h('div', {class: 'muted'}, 'لا توجد أقسام.')));
  const cols = [{t: '', f: r => prodSrc(r) ? h('span', {class: 'pthumb'}, h('img', {src: prodSrc(r), alt: '', loading: 'lazy'})) : ''}, {t: 'المنتج', k: 'name'}, {t: 'القسم', f: r => r.category_name || '—'}, {t: 'السعر', f: r => money(r.price)}];
  if (showCost) cols.push({t: 'الكلفة', f: r => money(r.cost_calc)}, {t: 'الهامش', f: r => r.margin_pct + '%'});
  cols.push({t: '', f: r => h('div', {class: 'row'}, can('products', 'edit') ? btn('تعديل', () => edit(r), 'sm') : '', can('products', 'delete') ? btn('أرشفة', () => confirmBox('أرشفة المنتج؟', async () => { await act(() => DEL('/api/products/' + r.id)); again(); }), 'sm') : '')});
  clear(root).append(h('div', {class: 'row sb'}, h('h1', {}, 'المنتجات'), h('div', {class: 'row'}, can('products', 'create') ? btn('+ منتج', () => edit(null), 'sm pri') : '')), secCard, h('div', {class: 'card'}, table(cols, pr.products, 'لا توجد منتجات بعد')));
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

