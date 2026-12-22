# Polling و Webhook

## اجرای مستقل و اجرای async

اگر با App شروع کرده‌اید، از `app.run()` برای اجرای مستقل یا `await app.start()` در حلقهٔ رویداد موجود استفاده کنید؛ گزینه‌های polling یکسان‌اند. [راهنمای App](app.md).

```python
bt.run_polling(bot, router)
```

با `bt.run_polling(bot, router, timeout=45)` می‌توانید مدت انتظار دریافت را از پیش‌فرض ۲۰ ثانیه تغییر دهید. سایر گزینه‌ها مثل `offset_store=` و `on_error=` هم‌زمان قابل استفاده هستند. این تابع با `asyncio.run()` اجرا می‌شود و هنگام خروج کلاینت متعلق به Bot را می‌بندد. در برنامه‌ای که همین حالا حلقهٔ رویداد دارد، از این شکل استفاده کنید.

```python
async def run_bot(token):
    async with bt.Bot(token) as bot:
        await bt.start_polling(bot, router, timeout=20)
```

`timeout` مدت انتظار long polling برحسب ثانیه و باید مثبت باشد. خطای شبکه و پاسخ HTTP از نوع 5xx هنگام `getUpdates` تا سه بار با فاصلهٔ ۱، ۲ و ۴ ثانیه دوباره امتحان می‌شود. در حال حاضر `429` و خطاهای مرحلهٔ شروع به فراخواننده برمی‌گردند.

اگر در زمان دریافت آپدیت، سرور یا واسط شبکه به‌جای JSON یک صفحهٔ HTML یا پاسخ خالی برگرداند، وضعیت HTTP همچنان ملاک است: خطای ۵۰۲ یا ۵۰۳ طبق همان زمان‌بندی دوباره امتحان می‌شود، ولی ۴۲۹ بدون تلاش مجدد به برنامه برمی‌گردد. پاسخ ۲۰۰ با JSON نامعتبر یا غیرشیء، `ResponseError` است و تکرار نمی‌شود.

## دریافت دستی یک دسته آپدیت (پیشرفته)

اگر تازه شروع کرده‌اید، همان `app.run()` را به کار ببرید؛ خودش دریافت، اجرای هندلر و جلو بردن موقعیت را مدیریت می‌کند. `await bot.get_updates(...)` برای زمانی است که **خودتان تنها دریافت‌کنندهٔ بازو هستید**. این متد فقط یک درخواست می‌زند و نتیجه را به شکل `list[Update]`، به ترتیب پاسخ بله، برمی‌گرداند؛ هیچ هندلری را اجرا نمی‌کند، موقعیت را خودش جلو نمی‌برد، درخواست را تکرار نمی‌کند و تنظیم وب‌هوک را تغییر نمی‌دهد. آن را کنار polling فعال یا وب‌هوک همان بازو اجرا نکنید. برای تست بی‌خطر روی لپ‌تاپ نیازی به صف واقعی نیست؛ [راهنمای تست آفلاین](testing.md) را ببینید.

```python
# فقط روی بازوی آزمایشی بدون دریافت‌کنندهٔ دیگر، داخل یک تابع async:
batch = await bot.get_updates(limit=5, timeout=0)
for update in batch:
    print(update.update_id)  # محتوای خصوصی پیام را در لاگ ننویسید
```

- اگر `offset` ندهید، اولین آپدیت‌های تأییدنشده را می‌گیرید؛ این فراخوانی بعدی را خودکار انجام نمی‌دهد. اگر چیزی در صف نباشد، نتیجه `[]` است.
- **این متد همیشه فقط‌خواندنی نیست.** وقتی `offset=N` می‌فرستید، بله آپدیت‌های با شناسهٔ **کمتر از N** را تأیید می‌کند، حتی قبل از آن‌که کد شما پاسخ را پردازش کند. فقط پس از پردازش و ثبت موفق **تمام** دسته، در درخواست بعدی `max(u.update_id for u in batch) + 1` را بفرستید؛ روی دستهٔ خالی آن را محاسبه نکنید.
- **offset منفی** از انتهای صف می‌شمارد و بله آپدیت‌های قبل از آن نقطه را کنار می‌گذارد. برای پیش‌نمایش یا عیب‌یابی صف اصلی از آن استفاده نکنید.
- `limit` از ۱ تا ۱۰۰ است (پیش‌فرض بله ۱۰۰)؛ `timeout` مدت انتظار به ثانیه است. صفر برای درخواست فوری است. وقتی پارامتری ندهید، کتابخانه آن را در درخواست نمی‌فرستد.
- برای پیام تازه، پیام ویرایش‌شده یا callback، از `update.message`، `update.edited_message` یا `update.callback_query` استفاده کنید. نوع‌های ناشناخته در `update.raw` باقی می‌مانند؛ آن‌ها را اشتباهی پردازش‌شده فرض نکنید. اگر شکل پاسخ معتبر نباشد `ResponseError` دریافت می‌کنید. خطای محلی، تأیید احتمالی آپدیت‌ها در سمت سرور را برنمی‌گرداند.

