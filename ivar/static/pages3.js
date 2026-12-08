'use strict';
/* Reports, printers, assistant, users & permissions, audit, settings, account, maintenance, platform, public QR menu */

/* ---------------- reports ---------------- */
page('reports', {title: 'التقارير', icon: '📊', perm: ['reports', 'view'], async render(root, _a, st = {tab: 'summary', from: today(), to: today()}) {
  const body = h('div', {}), re = o => PAGES.reports.render(root, null, {...st, ...o});
  const q = `from=${st.from}&to=${st.to}`;
  const reportTabs = [['summary', 'الملخص المالي'],
    ...(can('products', 'view') ? [['products', 'المنتجات']] : []),
    ...(can('pos', 'view') || can('sessions', 'view') ? [['hours', 'أوقات الزخم']] : []),
    ...(can('sessions', 'view') ? [['games', 'الألعاب']] : []),
    ...(can('devices', 'view') ? [['devices', 'الأجهزة']] : []),
    ...(can('employees', 'view') ? [['staff', 'الموظفون']] : []),
    ...(can('pos', 'view') ? [['depts', 'الأقسام']] : [])];
  if (!reportTabs.some(([key]) => key === st.tab)) st = {...st, tab: 'summary'};
  if (st.tab === 'summary') {
    const s = await GET('/api/reports/summary?' + q), d = s.department_revenue;
    body.append(h('div', {class: 'grid'}, stat('الإيراد (بعد المرتجعات)', money(s.revenue)), stat('الربح الإجمالي', money(s.gross_profit)), stat('الربح التشغيلي', money(s.operating_profit)), stat('عدد الفواتير', s.orders)),
      h('div', {class: 'card', style: 'margin-top:10px'}, table([{t: 'البند', k: 't'}, {t: 'المبلغ', f: r => h('span', {}, r.v)}], [
        {t: 'المبيعات الإجمالية', v: money(s.gross_sales)}, {t: 'الخصومات (مشمولة أعلاه)', v: money(s.discounts)}, {t: `المرتجعات (${s.returns_count})`, v: '- ' + money(s.returns)}, {t: 'كلفة البضاعة المباعة', v: money(s.cogs)},
        {t: 'المصاريف التشغيلية', v: money(s.operating_expenses)}, {t: 'مشتريات من الدخل (مستلزمات) — مصروف', v: money(s.till_expenses)}, {t: 'بضاعة بيع اشتُريت من الدخل (كلفتها تُحسب عند البيع)', v: money(s.till_goods)}, {t: 'الرواتب المدفوعة', v: money(s.payroll_paid)}, {t: 'الهدر والتلف', v: money(s.waste_cost)}, {t: 'مشتريات الأصول (خارج الربح التشغيلي)', v: money(s.asset_purchases_excluded)}, ...(can('suppliers', 'view') ? [{t: 'مستحقات الموردين', v: money(s.supplier_liabilities)}] : [])])),
      h('div', {class: 'card'}, h('h3', {}, 'إيراد الأقسام'), table([{t: 'القسم', f: r => T[r[0]] || r[0]}, {t: 'المبلغ', f: r => money(r[1])}], Object.entries(d))),
      s.by_method && Object.keys(s.by_method).length ? h('div', {class: 'card'}, h('h3', {}, 'طرق الدفع'), table([{t: 'الطريقة', f: r => METHODS[r[0]] || r[0]}, {t: 'المبلغ', f: r => money(r[1])}], Object.entries(s.by_method))) : '',
      s.registers.length ? h('div', {class: 'card'}, h('h3', {}, 'الصناديق'), table([{t: 'الكاشير', k: 'cashier'}, {t: 'المتوقع', f: r => money(r.expected_amount)}, {t: 'المعدود', f: r => money(r.counted_amount)}, {t: 'الفرق', f: r => h('span', {style: r.diff ? 'color:var(--bad)' : ''}, money(r.diff))}], s.registers.filter(r => r.status === 'closed'))) : '',
      h('div', {class: 'note small'}, h('b', {}, 'الفرق بين الإيراد والربح: '), s.definitions.revenue + '. ', s.definitions.operating_profit));
  } else if (st.tab === 'products') {
    const p = (await GET('/api/reports/products?' + q)).products;
    body.append(h('div', {class: 'card'}, table([{t: 'المنتج', k: 'name'}, {t: 'الكمية', f: r => num(r.units, 1)}, {t: 'الإيراد', f: r => money(r.revenue)}, {t: 'الكلفة', f: r => money(r.cost)}, {t: 'الربح', f: r => money(r.profit)}, {t: 'الهامش', f: r => r.margin_pct + '%'}, {t: 'مرتجع', f: r => r.returned_units || ''}], p, 'لا مبيعات')));
  } else if (st.tab === 'hours') {
    const hs = (await GET('/api/reports/hours?' + q)).hours, mx = Math.max(1, ...hs.map(x => x.count));
    body.append(h('div', {class: 'card'}, h('h3', {}, 'الازدحام حسب الساعة (فواتير + جلسات)'), h('div', {class: 'bars'}, hs.map(x => h('i', {style: `height:${Math.max(2, x.count / mx * 100)}%`, title: x.hour + ':00 → ' + x.count}))), h('div', {class: 'row sb small muted'}, h('span', {}, '0'), h('span', {}, '12'), h('span', {}, '23'))));
  } else if (st.tab === 'devices') {
    const dv = (await GET('/api/reports/devices?' + q)).devices;
    body.append(h('div', {class: 'card'}, h('h3', {}, 'أداء الأجهزة'), table([{t: 'الجهاز', f: r => `${kindIcon(r.kind)} ${r.name}`}, {t: 'الجلسات', k: 'sessions'}, {t: 'الساعات', k: 'hours'}, {t: 'الإيراد', f: r => money(r.revenue)}, {t: 'الإيراد / ساعة', f: r => money(r.avg_per_hour)}], dv, 'لا توجد أجهزة')));
  } else if (st.tab === 'staff') {
    const sf = (await GET('/api/reports/staff?' + q)).staff;
    body.append(h('div', {class: 'card'}, h('h3', {}, 'مبيعات الموظفين'), table([{t: 'الموظف', k: 'full_name'}, {t: 'الفواتير', k: 'orders'}, {t: 'المبيعات', f: r => money(r.sales)}, {t: 'متوسط الفاتورة', f: r => money(r.avg_invoice)}, {t: 'الخصومات', f: r => money(r.discounts)}, {t: 'ملغاة', k: 'cancelled'}], sf, 'لا مبيعات في هذه المدة')));
  } else if (st.tab === 'depts') {
    const dp = await GET('/api/reports/departments?' + q);
    body.append(h('div', {class: 'card'}, h('h3', {}, 'ربح الأقسام'), table([{t: 'القسم', k: 'label'}, {t: 'المبيعات', f: r => money(r.sales)}, {t: 'الكلفة', f: r => money(r.cost)}, {t: 'الربح', f: r => money(r.profit)}], dp.departments, 'لا مبيعات في هذه المدة'), h('div', {class: 'small muted'}, dp.note)));
  } else if (st.tab === 'games') {
    const g = (await GET('/api/reports/games?' + q)).games;
    body.append(h('div', {class: 'card'}, table([{t: 'اللعبة', k: 'game'}, {t: 'المنصة', k: 'platform'}, {t: 'الجلسات', k: 'sessions'}, {t: 'الساعات', k: 'hours'}, {t: 'متوسط الجلسة (د)', k: 'avg_minutes'}, {t: 'الإيراد', f: r => money(r.revenue)}], g, 'لا جلسات بألعاب محددة')));
  }
  const ex = [];
  if (can('reports', 'export')) ex.push(btn('Excel', () => download(`/api/export/${st.tab === 'products' ? 'products' : 'summary'}?format=xlsx&${q}`), 'sm'), btn('CSV', () => download(`/api/export/${st.tab === 'products' ? 'products' : 'sales'}?format=csv&${q}`), 'sm'));
  ex.push(btn('طباعة / PDF', () => window.print(), 'sm'));
  clear(root).append(h('h1', {}, 'التقارير'), rangePicker(st.from, st.to, (a, b) => re({from: a, to: b})), h('div', {style: 'height:8px'}),
    tabs(reportTabs, st.tab, k => re({tab: k})), body, h('div', {class: 'row noprint', style: 'margin-top:10px'}, ex));
}});

