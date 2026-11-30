'use strict';
/* IVAR GAMING UI toolkit. All dynamic text is inserted with textContent (no innerHTML) to avoid XSS. */
const state = {user: null, csrf: null, business: 'IVAR GAMING'};
/* native append() prints "null"/"false"; make it skip empty values and accept nested arrays */
(() => { const orig = Element.prototype.append; Element.prototype.append = function (...a) { return orig.apply(this, a.flat(9).filter(c => c != null && c !== false)); }; })();
const TZ = 'Asia/Baghdad';

function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === 'class') e.className = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'value' || k === 'checked' || k === 'selected' || k === 'disabled') e[k] = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const c of kids.flat(9)) if (c != null && c !== false) e.append(c.nodeType ? c : String(c));
  return e;
}
const $ = (s, r = document) => r.querySelector(s);
const clear = el => { while (el.firstChild) el.removeChild(el.firstChild); return el; };

/* ---------- formatting (Latin digits, Iraqi dinar, Baghdad time) ---------- */
const nf = new Intl.NumberFormat('en-US');
const money = n => nf.format(Math.round(n || 0)) + ' د.ع';
const num = (n, d = 1) => nf.format(Math.round((n || 0) * 10 ** d) / 10 ** d);
const fdate = s => s ? new Intl.DateTimeFormat('ar-IQ-u-nu-latn', {timeZone: TZ, day: '2-digit', month: '2-digit', year: 'numeric'}).format(new Date(s)) : '';
const ftime = s => s ? new Intl.DateTimeFormat('ar-IQ-u-nu-latn', {timeZone: TZ, hour: '2-digit', minute: '2-digit', hour12: true}).format(new Date(s)) : '';
const fdt = s => s ? fdate(s) + ' ' + ftime(s) : '';
const today = () => new Intl.DateTimeFormat('en-CA', {timeZone: TZ}).format(new Date());
const dur = sec => { sec = Math.max(0, Math.floor(sec)); const hh = Math.floor(sec / 3600), mm = Math.floor(sec % 3600 / 60), ss = sec % 60; return [hh, mm, ss].map(x => String(x).padStart(2, '0')).join(':'); };
const T = {gaming: 'الألعاب', mini_bar: 'المشروبات والحلويات', hookah: 'الأركيلة', cashier: 'الكاشير'};
const METHODS = {cash: 'نقداً', card: 'بطاقة', zaincash: 'زين كاش', transfer: 'حوالة', other: 'أخرى'};

/* ---------- api ---------- */
async function api(method, url, data) {
  const o = {method, headers: {}, credentials: 'same-origin'};
  if (state.csrf) o.headers['X-CSRF-Token'] = state.csrf;
  if (data instanceof FormData) o.body = data;
  else if (data !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(data); }
  let r;
  try { r = await fetch(url, o); } catch (e) { throw new Error('تعذر الاتصال بالخادم. تحقق من الإنترنت.'); }
  let j = null;
  try { j = await r.json(); } catch (e) { /* non-json */ }
  if (!r.ok) {
    if (r.status === 401 && state.user) { state.user = null; state.csrf = null; location.hash = '#/login'; }
    const err = new Error((j && j.error) || 'حدث خطأ'); err.status = r.status; throw err;
  }
  return j;
}
const GET = u => api('GET', u), POST = (u, d) => api('POST', u, d || {}), PATCH = (u, d) => api('PATCH', u, d), PUT = (u, d) => api('PUT', u, d), DEL = u => api('DELETE', u);

function toast(msg, kind) {
  const t = h('div', {class: 'toast ' + (kind || '')}, msg);
  $('#toasts').append(t);
  setTimeout(() => t.remove(), kind === 'err' ? 6000 : 3000);
}
const fail = e => toast(e.message || 'خطأ', 'err');
async function act(fn, okMsg) { try { const r = await fn(); if (okMsg) toast(okMsg, 'ok'); return r; } catch (e) { fail(e); return undefined; } }

function can(mod, action) { const p = state.user && state.user.perms[mod]; return !!(p && p.includes(action || 'view')); }

/* ---------- modal & forms ---------- */
function modal(title, body, opts = {}) {
  const close = () => { ov.remove(); if (opts.onclose) opts.onclose(); };
  const ov = h('div', {class: 'modal', onclick: e => { if (e.target === ov) close(); }},
    h('div', {}, h('div', {class: 'row sb'}, h('h2', {}, title), h('button', {class: 'btn sm', onclick: close}, 'إغلاق')), body));
  document.body.append(ov);
  return {close, el: ov};
}