[قرارداد رسمی getUpdates بله](https://docs.bale.ai/#getupdates)

## موقعیت دریافت و ری‌استارت

Polling آپدیت‌ها را به ترتیب `update_id` تحویل می‌دهد. بعد از هر dispatch موفق، موقعیت به `update_id + 1` می‌رسد. طبق [قرارداد getUpdates بله](https://docs.bale.ai/#getupdates)، درخواست بعدی با این offset، آپدیت‌های پیش از آن را تأیید می‌کند.

### ذخیرهٔ موقعیت با SQLite

برای ادامه دادن پس از راه‌اندازی دوباره، `SQLiteOffsetStore` را به `offset_store=` بدهید. Batoon دیتابیس را در اولین استفاده ایجاد می‌کند. در اجرای بعدی همان فایل را بدهید تا موقعیت ذخیره‌شده خوانده شود.

```python
import batoon as bt

store = bt.SQLiteOffsetStore("updates.sqlite3")
bt.run_polling(bot, router, offset_store=store)
```

در برنامهٔ ناهمگام هم می‌توانید همان شیء را به `await bt.start_polling(bot, router, offset_store=store)` بدهید. برای هر بازو فایل جدا بگذارید و برای هر بازو یک فرایند polling اجرا کنید. فایل SQLite فقط شناسهٔ آپدیت بعدی را نگه می‌دارد. مسیر نسبی از پوشهٔ اجرای برنامه محاسبه می‌شود.

### پیاده‌سازی ذخیره‌ساز دلخواه

در صورت نیاز می‌توانید رابط `OffsetStore` را با ذخیره‌ساز خودتان پیاده کنید. نمونهٔ زیر از یک فایل متنی برای یک فرایند استفاده می‌کند.

```python
import asyncio
from pathlib import Path


class FileOffsetStore:
    def __init__(self, path: Path):
        self.path = path

    async def load(self) -> int | None:
        try:
            value = await asyncio.to_thread(self.path.read_text, encoding="utf-8")
        except FileNotFoundError:
            return None
        return int(value)

    async def save(self, offset: int) -> None:
        def write():
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(str(offset), encoding="utf-8")
            temporary.replace(self.path)

        await asyncio.to_thread(write)


bt.run_polling(bot, router, offset_store=FileOffsetStore(Path("bot.offset")))
```

بدون OffsetStore، موقعیت فقط در حافظهٔ اجرای جاری است. خطای هندلر polling را متوقف می‌کند و موقعیت از آپدیت خطادار عبور نمی‌کند. اگر برنامه پس از انجام کار هندلر و پیش از ذخیره متوقف شود، همان آپدیت ممکن است دوباره برسد. برای کارهایی که نباید دوبار انجام شوند، `message.update_id` یا `callback.update_id` را همراه با نتیجهٔ پردازش و شناسهٔ بازوی مربوط ثبت کنید. این فیلد در پیام ورودیِ مستقل از Update یا پیام ارسال‌شده ممکن است None باشد؛ [راهنمای App](app.md).

## ثبت خطای هندلر در polling

به `on_error=` یک تابع ناهمگام بدهید که `update_id` و خطای پردازش همان آپدیت را می‌گیرد. این مثال شناسهٔ آپدیت و traceback را در لاگ ثبت می‌کند. پیش از فعال کردن لاگ شبکه، [راهنمای ثبت لاگ بدون افشای توکن](client.md#safe-logging) را ببینید. آن را کنار کلاینت و Router موجودتان استفاده کنید.

```python
import logging

import batoon as bt

logger = logging.getLogger("my_bot")


async def log_update_error(update_id: int, error: Exception) -> None:
    logger.error("Processing update %s failed", update_id, exc_info=error)


bt.run_polling(bot, router, on_error=log_update_error)
```

در برنامهٔ ناهمگام می‌توانید از `await bt.start_polling(bot, router, on_error=log_update_error)` استفاده کنید. بعد از گزارش، خطای اصلی همچنان به فراخواننده برمی‌گردد و polling متوقف می‌شود. موقعیت دریافت از آپدیت ناموفق عبور نمی‌کند. اگر تابع ثبت گزارش خودش خطا بدهد، خطای اصلی همچنان برمی‌گردد و خطای گزارش در زنجیرهٔ آن قابل مشاهده است. خطاهای دریافت شبکه و ذخیرهٔ offset از مسیر این تابع عبور نمی‌کنند.

## Webhook

وب‌هوک یعنی بله هر آپدیت را با درخواست HTTPS از نوع POST به مسیر برنامهٔ شما می‌فرستد. برخلاف polling، لازم نیست برنامه هر بار برای گرفتن آپدیت از بله پرس‌وجو کند. [تعریف وب‌هوک در مستندات بله](https://docs.bale.ai/#setwebhook).

### راه‌اندازی

۱. ابتدا در سرویس وب خود یک مسیر HTTPS بسازید که POST می‌پذیرد. Batoon خودش سرور وب، TLS یا احراز هویت این مسیر را راه‌اندازی نمی‌کند. اعتبار درخواست ورودی را در برنامهٔ میزبان بررسی کنید و سپس بدنهٔ JSON آن را به App یا Router بدهید:

```python
# app نمونهٔ bt.App است. این تابع را پس از بررسی درخواست ورودی اجرا کنید.
async def handle_webhook(payload: dict):
    await app.dispatch(payload, username="MyBot")
```

بدون App هم می‌توانید `await router.dispatch(bot, payload, username="MyBot")` را به کار ببرید. تصمیم دربارهٔ کد پاسخ HTTP، مدیریت خطا و رسیدگی به تحویل تکراری بر عهدهٔ برنامهٔ میزبان است. برای تشخیص تکرار، شناسهٔ `update_id` را ذخیره کنید.

۲. پس از آماده‌شدن مسیر، اگر polling بازوی شما فعال است آن را متوقف کنید. سپس یک بار، نه به ازای هر پیام، نشانی وب‌هوک را ثبت و نتیجه را بررسی کنید:

```python
import asyncio

import batoon as bt


async def main():
    async with bt.Bot.from_env() as bot:
        # نشانی نمونه را با نشانی واقعی مسیر برنامهٔ خودتان جایگزین کنید.
        if not await bot.set_webhook("https://example.com/bale"):
            raise RuntimeError("Webhook registration was not confirmed.")
        info = await bot.get_webhook_info()
        print("وب‌هوک فعال است:", info.is_active)


asyncio.run(main())
```

۳. اگر لازم است تنها وضعیت را ببینید، `await bot.get_webhook_info()` را به کار ببرید و `info.is_active` را بررسی کنید. مقدار `info.url` برای وب‌هوک غیرفعال رشتهٔ خالی است. این متد وضعیت را تغییر نمی‌دهد. اگر نشانی شامل یک مسیر یا پارامتر محرمانه است، کل URL را در لاگ چاپ نکنید.

### غیرفعال‌سازی و بازگشت به polling

اگر واقعاً می‌خواهید از وب‌هوک به polling برگردید، نخست `await bot.delete_webhook()` را اجرا کنید. در صورت موفقیت، با `get_webhook_info()` بررسی کنید که `is_active` برابر `False` باشد و بعد polling را آغاز کنید. این فراخوانی خودش polling را آغاز نمی‌کند. `set_webhook("")` نیز طبق قرارداد بله وب‌هوک را غیرفعال می‌کند؛ برای خوانایی، متد `delete_webhook()` را ترجیح دهید.

### متدها و خطاها

| متد | ورودی و نتیجه |
| --- | --- |
| `await bot.set_webhook(url: str) -> bool` | نشانی HTTPS با درگاه پیش‌فرض ۴۴۳ یا درگاه صریح ۴۴۳ یا ۸۸. مقدار `True` یعنی API ثبت را تأیید کرده است. |
| `await bot.get_webhook_info() -> WebhookInfo` | بدون پارامتر؛ وضعیت با `url: str` و `is_active: bool`. |
| `await bot.delete_webhook() -> bool` | بدون پارامتر؛ مقدار `True` یعنی API غیرفعال‌سازی را تأیید کرده است. |

نشانی نامعتبر پیش از ارسال درخواست خطای `ValueError` می‌دهد؛ اگر ورودی رشته نباشد، خطا `TypeError` است. شکست ارتباط `NetworkError`، رد درخواست توسط بله `APIError` و پاسخ خلاف قالب مستند `ResponseError` است. وضعیت فعال فقط یعنی API نشانی تنظیم‌شده‌ای دارد؛ در دسترس بودن مسیر و دریافت موفق آپدیت را جداگانه بررسی کنید.

Polling و وب‌هوک برای یک بازو هم‌زمان قابل استفاده نیستند. Batoon همچنان هنگام شروع polling با وب‌هوک فعال خطا می‌دهد و بدون دستور شما آن را حذف نمی‌کند. فراخوانی‌های خام `bot.call(...)` همچنان در دسترس‌اند.
