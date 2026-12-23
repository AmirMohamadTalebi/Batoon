# پایش بازو و توقف برنامهٔ ناهمگام

روشن بودن فرایند با پاسخ دادن بازو به بله یکی نیست. از بیرون برنامه فقط به «پردازش هنوز زنده است» تکیه نکنید و برای سنجش آن یک polling دوم یا `get_updates()` دستی روی همان توکن راه نیندازید. این راهنما برای پایش و توقف همان دریافت‌کننده است؛ [پیکربندی دریافت و بازیابی موقعیت](running-reliably.md) جداگانه توضیح داده شده است.

## چه چیزی را پایش کنیم؟

ابتدا برای سرویس خود چند وضعیت عملی تعریف کنید. Batoon این وضعیت‌ها را به‌عنوان API سلامت یا endpoint آماده ارائه نمی‌کند؛ نام‌ها برای گزارش میزبان شما هستند:

| مشاهده | تفسیر و قدم بعدی |
| --- | --- |
| فرایند شروع شده ولی هنوز دریافت‌کننده آماده نیست | فقط «در حال شروع» گزارش کنید. اجرای فرایند به معنی معتبر بودن هویت بازو یا غیرفعال بودن وب‌هوک نیست. |
| دریافت‌کننده فعال است ولی پیام تازه‌ای نیامده | سکوت در long polling طبیعی است. اگر لازم است دریافت سالم را جدا بسنجید، از ابزار مشاهدهٔ مسیر **همان دریافت‌کننده** استفاده کنید، نه خواندن موازی صف. |
| خطای هندلر | `on_error(update_id, error)` رویداد و خطای پردازش آن را گزارش می‌دهد؛ خطای شروع، توقف عادی و همهٔ خطاهای HTTP را از این callback انتظار نداشته باشید. خاتمهٔ خودِ کار polling را نیز جداگانه رصد کنید. |
| توقف برنامه یا نتیجهٔ بیرونی نامعلوم | زمان، علت کلی و شناسهٔ رویداد لازم را در گزارش محدود ثبت کنید؛ ارسال قبلی یا تراکنش SQLite را صرفاً با مشاهدهٔ لغو، انجام‌نشده فرض نکنید. |

برای تصویر محلیِ پس از اختلال می‌توانید `await stores.offsets.inspect_checkpoint()` را در مدل polling و `await stores.receipts.counts()` را در مدل وب‌هوک بخوانید؛ هیچ‌کدام درخواست بله، تحویل پیام یا سلامت کامل سرویس را نمی‌سنجند. شمار `uncertain` برای صف بررسی انسانی مفید است، نه مجوز اجرای دوباره. شمارش همهٔ رسیدهای یک پروژه را از مسیر هر درخواست وب‌هوک صدا نزنید. [دفتر رسید](webhook-receipts.md) · [لاگ امن](client.md#safe-logging)

## توقف یک کار polling در برنامهٔ ناهمگام

در فایل مستقل معمولاً `Ctrl+C` کافی است. در برنامه‌ای که خودش حلقهٔ رویداد دارد، `app.start()` را به‌صورت کار ناهمگام نگه دارید تا میزبان بتواند همان کار را لغو کند. **ابتدا درخواست توقف بدهید و پایان کار را با `await` مشاهده کنید؛ سپس کلاینتی را که خودتان تزریق کرده‌اید ببندید.** شروع یک poller جدید پیش از پایان قبلی، روش توقف نیست.

این نمونه فقط یک دریافت منتظر را شبیه‌سازی می‌کند. پس از [نصب Batoon](quickstart.md)، آن را با نام `shutdown_demo.py` کنار `.venv` ذخیره کنید و با پایتون همان محیط اجرا کنید؛ PowerShell: `.\.venv\Scripts\python.exe shutdown_demo.py`، Bash: `./.venv/bin/python shutdown_demo.py`. همهٔ درخواست‌ها ساختگی‌اند و به هیچ حساب یا توکن واقعی نیاز نیست.

```python
import asyncio

import batoon as bt
import httpx


async def run_demo():
    methods = []
    waiting = asyncio.Event()
    request_finished = asyncio.Event()

    async def fake_bale(request):
        method = request.url.path.rsplit("/", 1)[-1]
        methods.append(method)
        if method == "getWebhookInfo":
            result = {"url": ""}
        elif method == "getMe":
            result = {"id": 123, "is_bot": True, "first_name": "نمونه"}
        elif method == "getUpdates":
            waiting.set()
            try:
                # عمداً پاسخی نمی‌سازیم: دریافت تا زمان توقف در انتظار است.
                await asyncio.Event().wait()
            finally:
                request_finished.set()
            raise AssertionError("This synthetic request should be cancelled.")
        else:
            raise AssertionError(f"Unexpected request: {method}")
        return httpx.Response(200, json={"ok": True, "result": result})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(fake_bale), trust_env=False,
    ) as http:
        app = bt.App(bt.Bot("SYNTHETIC_ONLY", http_client=http))
        poll = asyncio.create_task(app.start())
        try:
            await asyncio.wait_for(waiting.wait(), timeout=5)
        finally:
            if not poll.done():
                poll.cancel()
            try:
                await poll  # خطای عملیاتیِ دیگر را پنهان نکنید.
            except asyncio.CancelledError:
                pass

        assert request_finished.is_set()
        assert not http.is_closed  # کلاینت تزریقی هنوز در اختیار میزبان است.

    assert http.is_closed
    return methods


if __name__ == "__main__":
    methods = asyncio.run(run_demo())
    print("دریافت ساختگی متوقف شد و کلاینت میزبان بسته شد.")
    print("درخواست‌های ساختگی:", ", ".join(methods))
```

این تمرین نشان می‌دهد دریافتِ منتظر متوقف و کلاینت میزبان بسته می‌شود؛ **تمام‌شدن امن یک هندلرِ مشغول، ارسال موفق یا بازگشت عملیات درحال‌اجرا را تضمین نمی‌کند**. لغو ناهمگام ممکن است وسط هندلر اتفاق بیفتد. اگر میزبان شما باید اجازه دهد کار جاری تمام شود، برای برنامهٔ خود راه بستن ورودی و انتظار محدود برای عملیات‌های جاری طراحی کنید؛ `App.start()` گزینهٔ آماده‌ای برای تضمین پایان همهٔ هندلرها و اثرهای بیرونی ندارد. در توقف عادی یا خطا، `app.start()` فقط HTTP client متعلق به خودش را می‌بندد؛ برای HTTP client تزریقی خروج از `async with` خودتان مسئولیت بستن را انجام می‌دهد.

بعد از توقف، برای شروع دوباره مطمئن شوید همان بازو، مسیر و کلید پروژه را دارید. اگر دربارهٔ اثر آخرین رویداد مطمئن نیستید، قبل از تکرار آن را در مقصد مجاز بررسی کنید. فقط چیزی را در گزارش پایان کار ثبت کنید که واقعاً مشاهده کرده‌اید.
