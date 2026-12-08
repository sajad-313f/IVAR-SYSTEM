'use strict';
/* Tables: the board, the table screen (orders + game + payment + receipt), price plans, bulk table setup.
   Receipts are printed by the browser (window.print). The system does not talk to a thermal printer directly. */

const P5_ST = {free: ['فارغة', 'ok'], busy: ['مشغولة', 'bad'], paused: ['متوقفة مؤقتاً', 'warn'], reserved: ['محجوزة', 'warn'], broken: ['معطّلة', 'bad']};
const P5_CLS = {free: 'available', busy: 'occupied', paused: 'paused', reserved: 'reserved', broken: 'broken'};
function p5Status(d) {
  if (d.state === 'broken') return 'broken';
  if (d.state === 'paused') return 'paused';
  if (d.state === 'occupied' || d.order) return 'busy';
  return d.state === 'reserved' ? 'reserved' : 'free';
}
const p5Round = n => Math.max(0, Math.ceil(n / 250) * 250);
const p5PlanTime = p => p.minutes ? (p.minutes % 60 === 0 ? p.minutes / 60 + ' ساعة' : p.minutes + ' دقيقة') : 'وقت مفتوح';
const p5PlanPrice = p => money(p.price) + (p.minutes ? '' : ' / ساعة');
const p5Hint = (d, plans) => { const op = plans.find(p => p.kind === d.kind && !p.minutes); return money(op ? op.price : d.hourly_rate) + ' / ساعة'; };

/* a yes/no question that resolves to true/false */
const p5Confirm = (msg, label = 'تأكيد', bad = false) => new Promise(resolve => {
  let done = false; const fin = v => { if (!done) { done = true; resolve(v); } };
  const m = modal('تأكيد', h('div', {}, h('p', {}, msg), h('div', {class: 'row'},
    h('button', {class: 'btn ' + (bad ? 'bad' : 'pri') + ' sp', type: 'button', onclick: () => { fin(true); m.close(); }}, label),
    h('button', {class: 'btn sp', type: 'button', onclick: () => m.close()}, 'تراجع'))), {onclose: () => fin(false)});
});

/* ---------------- the cash register (shift) must be open before taking money ---------------- */
async function p5Register() {
  if ((await GET('/api/register')).register) return true;
  return new Promise(resolve => {
    let done = false; const fin = v => { if (!done) { done = true; resolve(v); } };
    const amt = h('input', {type: 'number', value: 0, dir: 'ltr', inputmode: 'numeric', min: 0});
    const m = modal('افتح الصندوق أولاً', h('div', {},
      h('p', {}, 'الصندوق هو وردية الكاشير. كل مبلغ تستلمه يُسجَّل عليه، وآخر الدوام تقارن النقد الموجود بالدرج مع المتوقع.'),
      h('label', {}, 'كم نقداً موجود بالدرج الآن؟ (اتركه 0 إذا كان فارغاً)'), amt,
      p4Btn('فتح الصندوق والمتابعة', async () => { await POST('/api/register/open', {opening_amount: Number(amt.value || 0)}); toast('فُتح الصندوق', 'ok'); fin(true); m.close(); }, 'ok block')), {onclose: () => fin(false)});
  });
}

/* ---------------- payment ---------------- */
async function p5Pay(o, done) {
  if (o.remaining > 0 && !(await p5Register())) return;
  const rows = h('div', {}), lines = [];
  const addLine = amount => {
    const sel = h('select', {}, Object.entries(METHODS).map(([k, v]) => h('option', {value: k}, v)));
    const amt = h('input', {type: 'number', value: amount, dir: 'ltr', inputmode: 'numeric', min: 0});
    lines.push({sel, amt}); rows.append(h('div', {class: 'row', style: 'margin-bottom:6px'}, h('div', {style: 'flex:1'}, sel), h('div', {style: 'flex:1'}, amt)));
  };
  const free = o.remaining <= 0;
  if (!free) addLine(o.remaining);
  const m = modal(free ? 'إغلاق الفاتورة' : 'الدفع — المتبقي ' + money(o.remaining), h('div', {},
    free ? h('p', {}, 'المبلغ مغطّى بالنقاط. لا يوجد شيء لاستلامه.') : [rows, btn('+ تقسيم الدفع (أكثر من طريقة)', () => addLine(0), 'sm')],
    p4Btn(free ? 'إغلاق الفاتورة' : 'تأكيد الدفع', async () => {
      const payments = lines.map(l => ({method: l.sel.value, amount: Number(l.amt.value)})).filter(p => p.amount > 0);
      const r = await POST(`/api/orders/${o.id}/pay`, {payments});
      m.close(); toast(r.completed ? 'اكتمل الدفع' : 'متبقي ' + money(r.remaining), 'ok'); await done(r);
    }, 'ok block')));
}

/* ---------------- receipt (printed from the browser) ---------------- */
function p5Receipt(o, preview) {
  const row = (a, b, cls) => h('div', {class: 'rc-row' + (cls ? ' ' + cls : '')}, h('span', {}, a), h('b', {}, b));
  const when = preview ? new Date().toISOString() : (o.completed_at || o.created_at);
  return h('div', {class: 'receipt'},
    h('div', {class: 'rc-h'}, state.business),
    state.rcHeader ? h('div', {class: 'rc-c'}, state.rcHeader) : null,
    h('div', {class: 'rc-c'}, preview ? '— فاتورة مبدئية (غير مدفوعة) —' : 'فاتورة'),
    h('hr'),
    row('رقم الفاتورة', o.number), row('التاريخ', fdt(when)),
    o.device_name ? row('الطاولة', o.device_name) : null, o.cashier ? row('الكاشير', o.cashier) : null, o.customer_name ? row('العميل', o.customer_name) : null,
    h('hr'),
    ...(o.items || []).map(i => h('div', {class: 'rc-item'}, h('div', {class: 'rc-nm'}, i.name), h('div', {class: 'rc-row'}, h('span', {}, `${num(i.qty, 2)} × ${num(i.price, 0)}`), h('span', {}, num(i.qty * i.price, 0))))),
    h('hr'),
    row('المجموع', num(o.subtotal, 0)),
    o.discount ? row('الخصم' + (o.discount_reason ? ` (${o.discount_reason})` : ''), '- ' + num(o.discount, 0)) : null,
    o.points_discount ? row(`نقاط الولاء (${o.points_used})`, '- ' + num(o.points_discount, 0)) : null,
    row('الصافي', money(o.total), 'rc-t'),
    ...(o.payments || []).map(p => row(METHODS[p.method] || p.method, num(p.amount, 0))),
    !preview && o.status === 'completed' && o.paid ? row('المدفوع', money(o.paid)) : null,
    h('hr'), (state.rcFooter == null ? 'شكراً لزيارتكم' : state.rcFooter) ? h('div', {class: 'rc-c'}, state.rcFooter == null ? 'شكراً لزيارتكم' : state.rcFooter) : null);
}
/* paper: '58' | '80' | 'A4' — the page size is told to the print dialog; the slip is drawn at the same width */
const P5_PAGE = {'58': '@page{size:58mm auto;margin:0}', '80': '@page{size:80mm auto;margin:0}', 'A4': '@page{size:A4;margin:12mm}'};
function p5Print(el, paper) {
  paper = ['58', '80', 'A4'].includes(paper) ? paper : (['58', '80', 'A4'].includes(state.paper) ? state.paper : '80');
  const old = $('#printarea'); if (old) old.remove();
  const oldStyle = $('#pagesize'); if (oldStyle) oldStyle.remove();
  const r = h('div', {id: 'printarea', class: 'pp-' + paper}, el.cloneNode(true));
  const st = h('style', {id: 'pagesize'}, P5_PAGE[paper]);
  document.head.append(st); document.body.append(r); document.body.classList.add('printing');
  const end = () => { document.body.classList.remove('printing'); r.remove(); st.remove(); window.removeEventListener('afterprint', end); };
  window.addEventListener('afterprint', end);
  setTimeout(end, 180000);
  window.print();
}
/* ---------------- department tickets: new food / drink lines go to the mini-bar / hookah printers ---------------- */
function p5TicketSlip(t, paper) {
  const p = (t && t.payload) || t || {};
  return h('div', {class: 'receipt paper-' + (paper || state.paper || '80')},
    h('div', {class: 'rc-h'}, p.title || T[p.department] || ''),
    p.table ? h('div', {class: 'rc-h', style: 'font-size:24px'}, p.table) : null,
    h('div', {class: 'rc-c'}, [p.order ? 'طلب ' + p.order : '', p.time].filter(Boolean).join('  •  ')),
    p.by ? h('div', {class: 'rc-c small'}, 'الموظف: ' + p.by) : null,
    h('hr'),
    ...(p.items || []).map(i => h('div', {class: 'rc-item'}, h('div', {class: 'rc-row'}, h('b', {}, i.name), h('b', {}, '× ' + num(i.qty, 2))), i.note ? h('div', {class: 'small'}, '» ' + i.note) : null)),
    h('hr'), p.business ? h('div', {class: 'rc-c small'}, p.business) : null);
}
const P5_TK = {printed: ['أُرسلت للطابعة', 'ok'], failed: ['فشل الإرسال', 'bad'], queued: ['بانتظار الطباعة', 'warn']};
/* shown after «نعم» when at least one ticket did not reach a printer by itself: retry, or print it on this device, then leave */
function p5SendReport(tickets, onleave) {
  const list = h('div', {});
  let left = false;
  const m = modal('إرسال الطلبات للأقسام', h('div', {}, list), {onclose: () => { if (!left) { left = true; onleave(); } }});
  const draw = () => {
    clear(list);
    tickets.forEach(t => {
      const [lab, kind] = P5_TK[t.status] || [t.status, ''], net = ['lan', 'wifi'].includes(t.printer_connection), its = (t.payload && t.payload.items) || [];
      list.append(h('div', {class: 'card'},
        h('div', {class: 'row sb'}, h('b', {}, (T[t.department] || t.department) + (t.printer_name ? ' ← ' + t.printer_name : '')), badge(lab, kind)),
        h('div', {class: 'small muted'}, its.map(i => `${num(i.qty, 2)} × ${i.name}`).join('، ')),
        t.detail ? h('div', {class: 'small', style: 'margin-top:4px'}, t.detail) : null,
        t.status === 'printed' ? null : h('div', {class: 'row', style: 'margin-top:8px'},
          net && can('printers', 'view') ? p4Btn('↻ إعادة المحاولة', async () => { const r = await POST(`/api/print-jobs/${t.id}/retry`, {}); Object.assign(t, r.ticket); draw(); }, 'sm pri') : null,
          p4Btn('🖨 اطبع من جهازي', async () => {
            p5Print(p5TicketSlip(t, t.printer_paper), t.printer_paper);
            t.status = 'printed'; t.detail = 'طُبعت من نافذة الجهاز'; draw();
            if (can('printers', 'view')) { try { await POST(`/api/print-jobs/${t.id}/mark`, {status: 'printed'}); } catch (e) { /* the ticket was printed; only the log entry failed */ } }
          }, 'sm'))));
    });
    list.append(h('div', {class: 'note small'}, 'الطلبات انحفظت على الطاولة. الطباعة المباشرة تحتاج أن يكون السيرفر بنفس شبكة الطابعة.'),
      p4Btn('تمام، ارجع للطاولات', async () => m.close(), 'pri block'));
  };
  draw();
}
const p5AutoPrint = () => { try { return localStorage.getItem('ivar_autoprint') === '1'; } catch (e) { return false; } };
function p5ShowReceipt(o, opt = {}) {
  const rc = p5Receipt(o, !!opt.preview);
  let auto = p5AutoPrint();
  const chk = h('input', {type: 'checkbox', checked: auto, style: 'width:22px;min-height:22px', onchange: e => { try { localStorage.setItem('ivar_autoprint', e.target.checked ? '1' : '0'); } catch (x) { /* private mode */ } }});
  const m = modal(opt.preview ? 'معاينة الفاتورة' : 'الفاتورة', h('div', {}, h('div', {class: 'rc-wrap'}, rc),
    btn('🖨 طباعة الفاتورة', () => p5Print(rc), 'pri block'),
    h('label', {class: 'row', style: 'margin:10px 0 0;gap:8px;align-items:center'}, chk, h('span', {class: 'small muted'}, 'طباعة تلقائية بعد كل دفع (على هذا الجهاز فقط)')),
    h('div', {class: 'small muted', style: 'margin-top:8px'}, 'الطباعة تتم عبر نافذة الطباعة بالمتصفح: اختر الطابعة المتصلة بجهازك.')), {onclose: opt.onclose});
  if (!opt.preview && auto) setTimeout(() => { try { p5Print(rc); } catch (e) { /* the button stays available */ } }, 350);
  return m;
}
/* old call sites (order page) */
function printReceipt(o) { p5ShowReceipt(o); }