function field(f) {
  const id = 'f_' + f.name;
  let inp;
  if (f.type === 'select') inp = h('select', {id, name: f.name}, (f.options || []).map(o => { const [v, l] = Array.isArray(o) ? o : [o, o]; return h('option', {value: v, selected: String(v) === String(f.value ?? '')}, l); }));
  else if (f.type === 'textarea') inp = h('textarea', {id, name: f.name, rows: 3, value: f.value ?? ''});
  else if (f.type === 'checkbox') inp = h('input', {id, name: f.name, type: 'checkbox', checked: !!f.value, style: 'width:24px;min-height:24px'});
  else inp = h('input', {id, name: f.name, type: f.type || 'text', value: f.value ?? '', placeholder: f.placeholder || '', autocomplete: f.type === 'password' ? 'new-password' : 'off',
    inputmode: f.type === 'number' ? 'decimal' : null, step: f.type === 'number' ? 'any' : null, dir: ['email', 'password', 'number', 'date', 'month'].includes(f.type) ? 'ltr' : null});
  return h('div', {}, h('label', {for: id}, f.label + (f.required ? ' *' : '')), inp, f.hint ? h('div', {class: 'small muted'}, f.hint) : null);
}
function readForm(form, fields) {
  const o = {};
  for (const f of fields) {
    const el = form.elements[f.name];
    let v = f.type === 'checkbox' ? el.checked : el.value.trim();
    if (f.type === 'number' && v !== '') v = Number(v);
    if (v === '' && !f.required) { if (f.keepEmpty) o[f.name] = ''; continue; }
    if (f.required && (v === '' || v == null)) throw new Error('الحقل مطلوب: ' + f.label);
    o[f.name] = v;
  }
  return o;
}
function openForm(title, fields, submit, submitLabel = 'حفظ') {
  const form = h('form', {});
  fields.forEach(f => form.append(field(f)));
  const m = modal(title, form);
  const btn = h('button', {class: 'btn pri block', type: 'submit', style: 'margin-top:14px'}, submitLabel);
  form.append(btn);
  form.addEventListener('submit', async ev => {
    ev.preventDefault();
    btn.disabled = true;
    try { await submit(readForm(form, fields), m); m.close(); } catch (e) { fail(e); } finally { btn.disabled = false; }
  });
  return m;
}
function confirmBox(msg, onyes, label = 'تأكيد', bad = true) {
  const m = modal('تأكيد', h('div', {}, h('p', {}, msg), h('div', {class: 'row'},
    h('button', {class: 'btn ' + (bad ? 'bad' : 'pri') + ' sp', onclick: async () => { m.close(); await onyes(); }}, label),
    h('button', {class: 'btn sp', onclick: () => m.close()}, 'تراجع'))));
}

/* ---------- table / cards ---------- */
function table(cols, rows, empty = 'لا توجد بيانات') {
  if (!rows.length) return h('div', {class: 'muted', style: 'padding:12px'}, empty);
  return h('div', {class: 'scroll'}, h('table', {class: 'tbl'},
    h('thead', {}, h('tr', {}, cols.map(c => h('th', {}, c.t)))),
    h('tbody', {}, rows.map(r => h('tr', {}, cols.map(c => h('td', {}, c.f ? c.f(r) : r[c.k] ?? '')))))));
}
const badge = (t, k) => h('span', {class: 'badge ' + (k ? 'b-' + k : '')}, t);
const stat = (label, value, sub) => h('div', {class: 'stat'}, h('small', {}, label), h('b', {}, value), sub ? h('small', {}, sub) : null);
const btn = (t, fn, cls = '') => h('button', {class: 'btn ' + cls, onclick: fn, type: 'button'}, t);
const rangePicker = (from, to, onchange) => {
  const a = h('input', {type: 'date', value: from, dir: 'ltr'}), b = h('input', {type: 'date', value: to, dir: 'ltr'});
  const go = () => onchange(a.value, b.value);
  a.addEventListener('change', go); b.addEventListener('change', go);
  return h('div', {class: 'row'}, h('div', {style: 'flex:1'}, h('label', {}, 'من'), a), h('div', {style: 'flex:1'}, h('label', {}, 'إلى'), b));
};
function tabs(items, active, onpick) {
  return h('div', {class: 'tabs'}, items.map(([k, l]) => h('button', {class: 'btn sm' + (k === active ? ' on' : ''), onclick: () => onpick(k)}, l)));
}
function download(url) { location.href = url; }

/* ---------- page registry ---------- */
const PAGES = {};
function page(id, def) { PAGES[id] = def; }

