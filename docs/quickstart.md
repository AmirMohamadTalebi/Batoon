# نصب و اولین ربات

به Python 3.11 یا جدیدتر نیاز دارید. در ریشهٔ مخزن نصب کنید.

```powershell
python -m pip install -e .
```

در بله از `@botfather` توکن بازو بگیرید. در PowerShell آن را برای همان نشست تنظیم کنید.

```powershell
$env:BALE_BOT_TOKEN = "توکن بازو"
```

در فایل `bot.py` این کد را بنویسید.

```python
import os

import batoon as bt

router = bt.Router()


@router.command("start")
async def start(message: bt.Message):
    await message.reply("سلام!")


bt.run_polling(bt.Bot(os.environ["BALE_BOT_TOKEN"]), router)
```

```powershell
python bot.py
```

گفت‌وگو با بازو را باز کنید و `/start` بفرستید. `run_polling` تا وقتی برنامه را متوقف کنید، آپدیت‌ها را دریافت می‌کند. اگر بازو از قبل webhook دارد، راهنمای [دریافت آپدیت](updates.md) را ببینید.

می‌توانید نوع ورودی هندلر را برای تکمیل خودکار ادیتور بنویسید. در مثال بالا `bt.Message` اختیاری است. سبک `import batoon as bt` به همهٔ مدل‌های عمومی با یک import دسترسی می‌دهد.

## وقتی /start می‌فرستید چه اتفاقی می‌افتد؟

1. `bt.Bot(...)` توکن را می‌گیرد و درخواست‌های ربات را به بله می‌فرستد.
2. `bt.run_polling(bot, router)` پیام‌های تازه را از بله می‌گیرد و به Router می‌دهد.
3. `@router.command("start")` به Router می‌گوید برای پیام `/start` تابع `start` را صدا کند. به تابع یک مدل `Message` می‌رسد. مثلاً `message.text` متن و `message.chat.id` شناسهٔ گفتگو است.
4. `await message.reply("سلام!")` پاسخ را در همان گفتگو می‌فرستد. `await` یعنی این تابع تا آماده شدن نتیجهٔ درخواست بله صبر می‌کند و حلقهٔ رویداد می‌تواند در این فاصله کارهای دیگر را انجام دهد.

برای اینکه ربات به پیام‌های عادی هم جواب بدهد، این تابع را **قبل از** خط `bt.run_polling(...)` اضافه کنید.

```python
@router.on_message
async def echo(message: bt.Message):
    if message.text is not None:
        await message.reply(message.text)
```

حالا یک جملهٔ معمولی بفرستید. ربات همان جمله را پاسخ می‌دهد و `/start` همچنان پیام خوش‌آمد می‌فرستد. قدم بعدی [پیام‌ها و مسیریابی](routing.md) است.
