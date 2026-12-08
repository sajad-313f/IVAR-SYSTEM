'use strict';

/* Embedded IVAR vendor code issuer — same vendor database and signing key, served inside IVAR. */
page('code_issuer', {title: 'إصدار أكواد التفعيل للزبائن', icon: '🔑', perm: ['settings', 'configure'], async render(root) {
  clear(root).append(
    h('h1', {}, 'إصدار أكواد التفعيل للزبائن'),
    h('p', {class: 'muted'}, 'أنشئ الأكواد وأدر الزبائن والتراخيص وسجل التفعيل من هنا مباشرة، دون مغادرة IVAR GAMING.'),
    h('iframe', {
      src: '/api/vendor-console/?csrf=' + encodeURIComponent(state.csrf || ''),
      title: 'لوحة إصدار أكواد التفعيل',
      style: 'display:block;width:100%;min-height:980px;border:1px solid var(--line);border-radius:14px;background:#070b1d'
    })
  );
}});