/* ====================================================================== board of tables */
page('lounge', {title: 'الطاولات', icon: '🎮', perm: ['sessions', 'view'], async render(root) {
  let devices = [], plans = [], filter = 'all', fetchedAt = Date.now(), stamp = new Date(), delMode = false;
  const picked = new Set();
  const head = h('div'), stats = h('div', {class: 'tb-stats'}), quick = h('form', {class: 'tb-quick'}), tabsBox = h('div'), grid = h('div', {class: 'tb-grid'}), delbar = h('div', {class: 'tb-delbar'});
  const deletable = d => !d.session && !d.order && d.state !== 'reserved';     // the server re-checks; this only decides what can be ticked

  async function load() {
    try {
      devices = (await GET('/api/devices')).devices; fetchedAt = Date.now(); stamp = new Date();
      draw();
    } catch (e) { fail(e); }
  }
  function renameLounge() {
    openForm('اسم الصالة', [{name: 'business_name', label: 'الاسم الذي يظهر في الأعلى وعلى الفاتورة', required: true, value: state.business}],
      async v => { await PUT('/api/settings', {business_name: v.business_name}); state.business = v.business_name; toast('تم تغيير الاسم', 'ok'); PAGES.lounge.render(root); drawShellName(); });
  }
  function addDevice() {
    openForm('إضافة طاولة', [{name: 'name', label: 'الاسم', required: true}, {name: 'kind', label: 'النوع', type: 'select', options: DEVICE_KINDS},
      {name: 'hourly_rate', label: 'سعر الساعة الافتراضي (د.ع)', type: 'number', required: true, hint: 'أضف باقات هذا النوع من صفحة الأسعار والباقات.'}], async v => { await POST('/api/devices', v); toast('تمت الإضافة', 'ok'); load(); });
  }
  function addGame() {
    openForm('إضافة لعبة', [{name: 'name', label: 'اسم اللعبة', required: true},
      {name: 'platform', label: 'المنصة', type: 'select', options: [['pc', 'كمبيوتر'], ['ps5', 'PS5']], value: 'pc'},
      {name: 'minutes', label: 'الوقت المعتاد (دقائق، اختياري)', type: 'number', keepEmpty: true},
      {name: 'price', label: 'السعر المعتاد (د.ع، اختياري)', type: 'number', keepEmpty: true, hint: 'إذا كتبت السعر، اكتب الوقت أيضاً.'}],
      async v => { await POST('/api/games', {...v, platform: String(v.platform || 'pc').toLowerCase()}); toast('تمت الإضافة', 'ok'); load(); });
  }
  function drawShellName() { document.querySelectorAll('.brand-marquee-name').forEach(el => { el.textContent = state.business || 'IVAR GAMING'; }); }
  function drawHead() {
    const pad = side => h('img', {class: 'tb-pad ' + side, src: '/art/gamepad.svg', alt: '', width: 72, height: 52});
    clear(head).append(h('div', {class: 'tb-brand'}, pad('l'),
      h('div', {class: 'tb-bn'}, h('b', {}, state.business), h('small', {}, 'إدارة الطاولات'),
        can('settings', 'configure') ? h('button', {class: 'tb-edit', type: 'button', 'aria-label': 'تغيير اسم الصالة', onclick: renameLounge}, '✏️ الاسم') : null),
      pad('r')),
      h('div', {class: 'row', style: 'margin:12px 0'},
        can('devices', 'create') ? btn('⚡ إنشاء طاولات', () => p5Wizard(load), 'sp pri') : null,
        can('devices', 'configure') ? h('a', {href: '#/plans', class: 'btn sp'}, '💲 الأسعار والباقات') : null,
        btn('🔄 تحديث', load, 'sp')),
      can('devices', 'create') || (can('devices', 'delete') && devices.length) || (can('devices', 'configure') && devices.length) ? h('div', {class: 'row', style: 'margin-bottom:12px'},
        can('devices', 'create') ? [btn('+ طاولة واحدة', addDevice, 'sm sp'), btn('+ لعبة', addGame, 'sm sp')] : null,
        can('devices', 'configure') && devices.length ? btn(`🔢 ترقيم 1–${devices.length}`, renumber, 'sm sp') : null,
        can('devices', 'delete') && devices.length ? btn(delMode ? '✖ إنهاء الحذف' : '🗑 حذف طاولات', toggleDel, 'sm sp bad') : null) : null,
      devices.length < 10 && can('devices', 'create') ? h('div', {class: 'note'}, h('b', {}, `عندك ${devices.length} طاولة فقط. `), 'لإنشاء كل طاولات الصالة (مثلاً 5 VIP و23 PS5 و22 PC) مع أسعارها بخطوة وحدة: ',
        btn('⚡ إنشاء الطاولات', () => p5Wizard(load), 'sm pri')) : null);
  }
  async function renumber() {
    const n = devices.length, odd = devices.filter(d => !/^\d+$/.test(d.name)).length;
    const msg = `ترتيب كل الطاولات بأرقام متسلسلة من 1 إلى ${n}؟` + (odd ? ` (${odd} منها بأسماء قديمة مثل «VIP 1» أو «PS5 2»: تصير أرقاماً.)` : ' (تُسدّ أي فجوات ناتجة عن الحذف.)') + ' الفواتير والجلسات والحجوزات تبقى مرتبطة بطاولاتها كما هي.';
    if (!(await p5Confirm(msg, 'ترقيم'))) return;
    const r = await POST('/api/devices/renumber', {});
    toast(r.changed ? `رُقّمت الطاولات من 1 إلى ${r.last} (تغيّر اسم ${r.changed})` : 'الطاولات مرقّمة أصلاً بالتسلسل', 'ok'); await load();
  }
  function toggleDel() { delMode = !delMode; picked.clear(); draw(); }
  function drawDelBar() {
    clear(delbar);
    if (!delMode) return;
    const free = devices.filter(show).filter(deletable);
    delbar.append(h('div', {class: 'tb-delbox'},
      h('div', {}, h('b', {}, picked.size ? `محدد ${picked.size} طاولة` : 'وضع الحذف'), h('div', {class: 'small muted'}, picked.size ? 'اضغط الزر الأحمر للتأكيد. الفواتير والجلسات القديمة تبقى بالتقارير.' : 'اضغط على الطاولات الفارغة لتحديدها. المشغولة 🔒 ما تنحذف حتى تسوّي حسابها.')),
      h('div', {class: 'row'},
        btn(`تحديد كل الفارغة (${free.length})`, () => { free.forEach(d => picked.add(d.id)); draw(); }, 'sm sp'),
        picked.size ? btn('إلغاء التحديد', () => { picked.clear(); draw(); }, 'sm sp') : null,
        picked.size ? p4Btn(`🗑 حذف المحدد (${picked.size})`, deleteSelected, 'sm sp bad') : null)));
  }
  async function deleteSelected() {
    const ids = [...picked]; if (!ids.length) return toast('حدد طاولة واحدة على الأقل', 'err');
    const names = devices.filter(d => picked.has(d.id)).map(p5TName);
    if (!(await p5Confirm(`حذف ${ids.length} طاولة (${names.slice(0, 4).join('، ')}${names.length > 4 ? '…' : ''})؟ الفواتير والجلسات القديمة تبقى بالتقارير.`, 'حذف', true))) return;
    const r = await POST('/api/devices/bulk-delete', {ids});
    toast(`تم حذف ${r.deleted} طاولة`, 'ok'); picked.clear(); delMode = false; await load();
  }
  function counts() {
    const c = {all: devices.length, busy: 0, free: 0, amount: 0};
    devices.forEach(d => { const s = p5Status(d); if (s === 'busy' || s === 'paused') c.busy++; else if (s === 'free') c.free++; if (d.order) c.amount += d.order.amount; });
    return c;
  }
  function drawStats() {
    const c = counts();
    const tile = (label, value, k, sub) => h('div', {class: 'tb-stat'}, h('div', {class: 'row sb'}, h('small', {}, label), k ? badge(k[0], k[1]) : null), h('b', {class: 'num'}, value), sub ? h('small', {class: 'muted'}, sub) : null);
    clear(stats).append(tile('إجمالي الطاولات', c.all, ['مباشر', 'ok']), tile('المشغولة', c.busy, ['Occupied', 'bad'], c.amount ? money(c.amount) + ' مفتوحة' : null),
      tile('الفارغة', c.free, ['Empty', 'ok']), tile('آخر تحديث', new Intl.DateTimeFormat('ar-IQ-u-nu-latn', {timeZone: TZ, hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true}).format(stamp)));
  }
  function drawQuick() {
    const inp = h('input', {type: 'search', inputmode: 'search', placeholder: 'اكتب رقم الطاولة أو اسمها...', 'aria-label': 'رقم الطاولة', autocomplete: 'off'});
    clear(quick).append(h('div', {class: 'row', style: 'flex-wrap:nowrap'}, h('div', {style: 'flex:1;min-width:0'}, inp), h('button', {class: 'btn pri', type: 'submit'}, 'فتح')));
    quick.onsubmit = e => {
      e.preventDefault();
      const v = inp.value.trim().toLowerCase(); if (!v) return;
      let hit = devices.filter(d => d.name.toLowerCase() === v);
      if (!hit.length) hit = devices.filter(d => d.name.toLowerCase().split(/\s+/).pop() === v);
      if (!hit.length) hit = devices.filter(d => d.name.toLowerCase().includes(v));
      if (!hit.length) return toast('لا توجد طاولة بهذا الرقم', 'err');
      if (hit.length === 1) { location.hash = '#/table/' + hit[0].id; return; }
      const m = modal('اختر الطاولة', h('div', {class: 'grid'}, hit.slice(0, 12).map(d => h('a', {href: '#/table/' + d.id, class: 'btn', onclick: () => m.close()}, kindIcon(d.kind) + ' ' + p5TName(d)))));
    };
  }
  function drawTabs() {
    const c = counts(), kinds = DEVICE_KINDS.filter(([k]) => devices.some(d => d.kind === k));
    clear(tabsBox).append(tabs([['all', `الكل (${c.all})`], ['busy', `مشغولة (${c.busy})`], ['free', `فارغة (${c.free})`], ...kinds.map(([k, l]) => ['k:' + k, `${kindIcon(k)} ${l} (${devices.filter(d => d.kind === k).length})`])], filter, k => { filter = k; drawTabs(); drawGrid(); }));
  }
  function show(d) {
    const s = p5Status(d);
    if (filter === 'all') return true;
    if (filter === 'busy') return s === 'busy' || s === 'paused';
    if (filter === 'free') return s === 'free';
    return d.kind === filter.slice(2);
  }
  function card(d) {
    const st = p5Status(d), [lab, k] = P5_ST[st], s = d.session, o = d.order, nb = d.next_booking;
    const can_ = deletable(d);
    const go = () => { if (!delMode) { location.hash = '#/table/' + d.id; return; } if (!can_) return toast(`«${p5TName(d)}» مشغولة: سوِّ حسابها أولاً`, 'err'); if (picked.has(d.id)) picked.delete(d.id); else picked.add(d.id); draw(); };
    const el = h('div', {class: 'tb ' + P5_CLS[st] + (delMode ? (can_ ? ' pickable' : ' locked') : '') + (picked.has(d.id) ? ' sel' : ''), role: 'button', tabindex: 0, onclick: go, onkeydown: e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } }},
      h('div', {class: 'tb-top'}, h('div', {class: 'tb-n'}, h('span', {class: 'dk'}, kindIcon(d.kind)), h('b', {}, d.name), /^\d+$/.test(d.name) ? h('small', {class: 'tb-k'}, kindLabel(d.kind)) : null), badge(lab, k)));
    if (delMode) el.append(h('span', {class: 'tb-pick', 'aria-hidden': 'true'}, can_ ? (picked.has(d.id) ? '✓' : '') : '🔒'));
    if (s) el.append(h('div', {class: 'tb-game'}, h('span', {class: 'timer', 'data-t': d.id}, dur(s.seconds)),
      h('small', {}, [s.plan_name, s.customer_name, s.game_name].filter(Boolean).join(' • ') || 'جلسة لعب'),
      s.remaining_seconds != null ? h('small', {'data-r': d.id}, 'المتبقي ' + dur(s.remaining_seconds)) : null));
    if (o) el.append(h('div', {class: 'tb-chips'}, h('span', {class: 'pill amt'}, h('b', {class: 'num'}, num(o.amount, 0)), ' 💰'), h('span', {class: 'pill'}, o.number, ' 🧾'), o.cashier ? h('span', {class: 'pill'}, o.cashier.split(' ')[0], ' 👤') : null));
    else if (st === 'free') el.append(h('small', {class: 'muted'}, 'جاهزة للاستقبال'), h('small', {class: 'muted'}, p5Hint(d, plans)));
    else if (st === 'broken') el.append(h('small', {class: 'muted'}, 'خارج الخدمة'));
    if (nb) el.append(h('small', {class: 'nb'}, `📅 حجز ${p4T12(nb.starts_at)}${nb.who ? ' — ' + nb.who : ''}`));
    return el;
  }
  function drawGrid() {
    clear(grid);
    const list = devices.filter(show);
    for (const id of [...picked]) { const d = devices.find(x => x.id === id); if (!d || !deletable(d)) picked.delete(id); }   // a table that became busy drops out
    if (!devices.length) {
      grid.append(h('div', {class: 'card tb-empty'}, h('div', {class: 'big-ico'}, '🎮'), h('b', {}, 'لا توجد طاولات بعد'),
        h('div', {class: 'muted'}, 'أنشئ كل الطاولات دفعة واحدة مع أسعارها: مثلاً 5 غرف VIP و23 PS5 و22 PC.'), can('devices', 'create') ? btn('⚡ إنشاء الطاولات', () => p5Wizard(load), 'pri') : null));
      return;
    }
    if (!list.length) { grid.append(h('div', {class: 'muted', style: 'grid-column:1/-1;padding:18px;text-align:center'}, 'لا توجد طاولات بهذا الفلتر.')); return; }
    list.forEach(d => grid.append(card(d)));
  }
  function draw() { drawHead(); drawStats(); drawQuick(); drawTabs(); drawGrid(); drawDelBar(); }
  function tick() {
    const el = (Date.now() - fetchedAt) / 1000;
    devices.forEach(d => {
      if (d.session && d.state === 'occupied') {
        const t = grid.querySelector(`[data-t="${d.id}"]`); if (t) t.textContent = dur(d.session.seconds + el);
        const r = grid.querySelector(`[data-r="${d.id}"]`); if (r && d.session.remaining_seconds != null) { const left = d.session.remaining_seconds - el; r.textContent = left > 0 ? 'المتبقي ' + dur(left) : 'انتهى الوقت المحدد'; r.style.color = left > 0 ? '' : 'var(--bad)'; }
      }
    });
  }
  clear(root).append(head, stats, quick, tabsBox, grid, delbar);
  try { plans = (await GET('/api/price-plans')).plans; } catch (e) { plans = []; }
  await load();
  live(tick, 1000); live(load, 15000);
}});

