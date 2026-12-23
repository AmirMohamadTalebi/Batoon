# نمونهٔ آفلاین: رباتِ دو‌بخشی راهنما و پشتیبانی

برای بزرگ‌تر شدن ربات لازم نیست همهٔ فرمان‌ها را در یک فایل بنویسید. در این تمرین بخش «راهنما» و بخش «پشتیبانی» هر کدام Router خودشان را دارند. هر دو را در یک App جمع می‌کنیم، بدون اینکه برای هر بخش بات جدا یا توکن دیگری بسازیم.

| اسم | کارش در این مثال چیست؟ |
| --- | --- |
| `Router` | تعیین می‌کند هر فرمان به کدام تابع برسد و با چه شرطی. |
| `Bot` | پیام خروجی را برای API آماده می‌کند. در تمرین، مقصدش ساختگی است. |
| `App` | بات و بخش‌ها را کنار هم قرار می‌دهد و پیام ورودی را به مسیر درست می‌رساند. |

## ۱. ماژول راهنما: `help_routes.py`

```python
import batoon as bt


def build_help():
    router = bt.Router()

    @router.command("help", filter=bt.filters.private, description="راهنمای ربات")
    async def show_help(message):
        await message.answer("به راهنمای ربات خوش آمدید.")

    return router
```

## ۲. ماژول پشتیبانی: `support_routes.py`

برای این تمرین، فقط شناسه‌های آزمایشی که در فهرست آمده‌اند در چت خصوصی پاسخ می‌گیرند. اعداد را از متن پیام یا نویسندهٔ نقل‌قول نگیرید. فیلتر با **فرستندهٔ فعلی** پیام کار می‌کند، نه نویسندهٔ پیام اصلی‌ای که کسی فوروارد کرده است.

```python
import batoon as bt


def build_support(allowed_ids, *, alias="contact"):
    router = bt.Router()
    can_use_support = bt.filters.private & bt.filters.sender_ids(*allowed_ids)

    @router.command("support", aliases=alias, filter=can_use_support)
    async def show_support(message):
        await message.answer("بخش آزمایشی پشتیبانی آماده است.")

    return router
```

`private` یک فیلتر آماده است؛ `sender_ids(...)` فیلتر را از روی فهرست شما می‌سازد. `&` یعنی هر دو شرط باید درست باشند. فهرست خالی به کسی اجازهٔ عبور نمی‌دهد. این دو شرط جای اعتبارسنجی ورودی یا بررسی مجوز عملیات واقعی را نمی‌گیرند.

## ۳. اتصال بخش‌ها: `modular_bot.py`

پیش از افزودن پشتیبانی، عمداً نام جایگزین `help` را هم امتحان می‌کنیم. چون راهنما قبلاً آن نام را گرفته، پیش‌نمایش یک تعارض نشان می‌دهد. بعد به جای آن از `contact` استفاده می‌کنیم. نام‌های جایگزین و نام‌های اصلی هر دو می‌توانند با هم تداخل داشته باشند.

