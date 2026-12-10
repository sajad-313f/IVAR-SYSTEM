# IVAR GAMING — نظام إدارة صالات الألعاب

نظام ويب (PWA) عربي من اليمين لليسار لإدارة صالة ألعاب: الجلسات، الكاشير، المخزون، الموظفين، الرواتب، التقارير، والمحاسبة. يعمل على الآيفون والأندرويد والويندوز من المتصفح، ويُثبَّت على الشاشة الرئيسية كتطبيق.

> **حالة المشروع بصراحة:** البرنامج مكتوب ومُختبر محلياً (27 اختبار خلفية ناجحة + اختبار متصفح على قياس آيفون وسطح مكتب). **لم يُنشر بعد على استضافة عامة**، ولم يُختبر رابط إنتاج. انظر قسم «القيود المعروفة» قبل الاستخدام الفعلي.

---

## 1) التقنية

| الجزء | الاختيار |
|---|---|
| الخلفية | Python 3 + Flask |
| قاعدة البيانات | **SQLite** (وضع WAL، مفاتيح أجنبية، جدول ترحيلات `schema_migrations`) |
| الواجهة | JavaScript عادي (SPA) بدون مكتبات خارجية، RTL، وضع داكن، مناسبة للموبايل أولاً |
| التصدير | CSV (UTF-8 مع BOM) و Excel (XLSX) و PDF عبر الطباعة من المتصفح |

**لماذا SQLite وليس PostgreSQL؟** بيئة التطوير ما بيها سيرفر PostgreSQL ولا إمكانية تثبيت حزم. SQLite مناسب لصالة واحدة أو عدة فروع بحمل خفيف. للتوسع الكبير يلزم ترحيل إلى PostgreSQL (لم يُنفَّذ).

## 2) التشغيل

### محلياً (للتجربة)
```bash
pip install -r requirements.txt
export IVAR_DEV=1 IVAR_SETUP_TOKEN="اكتب-نصاً-طويلاً-عشوائياً"
python -c "from ivar import create_app; create_app().run(port=8000)"
```
افتح `http://localhost:8000/#/setup`. `IVAR_DEV=1` فقط للتجربة على http ولا يُستخدم في الإنتاج (يُلغي علامة Secure عن الكوكي).

### إنتاج
```bash
gunicorn wsgi:app --bind 0.0.0.0:8000 --workers 1 --threads 8
```
أو بالـ Docker: `docker build -t ivar . && docker run -p 8000:8000 -v ivar-data:/data --env-file .env ivar`

### تجربة مجانية بدون بطاقة: GitHub Codespaces
المستودع فيه إعداد `.devcontainer` يشغّل الموقع تلقائياً داخل Codespace (حصة مجانية شهرية لحسابات GitHub المجانية حسب وثائق GitHub، ولا تحتاج بطاقة طالما ضمن الحصة).
1. من صفحة المستودع: **Code ← Codespaces ← Create codespace on main**.
2. انتظر حتى ينتهي البناء. رمز التهيئة موجود في الملف `instance/SETUP_TOKEN.txt` داخل الـ Codespace (مولَّد محلياً وغير مرفوع إلى GitHub).
3. افتح تبويب **Ports** واضغط على رابط المنفذ 8000 (يكون خاصاً بحسابك فقط)، وأضف `/#/setup` بآخر الرابط.
> هذا الإعداد **غير مُختبر على Codespaces فعلياً**. هو تجربة فقط: الـ Codespace يتوقف عند عدم الاستخدام وليس استضافة دائمة.

### متغيرات البيئة
انظر `.env.example`. الأهم:

