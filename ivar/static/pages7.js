'use strict';

/* IVAR vendor code issuing — the vendor console remains the single source of truth. */
page('code_issuer', {title: 'إصدار أكواد التفعيل للزبائن', icon: '🔑', perm: ['settings', 'configure'], async render(root) {
  const vendorUrl = 'https://organic-orbit-969px44p5r472xpvp-8800.app.github.dev/';
  clear(root).append(
    h('h1', {}, 'إصدار أكواد التفعيل للزبائن'),
    h('div', {class: 'card'},
      h('h3', {}, 'لوحة إصدار الأكواد المركزية'),
      h('p', {class: 'muted'}, 'إصدار الأكواد وإدارة الزبائن وسجل التفعيل تتم من موقع IVAR المستقل فقط. هذه الصفحة تفتح نفس اللوحة؛ لا توجد قاعدة أكواد ثانية داخل IVAR GAMING.'),
      h('div', {class: 'note'}, 'سجّل الدخول بعبارة مرور لوحة الأكواد. لا تنشئ مفتاح توقيع جديداً من هنا ولا تشارك عبارة المرور مع أي شخص.'),
      h('a', {href: vendorUrl, target: '_blank', rel: 'noopener noreferrer', class: 'btn pri block', style: 'text-decoration:none;text-align:center'}, 'فتح موقع إصدار أكواد التفعيل')
    )
  );
}});