/* ---------------- printers ---------------- */
/* ---------------- assistant ---------------- */
page('assistant', {title: 'المساعد', icon: '🤖', perm: ['assistant', 'view'], async render(root) {
  const chat = h('div', {class: 'chat'}), inp = h('input', {placeholder: 'اسأل: شكد ربحت اليوم؟'});
  async function ask(q) {
    if (!q.trim()) return;
    chat.append(h('div', {class: 'msg u'}, q)); inp.value = '';
    try {
      const r = await POST('/api/assistant', {question: q});
      chat.append(h('div', {class: 'msg a'}, h('div', {}, r.answer), r.period ? h('div', {class: 'small muted'}, 'الفترة: ' + r.period) : null, r.source ? h('div', {class: 'small muted'}, 'المصدر: ' + r.source) : null,
        r.kind && r.kind !== 'help' && r.kind !== 'denied' ? h('div', {class: 'small'}, badge({fact: 'حقيقة من السجلات', estimate: 'تقدير', analysis: 'تحليل'}[r.kind] || r.kind, r.kind === 'fact' ? 'ok' : 'warn')) : null, r.note ? h('div', {class: 'small muted'}, r.note) : null));
    } catch (e) { fail(e); }
    chat.lastChild.scrollIntoView({behavior: 'smooth'});
  }
  const qs = ['شكد ربحت اليوم؟', 'شنو أكثر منتج مبيعاً؟', 'منو أكثر موظف يبيع؟', 'منو أكثر موظف يجذب زبائن؟', 'شنو أكثر لعبة مستخدمة؟', 'شنو المنتجات القريبة من النفاد؟', 'شنو لازم أشتري الأسبوع القادم؟', 'ليش انخفض الربح؟', 'شنو أوقات الزخم؟', 'شنو الفرق بين أداء الموظفين؟', 'شكد الرواتب والمصاريف؟'];
  const f = h('form', {class: 'row noprint', onsubmit: e => { e.preventDefault(); ask(inp.value); }}, h('div', {style: 'flex:1'}, inp), h('button', {class: 'btn pri'}, 'إرسال'));
  clear(root).append(h('h1', {}, 'المساعد الذكي'), h('div', {class: 'note small'}, 'يقرأ بياناتك الفعلية ويحترم صلاحياتك. يعتمد على قواعد (ليس نموذجاً لغوياً) ولا ينفّذ أي تعديل أو حذف.'),
    h('div', {class: 'row', style: 'margin-bottom:10px'}, qs.map(q => btn(q, () => ask(q), 'sm'))), chat, h('div', {style: 'height:10px'}), f);
}});