- `IVAR_SETUP_TOKEN` — رمز لمرة واحدة لإنشاء الحساب الأول. بدونه التهيئة الأولى ترفض.
- `IVAR_BASE_URL` — رابط الموقع العام (للروابط داخل رسائل البريد). في الإنتاج اضبطه دائماً. داخل Codespaces يُحسب تلقائياً من اسم الـ Codespace إن تُرك فارغاً، وعلى `localhost`/IP يؤخذ من عنوان الطلب. لا يُؤخذ أبداً اسم موقع من ترويسة الطلب، فإن تعذّر معرفة عنوان آمن لا تُرسل الرسالة بدل أن تُرسل رابطاً خاطئاً.
- `IVAR_TRUST_PROXY=1` — إذا الموقع خلف بروكسي HTTPS.
- `IVAR_DB` / `IVAR_UPLOADS` / `IVAR_BACKUPS` — مسارات التخزين. **لازم تكون على قرص دائم.**
- `SMTP_HOST / SMTP_PORT / SMTP_USER / SMTP_PASS / SMTP_FROM` — لإرسال البريد. الاتصال المشفّر `STARTTLS` افتراضياً (أو SSL على المنفذ 465)، و`SMTP_SECURITY=none` لسيرفر بريد محلي فقط.
- **روابط البريد** (تأكيد البريد، استعادة كلمة المرور، تفعيل حساب) صيغتها `<عنوان الموقع>/go/<نوع>/<رمز>`؛ مجرد فتح الرابط لا يستهلك الرمز، والرمز يعمل مرة واحدة. على Codespaces: لفتح الرابط من جهاز غير المتصفح المسجَّل بحساب GitHub اجعل المنفذ 8000 **Public** من تبويب Ports (تجربة فقط)، وإلا يطلب GitHub تسجيل الدخول أولاً.

> ⚠️ **تحذير الاستضافة:** الاستضافات المجانية غالباً قرصها مؤقت (تضيع البيانات عند كل إعادة تشغيل). استخدم استضافة بقرص دائم (Volume) وراقب النسخ الاحتياطية.
> ⚠️ **المستودع عام:** لا تضع أي كلمة مرور أو مفتاح أو رمز في الكود أو في GitHub. كل الأسرار تُضاف فقط كمتغيرات بيئة في الاستضافة.

## 3) إنشاء الحسابات (بدون إرسال كلمات مرور بالدردشة)

1. تُشغّل الموقع مع `IVAR_SETUP_TOKEN` من عندك.
2. تفتح `/#/setup` وتدخل: اسم النشاط، **بريد المالك الشخصي**، اسم المالك، كلمة المرور (تكتبها أنت بنفسك في الصفحة)، ورمز التهيئة.
3. **تأكيد البريد:** يُرسل رابط تأكيد إلى بريدك. إذا SMTP غير مضبوط، النظام يقول بوضوح إن البريد لا يمكن إرساله، ولا يتجاوز التحقق ولا يضع رموزاً وهمية.
4. **حساب المطوّر (Developer Super Admin):** حساب حقيقي ومعروف وغير مخفي، يُنشأ مع رابط تفعيل يُسلَّم للمطوّر مباشرة، والمطوّر يضع كلمة مرورها بنفسه. لا توجد كلمة مرور في الكود. كل أعماله تُسجَّل في سجل التدقيق.
   - تسجيل الدخول **لا** يُمنع قبل تأكيد البريد، لكن الحساب يظهر «غير مؤكد» في صفحة «حسابي» مع زر إرسال رابط التأكيد. رابط كلمة المرور المُسلَّم يدوياً لا يُعتبر تأكيداً للبريد. التأكيد الحقيقي يحصل فقط بالضغط على رابط وصل عبر البريد.
5. لتغيير البريد أو كلمة المرور: من «حسابي». تغيير البريد يتطلب كلمة المرور الحالية وتأكيد البريد الجديد.
6. نسيت كلمة المرور: من شاشة الدخول «نسيت كلمة المرور» (تحتاج SMTP).

الموظف يدخل **بالاسم الثلاثي الكامل** + كلمة المرور. كلمة المرور المؤقتة تُسلَّم له شفهياً/مباشرة ويُجبر على تغييرها عند أول دخول.

## 4) تثبيت التطبيق

- **آيفون:** افتح الرابط في **Safari** ← زر المشاركة ← «إضافة إلى الشاشة الرئيسية».
- **أندرويد:** Chrome ← القائمة ← «تثبيت التطبيق» / «إضافة إلى الشاشة الرئيسية».
- **ويندوز:** Chrome أو Edge ← أيقونة التثبيت في شريط العنوان.

> الاختبار تم فقط بمحاكاة Chromium (قياس iPhone 13 وسطح مكتب). لم يُجرَّب على أجهزة حقيقية.

