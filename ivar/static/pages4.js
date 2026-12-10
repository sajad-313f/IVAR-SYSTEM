'use strict';
/* IVAR GAMING pages4: kitchen, bookings, tournaments, marketing, cash boxes, CSV import and the two public screens
   (#/book/<slug>, #/t/<slug>[/<id>]). Names starting with p4/P4 are private helpers (all scripts share one global scope). */

const DEVICE_KINDS = [['pc', 'كمبيوتر'], ['ps5', 'PlayStation 5'], ['console', 'منصة ألعاب'], ['billiard', 'بلياردو'], ['vip', 'غرفة VIP'], ['other', 'أخرى']];
const kindLabel = k => (DEVICE_KINDS.find(x => x[0] === k) || [k, k])[1];
const kindIcon = k => ({pc: '🖥', ps5: '🎮', console: '🕹', billiard: '🎱', vip: '👑', other: '✨'}[k] || '🎮');

/* ---------------- shared helpers ---------------- */
const P4_DAYS = ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت'];
const P4_MONTHS = ['كانون الثاني', 'شباط', 'آذار', 'نيسان', 'أيار', 'حزيران', 'تموز', 'آب', 'أيلول', 'تشرين الأول', 'تشرين الثاني', 'كانون الأول'];
const P4_MINUTES = [[30, '30 دقيقة'], [60, 'ساعة'], [90, 'ساعة ونصف'], [120, 'ساعتان'], [180, '3 ساعات'], [240, '4 ساعات']];
const p4Local = {get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* storage blocked */ } }};
const p4Pad = n => String(n).padStart(2, '0');
const p4Ymd = s => new Intl.DateTimeFormat('en-CA', {timeZone: TZ}).format(new Date(s));      // instant -> Baghdad YYYY-MM-DD
const p4Hm = s => new Intl.DateTimeFormat('en-GB', {timeZone: TZ, hour: '2-digit', minute: '2-digit', hourCycle: 'h23'}).format(new Date(s));   // instant -> Baghdad HH:MM
const p4T12 = s => new Intl.DateTimeFormat('ar-IQ-u-nu-latn', {timeZone: TZ, hour: 'numeric', minute: '2-digit', hour12: true}).format(new Date(s));
const p4Parts = ymd => ymd.split('-').map(Number);
const p4AddDays = (ymd, n) => { const [y, m, d] = p4Parts(ymd); return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10); };
const p4Dow = ymd => { const [y, m, d] = p4Parts(ymd); return new Date(Date.UTC(y, m - 1, d)).getUTCDay(); };
const p4DayName = ymd => { const t = today(); return ymd === t ? 'اليوم' : ymd === p4AddDays(t, 1) ? 'غداً' : P4_DAYS[p4Dow(ymd)]; };
const p4DateLong = ymd => { const [, m, d] = p4Parts(ymd); return `${P4_DAYS[p4Dow(ymd)]} ${d} ${P4_MONTHS[m - 1]}`; };
const p4HmLabel = hm => { const [hh, mm] = hm.split(':').map(Number); return `${hh % 12 || 12}:${p4Pad(mm)} ${hh >= 12 ? 'م' : 'ص'}`; };
const p4MinLabel = m => (P4_MINUTES.find(x => x[0] === m) || [m, m + ' دقيقة'])[1];
const p4NextSlot = () => { const [hh, mm] = p4Hm(new Date()).split(':').map(Number); const t = Math.min(1410, Math.ceil((hh * 60 + mm + 30) / 30) * 30); return p4Pad(Math.floor(t / 60)) + ':' + p4Pad(t % 60); };
const p4DaysAgo = s => Math.floor((Date.now() - new Date(s).getTime()) / 864e5);
/* Arabic-Indic digits -> Latin, then keep only digits and a leading + */
const p4Phone = s => String(s || '').replace(/[٠-٩]/g, d => '٠١٢٣٤٥٦٧٨٩'.indexOf(d)).replace(/[۰-۹]/g, d => '۰۱۲۳۴۵۶۷۸۹'.indexOf(d)).replace(/[^\d+]/g, '');
/* same rule as the server's wa_number(): Iraqi numbers get 964 in front */
function p4WaNumber(phone) {
  let d = String(phone || '').replace(/\D/g, '');
  if (d.startsWith('00')) d = d.slice(2);
  if (!d.startsWith('964')) { if (d.startsWith('0')) d = '964' + d.slice(1); else if (d.length === 10 && d.startsWith('7')) d = '964' + d; }
  return d.length >= 10 && d.length <= 15 ? d : null;
}
const p4PhoneLink = p => p ? h('a', {class: 'num', dir: 'ltr', href: 'tel:' + String(p).replace(/[^\d+]/g, '')}, p) : null;
const p4Sel = (opts, value, attrs = {}) => h('select', attrs, opts.map(([v, l]) => h('option', {value: v, selected: String(v) === String(value ?? '')}, l)));
const p4Field = (label, input, hint) => h('div', {}, h('label', {}, label), input, hint ? h('div', {class: 'small muted'}, hint) : null);
const p4Empty = (icon, title, sub) => h('div', {class: 'empty'}, h('div', {class: 'big-ico'}, icon), h('b', {}, title), sub ? h('div', {class: 'muted small'}, sub) : null);
const p4Chip = t => h('span', {class: 'chip'}, t);
/* force dir=ltr on named inputs of an open form (phones, numbers) */
const p4Ltr = (m, ...names) => names.forEach(n => { const el = m.el.querySelector(`[name="${n}"]`); if (el) el.setAttribute('dir', 'ltr'); });

/* a button that is disabled while its async handler runs; handler errors go to the red toast */
function p4Btn(text, fn, cls = '') {
  const b = h('button', {class: 'btn ' + cls, type: 'button'}, text);
  b.addEventListener('click', async () => {
    if (b.disabled) return;
    b.disabled = true;
    try { await fn(b); } catch (e) { fail(e); } finally { b.disabled = false; }
  });
  return b;
}

async function p4Copy(text) {
  try { await navigator.clipboard.writeText(text); toast('تم نسخ الرابط', 'ok'); return; } catch (e) { /* fall back to the old way */ }
  const ta = h('textarea', {readonly: true, style: 'position:fixed;top:0;inset-inline-start:0;opacity:0;width:1px;height:1px'}, text);
  document.body.append(ta); ta.focus(); ta.select(); ta.setSelectionRange(0, text.length);
  let ok = false; try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
  ta.remove();
  toast(ok ? 'تم نسخ الرابط' : 'تعذر النسخ تلقائياً. اضغط مطولاً على الرابط ثم انسخه.', ok ? 'ok' : 'err');
}
function p4LinkCard(title, url, hint) {
  return h('div', {class: 'card p4-link'}, h('div', {class: 'row sb'}, h('b', {}, title)),
    hint ? h('div', {class: 'small muted'}, hint) : null,
    h('div', {class: 'link-box num small'}, url),
    h('div', {class: 'row'}, p4Btn('نسخ الرابط', () => p4Copy(url), 'pri sp'), h('a', {class: 'btn sp', href: url, target: '_blank', rel: 'noopener'}, 'فتح الصفحة')));
}

