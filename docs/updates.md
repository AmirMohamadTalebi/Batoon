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

بدون OffsetStore، موقعیت فقط در حافظهٔ اجرای جاری است. خطای هندلر polling را متوقف می‌کند و موقعیت از آپدیت خطادار عبور نمی‌کند. اگر برنامه پس از انجام کار هندلر و پیش از ذخیره متوقف شود، همان آپدیت ممکن است دوباره برسد. برای کارهایی که نباید دوبار انجام شوند، `update_id` را همراه با نتیجهٔ پردازش ثبت کنید.

## ثبت خطای هندلر در polling

به `on_error=` یک تابع ناهمگام بدهید که `update_id` و خطای پردازش همان آپدیت را می‌گیرد. این مثال شناسهٔ آپدیت و traceback را در لاگ ثبت می‌کند. آن را کنار کلاینت و Router موجودتان استفاده کنید.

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

در سرور وب، بدنهٔ JSON درخواست را به Router بدهید. این تابع نمونه را در مسیر POST سرور خود فراخوانی کنید.

```python
async def handle_webhook(payload: dict):
    await router.dispatch(bot, payload, username="MyBot")
```

ثبت، بررسی و حذف webhook از طریق کلاینت در دسترس است.

```python
await bot.call("setWebhook", url="https://example.com/bale")
info = await bot.call("getWebhookInfo")
print(info["url"])
# برای تغییر صریح از webhook به polling
await bot.call("deleteWebhook")
```

ساخت مسیر HTTP، مدیریت دسترسی و کد پاسخ بر عهدهٔ برنامهٔ میزبان است. برای تشخیص تحویل تکراری، می‌توانید از `update_id` استفاده کنید. اگر webhook فعال باشد، Batoon هنگام شروع polling خطا می‌دهد.
