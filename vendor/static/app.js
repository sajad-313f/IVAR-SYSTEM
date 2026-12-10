'use strict';
const app = document.getElementById('app'), outBtn = document.getElementById('out'), toastEl = document.getElementById('toast');
let tab = 'issue', toastT, st0 = {};
const h = (tag, attrs, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) { if (k === 'class') e.className = v; else if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else if (v !== false && v != null) e.setAttribute(k, v === true ? '' : v); }
  kids.flat().forEach(c => { if (c != null && c !== false) e.append(c.nodeType ? c : document.createTextNode(c)); });
  return e;
};
const clear = e => { while (e.firstChild) e.firstChild.remove(); return e; };
function toast(msg, err) { toastEl.textContent = msg; toastEl.className = 'on' + (err ? ' err' : ''); clearTimeout(toastT); toastT = setTimeout(() => { toastEl.className = ''; }, 4500); }
async function api(method, url, data) {
  const r = await fetch(url, { method, headers: { 'Content-Type': 'application/json', 'X-Vendor': '1' }, body: method === 'GET' ? undefined : JSON.stringify(data || {}), credentials: 'same-origin' });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(j.error || 'خطأ'); e.status = r.status; throw e; }
  return j;
}
const act = async (fn, okMsg) => { try { const r = await fn(); if (okMsg) toast(okMsg); return r; } catch (e) { toast(e.message, true); if (e.status === 401) start(); return null; } };
const field = (label, input) => h('div', {}, h('label', {}, label), input);
const copy = async (txt, btn) => { try { await navigator.clipboard.writeText(txt); toast('تم النسخ'); } catch (e) { const t = h('textarea', {}); t.value = txt; document.body.append(t); t.select(); document.execCommand('copy'); t.remove(); toast('تم النسخ'); } };
const dt = s => (s || '').replace('T', ' ').replace('Z', '');

async function start() {
  const st = await api('GET', '/api/state');
  st0 = st;
  outBtn.hidden = !st.unlocked;
  if (!st.initialized) return setupView();
  if (!st.unlocked) return loginView();
  return mainView(st);
}

function setupView() {
  const p1 = h('input', { type: 'password', autocomplete: 'new-password', minlength: 10 }), p2 = h('input', { type: 'password', autocomplete: 'new-password' });
  clear(app).append(h('div', { class: 'card' }, h('h2', {}, 'إنشاء مفتاح التوقيع'),
    h('p', { class: 'muted' }, 'هذا المفتاح هو اللي يختم أكواد التفعيل. ينحفظ مشفّر بعبارة مرور تختارها أنت، ولا يطلع من جهازك ولا يدخل Git.'),
    h('div', { class: 'note' }, 'اكتب عبارة المرور بنفسك هنا. لا ترسلها بأي محادثة. إذا ضاعت العبارة أو انحذف المجلد vendor_data ما تكدر تصدر أكواد جديدة، فحمّل نسخة احتياطية بعد الإنشاء.'),
    field('عبارة المرور (10 أحرف أو أكثر)', p1), field('أعد كتابتها', p2),
    h('button', { class: 'block', onclick: () => { if (p1.value !== p2.value) return toast('العبارتان غير متطابقتين', true); act(async () => { await api('POST', '/api/setup', { passphrase: p1.value }); start(); }, 'تم إنشاء المفتاح'); } }, 'إنشاء المفتاح')));
}

function loginView() {
  const p = h('input', { type: 'password', autocomplete: 'current-password' });
  const go = () => act(async () => { await api('POST', '/api/login', { passphrase: p.value }); start(); });
  p.addEventListener('keydown', e => { if (e.key === 'Enter') go(); });
  clear(app).append(h('div', { class: 'card' }, h('h2', {}, 'الدخول'), field('عبارة المرور', p), h('button', { class: 'block', onclick: go }, 'دخول')));
  p.focus();
}

function mainView(st) {
  const body = h('div', {});
  const tabs = h('div', { class: 'tabs' }, [['issue', 'كود جديد'], ['list', 'الزبائن'], ['set', 'الإعدادات']].map(([k, t]) => h('button', { class: tab === k ? 'on' : '', onclick: () => { tab = k; mainView(st); } }, t)));
  clear(app).append(h('div', { class: 'card muted small' }, 'نسختك أنت تشتغل بدون كود. النسخة اللي تسلّمها للزبون تُشغَّل بـ IVAR_LICENSE=on فتطلب الكود، والكود هو اللي يحمل اسم النظام والمميزات.'), tabs, body);
  if (tab === 'issue') issueView(body, st);
  else if (tab === 'list') listView(body, st);
  else settingsView(body, st);
}