/* horizontal strip of the next N days; counts = {ymd: n} draws a dot under days that have bookings */
function p4DateStrip(selected, days, onpick, counts = {}) {
  const t0 = today();
  return h('div', {class: 'dstrip'}, Array.from({length: days}, (_, i) => {
    const d = p4AddDays(t0, i), on = d === selected, [, m, dd] = p4Parts(d);
    return h('button', {type: 'button', class: 'dchip' + (on ? ' on' : ''), 'aria-pressed': String(on), onclick: () => onpick(d)},
      h('small', {}, p4DayName(d)), h('b', {}, dd), h('small', {}, dd + '/' + m), counts[d] ? h('i', {title: counts[d] + ' حجز'}) : h('i', {class: 'off'}));
  }));
}

/* ---------------- kitchen & bar board ---------------- */
const P4_PREP = {new: ['جديد', 'warn', 'ابدأ التحضير'], preparing: ['قيد التحضير', 'acc', 'جاهز للتسليم'], ready: ['جاهز', 'ok', 'تم التسليم'], served: ['سُلّم', '', '']};
const P4_NEXT = {new: 'preparing', preparing: 'ready', ready: 'served'};
let p4Audio = null;
function p4AudioCtx() {
  try { p4Audio = p4Audio || new (window.AudioContext || window.webkitAudioContext)(); if (p4Audio.state === 'suspended') p4Audio.resume(); } catch (e) { p4Audio = null; }
  return p4Audio;
}
function p4Beep() {
  const ctx = p4AudioCtx();
  if (!ctx) return;
  try {
    [0, .22].forEach((off, i) => {
      const o = ctx.createOscillator(), g = ctx.createGain(), t = ctx.currentTime + off;
      o.type = 'sine'; o.frequency.value = i ? 1175 : 880;
      g.gain.setValueAtTime(.0001, t); g.gain.exponentialRampToValueAtTime(.35, t + .03); g.gain.exponentialRampToValueAtTime(.0001, t + .2);
      o.connect(g); g.connect(ctx.destination); o.start(t); o.stop(t + .22);
    });
  } catch (e) { /* audio not available */ }
}
const p4Elapsed = since => { const m = Math.max(0, Math.floor((Date.now() - new Date(since).getTime()) / 60000)); return {m, text: m < 1 ? 'الآن' : m < 60 ? m + ' د' : Math.floor(m / 60) + ' س ' + (m % 60) + ' د'}; };

page('kitchen', {title: 'المطبخ والبار', icon: '👨‍🍳', perm: ['kitchen', 'view'], async render(root) {
  let dept = 'all', orders = [], depts = {}, seen = null, seq = 0, sig = '', errShown = false, beepOn = p4Local.get('ivar_kitchen_beep') === '1';
  const canEdit = can('kitchen', 'edit');
  const tabsBox = h('div'), board = h('div'), stamp = h('span', {class: 'small muted'});
  const beepBtn = h('button', {class: 'btn sm', type: 'button', onclick: toggleBeep});
  function paintBeep() { beepBtn.textContent = beepOn ? '🔔 التنبيه الصوتي: يعمل' : '🔕 التنبيه الصوتي: متوقف'; beepBtn.classList.toggle('on', beepOn); }
  function toggleBeep() { beepOn = !beepOn; p4Local.set('ivar_kitchen_beep', beepOn ? '1' : '0'); if (beepOn) p4Beep(); paintBeep(); }
  if (beepOn) document.addEventListener('pointerdown', () => p4AudioCtx(), {once: true});   // browsers only allow sound after a first touch

  function itemRow(i) {
    const [lab, kind, nextLab] = P4_PREP[i.prep_status] || P4_PREP.new, nxt = P4_NEXT[i.prep_status];
    return h('div', {class: 'k-item'},
      h('div', {class: 'nm'}, h('div', {class: 'k-name'}, h('b', {class: 'num'}, num(i.qty, 2) + ' ×'), ' ' + i.name), i.note ? h('div', {class: 'k-note'}, '📝 ' + i.note) : null, h('div', {style: 'margin-top:4px'}, badge(lab, kind))),
      canEdit && nxt ? p4Btn(nextLab, async () => { await POST(`/api/kitchen/items/${i.id}/status`, {status: nxt}); await load(); }, 'k-btn ' + (i.prep_status === 'ready' ? 'ok' : 'pri')) : null);
  }
  function orderCard(o, items) {
    const el = p4Elapsed(o.since), late = el.m >= 10;
    return h('div', {class: 'card k-card' + (late ? ' late' : '')},
      h('div', {class: 'row sb'}, h('div', {}, h('b', {class: 'num'}, '#' + o.number), h('div', {class: 'small muted'}, o.device_name || o.label || 'طلب من الكاشير')),
        h('span', {class: 'k-time' + (late ? ' late' : ''), 'data-since': o.since}, '⏱ ' + el.text)),
      items.map(itemRow));
  }
  function draw() {
    const counts = {all: 0};
    orders.forEach(o => o.items.forEach(i => { counts.all++; counts[i.department] = (counts[i.department] || 0) + 1; }));
    clear(tabsBox).append(tabs([['all', `الكل (${counts.all})`], ...Object.entries(depts).map(([k, l]) => [k, `${l} (${counts[k] || 0})`])], dept, k => { dept = k; draw(); }));
    const shown = orders.map(o => ({o, items: dept === 'all' ? o.items : o.items.filter(i => i.department === dept)})).filter(x => x.items.length);
    clear(board).append(shown.length ? h('div', {class: 'p4-grid'}, shown.map(x => orderCard(x.o, x.items)))
      : p4Empty('✅', 'لا توجد طلبات بانتظار التحضير', 'ستظهر الطلبات هنا تلقائياً عندما يرسلها الكاشير أو الزبون. الشاشة تتحدث كل 10 ثوانٍ.'));
  }
  function tick() {
    root.querySelectorAll('[data-since]').forEach(el => {
      const e = p4Elapsed(el.dataset.since), late = e.m >= 10;
      el.textContent = '⏱ ' + e.text; el.classList.toggle('late', late);
      const c = el.closest('.k-card'); if (c) c.classList.toggle('late', late);
    });
  }
  async function load(silent) {
    const my = ++seq;
    try {
      const r = await GET('/api/kitchen');
      if (my !== seq || !root.isConnected) return;
      orders = r.orders; depts = r.departments; errShown = false;
      const ids = new Set(orders.flatMap(o => o.items.map(i => i.id)));
      if (seen && beepOn && [...ids].some(id => !seen.has(id))) p4Beep();
      seen = ids;
      stamp.textContent = 'آخر تحديث ' + ftime(new Date());
      const s = JSON.stringify([orders, depts]);
      if (s !== sig) { sig = s; draw(); }
    } catch (e) { if (!silent || !errShown) fail(e); errShown = true; }
  }
  paintBeep();
  clear(root).append(h('div', {class: 'p4'},
    h('div', {class: 'row sb'}, h('h1', {}, 'المطبخ والبار'), h('div', {class: 'row'}, beepBtn, btn('تحديث', () => load(), 'sm'))),
    h('div', {class: 'row sb', style: 'margin-bottom:8px'}, stamp, !canEdit ? badge('عرض فقط', 'warn') : null),
    tabsBox, board));
  await load();
  live(() => load(true), 10000); live(tick, 15000);
}});

/* ---------------- bookings ---------------- */
/* a button that opens a confirmation first; errors from the confirmed action go to the red toast */
const p4Ask = (text, msg, fn, label, cls = '', bad = true) => btn(text, () => confirmBox(msg, async () => { try { await fn(); } catch (e) { fail(e); } }, label, bad), cls);
const P4_BSTATUS = {pending: ['بانتظار التأكيد', 'warn'], confirmed: ['مؤكد', 'ok'], cancelled: ['ملغي', 'bad'], noshow: ['لم يحضر', 'bad'], completed: ['حضر', 'acc']};
const p4BookingUrl = () => location.origin + '/#/book/' + (state.slug || 'main');

