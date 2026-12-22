# Batoon

کتابخانهٔ ناهمگام پایتون برای ساخت بازو در بله، با مسیریابی فرمان‌ها، مدل پیام، کیبورد اینلاین، callback و long polling. به Python 3.11 یا جدیدتر نیاز دارد.

## نصب و اولین اجرا

از ریشهٔ مخزن نصب کنید و توکن دریافتی از `@botfather` را در PowerShell تنظیم کنید.

```powershell
python -m pip install -e .
$env:BALE_BOT_TOKEN = "توکن بازو"
```

کد زیر را در `bot.py` ذخیره کنید.

```python
import os

import batoon as bt

router = bt.Router()


@router.command("start")
async def start(message):
    await message.reply("سلام!")


bt.run_polling(bt.Bot(os.environ["BALE_BOT_TOKEN"]), router)
```

با `python bot.py` اجرا کنید و در بله `/start` بفرستید.

## مستندات

از [فهرست راهنما](docs/index.md) شروع کنید. برای باز کردن سایت فارسی با منو و جست‌وجو، از ریشهٔ پروژه اجرا کنید.

```powershell
python -m pip install -r requirements-docs.txt
python -m mkdocs serve
```

سایت محلی روی [localhost:8000](http://127.0.0.1:8000/) باز می‌شود.

## آزمایش کتابخانه

بدون توکن واقعی اجرا کنید:

```bash
python -m unittest discover -s tests -v
```

[راهنمای آزمایش بدون شبکه](docs/testing.md)
