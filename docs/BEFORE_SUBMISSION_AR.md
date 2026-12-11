# آخر مراجعة قبل التسليم — 11 ديسمبر 2026

## ما تم التحقق منه

- تشغيل Docker Compose على جهاز المشروع باستخدام `docker compose up --build`.
- رقم التشغيل: `20261211T080306Z-ba80b4`.
- نجحت مراحل الـ pipeline الثماني، وبدأ Streamlit على المنفذ 8501.
- نتائج 11 ديسمبر موثقة كقراءة خاصة بذلك التشغيل، وليست بديلًا عن تحليل أرشيف 29 نوفمبر.
- اختبار Pandera الموثق بتاريخ 8 ديسمبر اجتاز 4 schemas، والاختبارات الآلية الموثقة 50/50، وفحوص قاعدة البيانات 27/27.
- تمت مراجعة ER Diagram والرسوم المضمنة في التقرير.

## التوضيحات النهائية

- أعداد Stage 1: نيويورك 12 = 11 data feeds + self-referential `gbfs` entry؛ باريس 4 = 3 + `gbfs` entry؛ برشلونة 8 data feeds فعلية تشمل `system_regions` دون entry إضافي باسم `gbfs`.
- GitHub أُنشئ بعد اكتمال التطوير كمرجع عام للكود. لم يكن Git سير عمل الفريق اليومي أثناء التطوير.
- المستودع العام: https://github.com/ranaturkystani-web/Bike_Sharing_SQLite_Project
- SQLite مطابق لأداة التخزين المذكورة في Project Selection Assignment الأصلي، لكنه لا يطابق قائمة محركات قاعدة البيانات في Group Project Mandate اللاحق (PostgreSQL أو DuckDB أو Apache Iceberg). الفجوة معلنة.
- الجدولة المحلية أصبحت كل 60 دقيقة start-to-start: `python run_pipeline.py --collect --interval-minutes 60 --runs 25`. يجب إبقاء العملية مفتوحة. Docker Compose يشغّل جمعًا واحدًا عند بدء التشغيل.
- لوحة التحكم تعرض city multi-select، واختيار المدينة في Stations، وفلتر حالة المحطة، والبحث باسم المحطة.

## فحص ما قبل الرفع

1. افتحوا DOCX وPPTX وZIP على جهاز العرض.
2. تأكدوا أن روابط Appendix J تفتح المستودع وفهرس الملاحق.
3. نفذوا `python -m unittest discover -s tests -v` في بيئة Python مجهزة.
4. للعرض الحي، شغّلوا `docker compose up --build` مع إنترنت متاح وDocker Desktop يعمل.

لم يتغير محرك قاعدة البيانات أو أرشيف 29 نوفمبر الأصلي.