## 5) الميزات المنفّذة

- **الأدوار والصلاحيات:** مالك، مطوّر، مدير، كاشير، موظف، مدير منصة. **الموظف** يطلب للزبون فقط (لا يحاسب ولا يلغي). **الكاشير** يطلب ويحاسب ويفتح الصندوق ويعطي خصماً، لكنه لا يلغي شيئاً. **المدير** وحده يلغي صنفاً أو فاتورة أو يخفّض كمية، وبسبب مكتوب إلزامي يُسجَّل بسجل التدقيق. قسم «الألعاب» يظهر مع أقسام الطلبات بشاشة الطاولة. المالك يحذف أي موظف **نهائياً** من صفحة المستخدمين (بتأكيد كلمة مروره): يُمسح دخوله وبريده وصلاحياته، ويبقى اسمه فقط بالفواتير والتقارير القديمة. الصلاحيات (وحدة × إجراء) تُفرض في الخلفية، لا في الواجهة فقط. المدير يبدأ بلا صلاحيات حتى يمنحها المالك.
- **الصالة والجلسات:** أجهزة PC/PS5، خريطة حية، بدء/إيقاف/إيقاف مؤقت/تمديد/نقل جهاز، حجوزات، تسعير بتقريب لأعلى لخطوة 250 د.ع. الجلسة تُنشئ طلباً تلقائياً.
- **الكاشير (POS):** منتجات وأقسام، وصفات تخصم من المخزون **مرة واحدة فقط عند اكتمال البيع**، خصومات بحد أقصى دون موافقة، دفع مجزأ، طلب إلغاء (الموظف يطلب والمعتمد يقرر)، مرتجعات، فتح/إغلاق صندوق مع فرق النقد، تذاكر تحضير حسب القسم، قائمة QR عامة (تحتاج قبول الموظف).
- **المخزون والمشتريات:** مخازن، مواد، دفعات وصلاحية، حركات، جرد، هدر، تحويل، تنبيهات نقص، موردون (كشف حساب ودفعات)، أوامر شراء واستلام جزئي (المخزون يتغير فقط عند الاستلام المؤكد)، متوسط التكلفة المرجّح مع توزيع تكاليف الشحن.
- **الموارد البشرية:** ملفات موظفين، فترات عمل (إنهاء/إعادة تعيين مع حفظ التاريخ)، مستندات خاصة (امتدادات مسموحة وأسماء تخزين عشوائية)، حضور وانصراف واستراحات، رواتب وتعديلات (مكافأة/خصم/سلفة)، تقييمات.
- **الأداء:** مؤشر 0–100 مُطبَّع بساعات العمل وبأوزان قابلة للضبط. المكافآت فقط عبر تعديل رواتب معتمد. التنبيهات مؤشرات مع الدليل وليست اتهامات.
- **المحاسبة والتقارير:** الإيراد = الطلبات المكتملة − المرتجعات. الربح الإجمالي = الإيراد − كلفة البضاعة. الربح التشغيلي = الإجمالي − المصاريف − الرواتب المدفوعة − الهدر. شراء الأصول لا يُحتسب مصروفاً تشغيلياً. تصدير CSV/Excel/PDF.
- **العروض:** تتطلب موافقة المالك، وتحذّر إذا العرض غير مربح.
- **الأصول والصيانة:** الجهاز الخارب يصير غير متاح تلقائياً.
- **المساعد الذكي بالعربي:** مبني بقواعد (ليس نموذج لغة) ويقرأ بياناتك الحقيقية ويحترم الصلاحيات ويفرّق بين الحقيقة والتقدير.
- **الأمان وسجل التدقيق:** scrypt لكلمات المرور، كوكي HttpOnly، حماية CSRF، قفل بعد 8 محاولات خاطئة، تحديد المعدل، رؤوس أمان وCSP، سجل تدقيق **للإضافة فقط** (يمنع التعديل والحذف بـ triggers)، عزل بين المستأجرين (IDOR يرجع 404)، تنبيهات احتيال كمؤشرات.
- **النسخ الاحتياطي:** نسخة تلقائية (تحتفظ بآخر 14) مع فحص سلامة + تنزيل يدوي. الاستعادة من سطر الأوامر.
- **تعدد الفروع و SaaS:** فروع أساسية، ومدير منصة ينشئ/يوقف/يفعّل مستأجرين.

