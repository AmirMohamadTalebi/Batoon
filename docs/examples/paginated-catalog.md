# نمونهٔ آفلاین: کاتالوگ سه‌صفحه‌ای و پیش‌نمایش منوی فرمان

این تمرین ۱۸ کالا با **نام ساختگی** دارد. فرمان `/catalog` صفحهٔ اول را در گفت‌وگوی خصوصی مجاز نشان می‌دهد. دکمهٔ «بعدی» همان پیام را به صفحهٔ دوم می‌برد و دکمهٔ کالا فقط نام آن را نشان می‌دهد: خرید، پرداخت و ارسال پیام به کس دیگری در کار نیست.

پس از [نصب Batoon](../quickstart.md)، کد را با نام `catalog_demo.py` کنار `.venv` ذخیره کنید و از همان پوشه به کمک پایتون همان محیط اجرا کنید:

- ویندوز (PowerShell): `.\.venv\Scripts\python.exe catalog_demo.py`
- لینوکس و macOS (Bash): `./.venv/bin/python catalog_demo.py`

هیچ‌جا توکن واقعی وارد نکنید و در بله هم چیزی نفرستید. `MockTransport` همهٔ پاسخ‌های بله را داخل همین برنامه می‌سازد.

```python
import asyncio
import json

import batoon as bt
import httpx

CHAT_ID = 42
USER_ID = 7
ITEMS = {str(n): f"کالای آزمایشی {n}" for n in range(1, 19)}
ITEMS_PER_PAGE = 8
PAGE_COUNT = (len(ITEMS) + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE


def keyboard_for(page):
    buttons = [
        bt.InlineButton.callback(label, f"catalog-item:{code}")
        for code, label in ITEMS.items()
    ]
    return bt.InlineKeyboard.paginate(
        buttons, namespace="catalog-page", page=page, page_size=ITEMS_PER_PAGE,
    )


def allowed(chat, sender):
    return (
        chat.type == "private" and chat.id == CHAT_ID
        and sender is not None and type(sender.id) is int
        and sender.id == USER_ID and sender.is_bot is False
    )


def build_app(http):
    app = bt.App(bt.Bot("SYNTHETIC_ONLY", http_client=http))
    active_message_id = None

    def may_click(callback):
        message = callback.message
        return (
            message is not None
            and message.message_id == active_message_id
            and allowed(message.chat, callback.sender)
        )

    @app.command("catalog", description="دیدن کاتالوگ آزمایشی")
    async def open_catalog(message):
        nonlocal active_message_id
        if allowed(message.chat, message.sender):
            sent = await message.reply(
                f"کاتالوگ: صفحهٔ 1 از {PAGE_COUNT}", reply_markup=keyboard_for(1),
            )
            active_message_id = sent.message_id

    @app.callback_group("catalog-page")
    async def turn_page(callback, value):
        if not may_click(callback):
            await callback.answer("این کاتالوگ در دسترس نیست.")
            return
        if not (len(value) <= len(str(PAGE_COUNT)) and value.isascii() and value.isdecimal()):
            await callback.answer("شمارهٔ صفحه معتبر نیست.")
            return
        page = int(value)
        if not 1 <= page <= PAGE_COUNT:
            await callback.answer("شمارهٔ صفحه معتبر نیست.")
            return

        if await callback.answer():  # تأیید کلیک، جدا از ویرایش پیام
            await callback.edit_text(
                f"کاتالوگ: صفحهٔ {page} از {PAGE_COUNT}", reply_markup=keyboard_for(page),
            )

    @app.callback_group("catalog-item")
    async def show_item(callback, value):
        if not may_click(callback):
            await callback.answer("این کاتالوگ در دسترس نیست.")
            return
        await callback.answer(ITEMS.get(value, "این کالا در کاتالوگ نیست."))

    return app


async def run_demo():
    calls = []
    chat = {"id": CHAT_ID, "type": "private"}
    user = {"id": USER_ID, "is_bot": False}
    attached = {"message_id": 100, "chat": chat, "from": {"id": 900, "is_bot": True}}

    def fake_bale(request):
        method = request.url.path.rsplit("/", 1)[-1]
        body = json.loads(request.content)
        calls.append((method, body))
        if method == "sendMessage":
            result = {**attached, "text": body["text"]}
        elif method in {"answerCallbackQuery", "editMessageText"}:
            result = True
        else:
            raise AssertionError(f"Unexpected catalog request: {method}")
        return httpx.Response(200, json={"ok": True, "result": result})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(fake_bale), trust_env=False,
    ) as http:
        app = build_app(http)
        menu = app.command_menu()  # پیش‌نمایش؛ هیچ درخواستی نمی‌فرستد.
        assert not calls

        await app.dispatch({"update_id": 1, "message": {
            "message_id": 1, "chat": chat, "from": user, "text": "/catalog",
        }})

        for uid, data, sender, target in (
            (2, "catalog-page:2", user, attached),
            (3, "catalog-page:3", user, attached),
            (4, "catalog-item:17", user, attached),
            (5, "catalog-page:2", {"id": 8, "is_bot": False}, attached),
            (6, "catalog-page:999999999", user, attached),
            (7, "catalog-page:1", user, {**attached, "message_id": 101}),
        ):
            await app.dispatch({"update_id": uid, "callback_query": {
                "id": f"click-{uid}", "from": sender, "message": target, "data": data,
            }})

    return menu, calls


if __name__ == "__main__":
    menu, calls = asyncio.run(run_demo())
    print("پیش‌نمایش منو:", ", ".join(f"/{entry.command}" for entry in menu))
    for method, body in calls:
        if method in {"sendMessage", "editMessageText"}:
            print(body["text"])
        elif body.get("text"):
            print(body["text"])
```