/* ---------------- users & permissions ---------------- */
page('users', {title: 'المستخدمون', icon: '🔐', perm: ['users', 'view'], async render(root) {
  const d = await GET('/api/users');
  function perms(u, preset) {
    GET(`/api/users/${u.id}/permissions`).then(p => {
      const cur = preset ? preset(p) : JSON.parse(JSON.stringify(p.perms)), acts = Object.keys(p.actions);
      const tbl = h('table', {class: 'tbl perm'}, h('thead', {}, h('tr', {}, h('th', {}, 'الوحدة'), acts.map(a => h('th', {}, p.actions[a])))),
        h('tbody', {}, Object.entries(p.modules).map(([m, l]) => h('tr', {}, h('td', {}, l), acts.map(a => h('td', {}, h('input', {type: 'checkbox', checked: (cur[m] || []).includes(a), onchange: e => { const s = new Set(cur[m] || []); e.target.checked ? s.add(a) : s.delete(a); cur[m] = [...s]; }})))))));
      const m = modal('صلاحيات ' + u.full_name, h('div', {}, h('div', {class: 'note small'}, 'تُفرض الصلاحيات في الخادم وليس بإخفاء الأزرار فقط.'),
        u.role === 'manager' ? h('div', {class: 'row', style: 'margin-bottom:10px'}, btn('⚡ صلاحيات المدير الكاملة (جاهزة)', () => { m.close(); perms(u, pp => { const all = {}; const skip = ['users', 'settings', 'maintenance', 'branches', 'audit']; Object.keys(pp.modules).forEach(k => { if (!skip.includes(k)) all[k] = k === 'shifts' ? ['view', 'create', 'delete'] : Object.keys(pp.actions).filter(a => !['delete', 'configure', 'manage'].includes(a)); }); all.shifts = ['view', 'create', 'delete']; all.printers = ['view', 'configure']; return all; }); }, 'sm'), h('div', {class: 'small muted'}, 'تعطيه كل شي ماعدا المستخدمين والإعدادات والتدقيق. بعدها تكدر تعدّل.')) : null,
        h('div', {class: 'scroll'}, tbl), btn('حفظ', async () => { if (await act(() => PUT(`/api/users/${u.id}/permissions`, {perms: cur}), 'حُفظت الصلاحيات')) m.close(); }, 'pri block')));
    }).catch(fail);
  }
  const ownerLike = u => ['owner', 'developer_super_admin'].includes(u.role);
  async function delUser(u) {               // permanent: login, password, e-mail and permissions are erased; old invoices keep the name
    if (!(await p5Confirm(`حذف «${u.full_name}» (${u.role_label}) نهائياً؟ ما يرجع. اسمه يبقى بالفواتير والتقارير القديمة فقط، وحسابه وكلمة مروره وصلاحياته تنمسح.`, 'متابعة', true))) return;
    openForm('تأكيد الحذف النهائي', [{name: 'password', label: 'كلمة مرورك أنت (للتأكيد)', type: 'password', required: true}, {name: 'reason', label: 'السبب (اختياري)', keepEmpty: true}],
      async v => { await POST(`/api/users/${u.id}/delete`, v); toast('حُذف الحساب نهائياً', 'ok'); PAGES.users.render(root); }, 'حذف نهائي');
  }
  clear(root).append(h('div', {class: 'row sb'}, h('h1', {}, 'المستخدمون والصلاحيات'), btn('+ مستخدم', () => openForm('مستخدم جديد', [sel('role', 'الدور', [['manager', 'مدير'], ['employee', 'موظف (يطلب للزبون فقط)'], ['cashier', 'كاشير (يطلب ويحاسب)'], ['developer_super_admin', 'مطوّر النظام (Super Admin)']]), {name: 'full_name', label: 'الاسم', required: true}, {name: 'email', label: 'البريد (للمدير والمطوّر)', type: 'email'}, {name: 'phone', label: 'الهاتف'}, {name: 'password', label: 'كلمة المرور الدائمة (للموظف والكاشير)', type: 'password'}],
    async (v, m) => { const r = await POST('/api/users', v); if (r.setup_link) { modal('رابط التفعيل', h('div', {}, h('p', {}, 'لم يُضبط البريد على الخادم. سلّم هذا الرابط لصاحب الحساب مباشرة (صالح 72 ساعة) ليضع كلمة مروره بنفسه:'), h('div', {class: 'num small', style: 'word-break:break-all'}, r.setup_link))); } else toast('تم', 'ok'); PAGES.users.render(root); }), 'sm pri')),
    h('div', {class: 'card'}, table([{t: 'الاسم', k: 'full_name'}, {t: 'الدور', k: 'role_label'}, {t: 'الحالة', f: r => badge(r.status_label, r.status === 'active' ? 'ok' : 'warn')}, {t: 'آخر دخول', f: r => fdt(r.last_login)},
      {t: '', f: u => ownerLike(u) ? badge('صلاحيات كاملة', 'acc') : h('div', {class: 'row'}, u.role === 'employee' ? badge(u.role_label + ' — صلاحيات ثابتة', 'acc') : btn('الصلاحيات', () => perms(u), 'sm'), btn(u.status === 'active' ? 'إيقاف' : 'تنشيط', async () => { await act(() => PATCH('/api/users/' + u.id, {status: u.status === 'active' ? 'suspended' : 'active'}), 'تم'); PAGES.users.render(root); }, 'sm'),
        btn('تسجيل خروج الأجهزة', () => act(() => POST(`/api/users/${u.id}/revoke-sessions`), 'أُنهيت الجلسات'), 'sm'), u.role === 'employee' ? btn('كلمة مرور جديدة', () => openForm('تعيين كلمة مرور دائمة', [{name: 'password', label: 'كلمة المرور الجديدة', type: 'password', required: true}], async v => { await POST(`/api/users/${u.id}/reset-password`, v); toast('تم تحديث كلمة المرور، ويمكنه الدخول بها مباشرة', 'ok'); }), 'sm') : '', btn('🗑 حذف نهائي', () => delUser(u), 'sm bad'))}], d.users)));
}});

