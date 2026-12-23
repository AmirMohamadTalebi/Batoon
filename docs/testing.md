# آزمایش ربات بدون اتصال به بله

برای بررسی کد بازو لازم نیست به بله پیام واقعی بدهید. در تست آفلاین یک رویداد و جوابِ بله می‌سازید؛ اما مسیریاب، هندلر و ساخت درخواست همان کدی است که در برنامه استفاده می‌کنید. جواب آمادهٔ تست را **دادهٔ ساختگی** یا fixture می‌نامیم.

| می‌خواهید چه چیزی را بسنجید؟ | انتخاب مناسب |
| --- | --- |
| Batoon در پایتون این پروژه نصب است؟ | [بررسی نصب، بدون توکن](#check-install) |
| بازوی خودم به `/start` درست جواب می‌دهد؟ | [تست آمادهٔ پروژه یا مثال آفلاین](#new-project-offline) |
| یک تغییر در کد Batoon مشکلی برای قابلیت‌های قبلی نساخته؟ | [تست‌های مخزن](#repository-tests) |
| بازوی آزمایشی واقعاً به بله وصل می‌شود؟ | تنها پس از موفقیت تمرین آفلاین، [چک‌لیست اجرای مجاز](operator-checklist.md)؛ نه با توکن تمرین. |

<a id="check-install"></a>

## بررسی نصب با همان پایتون پروژه

از [راهنمای نصب](quickstart.md#choose-install) یک مسیر را انتخاب کنید: نصب **PyPI فقط پس از اعلام انتشار رسمی**، فایل **wheel** با وابستگی‌های در دسترس، یا **ZIP آفلاین آماده** که وابستگی‌ها را همراه دارد. Batoon هنوز در PyPI منتشر نشده است؛ اگر فایل بسته ندارید، برای تمرین [از سورس نصب کنید](quickstart.md#install-from-source). ZIP سورس گیت‌هاب همان بستهٔ آفلاین نیست. اگر نصب از سورس یا wheel به دانلود وابستگی نیاز داشته باشد، این مرحله با اجرای تست فرق دارد.

پس از نصب، از پوشهٔ والدِ `.venv` این فرمان‌ها را اجرا کنید. لازم نیست محیط مجازی را فعال کنید یا توکنی وارد کنید.

**ویندوز (PowerShell)**

```powershell
.\.venv\Scripts\python.exe -m pip show batoon
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m batoon --version
```

**لینوکس و macOS (Bash)**

```bash
./.venv/bin/python -m pip show batoon
./.venv/bin/python -m pip check
./.venv/bin/python -m batoon --version
```

نسخهٔ نشان‌داده‌شده را با نسخهٔ فایل نصب یا کدی که نصب کرده‌اید مقایسه کنید. `pip check` فقط سازگاری وابستگی‌های نصب‌شده را می‌سنجد؛ موفقیت این مرحله نه انتشار در PyPI است، نه اعتبار توکن یا تحویل پیام را تأیید می‌کند. اگر `doctor` را هم آزمایش کردید، `missing or blank` برای تمرین بی‌توکن طبیعی است؛ [رفتار فرمان](quickstart.md#cli-doctor) را ببینید.

<a id="repository-tests"></a>

## اجرای تست‌های خود کتابخانه

این دستور برای **توسعه‌دهنده‌ای است که پوشهٔ مخزن و پوشهٔ `tests` را دارد**. بعد از [نصب از سورس](quickstart.md#install-from-source)، از همان پوشهٔ حاوی `pyproject.toml` اجرا کنید. اگر فقط wheel یا ZIP نصب را دارید، ابتدا به [تست پروژهٔ تازه](#new-project-offline) بروید؛ تست‌های مخزن لازم نیستند.

**ویندوز (PowerShell)**

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

**لینوکس و macOS (Bash)**

```bash
./.venv/bin/python -m unittest discover -s tests -v
```

تست‌ها روی `unittest` استاندارد پایتون و `httpx.MockTransport` (از وابستگی‌های خود Batoon) تکیه دارند. به توکن واقعی، حساب بله یا اتصال شبکه برای اجرای تست‌ها نیازی ندارند. در صورت نصب نبودن بسته‌ها، تنها مرحلهٔ نصب ممکن است نیاز به اینترنت داشته باشد.

برای اجرای فقط آزمون نمونه‌های مستندات، در PowerShell:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_docs_examples.py" -v
```

در Bash:

```bash
./.venv/bin/python -m unittest discover -s tests -p "test_docs_examples.py" -v
```

[`test_docs_examples.py`](https://github.com/AmirMohamadTalebi/Batoon/blob/main/tests/test_docs_examples.py) کد پایتونِ نمونه‌های شروع را مستقیم از مستندات اجرا می‌کند. برای [تمرین کاتالوگ صفحه‌بندی‌شده](examples/paginated-catalog.md) نیز در نسخهٔ کد هم‌نسخه با این راهنما، الگوی `-p` را با `test_paginated_catalog_docs.py` عوض کنید؛ آن fixture تعداد و مقصد ویرایش‌ها و جلوگیری از تغییر کاتالوگ با کلیک غیرمجاز را می‌سنجد. این فایل آزمون همراه کد نسخهٔ توسعه در دسترس خواهد بود.

<a id="new-project-offline"></a>

## آزمایش پروژهٔ تازه‌ای که با CLI می‌سازید

اگر هنوز پروژه‌ای ندارید، با `init --with-test` فایل بازو و تست آفلاین آن را یک‌جا بسازید. دستورها را در پوشهٔ والدِ `.venv` اجرا کنید و نام پوشهٔ تازه را انتخاب کنید؛ `init` روی پوشهٔ موجود چیزی نمی‌نویسد.

**ویندوز (PowerShell)**

```powershell
.\.venv\Scripts\python.exe -m batoon init "first bot test" --with-test
.\.venv\Scripts\python.exe -m unittest discover -s "./first bot test" -p "test_bot.py" -v
```

**لینوکس و macOS (Bash)**

```bash
./.venv/bin/python -m batoon init "first bot test" --with-test
./.venv/bin/python -m unittest discover -s "./first bot test" -p "test_bot.py" -v
```

`-s` پوشهٔ تست و `-p` الگوی نام فایل است. انتظار این نمونه `Ran 1 test` و `OK` است؛ اگر `Ran 0 tests` دیدید، هنوز رفتار بازو بررسی نشده و باید مسیر و نام فایل را درست کنید. تست از همان هندلر `bot.py` استفاده می‌کند و دو ورودی را می‌دهد: `/start` باید دقیقاً یک پاسخ بسازد، و یک متن نامرتبط نباید درخواستی بسازد. [توضیح گزینهٔ `--with-test`](quickstart.md#cli-init-with-test)

## آزمایش اولین فرمان

فرض کنید ربات قرار است در پاسخ به `/start` یک پیام سلام بفرستد. ابتدا یک مسیریاب و هندلر می‌سازیم. سپس به جای شبکهٔ واقعی، درخواست HTTP را داخل برنامه دریافت می‌کنیم.

بعد از نصب، اگر می‌خواهید خود `MockTransport` را ببینید، **کد کامل زیر** را با نام `offline_start.py` و کدگذاری UTF-8 در پوشهٔ والدِ `.venv` ذخیره کنید. برای این مثال داشتن `pyproject.toml` لازم نیست؛ با wheel نصب‌شده هم کار می‌کند. به توکن یا پیام دادن در بله نیاز نیست. برای اجرا از همان پوشه، دستور متناسب با ترمینال را بزنید:

**ویندوز (PowerShell)**

```powershell
.\.venv\Scripts\python.exe offline_start.py
```

**لینوکس و macOS (Bash)**

```bash
./.venv/bin/python offline_start.py
```

اگر تمرین موفق باشد، «آزمایش موفق بود» چاپ می‌شود و برنامه خودش بسته می‌شود.

```python
import asyncio
import json

import httpx
import batoon as bt

router = bt.Router()
sent = []


@router.command("start")
async def start(message):
    await message.reply("سلام!")


def fake_bale(request):
    assert request.method == "POST"
    assert request.url.path.endswith("/sendMessage")
    sent.append(json.loads(request.content))
    return httpx.Response(200, json={
        "ok": True,
        "result": {
            "message_id": 20,
            "chat": {"id": 42, "type": "private"},
            "text": "سلام!",
        },
    })


async def test():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(fake_bale), trust_env=False,
    ) as http:
        async with bt.Bot("TEST_TOKEN", http_client=http) as bot:
            await router.dispatch(bot, {
                "update_id": 1,
                "message": {
                    "message_id": 10,
                    "chat": {"id": 42, "type": "private"},
                    "text": "/start",
                },
            })

    assert sent == [{
        "chat_id": 42,
        "text": "سلام!",
        "reply_to_message_id": 10,
    }]
    print("آزمایش موفق بود")


asyncio.run(test())
```

برای ساخت تست خودتان، همین سه مرحله را دنبال کنید: **رویداد ساختگی بدهید**، **هندلر واقعی را اجرا کنید** و **درخواست‌های ساخته‌شده را با انتظار مقایسه کنید**. اینجا فقط چاپ «سلام» ملاک نیست: چتِ ساختگی ۴۲ و شمارهٔ پیام اصلی ۱۰ هم باید حفظ شوند. در تست دوم، به هندلر یک متن نامرتبط بدهید و بررسی کنید هیچ درخواست خروجی نساخته است.

از `TEST_TOKEN` فقط همراه با `MockTransport` استفاده کنید. وجود یک رشتهٔ ساختگی به‌تنهایی برنامه را آفلاین نمی‌کند؛ اگر کلاینت ساختگی را حذف کنید تماس واقعی با API ممکن می‌شود. برای برنامهٔ خودتان `unittest.IsolatedAsyncioTestCase` به شما اجازه می‌دهد همان هندلر ناهمگام را با `async def test_...` و انتظارهایی مثل `self.assertEqual(sent, expected)` بررسی کنید. [نمونه‌های تست آفلاین مخزن](https://github.com/AmirMohamadTalebi/Batoon/tree/main/tests)

<a id="offline-restart"></a>

## آزمون آفلاین توقف و بازیابی

اگر می‌خواهید دریافت دوبارهٔ یک رویداد را هم امتحان کنید، آزمون زیر را از همان پوشهٔ حاوی `pyproject.toml` اجرا کنید. فایل SQLite موقت است و هیچ توکن یا درخواست واقعی لازم نیست.

**ویندوز (PowerShell)**

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_project_stores.py" -k test_polling_and_host_webhook_isolate_two_projects_across_restart -v
```

**لینوکس و macOS (Bash)**

```bash
./.venv/bin/python -m unittest discover -s tests -p "test_project_stores.py" -k test_polling_and_host_webhook_isolate_two_projects_across_restart -v
```

در پایان باید `Ran 1 test` و `OK` ببینید. در این آزمون، پس از راه‌اندازی مجدد polling، رویداد قدیمی دوباره پردازش نمی‌شود. در وب‌هوک شبیه‌سازی‌شده هم اگر بعد از یک ارسال ساختگی خطا رخ دهد، رسید «نامشخص» می‌ماند و تحویل دوباره همان تابع را اجرا نمی‌کند. این نتیجه دربارهٔ همین سناریو و برنامهٔ آزمایشی است؛ تحویل واقعی یا اثر بیرونیِ دقیقاً یک‌بار را تضمین نمی‌کند.

## این تست‌ها چه چیزی را تأیید می‌کنند؟

| بخش | مورد آزمایش |
| --- | --- |
| مسیریابی | فرمان، نام مستعار، آرگومان، فیلترهای ترکیبی و callback |
| کلاینت | ساخت درخواست و پاسخ، خطای شبکه، خطای API، JSON نامعتبر و پنهان ماندن توکن در متن خطا |
| polling | ترتیب آپدیت‌ها، جلوگیری از تکرار، retry محدود، webhook فعال و عدم تأیید آپدیت ناموفق |
| ذخیرهٔ موقعیت | خواندن و نوشتن offset در SQLite و بازیابی پس از باز کردن دوباره |
| کیبورد | ساخت دکمه و ساختار JSON، رد ترکیب نامعتبر و URL ناامن مینی‌اپ |

مثلاً یک تست می‌تواند نشان دهد درخواست پاسخ دقیقاً یک بار برای شناسهٔ گفت‌وگوی آزمایشی ساخته شد؛ ثابت نمی‌کند پیام در برنامهٔ بلهٔ کاربر نمایش داده می‌شود. آزمون آفلاین اعتبار توکن، دسترسی شبکهٔ میزبان، مجوز گفتگو، محدودیت‌های واقعی سرویس یا تحویل پیام را هم تأیید نمی‌کند. برای سنجش این‌ها، بازوی آزمایشیِ مجاز با مقصد مشخص لازم است؛ [چک‌لیست اجرای واقعی](operator-checklist.md) را ببینید.

## در صورت خطا

- `ModuleNotFoundError`: [نسخه و محل نصب](#check-install) را با مسیر همان مفسر بررسی کنید؛ با `pip` یک محیط نصب و با `python` محیط دیگری اجرا نکنید.
- `Ran 0 tests`: از پوشهٔ والدِ پروژه مسیر `-s` را بازبینی کنید. فایلی که اسمش `test_bot.py.txt` است هم پیدا نمی‌شود.
- `FAIL` یا `AssertionError`: خروجی واقعی و مورد انتظار را مقایسه کنید. اگر مثلاً پاسخ به چت غلط ساخته شده، تست را صرفاً با تغییر مقدار مورد انتظار سبز نکنید.
- خطای شبکه در تمرین آفلاین: قبل از وارد کردن هر توکنی، بررسی کنید که `MockTransport` واقعاً به همان Bot داده شده باشد. برای گزارش خطا، توکن، URL کامل، دادهٔ خام و اطلاعات کاربران واقعی را حذف کنید.
