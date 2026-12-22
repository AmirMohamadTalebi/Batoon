# اولین پروژه: بازوی پشتیبانی، بدون اتصال به بله

در این تمرین پنج اتفاق را روی کامپیوتر خودتان شبیه‌سازی می‌کنید: فرمان «شروع»، فشردن دکمهٔ «وضعیت»، فرستادن «پیگیری»، ویرایش پیام و یک خطای آزمایشی. خبری از حساب بله، توکن واقعی، اطلاعات کاربران یا ارسال پیام نیست.

اگر فقط می‌خواهید یک پروژهٔ ساده با تست آمادهٔ `/start` بسازید، از [گزینهٔ `init --with-test`](quickstart.md#cli-init-with-test) شروع کنید. این تمرین علاوه بر فرمان، دکمه و خطا را هم شبیه‌سازی می‌کند.

## ۱. فایل را بسازید و اجرا کنید

اگر هنوز Batoon را نصب نکرده‌اید، یکی از [روش‌های نصب](quickstart.md#choose-install) را انتخاب کنید. **گرفتن توکن یا دانلود جداگانهٔ کد منبع لازم نیست.** کد زیر را با نام `helpdesk_demo.py` و کدگذاری UTF-8 در پوشه‌ای ذخیره کنید که `.venv` نصب‌شده را در آن ساخته‌اید. فرمان را هم از همان پوشه اجرا کنید.

- ویندوز (PowerShell): `.\.venv\Scripts\python.exe helpdesk_demo.py`
- لینوکس و macOS (Bash): `./.venv/bin/python helpdesk_demo.py`

پس از نصب وابستگی‌ها، تمرین بدون اینترنت اجرا می‌شود. برای فرستادن فرمان‌ها به بله نروید؛ خود برنامه همهٔ رویدادهای نمونه را یکی‌یکی تحویل می‌دهد و سپس بسته می‌شود.

```python
import asyncio
import json
import os
from unittest.mock import patch

import batoon as bt
import httpx

CHAT = {"id": 42, "type": "private"}  # گفت‌وگوی ساختگی


def message_event(update_id, message_id, text, *, edited=False):
    key = "edited_message" if edited else "message"
    return {"update_id": update_id, key: {
        "message_id": message_id, "chat": CHAT, "text": text,
    }}


async def run_demo():
    requests = []

    def fake_bale(request):
        method = request.url.path.rsplit("/", 1)[-1]
        data = json.loads(request.content)
        requests.append((method, data))
        if method == "answerCallbackQuery":
            result = True
        elif method == "sendMessage":
            if data.get("reply_to_message_id") == 4:
                return httpx.Response(429, json={
                    "ok": False, "error_code": 429, "description": "demo only",
                    "parameters": {"retry_after": 2},
                })
            print("پاسخ آزمایشی:", data["text"])
            result = {"message_id": 50, "chat": CHAT, "text": data["text"]}
        else:
            raise AssertionError(f"Unexpected demo method: {method}")
        return httpx.Response(200, json={"ok": True, "result": result})

    transport = httpx.MockTransport(fake_bale)
    async with httpx.AsyncClient(transport=transport, trust_env=False) as http:
        with patch.dict(os.environ, {"BATOON_DEMO_TOKEN": "SYNTHETIC_ONLY"}):
            app = bt.App.from_env("BATOON_DEMO_TOKEN", http_client=http)

        @app.command("start")
        async def start(message):
            menu = bt.InlineKeyboard().row(bt.InlineButton.callback("وضعیت", "status"))
            await message.reply("به پشتیبانی خوش آمدید.", reply_markup=menu)

        @app.callback("status")
        async def status(callback):
            await callback.answer("دکمه دریافت شد.")
            if callback.message is not None:
                keyboard = bt.ReplyKeyboardMarkup().row("پیگیری")
                await callback.message.reply("برای پیگیری دکمه را بزنید.", reply_markup=keyboard)

        @app.on_message(bt.filters.text("پیگیری"))
        async def follow_up(message):
            await message.reply("این درخواست آزمایشی در صف است.")

        @app.on_edited_message
        async def edited(message):
            print(f"ویرایش آزمایشی: رویداد {message.update_id}، پیام {message.message_id}")

        events = [
            message_event(101, 1, "/start"),
            {"update_id": 102, "callback_query": {
                "id": "demo-click", "data": "status",
                "message": {"message_id": 50, "chat": CHAT},
            }},
            message_event(103, 3, "پیگیری"),
            message_event(104, 3, "پیگیری", edited=True),
            message_event(105, 4, "پیگیری"),
            message_event(106, 5, "متن دیگر"),
        ]
        for event in events:
            try:
                await app.dispatch(event)
            except bt.APIError as error:
                print(f"خطای آزمایشی رویداد {event['update_id']}: {error.status_code}؛ "
                      f"زمان انتظار: {error.retry_after} ثانیه. ارسال تکرار نشد.")
    return requests


if __name__ == "__main__":
    asyncio.run(run_demo())
```

## ۲. نتیجه را بخوانید

خروجی باید به همین ترتیب باشد:

```text
پاسخ آزمایشی: به پشتیبانی خوش آمدید.
پاسخ آزمایشی: برای پیگیری دکمه را بزنید.
پاسخ آزمایشی: این درخواست آزمایشی در صف است.
ویرایش آزمایشی: رویداد 104، پیام 3
خطای آزمایشی رویداد 105: 429؛ زمان انتظار: 2 ثانیه. ارسال تکرار نشد.
```

- **App و env:** `env` یعنی تنظیمی بیرون از کد برنامه. این تمرین با `patch.dict` یک مقدار ساختگی را موقتاً در `BATOON_DEMO_TOKEN` می‌گذارد، `App.from_env` آن را می‌خواند و بعد متغیر به وضعیت قبلی برمی‌گردد. هیچ توکن واقعی خوانده نمی‌شود. `App` یک `Bot` برای ارتباط و یک `Router` برای انتخاب تابع درست کنار هم می‌گذارد.
- **Router و فیلتر:** خط‌هایی که با `@app...` شروع می‌شوند، قانون‌های مسیریابی‌اند. مثلاً `bt.filters.text("پیگیری")` فقط با همان متن منطبق می‌شود؛ «متن دیگر» پاسخی ندارد. `app.dispatch` یعنی «فقط این یک رویداد را به Router بده». این برنامه از `app.run()` استفاده نمی‌کند، چون نمی‌خواهد پیام واقعی بگیرد.
- **دو دکمه، دو نوع ورودی:** دکمهٔ اینلاین «وضعیت» کنار پیام است و با هر کلیک، دادهٔ `status` را به تابع `status` می‌دهد. `callback.answer` دریافت کلیک را تأیید می‌کند. دکمهٔ منوی پاسخ «پیگیری» یک **پیام متنی** می‌سازد، نه callback؛ همان فیلتر متن آن را می‌گیرد.
- **ویرایش و شناسه‌ها:** `update_id` شمارهٔ یک رویداد است، `message_id` شمارهٔ پیام و `chat.id` شناسهٔ گفت‌وگو. در مثال، رویداد ۱۰۳ و ویرایش ۱۰۴ هر دو به پیام ۳ مربوط‌اند. ویرایش با اینکه متن «پیگیری» دارد، مسیر پیام تازه را دوباره اجرا نمی‌کند. این شناسه‌ها برای تشخیص مسیر و گزارش پاک‌سازی‌شده مفیدند؛ جای مجوز یا احراز هویت نیستند.
- **آزمایش و خطا:** `MockTransport` به‌جای شبکه، درخواست را به `fake_bale` می‌دهد. پاسخ ساختگی ۴۲۹ به `APIError` تبدیل می‌شود. `retry_after` فقط می‌گوید چقدر باید صبر کرد؛ کتابخانه خودکار پیام را نمی‌فرستد. در کار واقعی، قطع اتصال هم لزوماً به‌معنی نرسیدن پیام نیست. [کلاینت و لاگ امن](client.md#safe-logging) و [رفع خطاهای رایج](troubleshooting.md) را ببینید.

این تمرین خطای ساختگی را نشان می‌دهد، اما ذخیره‌سازی، دریافت دوبارهٔ یک رویداد یا توقف و راه‌اندازی مجدد را آزمایش نمی‌کند. برای آن مرحله، [آزمون آفلاین توقف و بازیابی](testing.md#offline-restart) را ببینید.

## ۳. اگر بعداً ربات‌ساز گرافیکی داشته باشیم

جدول زیر **طرح یک ابزار آینده** است، نه قابلیت منتشرشدهٔ Batoon. همین برنامهٔ متنی نشان می‌دهد هر انتخاب در رابط گرافیکی به چه چیزی در کتابخانه وصل می‌شود.

| چیزی که در تمرین دیدید | معادل پیشنهادی در ربات‌ساز |
| --- | --- |
| App، Bot و env | صفحهٔ «تنظیم بازو» یک App برای همان پروژه می‌سازد. توکن فقط در محل امن تنظیمات اجرا می‌ماند، نه در فایل پروژه یا پیش‌نمایش. |
| Router و فیلتر | بلوک شروع «فرمان»، «کلیک»، «پیام» یا «ویرایش» مسیر را انتخاب می‌کند. بلوک شرط می‌تواند «متن دقیقاً پیگیری است» باشد. |
| دکمهٔ اینلاین و منوی پاسخ | فرم دکمه مشخص می‌کند خروجی کلیک «callback» است یا «متن». این دو را به بلوک ورودی مناسب وصل می‌کنید. |
| شناسه‌های رویداد و گزارش خطا | پیش‌نمایش نشان می‌دهد کدام بلوک با چه رویداد ساختگی اجرا شد و کجا متوقف شد، بدون نشان دادن توکن یا متن خصوصی. |
| `MockTransport` و `app.dispatch` | دکمهٔ «پیش‌نمایش» دادهٔ ساختگی را به همان مسیرها می‌دهد، ولی درخواست‌ها را به بله نمی‌فرستد. ابزار آینده باید اتصال بلوک‌ها و نوع ورودی را پیش از اجرا بررسی کند. |

برای یک تمرین کوتاه، متن «پیگیری» را **هم در دکمه، هم در فیلتر و هم در پیام‌های ساختگی** به «وضعیت سفارش» تغییر دهید. دوباره برنامه را اجرا کنید؛ مسیر ویرایش همچنان نباید پاسخ «در صف» بفرستد. برای ادامه، [مفاهیم پایه](concepts.md) و [آزمایش ربات بدون شبکه](testing.md) را بخوانید.
