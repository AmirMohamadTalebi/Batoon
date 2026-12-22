# نصب بدون اینترنت از ZIP

اگر رایانهٔ مقصد به PyPI دسترسی ندارد و وابستگی‌ها هم روی آن نصب نیستند، یک ZIP آماده را به آن منتقل کنید. این صفحه [روش سوم نصب Batoon](quickstart.md#choose-install) را توضیح می‌دهد؛ **وجود لینک دانلود یا انتشار Beta را اعلام نمی‌کند**. گزینهٔ `Download ZIP` در منوی Code گیت‌هاب فقط کد منبع را می‌گیرد؛ برای این روش به **ZIP نصب آفلاین** نیاز دارید که wheelهای Batoon و وابستگی‌هایش را همراه دارد.

## ۱. بسته را بگیرید و قبل از استخراج بررسی کنید

- روی رایانهٔ مقصد، یکی از نسخه‌های **CPython 3.11، 3.12 یا 3.13** و امکانات `venv` و `pip` باید از قبل نصب باشند. ZIP نصب‌کنندهٔ پایتون یا pip نیست. از بسته‌ای استفاده کنید که نسخهٔ پایتون و سیستم‌عامل مقصد آن در یادداشت انتشار مشخص شده باشد.
- روی رایانه‌ای که به منبع معتبر دسترسی دارد، ZIP مخصوص **همان نسخهٔ Batoon** و SHA-256 اعلام‌شده برای خود ZIP را بگیرید. ZIP را مثلاً با فلش منتقل کنید. هش مورد انتظار را از یادداشت انتشار یا کانال معتبر پروژه بگیرید، نه فقط از فایل داخل ZIP.
- در پوشهٔ فایل ZIP برای محاسبهٔ هش یکی از فرمان‌های زیر را اجرا کنید. نام فایل در این راهنما برای نمونهٔ `0.1.26.0` است؛ برای نسخه‌ای دیگر اسم فایل و نسخهٔ مورد انتظار را از همان یادداشت انتشار بردارید.

**ویندوز (PowerShell)**

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath '.\batoon-0.1.26.0-offline.zip'
```

**لینوکس (Bash)**

```bash
sha256sum -- 'batoon-0.1.26.0-offline.zip'
```

اگر هش اعلام‌شده از منبع معتبر را ندارید یا با خروجی یکسان نیست، نصب نکنید. بعد از بررسی، ZIP را در پوشه‌ای تازه استخراج کنید و ترمینال را **داخل پوشه‌ای باز کنید که `requirements-offline.txt` و `wheelhouse` را کنار هم می‌بینید**. خلاصهٔ فرمان‌های نصب در `README-offline.txt` همراه بسته است. فایل `SHA256SUMS` برای سنجش فایل‌های داخل بسته است؛ جای هش معتبرِ خود ZIP را نمی‌گیرد.

## ۲. از wheelهای داخل ZIP نصب کنید

اگر اسم پوشه فاصله دارد، مسیرش را در گیومه بگذارید. از پوشه‌ای تازه **بدون `.venv` قبلی** شروع کنید. pip ممکن است بسته‌های از قبل نصب‌شده را دوباره از فایل نصب نکند و هش آن‌ها را نسنجد؛ برای همین نصب با بررسی هش را در محیط مجازی تازه انجام دهید. اگر `.venv` وجود دارد، به‌جای استفادهٔ دوباره، ZIP را در پوشهٔ دیگری استخراج کنید.

نمونه‌ها با Python 3.12 نوشته شده‌اند. **پیش از ساخت `.venv`** خروجی فرمان نسخه را بررسی کنید؛ فقط 3.11 تا 3.13 را برای این بسته به کار ببرید. اگر 3.11 یا 3.13 دارید، در هر دو خط اول همان نسخه را انتخاب کنید. نیازی به فعال‌کردن محیط مجازی نیست؛ در مراحل بعد مستقیم پایتونِ داخل `.venv` را اجرا می‌کنیم.

**ویندوز (PowerShell)**

```powershell
py -3.12 --version
py -3.12 -m venv .venv
$env:PIP_CONFIG_FILE = 'nul'
& '.\.venv\Scripts\python.exe' -m pip --isolated install --disable-pip-version-check --no-cache-dir --no-index --only-binary=:all: --require-hashes --find-links wheelhouse -r requirements-offline.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m batoon --version
.\.venv\Scripts\python.exe -m batoon doctor
```

اگر `py` پیدا نشد، اول با `python --version` مطمئن شوید همان نسخهٔ سازگار اجرا می‌شود؛ بعد در دو خط اول `py -3.12` را با `python` عوض کنید. `py -3` ممکن است نسخهٔ جدیدتری مثل 3.14 را انتخاب کند.

**لینوکس (Bash)**

```bash
python3.12 --version
python3.12 -m venv .venv
export PIP_CONFIG_FILE=/dev/null
./.venv/bin/python -m pip --isolated install --disable-pip-version-check --no-cache-dir --no-index --only-binary=:all: --require-hashes --find-links wheelhouse -r requirements-offline.txt
./.venv/bin/python -m pip check
./.venv/bin/python -m batoon --version
./.venv/bin/python -m batoon doctor
```

اگر `python3.12` در دسترس نیست، `python3` را فقط پس از بررسی نسخهٔ آن در هر دو خط اول به کار ببرید.

`--no-index` به pip می‌گوید سراغ فهرست بسته‌ها نرود؛ `--find-links wheelhouse` پوشهٔ فایل‌های محلی را نشان می‌دهد و `--only-binary=:all:` نصب را به wheel محدود می‌کند. `requirements-offline.txt` نسخهٔ دقیق Batoon و وابستگی‌ها و هش هر فایل را تعیین می‌کند. `--require-hashes` هش‌ها را بررسی می‌کند. خط `PIP_CONFIG_FILE` مانع خواندن فایل‌های تنظیمات pip در همین ترمینال می‌شود تا تنظیمات قبلی نشانی دیگری به `find-links` اضافه نکند. این تنظیم دائمی نیست؛ برای بازگشت به تنظیمات معمول یک ترمینال تازه باز کنید. نصب را می‌توانید با شبکهٔ قطع انجام دهید؛ بستهٔ آماده به دانلود دیگری نیاز ندارد. اگر فایل کم بود، سازگار نبود یا هش آن تطبیق نداشت، گزینهٔ امنیتی را حذف و سراغ دانلود تصادفی نروید؛ بستهٔ درست را دوباره بگیرید. [راهنمای رسمی pip برای بررسی هش](https://pip.pypa.io/en/stable/topics/secure-installs/).

## ۳. نتیجه را بدون توکن ببینید

`pip check` نباید وابستگی ناسازگار یا غایب گزارش کند. `batoon --version` باید شمارهٔ دقیق بسته را نشان دهد؛ برای ZIP نمونه، `Batoon 0.1.26.0`. اگر توکن تنظیم نکرده‌اید، در `doctor` عبارت `missing or blank` و کد خروج ۱ طبیعی است: **نصب شکست نخورده** و هیچ تماسی با بله برقرار نشده است. برای بررسی نصب، نیازی به وارد کردن یا چاپ توکن نیست.

برای تمرین آفلاین در همین پوشه، یک پروژهٔ تازه بسازید و تست آن را اجرا کنید:

**ویندوز (PowerShell)**

```powershell
.\.venv\Scripts\python.exe -m batoon init "my first bot" --with-test
.\.venv\Scripts\python.exe -m unittest discover -s "./my first bot" -p "test_bot.py" -v
```

**لینوکس (Bash)**

```bash
./.venv/bin/python -m batoon init "my first bot" --with-test
./.venv/bin/python -m unittest discover -s "./my first bot" -p "test_bot.py" -v
```

در پایان تست باید `OK` ببینید. نصب و این تمرین به PyPI، اینترنت عمومی یا حساب بله نیاز ندارند. **برای اجرای بازوی واقعی، رایانه یا میزبان باید بتواند به API بله وصل شود** و توکن بازو را داشته باشد؛ نصب آفلاین این نیاز را برطرف نمی‌کند. برای آن مرحله [تنظیم توکن](quickstart.md) و [چک‌لیست اجرای واقعی](operator-checklist.md) را بخوانید.