## 6) النسخ الاحتياطي والاستعادة

```bash
python -m ivar.cli backup            # نسخة الآن
python -m ivar.cli check             # فحص سلامة القاعدة
python -m ivar.cli restore <ملف>     # أوقف السيرفر أولاً. تحفظ القاعدة الحالية باسم .before-restore
python -m ivar.cli platform-admin <email> "<الاسم>"   # إنشاء مدير منصة (يطلب كلمة المرور بأمان)
```

## 7) الاختبارات

```bash
pip install pytest && python -m pytest tests -q     # 57 اختبار
```
تغطي: التهيئة والقفل وتأكيد البريد (بخادم SMTP وهمي)، الصلاحيات، المشتريات والتكلفة، الخصم الوحيد من المخزون، الجلسات، المرتجعات، الصندوق، التعريفات المالية، الرواتب والأداء، المستندات الخاصة، سجل التدقيق، عزل المستأجرين، النسخ الاحتياطي، رؤوس الأمان.

## 8) القيود المعروفة (غير منفّذ أو غير مُختبر)

- **النشر:** لم يتم نشر الموقع ولا اختبار رابط إنتاج. يحتاج استضافة بقرص دائم من حسابك.
- **البريد:** يحتاج إعداد SMTP. لم يُجرَّب مع خادم بريد حقيقي (اختبر فقط بخادم وهمي).
- **قاعدة البيانات:** SQLite وليست PostgreSQL، وعامل واحد (worker) فقط.
- **بدون عمل دون اتصال:** الـ Service Worker يخزّن واجهة التطبيق فقط. **لا توجد عمليات بيع دون إنترنت ولا مزامنة.**
- **الوصول عن بعد / VPN:** غير مبني. الوصول عبر الرابط العام فقط.
- **الطابعات:** تذاكر الأقسام (مشروبات/أركيلة) تنرسل مباشرة لطابعات LAN/Wi-Fi عبر IP والمنفذ (عادةً 9100) **بشرط أن يكون السيرفر بنفس شبكة الطابعة**؛ السيرفر السحابي أو الـCodespace لا يصل لشبكة الصالة فتظهر «فشل الإرسال» بسببه. الشبكة لا تُرجع تأكيد خروج الورق، فـ«أُرسلت» تعني أن الطابعة استلمت البيانات. جُرّب مع طابعة وهمية على نفس الجهاز فقط، **لم يُجرَّب على طابعة حرارية حقيقية**. الفواتير والتقارير تُطبع من نافذة الجهاز؛ USB/بلوتوث المباشر غير مدعوم.
- **PDF:** عبر طباعة المتصفح وليس مولّد PDF عربي.
- **المصادقة الثنائية (2FA):** غير موجودة.
- **الفروع:** أساسية (ربط الأجهزة والمخازن) بدون تقارير لكل فرع.
- **SaaS:** لا توجد خطط اشتراك ولا فواتير ولا بوابة دفع.
- **المخزون:** متوسط مرجّح (لا FIFO)، والمخزون قد ينزل تحت الصفر عند البيع، والمرتجع الجزئي لا يُعيد المخزون.
- **الاستعادة:** من سطر الأوامر فقط.
- **الأجهزة:** لم يُختبر على أجهزة حقيقية (iPhone/Android/Windows).

## 9) هيكل المشروع

```
ivar/
  __init__.py   تطبيق Flask والملفات الثابتة و /healthz
  core.py       قاعدة البيانات والجلسات والصلاحيات والتدقيق والبريد
  auth.py       التهيئة والدخول والحساب والمستخدمون والصلاحيات
  ops.py        الأجهزة والجلسات والكاشير والعملاء والطابعات والقائمة العامة
  inventory.py  المخازن والمواد والموردون والمشتريات
  hr.py         الموظفون والحضور والرواتب والتقييم والأداء
  reports.py    التقارير والمصاريف والأصول والعروض والتنبيهات والتصدير
  system.py     المساعد والنسخ الاحتياطي والتشخيص ومدير المنصة
  schema.sql    مخطط القاعدة
  static/       الواجهة (PWA)
tests/          اختبارات الخلفية
```

