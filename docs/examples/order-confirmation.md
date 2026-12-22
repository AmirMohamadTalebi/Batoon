# ربات تأیید و لغو سفارش

در این نمونه، فرمان `/order` پیامی با دو دکمه می‌فرستد. تأیید با یک درخواست، متن را تغییر می‌دهد و کیبورد را حذف می‌کند. لغو همان کار را در دو درخواست جدا نشان می‌دهد. هر دو مسیر همان پیام را ویرایش می‌کنند.

## کد کامل

پس از [نصب Batoon و تنظیم توکن](../quickstart.md)، کد را در ریشهٔ مخزن با نام `order_bot.py` ذخیره کنید. در همان ترمینال، در PowerShell با `.\.venv\Scripts\python.exe order_bot.py` یا در Bash با `./.venv/bin/python order_bot.py` اجرا کنید.

```python
import os

import batoon as bt

router = bt.Router()


@router.command("order")
async def order(message: bt.Message):
    keyboard = bt.InlineKeyboard().row(
        bt.InlineButton.callback("تأیید سفارش", "confirm", style="success"),
        bt.InlineButton.callback("لغو سفارش", "cancel", style="danger"),
    )
    await message.reply("سفارش نمونه را تأیید می‌کنی؟", reply_markup=keyboard)


@router.callback("confirm")
async def confirm_order(callback: bt.CallbackQuery):
    message = callback.message
    if message is None:
        await callback.answer("پیام سفارش در دسترس نیست.")
        return

    await callback.answer()
    await message.edit_text("سفارش تأیید شد ✅", reply_markup=None)


@router.callback("cancel")
async def cancel_order(callback: bt.CallbackQuery):
    message = callback.message
    if message is None:
        await callback.answer("پیام سفارش در دسترس نیست.")
        return

    await callback.answer()
    await message.edit_text("سفارش لغو شد.")
    await message.edit_reply_markup(None)


bt.run_polling(bt.Bot(os.environ["BALE_BOT_TOKEN"]), router)
```

## امتحان کردن هر دو مسیر

۱. `/order` بفرستید و «تأیید سفارش» را بزنید. متن همان پیام به «سفارش تأیید شد» تغییر می‌کند و دکمه‌ها برداشته می‌شوند.
۲. دوباره `/order` بفرستید و «لغو سفارش» را بزنید. ربات اول متن را تغییر می‌دهد و بعد با `edit_reply_markup(None)` کیبورد را برمی‌دارد.

در مسیر لغو، `edit_text()` کیبورد پیام را حفظ می‌کند تا فراخوانی دوم آن را بردارد. اگر فقط نتیجهٔ نهایی مهم است، روش یک‌مرحله‌ای تأیید یک درخواست کمتر دارد. برای عوض کردن دکمه‌ها بدون تغییر متن، به‌جای `None` یک `InlineKeyboard` بدهید. [جزئیات ویرایش از داخل callback](../callbacks.md)