page('bookings', {title: 'الحجوزات', icon: '📅', perm: ['bookings', 'view'], async render(root) {
  let day = today(), list = [], counts = {};
  const canEdit = can('bookings', 'edit'), canCreate = can('bookings', 'create');
  const stripBox = h('div'), pendBox = h('div'), dayBox = h('div');

  async function load() {
    const r = await GET(`/api/bookings?from=${today()}&to=${p4AddDays(today(), 14)}`);
    list = r.bookings; counts = {};
    list.forEach(b => { if (b.status !== 'cancelled') { const d = p4Ymd(b.starts_at); counts[d] = (counts[d] || 0) + 1; } });
    draw();
  }
  async function doAction(b, action, msg) { await POST(`/api/bookings/${b.id}/${action}`); toast(msg, 'ok'); await load(); }

  function card(b) {
    const [lab, kind] = P4_BSTATUS[b.status] || [b.status, ''], live = ['pending', 'confirmed'].includes(b.status), acts = [];
    if (canEdit && b.status === 'pending') acts.push(p4Btn('تأكيد الحجز', () => doAction(b, 'confirm', 'تم تأكيد الحجز'), 'ok sm'));
    if (canEdit && b.status === 'confirmed') acts.push(p4Btn('حضر', () => doAction(b, 'arrived', 'تم تسجيل الحضور'), 'ok sm'), p4Btn('لم يحضر', () => doAction(b, 'noshow', 'تم التسجيل'), 'sm'));
    if (canEdit && live) acts.push(btn('تعديل', () => bookingForm(b), 'sm'), p4Ask('إلغاء', 'إلغاء حجز ' + b.who + '؟', () => doAction(b, 'cancel', 'تم إلغاء الحجز'), 'إلغاء الحجز', 'bad sm'));
    return h('div', {class: 'card b-card' + (b.status === 'pending' ? ' pend' : '')},
      h('div', {class: 'row sb'}, h('b', {}, kindIcon(b.kind) + ' ' + b.device_name), badge(lab, kind)),
      h('div', {class: 'b-time num'}, p4T12(b.starts_at) + ' – ' + p4T12(b.ends_at), h('small', {}, '  •  ' + p4MinLabel(b.minutes))),
      h('div', {class: 'row', style: 'gap:8px;flex-wrap:wrap'}, h('span', {}, b.who || ''), p4PhoneLink(b.phone), b.source === 'online' ? badge('عبر الرابط', 'acc') : null),
      b.note ? h('div', {class: 'small muted'}, b.note) : null, acts.length ? h('div', {class: 'row'}, acts) : null);
  }
  function draw() {
    clear(stripBox).append(p4DateStrip(day, 14, d => { day = d; draw(); }, counts));
    const pend = list.filter(b => b.status === 'pending');
    clear(pendBox).append(pend.length ? h('div', {class: 'note warn-note'}, h('b', {}, `${pend.length} طلب حجز بانتظار تأكيدك`),
      h('div', {class: 'small'}, 'وصلت هذه الطلبات من رابط الحجز. اتصل بالزبون أو أكّد مباشرة.'),
      pend.map(b => h('div', {class: 'row sb p4-pend'}, h('div', {}, h('b', {}, b.who), ' ', p4PhoneLink(b.phone), h('div', {class: 'small muted'}, `${b.device_name} • ${p4DateLong(p4Ymd(b.starts_at))} ${p4T12(b.starts_at)}`)),
        canEdit ? h('div', {class: 'row'}, p4Btn('تأكيد', () => doAction(b, 'confirm', 'تم تأكيد الحجز'), 'ok sm'), p4Btn('رفض', () => doAction(b, 'cancel', 'تم إلغاء الطلب'), 'bad sm')) : null))) : null);
    const rows = list.filter(b => p4Ymd(b.starts_at) === day && b.status !== 'cancelled');
    const byDev = new Map();
    rows.forEach(b => { if (!byDev.has(b.device_id)) byDev.set(b.device_id, []); byDev.get(b.device_id).push(b); });
    clear(dayBox).append(h('h2', {}, p4DateLong(day)), rows.length ? [...byDev.values()].map(g => h('div', {class: 'b-group'}, g.map(card)))
      : p4Empty('📅', 'لا توجد حجوزات في هذا اليوم', canCreate ? 'اضغط «+ حجز» لإضافة حجز جديد.' : null));
  }
  async function bookingForm(b) {
    const [dv, cu] = await Promise.all([GET('/api/devices'), b ? null : GET('/api/customers')]);
    const devs = dv.devices.filter(d => d.state !== 'broken').map(d => [d.id, kindIcon(d.kind) + ' ' + d.name]);
    if (!devs.length) return toast('أضف أجهزة من صفحة الصالة أولاً', 'err');
    const when = b ? {date: p4Ymd(b.starts_at), time: p4Hm(b.starts_at), minutes: b.minutes} : {date: day, time: p4NextSlot(), minutes: 60};
    const fields = [{name: 'device_id', label: 'الجهاز', type: 'select', options: devs, value: b ? b.device_id : devs[0][0]},
      ...(b ? [] : [{name: 'customer_id', label: 'العميل (اختياري)', type: 'select', options: [['', 'زبون غير مسجّل'], ...cu.customers.map(c => [c.id, c.name + (c.phone ? ' - ' + c.phone : '')])]},
        {name: 'guest_name', label: 'اسم الحاجز (إذا لم تختر عميلاً)'}, {name: 'guest_phone', label: 'رقم الهاتف'}]),
      {name: 'date', label: 'التاريخ', type: 'date', value: when.date, required: true}, {name: 'time', label: 'الوقت', type: 'time', value: when.time, required: true},
      {name: 'minutes', label: 'المدة', type: 'select', options: P4_MINUTES, value: when.minutes}, {name: 'note', label: 'ملاحظة', value: b ? b.note || '' : ''}];
    const m = openForm(b ? 'تعديل الحجز' : 'حجز جديد', fields, async v => {
      const o = {...v, device_id: Number(v.device_id), minutes: Number(v.minutes)};
      if (o.customer_id) o.customer_id = Number(o.customer_id); else delete o.customer_id;
      if (b) await PATCH('/api/bookings/' + b.id, o); else await POST('/api/bookings', o);
      toast(b ? 'تم حفظ التعديل' : 'تم إضافة الحجز', 'ok'); day = o.date; await load();
    }, b ? 'حفظ' : 'تأكيد الحجز');
    p4Ltr(m, 'guest_phone', 'date', 'time');
  }

  clear(root).append(h('div', {class: 'p4'}, h('div', {class: 'row sb'}, h('h1', {}, 'الحجوزات'), canCreate ? btn('+ حجز', () => bookingForm(), 'pri sm') : null),
    stripBox, pendBox, dayBox, p4LinkCard('رابط الحجز للزبائن', p4BookingUrl(), 'انشره في إنستغرام أو واتساب. يختار الزبون الجهاز والوقت، ويصلك طلب بانتظار تأكيدك. لا يُحجز الوقت نهائياً قبل تأكيدك.')));
  await load();
  live(() => load().catch(() => {}), 30000);
}});

/* ---------------- tournaments ---------------- */
const P4_TSTATUS = {open: ['التسجيل مفتوح', 'ok'], running: ['جارية', 'acc'], finished: ['منتهية', ''], cancelled: ['ملغاة', 'bad']};
const p4TUrl = (id) => location.origin + '/#/t/' + (state.slug || 'main') + (id ? '/' + id : '');

