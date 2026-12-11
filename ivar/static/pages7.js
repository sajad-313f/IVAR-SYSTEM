'use strict';
/* v7 — activation (license) page for the owner. The activation screen itself (for a copy that is not activated yet) lives in ui.js. */

page('license', {title: 'الترخيص', icon: '🔑', perm: ['license', 'view'], async render(root) {
  const s = await GET('/api/license/status');
  clear(root);
  if (s.platform_owner) return root.append(h('div', {class: 'card'},
    h('div', {class: 'row'}, h('h3', {style: 'margin:0;flex:1'}, 'نظام المالك والمطوّر'), badge('صلاحيات كاملة', 'ok')),
    h('p', {class: 'muted'}, 'هذه هي النسخة الرئيسية الخاصة بمالك النظام. لا تُعامل كنسخة زبون، ولا ترتبط برمز تفعيل خاص بجهاز، ولا تحتاج إلى نقل أو تبديل جهاز.'),
    h('dl', {class: 'lic-kv'}, h('dt', {}, 'اسم النظام'), h('dd', {}, s.brand || 'IVAR GAMING'),
      h('dt', {}, 'نوع النسخة'), h('dd', {}, 'النسخة الرئيسية للمالك'),
      h('dt', {}, 'حالة النظام'), h('dd', {}, 'غير خاضع لترخيص نسخ الزبائن')),
    h('div', {class: 'note'}, 'تبقى جميع صلاحيات المالك والمطوّر والمميزات الحالية محفوظة. إعدادات تفعيل ونقل الأجهزة تظهر داخل نسخة الزبون فقط.')));
  if (!s.enforced) return root.append(s.suspended
    ? h('div', {class: 'card'}, h('h3', {}, 'أكواد التفعيل موقوفة مؤقتاً'), h('p', {class: 'muted'}, 'النظام يعمل الآن بدون كود تفعيل على كل الأجهزة. الميزة ما انحذفت وتنرجع لاحقاً بقرار منك.'))
    : h('div', {class: 'card'}, h('h3', {}, 'نسخة تطوير / تجربة'), h('p', {class: 'muted'}, 'هذي النسخة غير مقفلة بكود تفعيل. النسخ المبيعة للزبائن تُقفل وتحتاج كوداً يصدره مزوّد النظام.')));
  const kv = (k, v) => v ? [h('dt', {}, k), h('dd', {}, v)] : null;
  const updateBox = () => {
    const code = h('textarea', {rows: 3, dir: 'ltr', placeholder: 'IVAR1.…', autocapitalize: 'off', spellcheck: 'false', style: 'width:100%'});
    return h('div', {}, code, h('div', {class: 'row', style: 'margin-top:10px'},
      btn('تطبيق الكود', () => act(async () => {
        const r = await POST('/api/license/activate', {code: code.value});
        toast(r.message, 'ok'); setTimeout(() => location.reload(), 1200);
      }), 'pri')));
  };
  const when = t => t ? ftime(new Date(t)) + ' ' + fdate(new Date(t)) : '';
  const checkTxt = !s.online_check ? 'غير مفعّل (الكود ما يحمل عنوان سيرفر)' : (s.last_check_at ? `${{ok: 'سليم', offline: 'تعذّر الاتصال (النظام يستمر بالعمل)', replaced: 'استُبدل', revoked: 'أُلغي'}[s.last_check_status] || s.last_check_status} — ${when(s.last_check_at)}` : 'لم يُفحص بعد');
  root.append(h('div', {class: 'card'},
    h('div', {class: 'row'}, h('h3', {style: 'margin:0;flex:1'}, 'ترخيص هذه النسخة'), badge('مفعّلة', 'ok')),
    h('dl', {class: 'lic-kv'}, kv('اسم الصالة', s.venue), kv('اسم المالك', s.owner), kv('رقم الترخيص', s.lid), kv('الإصدار', s.gen ? String(s.gen) : ''), kv('اسم النظام', s.brand), kv('المميزات', s.features ? s.features.length + ' ميزة' : 'كل المميزات'), kv('رقم التحديث', s.rev ? String(s.rev) : ''), kv('تاريخ التفعيل', when(s.activated_at)),
      h('dt', {}, 'رمز هذا الجهاز'), h('dd', {class: 'num', dir: 'ltr'}, s.device_code), h('dt', {}, 'الفحص المباشر'), h('dd', {}, checkTxt)),
    h('div', {class: 'small muted', style: 'margin-top:10px'}, 'الكود أُدخل مرة واحدة ولا يُطلب ثانية. يعمل على هذا الجهاز فقط، وللصالة والمالك المذكورين.'),
    h('div', {class: 'row', style: 'margin-top:12px'},
      btn('نسخ رمز الجهاز', () => copyText(s.device_code, 'تم نسخ رمز الجهاز'), 'sm'),
      s.online_check ? btn('فحص الآن', () => act(async () => { await POST('/api/license/check'); PAGES.license.render(root); }, 'تم الفحص'), 'sm') : null)),
    h('div', {class: 'card'}, h('h3', {}, 'تحديث الميزات بكود'),
      h('p', {class: 'muted'}, 'إذا أضاف لك مزوّد النظام ميزة جديدة، يرسل لك «كود تحديث». الصقه هنا واضغط «تطبيق». بياناتك ما تتأثر، والجهاز نفسه.'),
      updateBox()),
    h('div', {class: 'card'}, h('h3', {}, 'نقل النظام لجهاز آخر'),
      h('p', {class: 'muted'}, 'تريد تشغّل النظام على جهاز ثاني؟ اضغط «نقل»: يتلغى التفعيل على هذا الجهاز نهائياً. بعدها تأخذ «رمز النقل» وتبعثه لمزوّد النظام مع رمز الجهاز الجديد، ويعطيك كود جديد للجهاز الجديد.'),
      h('div', {class: 'note'}, 'انتبه: بعد النقل يتقفل النظام هنا ولا يرجع يشتغل إلا بكود جديد. خذ نسخة احتياطية من البيانات أولاً (صفحة الصيانة).'),
      btn('نقل النظام لجهاز آخر…', () => openForm('نقل النظام لجهاز آخر', [{name: 'password', label: 'كلمة مرورك للتأكيد', type: 'password', required: true}, {name: 'confirm', label: 'اكتب كلمة: نقل', required: true}],
        async v => { const r = await POST('/api/license/release', v); clear(root).append(h('div', {class: 'card'}, h('h3', {}, 'تم إلغاء التفعيل على هذا الجهاز'), h('p', {}, r.message), h('div', {class: 'relcode num', id: 'relCode', dir: 'ltr'}, r.release_code),
          h('div', {class: 'row'}, btn('نسخ رمز النقل', () => copyText(r.release_code), 'pri'), btn('تم', () => location.reload(), 'sm')))); }, 'نقل نهائي'), 'bad')));
}});