/* a table named only with a number is shown as «طاولة 7» */
const p5TName = d => /^\d+$/.test((d && d.name) || '') ? 'طاولة ' + d.name : ((d && d.name) || '');

/* ====================================================================== bulk table setup */
function p5Wizard(done) {
  const groups = [{kind: 'vip', count: 5}, {kind: 'ps5', count: 23}, {kind: 'pc', count: 22}].map(g => {      // 5 + 23 + 22 = 50 tables, numbered 1..50 in one sequence
    const num_ = (ph, v) => h('input', {type: 'number', inputmode: 'numeric', dir: 'ltr', placeholder: ph, value: v ?? '', min: 0});
    const count = num_('العدد', g.count), half = num_('مثلاً 2500'), hour = num_('مثلاً 5000'), open = num_('مثلاً 5000');
    open.addEventListener('input', () => { const v = Number(open.value); if (v > 0) { if (!half.dataset.u) half.value = p5Round(v / 2); if (!hour.dataset.u) hour.value = v; } });
    half.addEventListener('input', () => { half.dataset.u = '1'; }); hour.addEventListener('input', () => { hour.dataset.u = '1'; });
    const lab = (t, el) => h('div', {class: 'wz-f'}, h('label', {}, t), el);
    const rng = h('small', {class: 'muted num'});
    const box = h('div', {class: 'card wz-g'}, h('div', {class: 'row sb'}, h('b', {}, kindIcon(g.kind) + ' ' + kindLabel(g.kind)), rng),
      h('div', {class: 'wz-r2'}, lab('العدد', count)),
      h('div', {class: 'wz-r3'}, lab('نصف ساعة', half), lab('ساعة', hour), lab('مفتوح / ساعة *', open)));
    return {...g, count, half, hour, open, rng, box};
  });
  const word = h('input', {maxlength: 30, placeholder: 'اتركه فارغاً: تصير الطاولات 1، 2، 3 …', 'aria-label': 'كلمة قبل الرقم'});
  const from = h('input', {type: 'number', inputmode: 'numeric', dir: 'ltr', min: 1, value: 1, 'aria-label': 'ابدأ الترقيم من'});
  const total = h('div', {class: 'note'});
  const ranges = () => {                       // one running number across the groups: VIP 1-5, PS5 6-28, PC 29-50
    let at = Math.max(1, Number(from.value) || 1); const out = [];
    for (const g of groups) { const n = Math.max(0, Math.floor(Number(g.count.value) || 0)); out.push({g, n, a: at, b: at + n - 1}); at += n; }
    return out;
  };
  const upd = () => {
    const r = ranges(), n = r.reduce((x, y) => x + y.n, 0);
    r.forEach(({g, n: k, a, b}) => { g.rng.textContent = k > 0 ? (k === 1 ? `رقم ${a}` : `الأرقام ${a} – ${b}`) : 'تُتخطى'; });
    const last = r.filter(x => x.n > 0).pop();
    total.textContent = n ? `سيتم إنشاء ${n} طاولة بأرقام متسلسلة من ${r.find(x => x.n > 0).a} إلى ${last.b}. أي رقم موجود أصلاً يُتخطى فلا يتكرر.` : 'اكتب عدد الطاولات.';
  };
  [from, word, ...groups.map(g => g.count)].forEach(el => el.addEventListener('input', upd)); upd();
  const m = modal('إنشاء الطاولات', h('div', {},
    h('p', {class: 'muted'}, 'الطاولات تُرقّم بالتسلسل من 1 فما فوق (VIP أولاً ثم PS5 ثم PC). اكتب أسعارك أنت: لا يوجد سعر جاهز. سعر الوقت المفتوح يُحسب بالدقيقة الفعلية، أما نصف ساعة وساعة فباقات بسعر ثابت. تقدر تعدّل أي شيء بعدين من صفحة الأسعار والباقات. ضع العدد 0 لتخطي نوع معيّن.'),
    h('div', {class: 'card wz-g'}, h('div', {class: 'row'}, h('div', {class: 'wz-f', style: 'flex:1'}, h('label', {}, 'ابدأ الترقيم من'), from), h('div', {class: 'wz-f', style: 'flex:2'}, h('label', {}, 'كلمة قبل الرقم (اختياري)'), word))),
    groups.map(g => g.box), total,
    btn('تعبئة أسعار تجريبية (تعدّلها بعدين)', () => groups.forEach(g => { const v = {vip: 10000, ps5: 5000, pc: 2000}[g.kind]; g.open.value = v; g.hour.value = v; g.half.value = p5Round(v / 2); g.half.dataset.u = g.hour.dataset.u = '1'; }), 'sm block'),
    p4Btn('إنشاء الطاولات', async () => {
      const payload = [];
      for (const {g, n, a} of ranges()) {
        if (n <= 0) continue;
        const open = Number(g.open.value), half = Number(g.half.value), hour = Number(g.hour.value);
        if (!(open > 0)) throw new Error(`اكتب سعر الوقت المفتوح (للساعة) لنوع ${kindLabel(g.kind)}`);
        const plans = [];
        if (half > 0) plans.push({name: 'نصف ساعة', minutes: 30, price: half});
        if (hour > 0) plans.push({name: 'ساعة', minutes: 60, price: hour});
        plans.push({name: 'وقت مفتوح', price: open});
        payload.push({kind: g.kind, prefix: word.value.trim(), start: a, count: n, hourly_rate: open, plans});
      }
      if (!payload.length) throw new Error('اكتب عدد الطاولات');
      const r = await POST('/api/devices/bulk', {groups: payload});
      toast(`أُنشئت ${r.created} طاولة و${r.plans_created} باقة${r.skipped.length ? ' • تُخطّيت ' + r.skipped.length + ' موجودة' : ''}`, 'ok');
      m.close(); if (done) await done();
    }, 'pri block')));
}