/* ---------------- audit + alerts ---------------- */
page('audit', {title: 'سجل التدقيق', icon: '📜', perm: ['audit', 'view'], async render(root, _a, tab = 'alerts') {
  const body = h('div', {});
  if (tab === 'alerts') {
    const a = await GET('/api/alerts');
    body.append(h('div', {class: 'note small'}, a.note), a.alerts.length ? a.alerts.map(x => h('div', {class: 'card'}, h('div', {class: 'row sb'}, h('b', {}, x.title), x.user ? badge(x.user, 'warn') : ''), h('div', {class: 'muted small'}, x.evidence))) : h('div', {class: 'muted'}, 'لا توجد تنبيهات خلال آخر 7 أيام.'));
  } else {
    const q = h('input', {placeholder: 'بحث في السبب/القيم'}), list = h('div', {class: 'card'});
    const load = async () => { const l = (await GET('/api/audit?limit=200&q=' + encodeURIComponent(q.value))).log; clear(list).append(table([{t: 'الوقت', f: r => fdt(r.created_at)}, {t: 'المستخدم', k: 'user_name'}, {t: 'الإجراء', k: 'action'}, {t: 'الكيان', f: r => (r.entity || '') + (r.entity_id ? ' #' + r.entity_id : '')}, {t: 'قبل', f: r => h('span', {class: 'small num'}, r.old_json || '')}, {t: 'بعد', f: r => h('span', {class: 'small num'}, r.new_json || '')}, {t: 'السبب', k: 'reason'}], l)); };
    q.addEventListener('change', load); body.append(q, h('div', {style: 'height:8px'}), list); await load();
  }
  clear(root).append(h('h1', {}, 'التدقيق والتنبيهات'), tabs([['alerts', 'تنبيهات الاشتباه'], ['log', 'سجل العمليات']], tab, k => PAGES.audit.render(root, null, k)), body);
}});

/* ---------------- settings ---------------- */
page('settings', {title: 'الإعدادات', icon: '⚙️', perm: ['settings', 'view'], async render(root) {
  const s = (await GET('/api/settings')).settings;
  const f = [['business_name', 'اسم الصالة'], ['billing_rounding', 'تقريب سعر الجلسة (د.ع)'], ['shift_start', 'بداية الدوام (HH:MM)'], ['shift_hours', 'ساعات الدوام'], ['late_grace_minutes', 'سماح التأخير (دقائق)'], ['max_employee_discount_pct', 'أقصى خصم بدون اعتماد %'],
    ['overtime_multiplier', 'مضاعف الإضافي'], ['cash_diff_alert', 'حد تنبيه فرق الصندوق'], ['loyalty_iqd_per_point', 'كم د.ع لكل نقطة ولاء'], ['loyalty_point_value', 'قيمة النقطة عند الاستبدال (د.ع)'], ['perf_weights', 'أوزان الأداء (JSON)']];
  const form = h('form', {class: 'card'});
  f.forEach(([k, l]) => form.append(field({name: k, label: l, value: s[k], type: 'text'})));
  if (can('settings', 'configure')) form.append(h('button', {class: 'btn pri block', style: 'margin-top:12px'}, 'حفظ'));
  form.addEventListener('submit', async e => { e.preventDefault(); const v = {}; f.forEach(([k]) => v[k] = form.elements[k].value); if (await act(() => PUT('/api/settings', v), 'تم الحفظ')) { state.business = v.business_name; } });
  const owner = ['owner', 'developer_super_admin'].includes(state.user.role);
  const sec = !owner ? null : (() => {
    const len = h('input', {type: 'number', min: 1, max: 32, inputmode: 'numeric', dir: 'ltr', value: s.password_min_length || '10', 'aria-label': 'أقل عدد أحرف'});
    const show = h('input', {type: 'checkbox', checked: s.login_show_staff === '1', style: 'width:22px;height:22px;flex:none'});
    const f2 = h('form', {class: 'card'}, h('h3', {}, '🔐 الدخول وكلمات المرور'),
      h('label', {}, 'أقل عدد أحرف لكلمة المرور'), len,
      h('div', {class: 'row', style: 'margin:8px 0'}, [['1', 1], ['4', 4], ['6', 6], ['قوية (10 + أرقام وحروف)', 10]].map(([l, n]) => btn(l, () => { len.value = n; }, 'sm'))),
      h('div', {class: 'small muted'}, 'من 1 إلى 32. إذا أقل من 10 ما يُطلب خلط أحرف وأرقام. كلمات المرور الحالية ما تتغير، والقاعدة تنطبق على أي كلمة جديدة. حسابات المطوّر ومشرف المنصة تبقى قوية دائماً.'),
      h('label', {class: 'row', style: 'margin:14px 0 6px;gap:10px;align-items:center'}, show, h('span', {}, 'إظهار أسماء الموظفين بشاشة الدخول (يضغط اسمه ويكتب كلمة المرور)')),
      h('div', {class: 'note'}, '⚠️ كلمة مرور قصيرة مع أسماء ظاهرة بشاشة الدخول يسهّل تخمينها. استعملها فقط والنظام على شبكة المحل أو Codespace خاص، وليس على إنترنت عام.'),
      h('button', {class: 'btn pri block', style: 'margin-top:12px'}, 'حفظ'));
    f2.addEventListener('submit', async e => { e.preventDefault(); if (await act(() => PUT('/api/settings', {password_min_length: len.value, login_show_staff: show.checked ? '1' : '0'}), 'تم الحفظ')) state.pwMin = Number(len.value); });
    return f2;
  })();
  clear(root).append(h('h1', {}, 'الإعدادات'), form, sec, can('branches', 'view') ? h('div', {class: 'card'}, h('h3', {}, 'الفروع'), h('div', {id: 'br'}), can('branches', 'create') ? btn('+ فرع', () => openForm('فرع جديد', [{name: 'name', label: 'الاسم', required: true}, {name: 'address', label: 'العنوان'}], async v => { await POST('/api/branches', v); PAGES.settings.render(root); }), 'sm') : '') : '');
  if (can('branches', 'view')) { const b = (await GET('/api/branches')).branches; $('#br', root).append(table([{t: 'الفرع', k: 'name'}, {t: 'العنوان', k: 'address'}], b)); }
}});