```python
import asyncio
import json

import batoon as bt
import httpx

from help_routes import build_help
from support_routes import build_support


def attach(app, router):
    conflicts = app.include_conflicts(router)
    if conflicts:
        raise ValueError(f"Router conflict: {conflicts[0].kind}")
    app.include_router(router)


async def run_demo():
    calls = []

    def fake_bale(request):
        method = request.url.path.rsplit("/", 1)[-1]
        if method != "sendMessage":
            raise AssertionError(f"Unexpected request: {method}")
        body = json.loads(request.content)
        calls.append((method, body))
        return httpx.Response(200, json={
            "ok": True,
            "result": {
                "message_id": 100 + len(calls),
                "chat": {"id": body["chat_id"], "type": "private"},
                "text": body["text"],
            },
        })

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(fake_bale), trust_env=False,
    ) as http:
        app = bt.App(bt.Bot("SYNTHETIC_ONLY", http_client=http))
        attach(app, build_help())
        conflicts = app.include_conflicts(build_support((7,), alias="help"))
        attach(app, build_support((7,)))
        summary = app.route_summary()
        menu = app.command_menu()

        samples = (
            ("/help", 8, "private", None),
            ("/support", 7, "private", None),
            ("/contact", 7, "private", None),
            ("/support", 8, "private", None),
            ("/support", 7, "group", None),
            ("/support", 8, "private", {"id": 7, "is_bot": False}),
        )
        for n, (text, sender, chat_type, forwarded_author) in enumerate(samples, 1):
            message = {
                "message_id": n, "text": text,
                "chat": {"id": sender if chat_type == "private" else -100, "type": chat_type},
                "from": {"id": sender, "is_bot": False},
            }
            if forwarded_author is not None:
                message["forward_from"] = forwarded_author
            await app.dispatch({"update_id": n, "message": message})

    return conflicts, summary, menu, calls


if __name__ == "__main__":
    conflicts, summary, menu, calls = asyncio.run(run_demo())
    print("تداخل نمونه:", [(item.kind, item.count) for item in conflicts])
    print("بخش‌ها:", summary.included_routers, "کلیدهای فرمان:", summary.command_keys)
    print("پیش‌نمایش منو:", [entry.command for entry in menu])
    for _, body in calls:
        print(body["text"])
```

پس از [نصب Batoon](../quickstart.md)، هر سه فایل را در یک پوشه ذخیره کنید و از همان پوشه اجرا کنید:

- ویندوز (PowerShell): `.\.venv\Scripts\python.exe modular_bot.py`
- لینوکس و macOS (Bash): `./.venv/bin/python modular_bot.py`

انتظار داریم **یک تداخل فرمان**، **دو بخش** و **سه کلید فرمان** ببینیم. سه پیام خروجیِ ساختگی داریم: راهنما، پشتیبانی و همان پاسخ پشتیبانی از نام جایگزینش. درخواست از گروه، شناسهٔ خارج از فهرست و پیامی که فرستنده‌اش خارج از فهرست است (حتی اگر نویسندهٔ اصلی مجاز باشد) پاسخ نمی‌گیرند. هیچ حساب واقعی یا توکنی لازم نیست.

## از تمرین تا پروژهٔ واقعی

- `include_conflicts(...)` فقط تداخل‌های ثبت مسیرها را پیش‌نمایش می‌دهد؛ شرط‌ها را اجرا نمی‌کند. اگر دو فیلتر پیام هم‌زمان بتوانند یک پیام را بگیرند، نبود تعارض به معنی مناسب بودن ترتیب آن‌ها نیست. [ترتیب انتخاب مسیر](../routing.md) را جدا بررسی کنید. `include_router(...)` مسیرهای ثبت‌شده را هنگام افزودن کپی می‌کند؛ ثبت فرمان جدید در Router جداگانه بعد از افزودن، App موجود را به‌روز نمی‌کند.
- `route_summary()` نام مسیر، شناسهٔ کاربر یا متن پیام را گزارش نمی‌کند. اینجا سه کلید داریم چون `/support` و نام جایگزین `/contact` دو کلیدند، هرچند یک تابع دارند.
- `command_menu()` فقط پیش‌نمایش محلی است. فقط `/help` توضیح دارد؛ `/support` و نام جایگزینش در این پیش‌نمایش نیستند. نداشتن توضیح، مسیر را خصوصی یا غیرفعال نمی‌کند. **فقط اگر عمداً قصد تغییر منوی سراسری یک بات واقعی را دارید**، در کد async پروژه پس از بازبینی منو جداگانه `await app.publish_command_menu()` را فراخوانی کنید. این فراخوانی می‌تواند منوی قبلی را جایگزین کند و در تمرین بالا اجرا نمی‌شود.
- در پروژهٔ واقعی، شناسه و نقش را از تنظیمات معتبر پروژه بگیرید و پیش از عملیات حساس، اختیار همان عملیات را جداگانه بررسی کنید. برای ورودی webhook هم [اعتبار ورودی را جداگانه بررسی کنید](../updates.md#webhook).
