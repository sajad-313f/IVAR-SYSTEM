'use strict';
/* Router, application shell and boot */
const ORDER = ['home', 'lounge', 'plans', 'pos', 'shifts', 'kitchen', 'bookings', 'tournaments', 'customers', 'marketing', 'products', 'inventory', 'purchasing', 'employees', 'attendance', 'payroll', 'performance', 'expenses', 'cashboxes', 'assets', 'reports', 'imports', 'offers', 'printers', 'assistant', 'users', 'audit', 'settings', 'license', 'maintenance', 'platform', 'licenses', 'account'];
const PAGE_FEATURES = {lounge: ['sessions', 'devices'], attendance: ['attendance'], performance: ['performance'], license: ['license']};
const allowed = id => {
  if (!state.user) return false;
  const p = PAGES[id];
  if (!p || p.hidden) return false;
  const operator = state.user.is_platform_operator === true;
  if (p.platform) return operator;
  if (state.user.role === 'platform_super_admin') return id === 'account';
  // Staff receive a dedicated, minimal workspace. Department and job title never expand access.
  if (state.user.role === 'employee') {
    if (state.user.role === 'employee' && id === 'account') return false;
    if (id === 'lounge') return can('sessions', 'view') && can('devices', 'view');
    if (id === 'pos') return state.user.job === 'cashier' && can('checkout', 'create');
    return false;
  }
  if (id === 'account') return !state.user.is_preview && !!PAGES.account;
  if (operator && ['owner', 'developer_super_admin'].includes(state.user.role)) return true;
  if (PAGE_FEATURES[id] && !PAGE_FEATURES[id].every(k => can(k, 'view'))) return false;
  if (id === 'products' && !(can('products', 'edit') || can('products', 'create'))) return false;
  return !p.perm || can(p.perm[0], p.perm[1]);
};
const BOTTOM = ['home', 'lounge', 'pos'];
const NUMARG = {order: ['pos', 'view'], table: ['sessions', 'view']};     // hidden pages opened with a numeric id: #/order/12, #/table/5
const NAVOF = {order: 'pos', table: 'lounge'};

function drawShell() {
  const root = $('#app');
  clear(root);
  const menu = ORDER.filter(allowed), raw = location.hash.split('/')[1], cur = NAVOF[raw] || raw;
  const link = id => h('a', {href: '#/' + id, class: cur === id ? 'on' : ''}, iconTile(PAGES[id].icon), h('span', {}, PAGES[id].title));
  const side = h('nav', {class: 'side'}, brandEl(state.business), h('div', {class: 'muted small', style: 'margin:0 8px 12px'}, 'نظام IVAR GAMING'), menu.map(link), h('div', {class: 'muted small', style: 'margin:14px 8px'}, versionText()));
  const bottom = h('div', {class: 'bottom'}, BOTTOM.filter(allowed).map(id => h('a', {href: '#/' + id, class: cur === id ? 'on' : ''}, h('span', {class: 'ic'}, PAGES[id].icon), h('span', {}, PAGES[id].title))),
    h('a', {onclick: () => { const m = modal('القائمة', h('div', {}, h('div', {class: 'grid'}, menu.map(id => h('a', {href: '#/' + id, class: 'btn', style: 'flex-direction:column;text-decoration:none;color:inherit;min-height:84px', onclick: () => m.close()}, iconTile(PAGES[id].icon), PAGES[id].title))), h('div', {class: 'small muted', style: 'text-align:center;margin-top:14px'}, versionText()))); }}, h('span', {class: 'ic'}, '☰'), h('span', {}, 'المزيد')));
  const main = h('main', {id: 'main'});
  root.append(h('div', {class: 'shell'}, side, h('div', {}, h('div', {class: 'topbar'}, h('b', {id: 'ttl'}, ''), h('span', {class: 'clk', id: 'clk', title: 'التوقيت الحالي في بغداد'}, clockText()), (state.user.role === 'employee' ? h('a', {class: 'me', role: 'button', tabindex: '0', onclick: () => { const m = modal(state.user.full_name, h('div', {}, h('p', {class: 'muted'}, state.user.role_label || 'موظف'), btn('تغيير كلمة المرور', () => openForm('تغيير كلمة المرور', [{name: 'current_password', label: 'كلمة المرور الحالية', type: 'password', required: true}, {name: 'new_password', label: 'كلمة المرور الجديدة (' + pwRule() + ')', type: 'password', required: true}], async v => { await POST('/api/account/password', v); toast('تم تغيير كلمة المرور بنجاح', 'ok'); m.close(); }), 'block'), btn('تسجيل الخروج', async () => { m.close(); await POST('/api/logout'); state.user = null; state.csrf = null; location.hash = '#/login'; route(); }, 'bad block'))); }}, h('span', {class: 'av'}, initials(state.user.full_name)), state.user.full_name.split(' ')[0])
    : h('a', {href: state.user.is_preview ? '#/home' : '#/account', class: 'me'}, h('span', {class: 'av'}, initials(state.user.full_name)), state.user.full_name.split(' ')[0]))), state.user.is_preview ? h('div', {class: 'note', style: 'margin:10px'}, 'معاينة للقراءة فقط — ', state.user.preview_tenant_name || state.business,
      h('button', {class: 'btn sm', type: 'button', onclick: async () => {
        try { await POST('/api/platform/preview/exit'); } catch (e) { /* expired token: still leave preview locally */ }
        sessionStorage.removeItem('ivar_preview_token');
        const me = await GET('/api/me');
        state.user = me.user; state.csrf = me.csrf; state.business = me.business_name || 'IVAR GAMING'; state.slug = me.slug || 'main';
        location.hash = '#/platform'; route();
      }}, 'إنهاء المعاينة')) : null, main)), bottom);
  return main;
}

