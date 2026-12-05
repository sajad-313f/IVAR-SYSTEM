'use strict';
/* v4 — product photos, sections (categories), quick product form. Shift / till pages are appended below. */

/* little emoji per section name, so the chips are easy to tell apart at a glance */
function catIcon(name) {
  const n = String(name || '');
  const rules = [[/براد|بارد|مياه|ماء|ببسي|كولا/, '🧊'], [/عصير|عصائر/, '🍊'], [/أراكيل|اراكيل|ارجيلة|أركيلة|نركيل|شيشة/, '💨'], [/حلا|تحلي|كيك|حلويات|آيس|ايس/, '🍰'], [/طاقة|ريد بول|مونستر/, '⚡'], [/قهوة|شاي|ساخن|نسكافيه/, '☕'], [/سناك|وجبة|برغر|ساندويش|بيتزا/, '🍔']];
  for (const [re, ic] of rules) if (re.test(n)) return ic;
  return '🍹';
}
const prodSrc = p => (p && p.image) ? '/media/p/' + p.image : null;

/* shrink a phone photo to a small JPEG in the browser before uploading (fast on mobile data, tiny on disk) */
async function p6Resize(file, max = 640, quality = 0.82) {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = () => rej(new Error('ما قدرت أقرأ هذه الصورة، جرّب صورة ثانية')); i.src = url; });
    const k = Math.min(1, max / Math.max(img.naturalWidth, img.naturalHeight));
    const c = document.createElement('canvas'); c.width = Math.max(1, Math.round(img.naturalWidth * k)); c.height = Math.max(1, Math.round(img.naturalHeight * k));
    const x = c.getContext('2d'); x.fillStyle = '#fff'; x.fillRect(0, 0, c.width, c.height); x.drawImage(img, 0, 0, c.width, c.height);
    const blob = await new Promise(r => c.toBlob(r, 'image/jpeg', quality));
    if (!blob) throw new Error('ما قدرت أجهّز الصورة');
    return blob;
  } finally { URL.revokeObjectURL(url); }
}

/* the photo block used in product forms: shows the current photo, lets you take/choose another or remove it;
   commit(productId) uploads/removes after the product itself has been saved */
function p6PhotoBox(p) {
  let blob = null, removed = false, preview = null;
  const file = h('input', {type: 'file', accept: 'image/*', style: 'display:none', 'aria-label': 'صورة الصنف'});
  const box = h('div', {class: 'ph-box'});
  const src = () => preview || (removed ? null : prodSrc(p));
  function draw() {
    clear(box).append(h('div', {class: 'ph-prev'}, src() ? h('img', {src: src(), alt: ''}) : h('span', {}, '📷')),
      h('div', {class: 'ph-btns'}, btn(src() ? '📷 غيّر الصورة' : '📷 صوّر أو اختر صورة', () => file.click(), 'sm pri'),
        src() ? btn('حذف الصورة', () => { blob = null; if (preview) URL.revokeObjectURL(preview); preview = null; removed = true; draw(); }, 'sm') : null));
  }
  file.addEventListener('change', async () => {
    const f = file.files && file.files[0]; if (!f) return;
    try { blob = await p6Resize(f); removed = false; if (preview) URL.revokeObjectURL(preview); preview = URL.createObjectURL(blob); draw(); } catch (e) { fail(e); } finally { file.value = ''; }
  });
  draw();
  return {el: h('div', {}, h('label', {}, 'صورة الصنف (اختياري)'), box, file),
    async commit(pid) {
      if (blob) { const fd = new FormData(); fd.append('file', blob, 'photo.jpg'); await POST(`/api/products/${pid}/image`, fd); }
      else if (removed && p && p.image) await DEL(`/api/products/${pid}/image`);
    }};
}

/* quick add / edit of one item (name, price, section, photo) — used from inside a table and from the products page */
function p6ProductForm({product, cats, categoryId, onSaved}) {
  const p = product || null, photo = p6PhotoBox(p), showCost = can('products', 'edit');
  const fields = [{name: 'name', label: 'اسم الصنف', required: true, value: p && p.name},
    {name: 'price', label: 'السعر (دينار)', type: 'number', required: true, value: p ? p.price : ''},
    {name: 'category_id', label: 'القسم', type: 'select', options: [['', 'بدون قسم'], ...cats.map(c => [c.id, catIcon(c.name) + ' ' + c.name])], value: p ? p.category_id : (categoryId || '')}];
  if (showCost) fields.push({name: 'cost', label: 'سعر الشراء/الكلفة (اختياري)', type: 'number', value: p ? p.cost : ''});
  const m = openForm(p ? 'تعديل الصنف' : 'صنف جديد', fields, async v => {
    v.category_id = v.category_id === '' || v.category_id == null ? null : Number(v.category_id);
    if (v.cost === '' || v.cost == null) delete v.cost;
    const pid = p ? p.id : (await POST('/api/products', v)).id;
    if (p) await PATCH('/api/products/' + p.id, v);
    try { await photo.commit(pid); } catch (e) { toast('انحفظ الصنف لكن الصورة ما انرفعت: ' + e.message, 'err'); }
    toast('تم الحفظ', 'ok'); if (onSaved) await onSaved(pid);
  });
  m.el.querySelector('form').insertBefore(photo.el, m.el.querySelector('form button[type=submit]'));
  return m;
}