## Venue features (v2)

Added in this version, all covered by `tests/test_venue.py` and verified with real browser clicks:

- **Kitchen / bar screen**: live queue per department, item status new → preparing → ready → served.
- **Bookings**: timed reservations with conflict detection, staff screen, and a public booking page (`/#/book/<slug>`). Online requests stay *pending* until staff confirm.
- **Tournaments**: single-elimination bracket with automatic byes, results, champion, public page (`/#/t/<slug>/<id>`) with sign-up.
- **Marketing / CRM**: birthday, inactive, VIP and new-customer segments; messages are sent by opening WhatsApp (`wa.me`) with the text filled in, one tap per customer. **Nothing is sent automatically.** Customers can opt out.
- **Loyalty**: redeem points on an order (value per point is a setting), points ledger per customer.
- **Cash boxes**: cash / bank / wallet boxes, deposits, withdrawals, transfers, statements.
- **Reports**: by device, by staff, by department. **CSV import** for customers, products and stock items (dry-run first).
- **Plans**: device limits per plan (Mini 10, Start 20, Business 35, Pro 60, Custom) set only by the platform admin.

Not implemented (needs external services or hardware): automatic WhatsApp/SMS sending, online payment gateways, remote PC lock/unlock agents, VPN/remote access, true offline POS. See the issue list before promising these to customers.

## Tables, price plans and invoices (v3)

Covered by `tests/test_venue.py` (35 tests there, 62 in total) and checked with real browser clicks in Chromium (iPhone-sized and desktop). **Not yet tested on a real iPhone or a real printer.**

- **Tables board** (`#/lounge`): every table is a card — empty (green) or busy (red) with its **invoice number, cashier and running amount**; counters for total / busy / empty; filters by status and type; quick open by number; the lounge name at the top (editable: *✏️ الاسم*, stored as the tenant name, so it can be changed per customer when reselling).
- **Bulk setup**: `POST /api/devices/bulk` (wizard: *⚡ إنشاء طاولات*) creates e.g. 5 VIP + 23 PS5 + 22 PC (= 50 tables) with their price plans in one step. Tables are numbered in one running sequence (1…50, VIP first), the optional "word before the number" is empty by default, and `POST /api/devices/renumber` (button *🔢 ترقيم*) renumbers existing tables 1…N (old names like "VIP 1" become numbers; sessions and invoices stay linked by id). Existing names are skipped (safe to run twice), the plan's device limit is enforced, and the operation is all-or-nothing. There are **no built-in prices**: the owner types them.
- **Price plans** (`#/plans`, `/api/price-plans`): per device type, fixed blocks (e.g. *30 min = X*, *1 hour = Y*) and *open time* billed by the clock at an hourly price. A fixed block is paid in full even if the guest leaves early; time beyond it continues at the block's own per-minute rate. The terms are copied onto the session, so later price edits never change an old session. A fixed-block session cannot be transferred to another table.
- **Table screen** (`#/table/<id>`): start a game with a plan, add anything from the product categories (drinks, desserts, hookah...), +/- quantities, discount, customer, loyalty points, send to kitchen/bar, preview the bill, **settle** (ends the game, opens the register if needed, takes payment, shows the receipt) or cancel. One open invoice per table: a game started on a table with open orders joins the same invoice.
- **Register (الصندوق)**: a payment needs an open cashier shift. If it is closed, the payment screen now offers to open it on the spot (opening cash amount), instead of an error.
- **Receipt**: invoice number, date, table, cashier, customer, every line, discount, points, total and payment methods. **Printing uses the browser's print dialog** (`window.print`, 72 mm layout). The system does not talk to a thermal/LAN printer directly: the device must have a printer available to its browser/OS (AirPrint on iOS, or a print service for the receipt printer). Not verified on real hardware.

### One system: `main` (updating a Codespace)

`main` is the only version of the system. Every change is merged into it, nothing else is ever deployed, and a Codespace is always updated *to* it. To update, **type by hand** in the Codespace terminal:

