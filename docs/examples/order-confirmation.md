# ربات تأیید و لغو سفارش

در این نمونه، فرمان `/order` پیامی با دو دکمه می‌فرستد. تأیید، متن و کیبورد همان پیام را با **یک درخواست ویرایش** عوض می‌کند. لغو، تغییر متن و حذف کیبورد را با **دو درخواست ویرایش** نشان می‌دهد. هر دو مسیر، پیش از ویرایش یک درخواست جداگانهٔ `callback.answer()` هم برای پاسخ به کلیک می‌فرستند. فقط کسی که `/order` را فرستاده می‌تواند دکمهٔ همان پیام را اجرا کند. این نمونه فقط متن و دکمه‌ها را تغییر می‌دهد؛ سفارش یا پرداخت واقعی ایجاد یا تأیید نمی‌کند.

## کد کامل

پس از [نصب Batoon و تنظیم توکن](../quickstart.md)، کد را در ریشهٔ مخزن با نام `order_bot.py` ذخیره کنید. در همان ترمینال، در PowerShell با `.\.venv\Scripts\python.exe order_bot.py` یا در Bash با `./.venv/bin/python order_bot.py` اجرا کنید.

```python
import os

import batoon as bt

router = bt.Router()
pending_orders: dict[tuple[int, int], int] = {}


@router.command("order")
async def order(message: bt.Message):
    requester = message.sender
    if requester is None:
        return

    keyboard = bt.InlineKeyboard().row(
        bt.InlineButton.callback("تأیید سفارش", "confirm", style="success"),
        bt.InlineButton.callback("لغو سفارش", "cancel", style="danger"),
    )
    sent = await message.reply("سفارش نمونه را تأیید می‌کنی؟", reply_markup=keyboard)
    pending_orders[(sent.chat.id, sent.message_id)] = requester.id


async def claim_order(callback: bt.CallbackQuery) -> bt.Message | None:
    message = callback.message
    if message is None:
        await callback.answer("پیام سفارش در دسترس نیست.")
        return None

    clicker = callback.sender
    key = (message.chat.id, message.message_id)
    if clicker is None or pending_orders.get(key) != clicker.id:
        await callback.answer("این سفارش برای شما نیست یا دیگر باز نیست.", show_alert=True)
        return None

    # Claim before any await, so a second click cannot repeat this edit.
    del pending_orders[key]
    return message


@router.callback("confirm")
async def confirm_order(callback: bt.CallbackQuery):
    message = await claim_order(callback)
    if message is None:
        return

    await callback.answer()
    await message.edit_text("سفارش تأیید شد ✅", reply_markup=None)


@router.callback("cancel")
async def cancel_order(callback: bt.CallbackQuery):
    message = await claim_order(callback)
    if message is None:
        return

    await callback.answer()
    await message.edit_text("سفارش لغو شد.")
    await message.edit_reply_markup(None)


bt.run_polling(bt.Bot(os.environ["BALE_BOT_TOKEN"]), router)
```

## امتحان کردن هر دو مسیر

۱. `/order` بفرستید و «تأیید سفارش» را بزنید. متن همان پیام به «سفارش تأیید شد» تغییر می‌کند و دکمه‌ها برداشته می‌شوند.
۲. دوباره `/order` بفرستید و «لغو سفارش» را بزنید. ربات اول متن را تغییر می‌دهد و بعد با `edit_reply_markup(None)` کیبورد را برمی‌دارد.

۳. اگر نمونه را در گروه اجرا می‌کنید، از کاربر دیگری بخواهید همان دکمه را بزند. پیام سفارش نباید تغییر کند. کلیک بعدی روی منویی که یک‌بار تأیید یا لغو شده هم آن را دوباره تغییر نمی‌دهد.

پیش از هر ویرایش، نمونه `callback.sender.id` را با شناسهٔ درخواست‌کنندهٔ همان جفتِ «گفتگو و پیام» مقایسه می‌کند. فرستندهٔ `callback.message` معمولاً خود بازو است و دادهٔ دکمه هم نشانهٔ مجوز نیست. منوی معتبر پیش از انتظار برای اولین درخواست شبکه از فهرست انتظار برداشته می‌شود. این فهرست فقط در حافظهٔ همین اجراست؛ پس از راه‌اندازی مجدد، دکمه‌های قدیمی کاری نمی‌کنند و باید `/order` تازه بفرستید. در کار واقعی، مجوز و وضعیت سفارش را در ذخیره‌ساز پایدار بررسی کنید و پس از خطای نامعلوم یک عملیات را کورکورانه تکرار نکنید.

در مسیر لغو، `edit_text()` کیبورد پیام را حفظ می‌کند تا فراخوانی دوم آن را بردارد. اگر فقط نتیجهٔ نهایی مهم است، روش تأیید یک درخواست ویرایش کمتر دارد. برای عوض کردن دکمه‌ها بدون تغییر متن، به‌جای `None` یک `InlineKeyboard` بدهید. [جزئیات ویرایش از داخل callback](../callbacks.md)