/* ---------- auth screens ---------- */
function authShell(title, ...body) {
  return h('div', {class: 'center'}, h('div', {class: 'logo'}, 'IVAR GAMING'), h('p', {class: 'muted', style: 'text-align:center'}, title), ...body);
}
function screenLogin(root) {
  const id = h('input', {name: 'i', autocomplete: 'username', placeholder: 'البريد الإلكتروني أو الاسم الثلاثي', dir: 'auto'});
  const pw = h('input', {name: 'p', type: 'password', autocomplete: 'current-password', placeholder: 'كلمة المرور', dir: 'ltr'});
  const form = h('form', {class: 'card'}, h('label', {}, 'الدخول'), id, h('label', {}, 'كلمة المرور'), pw,
    h('button', {class: 'btn pri block', style: 'margin-top:14px', type: 'submit'}, 'دخول'),
    h('p', {class: 'small'}, h('a', {href: '#/forgot', style: 'color:var(--acc2)'}, 'نسيت كلمة المرور؟')),
    h('p', {class: 'small muted'}, 'الموظفون يدخلون بالاسم الثلاثي وكلمة المرور. المالك والمدير يدخلون بالبريد.'));
  form.addEventListener('submit', async e => {
    e.preventDefault();
    try {
      const j = await POST('/api/login', {identifier: id.value, password: pw.value});
      state.user = j.user; state.csrf = j.csrf; location.hash = '#/home'; boot();
    } catch (er) { fail(er); }
  });
  clear(root).append(authShell('تسجيل الدخول', form));
}
async function screenSetup(root) {
  const fields = [
    {name: 'setup_token', label: 'رمز الإعداد (من إعدادات الخادم IVAR_SETUP_TOKEN)', required: true, type: 'password'},
    {name: 'lounge_name', label: 'اسم الصالة', value: 'IVAR GAMING'},
    {name: 'owner_name', label: 'اسم المالك', required: true}, {name: 'owner_email', label: 'بريد المالك', type: 'email', required: true},
    {name: 'owner_phone', label: 'هاتف المالك'}, {name: 'owner_password', label: 'كلمة مرور المالك (10 أحرف على الأقل، أحرف وأرقام)', type: 'password', required: true},
    {name: 'developer_email', label: 'بريد مطوّر النظام (حساب Super Admin الدائم) — اختياري الآن', type: 'email'}, {name: 'developer_name', label: 'اسم المطوّر', value: 'مطوّر النظام'}];
  const form = h('form', {class: 'card'});
  fields.forEach(f => form.append(field(f)));
  form.append(h('div', {class: 'note'}, 'لا تُرسل كلمات المرور في المحادثات. المطوّر يضع كلمة مروره بنفسه من رابط التفعيل.'), h('button', {class: 'btn pri block', type: 'submit'}, 'إنشاء النظام'));
  form.addEventListener('submit', async e => {
    e.preventDefault();
    try {
      const j = await POST('/api/setup', readForm(form, fields));
      const items = [h('p', {}, 'تم إنشاء الحساب. سجّل الدخول الآن.')];
      if (j.note) items.push(h('div', {class: 'note'}, j.note));
      if (j.developer_link) items.push(h('div', {class: 'note'}, 'رابط تفعيل حساب المطوّر (سلّمه للمطوّر مباشرة، صالح 72 ساعة):', h('div', {class: 'small num', style: 'word-break:break-all'}, j.developer_link)));
      items.push(btn('الذهاب لتسجيل الدخول', () => { location.hash = '#/login'; route(); }, 'pri block'));
      clear(root).append(authShell('تم الإعداد', h('div', {class: 'card'}, items)));
    } catch (er) { fail(er); }
  });
  clear(root).append(authShell('الإعداد الأول', form));
}
function screenForgot(root) {
  const em = h('input', {type: 'email', dir: 'ltr', placeholder: 'بريدك الإلكتروني'});
  const f = h('form', {class: 'card'}, h('label', {}, 'البريد الإلكتروني'), em, h('button', {class: 'btn pri block', style: 'margin-top:14px'}, 'إرسال رابط الاستعادة'),
    h('p', {}, h('a', {href: '#/login', style: 'color:var(--acc2)'}, 'رجوع')));
  f.addEventListener('submit', async e => { e.preventDefault(); const r = await act(() => POST('/api/password/forgot', {email: em.value})); if (r) toast(r.message, 'ok'); });
  clear(root).append(authShell('استعادة كلمة المرور', f));
}
function screenReset(root, token) {
  const pw = h('input', {type: 'password', dir: 'ltr', autocomplete: 'new-password'});
  const f = h('form', {class: 'card'}, h('label', {}, 'كلمة المرور الجديدة (10 أحرف على الأقل، أحرف وأرقام)'), pw, h('button', {class: 'btn pri block', style: 'margin-top:14px'}, 'حفظ'));
  f.addEventListener('submit', async e => { e.preventDefault(); if (await act(() => POST('/api/password/reset', {token, new_password: pw.value}), 'تم تعيين كلمة المرور')) location.hash = '#/login'; });
  clear(root).append(authShell('تعيين كلمة المرور', f));
}
async function screenToken(root, path, token, msg) {
  clear(root).append(authShell('...'));
  const r = await act(() => POST(path, {token}));
  clear(root).append(authShell(r ? msg : 'الرابط غير صالح أو انتهت صلاحيته', btn('متابعة', () => { location.hash = '#/login'; route(); }, 'pri block')));
}