```
bash .devcontainer/update.sh
```

It fetches `main`, switches to it, installs the libraries into the project's `.venv`, and **restarts both programs on the new code**: the system (port 8000) and the activation-code console (port 8800). Then it prints the running build for each. The database (`instance/`) and the vendor key (`vendor_data/`) are never touched.

Startup rules (`.devcontainer/start.sh`, run when the Codespace starts or is opened): the system always starts **first**; the code console starts after it and a console problem is only reported, it can never stop the system from starting; two simultaneous starts (the Codespace runs the script twice) end with exactly one copy of each program.

**The guard (`.devcontainer/watchdog.sh`).** `start.sh` also starts a small guard (one copy only, restarted by every update). While the Codespace is running it checks every 20 seconds that both the system and the activation-code console answer, and starts whichever stopped. If a restart does not work it waits longer between tries (up to 5 minutes). Its log is `instance/watchdog.log`. It cannot keep the Codespace itself awake: a free Codespace stops after its idle timeout (30 minutes by default, 240 at most, set at github.com/settings/codespaces) and the free plan includes 120 core-hours a month, so a Codespace is for testing. Running 24/7 needs a PC that stays on in the lounge or a rented server.

The build number appears under the login screen and in «المزيد»; after an update close the browser tab and open it again so the page is not served from the old cache. (The very first time after this change, if the old updater complains, run once: `git fetch origin main && git reset --hard origin/main && bash .devcontainer/update.sh`.)

### Selling a copy: the activation code carries the system name and the features

Every sold copy runs the same `main`. What makes it that customer's system is **inside the signed activation code** (made in the code-issuing site, port 8800, `vendor/`):

- **System name** (`brand`): shown instead of «IVAR GAMING» in the browser tab, the iPhone/iPad home-screen icon, the side menu and the emails. The lounge name is separate and the customer's owner still edits it in Settings.
- **Features** (`feat`): the modules this customer has (sessions, cashier, payroll, …). The server refuses the others, even for the copy's own owner, and the menu hides them. «الترخيص» is always on, because that is where an update code is typed. Leaving the list as «كل المميزات» gives every module, including ones added later.
- **Update number** (`rev`): to give an existing customer a new feature (or a new name), open «الزبائن» ← «تعديل الاسم والمميزات» ← «إصدار كود تحديث». The customer pastes it in «الترخيص» ← «تحديث الميزات بكود». Same device, same data, nothing moves. A newer code always wins; an older one is refused. Moving to another device keeps the name and features.

The customer cannot edit any of this: changing one letter breaks the signature. A copy is only locked and branded when it is started with `IVAR_LICENSE=on` and holds the vendor public key (`ivar/license_pubkey.txt`, or the file named by `IVAR_LICENSE_PUBKEY_FILE`). The owner's own system is started without these, so it never changes. A sold copy also has no «الزبائن» (platform) area. Limit: the code is open source, so a programmer who holds the source can remove the check; keep the repository private when you sell.

## Login, sections, photos, till purchases, shift report, peak hours (v4–v5)

Covered by `tests/test_venue.py` (57 tests in total, run with `python -m pytest tests -q`) and by real-browser clicks in Chromium (iPhone-sized and desktop). **Not yet tested on a real iPhone, a real printer, or a public production URL.**