/* bracket shared by the staff screen and the public screen. onMatch(m) makes ready matches tappable. */
function p4Bracket(v, onMatch) {
  if (!v.rounds.length) return null;
  const side = (m, n) => {
    const name = m['p' + n + '_name'], win = m.winner && m.winner === m['p' + n], sc = m['score' + n];
    return h('div', {class: 'mp' + (win ? ' w' : '') + (m.status === 'done' && !win ? ' l' : '')}, h('span', {class: 'pn'}, name || (m.status === 'bye' ? '—' : 'بانتظار الفائز')), sc != null ? h('b', {class: 'num'}, sc) : null);
  };
  return h('div', {class: 'bracket'}, v.rounds.map(r => h('div', {class: 'rnd'}, h('div', {class: 'rn'}, r.name),
    r.matches.map(m => {
      const tappable = onMatch && m.status === 'ready';
      return h(tappable ? 'button' : 'div', {class: 'match ' + m.status, type: tappable ? 'button' : null, onclick: tappable ? () => onMatch(m) : null},
        side(m, 1), side(m, 2), m.status === 'bye' ? h('small', {class: 'muted'}, 'تأهل مباشر') : tappable ? h('small', {class: 'tap'}, 'اضغط لإدخال النتيجة') : null);
    }))));
}
const p4Champion = v => v.tournament.champion_name ? h('div', {class: 'champ'}, h('div', {class: 'trophy'}, '🏆'), h('small', {}, 'بطل البطولة'), h('b', {}, v.tournament.champion_name)) : null;

page('tournaments', {title: 'البطولات', icon: '🏆', perm: ['tournaments', 'view'], async render(root, arg) { return arg ? p4TournamentDetail(root, Number(arg)) : p4TournamentList(root); }});

async function p4TournamentList(root) {
  const r = await GET('/api/tournaments'), canCreate = can('tournaments', 'create');
  const create = () => openForm('بطولة جديدة', [{name: 'name', label: 'اسم البطولة', required: true}, {name: 'game', label: 'اللعبة'},
    {name: 'date', label: 'تاريخ البطولة', type: 'date'}, {name: 'time', label: 'الوقت', type: 'time', value: '18:00'}, {name: 'entry_fee', label: 'رسم الاشتراك (د.ع)', type: 'number', value: 0},
    {name: 'prize', label: 'الجائزة'}, {name: 'max_players', label: 'أقصى عدد لاعبين', type: 'number', value: 16, required: true},
    {name: 'rules', label: 'القوانين', type: 'textarea'}, {name: 'is_public', label: 'تظهر في الصفحة العامة للزبائن', type: 'checkbox', value: true}],
  async v => { const j = await POST('/api/tournaments', v); toast('تم إنشاء البطولة', 'ok'); location.hash = '#/tournaments/' + j.id; });
  clear(root).append(h('div', {class: 'p4'}, h('div', {class: 'row sb'}, h('h1', {}, 'البطولات'), canCreate ? btn('+ بطولة', create, 'pri sm') : null),
    r.tournaments.length ? h('div', {class: 'p4-grid'}, r.tournaments.map(t => {
      const [lab, k] = P4_TSTATUS[t.status] || [t.status, ''];
      return h('a', {class: 'card t-card', href: '#/tournaments/' + t.id}, h('div', {class: 'row sb'}, h('b', {}, '🏆 ' + t.name), badge(lab, k)),
        h('div', {class: 'small muted'}, [t.game, t.starts_at ? fdt(t.starts_at) : null].filter(Boolean).join(' • ')),
        h('div', {class: 'row sb small'}, h('span', {}, `اللاعبون ${t.players_count}/${t.max_players}`), t.entry_fee ? h('span', {}, 'الاشتراك ' + money(t.entry_fee)) : h('span', {}, 'اشتراك مجاني')),
        t.champion_name ? h('div', {class: 'small'}, '🥇 ' + t.champion_name) : t.prize ? h('div', {class: 'small'}, '🎁 ' + t.prize) : null);
    })) : p4Empty('🏆', 'لا توجد بطولات بعد', canCreate ? 'أنشئ أول بطولة، وشارك رابطها مع الزبائن ليسجّلوا بأنفسهم.' : null)));
}

async function p4TournamentDetail(root, id) {
  const canEdit = can('tournaments', 'edit'), canAdd = can('tournaments', 'create'), box = h('div', {class: 'p4'});
  clear(root).append(box);
  async function load() {
    const v = await GET('/api/tournaments/' + id);
    if (!root.isConnected) return;
    draw(v);
  }
  function draw(v) {
    const t = v.tournament, [lab, k] = P4_TSTATUS[t.status] || [t.status, ''], open = t.status === 'open';
    const addPlayer = async () => {
      const cu = await GET('/api/customers');
      const m = openForm('إضافة لاعب', [{name: 'customer_id', label: 'عميل مسجّل (اختياري)', type: 'select', options: [['', 'لاعب جديد'], ...cu.customers.map(c => [c.id, c.name])]},
        {name: 'name', label: 'اسم اللاعب (إذا لم تختر عميلاً)'}, {name: 'phone', label: 'الهاتف'}, {name: 'paid', label: 'دفع رسم الاشتراك', type: 'checkbox'}],
      async x => { const o = {...x}; if (o.customer_id) o.customer_id = Number(o.customer_id); else delete o.customer_id; await POST(`/api/tournaments/${id}/players`, o); toast('تمت إضافة اللاعب', 'ok'); await load(); });
      p4Ltr(m, 'phone');
    };
    const result = m => {
      const a = h('input', {type: 'number', inputmode: 'numeric', min: 0, value: m.score1 ?? '', dir: 'ltr'}), b = h('input', {type: 'number', inputmode: 'numeric', min: 0, value: m.score2 ?? '', dir: 'ltr'});
      const mo = modal('نتيجة المباراة', h('div', {}, h('div', {class: 'row'}, h('div', {class: 'sp'}, h('label', {}, m.p1_name), a), h('div', {class: 'sp'}, h('label', {}, m.p2_name), b)),
        h('div', {class: 'small muted'}, 'لا تُقبل نتيجة تعادل. الفائز ينتقل تلقائياً للدور التالي.'),
        p4Btn('حفظ النتيجة', async () => { await POST(`/api/tournaments/${id}/matches/${m.id}/result`, {score1: Number(a.value), score2: Number(b.value)}); mo.close(); toast('تم حفظ النتيجة', 'ok'); await load(); }, 'pri block')));
    };
    const cancelBtn = p4Ask('إلغاء البطولة', 'إلغاء البطولة؟', async () => { await PATCH('/api/tournaments/' + id, {status: 'cancelled'}); await load(); }, 'إلغاء البطولة', 'bad sm');
    const cols = [{t: 'اللاعب', f: p => h('span', {}, p.name, p.source === 'online' ? [' ', badge('عبر الرابط', 'acc')] : null)}, {t: 'الهاتف', f: p => p4PhoneLink(p.phone) || ''},
      {t: 'الاشتراك', f: p => canEdit && open ? p4Btn(p.paid ? 'مدفوع ✓' : 'غير مدفوع', async () => { await PATCH(`/api/tournaments/${id}/players/${p.id}`, {paid: !p.paid}); await load(); }, 'sm ' + (p.paid ? 'ok' : '')) : badge(p.paid ? 'مدفوع' : 'غير مدفوع', p.paid ? 'ok' : 'warn')},
      ...(canEdit && open ? [{t: '', f: p => p4Ask('حذف', 'حذف ' + p.name + ' من البطولة؟', async () => { await DEL(`/api/tournaments/${id}/players/${p.id}`); await load(); }, 'حذف', 'bad sm')}] : [])];
    clear(box).append(h('div', {class: 'row sb'}, h('a', {href: '#/tournaments', class: 'btn sm'}, '→ البطولات'), badge(lab, k)),
      h('h1', {style: 'margin-top:12px'}, t.name),
      h('div', {class: 'chips'}, [t.game, t.starts_at ? fdt(t.starts_at) : null, t.entry_fee ? 'الاشتراك ' + money(t.entry_fee) : 'اشتراك مجاني', t.prize ? '🎁 ' + t.prize : null, `اللاعبون ${t.players_count}/${t.max_players}`].filter(Boolean).map(p4Chip)),
      t.rules ? h('div', {class: 'note'}, t.rules) : null, p4Champion(v),
      canEdit && open ? h('div', {class: 'row'}, p4Ask('بدء البطولة', 'سيتم توزيع اللاعبين عشوائياً على جدول المباريات، وتُحسب المباريات المجانية (تأهل مباشر) تلقائياً. بعد البدء لا يمكن إضافة أو حذف لاعبين.', async () => { await POST(`/api/tournaments/${id}/start`); toast('بدأت البطولة', 'ok'); await load(); }, 'ابدأ البطولة', 'pri sp', false), cancelBtn) : null,
      canEdit && t.status === 'running' ? cancelBtn : null,
      v.rounds.length ? [h('h2', {}, 'جدول المباريات'), p4Bracket(v, canEdit && t.status === 'running' ? result : null)] : null,
      h('div', {class: 'row sb'}, h('h2', {}, `اللاعبون (${v.players.length})`), canAdd && open ? btn('+ لاعب', addPlayer, 'sm pri') : null),
      h('div', {class: 'card'}, table(cols, v.players, 'لا يوجد لاعبون بعد. أضفهم هنا أو شارك رابط التسجيل.')),
      t.is_public && t.status !== 'cancelled' ? p4LinkCard('رابط البطولة للزبائن', p4TUrl(id), 'يرى الزبون الجدول والنتائج ويسجّل اسمه. يبقى التسجيل «غير مدفوع» حتى تؤكده أنت.') : null);
  }
  await load();
}