function featureBox(st, selected) {            // selected: null = every module, or the list of keys the customer has
  const all = h('input', { type: 'checkbox', checked: selected == null });
  const rows = Object.entries(st.catalog || {}).map(([k, label]) => {
    const locked = (st.always_on || []).includes(k);
    const cb = h('input', { type: 'checkbox', checked: locked || selected == null || selected.includes(k), disabled: locked });
    return [k, cb, h('label', { class: 'chk' }, cb, ' ' + label + (locked ? ' (دائماً)' : ''))];
  });
  const grid = h('div', { class: 'feat-grid' }, rows.map(r => r[2]));
  const sync = () => { grid.hidden = all.checked; };
  all.addEventListener('change', sync); sync();
  return { el: h('div', {}, h('label', { class: 'chk' }, all, ' كل المميزات (وأي ميزة تنضاف مستقبلاً)'), grid),
           value: () => all.checked ? null : rows.filter(r => r[1].checked).map(r => r[0]) };
}

function codeBox(res, venue) {
  const ta = h('textarea', { readonly: true, rows: 5 }); ta.value = res.code;
  const sys = res.brand || st0.default_brand || 'IVAR GAMING';
  const msg = res.update ? `كود تحديث نظام ${sys}${venue ? ' لصالة ' + venue : ''}:\n${res.code}\n\nالصقه بالنظام: الترخيص ← تحديث الميزات بكود ← تطبيق.`
    : `كود تفعيل نظام ${sys}${venue ? ' لصالة ' + venue : ''}:\n${res.code}`;
  return h('div', { class: 'card code' }, h('h2', {}, 'الكود جاهز'),
    h('p', { class: 'muted small' }, `رقم الترخيص ${res.lid} — الإصدار ${res.gen}${res.rev ? ' — التحديث ' + res.rev : ''}. ` + (res.update ? 'أرسل الكود للزبون: يلصقه بصفحة «الترخيص» عنده، وبياناته وجهازه ما يتغيرون.' : 'أرسل الكود للزبون كاملاً. يُدخل مرة وحدة ولا ينطلب بعدها.')), ta,
    h('div', { class: 'row' }, h('button', { onclick: () => copy(res.code) }, 'نسخ الكود'),
      h('a', { href: 'https://wa.me/?text=' + encodeURIComponent(msg), target: '_blank', rel: 'noopener' }, h('button', { class: 'sec' }, 'إرسال واتساب'))));
}

function issueView(box, st) {
  const fb = featureBox(st, null);
  const f = { venue: h('input', { maxlength: 80 }), owner: h('input', { maxlength: 80 }), device: h('input', { class: 'ltr', placeholder: 'ABCD-1234-EF56-7890', autocapitalize: 'characters' }), phone: h('input', { type: 'tel' }), note: h('input', {}), brand: h('input', { maxlength: 40, placeholder: 'اتركه فارغ ليبقى ' + (st.default_brand || 'IVAR GAMING') }) };
  const out = h('div', {});
  clear(box).append(h('div', { class: 'card' }, h('h2', {}, 'إصدار كود لزبون جديد'),
    h('p', { class: 'muted small' }, 'الزبون يفتح النظام عنده، تطلع له شاشة التفعيل بـ«رمز الجهاز». ينسخه ويرسله لك. اكتب هنا الاسم الحقيقي للقاعة والمالك: الكود يتسجّل بهالأسماء فقط.'),
    field('اسم القاعة', f.venue), field('اسم المالك (كما يكتبه بالنظام)', f.owner), field('رمز الجهاز (من شاشة التفعيل عند الزبون)', f.device),
    field('اسم النظام عند هذا الزبون (اختياري، يطلع بدل IVAR GAMING)', f.brand), field('المميزات اللي يستلمها', fb.el),
    field('هاتف الزبون (للسجل، اختياري)', f.phone), field('ملاحظة (اختياري)', f.note),
    h('button', { class: 'block', onclick: () => act(async () => {
      const v = Object.fromEntries(Object.entries(f).map(([k, el]) => [k, el.value]));
      v.features = fb.value();
      const r = await api('POST', '/api/issue', v); clear(out).append(codeBox(r, v.venue)); Object.values(f).forEach(el => { el.value = ''; });
    }, 'تم إصدار الكود') }, 'إصدار الكود')), out);
}