- **Password length is the owner's choice** (Settings → *🔐 الدخول وكلمات المرور*): 1–32 characters. Owner and developer accounts keep the strong rule (10+ letters and digits). Short passwords are only as safe as the network: use them on a private network.
- **Staff names on the login screen** (off by default; owner switches it on): tap a name, type the password. Only the name and role are listed, never e-mail or phone.
- **Sections** on the table screen: البراد، العصائر الطبيعية، الأراكيل، التحلاية، مشروبات الطاقة (created for every lounge; owner can add/rename/delete empty ones). Each item has a **photo** (taken from the phone, resized to ≤640 px in the browser, JPEG/PNG/WebP, ≤2 MB, content checked on the server, random file names). Items can be added/edited without leaving the table.
- **Till purchases (مشتريات من الدخل)** — module `shifts`: money taken from the drawer to buy something (sugar, tea, Pepsi, water). Rule: `expected cash = opening + cash sales − cash returns − till purchases`. Entries are never deleted (they are voided with a reason). One entered after the register was closed is flagged *late* and corrects that shift's expected cash and difference. Safety checks: amount must be ≥ 1 and not bigger than the cash that should be in the drawer, a double-tap within 30 s is refused, shifts closed for more than 7 days are locked. Consumables count as an operating cost in the profit report; goods bought for resale are shown but not double-counted (their cost is taken when sold).
- **Shortage / surplus** (`#/shifts` → *النقص والزيادة*, `GET /api/reconcile`): per shift, day and cashier; totals; smart notes (net shortage above the alert limit, a cashier short in most of their shifts, till purchases above 10 % of cash sales, registers left open for 16 h+, completed invoices that are not fully paid).
- **Shift report** (`GET /api/shifts/<id>/report`, `GET /api/shifts/report?from&to`): money block, non-cash totals, till purchases, **discounts (count, total, who made them)**, **hookah count and a full count of every item per section**, cancels/removals/returns per person, busiest hour, warnings, signature lines. Printable on 58 mm, 80 mm or A4 through the browser print dialog. **Only users granted the `shifts` module can open it** (owner/developer always; give a manager the permission with the *⚡ صلاحيات المدير الكاملة* preset in the permissions window). Each view is written to the audit log.
- **Peak hours** (`GET /api/reports/peak`): orders/revenue/play sessions per hour in Baghdad time, best 3-hour window, busiest weekday.
- **Printers**: add a printer once (name, paper 58/80/A4, make/model, optional IP). The default printer's paper size is used for receipts and reports; a test page checks the layout. **Limit:** printing goes through the device's print dialog (AirPrint on iPhone, or the computer's printer). Direct printing to a LAN/USB/Bluetooth thermal printer from the website needs a local print agent that is **not included**; the IP/port you enter is stored for that future step and nothing is sent to it. Not verified on a real printer.

## بيع النسخ: كود التفعيل (Activation) / Selling copies

> **⏸ موقوفة مؤقتاً (قرار المالك، 8 ديسمبر 2026):** ما في أي نسخة تطلب كود تفعيل الآن، حتى لو فيها المفتاح العام. ما انحذف أي شي (التحقق، شاشة التفعيل، برنامج الإصدار، الاختبارات). للإرجاع: غيّر `LICENSING_SUSPENDED = False` في `ivar/license.py` أو شغّل السيرفر بالمتغير `IVAR_LICENSE=on`.

**الفكرة:** كل نسخة تبيعها تنقفل بكود تفعيل يصدره برنامج خاص بك (`vendor/`). الكود يُدخل مرة واحدة ولا يُطلب بعدها أبداً، ويشتغل على **جهاز واحد** وللصالة والمالك المسجّلين فيه فقط.

1. **تجهيز (مرة وحدة):** شغّل `python -m vendor` وافتح المنفذ 8800. أنشئ عبارة مرور (تكتبها أنت بنفسك، لا ترسلها بأي محادثة). يتولّد مفتاح التوقيع **مشفّراً بعبارتك** داخل `vendor_data/` (خارج Git). من «الإعدادات» اضغط *تثبيت المفتاح بالنظام*: يُكتب المفتاح **العام** في `ivar/license_pubkey.txt` (آمن للنشر، يتحقق فقط ولا يصنع أكواداً) فاعمل له Commit/Push. من هذه اللحظة أي نسخة فيها هذا الملف تنقفل حتى تُفعَّل (ومنها نسختك التجريبية: فعّلها بكود لنفسك).
2. **بيع نسخة:** الزبون يفتح النظام فتظهر له شاشة «تفعيل النسخة» فيها **رمز الجهاز**. يرسله لك. تدخل برنامج الإصدار › *كود جديد* وتكتب اسم القاعة واسم المالك ورمز الجهاز. ترسل له الكود، يلصقه مرة وحدة. بعدها شاشة الإعداد الأول تأخذ **اسم الصالة واسم المالك من الكود** (مقفلة لا تتغيّر).
3. **تغيير الجهاز:** الزبون يضغط (الترخيص › *نقل النظام لجهاز آخر*) فيتلغى التفعيل على جهازه القديم نهائياً ويحصل على «رمز النقل». يرسله لك مع رمز الجهاز الجديد، وتصدر له كوداً جديداً من (الزبائن › *نقل لجهاز جديد*). الكود القديم ما يشتغل أبداً.
4. **إلغاء ترخيص:** من برنامج الإصدار › *إلغاء الترخيص* (نهائي، ما يصدر له كود جديد).

**التقنية:** توقيع Ed25519 (مكتوب بلا مكتبات خارجية ومفحوص على متجهات RFC 8032)، الكود مربوط ببصمة الجهاز (`/etc/machine-id` أو ما يعادله) واسم الصالة والمالك ورقم إصدار (generation). نسخ قاعدة البيانات لجهاز ثاني لا يفتح النظام (بصمة الجهاز تختلف).

**حدود صريحة (اقرأها قبل البيع):**
- الكود مفتوح لمن يملك الـ source: من يعدّل `ivar/license.py` يشيل القفل. القفل يمنع النسخ والمشاركة العادية، ليس حماية من مبرمج. **خلّي المستودع Private قبل البيع** وانشر النظام للزبون أنت.
- بدون إنترنت ما أكدر ألغي جهاز قديم بالقوة: الجهاز القديم يتلغى (أ) بزر «نقل» عنده، أو (ب) تلقائياً لما يتصل بسيرفر الإصدار **إذا نشرته على رابط عام** وكتبته في الإعدادات قبل إصدار الأكواد (الفحص كل 6 ساعات، وإذا انقطع الإنترنت النظام يستمر بالعمل). الفحص المباشر مكتوب ومختبر محلياً فقط، **ولم يُجرَّب على رابط عام حقيقي** لأن لا يوجد نشر عام بعد.
- فقدان `vendor_data/` أو عبارة المرور = لا تقدر تصدر أكواد جديدة (الأكواد القديمة تبقى شغالة). حمّل «النسخة الاحتياطية» واحفظها خارج Codespace.
- نسخ التطوير/التجربة (بدون `license_pubkey.txt`) غير مقفلة.
- بصمة الجهاز في الحاويات (Docker/Codespaces) التي لا تملك machine-id تُحفظ بملف `.ivar-device` بجانب قاعدة البيانات.

Covered by `tests/test_license.py` (15 tests: RFC vectors, forged/edited codes, one device only, restart, copied database, move/release, replaced-by-vendor check, same lounge+owner, rate limit, the vendor console) and by a real two-browser run (vendor console + customer phone).


## Department tickets: «إغلاق» → «نعم» → each department's printer

- On the table page «إغلاق» keeps every line on the table. If there are **new food / drink lines** (games are never sent) it asks once: **«نعم، أرسل وأغلق»** sends them (`POST /api/orders/<id>/send`), one ticket per department, to the printer whose *departments* include it (mini bar → mini-bar printer, hookah → hookah printer); **«أغلق بدون إرسال»** only leaves (the lines stay unsent and the question comes back next time); the window's own close keeps you on the table. Then back to the tables.
- A ticket is drawn as a **bitmap** on the server (`ivar/printing.py`: Arabic shaping + right-to-left order, bundled DejaVu Sans Bold, Pillow) and sent as ESC/POS over TCP (default port 9100). Only private-network addresses are accepted (no host names, no internet).
- Result per ticket: **printed** (the printer accepted the bytes; the network gives no paper-out feedback), **failed** (with the reason: wrong address, printer off, server not on the printer's network) or **queued** (no printer for that department, or the printer prints from the device). A failed / queued ticket can be retried (`POST /api/print-jobs/<id>/retry`, needs *printers › view*) or printed on the current device (browser print dialog) from the report window or from «الطابعات › طابور الطباعة». «📡 جرّب الإرسال» on a printer card sends a test slip (`POST /api/printers/<id>/test`).
- The server must run **on the same network as the printers** (e.g. a PC in the lounge). Tested with pretend network printers (pytest + Chromium); **never with a real thermal printer** — the first real test is a test slip.
- Development only: `IVAR_PRINT_ALLOW_LOOPBACK=1` lets a printer point at 127.0.0.1 (a fake printer on the same machine).