/* ---------------- marketing & CRM (WhatsApp click-to-send) ---------------- */
/* [summary key, icon, label, kind, days, default template] */
const P4_SEGS = [['birthday_today', '🎂', 'عيد ميلادهم اليوم', 'birthday_today', 0, 'birthday'], ['birthday_week', '🎁', 'عيد ميلاد خلال أسبوع', 'birthday_week', 0, 'birthday'],
  ['birthday_month', '🎈', 'عيد ميلاد هذا الشهر', 'birthday_month', 0, 'birthday'], ['inactive_30', '💤', 'غابوا 30 يوماً', 'inactive', 30, 'winback'],
  ['inactive_60', '😴', 'غابوا 60 يوماً', 'inactive', 60, 'winback'], ['vip', '👑', 'عملاء VIP', 'vip', 0, 'offer'], ['frequent', '🔥', 'الأكثر زيارة', 'frequent', 5, 'offer'],
  ['new_30', '🌱', 'جدد آخر 30 يوم', 'new', 30, 'offer'], ['all', '👥', 'كل العملاء', 'all', 0, 'offer']];
const P4_TPL = [['birthday', 'تهنئة عيد ميلاد'], ['winback', 'عودة زبون غائب'], ['offer', 'عرض خاص'], ['tournament', 'دعوة لبطولة']];

page('marketing', {title: 'التسويق والعملاء', icon: '📣', perm: ['marketing', 'view'], async render(root) {
  const canSend = can('marketing', 'create'), canTpl = can('settings', 'edit');
  let sel = null, skip = false, data = null, tplKey = 'offer', text = '';
  const segBox = h('div', {class: 'seg-grid'}), panel = h('div'), sum = (await GET('/api/crm/summary')).segments;
  let links = [];

  function drawSegs() {
    clear(segBox).append(P4_SEGS.map(s => h('button', {type: 'button', class: 'seg' + (sel && sel[0] === s[0] ? ' on' : ''), onclick: () => pick(s)},
      h('span', {class: 'si'}, s[1]), h('b', {class: 'num'}, sum[s[0]] ?? 0), h('small', {}, s[2]))));
  }
  const compose = c => text.replace(/\{name\}/g, (c.name || '').trim().split(/\s+/)[0]).replace(/\{lounge\}/g, data.lounge || state.business);
  const waHref = c => c.wa ? `https://wa.me/${c.wa}?text=${encodeURIComponent(compose(c))}` : null;
  function refreshLinks() { links.forEach(([a, c]) => { const u = waHref(c); if (u) a.setAttribute('href', u); }); }
  async function pick(s) { sel = s; tplKey = s[5]; await loadSeg(); }
  async function loadSeg() {
    try {
      data = await GET(`/api/crm/segment?kind=${sel[3]}&days=${sel[4] || 30}${skip ? '&skip_contacted_days=7' : ''}`);
      text = data.templates[tplKey] || '';
      drawSegs(); drawPanel();
    } catch (e) { fail(e); }
  }
  function row(c) {
    const a = c.wa ? h('a', {class: 'btn ok sm', target: '_blank', rel: 'noopener', href: waHref(c)}, '💬 واتساب') : badge('رقم غير صالح', 'bad');
    const note = h('div', {class: 'small muted'}, [`${c.visits} زيارة`, `${c.points} نقطة`, c.days_since != null ? `آخر زيارة قبل ${c.days_since} يوم` : 'لم يزر بعد', c.birthday ? '🎂 ' + c.birthday.slice(-5) : null].filter(Boolean).join(' • '));
    const tag = h('div', {class: 'small'}, c.last_contacted ? '✔ تم التواصل قبل ' + p4DaysAgo(c.last_contacted) + ' يوم' : '');
    if (c.wa && canSend) a.addEventListener('click', () => {
      POST('/api/crm/contacted', {customer_id: c.id, kind: tplKey}).then(() => { clear(tag).append('✔ تم التواصل الآن'); }).catch(fail);
    });
    if (c.wa) links.push([a, c]);
    return h('div', {class: 'cust-row'}, h('div', {class: 'av'}, initials(c.name)), h('div', {class: 'sp'}, h('b', {}, c.name), ' ', p4PhoneLink(c.phone), note, tag), canSend || !c.wa ? a : badge('عرض فقط', 'warn'));
  }
  function drawPanel() {
    links = [];
    if (!sel) return clear(panel).append(p4Empty('📣', 'اختر شريحة من الأعلى', 'مثلاً «عيد ميلادهم اليوم» لتهنئتهم، أو «غابوا 30 يوماً» لدعوتهم للعودة.'));
    const ta = h('textarea', {rows: 4, value: text, dir: 'auto'}), sk = h('input', {type: 'checkbox', checked: skip, style: 'width:22px;min-height:22px'});
    ta.addEventListener('input', () => { text = ta.value; refreshLinks(); });
    sk.addEventListener('change', async () => { skip = sk.checked; await loadSeg(); });
    const tsel = p4Sel(P4_TPL, tplKey);
    tsel.addEventListener('change', () => { tplKey = tsel.value; text = data.templates[tplKey] || ''; ta.value = text; refreshLinks(); });
    clear(panel).append(h('div', {class: 'card'}, h('h3', {}, `${sel[1]} ${sel[2]} (${data.customers.length})`),
      p4Field('نص الرسالة', h('div', {}, tsel, ta), 'اكتب {name} ليُستبدل باسم الزبون، و{lounge} باسم الصالة. تستطيع تعديل النص قبل الإرسال.'),
      h('div', {class: 'row sb'}, h('label', {class: 'row small', style: 'gap:8px;margin:0'}, sk, 'إخفاء من تم التواصل معهم خلال 7 أيام'),
        canTpl ? p4Btn('حفظ كقالب', async () => { await PUT('/api/settings', {['wa_tpl_' + tplKey]: text}); data.templates[tplKey] = text; toast('تم حفظ القالب', 'ok'); }, 'sm') : null)),
      data.customers.length ? h('div', {class: 'card'}, data.customers.map(row)) : p4Empty('🙌', 'لا يوجد عملاء في هذه الشريحة حالياً', skip ? 'أوقف خيار إخفاء من تم التواصل معهم لعرض الجميع.' : null));
    refreshLinks();
  }
  clear(root).append(h('div', {class: 'p4'}, h('h1', {}, 'التسويق والعملاء'),
    h('div', {class: 'note'}, 'تُرسل الرسائل عبر واتساب على هاتف الموظف بضغطة واحدة لكل زبون. النظام لا يرسل رسائل تلقائياً، ولا يرسل لمن اختار عدم استلام الرسائل التسويقية.'),
    segBox, panel));
  drawSegs(); drawPanel();
}});