function listView(box, st) {
  clear(box).append(h('p', { class: 'muted' }, 'جاري التحميل…'));
  act(() => api('GET', '/api/licenses')).then(r => {
    if (!r) return;
    clear(box);
    if (!r.licenses.length) return box.append(h('div', { class: 'card muted' }, 'ما أصدرت أي كود بعد. من «كود جديد» تبدأ.'));
    r.licenses.forEach(l => {
      const ok = l.status === 'active', detail = h('div', {});
      box.append(h('div', { class: 'card' },
        h('div', { class: 'row' }, h('b', {}, l.venue), h('span', { class: 'badge ' + (ok ? 'ok' : 'bad') }, ok ? 'فعّال' : 'ملغي'), h('span', { class: 'badge' }, 'إصدار ' + l.gen)),
        h('dl', { class: 'kv' }, h('dt', {}, 'المالك'), h('dd', {}, l.owner), h('dt', {}, 'رقم الترخيص'), h('dd', { class: 'ltr' }, l.lid), h('dt', {}, 'الجهاز الحالي'), h('dd', { class: 'ltr' }, l.device),
          h('dt', {}, 'اسم النظام'), h('dd', {}, l.brand || st.default_brand), h('dt', {}, 'المميزات'), h('dd', {}, l.features ? l.features.length + ' ميزة' : 'كلها'),
          h('dt', {}, 'آخر إصدار'), h('dd', {}, dt(l.issued_at)), l.phone ? [h('dt', {}, 'الهاتف'), h('dd', {}, l.phone)] : null, !ok ? [h('dt', {}, 'سبب الإلغاء'), h('dd', {}, l.revoked_reason || '')] : null),
        h('div', { class: 'row' }, h('button', { class: 'sec', onclick: () => showDetail(l, detail) }, 'الكود والسجل'),
          ok ? h('button', { onclick: () => updateForm(l, detail, st) }, 'تعديل الاسم والمميزات') : null,
          ok ? h('button', { class: 'sec', onclick: () => moveForm(l, detail) }, 'نقل لجهاز جديد') : null,
          ok ? h('button', { class: 'bad', onclick: () => revokeForm(l, detail) }, 'إلغاء الترخيص') : null), detail));
    });
  });
}

async function showDetail(l, box) {
  const r = await act(() => api('GET', '/api/licenses/' + encodeURIComponent(l.lid)));
  if (!r) return;
  const ta = h('textarea', { readonly: true, rows: 4 }); ta.value = r.current_code;
  clear(box).append(h('div', { class: 'code' }, h('p', { class: 'muted small' }, 'الكود الحالي:'), ta, h('div', { class: 'row' }, h('button', { onclick: () => copy(r.current_code) }, 'نسخ')),
    r.updates.length ? h('p', { class: 'muted small' }, 'تحديثات الميزات: ' + r.updates.map(u => `رقم ${u.rev} (${dt(u.issued_at)})`).join('، ')) : null,
    h('p', { class: 'muted small' }, 'الإصدارات السابقة (كلها ملغاة ما عدا الأحدث):'),
    r.issues.map(i => h('div', { class: 'small' }, `إصدار ${i.gen} — ${i.device} — ${dt(i.issued_at)}`)),
    h('p', { class: 'muted small' }, 'السجل:'), r.events.map(e => h('div', { class: 'small muted' }, `${dt(e.at)} — ${e.action}${e.detail ? ' — ' + e.detail : ''}`))));
}

function updateForm(l, box, st) {
  const brand = h('input', { maxlength: 40, value: l.brand || '', placeholder: 'اتركه فارغ ليبقى ' + (st.default_brand || 'IVAR GAMING') }), fb = featureBox(st, l.features), out = h('div', {});
  clear(box).append(h('div', { class: 'code' },
    h('div', { class: 'note' }, 'تصدر كود تحديث لنفس جهاز الزبون: يلصقه بصفحة «الترخيص» عنده فتتغير الميزات والاسم، وبياناته ما تتأثر. الكود القديم يبطل مفعوله (الأحدث يغلب).'),
    field('اسم النظام عند الزبون', brand), field('المميزات', fb.el),
    h('button', { class: 'block', onclick: () => act(async () => { const r = await api('POST', '/api/update', { lid: l.lid, brand: brand.value, features: fb.value() }); clear(out).append(codeBox(r, l.venue)); }, 'تم إصدار كود التحديث') }, 'إصدار كود تحديث'), out));
}