/* ---------------- account ---------------- */
page('account', {title: 'حسابي', icon: '👤', perm: null, async render(root) {
  const u = state.user, ses = (await GET('/api/account/sessions')).sessions;
  clear(root).append(h('h1', {}, 'حسابي'),
    h('div', {class: 'card'}, h('b', {}, u.full_name), h('div', {class: 'muted'}, u.role_label), u.email ? h('div', {}, h('span', {class: 'num'}, u.email), ' ', u.email_verified ? badge('مؤكد', 'ok') : badge('غير مؤكد', 'warn')) : null,
      u.email && !u.email_verified ? btn('إرسال رابط تأكيد البريد', () => act(() => POST('/api/account/email/resend'), 'أُرسل الرابط'), 'sm') : '',
      h('div', {class: 'row', style: 'margin-top:8px'}, u.role !== 'employee' ? btn('تعديل الاسم/الهاتف', () => openForm('بياناتي', [{name: 'full_name', label: 'الاسم', value: u.full_name}, {name: 'phone', label: 'الهاتف', value: u.phone}], async v => { await PATCH('/api/account/profile', v); const me = await GET('/api/me'); state.user = me.user; PAGES.account.render(root); }), 'sm') : '',
        btn('تغيير كلمة المرور', () => openForm('تغيير كلمة المرور', [{name: 'current_password', label: 'الحالية', type: 'password', required: true}, {name: 'new_password', label: 'الجديدة (' + pwRule() + ')', type: 'password', required: true}], async v => { await POST('/api/account/password', v); toast('تم. أُنهيت الجلسات الأخرى.', 'ok'); }), 'sm'),
        u.email ? btn('تغيير البريد', () => openForm('تغيير البريد', [{name: 'current_password', label: 'كلمة المرور', type: 'password', required: true}, {name: 'new_email', label: 'البريد الجديد', type: 'email', required: true}], async v => { const r = await POST('/api/account/email/request', v); toast(r.message, 'ok'); }), 'sm') : '')),
    h('div', {class: 'card'}, h('h3', {}, 'الأجهزة والجلسات النشطة'), table([{t: 'آخر نشاط', f: r => fdt(r.last_seen)}, {t: 'IP', f: r => h('span', {class: 'num'}, r.ip || '')}, {t: 'الجهاز', f: r => h('span', {class: 'small'}, (r.user_agent || '').slice(0, 40))}, {t: '', f: r => r.current ? badge('هذا الجهاز', 'ok') : btn('إنهاء', async () => { await act(() => DEL('/api/account/sessions/' + r.id)); PAGES.account.render(root); }, 'sm')}], ses),
      btn('تسجيل الخروج من الأجهزة الأخرى', async () => { await act(() => POST('/api/account/sessions/revoke-others'), 'تم'); PAGES.account.render(root); }, 'block')),
    btn('تسجيل الخروج', async () => { await POST('/api/logout'); state.user = null; state.csrf = null; location.hash = '#/login'; route(); }, 'bad block'));
}});

/* ---------------- system maintenance ---------------- */
page('maintenance', {title: 'صيانة النظام', icon: '🧰', perm: ['maintenance', 'view'], async render(root) {
  const d = await GET('/api/maintenance/diagnostics'), em = (await GET('/api/maintenance/emails')).emails;
  clear(root).append(h('h1', {}, 'صيانة النظام'), h('div', {class: 'grid'}, stat('حجم القاعدة', d.db_size_mb + ' MB'), stat('سلامة القاعدة', d.integrity === 'ok' ? 'سليمة' : d.integrity), stat('البريد (SMTP)', d.smtp_configured ? 'مضبوط' : 'غير مضبوط'), stat('الإصدار', d.version)),
    !d.smtp_configured ? h('div', {class: 'note'}, 'البريد غير مضبوط: لن تصل رسائل التحقق واستعادة كلمة المرور. اضبط SMTP_HOST و SMTP_USER و SMTP_PASS على الخادم.') : '',
    h('div', {class: 'card'}, h('h3', {}, 'النسخ الاحتياطي'), h('p', {class: 'small muted'}, 'تُؤخذ نسخة تلقائية يومياً (آخر 14 نسخة). كل نسخة تُفحص عند إنشائها.'), can('maintenance', 'manage') ? btn('إنشاء نسخة الآن', async () => { const r = await act(() => POST('/api/maintenance/backup'), 'تمت النسخة'); if (r) PAGES.maintenance.render(root); }, 'pri block') : '',
      table([{t: 'الملف', f: r => h('span', {class: 'num'}, r)}, {t: '', f: r => can('maintenance', 'manage') ? btn('تنزيل', () => download('/api/maintenance/backup/' + r), 'sm') : ''}], d.backups.slice().reverse().map(x => x), 'لا توجد نسخ')),
    h('div', {class: 'card'}, h('h3', {}, 'آخر رسائل البريد'), table([{t: 'الوقت', f: r => fdt(r.created_at)}, {t: 'إلى', k: 'to_addr'}, {t: 'الموضوع', k: 'subject'}, {t: 'الحالة', f: r => badge(r.status, r.status === 'sent' ? 'ok' : 'bad')}, {t: 'خطأ', k: 'error'}], em)),
    btn('عرض سجل التطبيق', async () => { const l = (await GET('/api/maintenance/logs')).lines; modal('سجل التطبيق', h('pre', {class: 'small num', style: 'white-space:pre-wrap'}, l.join('\n') || 'فارغ')); }, 'block'));
}});

