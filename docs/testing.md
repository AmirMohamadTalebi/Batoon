# آزمایش ربات بدون اتصال به بله

برای بررسی کد ربات لازم نیست در هر آزمایش به ربات واقعی پیام بدهید. با ساختن یک آپدیت نمونه و شبیه‌سازی پاسخ API می‌توانید مسیریابی، پیام‌ها و خطاها را پیش از اتصال به بله بررسی کنید.

## اجرای تست‌های خود کتابخانه

یک بار [مرحلهٔ نصب در محیط مجازی](quickstart.md) را انجام دهید. سپس در همان پوشهٔ حاوی `pyproject.toml` این دستور را اجرا کنید.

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

این آزمون‌ها کد پایتونِ نمونه‌های شروع در README، راهنمای شروع، راهنمای App و همین صفحه را مستقیم از متن اجرا می‌کنند. درخواست‌های بله شبیه‌سازی می‌شوند و اتصال شبکه در آزمون مجاز نیست.

## آزمایش پروژهٔ تازه‌ای که با CLI می‌سازید

اگر هنوز پروژه‌ای ندارید، [ساخت پروژه با `init --with-test`](quickstart.md#cli-init-with-test) فایل بازو و تست آفلاین آن را یک‌جا می‌سازد. تست از همان هندلر خودِ پروژه استفاده می‌کند. برای تمرین جداگانه بدون ساخت پروژهٔ تازه، نمونهٔ زیر را اجرا کنید.

## آزمایش اولین فرمان

فرض کنید ربات قرار است در پاسخ به `/start` یک پیام سلام بفرستد. ابتدا یک مسیریاب و هندلر می‌سازیم. سپس به جای شبکهٔ واقعی، درخواست HTTP را داخل برنامه دریافت می‌کنیم.

پس از [نصب Batoon](quickstart.md)، **کد کامل زیر** را با نام `offline_start.py` و کدگذاری UTF-8 کنار فایل `pyproject.toml` ذخیره کنید. به توکن یا پیام‌دادن در بله نیاز نیست. برای اجرا، در همان پوشه فرمان متناسب با ترمینال‌تان را بزنید:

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
        transport=httpx.MockTransport(fake_bale)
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

این مثال سه چیز را بررسی می‌کند: فرمان به هندلر مناسب می‌رسد، پاسخ در چت مورد انتظار ساخته می‌شود، و شناسهٔ پیام اصلی برای reply حفظ می‌شود. از `TEST_TOKEN` فقط همراه با `MockTransport` استفاده کنید؛ نبود این شبیه‌ساز باعث درخواست واقعی به API خواهد شد.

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

این آزمون‌ها رفتار خود کتابخانه را در شرایط کنترل‌شده بررسی می‌کنند؛ جای آزمایش محدود با یک بازوی واقعی بله را نمی‌گیرند. برای آزمون واقعی، از بازوی آزمایشی و توکنی که خارج از مخزن در متغیر محیطی تنظیم شده استفاده کنید. [راهنمای ساخت اولین ربات](quickstart.md) را ببینید.

## در صورت خطا

- خطای `ModuleNotFoundError`: ابتدا مطمئن شوید Batoon در همان محیط پایتون نصب شده است.
- خطای assertion: مقدار واقعی و مورد انتظار را در خروجی unittest بررسی کنید؛ ابتدا دلیل اختلاف را پیدا کنید و سپس کد یا انتظار تست را اصلاح کنید.
- هنگام بررسی خطای شبکه، توکن، URL کامل حاوی توکن و اطلاعات کاربران واقعی را در گزارش خطا قرار ندهید.