/* ---------------- cash boxes ---------------- */
const P4_BOXKIND = {cash: 'نقدي', bank: 'بنك', wallet: 'محفظة'};
const P4_MOVE = {deposit: ['إيداع', 'ok'], withdraw: ['سحب', 'bad'], transfer_in: ['تحويل وارد', 'acc'], transfer_out: ['تحويل صادر', 'warn']};

page('cashboxes', {title: 'الخزائن', icon: '🏦', perm: ['cashboxes', 'view'], async render(root) {
  const canCreate = can('cashboxes', 'create'), box = h('div', {class: 'p4'});
  clear(root).append(box);
  let boxes = [];
  async function load() { const r = await GET('/api/cashboxes'); boxes = r.cashboxes; if (root.isConnected) draw(r); }
  const moveForm = (b, kind) => openForm(`${kind === 'deposit' ? 'إيداع في' : 'سحب من'} ${b.name}`, [{name: 'amount', label: 'المبلغ (د.ع)', type: 'number', required: true},
    {name: 'note', label: 'السبب (مطلوب)', required: true, hint: kind === 'deposit' ? 'مثال: إيداع من المالك' : 'مثال: شراء مستلزمات'}],
  async v => { await POST(`/api/cashboxes/${b.id}/move`, {kind, ...v}); toast(kind === 'deposit' ? 'تم الإيداع' : 'تم السحب', 'ok'); await load(); });
  const transferForm = () => {
    if (boxes.length < 2) return toast('تحتاج خزنتين على الأقل للتحويل', 'err');
    const opts = boxes.map(b => [b.id, `${b.name} (${money(b.balance)})`]);
    openForm('تحويل بين خزنتين', [{name: 'from_id', label: 'من', type: 'select', options: opts, value: boxes[0].id}, {name: 'to_id', label: 'إلى', type: 'select', options: opts, value: boxes[1].id},
      {name: 'amount', label: 'المبلغ (د.ع)', type: 'number', required: true}, {name: 'note', label: 'ملاحظة'}],
    async v => { await POST('/api/cashboxes/transfer', {...v, from_id: Number(v.from_id), to_id: Number(v.to_id)}); toast('تم التحويل', 'ok'); await load(); });
  };
  function statement(b) {
    let from = p4AddDays(today(), -30), to = today();
    const out = h('div'), body = h('div', {}, rangePicker(from, to, (a, c) => { from = a; to = c; go(); }), out);
    async function go() {
      try {
        const r = await GET(`/api/cashboxes/${b.id}/statement?from=${from}&to=${to}`);
        clear(out).append(h('div', {class: 'small muted'}, 'الرصيد في بداية المدة: ' + money(r.opening_for_range)),
          table([{t: 'التاريخ', f: m => fdt(m.created_at)}, {t: 'النوع', f: m => badge(...(P4_MOVE[m.kind] || [m.kind, ''] ))}, {t: 'البيان', k: 'note'},
            {t: 'المبلغ', f: m => h('span', {class: 'num ' + (['deposit', 'transfer_in'].includes(m.kind) ? 'pos' : 'neg')}, (['deposit', 'transfer_in'].includes(m.kind) ? '+' : '−') + num(m.amount, 0))},
            {t: 'الرصيد', f: m => h('b', {class: 'num'}, num(m.balance, 0))}], r.moves, 'لا توجد حركات في هذه المدة'));
      } catch (e) { fail(e); }
    }
    modal('كشف حساب: ' + b.name, body); go();
  }
  function draw(r) {
    clear(box).append(h('div', {class: 'row sb'}, h('h1', {}, 'الخزائن'), h('div', {class: 'row'}, canCreate && boxes.length > 1 ? btn('تحويل', transferForm, 'sm') : null,
      canCreate ? btn('+ خزنة', () => openForm('خزنة جديدة', [{name: 'name', label: 'الاسم', required: true}, {name: 'kind', label: 'النوع', type: 'select', options: Object.entries(P4_BOXKIND)},
        {name: 'opening', label: 'الرصيد الافتتاحي (د.ع)', type: 'number', value: 0}], async v => { await POST('/api/cashboxes', v); toast('تمت الإضافة', 'ok'); await load(); }), 'pri sm') : null)),
    h('div', {class: 'card total-card'}, h('small', {}, 'إجمالي الأموال في كل الخزائن'), h('b', {class: 'num grad-text'}, money(r.total))),
    boxes.length ? h('div', {class: 'p4-grid'}, boxes.map(b => h('div', {class: 'card'}, h('div', {class: 'row sb'}, h('b', {}, b.name), badge(P4_BOXKIND[b.kind] || b.kind, 'acc')),
      h('div', {class: 'big num', style: 'margin:8px 0'}, money(b.balance)),
      h('div', {class: 'row'}, canCreate ? [btn('+ إيداع', () => moveForm(b, 'deposit'), 'ok sm'), btn('− سحب', () => moveForm(b, 'withdraw'), 'bad sm')] : null, btn('كشف حساب', () => statement(b), 'sm'))))) : p4Empty('🏦', 'لا توجد خزائن بعد', canCreate ? 'أضف خزنة للنقد وأخرى للمحفظة أو البنك لتتبع أموال الصالة.' : null),
    h('div', {class: 'note'}, 'الحركات هنا يسجلها الموظف يدوياً (إيداع، سحب، تحويل) وتظهر في سجل التدقيق. مبيعات الكاشير وإغلاق الصندوق يبقيان في صفحة الكاشير.'));
  }
  await load();
}});