/* ---------------- platform (SaaS) ---------------- */
const PLAN_L = {trial: 'تجريبية', mini: 'Mini (10)', start: 'Start (20)', business: 'Business (35)', pro: 'Pro (60)', custom: 'مخصصة'};
const CUSTOMER_FEATURES = {
  dashboard: 'الرئيسية ولوحة التحكم', sessions: 'الطاولات وجلسات اللعب', devices: 'الأجهزة',
  pos: 'الكاشير والطلبات', checkout: 'قبض المبالغ والمحاسبة', kitchen: 'المطبخ والبار',
  bookings: 'الحجوزات', tournaments: 'البطولات', customers: 'الزبائن والعملاء',
  marketing: 'التسويق', products: 'المنتجات والألعاب', inventory: 'المخزون',
  purchasing: 'المشتريات', suppliers: 'الموردون', employees: 'الموظفون',
  attendance: 'الحضور والانصراف', shifts: 'الدوام ومشتريات الدخل', payroll: 'الرواتب',
  performance: 'أداء الموظفين', expenses: 'المصاريف', cashboxes: 'الخزائن النقدية',
  assets: 'الأصول والصيانة', reports: 'التقارير', imports: 'استيراد البيانات',
  offers: 'العروض', printers: 'الطابعات', assistant: 'المساعد الذكي',
  users: 'المستخدمون والصلاحيات', audit: 'سجل التدقيق', settings: 'الإعدادات',
  branches: 'الفروع', license: 'الترخيص', maintenance: 'صيانة النظام'
};
page('platform', {title: 'الزبائن', icon: '👥', perm: null, platform: true, async render(root) {
  const t = (await GET('/api/platform/tenants')).tenants.filter(x => x.id !== state.user.tenant_id);
  clear(root).append(h('div', {class: 'row sb'}, h('h1', {}, 'الزبائن'), btn('+ صالة', () => openForm('صالة جديدة', [{name: 'name', label: 'الاسم', required: true}, {name: 'slug', label: 'الرمز (لاتيني)', required: true}, {name: 'owner_name', label: 'اسم المالك', required: true}, {name: 'owner_email', label: 'بريد المالك', type: 'email', required: true}, sel('plan', 'الباقة', Object.entries(PLAN_L)), {name: 'max_devices', label: 'حد الأجهزة (للباقة المخصصة فقط، 0 = بلا حد)', type: 'number'}],
    async v => { const r = await POST('/api/platform/tenants', v); if (r.setup_link) modal('رابط تفعيل المالك', h('div', {class: 'num small', style: 'word-break:break-all'}, r.setup_link)); PAGES.platform.render(root); }), 'sm pri')),
    h('div', {class: 'note small'}, 'هذا القسم خاص بحساب مطوّر النظام. كل زبون يحصل على صالة وحساب وبيانات مستقلة، وتُحدد مميزات نسخته من هنا.'),
    h('div', {class: 'card'}, table([{t: 'الصالة', k: 'name'}, {t: 'الرمز', k: 'slug'}, {t: 'الباقة', f: r => `${PLAN_L[r.plan] || r.plan} • ${r.max_devices ? r.max_devices + ' جهاز' : 'بلا حد'}`}, {t: 'الأجهزة', f: r => `${r.devices}${r.max_devices ? ' / ' + r.max_devices : ''}`}, {t: 'مستخدمون', k: 'users'}, {t: 'الحالة', f: r => badge(r.status === 'active' ? 'فعّالة' : 'موقوفة', r.status === 'active' ? 'ok' : 'bad')},
      {t: '', f: r => h('div', {class: 'row', style: 'flex-wrap:wrap'},
        btn('تسليم النسخة', async () => {
          const delivery = await act(() => POST('/api/platform/tenants/' + r.id + '/delivery'));
          if (!delivery) return;
          const loginUrl = window.location.origin + delivery.login_path;
          modal('تسليم نسخة ' + delivery.tenant_name,
            h('div', {},
              h('p', {}, 'أرسل هذه البيانات إلى الزبون حتى يستلم نسخته ويدخل بحسابه الخاص.'),
              h('div', {class: 'note'}, 'اسم المالك: ' + delivery.owner_name,
                h('br'), 'بريد الدخول: ' + delivery.owner_email,
                h('br'), 'رابط الدخول: ', h('span', {class: 'num small', dir: 'ltr', style: 'word-break:break-all'}, loginUrl)),
              h('div', {class: 'note'}, delivery.email_sent
                ? 'تم إرسال رابط تعيين كلمة المرور إلى بريد الزبون، وتكدر أيضاً تنسخه وتسلمه إله مباشرة.'
                : 'تعذر إرسال البريد تلقائياً؛ انسخ رابط تعيين كلمة المرور وسلمه للزبون مباشرة.'),
              h('p', {class: 'small muted'}, 'رابط تعيين كلمة المرور صالح 72 ساعة ويُستخدم مرة واحدة. لا تشارك هذا الرابط إلا مع مالك الصالة.'),
              h('div', {class: 'row', style: 'flex-wrap:wrap'},
                btn('نسخ رابط الدخول', () => copyText(loginUrl, 'تم نسخ رابط الدخول'), 'sm'),
                btn('نسخ رابط تعيين كلمة المرور', () => copyText(delivery.setup_link, 'تم نسخ رابط التعيين'), 'sm pri'))));
        }, 'sm pri'),
        btn('🔑 الترخيص', async () => {
          const info = await act(() => GET('/api/platform/tenants/' + r.id + '/license'));
          if (!info) return;
          const lic = info.license;
          const stateText = !lic ? 'لم يصدر ترخيص بعد' : lic.status === 'active' ? 'مفعّل على جهاز واحد' :
            lic.status === 'pending' ? (lic.generation ? 'بانتظار تفعيل الجهاز' : 'بانتظار إصدار الكود') :
            lic.status === 'suspended' ? 'الترخيص موقوف' : 'غير مفعّل';
          const history = h('div', {class: 'small muted'}, info.codes.length
            ? info.codes.map(c => 'إصدار ' + c.generation + ' • ' + c.issued_at + ' • ' + (c.consumed_at ? 'استُخدم' : c.revoked_at ? 'ملغي' : 'غير مستخدم') + ' • …' + c.code_hint).join('\\n')
            : 'لا توجد أكواد سابقة');
          const issueBtn = btn(lic && lic.active_device_id ? 'استبدال الجهاز وإصدار كود جديد' :
            lic && lic.status === 'pending' && lic.generation > 0 ? 'إعادة إصدار كود التفعيل' : 'إصدار كود تفعيل', async () => {
            if (lic && lic.active_device_id && !confirm('سيُلغى ارتباط الجهاز الحالي عند تنفيذ الاستبدال. هل تريد المتابعة؟')) return;
            if (lic && lic.status === 'pending' && lic.generation > 0 && !confirm('سيُلغى كود التفعيل السابق ويصبح غير صالح. هل تريد إصدار كود بديل؟')) return;
            const issued = await act(() => POST('/api/platform/tenants/' + r.id + '/license/issue', {replace_device: !!(lic && lic.active_device_id)}));
            if (!issued) return;
            modal('كود تفعيل ' + r.name, h('div', {},
              h('p', {}, 'الإصدار رقم ' + issued.generation + '. احفظ الكود وسلمه لمالك الصالة. يظهر كاملاً الآن فقط.'),
              h('div', {class: 'num', dir: 'ltr', style: 'word-break:break-all;padding:14px;background:var(--panel);border-radius:10px'}, issued.activation_code),
              btn('نسخ كود التفعيل', () => copyText(issued.activation_code, 'تم نسخ كود التفعيل'), 'pri block'),
              h('p', {class: 'small muted'}, 'الكود يُستخدم مرة واحدة. على الكمبيوتر شغّل IVAR Device Helper، وعلى iPad افتح النسخة من تطبيق IVAR Device. عند إصدار كود استبدال يتوقف الجهاز السابق فوراً، وتبقى بيانات الصالة نفسها محفوظة.')));
            PAGES.platform.render(root);
          }, 'pri block');
          const controls = h('div', {class: 'card'}, h('h3', {}, 'ترخيص ' + r.name),
            h('p', {}, 'الحالة: ', badge(stateText, lic && lic.status === 'active' ? 'ok' : 'warn')),
            h('p', {class: 'small muted'}, 'عدد الأجهزة المسموحة: جهاز واحد فقط. البيانات تبقى محفوظة في قاعدة بيانات الصالة.'),
            lic && lic.active_device_label ? h('p', {class: 'small'}, 'الجهاز المرتبط: ' + lic.active_device_label) : null,
            lic && lic.activated_at ? h('p', {class: 'small muted'}, 'تاريخ التفعيل: ' + lic.activated_at) : null,
            history, lic && lic.status !== 'suspended' ? issueBtn : null,
            lic && (lic.status === 'active' || (lic.status === 'pending' && lic.generation > 0)) ? btn('إيقاف الترخيص', async () => { if (await act(() => POST('/api/platform/tenants/' + r.id + '/license/suspend'), 'تم إيقاف الترخيص')) PAGES.platform.render(root); }, 'bad block') : null,
            lic && lic.status === 'suspended' ? btn('إعادة تفعيل الترخيص', async () => { if (await act(() => POST('/api/platform/tenants/' + r.id + '/license/restore'), 'تمت إعادة التفعيل')) PAGES.platform.render(root); }, 'pri block') : null);
          modal('إدارة ترخيص الزبون', controls);
        }, 'sm'),
        btn('معاينة النسخة', async () => {
          const tab = window.open('about:blank', '_blank');
          if (!tab) return toast('اسمح بفتح نافذة جديدة لمعاينة النسخة', 'err');
          const preview = await act(() => POST('/api/platform/tenants/' + r.id + '/preview'));
          if (preview) tab.location.href = window.location.origin + preview.preview_url; else tab.close();
        }, 'sm'),
        btn('الباقة', () => openForm('باقة ' + r.name, [{name: 'plan', label: 'الباقة', type: 'select', options: Object.entries(PLAN_L), value: r.plan}, {name: 'max_devices', label: 'حد الأجهزة (للباقة المخصصة، 0 = بلا حد)', type: 'number', value: r.max_devices}],
        async v => { const o = {plan: v.plan}; if (v.plan === 'custom') o.max_devices = v.max_devices ?? 0; await PATCH('/api/platform/tenants/' + r.id, o); toast('تم تحديث الباقة', 'ok'); PAGES.platform.render(root); }), 'sm'), btn('إدارة المميزات', () => openForm('مميزات نسخة ' + r.name + ' — أزل علامة الصح لإخفاء الميزة', Object.entries(CUSTOMER_FEATURES).map(([k,label]) => ({name:k,label,type:'checkbox',value:!(r.features && r.features[k] === false)})), async v => { await PUT('/api/platform/tenants/' + r.id + '/features', {features:v}); toast('تم تحديث مميزات نسخة الزبون','ok'); PAGES.platform.render(root); }), 'sm'), btn(r.status === 'active' ? 'إيقاف' : 'تفعيل', () => confirmBox(r.status === 'active' ? 'إيقاف الصالة؟ سيُخرج كل مستخدميها فوراً.' : 'إعادة التفعيل؟', async () => { await act(() => POST(`/api/platform/tenants/${r.id}/${r.status === 'active' ? 'suspend' : 'activate'}`)); PAGES.platform.render(root); }), 'sm'))}], t)));
}});