/* ====================================================================== price plans */
page('plans', {title: 'الأسعار والباقات', icon: '💲', perm: ['devices', 'configure'], async render(root) {
  const box = h('div');
  function form(kind, p) {
    openForm(p ? 'تعديل الباقة' : `باقة جديدة — ${kindLabel(kind)}`, [
      {name: 'name', label: 'الاسم (مثل: نصف ساعة)', required: true, value: p && p.name},
      {name: 'minutes', label: 'الوقت بالدقائق', type: 'number', value: p && p.minutes ? p.minutes : '', keepEmpty: true, hint: 'اتركه فارغاً لـ«وقت مفتوح» يُحسب بالدقيقة الفعلية. مثال: 30 = نصف ساعة، 60 = ساعة.'},
      {name: 'price', label: 'السعر (د.ع)', type: 'number', required: true, value: p ? p.price : '', hint: 'للباقة المحددة: سعر الباقة كاملة. للوقت المفتوح: سعر الساعة.'}],
      async v => { if (p) await PATCH('/api/price-plans/' + p.id, v); else await POST('/api/price-plans', {...v, kind}); toast('تم الحفظ', 'ok'); load(); });
  }
  async function load() {
    try {
      const [pl, dv] = await Promise.all([GET('/api/price-plans'), GET('/api/devices')]);
      const kinds = DEVICE_KINDS.filter(([k]) => dv.devices.some(d => d.kind === k) || pl.plans.some(p => p.kind === k));
      clear(box);
      if (!kinds.length) box.append(p4Empty('💲', 'أنشئ الطاولات أولاً', 'بعد إنشاء الطاولات تظهر هنا أنواعها لتضع لكل نوع أسعاره.'), h('a', {href: '#/lounge', class: 'btn pri'}, 'الذهاب للطاولات'));
      kinds.forEach(([k, l]) => {
        const mine = pl.plans.filter(p => p.kind === k), n = dv.devices.filter(d => d.kind === k).length;
        box.append(h('div', {class: 'card'}, h('div', {class: 'row sb'}, h('h3', {}, `${kindIcon(k)} ${l}`), h('span', {class: 'small muted'}, n + ' طاولة')),
          mine.length ? mine.map(p => h('div', {class: 'pl-row'}, h('div', {}, h('b', {}, p.name), h('div', {class: 'small muted'}, p5PlanTime(p))), h('b', {class: 'num'}, p5PlanPrice(p)),
            btn('تعديل', () => form(k, p), 'sm'), p4Ask('حذف', `حذف باقة «${p.name}»؟ الجلسات القديمة لا تتأثر.`, async () => { await DEL('/api/price-plans/' + p.id); toast('تم الحذف', 'ok'); load(); }, 'حذف', 'sm bad')))
            : h('div', {class: 'muted small'}, 'لا توجد باقات. عند عدم وجود باقة تُحسب الجلسة بسعر الساعة الموجود على الطاولة.'),
          btn('+ إضافة باقة', () => form(k), 'sm pri')));
      });
    } catch (e) { fail(e); }
  }
  clear(root).append(h('h1', {}, 'الأسعار والباقات'),
    h('div', {class: 'note'}, 'لكل نوع طاولة تحدد الباقات: «نصف ساعة» و«ساعة» بسعر ثابت، و«وقت مفتوح» يُحسب بالساعة حسب الوقت الفعلي. إذا تجاوز الزبون وقت الباقة يستمر الحساب بنفس سعر الباقة بالتناسب. الباقة المحددة بوقت لا تُنقل لطاولة أخرى.'), box);
  await load();
}});