/* ---------------- CSV import ---------------- */
const P4_IMPORTS = {
  customers: {label: 'العملاء', module: 'customers', head: 'الاسم,رقم الهاتف,تاريخ الميلاد,ملاحظات', rows: ['أحمد علي,07701234567,1998-05-21,', 'سارة حسين,07811234567,03-14,عميلة VIP'],
    cols: 'الاسم (مطلوب)، رقم الهاتف، تاريخ الميلاد (مثل 1998-05-21 أو 05-21)، ملاحظات'},
  products: {label: 'المنتجات', module: 'products', head: 'الاسم,السعر,التكلفة,التصنيف,قسم الطباعة', rows: ['موهيتو فراولة,4000,1200,مشروبات,المشروبات والحلويات', 'أركيلة تفاحتين,6000,1500,أركيلة,الأركيلة'],
    cols: 'الاسم (مطلوب)، السعر، التكلفة، التصنيف، قسم الطباعة (الألعاب / المشروبات والحلويات / الأركيلة / الكاشير)'},
  items: {label: 'المواد الأولية', module: 'inventory', head: 'الاسم,الوحدة,الحد الأدنى', rows: ['حليب,مل,2000', 'فحم,قطعة,50'], cols: 'الاسم (مطلوب)، الوحدة، الحد الأدنى للمخزون'}};

page('imports', {title: 'استيراد البيانات', icon: '📥', perm: ['imports', 'view'], async render(root) {
  const kinds = Object.entries(P4_IMPORTS).filter(([, d]) => can(d.module, 'create') && can('imports', 'create'));
  let kind = (kinds[0] || [])[0], previewOk = false;
  const box = h('div', {class: 'p4'}), body = h('div');
  clear(root).append(box);
  if (!kinds.length) return box.append(h('h1', {}, 'استيراد البيانات'), h('div', {class: 'note'}, 'لا تملك صلاحية الاستيراد. اطلبها من المالك.'));

  function download(d) {
    const blob = new Blob(['﻿' + [d.head, ...d.rows].join('\r\n') + '\r\n'], {type: 'text/csv;charset=utf-8'});
    const a = h('a', {href: URL.createObjectURL(blob), download: `ivar-${kind}-template.csv`});
    document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  }
  function draw() {
    const d = P4_IMPORTS[kind], ta = h('textarea', {rows: 8, dir: 'auto', placeholder: d.head + '\n' + d.rows[0], style: 'font-family:monospace;font-size:13px'}), out = h('div'), go = [];
    const file = h('input', {type: 'file', accept: '.csv,.txt,text/csv'});
    file.addEventListener('change', () => {
      const f = file.files[0]; if (!f) return;
      if (f.size > 400000) return toast('الملف كبير. قسّمه إلى ملفات أصغر (حتى 1000 سطر).', 'err');
      const fr = new FileReader();
      fr.onload = () => { ta.value = String(fr.result); previewOk = false; clear(out); if (ta.value.includes('�')) toast('يبدو أن الملف ليس بترميز UTF-8. من إكسل احفظه بصيغة CSV UTF-8 وإلا ستظهر الحروف العربية مشوّهة.', 'err'); };
      fr.onerror = () => toast('تعذر قراءة الملف', 'err'); fr.readAsText(f, 'utf-8');
    });
    ta.addEventListener('input', () => { previewOk = false; importBtn.disabled = true; });
    const send = dry => POST('/api/import/' + kind, {csv: ta.value, dry_run: dry});
    const result = (r, dry) => clear(out).append(h('div', {class: 'card'}, h('h3', {}, dry ? 'نتيجة المعاينة (لم يُحفظ شيء)' : 'تم الاستيراد'),
      h('div', {class: 'kpis'}, stat(dry ? 'سيُضاف' : 'أُضيف', r.created), stat('مكرر (تم تخطيه)', r.skipped), stat('أسطر فيها خطأ', r.errors.length)),
      r.sample.length ? h('div', {class: 'small muted'}, 'عينة: ' + r.sample.map(x => x.filter(v => v !== '' && v != null).join(' | ')).join('  ←  ')) : null,
      r.errors.length ? table([{t: 'السطر', k: 'line'}, {t: 'المشكلة', k: 'error'}], r.errors) : null));
    const previewBtn = p4Btn('معاينة قبل الحفظ', async () => { const r = await send(true); result(r, true); previewOk = r.created > 0; importBtn.disabled = !previewOk; }, 'sp');
    const importBtn = p4Btn('استيراد', async () => { if (!previewOk) return; const r = await send(false); previewOk = false; importBtn.disabled = true; result(r, false); toast(`تمت إضافة ${r.created}`, 'ok'); }, 'pri sp');
    importBtn.disabled = true;
    clear(body).append(h('div', {class: 'card'}, h('h3', {}, 'استيراد ' + d.label), h('div', {class: 'small muted'}, 'الأعمدة: ' + d.cols),
      h('div', {class: 'small muted'}, 'من إكسل: احفظ الملف بصيغة CSV UTF-8. أقصى حد 1000 سطر في المرة. الأسماء المكررة تُتخطى ولا تُكرَّر.'),
      h('div', {class: 'row', style: 'margin:10px 0'}, btn('تنزيل قالب CSV', () => download(d), 'sm')), p4Field('اختر ملف CSV', file), p4Field('أو الصق المحتوى هنا', ta),
      h('div', {class: 'row'}, previewBtn, importBtn)), out);
    go.length = 0;
  }
  clear(box).append(h('h1', {}, 'استيراد البيانات'), h('div', {class: 'note'}, 'انقل بياناتك من نظامك القديم أو من إكسل. جرّب المعاينة أولاً، ولا يُحفظ شيء حتى تضغط «استيراد».'),
    tabs(kinds.map(([k, d]) => [k, d.label]), kind, k => { kind = k; previewOk = false; box.querySelectorAll('.tabs button').forEach((b, i) => b.classList.toggle('on', kinds[i][0] === k)); draw(); }), body);
  draw();
}});

/* ---------------- public pages (no login) ---------------- */
function p4PubShell(...body) {
  return h('div', {class: 'pub'}, h('div', {class: 'pub-top'}, brandEl()), h('div', {class: 'pub-card'}, body), h('div', {class: 'pub-foot small muted'}, 'مدعوم بنظام ' + state.brand));
}
function p4PubError(root, e) {
  clear(root).append(p4PubShell(h('h1', {}, 'هذه الصفحة غير متاحة'), h('p', {class: 'muted'}, (e && e.message) || 'تحقق من الرابط أو اطلب رابطاً جديداً من الصالة.')));
}
const p4Slots = () => Array.from({length: 48}, (_, i) => { const hm = p4Pad(Math.floor(i / 2)) + ':' + (i % 2 ? '30' : '00'); return [hm, p4HmLabel(hm)]; });