page('licenses', {title: 'تراخيص الزبائن', icon: '🔐', perm: null, platform: true, async render(root) {
  const data = await GET('/api/platform/licenses');
  const reload = () => PAGES.licenses.render(root);
  const statusText = (s, generation) => s === 'pending' && !generation ? 'بانتظار إصدار الكود' :
    ({unissued: 'لم يصدر', pending: 'بانتظار التفعيل', active: 'مفعّل', suspended: 'موقوف'})[s] || 'لم يصدر';
  const statusTone = s => s === 'active' ? 'ok' : s === 'suspended' ? 'bad' : 'warn';
  const issueCode = async r => {
    if (r.tenant_status !== 'active') return toast('فعّل نسخة الزبون أولاً قبل إصدار كود الترخيص', 'err');
    if (r.license_status === 'suspended') return toast('أعد تفعيل الترخيص الموقوف أولاً', 'err');
    if (r.active_device_id && !confirm('سيُلغى ارتباط الجهاز الحالي فوراً. بيانات الصالة تبقى محفوظة. هل تريد استبدال الجهاز؟')) return;
    if (r.license_status === 'pending' && r.generation > 0 && !confirm('سيُلغى كود التفعيل السابق ويصبح غير صالح. هل تريد إصدار كود بديل؟')) return;
    const issued = await act(() => POST('/api/platform/tenants/' + r.id + '/license/issue', {replace_device: !!r.active_device_id}));
    if (!issued) return;
    modal('كود تفعيل ' + r.name, h('div', {},
      h('p', {}, 'الإصدار رقم ' + issued.generation + '. احفظ الكود وسلمه لمالك الصالة. يظهر كاملاً الآن فقط.'),
      h('div', {class: 'num', dir: 'ltr', style: 'word-break:break-all;padding:14px;background:var(--panel);border-radius:10px'}, issued.activation_code),
      btn('نسخ كود التفعيل', () => copyText(issued.activation_code, 'تم نسخ كود التفعيل'), 'pri block'),
      h('p', {class: 'small muted'}, 'الكود يُستخدم مرة واحدة. تغيير الجهاز يلغي الجهاز السابق فوراً، ولا يحذف أي بيانات من الصالة.')));
    reload();
  };
  const changeStatus = async (r, action) => {
    const label = action === 'suspend' ? 'إيقاف الترخيص' : 'إعادة تفعيل الترخيص';
    if (await act(() => POST('/api/platform/tenants/' + r.id + '/license/' + action), label + ' تم')) reload();
  };
  clear(root).append(
    h('div', {class: 'row sb'}, h('h1', {}, 'تراخيص الزبائن'), btn('↻ تحديث', reload, 'sm')),
    h('div', {class: 'note small'}, 'من هنا تصدر كوداً مستقلاً لكل زبون. كل كود يُستخدم مرة واحدة ويربط الصالة بجهاز واحد. عند الاستبدال يتوقف الجهاز القديم وتبقى قاعدة بيانات الصالة كما هي.'),
    h('div', {class: 'card'}, table([
      {t: 'الصالة', k: 'name'},
      {t: 'حالة النسخة', f: r => badge(r.tenant_status === 'active' ? 'فعّالة' : 'موقوفة', r.tenant_status === 'active' ? 'ok' : 'bad')},
      {t: 'الترخيص', f: r => badge(statusText(r.license_status, r.generation), statusTone(r.license_status))},
      {t: 'الإصدار', f: r => r.generation || 0},
      {t: 'الجهاز المرتبط', f: r => r.active_device_label || '—'},
      {t: 'آخر اتصال', f: r => r.last_seen_at || '—'},
      {t: '', f: r => h('div', {class: 'row', style: 'flex-wrap:wrap'},
        r.license_status === 'suspended'
          ? btn('إعادة التفعيل', () => changeStatus(r, 'restore'), 'sm pri')
          : ['pending', 'active'].includes(r.license_status)
            ? btn('إيقاف الترخيص', () => changeStatus(r, 'suspend'), 'sm')
            : null,
        r.license_status !== 'suspended' && r.tenant_status === 'active'
          ? btn(r.active_device_id ? 'استبدال الجهاز' : r.license_status === 'pending' && r.generation > 0 ? 'إعادة إصدار الكود' : 'إصدار كود', () => issueCode(r), 'sm pri')
          : null
      )}
    ], data.licenses, 'ماكو زبائن مسجلين بعد'))
  );
}});

