# نمونهٔ آفلاین: اشتراک اختیاری مخاطب یا مکان

کاربر فقط در گفت‌وگوی خصوصی با `/share` منوی «ارسال مخاطب»، «ارسال مکان» و «انصراف» را باز می‌کند. بازو قبل از نمایش دکمه توضیح می‌دهد که اشتراک اختیاری است و داده را ذخیره یا فوروارد نمی‌کند. نمایش منو چیزی از گوشی نمی‌گیرد؛ کاربر در برنامهٔ بله یکی از دکمه‌ها را انتخاب می‌کند و فرستادن داده را خودش تأیید می‌کند. این تمرین همان رویدادهای دریافتی را با دادهٔ ساختگی شبیه‌سازی می‌کند.

پس از [نصب Batoon](../quickstart.md)، کد را با نام `share_demo.py` کنار `.venv` ذخیره کنید و از همان پوشه با `.\.venv\Scripts\python.exe share_demo.py` در PowerShell یا `./.venv/bin/python share_demo.py` در Bash اجرا کنید. به بله وصل نشوید و توکن واقعی وارد نکنید.

```python
import asyncio
import json
from time import monotonic

import batoon as bt
import httpx

PROMPT = "اختیاری: یک مخاطب یا مکان بفرستید. آن را ذخیره یا فوروارد نمی‌کنم؛ «انصراف» هم دارید."
CONTACT_OK = "مخاطب دریافت شد؛ شماره را بازگو یا ذخیره نمی‌کنم."
CONTACT_UNKNOWN = "این کارت به فرستندهٔ فعلی قابل نسبت‌دادن نیست؛ استفاده نشد."
LOCATION_OK = "مکان دریافت شد؛ مختصات را بازگو یا ذخیره نمی‌کنم."
CANCELLED = "درخواست بسته شد."


def build_app(http):
    app = bt.App(bt.Bot("SYNTHETIC_ONLY", http_client=http))
    pending = {}  # فقط کلید موقت گفتگو/کاربر/تاپیک و مهلت؛ نه شماره یا مختصات.
    private = bt.filters.chat_type("private") & bt.filters.has_sender

    def key_for(message):
        sender = message.sender
        if sender is None or sender.is_bot is not False:
            return None
        return message.chat.id, sender.id, message.message_thread_id

    @app.command("share", filter=private)
    async def open_share(message):
        key = key_for(message)
        if key is None:
            return
        now = monotonic()
        for expired in [item for item, deadline in pending.items() if deadline <= now]:
            del pending[expired]
        menu = bt.ReplyKeyboardMarkup().row(
            bt.KeyboardButton.contact("ارسال مخاطب"),
            bt.KeyboardButton.location("ارسال مکان"),
        ).row("انصراف")
        await message.answer(PROMPT, reply_markup=menu)
        pending[key] = monotonic() + 120

    @app.command("cancel", filter=private)
    @app.on_message(private & bt.filters.text("انصراف"))
    async def cancel(message):
        key = key_for(message)
        if key is not None:
            pending.pop(key, None)
            await message.answer(CANCELLED, reply_markup=bt.ReplyKeyboardRemove())

    @app.on_message(private & (bt.filters.contact | bt.filters.location))
    async def receive_share(message):
        key = key_for(message)
        if key is None:
            return
        deadline = pending.pop(key, None)
        if deadline is None:
            return  # دادهٔ ناخواسته را ثبت یا بازگو نکنید.
        if deadline <= monotonic():
            result = "مهلت این درخواست تمام شد؛ برای تکرار /share را بفرستید."
        elif message.contact is not None and message.location is not None:
            result = "نوع داده روشن نیست؛ استفاده نشد."
        elif (card := message.contact) is not None:
            # برابر بودن شناسه فقط شرط محلی پذیرش این کارت است، نه اثبات مالکیت شماره.
            result = CONTACT_OK if card.user_id == key[1] else CONTACT_UNKNOWN
        else:
            result = LOCATION_OK
        # answer نه reply: پاسخ جداگانه است و کارت یا نقطه را نقل نمی‌کند.
        await message.answer(result, reply_markup=bt.ReplyKeyboardRemove())

    return app


async def run_demo():
    calls = []

    def fake_bale(request):
        method = request.url.path.rsplit("/", 1)[-1]
        body = json.loads(request.content)
        assert method == "sendMessage"
        calls.append((method, body))
        return httpx.Response(200, json={"ok": True, "result": {
            "message_id": 100 + len(calls), "chat": {"id": body["chat_id"], "type": "private"},
            "text": body["text"],
        }})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(fake_bale), trust_env=False,
    ) as http:
        app = build_app(http)

        async def event(uid, *, chat=42, chat_type="private", **fields):
            await app.dispatch({"update_id": uid, "message": {
                "message_id": uid, "chat": {"id": chat, "type": chat_type},
                "from": {"id": 7, "is_bot": False}, **fields,
            }})

        card = {"phone_number": "000-DEMO-314159", "first_name": "مخاطب غیرواقعی"}
        pin = {"latitude": 0.125, "longitude": 1.25}
        await event(1, chat=-42, chat_type="group", text="/share")
        await event(2, text="/share")
        await event(3, chat=-42, chat_type="group", contact={**card, "user_id": 7})
        await event(4, contact={**card, "user_id": 8})
        await event(5, location=pin)  # درخواست قبلی بسته شد؛ هیچ پاسخی ندارد.
        await event(6, text="/share")
        await event(7, contact=card)  # کارت بدون شناسهٔ کاربر.
        await event(8, text="/share")
        await event(9, contact={**card, "user_id": 7})
        await event(10, text="/share")
        await event(11, location=pin)
        await event(12, text="/share")
        await event(13, text="انصراف")
        await event(14, location=pin)  # انصراف برقرار است.
    return calls


if __name__ == "__main__":
    for _, body in asyncio.run(run_demo()):
        print(body["text"])
```

