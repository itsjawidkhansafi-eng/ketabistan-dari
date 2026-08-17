# استقرار نسخه ۵

این پروژه برای اجرای آنلاین آماده‌تر شده است.

## تست محلی
python -m venv .venv
# Windows:
.venv\\Scripts\\activate
# Linux:
source .venv/bin/activate
pip install -r requirements.txt
python app.py

## تولید
در Linux می‌توان از Gunicorn استفاده کرد:
gunicorn --bind 127.0.0.1:8000 wsgi:application

سپس یک reverse proxy مثل Nginx/Apache و HTTPS جلوی آن قرار می‌گیرد.

## امنیت
- SECRET_KEY را در متغیر محیطی قرار بده.
- ADMIN_PASSWORD را تغییر بده.
- DEBUG را در محیط تولید فعال نکن.
- فقط فایل‌های PDF/EPUB مجاز را منتشر کن.
