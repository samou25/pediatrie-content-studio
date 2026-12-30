# استوديو طب الأطفال | Pediatrie Content Studio (PWA)

تطبيق ويب متقدم (**PWA**) مجاني 100% يعمل على الهاتف ومصمم لطبيب الأطفال من أجل:
- **جدولة مهام البحث والمحتوى مسبقاً** عبر **GitHub Actions** مجاناً.
- **رصد ترندات ومواضيع طب الأطفال** من مصادر طبية عامة (RSS).
- **تجهيز المنشورات + بطاقات بصرية عربية احترافية (PNG 1080×1350) + ريلز قصير بالصوت (MP4 9:16)** تلقائياً.
- **مكتبة موحدة** تجد فيها كل منشور مع مرفقاته الجاهزة لنسخ النص وتحميل الصورة/الفيديو والنشر اليدوي.
- **بدون استخدام أي حصة من مشاريع Firebase!**

## الروابط الرئيسية
- **التطبيق (GitHub Pages):** `https://samou25.github.io/pediatrie-content-studio/`
- **مجلد المرفقات على Google Drive:** https://drive.google.com/drive/folders/1A6EccOlCJSJkLVbmjzIWJ3OSaxqSVEas
- **تشغيل المهام ومتابعتها (Actions):** https://github.com/samou25/pediatrie-content-studio/actions

## تثبيت التطبيق على الهاتف (PWA)
1. افتح رابط **GitHub Pages** أعلاه من متصفح **Chrome** (أندرويد) أو **Safari** (آيفون).
2. اختر **إضافة إلى الشاشة الرئيسية (Add to Home Screen)**.
3. سيظهر كأنه تطبيق هاتف مستقل بشعاره وأيقونته وواجهة عربية RTL.

## تفعيل صياغة أذكى عبر الذكاء الاصطناعي المجاني (اختياري)
بدون أي مفتاح API، تعمل الجدولة تلقائياً وتولّد بطاقات عربية احترافية. ولصياغة مخصصة بالذكاء الاصطناعي يومياً مجاناً:
1. افتح المستودع على GitHub → `Settings` → `Secrets and variables` → `Actions`.
2. أضف أحد المفاتيح المجانية التالية:
   - `GEMINI_API_KEY` (من Google AI Studio)
   - `GROQ_API_KEY` (من Groq Cloud)

## الصوت بالدارجة الجزائرية الحماسية (مجاني عبر Google Colab GPU)
[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/samou25/pediatrie-content-studio/blob/main/colab/algerian_voice_studio.ipynb)

1. افتح الدفتر المجاني أعلاه (`Runtime → Change runtime type → T4 GPU`).
2. ارفع عينة نظيفة **(10–25 ثانية)** من صوت الطبيبة الحقيقي.
3. اكتب النص بالدارجة الجزائرية الحماسية، وسيتم توليده بموديل **`Voice213/KasbahTTS-V0`**.
4. حمّل الملف الناتج وضعه داخل المستودع في **`assets/audio/voice_override.mp3`** — فيستخدمه محرك **`pédiatrie v4.5`** تلقائياً بمزامنة الشفاه `15 Hz` والترجمة والمونتاج الكامل (بدون تغيير نبرة صوتك!).

## تعديل الجدول الزمني للمهام
عدّل وقت التشغيل في ملف `.github/workflows/generate_content.yml` عند السطر:
```yaml
schedule:
  - cron: "0 8 * * *" # يومياً الساعة 09:00 بتوقيت الجزائر
```
ويمكنك أيضاً تشغيل المهمة في أي وقت عبر زر **Run workflow** في تبويب `Actions` أو من داخل التطبيق.

> **تنبيه طبي:** صُمم التطبيق ليكون مساعداً تحريرياً لتوفير الوقت، وتبقى المراجعة الطبية النهائية والنشر اليدوي مسؤولية الطبيب.
