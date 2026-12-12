'use strict';
/* IVAR GAMING UI toolkit. All dynamic text is inserted with textContent (no innerHTML) to avoid XSS. */
const state = {user: null, csrf: null, business: 'IVAR GAMING', brand: 'IVAR GAMING', pwMin: 10};      // brand = the system name written in this copy's activation code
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
  const tenantPath = location.pathname.match(/^\/c\/([a-z0-9][a-z0-9_-]{1,47})(?:\/|$)/);
  if (tenantPath && url.startsWith('/api/')) url = '/c/' + tenantPath[1] + url;
  const o = {method, headers: {}, credentials: 'same-origin'};
  if (state.csrf) o.headers['X-CSRF-Token'] = state.csrf;
  const previewToken = sessionStorage.getItem('ivar_preview_token');
  if (previewToken) o.headers['X-IVAR-Preview'] = previewToken;
  if (data instanceof FormData) o.body = data;
  else if (data !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(data); }
  let r;
  try { r = await fetch(url, o); } catch (e) { throw new Error('تعذر الاتصال بالخادم. تحقق من الإنترنت.'); }
  let j = null, raw = '';
  try { raw = await r.text(); j = raw ? JSON.parse(raw) : null; } catch (e) { /* non-JSON response */ }
  if (!r.ok) {
    if (r.status === 403 && previewToken && j && (String(j.error || '').includes('انتهت صلاحية المعاينة') || String(j.error || '').includes('رمز المعاينة غير صالح'))) {
      sessionStorage.removeItem('ivar_preview_token');
      state.user = null; state.csrf = null; location.hash = '#/login';
    }
    if (r.status === 401 && state.user) { state.user = null; state.csrf = null; location.hash = '#/login'; }
    if (r.status === 402 && j && j.license_required) setTimeout(() => location.reload(), 300);     // the copy lost its activation (moved / cancelled): back to the activation screen
    const fallback = raw ? 'استجابة غير مفهومة من الخادم (HTTP ' + r.status + ')' : 'الخادم لم يرجع تفاصيل الخطأ (HTTP ' + r.status + ')';
    const err = new Error((j && j.error) || fallback); err.status = r.status; throw err;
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

function can(mod, action) {
  if (state.user && state.user.is_preview && (action || 'view') !== 'view') return false;
  const p = state.user && state.user.perms[mod];
  return !!(p && p.includes(action || 'view'));
}

/* ---------- modal & forms ---------- */
function modal(title, body, opts = {}) {
  const onKey = e => { if (e.key === 'Escape' && ov === [...document.querySelectorAll('.modal')].pop()) close(); };   // Esc closes the top-most window
  const close = () => { document.removeEventListener('keydown', onKey); ov.remove(); if (opts.onclose) opts.onclose(); };
  document.addEventListener('keydown', onKey);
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
const btn = (t, fn, cls = '') => h('button', {class: 'btn ' + cls, onclick: fn, type: 'button', disabled: !!(state.user && state.user.is_preview)}, t);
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

/* ---------- svg / chart helpers (DOM-built, no innerHTML) ---------- */
const SVGNS = 'http://www.w3.org/2000/svg';
function svg(tag, attrs, ...kids) {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v != null && v !== false) e.setAttribute(k, v);
  for (const c of kids.flat(9)) if (c != null && c !== false) e.append(c);
  return e;
}
let _gid = 0;
const smooth = pts => pts.reduce((d, [x, y], i) => i === 0 ? `M${x.toFixed(1)},${y.toFixed(1)}` : d + ` C${((pts[i - 1][0] + x) / 2).toFixed(1)},${pts[i - 1][1].toFixed(1)} ${((pts[i - 1][0] + x) / 2).toFixed(1)},${y.toFixed(1)} ${x.toFixed(1)},${y.toFixed(1)}`, '');
function plot(vals, w, hh, top, bottom) {
  const max = Math.max(1, ...vals), n = vals.length;
  return vals.map((v, i) => [n === 1 ? w / 2 : i * w / (n - 1), hh - bottom - (v / max) * (hh - top - bottom)]);
}
function sparkline(vals, color = '#22d3ee') {
  const id = 'sp' + (++_gid), pts = plot(vals, 100, 34, 4, 3), line = smooth(pts);
  return svg('svg', {class: 'spark', viewBox: '0 0 100 34', preserveAspectRatio: 'none', 'aria-hidden': 'true'},
    svg('defs', {}, svg('linearGradient', {id, x1: 0, y1: 0, x2: 0, y2: 1}, svg('stop', {offset: 0, 'stop-color': color, 'stop-opacity': .38}), svg('stop', {offset: 1, 'stop-color': color, 'stop-opacity': 0}))),
    svg('path', {d: `${line} L100,34 L0,34 Z`, fill: `url(#${id})`}),
    svg('path', {d: line, fill: 'none', stroke: color, 'stroke-width': 2, 'stroke-linecap': 'round', 'vector-effect': 'non-scaling-stroke'}));
}
function areaChart(vals, labels) {
  const id = 'ac' + (++_gid), W = 300, H = 130, pts = plot(vals, W, H, 14, 8), line = smooth(pts), last = pts[pts.length - 1];
  const s = svg('svg', {viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none', role: 'img', 'aria-label': 'مخطط الإيراد'},
    svg('defs', {}, svg('linearGradient', {id: id + 'f', x1: 0, y1: 0, x2: 0, y2: 1}, svg('stop', {offset: 0, 'stop-color': '#8b5cf6', 'stop-opacity': .5}), svg('stop', {offset: 1, 'stop-color': '#8b5cf6', 'stop-opacity': 0})),
      svg('linearGradient', {id: id + 's', x1: 0, y1: 0, x2: 1, y2: 0}, svg('stop', {offset: 0, 'stop-color': '#22d3ee'}), svg('stop', {offset: .6, 'stop-color': '#8b5cf6'}), svg('stop', {offset: 1, 'stop-color': '#ec4899'}))),
    [0.25, 0.5, 0.75].map(f => svg('line', {x1: 0, x2: W, y1: 14 + f * (H - 22), y2: 14 + f * (H - 22), stroke: 'rgba(255,255,255,.07)', 'stroke-width': 1, 'vector-effect': 'non-scaling-stroke'})),
    svg('path', {d: `${line} L${W},${H} L0,${H} Z`, fill: `url(#${id}f)`}),
    svg('path', {d: line, fill: 'none', stroke: `url(#${id}s)`, 'stroke-width': 3, 'stroke-linecap': 'round', 'vector-effect': 'non-scaling-stroke'}));
  const dot = h('span', {class: 'dot', style: `left:${(last[0] / W * 100).toFixed(1)}%;top:${(last[1] / H * 100).toFixed(1)}%`});
  return h('div', {class: 'chart'}, s, dot, h('div', {class: 'xl'}, labels.map(l => h('span', {}, l))));
}
function ring(segs, centerNum, centerLabel) {
  const R = 46, C = 2 * Math.PI * R, total = Math.max(1, segs.reduce((a, x) => a + x.v, 0));
  let acc = 0;
  const arcs = segs.filter(x => x.v > 0).map(x => { const len = x.v / total * C, el = svg('circle', {cx: 58, cy: 58, r: R, fill: 'none', stroke: x.c, 'stroke-width': 11, 'stroke-dasharray': `${Math.max(0, len - 3)} ${C - Math.max(0, len - 3)}`, 'stroke-dashoffset': -acc, 'stroke-linecap': 'round', style: `filter:drop-shadow(0 0 5px ${x.c})`}); acc += len; return el; });
  return h('div', {class: 'ring'}, svg('svg', {viewBox: '0 0 116 116', 'aria-hidden': 'true'}, svg('circle', {cx: 58, cy: 58, r: R, fill: 'none', stroke: 'rgba(255,255,255,.1)', 'stroke-width': 11}), arcs),
    h('div', {class: 'c'}, h('div', {}, h('b', {}, centerNum), h('br'), h('small', {}, centerLabel))));
}
const initials = name => (String(name || '').trim().split(/\s+/)[0] || '?').slice(0, 1);
const iconTile = (ic, cls = '') => h('span', {class: 'ico ' + cls}, ic);

/* ---------- auth screens ---------- */
const UI_VER = '69';   // bump with sw.js VER when the interface changes
const versionText = () => `الإصدار: واجهة ${UI_VER} • خادم ${state.build || '؟'}`;
const brandEl = name => {
  const viewport = h('div', {class: 'brand-marquee-viewport', 'aria-label': 'اسم النظام والتاريخ والوقت'});
  const atmosphere = h('div', {class: 'brand-ticker-atmosphere', 'aria-hidden': 'true'},
    h('span', {class: 'brand-ticker-fog brand-ticker-fog-one'}),
    h('span', {class: 'brand-ticker-fog brand-ticker-fog-two'}),
    h('span', {class: 'brand-ticker-bolt brand-ticker-bolt-one'}),
    h('span', {class: 'brand-ticker-bolt brand-ticker-bolt-two'}),
    h('span', {class: 'brand-ticker-geometry brand-ticker-geometry-one'}),
    h('span', {class: 'brand-ticker-geometry brand-ticker-geometry-two'}));
  const track = h('div', {class: 'brand-marquee-track'});
  const makeGroup = () => {
    const dateTime = h('span', {class: 'brand-date-time', dir: 'rtl'});
    return h('div', {class: 'brand-marquee-group'},
      h('span', {class: 'brand-marquee-name'}, name || state.brand),
      h('span', {class: 'brand-marquee-separator', 'aria-hidden': 'true'}, ' ✦ '),
      dateTime);
  };
  const first = makeGroup();
  track.append(first);
  viewport.append(atmosphere, track);
  const updateDateTime = () => {
    const now = new Date();
    const date = new Intl.DateTimeFormat('ar-IQ', {timeZone: TZ, weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'}).format(now);
    const time = new Intl.DateTimeFormat('ar-IQ-u-nu-latn', {timeZone: TZ, hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: true}).format(now);
    viewport.querySelectorAll('.brand-date-time').forEach(el => { el.textContent = date + ' • ' + time; });
  };
  const sizeTicker = () => {
    if (!viewport.isConnected) return;
    const naturalWidth = first.scrollWidth;
    const segmentWidth = Math.max(naturalWidth, viewport.clientWidth);
    first.style.width = segmentWidth + 'px';
    first.style.flexBasis = segmentWidth + 'px';
    const second = track.children[1] || first.cloneNode(true);
    second.style.width = segmentWidth + 'px';
    second.style.flexBasis = segmentWidth + 'px';
    second.setAttribute('aria-hidden', 'true');
    if (!second.isConnected) track.append(second);
    track.style.setProperty('--ticker-shift', segmentWidth + 'px');
    track.style.setProperty('--ticker-duration', Math.max(8, segmentWidth / 36) + 's');
  };
  updateDateTime();
  const clock = setInterval(() => {
    if (!viewport.isConnected) { clearInterval(clock); return; }
    updateDateTime();
  }, 1000);
  const brand = h('div', {class: 'brand'},
    h('img', {src: '/art/logo.svg', alt: '', width: 46, height: 46}), viewport);
  requestAnimationFrame(sizeTicker);
  if (typeof ResizeObserver !== 'undefined') {
    const observer = new ResizeObserver(sizeTicker);
    observer.observe(viewport);
    const cleanup = () => { if (!viewport.isConnected) { observer.disconnect(); brand.removeEventListener('DOMNodeRemoved', cleanup); } };
    brand.addEventListener('DOMNodeRemoved', cleanup);
  } else {
    window.addEventListener('resize', sizeTicker, {passive: true});
  }
  return brand;
};
const FEATURES = ['خريطة صالة حيّة', 'كاشير سريع', 'مخزون ووصفات', 'رواتب وأداء الموظفين', 'مساعد يقرأ بياناتك', 'سجل تدقيق كامل'];
function authShell(title, ...body) {
  const loginArtwork = h('section', {class: 'home-gaming-hero login-home-hero'},
    h('div', {class: 'login-energy-orb login-energy-orb-one', 'aria-hidden': 'true'}),
    h('div', {class: 'login-energy-orb login-energy-orb-two', 'aria-hidden': 'true'}),
    h('div', {class: 'lounge-laptop'},
      h('div', {class: 'laptop-screen'},
        h('span', {class: 'laptop-screen-tag'}, 'صالة ألعاب'),
        h('strong', {class: 'laptop-hall-name'}, state.business || 'IVAR GAMING')),
      h('div', {class: 'laptop-base'})));
  const authScreen = h('div', {class: 'auth login-water-stage'},
    h('div', {class: 'auth-hero'}, brandEl(state.business || 'IVAR GAMING'), loginArtwork,
      h('h2', {}, 'أدِر صالتك من شاشة واحدة'),
      h('p', {}, 'الجلسات والكاشير والمخزون والموظفون والتقارير بمكان واحد، بأرقام حقيقية وصلاحيات دقيقة.'),
      h('div', {class: 'chips'}, FEATURES.map(f => h('span', {class: 'chip'}, f)))),
    h('div', {class: 'auth-panel'}, h('div', {class: 'auth-card'}, h('h1', {}, title), body), h('div', {class: 'small muted login-build-info', style: 'text-align:center;margin-top:12px;direction:rtl'}, versionText()),
      h('div', {class: 'login-welcome-slogan', role: 'note'}, 'مرحبا بك في أقوى نظام محاسبة متكامل')));
  authScreen.addEventListener('pointerdown', event => {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const bounds = authScreen.getBoundingClientRect();
    const ripple = document.createElement('span');
    ripple.className = 'login-water-ripple';
    ripple.style.left = (event.clientX - bounds.left) + 'px';
    ripple.style.top = (event.clientY - bounds.top + authScreen.scrollTop) + 'px';
    for (let wave = 0; wave < 3; wave++) ripple.appendChild(document.createElement('i'));
    authScreen.appendChild(ripple);
    ripple.addEventListener('animationend', () => ripple.remove(), {once: true});
  }, {passive: true});
  return authScreen;
}
function pwField(input) {
  const b = h('button', {type: 'button', onclick: () => { input.type = input.type === 'password' ? 'text' : 'password'; b.textContent = input.type === 'password' ? 'إظهار' : 'إخفاء'; }}, 'إظهار');
  return h('div', {class: 'pw'}, input, b);
}
/* wrong password on the login screen (same on phone, iPad and laptop): the red line appears, then the typed dots come off the field one by one
   from the end, fall, bounce along the bottom edge of the card and fade. The real field is emptied at once and keeps the cursor. */
function wrongPassword(input, message) {
  const box = input.closest('.pw') || input.parentElement, form = input.closest('form') || box;
  const typed = input.value.length, st = getComputedStyle(input), r = input.getBoundingClientRect();
  input.value = ''; input.focus();
  let msg = form.querySelector('.pw-err');
  if (!msg) { msg = h('div', {class: 'pw-err', role: 'alert'}); box.after(msg); }
  msg.textContent = message || 'كلمة المرور غير صحيحة. حاول مرة ثانية.';
  input.addEventListener('input', () => msg.remove(), {once: true});
  if (!typed || (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches)) return;
  const cv = document.createElement('canvas').getContext('2d'); cv.font = st.fontSize + ' ' + st.fontFamily;
  const step = Math.max(9, cv.measureText('\u2022').width * 1.15 || 12), dia = Math.round(step * 0.62);        // one dot per typed letter, like the field showed
  const padL = parseFloat(st.paddingLeft) + parseFloat(st.borderLeftWidth), room = r.width - padL - parseFloat(st.paddingRight) - 4;
  const n = Math.max(1, Math.min(typed, Math.floor(room / step), 24));
  const card = input.closest('.auth-card') || form, vv = window.visualViewport;
  const visibleBottom = vv ? vv.offsetTop + vv.height : innerHeight;                                           // phone keyboard open: land above it
  const floor = Math.max(r.bottom + 90, Math.min(card.getBoundingClientRect().bottom - 8, visibleBottom - 12));
  const layer = h('div', {class: 'pw-drops', 'aria-hidden': 'true'}); document.body.append(layer);
  const ph = input.placeholder; input.placeholder = ''; setTimeout(() => { input.placeholder = ph; }, 180 + n * 45 + 200);   // an empty field while the dots leave
  const t0 = performance.now();
  const dots = Array.from({length: n}, (_, i) => {
    const el = h('i', {style: 'width:' + dia + 'px;height:' + dia + 'px;margin:' + (-dia / 2) + 'px 0 0 ' + (-dia / 2) + 'px'}); layer.append(el);
    return {el, x: r.left + padL + step * (i + 0.5), y: r.top + r.height / 2, vx: 15 + Math.random() * 90, vy: 0, at: 180 + (n - 1 - i) * 45, free: false};   // the last typed dot leaves first
  });
  const frame = now => {
    const ms = now - t0, dt = Math.min(0.034, (now - (frame.last || now)) / 1000); frame.last = now;
    dots.forEach(d => {
      if (!d.free && ms >= d.at) d.free = true;
      if (d.free) {
        d.vy += 2300 * dt; d.x += d.vx * dt; d.y += d.vy * dt;
        if (d.y > floor && d.vy > 0) { d.y = floor; d.vy *= -0.38; d.vx *= 0.9; if (Math.abs(d.vy) < 40) d.vy = 0; }
      }
      d.el.style.transform = 'translate(' + d.x + 'px,' + d.y + 'px)';
    });
    layer.style.opacity = ms > 1500 ? Math.max(0, 1 - (ms - 1500) / 500) : 1;
    if (ms < 2000) requestAnimationFrame(frame); else layer.remove();
  };
  requestAnimationFrame(frame);
}
/* the password rule that applies to the signed-in account (the owner can relax it in Settings) */
const pwRule = () => { const n = state.pwMin || 10, w = n === 1 ? 'حرف واحد' : n === 2 ? 'حرفان' : n <= 10 ? n + ' أحرف' : n + ' حرفاً'; return w + ' على الأقل' + (n >= 10 ? '، أحرف وأرقام' : ''); };

async function screenLogin(root) {
  let staff = null;
  state.business = 'IVAR GAMING';
  try {
    const j = await GET('/api/login/staff');
    state.business = j.business_name || j.lounge || 'IVAR GAMING';
    if (j.enabled && j.staff.length) staff = j.staff;
  } catch (e) { /* classic form with the default brand */ }
  const signIn = async (body, pwInput, keepOnOther, wrongText) => {
    try {
      const j = await POST('/api/login', body);
      state.user = j.user; state.csrf = j.csrf; history.replaceState(null, '', '#/home'); boot();   // one render: boot() reads the lounge name, then routes
    } catch (er) {
      if (pwInput && (er.status === 401 || er.status === 403)) return wrongPassword(pwInput, er.status === 401 ? (wrongText || (er.message + '. حاول مرة ثانية.')) : er.message);    // wrong name / password: the dots fall
      fail(er); if (pwInput && !keepOnOther) { pwInput.value = ''; pwInput.focus(); }
    }
  };
  function classic() {
    const id = h('input', {name: 'i', autocomplete: 'username', placeholder: 'البريد الإلكتروني أو الاسم الثلاثي', dir: 'auto'});
    const pw = h('input', {name: 'p', type: 'password', autocomplete: 'current-password', placeholder: 'كلمة المرور', dir: 'ltr'});
    const form = h('form', {}, h('label', {}, 'البريد أو الاسم'), id, h('label', {}, 'كلمة المرور'), pwField(pw),
      h('button', {class: 'btn pri block', style: 'margin-top:16px', type: 'submit'}, 'دخول'),
      staff ? h('button', {class: 'btn block', type: 'button', style: 'margin-top:10px', onclick: picker}, '← اختيار اسمي من القائمة') : null,
      h('p', {class: 'small'}, h('a', {href: '#/forgot'}, 'نسيت كلمة المرور؟')),
      h('p', {class: 'small muted'}, 'الموظفون يدخلون بالاسم الثلاثي وكلمة المرور. المالك والمدير يدخلون بالبريد.'));
    form.addEventListener('submit', e => { e.preventDefault(); signIn({identifier: id.value, password: pw.value}, pw, true); });
    clear(root).append(authShell('تسجيل الدخول', form));
  }
  function picker() {
    const grid = h('div', {class: 'who-grid'});
    const draw = q => { clear(grid).append(staff.filter(u => !q || u.name.includes(q)).map(u => h('button', {type: 'button', class: 'who', onclick: () => choose(u)},
      h('span', {class: 'av'}, initials(u.name)), h('span', {class: 'wn'}, h('b', {}, u.name), h('small', {}, u.role_label))))); };
    draw('');
    const search = staff.length > 8 ? h('input', {type: 'search', placeholder: 'ابحث عن اسمك...', autocomplete: 'off', oninput: e => draw(e.target.value.trim())}) : null;
    clear(root).append(authShell('اختر اسمك', search, grid, h('p', {class: 'small', style: 'margin-top:14px'}, h('a', {href: '#/forgot'}, 'نسيت كلمة المرور؟')),
      h('button', {class: 'btn block sm', type: 'button', onclick: classic}, 'الدخول بالبريد الإلكتروني')));
  }
  function choose(u) {
    const pw = h('input', {name: 'p', type: 'password', autocomplete: 'current-password', placeholder: 'كلمة المرور', dir: 'ltr', enterkeyhint: 'go'});
    const form = h('form', {}, h('div', {class: 'who who-on'}, h('span', {class: 'av'}, initials(u.name)), h('span', {class: 'wn'}, h('b', {}, u.name), h('small', {}, u.role_label))),
      pwField(pw), h('button', {class: 'btn pri block', style: 'margin-top:14px', type: 'submit'}, 'دخول'),
      h('button', {class: 'btn block sm', type: 'button', style: 'margin-top:10px', onclick: picker}, '← ماكو أنا، غيّر الاسم'));
    form.addEventListener('submit', e => { e.preventDefault(); if (pw.value) signIn({user_id: u.id, password: pw.value}, pw, false, 'كلمة المرور غير صحيحة. حاول مرة ثانية.'); });
    clear(root).append(authShell('أهلاً ' + u.name.split(' ')[0], form));
    pw.focus();   // straight to the password field (still inside the tap, so the iPhone keyboard opens)
  }
  if (staff) picker(); else classic();
}
async function screenSetup(root) {
  const fields = [
    {name: 'setup_token', label: 'رمز الإعداد', required: true, type: 'password', hint: 'المتغير IVAR_SETUP_TOKEN في إعدادات الخادم (أو الملف instance/SETUP_TOKEN.txt داخل Codespace). لا ترسله لأحد.'},
    {name: 'lounge_name', label: 'اسم الصالة', value: 'IVAR GAMING'},
    {name: 'owner_name', label: 'اسم المالك', required: true}, {name: 'owner_email', label: 'بريد المالك', type: 'email', required: true},
    {name: 'owner_phone', label: 'هاتف المالك'}, {name: 'owner_password', label: 'كلمة مرور المالك (10 أحرف على الأقل، أحرف وأرقام)', type: 'password', required: true},
    {name: 'developer_email', label: 'بريد مطوّر النظام (حساب Super Admin الدائم)', type: 'email'}, {name: 'developer_name', label: 'اسم المطوّر', value: 'مطوّر النظام'}];
  const by = Object.fromEntries(fields.map(f => [f.name, f]));
  const groups = [['رمز الإعداد', ['setup_token']], ['الصالة والمالك', ['lounge_name', 'owner_name', 'owner_email', 'owner_phone', 'owner_password']], ['حساب المطوّر (اختياري، يمكن إضافته لاحقاً)', ['developer_email', 'developer_name']]];
  const form = h('form', {});
  const L = state.license, locked = !!(L && L.enforced && L.active && L.venue);          // a sold copy: lounge and owner come from the activation code
  if (locked) { by.lounge_name.value = L.venue; by.owner_name.value = L.owner || ''; }
  groups.forEach(([t, names]) => { form.append(h('div', {class: 'sec'}, t)); names.forEach(n => { const el = field(by[n]); const inp = el.querySelector('input[type=password]'); if (inp) { const at = document.createComment(''); inp.replaceWith(at); at.replaceWith(pwField(inp)); }      // (the field must leave its parent before it is wrapped)
    if (locked && (n === 'lounge_name' || n === 'owner_name')) { el.querySelector('input').readOnly = true; el.append(h('div', {class: 'small muted'}, '🔒 مسجّل بكود التفعيل ولا يتغيّر')); }
    form.append(el); }); });
  form.append(h('div', {class: 'note'}, 'لا تُرسل كلمات المرور في المحادثات. المطوّر يضع كلمة مروره بنفسه من رابط التفعيل.'), h('button', {class: 'btn pri block', type: 'submit'}, 'إنشاء النظام'));
  form.addEventListener('submit', async e => {
    e.preventDefault();
    try {
      const j = await POST('/api/setup', readForm(form, fields));
      const items = [h('p', {}, 'تم إنشاء الحساب. سجّل الدخول الآن.')];
      if (j.note) items.push(h('div', {class: 'note'}, j.note));
      if (j.developer_link) items.push(h('div', {class: 'note'}, 'رابط تفعيل حساب المطوّر (سلّمه للمطوّر مباشرة، صالح 72 ساعة):', h('div', {class: 'small num', style: 'word-break:break-all'}, j.developer_link)));
      items.push(btn('الذهاب لتسجيل الدخول', () => { location.hash = '#/login'; route(); }, 'pri block'));
      clear(root).append(authShell('تم الإعداد', items));
    } catch (er) { fail(er); }
  });
  clear(root).append(authShell('الإعداد الأول', form));
}
function screenForgot(root) {
  const em = h('input', {type: 'email', dir: 'ltr', placeholder: 'بريدك الإلكتروني'});
  const f = h('form', {}, h('label', {}, 'البريد الإلكتروني'), em, h('button', {class: 'btn pri block', style: 'margin-top:16px'}, 'إرسال رابط الاستعادة'),
    h('p', {}, h('a', {href: '#/login'}, 'رجوع')));
  f.addEventListener('submit', async e => { e.preventDefault(); const r = await act(() => POST('/api/password/forgot', {email: em.value})); if (r) toast(r.message, 'ok'); });
  clear(root).append(authShell('استعادة كلمة المرور', f));
}
function screenReset(root, token) {
  const pw = h('input', {type: 'password', dir: 'ltr', autocomplete: 'new-password'});
  const f = h('form', {}, h('label', {}, 'كلمة المرور الجديدة'), pwField(pw), h('div', {class: 'small muted'}, 'تُطبَّق قاعدة كلمة المرور التي حدّدها مالك الصالة.'), h('button', {class: 'btn pri block', style: 'margin-top:16px'}, 'حفظ'));
  f.addEventListener('submit', async e => { e.preventDefault(); if (await act(() => POST('/api/password/reset', {token, new_password: pw.value}), 'تم تعيين كلمة المرور')) location.hash = '#/login'; });
  clear(root).append(authShell('تعيين كلمة المرور', f));
}
function screenOwnerSetup(root, token) {
  const pw = h('input', {type: 'password', dir: 'ltr', autocomplete: 'new-password', placeholder: 'كلمة المرور الجديدة'});
  const confirm = h('input', {type: 'password', dir: 'ltr', autocomplete: 'new-password', placeholder: 'أعد كتابة كلمة المرور'});
  const form = h('form', {},
    h('p', {class: 'muted'}, 'أنشئ كلمة مرورك الخاصة. عند الحفظ سيتم تأكيد بريدك الإلكتروني وتفعيل حساب المالك مباشرة.'),
    h('label', {}, 'كلمة المرور (' + pwRule() + ')'), pwField(pw),
    h('label', {}, 'تأكيد كلمة المرور'), pwField(confirm),
    h('button', {class: 'btn pri block', style: 'margin-top:16px'}, 'إنشاء الحساب وتأكيد البريد'));
  form.addEventListener('submit', async e => {
    e.preventDefault();
    if (!pw.value || pw.value !== confirm.value) return toast('كلمتا المرور غير متطابقتين', 'err');
    const result = await act(() => POST('/api/account/owner-setup', {token, new_password: pw.value}), 'تم إنشاء حسابك وتأكيد بريدك بنجاح');
    if (result) {
      clear(root).append(authShell('تم إنشاء حسابك', h('p', {}, 'صار بريدك مؤكداً وكلمة مرورك جاهزة. تقدر تدخل الآن باستخدام بريدك وكلمة المرور التي اخترتها.'),
        btn('الذهاب لتسجيل الدخول', () => { location.hash = '#/login'; route(); }, 'pri block')));
    }
  });
  clear(root).append(authShell('إنشاء حساب الزبون', form));
}
async function screenToken(root, path, token, msg) {
  clear(root).append(authShell('جارٍ التحقق من الرابط...'));
  const r = await act(() => POST(path, {token}));
  if (r && state.user) { try { state.user = (await GET('/api/me')).user; } catch (e) { /* the next page load refreshes it */ } }
  const extra = r && r.password_setup_required
    ? (r.password_setup_sent
        ? h('div', {class: 'note'}, 'تم تأكيد بريدك. أرسلنا إليك رسالة ثانية تحتوي رابط إنشاء كلمة المرور.')
        : r.password_setup_link
          ? h('div', {class: 'note'}, 'تم تأكيد بريدك. افتح الرابط التالي لإنشاء كلمة مرورك الخاصة:', h('div', {class: 'num small', dir: 'ltr', style: 'word-break:break-all'}, r.password_setup_link), btn('نسخ رابط إنشاء كلمة المرور', () => copyText(r.password_setup_link, 'تم نسخ الرابط'), 'sm'))
          : h('div', {class: 'note'}, 'تم تأكيد بريدك، لكن تعذر تجهيز رسالة إنشاء كلمة المرور. تواصل مع مدير النسخة لإعادة إرسال رابط الاستلام.'))
    : null;
  clear(root).append(authShell(r ? msg : 'الرابط غير صالح أو انتهت صلاحيته',
    extra, btn('متابعة', () => { location.hash = '#/login'; route(); }, 'pri block')));
}

/* ---------- activation of a sold copy ---------- */
async function copyText(text, msg) {
  try { await navigator.clipboard.writeText(text); toast(msg || 'تم النسخ', 'ok'); return; } catch (e) { /* fall back to the old way */ }
  const t = h('textarea', {style: 'position:fixed;opacity:0'}); t.value = text; document.body.append(t); t.select();
  try { document.execCommand('copy'); toast(msg || 'تم النسخ', 'ok'); } catch (e) { toast('انسخه يدوياً', 'err'); } t.remove();
}
function screenActivate(root, lic) {
  const code = h('textarea', {id: 'f_code', rows: 4, dir: 'ltr', placeholder: 'IVAR1.…', autocomplete: 'off', spellcheck: 'false', autocapitalize: 'off'});
  const go = h('button', {class: 'btn pri block', type: 'button', id: 'actGo'}, 'تفعيل');
  go.addEventListener('click', async () => {
    if (!code.value.trim()) return toast('الصق كود التفعيل أولاً', 'err');
    go.disabled = true;
    try { const r = await POST('/api/license/activate', {code: code.value}); clear(root).append(authShell('تم التفعيل', h('p', {}, r.message), h('div', {class: 'note'}, `مسجّلة باسم: ${r.venue} — المالك: ${r.owner}`), btn('متابعة', () => { location.hash = '#/'; location.reload(); }, 'pri block'))); }
    catch (e) { fail(e); go.disabled = false; }
  });
  clear(root).append(authShell('تفعيل النسخة',
    h('div', {class: 'note', id: 'licMsg'}, lic.message || 'النسخة غير مفعّلة.'),
    lic.release_code ? h('div', {}, h('div', {class: 'small muted'}, 'رمز النقل (أرسله لمزوّد النظام مع رمز الجهاز الجديد):'), h('div', {class: 'relcode num', id: 'relCode', dir: 'ltr'}, lic.release_code), btn('نسخ رمز النقل', () => copyText(lic.release_code), 'sm')) : null,
    h('div', {class: 'sec'}, '١) أرسل رمز هذا الجهاز لمزوّد النظام'),
    h('div', {class: 'devcode num', id: 'devCode', dir: 'ltr'}, lic.device_code || '—'),
    h('div', {class: 'row'}, btn('نسخ الرمز', () => copyText(lic.device_code, 'تم نسخ رمز الجهاز'), 'sm')),
    h('div', {class: 'sec'}, '٢) الصق كود التفعيل الذي يوصلك'), code, go,
    h('div', {class: 'small muted', style: 'margin-top:10px'}, 'الكود يُدخل مرة واحدة فقط ولا يُطلب بعدها. يشتغل على هذا الجهاز، وللصالة والمالك المسجّلين فيه فقط.')));
}
