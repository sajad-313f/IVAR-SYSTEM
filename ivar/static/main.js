'use strict';
/* Router, application shell and boot */
const ORDER = ['home', 'lounge', 'pos', 'kitchen', 'bookings', 'tournaments', 'customers', 'marketing', 'products', 'inventory', 'purchasing', 'employees', 'attendance', 'payroll', 'performance', 'expenses', 'cashboxes', 'assets', 'reports', 'imports', 'offers', 'printers', 'assistant', 'users', 'audit', 'settings', 'maintenance', 'platform', 'account'];
const allowed = id => { const p = PAGES[id]; if (!p || p.hidden || !state.user) return false; const plat = state.user.role === 'platform_super_admin'; if (p.platform) return plat; if (plat) return id === 'account'; return !p.perm || can(p.perm[0], p.perm[1]); };
const BOTTOM = ['home', 'lounge', 'pos'];

function drawShell() {
  const root = $('#app');
  clear(root);
  const menu = ORDER.filter(allowed), cur = location.hash.split('/')[1];
  const link = id => h('a', {href: '#/' + id, class: cur === id ? 'on' : ''}, iconTile(PAGES[id].icon), h('span', {}, PAGES[id].title));
  const side = h('nav', {class: 'side'}, brandEl(), h('div', {class: 'muted small', style: 'margin:0 8px 12px'}, state.business), menu.map(link));
  const bottom = h('div', {class: 'bottom'}, BOTTOM.filter(allowed).map(id => h('a', {href: '#/' + id, class: cur === id ? 'on' : ''}, h('span', {class: 'ic'}, PAGES[id].icon), h('span', {}, PAGES[id].title))),
    h('a', {onclick: () => { const m = modal('القائمة', h('div', {class: 'grid'}, menu.map(id => h('a', {href: '#/' + id, class: 'btn', style: 'flex-direction:column;text-decoration:none;color:inherit;min-height:84px', onclick: () => m.close()}, iconTile(PAGES[id].icon), PAGES[id].title)))); }}, h('span', {class: 'ic'}, '☰'), h('span', {}, 'المزيد')));
  const main = h('main', {id: 'main'});
  root.append(h('div', {class: 'shell'}, side, h('div', {}, h('div', {class: 'topbar'}, h('b', {id: 'ttl'}, ''), h('a', {href: '#/account', class: 'me'}, h('span', {class: 'av'}, initials(state.user.full_name)), state.user.full_name.split(' ')[0])), main)), bottom);
  return main;
}

function forcePasswordChange() {
  const root = $('#app'), cur = h('input', {type: 'password', dir: 'ltr', autocomplete: 'current-password'}), nw = h('input', {type: 'password', dir: 'ltr', autocomplete: 'new-password'});
  const f = h('form', {class: 'card'}, h('div', {class: 'note'}, 'هذه كلمة مرور مؤقتة. اختر كلمة مرور خاصة بك للمتابعة.'), h('label', {}, 'كلمة المرور الحالية (المؤقتة)'), cur, h('label', {}, 'كلمة المرور الجديدة (10 أحرف على الأقل، أحرف وأرقام)'), nw, h('button', {class: 'btn pri block', style: 'margin-top:12px'}, 'حفظ ومتابعة'));
  f.addEventListener('submit', async e => { e.preventDefault(); if (await act(() => POST('/api/account/password', {current_password: cur.value, new_password: nw.value}), 'تم')) { state.user = (await GET('/api/me')).user; route(); } });
  clear(root).append(authShell('تغيير كلمة المرور', f));
}

async function route() {
  cleanups.splice(0).forEach(f => f());
  const parts = location.hash.replace(/^#\/?/, '').split('/'), name = parts[0] || '', arg = parts[1];
  const root = $('#app');
  document.title = 'IVAR GAMING';
  if (name === 'menu') return screenMenu(root, arg);
  if (name === 'book') return screenBook(root, arg);
  if (name === 't') return screenTournaments(root, arg, parts[2]);
  if (name === 'reset' && arg) return screenReset(root, arg);
  if (name === 'verify' && arg) return screenToken(root, '/api/account/email/verify', arg, 'تم تأكيد بريدك الإلكتروني');
  if (name === 'confirm-email' && arg) return screenToken(root, '/api/account/email/confirm', arg, 'تم تغيير بريدك. سجّل الدخول بالبريد الجديد.');
  if (name === 'forgot') return screenForgot(root);
  if (name === 'setup') return screenSetup(root);
  if (!state.user) { if (name === 'login' || !name) return screenLogin(root); location.hash = '#/login'; return; }
  if (name === 'login') { location.hash = '#/home'; return; }
  if (state.user.must_change_password) return forcePasswordChange();
  const id = name === 'order' ? 'order' : (name || 'home');
  const def = PAGES[id];
  if (!def || (!allowed(id) && id !== 'order') || (id === 'order' && !can('pos', 'view'))) {
    const first = ORDER.find(allowed); if (first && first !== id) { location.hash = '#/' + first; return; }
    return clear(root).append(authShell('لا تملك صلاحية لأي صفحة', btn('تسجيل الخروج', async () => { await POST('/api/logout'); state.user = null; location.hash = '#/login'; route(); }, 'block')));
  }
  const main = drawShell();
  $('#ttl').textContent = def.title;
  document.title = def.title + ' — IVAR GAMING';
  try { await def.render(main, arg ? (id === 'order' ? Number(arg) : arg) : undefined); } catch (e) { clear(main).append(h('div', {class: 'note'}, e.message)); }
}

async function boot() {
  try {
    const st = await GET('/api/status');
    if (st.needs_setup && !/^#\/(setup|menu|book|t)\b/.test(location.hash)) { location.hash = '#/setup'; }
    if (!state.user) {
      try { const me = await GET('/api/me'); state.user = me.user; state.csrf = me.csrf; state.business = me.business_name || state.business; state.slug = me.slug || 'main'; } catch (e) { /* not signed in */ }
    }
  } catch (e) { toast(e.message, 'err'); }
  route();
}

window.addEventListener('hashchange', route);
const setOnline = () => { $('#offline').hidden = navigator.onLine; };
window.addEventListener('online', setOnline); window.addEventListener('offline', setOnline); setOnline();
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
boot();