**چه اتفاقی می‌افتد؟** فرمان و دادهٔ گروه بی‌پاسخ می‌مانند. کارتِ شخص دیگر و کارتِ بدون شناسه، هر دو با پاسخ خنثی کنار گذاشته می‌شوند. اگر کارت شناسهٔ همان فرستنده را داشته باشد، نمونه فقط دریافت را تأیید می‌کند؛ پیام مکان هم بدون مختصات تأیید می‌شود. در پایان هر ارسالِ بررسی‌شده یا انصراف، `ReplyKeyboardRemove()` در پیام تازه درخواست می‌کند صفحه‌کلید عادی برگردد. این کار داده‌ای را از تاریخچهٔ گفت‌وگو حذف نمی‌کند.

**مرز رضایت و حریم خصوصی:** این دکمه‌ها از نوع کیبورد پاسخ‌اند؛ نتیجه به شکل پیام مخاطب یا مکان می‌آید، نه callback. از روی آن پیام به‌تنهایی نمی‌توان ثابت کرد کاربر حتماً همان دکمه را زده، صاحب شماره است یا در نقطهٔ فرستاده‌شده حضور دارد. برای همین، نمونه تنها در جریان خصوصیِ درخواست‌شده و در مهلت دو دقیقه‌ای یک بار رسیدگی می‌کند. اگر مهلت بگذرد، با پیام بعدیِ مرتبط یا انصراف، منو بسته می‌شود؛ خودِ زمان‌سنج پیامی نمی‌فرستد. کلید موقت اجازه بعد از پردازش یا انصراف پاک می‌شود و در فایل نمی‌ماند. هیچ شماره، مخاطب یا مختصاتی را در لاگ، ذخیره‌ساز یا درخواست خارجی قرار ندهید. پیام ورودی در برنامهٔ بله همچنان پیام کاربر است؛ نمونه نمی‌تواند سیاست نگه‌داری آن سرویس را تغییر دهد.

[راهنمای کیبورد پاسخ](../keyboard.md#reply-keyboard) · [لاگ امن و حریم خصوصی](../client.md#safe-logging)
