# نشر نظام تقييم العملاء والتسعير على خادم

ينشر هذا الإعداد ثلاث خدمات: البرنامج، وخادم ويب يصدر شهادة HTTPS ويجددها تلقائيًا، ونسخة احتياطية يومية.

## المتطلبات

* خادم Linux مثبت عليه Docker مع Docker Compose، والمنفذان 80 و443 مفتوحان. لا تفتح المنفذ 8002.
* نطاق فرعي (مثل `pricing.example.com`) يشير سجل A الخاص به إلى عنوان الخادم.
* **موقع الخادم:** البرنامج يحفظ بيانات شخصية (جهات الاتصال وسجلات الرواتب). نقل البيانات الشخصية خارج المملكة مقيد بشروط في المادة 29 من نظام حماية البيانات الشخصية ولائحة النقل، لذلك يُنصح باستضافة داخل المملكة
  ([PwC](https://pwc.com/m1/en/publications/documents/2024/navigating-cross-border-data-transfers-key-regulations-in-the-middle-east.pdf)،
  [Baker McKenzie](https://insightplus.bakermckenzie.com/bm/data-technology/saudi-arabia-updates-data-transfer-regulations-and-introduces-the-first-set-of-standard-contractual-clauses)). هذه ملخصات مكاتب استشارية؛ راجع النص الرسمي لدى سدايا أو مستشارك القانوني.

## التشغيل أول مرة

من مجلد المشروع على الخادم:

```bash
cd deploy/pricing
```

```bash
cp .env.example .env && chmod 600 .env
```

افتح الملف `.env` وأدخل النطاق وكلمة مرور قوية لمدير النظام، ثم:

```bash
docker compose up -d --build
```

افتح `https://النطاق` وادخل بالمستخدم `admin`. كلمة المرور في `.env` تُستخدم مرة واحدة لإنشاء المستخدم؛ غيّرها من «حسابي» بعد أول دخول.

## التحديث

خذ نسخة احتياطية أولًا، ثم نزّل الإصدار الجديد وأعد البناء. البيانات محفوظة في وحدة تخزين منفصلة ولا يمسها التحديث.

```bash
docker compose exec backup python -m pricing_app.backup create /backups
```

```bash
git pull && docker compose up -d --build
```

## النسخ الاحتياطي

تُحفظ نسخة كل 24 ساعة من قاعدة البيانات والمستندات، وتبقى آخر 30 نسخة. النسخ **على الخادم نفسه وغير مشفرة**، فانقل نسخة منها بانتظام إلى مكان آخر آمن:

```bash
docker compose cp backup:/backups ./pricing-backups
```

للاستعادة على خادم جديد لا يحتوي على بيانات، انسخ ملف النسخة إلى المجلد `deploy/pricing` باسم `restore.tar.gz` ثم نفّذ الأوامر قبل التشغيل الأول:

```bash
docker compose build app
```

```bash
docker compose run --rm --no-deps --user root -v ./restore.tar.gz:/restore.tar.gz:ro --cap-add DAC_OVERRIDE --cap-add CHOWN app sh -c "python -m pricing_app.backup restore /restore.tar.gz && chown -R app /data"
```

```bash
docker compose up -d
```

ترفض الاستعادة الكتابة فوق بيانات قائمة. جرّب الاستعادة دوريًا للتأكد من سلامة النسخ.

> **تحذير:** الأمر `docker compose down -v` يحذف البيانات والنسخ الاحتياطية معًا. للإيقاف استخدم `docker compose down` دون `-v`.

## المتابعة

```bash
docker compose ps
```

```bash
docker compose logs --tail 100 app web backup
```

يعرض العنوان `/healthz` حالة البرنامج، ويصلح لأي خدمة مراقبة.

## حدود

* نسخة تشغيل واحدة على خادم واحد (SQLite). لا تشغّل أكثر من نسخة على البيانات نفسها.
* لا يوجد تحقق بخطوتين عند الدخول. استخدم كلمات مرور طويلة، أو قصر الوصول على شبكة الشركة (VPN) إذا لم تكن تحتاج إلى روابط العملاء.
