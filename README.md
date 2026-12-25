# Vance

منصة لإنشاء المتاجر الإلكترونية (Django). كل تاجر يحصل على متجر ولوحة تحكم: منتجات، طلبات، إحصائيات، ألوان، وباقات.

## تشغيل على جهازك (اختياري)

```
pip install -r requirements.txt
set DEBUG=1            (على Mac/Linux: export DEBUG=1)
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

افتح http://127.0.0.1:8000

## النشر على Render

- Build Command: `./build.sh`
- Start Command: `gunicorn config.wsgi:application`
- Environment Variables:
  - `SECRET_KEY` : نص عشوائي طويل (إجباري)
  - `DATABASE_URL` : رابط قاعدة PostgreSQL (إجباري لحفظ البيانات، بدونه تُمحى البيانات عند كل نشر)
  - `DJANGO_SUPERUSER_USERNAME` و `DJANGO_SUPERUSER_EMAIL` و `DJANGO_SUPERUSER_PASSWORD` : حساب الإدارة
  - `CONTACT_INFO` : طرق الدفع التي تظهر للتاجر (اختياري)

## تفعيل باقة بعد الدفع

ادخل إلى `/admin/` ثم Stores، اختر المتجر، ثم من قائمة Action اختر تفعيل الباقة الأسبوعية أو الشهرية.
الأسبوعية (7 أيام) تُفعَّل مرة واحدة فقط لكل متجر، والشهرية (30 يوماً) تتجدد بالتفعيل مرة أخرى.

## الاختبارات

```
set DEBUG=1
python manage.py test
```
