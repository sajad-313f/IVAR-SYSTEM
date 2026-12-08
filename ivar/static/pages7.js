'use strict';
/* v7 — activation (license) page for the owner. The activation screen itself (for a copy that is not activated yet) lives in ui.js. */

page('license', {title: 'الترخيص', icon: '🔑', perm: ['settings', 'configure'], async render(root) {
  const s = await GET('/api/license/status');
  clear(root);
  if (state.user && !state.user.is_platform_operator && ['owner', 'developer_super_admin'].includes(state.user.role)) {
    const status = await GET('/api/license/customer/status');
    const panel = h('div', {class: 'card'},
      h('h3', {}, 'ترخيص نسخة الصالة على جهاز واحد'),
      h('p', {class: 'muted'}, 'يرتبط الترخيص بمفتاح تشفيري محفوظ في مخزن النظام الآمن، ويعمل عبر متصفحات الجهاز نفسه. لا تُحذف بيانات الصالة عند استبدال الجهاز.'),
      h('p', {}, 'الحالة: ', badge(({unissued:'لم يصدر كود',pending:'بانتظار التفعيل',active:'مفعّل على هذا الجهاز',suspended:'موقوف'})[status.status] || status.status,
        status.status === 'active' ? 'ok' : 'warn')));
    if (status.status === 'pending') {
      const code = h('input', {type: 'text', dir: 'ltr', autocomplete: 'off', placeholder: 'IVG-…', style: 'width:100%'});
      const activate = btn('التحقق والتفعيل على هذا الجهاز', async () => {
        activate.disabled = true;
        try {
          let identity;
          try {
            const ir = await fetch('http://127.0.0.1:38471/v1/identity', {cache: 'no-store'});
            identity = await ir.json();
            if (!ir.ok || !identity.ok) throw new Error(identity.error || 'مساعد الجهاز غير جاهز');
          } catch (e) {
            throw new Error('لم يتم العثور على مساعد الجهاز. ثبّت وشغّل IVAR Device Helper أولاً، ثم أعد المحاولة.');
          }
          const challenge = await POST('/api/license/customer/challenge', {activation_code: code.value.trim(), public_key: identity.public_key});
          const sr = await fetch('http://127.0.0.1:38471/v1/sign', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({message:challenge.signing_message}), cache:'no-store'});
          const signed = await sr.json();
          if (!sr.ok || !signed.ok) throw new Error(signed.error || 'تعذر توقيع إثبات الجهاز');
          const result = await POST('/api/license/customer/activate', {challenge_id:challenge.challenge_id, signature:signed.signature, device_label:navigator.platform || 'Desktop'});
          toast(result.message || 'تم التفعيل', 'ok');
          PAGES.license.render(root);
        } catch (e) { fail(e); }
        finally { activate.disabled = false; }
      }, 'pri block');
      panel.append(h('label', {}, 'كود التفعيل الذي استلمته من مزوّد النظام'), code, activate,
        h('p', {class:'small muted'}, 'يتطلب تشغيل المساعد المحلي على الكمبيوتر. إذا لم يكن مثبتاً، راجع تعليمات التثبيت ضمن مستودع IVAR GAMING.'));
    } else if (status.status === 'active') {
      panel.append(h('p', {class:'small muted'}, 'الإصدار: ' + status.generation + ' — حد الأجهزة: جهاز واحد'));
    } else if (status.status === 'unissued') {
      panel.append(h('p', {class:'small muted'}, 'لم يصدر مزوّد النظام كود تفعيل لهذه النسخة بعد.'));
    } else {
      panel.append(h('p', {class:'small muted'}, 'تواصل مع مزوّد النظام لإعادة تفعيل الترخيص.'));
    }
    root.append(panel);
  } else if (state.user && state.user.is_platform_operator) {
    root.append(h('div', {class:'note'}, 'حساب إدارة المنصة: إصدار وإدارة تراخيص الزبائن يتم من قسم الزبائن. لا يُطلب ترخيص جهاز لنسختك الأساسية.'));
  }
  if (!s.enforced) return root.append(s.suspended
    ? h('div', {class: 'card'}, h('h3', {}, 'أكواد التفعيل موقوفة مؤقتاً'), h('p', {class: 'muted'}, 'النظام يعمل الآن بدون كود تفعيل على كل الأجهزة. الميزة ما انحذفت وتنرجع لاحقاً بقرار منك.'))
    : h('div', {class: 'card'}, h('h3', {}, 'نسخة تطوير / تجربة'), h('p', {class: 'muted'}, 'هذي النسخة غير مقفلة بكود تفعيل. النسخ المبيعة للزبائن تُقفل وتحتاج كوداً يصدره مزوّد النظام.')));
  const kv = (k, v) => v ? [h('dt', {}, k), h('dd', {}, v)] : null;
  const when = t => t ? ftime(new Date(t)) + ' ' + fdate(new Date(t)) : '';
  const checkTxt = !s.online_check ? 'غير مفعّل (الكود ما يحمل عنوان سيرفر)' : (s.last_check_at ? `${{ok: 'سليم', offline: 'تعذّر الاتصال (النظام يستمر بالعمل)', replaced: 'استُبدل', revoked: 'أُلغي'}[s.last_check_status] || s.last_check_status} — ${when(s.last_check_at)}` : 'لم يُفحص بعد');
  root.append(h('div', {class: 'card'},
    h('div', {class: 'row'}, h('h3', {style: 'margin:0;flex:1'}, 'ترخيص هذه النسخة'), badge('مفعّلة', 'ok')),
    h('dl', {class: 'lic-kv'}, kv('اسم الصالة', s.venue), kv('اسم المالك', s.owner), kv('رقم الترخيص', s.lid), kv('الإصدار', s.gen ? String(s.gen) : ''), kv('تاريخ التفعيل', when(s.activated_at)),
      h('dt', {}, 'رمز هذا الجهاز'), h('dd', {class: 'num', dir: 'ltr'}, s.device_code), h('dt', {}, 'الفحص المباشر'), h('dd', {}, checkTxt)),
    h('div', {class: 'small muted', style: 'margin-top:10px'}, 'الكود أُدخل مرة واحدة ولا يُطلب ثانية. يعمل على هذا الجهاز فقط، وللصالة والمالك المذكورين.'),
    h('div', {class: 'row', style: 'margin-top:12px'},
      btn('نسخ رمز الجهاز', () => copyText(s.device_code, 'تم نسخ رمز الجهاز'), 'sm'),
      s.online_check ? btn('فحص الآن', () => act(async () => { await POST('/api/license/check'); PAGES.license.render(root); }, 'تم الفحص'), 'sm') : null)),
    h('div', {class: 'card'}, h('h3', {}, 'نقل النظام لجهاز آخر'),
      h('p', {class: 'muted'}, 'تريد تشغّل النظام على جهاز ثاني؟ اضغط «نقل»: يتلغى التفعيل على هذا الجهاز نهائياً. بعدها تأخذ «رمز النقل» وتبعثه لمزوّد النظام مع رمز الجهاز الجديد، ويعطيك كود جديد للجهاز الجديد.'),
      h('div', {class: 'note'}, 'انتبه: بعد النقل يتقفل النظام هنا ولا يرجع يشتغل إلا بكود جديد. خذ نسخة احتياطية من البيانات أولاً (صفحة الصيانة).'),
      btn('نقل النظام لجهاز آخر…', () => openForm('نقل النظام لجهاز آخر', [{name: 'password', label: 'كلمة مرورك للتأكيد', type: 'password', required: true}, {name: 'confirm', label: 'اكتب كلمة: نقل', required: true}],
        async v => { const r = await POST('/api/license/release', v); clear(root).append(h('div', {class: 'card'}, h('h3', {}, 'تم إلغاء التفعيل على هذا الجهاز'), h('p', {}, r.message), h('div', {class: 'relcode num', id: 'relCode', dir: 'ltr'}, r.release_code),
          h('div', {class: 'row'}, btn('نسخ رمز النقل', () => copyText(r.release_code), 'pri'), btn('تم', () => location.reload(), 'sm')))); }, 'نقل نهائي'), 'bad')));
}});