خروجی باید پیش‌نمایش `/catalog`، صفحه‌های ۱، ۲ و ۳، نام کالای ۱۷ و سپس پیام‌های رد دسترسی، رد شماره و رد پیام قدیمی را نشان دهد.

## چه چیزی این مثال را قابل استفاده می‌کند؟

- **منوی فرمان:** توضیح در `@app.command(..., description=...)` کافی است تا فرمان در `app.command_menu()` دیده شود. این پیش‌نمایش محلی است. برای انتشار روی **بازوی واقعی و مجاز**، بعد از بازبینی کل فهرست، توسعه‌دهنده جداگانه `await app.bot.set_my_commands(menu)` را فراخوانی می‌کند؛ کل منو جایگزین می‌شود. در این تمرین عمداً چنین فراخوانی‌ای نداریم. ظاهر شدن فرمان در فهرست به کاربر مجوز دیدن کالا نمی‌دهد.
- **صفحه و کالا دو مسیرند:** `catalog-page:2` یعنی «صفحهٔ دوم»، و `catalog-item:17` یعنی «کالای دارای شناسهٔ ۱۷». صفحه‌بندی ردیف دکمه‌ها را می‌سازد، اما عدد دریافتی را باید خودتان بررسی کنید. روی دادهٔ callback به‌عنوان سند خرید یا دسترسی حساب نکنید. اگر کاتالوگ پویا باشد، هنگام کلیک فهرست مجاز همان کاربر را دوباره بسازید.
- **فرستندهٔ کلیک همان نویسندهٔ پیام نیست:** نویسندهٔ پیام بالای دکمه‌ها بازوست، اما اجازه از `callback.sender` و چت پیام متصل بررسی می‌شود؛ در این مثال فقط کاربر و گفت‌وگوی مشخص حق دسترسی دارند. شناسهٔ آخرین پیام هم در حافظه است؛ بعد از راه‌اندازی دوباره باید با `/catalog` کاتالوگ تازه‌ای باز شود. اگر از وب‌هوک استفاده می‌کنید، اصالت درخواست ورودی را در میزبان بررسی کنید؛ شرط روی شناسه جای آن را نمی‌گیرد.
- **یک پاسخ برای هر کلیک پردازش‌شده:** مسیر مجاز، نامعتبر یا بدون دسترسی فقط یک بار `callback.answer()` صدا می‌زند. بعد از دریافت تأیید صفحه، ویرایش درخواست جداگانه‌ای است؛ دریافت تکراری همان رویداد یا timeout تضمین «دقیقاً یک‌بار در شبکه» ندارد. [راهنمای callback](../callbacks.md#callback-groups) · [دکمه و صفحه‌بندی](../keyboard.md)