/* ====================================================================== the table screen */
page('table', {title: 'الطاولة', icon: '🎮', perm: ['sessions', 'view'], hidden: true, async render(root, id) {
  let tb = null, products = [], cats = [], cat = '', q = '', fetchedAt = Date.now(), gameSig = '', custs = null, games = null, lastGameMin = 15;
  const head = h('div'), gameBox = h('div'), billBox = h('div'), picker = h('div'), bar = h('div', {class: 'tp-bar'});
  const canOrder = can('pos', 'create');            // order for the customer (employee, cashier, manager)
  const canPay = can('checkout', 'create');         // take payment, give a discount (cashier, manager)
  const canCancel = can('pos', 'approve');          // cancel an item or an invoice: the manager only, always with a reason
  const canPlay = can('sessions', 'create') || can('sessions', 'edit');     // start / extend a session from the «الألعاب» section

  async function load() {
    tb = await GET(`/api/devices/${id}/table`); fetchedAt = Date.now();
    drawHead(); drawBill();
    const s = tb.session, sig = (s ? [s.id, s.status, s.planned_minutes, s.price_now > 0, s.game_id || ''].join('|') : 'none') + '|' + tb.device.status;
    if (sig !== gameSig) { gameSig = sig; drawGame(); if (cat === '__games') drawGames(); }
  }
  const status = () => p5Status({state: tb.session ? (tb.session.status === 'paused' ? 'paused' : 'occupied') : (tb.device.status === 'available' ? 'available' : 'broken'), order: tb.order});

  function drawHead() {
    const d = tb.device, o = tb.order, st = status(), [lab, k] = P5_ST[st];
    clear(head).append(
      h('div', {class: 'row sb'}, h('a', {href: '#/lounge', class: 'btn sm'}, '→ الطاولات'), h('div', {class: 'row'}, can('devices', 'delete') ? p4Btn('🗑 حذف الطاولة', removeDevice, 'sm bad') : null, can('devices', 'edit') ? btn('⚙ تعديل الطاولة', editDevice, 'sm') : null)),
      h('div', {class: 'tp-top'}, h('div', {}, h('div', {class: 'tb-n'}, h('span', {class: 'dk'}, kindIcon(d.kind)), h('h1', {style: 'margin:0'}, p5TName(d))), h('div', {class: 'small muted'}, kindLabel(d.kind))), badge(lab, k)),
      h('div', {class: 'tp-amount'}, h('small', {}, 'مبلغ الطاولة'), h('b', {class: 'num'}, money(o ? o.amount : 0)),
        h('small', {class: 'muted'}, o ? [o.number, o.cashier, o.customer_name].filter(Boolean).join(' • ') : 'لا توجد فاتورة مفتوحة')));
  }
  function editDevice() {
    const d = tb.device;
    openForm('تعديل الطاولة', [{name: 'name', label: 'اسم الطاولة', required: true, value: d.name},
      ...(can('devices', 'configure') ? [{name: 'hourly_rate', label: 'سعر الساعة الافتراضي (د.ع)', type: 'number', value: d.hourly_rate, hint: 'يُستخدم عند بدء جلسة بدون باقة.'}] : []),
      {name: 'status', label: 'الحالة', type: 'select', options: [['available', 'تعمل'], ['maintenance', 'صيانة'], ['broken', 'معطّلة']], value: d.status === 'reserved' ? 'available' : d.status}],
      async v => { await PATCH('/api/devices/' + id, v); toast('تم الحفظ', 'ok'); gameSig = ''; await load(); });
  }
  async function removeDevice() {
    if (tb.session || tb.order) return toast('أنهِ الجلسة وسوّي حساب الطاولة أولاً', 'err');
    if (!(await p5Confirm(`حذف «${p5TName(tb.device)}»؟ تبقى فواتيرها القديمة بالتقارير.`, 'حذف', true))) return;
    await DEL('/api/devices/' + id); toast('تم حذف الطاولة', 'ok'); location.hash = '#/lounge';
  }

  /* ---- game / session ---- */
  async function drawGame() {
    clear(gameBox);
    const d = tb.device, s = tb.session;
    if (d.status === 'broken' || d.status === 'maintenance') {
      gameBox.append(h('div', {class: 'card'}, h('b', {}, 'الطاولة معطّلة أو في الصيانة.'), can('devices', 'edit') ? btn('إعادتها للخدمة', () => act(async () => { await PATCH('/api/devices/' + id, {status: 'available'}); await load(); }), 'ok block') : null));
      return;
    }
    if (!s) return;          // idle table: a session starts from the «الألعاب» section (pick the game, then the time and the price)
    const timer = h('b', {class: 'num tp-timer', 'data-t': 1}, dur(s.seconds));
    const left = s.remaining_seconds != null ? h('div', {class: 'small', 'data-r': 1}, 'المتبقي ' + dur(s.remaining_seconds)) : null;
    gameBox.append(h('div', {class: 'card tp-game'}, h('div', {class: 'row sb'}, timer, h('div', {class: 'small muted'}, s.status === 'paused' ? '⏸ متوقفة مؤقتاً' : '▶ شغّالة')),
      h('div', {class: 'muted small'}, [s.plan_name || 'وقت مفتوح', s.customer_name, s.game_name].filter(Boolean).join(' • ') + (s.plan_minutes ? '' : ' • ' + money(s.rate) + ' / ساعة')), left,
      can('sessions', 'edit') ? h('div', {class: 'row', style: 'margin-top:10px'},
        s.status === 'active' ? p4Btn('⏸ إيقاف مؤقت', async () => { await POST(`/api/sessions/${s.id}/pause`, {}); await load(); }, 'sp') : p4Btn('▶ استئناف', async () => { await POST(`/api/sessions/${s.id}/resume`, {}); await load(); }, 'sp ok'),
        btn('⏱ تمديد', () => openForm('تمديد الوقت', [{name: 'minutes', label: 'دقائق', type: 'number', required: true, value: 30}], async v => { await POST(`/api/sessions/${s.id}/extend`, v); await load(); }), 'sp'),
        !s.plan_minutes ? btn('↔ نقل', moveSession, 'sp') : null,
        p4Btn('⏹ إنهاء اللعب وحساب الوقت', async () => { if (await p5Confirm('إنهاء جلسة اللعب الآن وحساب وقتها؟', 'إنهاء')) { await endGame(); } }, 'bad block')) : null));
  }
  async function endGame() {
    const r = await POST(`/api/sessions/${tb.session.id}/stop`, {});
    toast(`المدة ${Math.floor(r.seconds / 60)} د — ${money(r.price)}`, 'ok'); gameSig = ''; await load();
  }
  async function moveSession() {
    const free = (await GET('/api/devices')).devices.filter(x => x.id !== Number(id) && x.kind === tb.device.kind && p5Status(x) === 'free');
    if (!free.length) return toast('لا توجد طاولة فارغة من نفس النوع', 'err');
    openForm('نقل الجلسة', [{name: 'device_id', label: 'الطاولة الجديدة', type: 'select', required: true, options: free.map(x => [x.id, p5TName(x)])}],
      async v => { await POST(`/api/sessions/${tb.session.id}/transfer`, {device_id: Number(v.device_id)}); toast('تم النقل', 'ok'); location.hash = '#/table/' + v.device_id; });
  }

  /* ---- invoice ---- */
  const qtyOf = i => Number(i.qty);
  function drawBill() {
    const o = tb.order, s = tb.session; clear(billBox); clear(bar);
    const rows = [];
    if (s) rows.push(h('div', {class: 'tp-line live'}, h('div', {class: 'nm'}, '🎮 ' + (s.plan_name || 'جلسة لعب'), h('small', {}, ' جارية')), h('b', {class: 'num'}, money(s.price_now))));
    if (o) o.items.forEach(i => rows.push(h('div', {class: 'tp-line'}, h('div', {class: 'nm'}, i.name, i.sent_batch ? h('small', {class: 'muted'}, ' ✓ أُرسل') : null, i.kind === 'session' ? h('small', {class: 'muted'}, ' (جلسة)') : null),
      i.kind !== 'session' && o.status === 'open' && canOrder ? h('div', {class: 'qty'}, canCancel ? p4Btn('−', () => changeQty(i, qtyOf(i) - 1), 'sm') : null, h('b', {class: 'num'}, num(i.qty, 2)), p4Btn('+', () => changeQty(i, qtyOf(i) + 1), 'sm'), canCancel ? btn('✕', () => changeQty(i, 0), 'sm bad') : h('span', {class: 'muted', title: 'الإلغاء من المدير فقط', 'aria-label': 'الإلغاء من المدير فقط'}, '🔒'))
        : h('span', {class: 'num muted'}, '× ' + num(i.qty, 2)),
      h('b', {class: 'num'}, money(i.qty * i.price)))));
    const live = o ? o.live_amount : (s ? s.price_now : 0), sub = (o ? o.subtotal : 0) + live;
    const card = h('div', {class: 'card'}, h('h3', {}, '🧾 فاتورة الطاولة'),
      rows.length ? rows : h('div', {class: 'muted', style: 'padding:6px 0'}, 'لا توجد طلبات بعد. اختر من المنتجات أدناه لإضافتها للطاولة.'),
      h('hr'), h('div', {class: 'row sb'}, h('span', {}, 'الإجمالي'), h('b', {class: 'num'}, money(sub))),
      o && o.discount ? h('div', {class: 'row sb'}, h('span', {}, 'الخصم' + (o.discount_reason ? ` (${o.discount_reason})` : '')), h('b', {class: 'num'}, '- ' + money(o.discount))) : null,
      o && o.points_discount ? h('div', {class: 'row sb'}, h('span', {}, `نقاط الولاء (${o.points_used})`), h('b', {class: 'num'}, '- ' + money(o.points_discount))) : null,
      h('div', {class: 'row sb tp-final'}, h('span', {}, 'النهائي'), h('b', {class: 'num'}, money(o ? o.amount : (s ? s.price_now : 0)))));
    billBox.append(card);
    if (o && o.status === 'cancel_requested') { billBox.append(h('div', {class: 'note'}, 'طلب إلغاء بانتظار الاعتماد: ' + (o.cancel_reason || ''), ' ', h('a', {href: '#/order/' + o.id}, 'فتح الطلب'))); return; }
    if (!o || !canOrder) return;
    const unsent = o.items.some(i => i.kind === 'product' && i.sent_batch == null);
    billBox.append(h('div', {class: 'row'},
      canPay ? btn('خصم', () => openForm('خصم', [{name: 'amount', label: 'مبلغ الخصم', type: 'number', required: true, value: o.discount}, {name: 'reason', label: 'السبب', required: true, value: o.discount_reason || ''}], async v => { await POST(`/api/orders/${o.id}/discount`, v); await load(); }), 'sp') : null,
      can('customers', 'view') ? btn('عميل', async () => { const c = custs || (await GET('/api/customers')).customers; custs = c; openForm('ربط عميل', [{name: 'customer_id', label: 'العميل', type: 'select', options: c.map(x => [x.id, x.name])}], async v => { await POST(`/api/orders/${o.id}/customer`, v); await load(); }); }, 'sp') : null,
      o.customer_id && canPay ? btn('⭐ نقاط', async () => {
        const c = (await GET('/api/customers/' + o.customer_id)).customer, pv = c.point_value || 50, room = Math.max(0, Math.floor((o.subtotal - o.discount) / pv)), mx = Math.min(c.points, room);
        openForm('استبدال نقاط الولاء', [{name: 'points', label: `عدد النقاط (رصيده ${c.points}، كل نقطة = ${money(pv)}، الحد الأقصى ${mx})`, type: 'number', value: o.points_used || 0, required: true}],
          async v => { await POST(`/api/orders/${o.id}/redeem`, {points: v.points}); toast('تم', 'ok'); await load(); }, 'تطبيق');
      }, 'sp') : null,
      unsent ? p4Btn('📤 إرسال للتحضير', async () => { const r = await POST(`/api/orders/${o.id}/send`, {}); toast(r.jobs ? `أُرسلت ${r.jobs} تذكرة` : r.message, 'ok'); await load(); }, 'sp') : null,
      btn('🧾 معاينة الفاتورة', () => p5ShowReceipt({...o, device_name: tb.device.name, subtotal: sub, total: o.amount}, {preview: true}), 'sp'),
      canCancel ? btn('إلغاء الفاتورة', () => openForm('إلغاء الفاتورة', [{name: 'reason', label: 'سبب الإلغاء (إلزامي)', required: true}], async v => { await POST(`/api/orders/${o.id}/cancel`, v); toast('أُلغيت الفاتورة', 'ok'); await load(); }, 'إلغاء الفاتورة'), 'sp bad') : null));
    if (!canCancel) billBox.append(h('div', {class: 'small muted', style: 'margin-top:6px'}, '🔒 إلغاء أي صنف أو الفاتورة يكون من المدير فقط، بسبب مكتوب.'));
    const closeBtn = p4Btn('🔒 إغلاق', closeTable, 'bad big');
    if (canPay) bar.append(h('div', {class: 'tp-act'}, p4Btn('💰 تسوية الحساب', settle, 'ok big'), closeBtn), h('div', {class: 'small muted', style: 'margin-top:6px'}, '«إغلاق» يحفظ الطلبات، ويسألك إن تريد إرسال الجديد منها (مشروبات/أركيلة) لطابعات الأقسام، ثم يرجعك للطاولات. «تسوية الحساب» يقبض المبلغ ويقفل الفاتورة.'));
    else bar.append(h('div', {class: 'tp-act one'}, closeBtn), h('div', {class: 'small muted', style: 'margin-top:6px'}, '«إغلاق» يحفظ كل ما أضفته، ويسألك إن تريد إرسال الجديد لطابعات الأقسام، ثم يرجعك للطاولات. المحاسبة من الكاشير أو المدير.'));
  }
  async function changeQty(i, qty) {
    const url = `/api/orders/${tb.order.id}/items/${i.id}`;
    if (qty >= qtyOf(i)) { await PATCH(url, {qty}); await load(); return; }                      // adding more: anyone who can order
    if (!canCancel) return toast('الإلغاء من المدير فقط', 'err');                                   // taking away: manager only, with a reason
    const gone = qty <= 0;
    openForm(gone ? `إلغاء «${i.name}» من الفاتورة` : `تخفيض «${i.name}» إلى ${num(qty, 2)}`, [{name: 'reason', label: 'السبب (إلزامي)', required: true}],
      async v => { if (gone) await DEL(url + '?reason=' + encodeURIComponent(v.reason)); else await PATCH(url, {qty, reason: v.reason}); toast(gone ? 'أُلغي الصنف' : 'تم التخفيض', 'ok'); await load(); }, gone ? 'إلغاء الصنف' : 'تخفيض');
  }
  /* «إغلاق»: everything is already saved; new food / drink lines can be sent to each department's printer first, then back to the tables */
  async function closeTable() {
    await load();
    const o = tb.order, unsent = o && o.status === 'open' ? o.items.filter(i => i.kind === 'product' && i.sent_batch == null) : [];
    const leave = (msg, kind) => { toast(msg, kind || 'ok'); location.hash = '#/lounge'; };
    if (!unsent.length || !can('pos', 'create')) return leave('انحفظت الطلبات على الطاولة');
    const by = {}; unsent.forEach(i => { (by[i.department] = by[i.department] || []).push(i); });
    const choice = await new Promise(resolve => {
      let done = false; const fin = v => { if (!done) { done = true; resolve(v); } };
      const m = modal('إغلاق الطاولة', h('div', {},
        h('p', {}, 'عندك طلبات جديدة ما انرسلت للتحضير. تريد ترسلها الحين لطابعة كل قسم؟'),
        Object.entries(by).map(([d, its]) => h('div', {class: 'card'}, h('b', {}, T[d] || d), h('div', {class: 'small muted'}, its.map(i => `${num(i.qty, 2)} × ${i.name}`).join('، ')))),
        h('div', {class: 'row'},
          h('button', {class: 'btn pri sp', type: 'button', onclick: () => { fin('send'); m.close(); }}, 'نعم، أرسل وأغلق'),
          h('button', {class: 'btn sp', type: 'button', onclick: () => { fin('skip'); m.close(); }}, 'أغلق بدون إرسال'))), {onclose: () => fin('stay')});
    });
    if (choice === 'stay') return;
    if (choice === 'skip') return leave('انحفظت الطلبات على الطاولة (لم تُرسل للأقسام بعد)');
    let r;
    try { r = await POST(`/api/orders/${o.id}/send`, {}); } catch (e) { return toast(e.message, 'err'); }
    const tk = r.tickets || [];
    if (!tk.length) return leave('انحفظت الطلبات على الطاولة');
    if (tk.every(t => t.status === 'printed')) return leave('أُرسلت الطلبات: ' + tk.map(t => `${T[t.department] || t.department} ← ${t.printer_name}`).join('، '));
    p5SendReport(tk, () => { location.hash = '#/lounge'; });
  }
  async function settle() {
    await load();
    if (!tb.order) throw new Error('لا توجد فاتورة على هذه الطاولة');
    if (tb.order.status !== 'open') throw new Error('الفاتورة ليست مفتوحة');
    if (tb.session) { if (!(await p5Confirm('جلسة اللعب ما زالت شغّالة. تنهيها وتحسب وقتها ثم تكمل الدفع؟', 'إنهاء ومتابعة'))) return; await endGame(); }
    const o = tb.order;
    if (!o.items.length) throw new Error('الفاتورة فارغة');
    await p5Pay(o, async r => {
      if (!r.completed) { await load(); return; }
      const full = (await GET('/api/orders/' + o.id)).order;
      p5ShowReceipt(full, {onclose: () => { location.hash = '#/lounge'; }});
    });
  }

  /* ---- products ---- */
  let editItems = false;
  async function reloadCatalog() { const [pp, cc] = await Promise.all([GET('/api/products'), GET('/api/categories')]); products = pp.products; cats = cc.categories; drawPicker(); }
  function drawPicker() {
    clear(picker);
    if (!canOrder && !canPlay) return;
    const chip = (k, l) => h('button', {type: 'button', class: 'cat-chip' + (cat === k ? ' on' : ''), onclick: () => { cat = k; editItems = false; drawPicker(); }}, l);
    const search = h('input', {type: 'search', placeholder: 'بحث عن صنف', value: q, 'aria-label': 'بحث عن صنف', oninput: e => { q = e.target.value; drawProductGrid(); }});
    const grid = h('div', {class: 'tp-products', id: 'tpgrid'});
    const inGames = cat === '__games';
    const manage = inGames ? (can('devices', 'create') || can('devices', 'edit')) : (can('products', 'create') || can('products', 'edit'));
    const canEditNow = inGames ? can('devices', 'edit') && games && games.length : can('products', 'edit') && products.length;
    picker.append(h('div', {class: 'row sb'}, h('h2', {}, 'إضافة للطاولة'), manage ? h('div', {class: 'row'},
        inGames ? (can('devices', 'create') ? btn('+ لعبة جديدة', () => gameForm(null), 'sm') : null) : (can('products', 'create') ? btn('+ صنف جديد', () => p6ProductForm({cats, categoryId: cat, onSaved: reloadCatalog}), 'sm') : null),
        canEditNow ? btn(editItems ? '✔ تم' : (inGames ? '✏️ تعديل الألعاب' : '✏️ تعديل الأصناف'), () => { editItems = !editItems; drawPicker(); }, 'sm' + (editItems ? ' pri' : '')) : null) : null),
      h('div', {class: 'cat-chips'}, canOrder ? chip('', 'الكل') : null, chip('__games', 'الألعاب'), canOrder ? cats.map(c => chip(String(c.id), c.name)) : null),
      editItems ? h('div', {class: 'note small'}, (cat === '__games' ? 'وضع التعديل: اضغط على أي لعبة لتعدّل اسمها أو وقتها أو سعرها أو تحذفها. (ما تُضاف للطاولة حتى تضغط «تم»)' : 'وضع التعديل: اضغط على أي صنف لتعدّل اسمه أو سعره أو صورته. (ما يُضاف للطاولة حتى تضغط «تم»)')) : null,
      search, grid);
    drawProductGrid();
    function drawProductGrid() {
      if (cat === '__games') return drawGames();
      clear(grid); const l = products.filter(p => (!cat || String(p.category_id) === cat) && (!q || p.name.includes(q)));
      if (!l.length) grid.append(h('div', {class: 'muted', style: 'grid-column:1/-1;padding:10px 0'}, products.length ? 'ما في أصناف بهذا القسم.' + (can('products', 'create') ? ' اضغط «+ صنف جديد» لإضافة أول صنف.' : '') : 'لا توجد أصناف بعد.' + (can('products', 'create') ? ' اضغط «+ صنف جديد».' : '')));
      l.forEach(p => {
        const src = prodSrc(p);       // no photo → just the name and price (no placeholder icon); with a photo → the item's own picture
        const inner = h('span', {class: 'pr'}, src ? h('span', {class: 'pimg'}, h('img', {src, alt: '', loading: 'lazy'})) : null, h('b', {}, p.name), h('small', {class: 'muted'}, money(p.price)));
        const kls = 'prod' + (src ? '' : ' nopic');
        if (editItems) grid.append(h('button', {type: 'button', class: kls + ' editing', onclick: () => p6ProductForm({product: p, cats, onSaved: reloadCatalog})}, inner, h('span', {class: 'pe', 'aria-hidden': 'true'}, '✏️')));
        else grid.append(p4Btn(inner, async () => addProduct(p), kls));
      });
    }
  }
  /* the «الألعاب» section: a tile is the game's name and price. Tapping it asks for the time and the price, then adds it to the table */
  const gameLine = g => g.price != null ? money(g.price) + (g.minutes ? ' • ' + g.minutes + ' د' : '') : (g.minutes ? g.minutes + ' د' : (g.platform === 'pc' ? 'كمبيوتر' : 'PS5'));
  async function reloadGames() {
    // Always refresh from the server when opening/redrawing the games section; a saved game must not stay hidden in stale page state.
    const result = await GET('/api/games');
    games = Array.isArray(result.games) ? result.games : [];
  }
  async function drawGames() {
    const grid = document.getElementById('tpgrid'); if (!grid) return;
    try { await reloadGames(); } catch (e) { fail(e); return; }
    clear(grid);
    const s = tb && tb.session, kind = String(tb && tb.device.kind || '').trim().toLowerCase(), canStart = !s && can('sessions', 'create');
    // Show the complete shared game catalogue on every table, including both PC and PS5 tables.
    const list = games;
    if (canStart) grid.append(h('div', {class: 'note small', style: 'grid-column:1/-1'}, 'الطاولة فاضية. اختر لعبة وحدّد الوقت والسعر حتى تبدأ الجلسة.'));
    if (canStart && !editItems) grid.append(p4Btn(h('span', {class: 'pr'}, h('b', {}, 'بدء بدون لعبة'), h('small', {class: 'muted'}, 'وقت وسعر')), async () => playDialog(null), 'prod nopic'));
    if (!list.length) grid.append(h('div', {class: 'muted', style: 'grid-column:1/-1;padding:10px 0'}, 'ما في ألعاب بعد.' + (can('devices', 'create') ? ' اضغط «+ لعبة جديدة» لإضافة أول لعبة.' : ' اطلب من المدير يضيفها.')));
    list.forEach(g => {
      const inner = h('span', {class: 'pr'}, h('b', {}, g.name), h('small', {class: 'muted'}, gameLine(g)));
      if (editItems) grid.append(h('button', {type: 'button', class: 'prod nopic editing', onclick: () => gameForm(g)}, inner, h('span', {class: 'pe', 'aria-hidden': 'true'}, '✏️')));
      else grid.append(p4Btn(inner, async () => playDialog(g), 'prod nopic' + (s && s.game_id === g.id ? ' on' : '')));
    });
  }
  async function playDialog(g) {
    const s = tb && tb.session;            // read the live state: the session may have started after this grid was drawn
    const d = tb.device, canPrice = can('pos', 'approve');
    if (s && !can('sessions', 'edit')) {
      if (!g) return toast('تعديل الجلسة متاح للكاشير فقط', 'err');
      await PATCH('/api/sessions/' + s.id, {game_id: g.id});
      toast('اللعبة: ' + g.name, 'ok'); gameSig = ''; return load();
    }
    if (!s && !can('sessions', 'create')) return toast('ما عندك صلاحية تبدأ جلسة', 'err');
    if (s && !s.plan_minutes) {            // open time is billed by the clock: only the game can change
      if (!g) return;
      await PATCH('/api/sessions/' + s.id, {game_id: g.id}); toast('اللعبة: ' + g.name, 'ok'); gameSig = ''; return load();
    }
    if (!s && !custs && can('customers', 'view')) { try { custs = (await GET('/api/customers')).customers; } catch (e) { /* optional */ } }
    const est = m => Math.ceil(d.hourly_rate * m / 60 / 250) * 250;          // only a hint: the server applies the real billing step
    const ownPrice = m => g && g.price != null && g.minutes === m ? g.price : null;
    const plans = s ? [] : (tb.plans || []);
    const choices = s ? [] : (plans.some(p => !p.minutes) ? plans : [{id: '', name: 'وقت مفتوح', minutes: null, price: d.hourly_rate}, ...plans]);
    let selPlan = null, priceTouched = false;
    const startMin = g && g.minutes ? g.minutes : (s ? '' : lastGameMin);
    const fields = [{name: 'minutes', label: s ? 'وقت إضافي (دقائق)' : 'الوقت (دقائق)', type: 'number', value: startMin, placeholder: s ? 'فارغ = تغيير اللعبة فقط' : 'فارغ = وقت مفتوح'}];
    if (canPrice) fields.push({name: 'price', label: 'السعر (د.ع)', type: 'number', value: g && g.price != null && g.minutes === startMin ? g.price : '', placeholder: 'فارغ = السعر التلقائي'});
    if (!s && custs && custs.length) fields.push({name: 'customer_id', label: 'العميل (اختياري)', type: 'select', options: [['', 'بدون عميل'], ...custs.map(c => [c.id, c.name + (c.phone ? ' - ' + c.phone : '')])]});
    const hint = h('div', {class: 'small muted', style: 'margin-top:8px'});
    const chips = choices.length ? h('div', {class: 'pl-chips', style: 'margin-bottom:10px'}) : null;
    const m = openForm(g ? g.name : 'بدء جلسة', fields, async v => {
      const mins = v.minutes != null ? Math.round(v.minutes) : null;
      if (mins != null && mins < 1) throw new Error('الوقت لازم يكون دقيقة وحدة أو أكثر');
      if (s) {
        const body = {game_id: g.id};
        if (mins) { body.add_minutes = mins; if (canPrice && v.price != null) body.add_price = v.price; }
        const r = await PATCH('/api/sessions/' + s.id, body);
        toast(mins ? `أُضيفت ${mins} دقيقة بسعر ${money(r.added_price)}` : 'اللعبة: ' + g.name, 'ok');
      } else {
        const body = {device_id: Number(id)};
        if (g) body.game_id = g.id;
        if (v.customer_id) body.customer_id = Number(v.customer_id);
        if (selPlan) { if (selPlan.id !== '') body.plan_id = selPlan.id; }
        else if (mins) { body.custom_minutes = mins; if (canPrice && v.price != null) body.custom_price = v.price; lastGameMin = mins; }
        await POST('/api/sessions', body);
        toast('بدأت الجلسة', 'ok');
      }
      gameSig = ''; await load();
    }, 'إضافة للطاولة');
    const form = m.el.querySelector('form'), mi = form.elements.minutes, pr = form.elements.price;
    const drawHint = () => {
      const n = mi.value === '' ? null : Math.round(Number(mi.value));
      const typed = pr && pr.value !== '' ? Number(pr.value) : null, own = n > 0 ? ownPrice(n) : null;
      const price = n > 0 ? (typed != null ? money(typed) : own != null ? money(own) : '≈ ' + money(est(n)) + (canPrice ? ' (تلقائي)' : ' (حسب سعر الطاولة)')) : '';
      hint.textContent = selPlan ? `${selPlan.name}: ${p5PlanTime(selPlan)} • ${p5PlanPrice(selPlan)}`
        : s ? (n > 0 ? `يُضاف ${n} دقيقة، السعر ${price}` : 'تغيير اللعبة فقط بدون وقت إضافي')
        : n > 0 ? `${n} دقيقة، السعر ${price}` : `وقت مفتوح: يُحسب بالساعة (${money(d.hourly_rate)} / ساعة)`;
    };
    const drawChips = () => { if (chips) clear(chips).append(choices.map(p => h('button', {type: 'button', class: 'pl-chip' + (selPlan && String(selPlan.id) === String(p.id) ? ' on' : ''), 'aria-pressed': String(!!selPlan && String(selPlan.id) === String(p.id)),
      onclick: () => { selPlan = p; priceTouched = false; mi.value = p.minutes || ''; if (pr) pr.value = ''; drawChips(); drawHint(); }}, h('b', {}, p.name), h('small', {}, p5PlanTime(p)), h('span', {class: 'num'}, p5PlanPrice(p))))); };
    if (pr) pr.addEventListener('input', () => { priceTouched = true; selPlan = null; drawChips(); drawHint(); });
    mi.addEventListener('input', () => {
      selPlan = null;
      if (pr && !priceTouched) { const n = mi.value === '' ? null : Math.round(Number(mi.value)), op = n > 0 ? ownPrice(n) : null; pr.value = op != null ? op : ''; }
      drawChips(); drawHint();
    });
    if (chips) form.insertBefore(chips, form.firstChild);
    form.insertBefore(hint, form.querySelector('button[type=submit]'));
    drawChips(); drawHint();
  }
  /* add / edit a game: its name, the platform, and (optionally) its usual time and price, which its tile shows */
  function gameForm(g) {
    const defaultPlatform = tb && tb.device && tb.device.kind === 'pc' ? 'pc' : 'ps5';
    const m = openForm(g ? 'تعديل اللعبة' : 'لعبة جديدة', [{name: 'name', label: 'اسم اللعبة', required: true, value: g && g.name},
      ...(g ? [] : [{name: 'platform', label: 'المنصة', type: 'select', options: [['pc', 'كمبيوتر'], ['ps5', 'PS5']], value: defaultPlatform}]),
      {name: 'minutes', label: 'الوقت المعتاد (دقائق، اختياري)', type: 'number', value: g && g.minutes != null ? g.minutes : '', keepEmpty: true},
      {name: 'price', label: 'السعر المعتاد (د.ع، اختياري)', type: 'number', value: g && g.price != null ? g.price : '', keepEmpty: true, hint: 'إذا كتبت السعر، اكتب الوقت أيضاً. تكدر تغيّرهم عند الإضافة للطاولة.'}],
      async v => {
        const payload = g ? v : {...v, platform: String(v.platform || defaultPlatform).toLowerCase()};
        if (g) await PATCH('/api/games/' + g.id, payload); else await POST('/api/games', payload);
        toast('تم الحفظ', 'ok'); gameSig = ''; await reloadGames(); drawPicker();
      });
    if (!g) {
      const platformSelect = m.el.querySelector('select[name="platform"]');
      if (platformSelect) platformSelect.value = defaultPlatform;
    }
    if (g && can('devices', 'edit')) m.el.querySelector('form').append(btn('حذف اللعبة', () => confirmBox(`حذف «${g.name}» من القائمة؟ الجلسات القديمة تبقى بالسجل.`,
      async () => { await PATCH('/api/games/' + g.id, {active: false}); toast('تم الحذف', 'ok'); m.close(); editItems = false; await reloadGames(); drawPicker(); }), 'bad block'));
  }
  async function addProduct(p) {
    let oid = tb.order && tb.order.id;
    if (!oid) oid = (await POST(`/api/devices/${id}/order`, {})).id;
    await POST(`/api/orders/${oid}/items`, {product_id: p.id, qty: 1});
    await load();
  }

  function tick() {
    if (!tb || !tb.session || tb.session.status !== 'active') return;
    const el = (Date.now() - fetchedAt) / 1000;
    const t = gameBox.querySelector('[data-t]'); if (t) t.textContent = dur(tb.session.seconds + el);
    const r = gameBox.querySelector('[data-r]'); if (r && tb.session.remaining_seconds != null) { const left = tb.session.remaining_seconds - el; r.textContent = left > 0 ? 'المتبقي ' + dur(left) : 'انتهى الوقت المحدد'; r.style.color = left > 0 ? '' : 'var(--bad)'; }
  }

  clear(root).append(head, gameBox, billBox, bar, picker);
  try {
    if (can('products', 'view')) { const [p, c] = await Promise.all([GET('/api/products'), GET('/api/categories')]); products = p.products; cats = c.categories; }
    if (canPlay) await reloadGames();
    await load();
    if (canPlay && (!canOrder || (!tb.session && can('sessions', 'create')))) cat = '__games';
    drawPicker();
  } catch (e) { fail(e); clear(root).append(h('div', {class: 'note'}, e.message), h('a', {href: '#/lounge', class: 'btn'}, '→ الطاولات')); return; }
  live(tick, 1000); live(() => load().catch(() => {}), 6000);
}});