function moveForm(l, box) {
  const dev = h('input', { class: 'ltr', placeholder: 'ABCD-1234-EF56-7890', autocapitalize: 'characters' }), rel = h('input', { class: 'ltr', placeholder: 'REL-… (اختياري)' }), out = h('div', {});
  clear(box).append(h('div', { class: 'code' },
    h('div', { class: 'note' }, 'النقل يلغي كود الجهاز القديم نهائياً. الجهاز القديم يتقفل بزر «نقل» من عنده، أو يتقفل لحاله لما يتصل بسيرفر الإصدار (إذا نشرته على رابط عام).'),
    field('رمز الجهاز الجديد', dev), field('رمز النقل من الجهاز القديم (اختياري)', rel),
    h('button', { class: 'block', onclick: () => act(async () => { const r = await api('POST', '/api/reissue', { lid: l.lid, device: dev.value, release_code: rel.value }); clear(out).append(codeBox(r, l.venue)); }, 'تم إصدار كود جديد') }, 'إصدار كود للجهاز الجديد'), out));
}

function revokeForm(l, box) {
  const why = h('input', {});
  clear(box).append(h('div', { class: 'code' }, h('div', { class: 'note' }, 'الإلغاء نهائي: ما يصدر لهذا الترخيص كود جديد. الجهاز يتقفل فقط إذا اتصل بسيرفر الإصدار.'), field('سبب الإلغاء', why),
    h('button', { class: 'bad block', onclick: () => act(async () => { await api('POST', '/api/revoke', { lid: l.lid, reason: why.value }); start(); }, 'أُلغي الترخيص') }, 'تأكيد الإلغاء')));
}

function settingsView(box, st) {
  const srv = h('input', { class: 'ltr', placeholder: 'https://…  (اختياري)', value: st.srv || '' });
  clear(box).append(
    h('div', { class: 'card' }, h('h2', {}, 'المفتاح العام'),
      h('p', { class: 'muted small' }, 'هذا المفتاح يوضع داخل النظام الذي تبيعه ليتحقق من الأكواد فقط. آمن للنشر، ما يكدر يصنع أكواد.'),
      h('textarea', { readonly: true, rows: 2 }, st.pub), h('p', {}, st.pub_installed ? h('span', { class: 'badge ok' }, 'مثبّت بالنظام: ' + st.pub_path) : h('span', { class: 'badge warn' }, 'غير مثبّت بعد')),
      h('div', { class: 'note' }, 'تثبيت المفتاح يقفل كل نسخة تشتغل من هذا المجلد (ومنها نسختك التجريبية) إلى أن تتفعّل بكود. بعدها اعمل Commit/Push للملف ' + st.pub_path + ' حتى النسخ اللي تبيعها تتحقق منه.'),
      h('button', { class: 'sec', onclick: () => { if (confirm('تثبيت المفتاح يقفل نسختك التجريبية حتى تفعّلها بكود. تكمل؟')) act(async () => { await api('POST', '/api/publish-key'); start(); }, 'تم تثبيت المفتاح العام'); } }, 'تثبيت المفتاح بالنظام')),
    h('div', { class: 'card' }, h('h2', {}, 'سيرفر الفحص المباشر (اختياري)'),
      h('p', { class: 'muted small' }, 'إذا نشرت هذا البرنامج على رابط عام، اكتبه هنا: الأكواد الجديدة تحمله، والنسخة القديمة (بعد النقل أو الإلغاء) تتقفل لحالها عند أول اتصال. بدون رابط يشتغل النقل بزر «نقل» بس. الأكواد المصدرة قبل ما تكتب الرابط ما تحمله.'),
      field('الرابط العام', srv), h('button', { class: 'block', onclick: () => act(() => api('POST', '/api/settings', { srv: srv.value }), 'انحفظ') }, 'حفظ')),
    h('div', { class: 'card' }, h('h2', {}, 'نسخة احتياطية'),
      h('p', { class: 'muted small' }, 'ملف مضغوط فيه المفتاح (مشفّر) وسجل الزبائن. احفظه بمكان آمن خارج Codespace. بدونه، إذا انمسح المجلد ما تكدر تصدر أكواد.'),
      h('a', { href: '/api/backup' }, h('button', { class: 'sec' }, 'تحميل النسخة الاحتياطية'))));
}

outBtn.addEventListener('click', async () => { await api('POST', '/api/logout'); start(); });
start().catch(e => toast(e.message, true));