async function screenBook(root, slug) {
  slug = slug || 'main';
  document.title = 'حجز جهاز';
  clear(root).append(p4PubShell(h('p', {class: 'muted'}, 'جارٍ التحميل...')));
  let info;
  try { info = await GET('/api/public/booking-info?lounge=' + encodeURIComponent(slug)); } catch (e) { return p4PubError(root, e); }
  document.title = 'حجز في ' + info.lounge;
  let dev = null, day = today();
  const devBox = h('div', {class: 'pick-grid'}), stripBox = h('div');
  const time = p4Sel(p4Slots(), p4NextSlot()), mins = p4Sel(P4_MINUTES, 60);
  const name = h('input', {autocomplete: 'name', placeholder: 'اسمك', maxlength: 60}), phone = h('input', {type: 'tel', inputmode: 'tel', dir: 'ltr', autocomplete: 'tel', placeholder: '07xx xxx xxxx', maxlength: 30});
  function drawDevs() {
    clear(devBox).append(info.devices.map(d => h('button', {type: 'button', class: 'pick' + (dev === d.id ? ' on' : ''), 'aria-pressed': String(dev === d.id), onclick: () => { dev = d.id; drawDevs(); }},
      h('span', {class: 'pi'}, kindIcon(d.kind)), h('b', {}, d.name), h('small', {}, kindLabel(d.kind) + (d.hourly_rate ? ' • ' + money(d.hourly_rate) + ' / ساعة' : '')))));
  }
  function drawStrip() { clear(stripBox).append(p4DateStrip(day, 14, d => { day = d; if (d !== today() && time.value === p4NextSlot()) time.value = '18:00'; drawStrip(); })); }
  const send = p4Btn('إرسال طلب الحجز', async () => {
    if (!dev) throw new Error('اختر الجهاز أولاً');
    if (name.value.trim().length < 2) throw new Error('اكتب اسمك');
    if (!p4WaNumber(p4Phone(phone.value))) throw new Error('اكتب رقم هاتف صحيح مثل 07701234567');
    if (day === today() && time.value <= p4Hm(new Date())) throw new Error('اختر وقتاً قادماً');
    const r = await POST('/api/public/booking', {lounge: slug, device_id: dev, date: day, time: time.value, minutes: Number(mins.value), name: name.value.trim(), phone: p4Phone(phone.value)});
    const d = info.devices.find(x => x.id === dev);
    clear(root).append(p4PubShell(h('div', {class: 'done'}, h('div', {class: 'trophy'}, '✅'), h('h1', {}, 'وصل طلب حجزك'),
      h('div', {class: 'note'}, `${d.name} • ${p4DateLong(day)} • ${p4HmLabel(time.value)} • ${p4MinLabel(Number(mins.value))}`), h('p', {}, r.message), h('p', {class: 'small muted'}, 'الحجز لا يُعتبر نهائياً حتى يؤكده الموظف. سيتواصل معك على رقمك.'),
      h('a', {class: 'btn block', href: '#/book/' + slug, onclick: () => setTimeout(() => screenBook(root, slug), 0)}, 'حجز آخر'))));
  }, 'pri block big');
  if (!info.devices.length) return clear(root).append(p4PubShell(h('h1', {}, info.lounge), h('p', {class: 'muted'}, 'لا توجد أجهزة متاحة للحجز حالياً.')));
  drawDevs(); drawStrip();
  clear(root).append(p4PubShell(h('h1', {}, 'احجز جهازك في ' + info.lounge), info.hours ? h('div', {class: 'small muted'}, 'ساعات العمل: ' + info.hours) : null,
    h('h3', {}, '1. اختر الجهاز'), devBox, h('h3', {}, '2. اختر اليوم'), stripBox,
    h('div', {class: 'row'}, h('div', {class: 'sp'}, h('label', {}, 'الوقت'), time), h('div', {class: 'sp'}, h('label', {}, 'المدة'), mins)),
    h('h3', {}, '3. بياناتك'), h('label', {}, 'الاسم'), name, h('label', {}, 'رقم الهاتف'), phone,
    h('div', {class: 'small muted', style: 'margin:8px 0 14px'}, 'سنتواصل معك على هذا الرقم لتأكيد الحجز. لا يتم أي دفع عبر هذه الصفحة.'), send));
}

async function screenTournaments(root, slug, tid) {
  slug = slug || 'main';
  const q = '?lounge=' + encodeURIComponent(slug);
  clear(root).append(p4PubShell(h('p', {class: 'muted'}, 'جارٍ التحميل...')));
  try {
    if (!tid) {
      const r = await GET('/api/public/tournaments' + q);
      document.title = 'بطولات ' + r.lounge;
      return clear(root).append(p4PubShell(h('h1', {}, 'بطولات ' + r.lounge), r.tournaments.length ? r.tournaments.map(t => {
        const [lab, k] = P4_TSTATUS[t.status] || [t.status, ''];
        return h('a', {class: 'card t-card', href: `#/t/${slug}/${t.id}`}, h('div', {class: 'row sb'}, h('b', {}, '🏆 ' + t.name), badge(lab, k)),
          h('div', {class: 'small muted'}, [t.game, t.starts_at ? fdt(t.starts_at) : null].filter(Boolean).join(' • ')),
          h('div', {class: 'row sb small'}, h('span', {}, `اللاعبون ${t.players_count}/${t.max_players}`), h('span', {}, t.entry_fee ? 'الاشتراك ' + money(t.entry_fee) : 'اشتراك مجاني')),
          t.champion_name ? h('div', {class: 'small'}, '🥇 ' + t.champion_name) : t.prize ? h('div', {class: 'small'}, '🎁 ' + t.prize) : null);
      }) : p4Empty('🏆', 'لا توجد بطولات حالياً', 'تابعنا لمعرفة موعد البطولة القادمة.')));
    }
    const v = await GET(`/api/public/tournaments/${Number(tid)}${q}`), t = v.tournament, [lab, k] = P4_TSTATUS[t.status] || [t.status, ''];
    document.title = t.name;
    const name = h('input', {autocomplete: 'name', placeholder: 'اسمك', maxlength: 60}), phone = h('input', {type: 'tel', inputmode: 'tel', dir: 'ltr', autocomplete: 'tel', placeholder: '07xx xxx xxxx', maxlength: 30});
    const reg = p4Btn('سجّلني في البطولة', async () => {
      if (name.value.trim().length < 2) throw new Error('اكتب اسمك');
      if (!p4WaNumber(p4Phone(phone.value))) throw new Error('اكتب رقم هاتف صحيح مثل 07701234567');
      const r = await POST(`/api/public/tournaments/${t.id}/register`, {lounge: slug, name: name.value.trim(), phone: p4Phone(phone.value)});
      toast(r.message, 'ok'); await screenTournaments(root, slug, tid);
    }, 'pri block big');
    clear(root).append(p4PubShell(h('a', {href: '#/t/' + slug, class: 'btn sm'}, '→ كل البطولات'), h('div', {class: 'row sb', style: 'margin-top:12px'}, h('h1', {}, t.name), badge(lab, k)),
      h('div', {class: 'chips'}, [t.game, t.starts_at ? fdt(t.starts_at) : null, t.entry_fee ? 'الاشتراك ' + money(t.entry_fee) : 'اشتراك مجاني', t.prize ? '🎁 ' + t.prize : null, `اللاعبون ${t.players_count}/${t.max_players}`].filter(Boolean).map(p4Chip)),
      t.rules ? h('div', {class: 'note'}, t.rules) : null, p4Champion(v),
      t.status === 'open' ? h('div', {class: 'card'}, h('h3', {}, 'سجّل اسمك'), h('label', {}, 'الاسم'), name, h('label', {}, 'رقم الهاتف'), phone,
        h('div', {class: 'small muted', style: 'margin:8px 0 12px'}, t.entry_fee ? 'يبقى تسجيلك بانتظار الدفع. ادفع رسم الاشتراك في الصالة لتأكيد مشاركتك.' : 'سيؤكد الموظف مشاركتك.'),
        t.players_count >= t.max_players ? h('div', {class: 'note'}, 'اكتمل عدد اللاعبين.') : reg) : null,
      v.rounds.length ? [h('h2', {}, 'جدول المباريات'), p4Bracket(v)] : null,
      h('h2', {}, `اللاعبون (${v.players.length})`), v.players.length ? h('div', {class: 'chips'}, v.players.map(p => p4Chip(p.name))) : h('div', {class: 'muted small'}, 'لا يوجد لاعبون بعد. كن الأول!')));
  } catch (e) { p4PubError(root, e); }
}