/* ---------------- public QR menu (no login) ---------------- */
async function screenMenu(root, lounge) {
  let data; try { data = await GET('/api/public/menu?lounge=' + encodeURIComponent(lounge || 'main')); } catch (e) { return clear(root).append(authShell('القائمة غير متاحة')); }
  const cart = {}, list = h('div', {}), tot = h('b', {}, '0');
  const table = h('input', {placeholder: 'رقم الجهاز/الطاولة'}), nm = h('input', {placeholder: 'اسمك (اختياري)'});
  const cats = {}; data.products.forEach(p => (cats[p.category || 'أخرى'] = cats[p.category || 'أخرى'] || []).push(p));
  function sum() { tot.textContent = money(data.products.reduce((s, p) => s + (cart[p.id] || 0) * p.price, 0)); }
  Object.entries(cats).forEach(([c, ps]) => { list.append(h('h2', {}, c)); ps.forEach(p => { const q = h('b', {class: 'num'}, '0'); list.append(h('div', {class: 'card row sb'}, h('div', {}, h('b', {}, p.name), h('div', {class: 'muted small'}, money(p.price))),
    h('div', {class: 'row'}, btn('−', () => { cart[p.id] = Math.max(0, (cart[p.id] || 0) - 1); q.textContent = cart[p.id]; sum(); }, 'sm'), q, btn('+', () => { cart[p.id] = (cart[p.id] || 0) + 1; q.textContent = cart[p.id]; sum(); }, 'sm')))); }); });
  clear(root).append(h('div', {class: 'center', style: 'margin:3vh auto'}, h('div', {class: 'logo'}, data.lounge), h('p', {class: 'muted', style: 'text-align:center'}, 'اختر طلبك وسيراجعه الموظف'), list, table, nm,
    h('div', {class: 'row sb', style: 'margin:10px 0'}, h('span', {}, 'الإجمالي'), tot), btn('إرسال الطلب', async () => {
      const items = Object.entries(cart).filter(([, q]) => q > 0).map(([id, q]) => ({product_id: Number(id), qty: q}));
      if (!items.length) return toast('اختر منتجاً أولاً', 'err');
      const r = await act(() => POST('/api/public/order', {lounge: lounge || 'main', table: table.value, name: nm.value, items})); if (r) { clear(root).append(authShell('تم الإرسال', h('div', {class: 'card'}, h('p', {}, r.message), h('p', {}, 'رقم طلبك: ', h('b', {class: 'num'}, r.number))))); }
    }, 'pri block')));
}