function forcePasswordChange() {
  const root = $('#app'), cur = h('input', {type: 'password', dir: 'ltr', autocomplete: 'current-password'}), nw = h('input', {type: 'password', dir: 'ltr', autocomplete: 'new-password'});
  const f = h('form', {class: 'card'}, h('div', {class: 'note'}, 'هذه كلمة مرور مؤقتة. اختر كلمة مرور خاصة بك للمتابعة.'), h('label', {}, 'كلمة المرور الحالية (المؤقتة)'), cur, h('label', {}, 'كلمة المرور الجديدة (' + pwRule() + ')'), nw, h('button', {class: 'btn pri block', style: 'margin-top:12px'}, 'حفظ ومتابعة'));
  f.addEventListener('submit', async e => { e.preventDefault(); if (await act(() => POST('/api/account/password', {current_password: cur.value, new_password: nw.value}), 'تم')) { state.user = (await GET('/api/me')).user; route(); } });
  clear(root).append(authShell('تغيير كلمة المرور', f));
}

async function route() {
  cleanups.splice(0).forEach(f => f());
  const parts = location.hash.replace(/^#\/?/, '').split('/'), name = parts[0] || '', arg = parts[1];
  const root = $('#app');
  document.title = 'IVAR GAMING';
  if (state.license && state.license.enforced && !state.license.active) return screenActivate(root, state.license);     // a sold copy waits for its activation code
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
  const id = NUMARG[name] ? name : (name || 'home');
  const def = PAGES[id];
  const pageAllowed = id === 'table' ? allowed('lounge') : (NUMARG[id] ? can(...NUMARG[id]) : allowed(id));
  if (!def || !pageAllowed) {
    const first = ORDER.find(allowed); if (first && first !== id) { location.hash = '#/' + first; return; }
    const exit = state.user.is_preview
      ? h('button', {class: 'btn pri block', type: 'button', onclick: async () => {
          try { await POST('/api/platform/preview/exit'); } catch (e) { /* expired token: still leave preview locally */ }
        sessionStorage.removeItem('ivar_preview_token');
          const me = await GET('/api/me');
          state.user = me.user; state.csrf = me.csrf; state.business = me.business_name || 'IVAR GAMING'; state.slug = me.slug || 'main';
          location.hash = '#/platform'; route();
        }}, 'إنهاء المعاينة')
      : btn('تسجيل الخروج', async () => { await POST('/api/logout'); state.user = null; location.hash = '#/login'; route(); }, 'block');
    return clear(root).append(authShell('لا تملك صلاحية لأي صفحة', exit));
  }
  const main = drawShell();
  $('#ttl').textContent = def.title;
  document.title = def.title + ' — ' + state.business;
  try { await def.render(main, arg ? (NUMARG[id] ? Number(arg) : arg) : undefined); } catch (e) { clear(main).append(h('div', {class: 'note'}, e.message)); }
}

function screenDeviceProofRequired(root, error) {
  const nativeCompanion = !!(window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.ivarDevice);
  const instruction = error && error.device_not_bound
    ? 'هذا جهاز جديد غير مرتبط بالترخيص الحالي. تواصل مع مزوّد النظام واطلب كود استبدال الجهاز؛ بعد تفعيله سيُمنع الجهاز القديم من الدخول.'
    : nativeCompanion
      ? 'تعذّر الوصول إلى مفتاح Secure Enclave داخل تطبيق IVAR Device. تأكد من أن التطبيق يعمل ثم أعد المحاولة.'
      : 'هذا الترخيص مرتبط بجهازك. شغّل IVAR Device Helper على الكمبيوتر، ثم أعد تحميل النظام. على iPad استخدم تطبيق IVAR Device بدلاً من Safari.';
  const content = authShell(
    'تعذّر إثبات هوية الجهاز',
    h('div', {class: 'note'}, instruction),
    h('p', {class: 'small muted'}, error && error.message ? error.message : ''),
    btn('إعادة المحاولة', () => boot(), 'pri block'),
    h('p', {class: 'small muted'}, 'بعد تشغيل المساعد أو فتح التطبيق الصحيح، اضغط إعادة المحاولة.')
  );
  clear(root).append(content);
}
async function boot() {
  const start = location.hash.replace(/^#\/?/, '').split('/');
  if (start[0] === 'preview' && start[1]) {
    sessionStorage.setItem('ivar_preview_token', start[1]);
    location.hash = '#/home';
  }
  try {
    const st = await GET('/api/status'); state.build = st.build; state.license = st.license;
    state.deviceProofRequired = !!(st.tenant_license && st.tenant_license.status === 'active');
    if (st.license && st.license.enforced && !st.license.active) return route();
    if (st.needs_setup && !/^#\/(setup|menu|book|t)\b/.test(location.hash)) { location.hash = '#/setup'; }
  } catch (e) { toast(e.message, 'err'); }
  // always refresh from the server: right after a login the lounge name / slug / password rule must replace the defaults
  try {
    const me = await GET('/api/me'); state.user = me.user; state.csrf = me.csrf; state.business = me.business_name || 'IVAR GAMING'; state.slug = me.slug || 'main'; state.pwMin = me.password_min || 10; state.paper = me.print_paper || '80'; state.rcHeader = me.receipt_header || ''; state.rcFooter = me.receipt_footer == null ? 'شكراً لزيارتكم' : me.receipt_footer;
    if (state.user && !state.user.is_platform_operator && ['owner', 'developer_super_admin'].includes(state.user.role)) {
      const license = await GET('/api/license/customer/status');
      if (license.status !== 'active') location.hash = '#/license';
    }
  } catch (e) {
    if (state.deviceProofRequired) {
      state.user = null; state.csrf = null;
      return screenDeviceProofRequired($('#app'), e);
    }
  }
  route();
}

const clockText = () => '🕒 ' + ftime(new Date()) + ' بغداد';    // always Baghdad time, whatever the device clock zone is
setInterval(() => { const c = $('#clk'); if (c) c.textContent = clockText(); }, 15000);
window.addEventListener('hashchange', route);
const setOnline = () => { $('#offline').hidden = navigator.onLine; };
window.addEventListener('online', setOnline); window.addEventListener('offline', setOnline); setOnline();
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
boot();
