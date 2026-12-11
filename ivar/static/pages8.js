'use strict';
/* v8 — «لوحة التحكم»: a section for the developer only (never shown on a customer's copy).
   Mail center: the Gmail that sends invitations, the welcome email, announcements, private messages, the developer's own notifications. */

const MAIL_KIND = {invite: 'دعوة تسليم', welcome: 'ترحيب', announce: 'إعلان', private: 'رسالة خاصة', test: 'تجريبية', owner_notify: 'إشعار لك', reset: 'استعادة كلمة المرور', verify: 'تأكيد البريد'};
const MAIL_STATUS = {sent: ['أُرسلت', 'ok'], unsent: ['البريد غير مضبوط', 'bad'], failed: ['فشلت', 'bad'], queued: ['قيد الإرسال', 'warn']};

page('control', {title: 'لوحة التحكم', icon: '🎛️', perm: null, platform: true, async render(root) {
  const m = await GET('/api/platform/control/mail');
  const lab = (text, el, hint) => h('div', {style: 'margin-bottom:10px'}, h('label', {}, text), el, hint ? h('div', {class: 'small muted'}, hint) : null);
  const input = (attrs = {}) => h('input', Object.assign({type: 'text', autocomplete: 'off'}, attrs));
  const area = (rows, value, attrs = {}) => h('textarea', Object.assign({rows, style: 'width:100%'}, attrs), value || '');
  const reload = () => PAGES.control.render(root);
  const result = r => toast(r.message, r.sent ? 'ok' : 'err');

  // ---- 1) the Gmail that sends everything
  const fromEnv = m.source === 'env';
  const gmailForm = () => openForm('ربط بريد Gmail', [
    {name: 'user', label: 'بريد Gmail المخصص للنظام', type: 'email', required: true, value: m.source === 'panel' ? m.account : ''},
    {name: 'password', label: 'كلمة مرور التطبيق (App Password)', type: 'password', required: !(m.source === 'panel' && m.has_password),
      hint: 'مو كلمة مرور الإيميل. هي 16 حرف تسوّيها من حساب Google (الخطوات تحت). اتركها فارغة إذا ما تريد تغييرها.'},
    {name: 'port', label: 'طريقة الاتصال', type: 'select', options: [['587', '587 (الأساسية)'], ['465', '465 (إذا 587 ما اشتغلت)']], value: String(m.port || 587)},
    {name: 'company', label: 'اسم المرسل الظاهر على الرسائل', value: m.company}],
  async v => { await PUT('/api/platform/control/mail', v); toast('تم حفظ إعداد البريد. جرّب «رسالة تجريبية»', 'ok'); reload(); });
  const testForm = () => openForm('رسالة تجريبية', [
    {name: 'to', label: 'ابعثها إلى', type: 'email', required: true, value: m.notify_email || (m.source === 'panel' ? m.account : '')},
    {name: 'which', label: 'نوع الرسالة', type: 'select', options: [['plain', 'رسالة بسيطة'], ['welcome', 'نموذج رسالة الترحيب']], value: 'plain'}],
  async (v, mod) => { const r = await POST('/api/platform/control/mail/test', v); result(r); reload(); }, 'إرسال');
  const steps = h('ol', {class: 'small', style: 'line-height:2;margin:6px 18px 0 0'},
    h('li', {}, 'سوّي حساب Gmail جديد مخصص للنظام (غير حسابك الشخصي).'),
    h('li', {}, 'من حساب Google ← الأمان ← فعّل «التحقق بخطوتين».'),
    h('li', {}, 'من نفس الصفحة افتح «كلمات مرور التطبيقات» (App passwords) وسوّي وحدة باسم IVAR.'),
    h('li', {}, 'Google تعطيك 16 حرف. اكتبها هنا بنفسك في «ربط Gmail». لا ترسلها لأي أحد.'));
  const mailCard = h('div', {class: 'card'},
    h('div', {class: 'row'}, h('h3', {style: 'margin:0;flex:1'}, 'بريد الإرسال (Gmail)'), m.configured ? badge('مربوط', 'ok') : badge('غير مربوط', 'bad')),
    m.configured
      ? h('p', {}, 'يُرسل منه كل شي للزبائن: ', h('b', {dir: 'ltr', class: 'num'}, m.account || '—'))
      : h('p', {class: 'muted'}, 'ما مربوط بريد بعد. بدونه ما توصل أي رسالة للزبائن (دعوة التسليم ولا الترحيب).'),
    fromEnv ? h('div', {class: 'note small'}, 'الإعداد الحالي جاي من إعدادات الخادم (SMTP_HOST) وهو يتقدّم على هذي الصفحة.') : null,
    h('div', {class: 'row', style: 'flex-wrap:wrap'},
      btn(m.source === 'panel' ? 'تعديل Gmail' : 'ربط Gmail', gmailForm, 'sm pri'),
      m.configured ? btn('رسالة تجريبية', testForm, 'sm') : null,
      m.source === 'panel' ? btn('حذف الربط', () => confirmBox('يُحذف بريد Gmail وكلمة مرور التطبيق من هذا الخادم، وتتوقف الرسائل.', async () => { await act(() => DEL('/api/platform/control/mail/credentials'), 'تم حذف الربط'); reload(); }, 'حذف'), 'sm bad') : null),
    h('details', {style: 'margin-top:12px'}, h('summary', {}, 'كيف أطلع كلمة مرور التطبيق؟'), steps),
    h('p', {class: 'small muted', style: 'margin-top:10px'}, 'كلمة المرور تنحفظ بملف خاص بالخادم فقط (خارج GitHub وخارج النسخ الاحتياطية) ولا تُعرض مرة ثانية.'));

  // ---- 2) welcome email
  const welcomeOn = h('input', {type: 'checkbox', checked: !!m.welcome_enabled, style: 'width:24px;min-height:24px'});
  const welcomeText = area(5, m.welcome_text);
  const saveWelcome = () => act(async () => { await PUT('/api/platform/control/mail', {welcome_enabled: welcomeOn.checked, welcome_text: welcomeText.value}); }, 'تم حفظ الترحيب');
  const welcomeCard = h('div', {class: 'card'}, h('h3', {}, 'رسالة الترحيب'),
    h('p', {class: 'muted'}, 'لمن الزبون يسوّي كلمة المرور من رابط التسليم، توصله هذي الرسالة تلقائياً مع زر يفتح النظام ويدخل بحسابه. كلمة المرور ما تنكتب بالرسالة أبداً.'),
    h('label', {class: 'row', style: 'gap:10px'}, welcomeOn, h('span', {}, 'أرسل الترحيب تلقائياً')),
    lab('نص الترحيب', welcomeText, 'تكدر تستخدم: {name} اسم المالك، {lounge} اسم الصالة، {system} اسم النظام.'),
    h('div', {class: 'row', style: 'flex-wrap:wrap'},
      btn('حفظ', saveWelcome, 'sm pri'),
      btn('رجوع للنص الأساسي', () => { welcomeText.value = m.default_welcome; }, 'sm'),
      m.configured ? btn('أرسل لي نموذج', async () => { await saveWelcome(); const to = m.notify_email || m.account; const r = await act(() => POST('/api/platform/control/mail/test', {to, which: 'welcome'})); if (r) result(r); }, 'sm') : null));

  // ---- 3) the developer's own notifications
  const notifyOn = h('input', {type: 'checkbox', checked: !!m.notify_enabled, style: 'width:24px;min-height:24px'});
  const notifyMail = input({type: 'email', dir: 'ltr', value: m.notify_email, placeholder: 'your.email@example.com'});
  const notifyCard = h('div', {class: 'card'}, h('h3', {}, 'إشعاراتك أنت'),
    h('p', {class: 'muted'}, 'توصلك رسالة على بريدك الشخصي (منفصلة عن رسائل الزبائن) لمن زبون يفعّل حسابه.'),
    h('label', {class: 'row', style: 'gap:10px'}, notifyOn, h('span', {}, 'نبّهني على بريدي')),
    lab('بريدك', notifyMail),
    btn('حفظ', () => act(async () => { await PUT('/api/platform/control/mail', {notify_enabled: notifyOn.checked, notify_email: notifyMail.value.trim()}); reload(); }, 'تم حفظ الإشعارات'), 'sm pri'));

  // ---- 4) announcement to customers
  const picks = new Map(m.customers.map(c => [c.id, h('input', {type: 'checkbox', style: 'width:22px;min-height:22px'})]));
  const pickBox = h('div', {class: 'note', style: 'display:none'}, m.customers.length ? m.customers.map(c => h('label', {class: 'row', style: 'gap:10px;margin:4px 0'}, picks.get(c.id), h('span', {}, c.name + ' — ' + c.owner_name))) : 'لا زبائن بعد');
  const aud = h('select', {onchange: () => { pickBox.style.display = aud.value === 'selected' ? '' : 'none'; }}, h('option', {value: 'all'}, 'كل الزبائن الفعّالين'), h('option', {value: 'selected'}, 'زبائن أختارهم'));
  const aSubject = input({placeholder: 'عنوان الإعلان'}), aMsg = area(5, '');
  const announceCard = h('div', {class: 'card'}, h('h3', {}, 'إرسال إعلان'),
    h('p', {class: 'muted'}, 'رسالة وحدة لكل الزبائن أو لمجموعة منهم. كل زبون توصله باسمه.'),
    lab('المستلمون', aud), pickBox, lab('العنوان', aSubject), lab('النص', aMsg),
    btn('إرسال الإعلان', () => {
      const ids = [...picks].filter(([, el]) => el.checked).map(([id]) => id);
      const body = aud.value === 'selected' ? {audience: 'selected', ids} : {audience: 'all'};
      const n = aud.value === 'selected' ? ids.length : m.customers.filter(c => c.status === 'active').length;
      if (!n) return toast('ما يوجد مستلمين', 'err');
      if (aSubject.value.trim().length < 3 || aMsg.value.trim().length < 3) return toast('اكتب العنوان والنص', 'err');
      confirmBox('تُرسل هذي الرسالة إلى ' + n + ' زبون. تكمل؟', async () => {
        const r = await act(() => POST('/api/platform/control/announce', Object.assign(body, {subject: aSubject.value, message: aMsg.value})));
        if (!r) return;
        toast('أُرسلت ' + r.sent + ' من ' + r.total + (r.failed ? ' • فشلت ' + r.failed : ''), r.failed ? 'err' : 'ok');
        if (r.message) toast(r.message, 'err');
        if (!r.failed) { aSubject.value = ''; aMsg.value = ''; }
        reload();
      }, 'إرسال', false);
    }, 'sm pri'));

  // ---- 5) private message
  const who = h('select', {}, m.customers.map(c => h('option', {value: c.id}, c.name + ' — ' + c.owner_name)));
  const pSubject = input({placeholder: 'العنوان'}), pMsg = area(4, '');
  const privateCard = h('div', {class: 'card'}, h('h3', {}, 'رسالة خاصة لزبون'),
    m.customers.length ? [lab('الزبون', who), lab('العنوان', pSubject), lab('النص', pMsg),
      btn('إرسال', async () => { const r = await act(() => POST('/api/platform/control/message', {tenant_id: Number(who.value), subject: pSubject.value, message: pMsg.value})); if (r) { result(r); if (r.sent) { pSubject.value = ''; pMsg.value = ''; } reload(); } }, 'sm pri')]
      : h('p', {class: 'muted'}, 'لا زبائن بعد. سوّ صالة من قسم «الزبائن» وبعدها تكدر تراسلهم من هنا.'));

  // ---- 6) what went out
  const recent = h('div', {class: 'card'}, h('h3', {}, 'آخر الرسائل'),
    h('div', {class: 'scroll'}, table([{t: 'الوقت', f: r => fdt(r.created_at)}, {t: 'إلى', f: r => h('span', {dir: 'ltr', class: 'num small'}, r.to_addr)}, {t: 'النوع', f: r => MAIL_KIND[r.kind] || '—'}, {t: 'الحالة', f: r => { const s = MAIL_STATUS[r.status] || [r.status, '']; return badge(s[0], s[1]); }}], m.recent, 'ما أُرسلت رسائل بعد')));

  clear(root).append(h('h1', {}, 'لوحة التحكم'),
    h('div', {class: 'note small'}, 'هذا القسم خاص بحسابك أنت فقط. الزبائن ما يشوفونه أبداً، حتى بنسخهم.'),
    mailCard, welcomeCard, notifyCard, announceCard, privateCard, recent);
}});
