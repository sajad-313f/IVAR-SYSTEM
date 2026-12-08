'use strict';
/* v7 — activation (license) page for the owner. The activation screen itself (for a copy that is not activated yet) lives in ui.js. */

page('license', {title: 'الترخيص', icon: '🔑', perm: ['license', 'view'], async render(root) {
  clear(root);
  if (state.user && !state.user.is_platform_operator && ['owner', 'developer_super_admin'].includes(state.user.role)) {
    const status = await GET('/api/license/customer/status');
    const panel = h('div', {class: 'card'},
      h('h3', {}, 'ترخيص نسخة الصالة على جهاز واحد'),
      h('p', {class: 'muted'}, 'يرتبط الترخيص بمفتاح تشفيري محفوظ في مخزن النظام الآمن، ويعمل عبر متصفحات الجهاز نفسه. لا تُحذف بيانات الصالة عند استبدال الجهاز.'),
      h('p', {}, 'الحالة: ', badge(status.status === 'pending' && !status.generation ? 'بانتظار إصدار الكود' :
        ({unissued:'لم يصدر كود',pending:'بانتظار التفعيل',active:'مفعّل على هذا الجهاز',suspended:'موقوف'})[status.status] || status.status,
        status.status === 'active' ? 'ok' : 'warn')));
    if (status.status === 'pending' && status.generation > 0) {
      const code = h('input', {type: 'text', dir: 'ltr', autocomplete: 'off', placeholder: 'IVG-…', style: 'width:100%'});
      const activate = btn('التحقق والتفعيل على هذا الجهاز', async () => {
        activate.disabled = true;
        try {
          let identity;
          try { identity = await getDeviceIdentity(); }
          catch (e) { throw new Error('شغّل مساعد IVAR Device Helper على الكمبيوتر، أو افتح النظام من تطبيق IVAR Device على iPad.'); }
          const challenge = await POST('/api/license/customer/challenge', {
            activation_code: code.value.trim(), public_key: identity.public_key, algorithm: identity.algorithm || 'Ed25519'});
          const signature = await signWithDevice(challenge.signing_message);
          const result = await POST('/api/license/customer/activate', {
            challenge_id:challenge.challenge_id, signature, device_label:navigator.platform || 'Device'});
          state.deviceProofRequired = true;
          localDeviceIdentity = identity; localDeviceIdentityAt = Date.now();
          toast(result.message || 'تم التفعيل', 'ok');
          PAGES.license.render(root);
        } catch (e) { fail(e); }
        finally { activate.disabled = false; }
      }, 'pri block');
      panel.append(h('label', {}, 'كود التفعيل الذي استلمته من مزوّد النظام'), code, activate,
        h('p', {class:'small muted'}, 'على الكمبيوتر شغّل IVAR Device Helper، وعلى iPad افتح النظام من تطبيق IVAR Device الموقّع. متصفح Safari وحده لا يستطيع استخدام مفتاح Secure Enclave الخاص بالتطبيق.'));
    } else if (status.status === 'pending') {
      panel.append(h('p', {class:'small muted'}, 'تم إنشاء نسخة الصالة، وبانتظار أن يصدر مزوّد النظام كود التفعيل. لن تُفتح العمليات المحاسبية قبل تفعيل الجهاز.'));
    } else if (status.status === 'active') {
      panel.append(h('p', {class:'small muted'}, 'الإصدار: ' + status.generation + ' — حد الأجهزة: جهاز واحد'));
    } else if (status.status === 'unissued') {
      panel.append(h('p', {class:'small muted'}, 'لم يصدر مزوّد النظام كود تفعيل لهذه النسخة بعد.'));
    } else {
      panel.append(h('p', {class:'small muted'}, 'تواصل مع مزوّد النظام لإعادة تفعيل الترخيص.'));
    }
    root.append(panel);
    return; // Customer tenants use only their own tenant-scoped device license, never the legacy installation license UI.
  } else if (state.user && state.user.is_platform_operator) {
    const data = await GET('/api/platform/licenses');
    const stateLabel = (status, generation) => status === 'pending' && !generation ? 'بانتظار إصدار الكود' : ({unissued:'لم يصدر كود',pending:'بانتظار التفعيل',active:'مفعّل على جهاز واحد',suspended:'موقوف'})[status] || 'لم يصدر كود';
    const cards = data.licenses.map(r => {
      const status = r.license_status || 'unissued';
      const issue = r.tenant_status === 'active' && status !== 'suspended'
        ? btn(status === 'active' ? 'استبدال الجهاز وإصدار كود جديد' :
            status === 'pending' && r.generation > 0 ? 'إعادة إصدار كود التفعيل' : 'إصدار كود تفعيل', async () => {
            if (status === 'active' && !confirm('سيُلغى ارتباط الجهاز الحالي فوراً، ولن يعمل إلا الجهاز الجديد بعد التفعيل. هل تريد المتابعة؟')) return;
            if (status === 'pending' && r.generation > 0 && !confirm('سيُلغى كود التفعيل السابق ويصبح غير صالح. هل تريد إصدار كود بديل؟')) return;
            const issued = await act(() => POST('/api/platform/tenants/' + r.id + '/license/issue', {replace_device: status === 'active'}));
            if (!issued) return;
            modal('كود تفعيل ' + r.name, h('div', {},
              h('p', {}, 'الإصدار رقم ' + issued.generation + '. احفظ الكود وسلمه لمالك الصالة. يظهر كاملاً الآن فقط.'),
              h('div', {class:'num', dir:'ltr', style:'word-break:break-all;padding:14px;background:var(--panel);border-radius:10px'}, issued.activation_code),
              btn('نسخ كود التفعيل', () => copyText(issued.activation_code, 'تم نسخ كود التفعيل'), 'pri block'),
              h('p', {class:'small muted'}, 'الكود لمرة واحدة وعلى جهاز فعلي واحد. بيانات الصالة تبقى محفوظة عند الاستبدال.')));
            PAGES.license.render(root);
          }, 'pri block')
        : null;
      const history = btn('سجل الأكواد', async () => {
        const info = await act(() => GET('/api/platform/tenants/' + r.id + '/license'));
        if (!info) return;
        modal('سجل ترخيص ' + r.name, h('div', {},
          info.codes.length ? info.codes.map(c => h('div', {class:'small', style:'padding:8px 0;border-bottom:1px solid var(--line)'},
            'الإصدار ' + c.generation + ' • ' + c.issued_at + ' • ' +
            (c.consumed_at ? 'مستخدم' : c.revoked_at ? 'ملغي' : 'بانتظار الاستخدام') +
            ' • آخر الرمز …' + c.code_hint)) : h('p', {class:'muted'}, 'لا توجد أكواد سابقة')));
      }, 'sm');
      const suspend = (status === 'active' || (status === 'pending' && r.generation > 0))
        ? btn('إيقاف الترخيص', async () => {
            if (!confirm('سيُمنع هذا الزبون من استخدام النظام حتى إعادة التفعيل. هل تريد الإيقاف؟')) return;
            if (await act(() => POST('/api/platform/tenants/' + r.id + '/license/suspend'), 'تم إيقاف الترخيص')) PAGES.license.render(root);
          }, 'bad')
        : null;
      const restore = status === 'suspended'
        ? btn('إعادة تفعيل الترخيص', async () => {
            if (await act(() => POST('/api/platform/tenants/' + r.id + '/license/restore'), 'تمت إعادة التفعيل')) PAGES.license.render(root);
          }, 'pri')
        : null;
      return h('div', {class:'card'},
        h('div', {class:'row sb', style:'flex-wrap:wrap'},
          h('div', {}, h('h3', {style:'margin:0'}, r.name), h('div', {class:'small muted'}, r.slug)),
          badge(stateLabel(status, r.generation), status === 'active' ? 'ok' : status === 'suspended' ? 'bad' : 'warn')),
        h('p', {class:'small muted'}, 'حالة النسخة: ' + (r.tenant_status === 'active' ? 'فعّالة' : 'موقوفة') +
          ' • جيل الترخيص: ' + (r.generation || 0) +
          (r.active_device_label ? ' • الجهاز: ' + r.active_device_label : '') +
          (r.last_seen_at ? ' • آخر اتصال: ' + fdt(r.last_seen_at) : '')),
        h('div', {class:'row', style:'flex-wrap:wrap'}, issue, suspend, restore, history));
    });
    clear(root).append(
      h('div', {class:'row sb'}, h('h1', {}, 'تراخيص الزبائن'), badge('إدارة المنصة', 'ok')),
      h('div', {class:'note'}, 'من هنا تصدر كوداً مستقلاً لكل زبون، وتستبدل الجهاز أو توقف الترخيص. كل زبون يعمل على جهاز فعلي واحد، وتبقى بياناته محفوظة عند النقل. نسختك الأساسية وصلاحياتك لا تحتاج ترخيصاً.'),
      cards.length ? cards : h('div', {class:'card muted'}, 'لا توجد نسخ زبائن بعد.'));
    return;
  }
  const s = await GET('/api/license/status');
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
